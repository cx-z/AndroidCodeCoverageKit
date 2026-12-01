"""Real old-package SDK 202 receipt and subsequent Build promotion in a new runtime."""

import argparse
import json
import logging
import os
from pathlib import Path
import sys
import threading
from urllib.parse import urlsplit

PLATFORM = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(PLATFORM/'server'),str(PLATFORM/'android_sdk/build_tool')]
from device_queue_matrix import Device
from coverage_android.identity import durable_json
from coverage_android.transport import PackagingClient
from ioscoverage.projects import ProjectRegistry
from ioscoverage.runtime import RuntimePaths
from ioscoverage.lifecycle.runtime_lock import RuntimeProcessLock
from ioscoverage.server.bootstrap import create_server


def verify(args):
    os.chdir(PLATFORM/'server')
    context = json.loads((args.work/'context.json').read_bytes())
    manifest = json.loads((args.work/'manifest.json').read_bytes())
    metadata = context['metadata']
    endpoint = urlsplit(metadata['server_url'])
    if endpoint.hostname != '127.0.0.1' or endpoint.scheme != 'http':raise ValueError('fixture endpoint only')
    args.output.mkdir(mode=0o700,parents=True,exist_ok=False)
    paths = RuntimePaths.from_root(args.output/'runtime');paths.prepare_directories()
    registry = ProjectRegistry.from_document(dict(schema_version=2,projects=[dict(project='pending-fixture',display_name='Pending fixture',
        repository_path=context['repository']['root'],gitlab=dict(host='git.example.test',project_path='fixture/android'),platform='android',
        coverage_engine='jacoco',allowed_application_ids=[metadata['application_id']])]))
    logger = logging.getLogger('pending-fixture');logger.addHandler(logging.NullHandler());logger.propagate=False
    device = Device(args.adb,args.device_context)
    original = {k:v for k,v in device.queue().items() if v['envelope']['metadata']['build_id']==manifest['build_id'] and v['payload'] is not None}
    if not original:raise AssertionError('original old Build pending objects required')
    remote = 'tcp:'+str(endpoint.port)
    if remote.encode() in device.call('reverse','--list'):raise ValueError('fixture port is already mapped')
    with RuntimeProcessLock(paths.server_lock) as lease:
        server = create_server('127.0.0.1',endpoint.port,'fixture-operator',paths,registry,packaging_token='fixture-packaging',
            run_upload_token=metadata['run_upload_token'],enable_repository_sync=False,runtime_process_lock=lease,logger=logger)
        thread = threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with server.config.coverage_store._database() as db:
                db.execute("INSERT INTO coverage_cycles VALUES (?,1,'pending-fixture',NULL,NULL,'main',?,?,'active','fixture','fixture')",
                           (manifest['cycle_id'],manifest['merge_base_sha'],manifest['git_sha']))
            device.call('reverse',remote,remote)
            device.start();device.upload()
            device.wait(lambda:all(device.queue()[run]['receipt'] for run in original),90)
            current = device.queue()
            for run,obj in original.items():
                receipt = current[run]['receipt']
                if receipt['run_state'] != 'pending_build' or receipt['build_registered'] or receipt['analyzable'] or current[run]['payload'] is not None:
                    raise AssertionError('202 pending receipt was not strictly acknowledged')
                if current[run]['envelope'] != obj['envelope']:raise AssertionError('old Build identity rebound')
            with server.config.coverage_store._database() as db:
                if db.execute('SELECT COUNT(*) FROM runs WHERE state=\'pending_build\'').fetchone()[0] != len(original):raise AssertionError('server did not retain pending bytes')
            transport = PackagingClient(metadata['server_url'],'fixture-packaging')
            registered = transport.register(manifest,{role:args.work/descriptor['filename'] for role,descriptor in manifest['artifacts'].items()})
            if registered['pending_runs_promoted'] != len(original):raise AssertionError('pending promotion differs')
            for run,obj in original.items():
                payload = paths.data_dir/'cycles'/manifest['cycle_id']/'runs'/run/'payload.exec'
                if payload.read_bytes() != obj['payload']:raise AssertionError('promoted exec changed')
            durable_json(args.output/'evidence.json',dict(actual_202_receipts=True,original_build_preserved=True,
                durable_server_payloads=True,promoted_runs=len(original)))
            print('Actual SDK 202 receipt, old Build identity and exact pending promotion passed:',len(original),flush=True)
        finally:
            device.call('reverse','--remove',remote)
            server.shutdown();server.server_close();thread.join(5)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--device-context',type=Path,required=True)
    p.add_argument('--adb',type=Path,required=True)
    verify(p.parse_args())
