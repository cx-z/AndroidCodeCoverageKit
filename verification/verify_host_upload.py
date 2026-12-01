"""Existing host Debug controls -> real SDK -> isolated worker -> formal report.

The authorized host must already be normally launched and its existing Debug
page opened. This does not navigate accounts or start private components.
"""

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
    metadata = json.loads((args.output/'work/metadata.json').read_bytes())
    device.package = metadata['application_id']
    paths = RuntimePaths.from_root(args.output/'runtime')
    states = AnalysisStateStore(paths.database)
    store = CoverageReportStore(paths.analysis_dir,states)
    original = device.current()
    if not original or not any(v['envelope']['metadata']['trigger_reason']=='initialization' for v in original.values()):
        raise AssertionError('normal Activity initialization snapshot is missing')
    with __import__('sqlite3').connect(paths.database) as db:
        if db.execute('SELECT COUNT(*) FROM runs').fetchone()[0]:raise AssertionError('first host acceptance expects no automatic uploads')
    device.tap('代码覆盖率：状态')
    status = [n.get('text','') for n in device.ui().iter('node')]
    if not any('snapshot durable' in t for t in status):raise AssertionError('host SDK status unavailable')
    device.call('shell','input','keyevent','4')
    if args.receipt_types:
        for mode in ('wrong_size_type','wrong_time_type'):
            pending = {k:v for k,v in device.current().items() if v['receipt'] is None}
            identifier = device.fault(mode)
            device.tap('代码覆盖率：上传已保存数据')
            device.wait(lambda:device.events(identifier),60)
            def idle():
                device.tap('代码覆盖率：状态')
                texts = [n.get('text','') for n in device.ui().iter('node')]
                device.call('shell','input','keyevent','4')
                return any('durable receipts:' in t and 'retained failures:' in t for t in texts)
            device.wait(idle,60)
            device.verify_retained(pending)
            if any(v['receipt'] for v in device.current().values()):raise AssertionError('malformed receipt type was acknowledged')
            print('Host SDK retained malformed receipt:',mode,flush=True)
        device.fault('normal')
        original = {k:v for k,v in device.current().items() if v['receipt'] is None}
    device.tap('代码覆盖率：上传已保存数据')
    device.wait(lambda:all(device.current().get(k,{}).get('receipt') for k in original),90)
    def finished():
        value = states.get_state(device.ready['cycle_id'])
        if value['status']=='failed':raise AssertionError(value['error_code'])
        if value['status']=='succeeded' and value['requested_generation']==value['completed_generation']:return value
    state = device.wait(finished,600)
    report = store.get_report(device.ready['cycle_id'])
    if report.get('coverage_engine')!='jacoco' or report['current_build_id']!=device.build or not report['build_source_files']:
        raise AssertionError('host formal report identity differs')
    # Read actual changed-source and an independent root through the same
    # completion-validated file API; full Build source is not an MR expansion.
    main = next(f for f in report['build_source_files'] if f['repo_relative_path'].endswith('DebugCoverageTools.kt'))
    child = next(f for f in report['build_source_files'] if f['source_root_id'].startswith('embedded-'))
    for label,entry in (('debug-source',main),('independent-source',child)):
        durable_json(args.output/(label+'-formal.json'),store.get_file(device.ready['cycle_id'],entry['file_id']))
    durable_json(args.output/'formal-report.json',report)
    evidence = dict(normal_activity_initialization=True,no_automatic_uploads=True,debug_page_user_upload=True,
        original_snapshots_acknowledged=len(original),formal_process_worker=True,formal_file_reader=True,
        source_files=len(report['build_source_files']),fixed_diff_lines=report['summary']['changed_new_side'],
        generation=state['completed_generation'],coverage_engine='jacoco')
    evidence['strict_receipt_type_failures_retained'] = bool(args.receipt_types)
    durable_json(args.output/'device-evidence.json',evidence)
    print(json.dumps(evidence,sort_keys=True),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--adb',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--receipt-types',action='store_true',help='Real isolated responses with fractional size and numeric timestamp must retain payloads')
    verify(p.parse_args())
