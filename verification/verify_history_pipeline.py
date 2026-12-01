"""Two real registered APK Builds, independent JVM exec, HTTP and production worker.

Run only against a newly created disposable serve_host_pipeline fixture containing
fixture.History from verify_history_structure. No device or deployed state is used.
"""
import argparse
from datetime import datetime,timezone
import gzip
import hashlib
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlsplit
import uuid
from zipfile import ZipFile

PLATFORM = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(PLATFORM/'server'),str(PLATFORM/'android_sdk/build_tool')]
from coverage_android.__main__ import prepare,build,register
from coverage_android.identity import encoded,durable_json
from ioscoverage.runtime import RuntimePaths
from ioscoverage.storage.analysis_state import AnalysisStateStore
from ioscoverage.storage.reports import CoverageReportStore


def verify(args):
    """Use caller-selected packaging tools and preserve all Run/Build identities and input bytes."""
    output = args.output.resolve()
    if (output.parent != Path('/private/tmp') and not (output.parent/'p3-fixture.json').is_file()) or not (output/'ready.json').is_file():
        raise ValueError('new disposable fixture output required')
    config = json.loads((output/'config.json').read_bytes())
    config['target_ref'] = json.loads((output/'work/manifest.json').read_bytes())['target_sha_at_build']
    durable_json(output/'config.json',config)
    repository = Path(config['repository'])
    isolated = output.parent/'p3-fixture.json'
    if repository != Path('/private/tmp/android-p3-e2e-source') and not (isolated.is_file() and
            repository == output.parent/'source' and json.loads(isolated.read_bytes()).get('kind') == 'android-p3-fixture'):
        raise ValueError('dedicated temporary source fixture required')
    url = urlsplit(config['server_url'])
    if url.hostname != '127.0.0.1':
        raise ValueError('loopback only')
    paths = RuntimePaths.from_root(output/'runtime')
    state = AnalysisStateStore(paths.database)
    store = CoverageReportStore(paths.analysis_dir,state)
    java = args.java.resolve()
    def request_json(method,path,body=None,headers=None):
        request = http.client.HTTPConnection(url.hostname,url.port,timeout=30)
        try:
            request.request(method,path,body,headers or {'Authorization':'Bearer fixture-operator'})
            response = request.getresponse(); result = json.loads(response.read())
            if response.status not in (200,201,202):
                raise AssertionError((response.status,result.get('error')))
            return result
        finally:
            request.close()
    def wait():
        end = time.monotonic()+120
        while time.monotonic()<end:
            status = state.get_state(config['cycle_id'])
            if status['status'] in ('succeeded','failed'):
                if status['status'] != 'succeeded':
                    raise AssertionError((status['error_code'],status['error_message']))
                return store.get_report(config['cycle_id'])
            time.sleep(.2)
        raise AssertionError('worker timeout')
    def upload(work,label,hit):
        context = json.loads((work/'context.json').read_bytes())['metadata']
        manifest = json.loads((work/'manifest.json').read_bytes())
        attempt = output/(label+'-exec-'+uuid.uuid4().hex); attempt.mkdir()
        classes = attempt/'classes'; (classes/'fixture').mkdir(parents=True)
        artifact = work/'artifacts'/manifest['artifacts']['analysis_bundle']['filename']
        if not artifact.exists():
            artifact = next(work.rglob(manifest['artifacts']['analysis_bundle']['filename']))
        with ZipFile(artifact) as z:
            index = json.loads(z.read('class-index.json'))['classes']
            item = next(c for c in index if c['name']=='fixture/History')
            (classes/'fixture/History.class').write_bytes(z.read(item['archive_path']))
        payload = attempt/'execution.exec'
        subprocess.run([str(java),'-Djacoco-agent.output=none','-Djacoco-agent.dumponexit=false','-cp',
            str(PLATFORM/'android_sdk/p0/fixture/helper/build/install/helper/lib/*'),'coverage.helper.OfflineRun',str(classes),
            str(attempt/'instrumented'),str(payload),'true' if hit else 'false'],check=True,capture_output=True)
        metadata = dict(schema_version=2,platform='android',profile_format='jacoco_exec',application_id=context['application_id'],
            variant=context['variant'],jacoco_version='0.8.16',run_id=str(uuid.uuid4()),cycle_id=context['cycle_id'],build_id=context['build_id'],
            device_id=str(uuid.uuid4()),process_id=1,launch_id=str(uuid.uuid4()),captured_at=datetime.now(timezone.utc).isoformat())
        boundary='history-'+uuid.uuid4().hex; body=bytearray(); raw=payload.read_bytes()
        for name,value,filename in [('metadata',encoded(metadata),None),('sha256',hashlib.sha256(raw).hexdigest().encode(),None),('profile',raw,metadata['run_id']+'.exec')]:
            header='--'+boundary+'\r\nContent-Disposition: form-data; name="'+name+'"'
            if filename: header+='; filename="'+filename+'"'
            body.extend((header+'\r\n\r\n').encode());body.extend(value);body.extend(b'\r\n')
        body.extend(('--'+boundary+'--\r\n').encode())
        receipt=request_json('POST','/api/v1/runs',gzip.compress(body),{'Authorization':'Bearer '+context['run_upload_token'],
            'Content-Type':'multipart/form-data; boundary='+boundary,'Content-Encoding':'gzip'})
        report=wait(); durable_json(output/(label+'-report.json'),report)
        return report,receipt
    a,ar = upload(output/'work','A',True)
    source=repository/'app/src/main/java/fixture/History.java'
    source.write_text(source.read_text().replace('int edited = 20','int edited = 30').replace('return 202','return 303'))
    subprocess.run(['git','-C',str(repository),'add',str(source)],check=True)
    subprocess.run(['git','-C',str(repository),'-c','user.name=Fixture','-c','user.email=fixture@example.test','commit','--allow-empty','-qm','B local method change'],check=True)
    sha=subprocess.check_output(['git','-C',str(repository),'rev-parse','HEAD'],text=True).strip()
    request_json('PATCH','/api/v1/cycles/'+config['cycle_id'],encoded(dict(schema_version=1,head_sha=sha)),{'Authorization':'Bearer fixture-operator','Content-Type':'application/json'})
    os.environ['COVERAGE_PACKAGING_TOKEN']='fixture-packaging';os.environ['COVERAGE_RUN_UPLOAD_TOKEN']='fixture-run'
    os.environ['JAVA_HOME']=str(java.parent.parent)
    work=output/'work-B'
    prepare(argparse.Namespace(work=work,config=output/'config.json'))
    build(argparse.Namespace(work=work,gradle=args.gradle,java=java,
        helper=PLATFORM/'android_sdk/helper/build/install/android-coverage-helper'))
    register(argparse.Namespace(work=work,apksigner=args.apksigner,distribution=output/'distribution-B'))
    # A new package with no Run must leave the last completed A report readable.
    previous = store.get_report(config['cycle_id'])
    assert previous['current_build_id'] == a['current_build_id']
    request_json('POST','/api/v1/cycles/'+config['cycle_id']+'/analysis/retry',None,
                 {'Authorization':'Bearer fixture-operator','Content-Type':'application/json'})
    deadline = time.monotonic()+120
    while time.monotonic()<deadline:
        value=state.get_state(config['cycle_id'])
        if value['status']=='failed' and value['completed_generation']==value['requested_generation']:break
        time.sleep(.2)
    else:raise AssertionError('no-Run B analysis did not finish')
    assert value['error_code']=='current_build_has_no_analyzable_runs'
    assert store.get_report(config['cycle_id'])['orchestration_input_sha256']==previous['orchestration_input_sha256']
    b,br=upload(work,'B',False)
    details=[store.get_file(config['cycle_id'],f['file_id']) for f in b['files'] if f['repo_relative_path'].endswith('/History.java')]
    assert len(details)==1
    lines={l['source_text'].split('//')[-1].strip():l for l in details[0]['lines'] if '//' in l.get('source_text','')}
    assert lines['login']['state']=='covered'
    assert lines['kept']['state']=='covered'
    assert lines['edited']['state']=='uncovered'
    assert lines['partial']['state']=='uncovered'
    assert lines['login']['coverage_source']=='historical_inheritance'
    assert lines['login']['instruction_evidence']['covered']==0
    assert a['current_build_id'] != b['current_build_id']
    evidence=store.get_mr_evidence(config['cycle_id'],b,store.get_mr_evidence_references(config['cycle_id'],b))
    assert len(evidence)>=2
    durable_json(output/'history-pipeline-evidence.json',dict(A=a['current_build_id'],B=b['current_build_id'],
        real_registered_apks=True,independent_exec=True,production_worker=True,formal_details=details,independent_evidence=len(evidence)))
    print('Real two-Build APK/exec/HTTP/worker formal history passed.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--java',type=Path,required=True);p.add_argument('--gradle',type=Path,required=True);p.add_argument('--apksigner',type=Path,required=True)
    verify(p.parse_args())
