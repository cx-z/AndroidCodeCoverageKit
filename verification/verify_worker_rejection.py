"""Persist one intentionally wrong-ID exec in an already disposable successful service.

The rejected Run is retained permanently in this fixture; never use with a real
service or expect subsequent success for that Build. Existing valid inputs and
latest report must remain readable. No device queue or existing Run is edited.
"""

import argparse
import gzip
import hashlib
import http.client
import json
from pathlib import Path
import sqlite3
import sys
import time
from urllib.parse import urlsplit
import uuid

PLATFORM=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(PLATFORM/'server'),str(PLATFORM/'android_sdk/build_tool')]
from verify_helper_failures import entry
from coverage_android.identity import durable_json,encoded
from ioscoverage.runtime import RuntimePaths
from ioscoverage.storage.analysis_state import AnalysisStateStore
from ioscoverage.storage.reports import CoverageReportStore


def verify(output):
    paths=RuntimePaths.from_root(output/'runtime')
    context=json.loads((output/'work/context.json').read_bytes())
    prepared=context['metadata'];url=urlsplit(prepared['server_url'])
    if url.scheme!='http' or url.hostname!='127.0.0.1':raise ValueError('disposable loopback service only')
    states=AnalysisStateStore(paths.database);cycle=prepared['cycle_id'];deadline=time.monotonic()+600
    while time.monotonic()<deadline:
        previous=states.get_state(cycle)
        if previous['status']=='succeeded' and previous['requested_generation']==previous['completed_generation']:break
        time.sleep(.5)
    else:raise AssertionError('fixture must have a completed baseline')
    with sqlite3.connect(paths.database) as db:
        identifier,metadata_json=db.execute('SELECT id,metadata_json FROM runs WHERE build_id=? LIMIT 1',(prepared['build_id'],)).fetchone()
    metadata=json.loads(metadata_json);metadata['run_id']=str(uuid.uuid4())
    raw=bytearray((paths.data_dir/'cycles'/cycle/'runs'/identifier/'payload.exec').read_bytes())
    position,_,_,_=entry(raw);raw[position]^=1;raw=bytes(raw)
    boundary='negative-'+uuid.uuid4().hex
    body=bytearray()
    for name,value,filename in (('metadata',encoded(metadata),None),('sha256',hashlib.sha256(raw).hexdigest().encode(),None),('profile',raw,metadata['run_id']+'.exec')):
        header='--'+boundary+'\r\nContent-Disposition: form-data; name="'+name+'"'
        if filename:header+='; filename="'+filename+'"'
        body.extend((header+'\r\n\r\n').encode());body.extend(value);body.extend(b'\r\n')
    body.extend(('--'+boundary+'--\r\n').encode())
    request=http.client.HTTPConnection(url.hostname,url.port,timeout=30)
    try:
        request.request('POST','/api/v1/runs',gzip.compress(body),headers={'Authorization':'Bearer '+prepared['run_upload_token'],
            'Content-Type':'multipart/form-data; boundary='+boundary,'Content-Encoding':'gzip'})
        response=request.getresponse();receipt=json.loads(response.read())
        if response.status!=201 or receipt['run_id']!=metadata['run_id']:raise AssertionError('negative fixture input was not persisted')
    finally:request.close()
    deadline=time.monotonic()+600
    while time.monotonic()<deadline:
        state=states.get_state(cycle)
        if state['completed_generation']==state['requested_generation'] and state['status'] in ('failed','succeeded'):break
        time.sleep(.5)
    if state['status']!='failed' or state['error_code']!='android_helper_failed':raise AssertionError('deep mismatch did not fail the real worker')
    if state['latest_success_orchestration_sha256']!=previous['latest_success_orchestration_sha256']:raise AssertionError('helper failure replaced latest success')
    report=CoverageReportStore(paths.analysis_dir,states).get_report(cycle)
    if report['orchestration_input_sha256']!=previous['latest_success_orchestration_sha256']:raise AssertionError('old success is not readable')
    if not (paths.data_dir/'cycles'/cycle/'runs'/metadata['run_id']/'payload.exec').is_file():raise AssertionError('failed input was deleted')
    durable_json(output/'worker-rejection-evidence.json',dict(real_http_persistence=True,real_process_helper_rejected=True,
        error_code=state['error_code'],failed_input_retained=True,previous_report_retained=True))
    print('Actual HTTP/production worker deep class-ID rejection retained input and previous formal success',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    verify(p.parse_args().output.resolve())
