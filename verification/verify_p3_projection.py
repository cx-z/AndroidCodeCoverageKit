"""Real completion/SQLite/Git/resolver checks, late old exec and immutable-view fixtures."""
import copy
from datetime import datetime,timezone
import gzip
import hashlib
import http.client
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace
from urllib.parse import urlsplit
import uuid
from create_runtime_fixture import PLATFORM
sys.path.insert(0,str(PLATFORM/'server'))
from ioscoverage.projects import ProjectRegistry
from ioscoverage.runtime import RuntimePaths
from ioscoverage.server.mr_coverage_resolver import MergeRequestCoverageResolver,extension_transport
from ioscoverage.storage.analysis_state import AnalysisStateStore
from ioscoverage.storage.reports import CoverageReportStore


def verify(output):
    """Use a running disposable producer and only its issued immutable evidence."""
    config=json.loads((output/'config.json').read_bytes());url=urlsplit(config['server_url'])
    if url.hostname!='127.0.0.1' or not (output.parent/'p3-fixture.json').is_file():raise ValueError('disposable fixture only')
    paths=RuntimePaths.from_root(output/'runtime');state=AnalysisStateStore(paths.database);store=CoverageReportStore(paths.analysis_dir,state)
    registry=ProjectRegistry.load(paths.projects_file);definition=registry.projects[0];cycle=config['cycle_id']
    def build(key):
        with sqlite3.connect(paths.database) as db:
            db.row_factory=sqlite3.Row
            result = dict(db.execute('SELECT * FROM builds WHERE id=?',(key,)).fetchone())
            result['manifest'] = json.loads(result.pop('manifest_json'))
            return result
    def request(method,path,body=None,headers=None):
        connection=http.client.HTTPConnection(url.hostname,url.port,timeout=30)
        try:
            connection.request(method,path,body,headers or {'Authorization':'Bearer fixture-operator'})
            response=connection.getresponse();document=json.loads(response.read())
            if response.status not in (200,201,202):raise AssertionError((response.status,document.get('error')))
            return document
        finally:connection.close()
    def upload(metadata,raw):
        metadata=copy.deepcopy(metadata);metadata['run_id']=str(uuid.uuid4());metadata['captured_at']=datetime.now(timezone.utc).isoformat()
        boundary='p3-'+uuid.uuid4().hex;body=bytearray()
        for name,value,filename in [('metadata',json.dumps(metadata).encode(),None),('sha256',hashlib.sha256(raw).hexdigest().encode(),None),('profile',raw,metadata['run_id']+'.exec')]:
            header='--'+boundary+'\r\nContent-Disposition: form-data; name="'+name+'"'
            if filename:header+='; filename="'+filename+'"'
            body.extend((header+'\r\n\r\n').encode());body.extend(value);body.extend(b'\r\n')
        body.extend(('--'+boundary+'--\r\n').encode())
        return request('POST','/api/v1/runs',gzip.compress(body),{'Authorization':'Bearer fixture-run','Content-Type':'multipart/form-data; boundary='+boundary,'Content-Encoding':'gzip'})
    def completed():
        deadline=time.monotonic()+120
        while time.monotonic()<deadline:
            value=state.get_state(cycle)
            if value['status'] in ('succeeded','failed') and value['completed_generation']==value['requested_generation']:return value
            time.sleep(.2)
        raise AssertionError('isolated worker timeout')
    report=store.get_report(cycle);b=build(report['current_build_id']);original=copy.deepcopy(report)
    resolver=MergeRequestCoverageResolver(SimpleNamespace(project_registry=registry),SimpleNamespace(get_build=build),state,store)
    diff=dict(base_sha=b['merge_base_sha'],start_sha=b['target_sha_at_build'],head_sha=b['git_sha'])
    mr_url='https://git.example.test/fixture/android/merge_requests/18'
    def project(refs,version):
        document=dict(cycle=dict(id=cycle),report=resolver._report_document(cycle,store.get_report(cycle),diff),
            analysis=resolver._analysis_document(state.get_state(cycle)),mr=dict(host='git.example.test',project_path='fixture/android',iid='18',canonical_url=mr_url,diff=refs))
        result=resolver._project_presentation(mr_url,version,document,refs)
        snapshot=resolver._presentations[result['presentation_id']][1]
        return result,snapshot
    exact,snapshot=project(diff,'1');assert exact['can_annotate']
    def labels(snapshot):
        return {l['source_text'].split('//')[-1].strip():l['state'] for detail in snapshot['details'].values()
                for l in detail['lines'] if '//' in l.get('source_text','')}
    states=labels(snapshot)
    assert states['kept']=='covered' and states['edited']=='uncovered' and states['partial']=='uncovered'
    assert states['independent']=='covered'  # includes a branch inside the edited method
    assert exact['projection']['summary']['covered']==sum(l['state']=='covered' for d in snapshot['details'].values() for l in d['lines'])
    wrong=resolver._project_presentation(mr_url,'wrong',dict(mr=dict(diff=diff),report=exact['report']),dict(diff,head_sha='f'*40))
    assert not wrong['can_annotate'] and wrong['presentation_id'] is None
    extension=copy.deepcopy(exact)
    if not extension['projection']['strict_match']:
        resolver._extension_categories(extension['projection'])
    extension,headers=extension_transport(extension)
    (output/'extension-presentation.json').write_text(json.dumps(extension,indent=2))
    (output/'extension-headers.json').write_text(json.dumps(headers))
    (output/'presentation.json').write_text(json.dumps(exact,indent=2));(output/'presentation-details.json').write_text(json.dumps(snapshot['details'],indent=2))
    refs=store.get_mr_evidence_references(cycle,report)
    # Corruption affects only that independent source; no original report/input is changed.
    damaged=output/'damaged-analysis';shutil.copytree(paths.analysis_dir,damaged)
    victim=damaged/'android-build'/cycle/refs[0]['build_id']/refs[0]['input_set_sha256']/'line-evidence.json'
    victim.write_bytes(victim.read_bytes()+b'corrupt')
    damaged_evidence=CoverageReportStore(damaged,state).get_mr_evidence(cycle,report,refs)
    assert any(e['payload'] is None for e in damaged_evidence) and any(e['payload'] for e in damaged_evidence)
    # Current page C has no Build. A late Run stays on A and refreshes only independent evidence.
    source=Path(config['repository'])/'app/src/main/java/fixture/History.java';source.write_text('// current page shift\n'+source.read_text())
    subprocess.run(['git','-C',config['repository'],'add',str(source)],check=True)
    subprocess.run(['git','-C',config['repository'],'-c','user.name=Fixture','-c','user.email=fixture@example.test','commit','-qm','C page shift no package'],check=True)
    sha=subprocess.check_output(['git','-C',config['repository'],'rev-parse','HEAD'],text=True).strip()
    request('PATCH','/api/v1/cycles/'+cycle,json.dumps(dict(schema_version=1,head_sha=sha)),{'Authorization':'Bearer fixture-operator','Content-Type':'application/json'})
    with sqlite3.connect(paths.database) as db:
        old_id,text=db.execute('SELECT id,metadata_json FROM runs WHERE build_id!=? LIMIT 1',(b['id'],)).fetchone()
        bad_id,bad_text=db.execute('SELECT id,metadata_json FROM runs WHERE build_id=? LIMIT 1',(b['id'],)).fetchone()
    upload(json.loads(text),(paths.data_dir/'cycles'/cycle/'runs'/old_id/'payload.exec').read_bytes())
    value=completed();assert value['status']=='failed' and value['error_code']=='current_build_not_found'
    assert store.get_report(cycle)==original
    assert len(store.get_mr_evidence_references(cycle,report))>len(refs)
    shifted,shifted_snapshot=project(dict(diff,head_sha=sha),'2')
    assert not shifted['projection']['strict_match'] and labels(shifted_snapshot)['login']=='covered'
    assert resolver._presentations[exact['presentation_id']][1]==snapshot  # issued view immutable
    # Raw wrong-class input is retained and cannot replace formal success.
    from verify_helper_failures import entry
    raw=bytearray((paths.data_dir/'cycles'/cycle/'runs'/bad_id/'payload.exec').read_bytes());position,*_=entry(raw);raw[position]^=1
    receipt=upload(json.loads(bad_text),bytes(raw));failed=completed()
    assert failed['status']=='failed' and failed['error_code']=='android_helper_failed'
    assert (paths.data_dir/'cycles'/cycle/'runs'/receipt['run_id']/'payload.exec').read_bytes()==bytes(raw)
    assert store.get_report(cycle)==original
    # Real report/source GETs use the unchanged existing read policy.
    file=next(f for f in report['files'] if f['repo_relative_path'].endswith('/History.java'))
    for token in ('fixture-operator','fixture-packaging','fixture-run'):
        assert request('GET','/api/v1/cycles/'+cycle+'/report',headers={'Authorization':'Bearer '+token})['current_build_id']==b['id']
        assert request('GET','/api/v1/cycles/'+cycle+'/report/files/'+file['file_id'],headers={'Authorization':'Bearer '+token})['file']['file_id']==file['file_id']
    (output/'projection-gate.json').write_text(json.dumps(dict(exact_ref=exact,shifted=shifted,wrong_refs_rejected=True,
        late_old_run_independent=True,failed_input_preserved=True,formal_unchanged=True,counts_match_details=True),indent=2))
    print('Exact refs, no-current late Run, local corruption, immutable cache, bad exec and real report/source HTTP passed.')
