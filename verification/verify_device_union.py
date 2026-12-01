"""Normal Activity A/B launches through real SDK upload and formal report reader."""

import argparse
import json
from pathlib import Path
import sys
import time

PLATFORM = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(PLATFORM/'server'),str(PLATFORM/'android_sdk/build_tool')]
from device_queue_matrix import Device
from coverage_android.identity import durable_json
from ioscoverage.runtime import RuntimePaths
from ioscoverage.storage.analysis_state import AnalysisStateStore
from ioscoverage.storage.reports import CoverageReportStore


def verify(args):
    device = Device(args.adb,args.output)
    paths = RuntimePaths.from_root(args.output/'runtime')
    states = AnalysisStateStore(paths.database)
    reports = CoverageReportStore(paths.analysis_dir,states)
    cycle = device.ready['cycle_id']
    def report():
        state = states.get_state(cycle)
        if state['status'] == 'failed':raise AssertionError(state['error_code'])
        if state['status'] == 'succeeded' and state['completed_generation'] == state['requested_generation']:
            return reports.get_report(cycle)
    def file(report,suffix):
        entries = [f for f in report['build_source_files'] if f['repo_relative_path'].endswith(suffix)]
        if len(entries) != 1:raise AssertionError('source file not uniquely bound')
        return reports.get_file(cycle,entries[0]['file_id'])
    def instruction(document,number):
        row = next(r for r in document['lines'] if r['new_line_number'] == number)
        return row['instruction_evidence']
    results = {}
    device.fault('normal')
    for path in ('A','B'):
        device.stop();device.start()
        device.tap('KOTLIN '+path)
        device.tap('JAVA '+path)
        before = device.current()
        device.upload()
        device.wait(lambda:any(k not in before and v['receipt'] and v['envelope']['metadata']['trigger_reason']=='user_upload' for k,v in device.current().items()),60)
        current = device.wait(report,90)
        java = file(current,'JavaPaths.java')
        never = file(current,'NeverLoaded.java')
        a,b,partial = (instruction(java,n) for n in (4,5,6))
        if a['state'] != 'covered' or b['state'] != ('uncovered' if path == 'A' else 'covered'):
            raise AssertionError('same-Build A/B evidence is wrong')
        if partial['state'] != ('uncovered' if path == 'A' else 'covered') or path=='A' and not partial['missed']:
            raise AssertionError('partial instruction evidence became false green')
        measurable = [r for r in never['lines'] if r['instruction_evidence']]
        if not measurable or any(r['state'] != 'uncovered' for r in measurable):raise AssertionError('unloaded class not red')
        for label,doc in (('java',java),('never',never)):
            durable_json(args.output/(path+'-'+label+'-formal.json'),doc)
        results[path] = dict(a=[a['covered'],a['missed']],b=[b['covered'],b['missed']],partial=[partial['covered'],partial['missed']],
            unloaded_red=True,report_identity=current['orchestration_input_sha256'])
        print(path,results[path],flush=True)
    # A fresh cumulative snapshot/repeated user upload must not inflate counters.
    before = device.current();device.upload()
    device.wait(lambda:any(k not in before and v['receipt'] for k,v in device.current().items()),60)
    latest = device.wait(report,90)
    java = file(latest,'JavaPaths.java')
    if [instruction(java,6)[k] for k in ('covered','missed')] != results['B']['partial']:
        raise AssertionError('duplicate upload inflated evidence')
    results['repeat_not_inflated'] = True
    durable_json(args.output/'device-formal-union.json',results)
    print('Actual Activity/SDK/process-worker/formal-reader union gate passed',flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--adb',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    verify(p.parse_args())
