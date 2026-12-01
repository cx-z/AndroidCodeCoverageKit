"""Exercise P1 HTTP with signed fixture APK bytes and the production worker.

Consumes existing P0 build outputs; generates only isolated Git/runtime/signing
fixtures below --output. It never installs an APK or touches a deployed server.
This is a registration verifier, not the T08 build plugin or the T09 SDK.
"""
import argparse
import hashlib
import http.client
import io
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid
from zipfile import ZipFile

PLATFORM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLATFORM / "server"))
from ioscoverage.projects import ProjectRegistry
from ioscoverage.runtime import RuntimePaths
from ioscoverage.server.bootstrap import create_server
from ioscoverage.storage.android_class import class_identity, jacoco_class_id
from ioscoverage.storage.android_dex import defined_classes
from ioscoverage.storage.android_agp_policy import exclusion_reason
from ioscoverage.lifecycle.runtime_lock import RuntimeProcessLock


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def command(args, **kwargs):
    return subprocess.run(list(map(str, args)), check=True, capture_output=True, **kwargs).stdout


def multipart(text, files):
    """Produces the existing bounded multipart contract, without credentials in bodies."""
    boundary = 'p1-registration-fixture'
    result = []
    for name, raw in text.items():
        result.append(('--' + boundary + '\r\nContent-Disposition: form-data; name="' + name + '"\r\n\r\n').encode() + raw + b'\r\n')
    for name, (filename, raw) in files.items():
        result.append(('--' + boundary + '\r\nContent-Disposition: form-data; name="' + name + '"; filename="' + filename + '"\r\nContent-Type: application/octet-stream\r\n\r\n').encode() + raw + b'\r\n')
    return b''.join(result) + ('--' + boundary + '--\r\n').encode(), 'multipart/form-data; boundary=' + boundary


def prepare(args):
    """Binds real compiler outputs and their pre/post source digests to fixed test Git."""
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    fixture = PLATFORM / 'android_sdk/p0/fixture'
    original = fixture / 'app/build/outputs/apk/primary/debug/app-primary-debug.apk'
    archive = fixture / 'app/build/p0/primaryDebug/report-classes'
    inventory = json.loads((archive.parent / 'module-inputs.json').read_text())
    repository = output / 'repository'
    repository.mkdir()
    owners = {}
    source_records = {}
    roots = []
    for module in inventory['modules']:
        root_id = module['source_root_id']
        roots.append(dict(source_root_id=root_id, kind='main', commit=None, gitlink_path=None))
        for directory in map(Path, module['classes']):
            for path in directory.rglob('*.class'):
                name = path.relative_to(directory).as_posix()[:-6]
                assert name not in owners
                owners[name] = (module, path)
        for snapshot in module['source_digests']:
            for filename, sha in snapshot.items():
                path = Path(filename)
                assert digest(path.read_bytes()) == sha, 'source changed since compilation'
                source_root = next(Path(r) for r in module['sources'] if path.is_relative_to(Path(r)))
                relative = root_id + '/' + path.relative_to(source_root).as_posix()
                destination = repository / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(path.read_bytes())
                source_records[filename] = dict(source_root_id=root_id, path=relative, archive_path='sources/' + relative, sha256=sha, module_id=module['module_id'])
    command(['git','init','-q',repository])
    command(['git','-C',repository,'add','.'])
    command(['git','-C',repository,'-c','user.name=P1 Fixture','-c','user.email=fixture@example.test','commit','-qm','fixed fixture source'])
    sha = command(['git','-C',repository,'rev-parse','HEAD']).decode().strip()
    for root in roots:
        root['commit'] = sha
    sources = dict(schema_version=1, roots=roots, files=sorted(source_records.values(), key=lambda f:f['path']))
    # Independently derive expected probe counts with the locked P0 JaCoCo helper.
    evidence = output / 'class-evidence.tsv'
    with evidence.open('wb') as stream:
        subprocess.run([str(args.jdk / 'bin/java'), '-cp', str(fixture / 'helper/build/install/helper/lib/*'), 'coverage.helper.ClassEvidence', str(archive)], stdout=stream, stderr=subprocess.PIPE, check=True, timeout=120)
    probes = {}
    for line in evidence.open():
        if line.startswith('C\t'):
            fields = line.rstrip('\n').split('\t')
            probes[fields[1]] = int(fields[5])
    entries = {}
    classes = []
    for path in sorted(archive.rglob('*.class')):
        raw = path.read_bytes(); name, sourcefile = class_identity(raw)
        identity = dict(name=name, archive_path='classes/' + name + '.class', sha256=digest(raw), compiler_path='compiler/' + name + '.class', compiler_sha256=digest(raw), module_id='external:precompiled', source_root_id=None, source_path=None, source_status='external/no_source', class_id=str(jacoco_class_id(raw)), probe_count=probes[name])
        if exclusion_reason(name, "8.10.1"):
            identity["probe_count"] = 0
        compiler = raw
        if name in owners:
            module, compiled = owners[name]
            compiler = compiled.read_bytes()
            assert compiler == raw, 'fixture unexpectedly has host transforms'
            package = name.rsplit('/',1)[0]
            candidates = [Path(r) / package / sourcefile for r in module['sources'] if (Path(r) / package / sourcefile).is_file()]
            assert len(candidates) == 1
            source = source_records[str(candidates[0])]
            identity.update(module_id=module['module_id'], source_root_id=source['source_root_id'], source_path=source['path'], source_status='bound')
        classes.append(identity)
        entries[identity['archive_path']] = raw
        entries[identity['compiler_path']] = compiler
    for source in sources['files']:
        entries[source['archive_path']] = (repository / source['path']).read_bytes()
    entries['source-index.json'] = encoded(sources)
    entries['class-index.json'] = encoded(dict(schema_version=1, classes=classes))
    with ZipFile(original) as apk:
        packaged = {n:v for filename in apk.namelist() if filename.startswith('classes') and filename.endswith('.dex') for n,v in defined_classes(apk.read(filename), True).items()}
    names = {c['name'] for c in classes}
    generated = []
    for name in sorted(set(packaged) - names):
        if name.startswith('org/jacoco/agent/rt/'):
            continue
        origin = name.split('$$ExternalSynthetic')[0]
        assert origin in names and origin != name, 'unsupported D8 synthetic shape'
        generated.append(dict(name=name, origin=origin))
    cycle_id, build_id = str(uuid.uuid4()), str(uuid.uuid4())
    manifest = dict(schema_version=2, platform='android', coverage_engine='jacoco', build_id=build_id, cycle_id=cycle_id, git_sha=sha, target_sha_at_build=sha, merge_base_sha=sha, application_id='coverage.fixture.p0', variant='primaryDebug', version_name='1', version_code=1, jacoco_version='0.8.16', process_scope='main', scope_policy='all-packaged-v1', toolchain=dict(agp='8.10.1', gradle='8.13', kotlin='1.8.10', jdk='21'), artifacts={})
    chain = dict(schema_version=1, build_id=build_id, variant='primaryDebug', modules=sorted({c['module_id'] for c in classes}), source_before_sha256=digest(entries['source-index.json']), source_after_sha256=digest(entries['source-index.json']), transforms={}, dex_generated=generated, instrumentation_exclusions={c["name"]: reason for c in classes for reason in [exclusion_reason(c["name"], "8.10.1")] if reason})
    entries['build-chain.json'] = encoded(chain)
    bundle_path = output / 'analysis_bundle.zip'
    with ZipFile(bundle_path,'w') as bundle:
        for name, raw in entries.items():
            bundle.writestr(name,raw)
    metadata = {k:v for k,v in manifest.items() if k not in ('toolchain','scope_policy','artifacts')}
    unsigned = output / 'unsigned.apk'
    with ZipFile(original) as apk, ZipFile(unsigned,'w') as updated:
        for name in apk.namelist():
            if not name.startswith('META-INF/') and name != 'assets/coverage/build.json':
                updated.writestr(name,apk.read(name))
        updated.writestr('assets/coverage/build.json',encoded(metadata))
    env = dict(os.environ, JAVA_HOME=str(args.jdk))
    key = output / 'fixture-signing.p12'
    command([args.jdk / 'bin/keytool','-genkeypair','-keystore',key,'-storepass','fixture-only','-keypass','fixture-only','-alias','fixture','-dname','CN=Local Fixture','-keyalg','RSA','-validity','2'],env=env)
    aligned = output / 'aligned.apk'; signed = output / 'app.apk'
    command([args.build_tools / 'zipalign','-f','4',unsigned,aligned])
    command([args.build_tools / 'apksigner','sign','--ks',key,'--ks-pass','pass:fixture-only','--key-pass','pass:fixture-only','--out',signed,aligned],env=env)
    command([args.build_tools / 'apksigner','verify',signed],env=env)
    return output, repository, manifest, bundle_path, signed, sha, generated


def verify(args):
    """Registers through real HTTP and checks explicit production worker failure."""
    output, repository, manifest, bundle, apk, sha, generated = prepare(args)
    registry = ProjectRegistry.from_document(dict(schema_version=2, projects=[dict(project='fixture-android',display_name='Fixture Android',repository_path=str(repository),gitlab=dict(host='git.example.test',project_path='fixture/android'),platform='android',coverage_engine='jacoco',allowed_application_ids=['coverage.fixture.p0'])]))
    paths = RuntimePaths.from_root(output / 'runtime'); paths.prepare_directories()
    logger = logging.getLogger('p1-verification'); logger.addHandler(logging.NullHandler()); logger.propagate=False
    with RuntimeProcessLock(paths.server_lock) as lease:
        server = create_server('127.0.0.1',0,'fixture-operator',paths,registry,packaging_token='fixture-packaging',run_upload_token='fixture-run',enable_repository_sync=False,runtime_process_lock=lease,logger=logger)
        thread = threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        def request(method,path,body=b'',content_type='application/json',token='fixture-packaging'):
            connection = http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=60)
            connection.request(method,path,body,{'Authorization':'Bearer '+token,'Content-Type':content_type})
            response=connection.getresponse(); result=json.loads(response.read()); status=response.status;connection.close()
            return status,result
        try:
            # Prepared APK metadata pins a test Cycle, inserted only in this new fixture DB.
            with server.config.coverage_store._database() as db:
                db.execute("INSERT INTO coverage_cycles VALUES (?,1,'fixture-android',NULL,NULL,'main',?,?,'active','fixture','fixture')",(manifest['cycle_id'],sha,sha))
            files={role:('app.apk' if role=='apk' else 'analysis_bundle.zip',path.read_bytes()) for role,path in (('apk',apk),('analysis_bundle',bundle))}
            manifest['artifacts']={role:dict(filename=name,size=len(raw),sha256=digest(raw)) for role,(name,raw) in files.items()}
            body,kind=multipart({'manifest':encoded(manifest)},files)
            status,result=request('POST','/api/v1/builds',body,kind)
            assert status==201,(status,result)
            status,replay=request('POST','/api/v1/builds',body,kind)
            assert status==200 and replay['idempotent_replay'],(status,replay)
            metadata=dict(schema_version=2,platform='android',profile_format='jacoco_exec',application_id='coverage.fixture.p0',variant='primaryDebug',jacoco_version='0.8.16',run_id=str(uuid.uuid4()),cycle_id=manifest['cycle_id'],build_id=manifest['build_id'],device_id=str(uuid.uuid4()),process_id=1,launch_id=str(uuid.uuid4()),captured_at='2026-01-01T00:00:00Z')
            execution=args.execution.read_bytes()
            body,kind=multipart({'metadata':encoded(metadata),'sha256':digest(execution).encode()},{'profile':(metadata['run_id']+'.exec',execution)})
            status,receipt=request('POST','/api/v1/runs',body,kind,'fixture-run')
            assert status==201,(status,receipt)
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                state=server.config.analysis_state_store.get_state(manifest['cycle_id'])
                if state['status']=='failed':break
                time.sleep(.05)
            assert state['error_code']=='android_analysis_not_available',state
            assert state['requested_generation']==1,state
            status,replay=request('POST','/api/v1/runs',body,kind,'fixture-run')
            assert status==200 and replay['idempotent_replay']
            assert server.config.analysis_state_store.get_state(manifest['cycle_id'])['requested_generation']==1
            with ZipFile(bundle) as archive:
                indexed_classes = json.loads(archive.read('class-index.json'))['classes']
                indexed_sources = json.loads(archive.read('source-index.json'))['files']
            evidence=dict(apk_sha256=digest(apk.read_bytes()),bundle_sha256=digest(bundle.read_bytes()),exec_sha256=digest(execution),source_modules=len({c["module_id"] for c in indexed_classes if c["source_status"]=="bound"}),source_snapshots=len(indexed_sources),archive_classes=len(indexed_classes),dex_generated=len(generated),receipt=receipt,worker_error=state['error_code'],generation=state['requested_generation'],signed_apk_verified=True)
            (output/'evidence.json').write_bytes(encoded(evidence))
            print(json.dumps({k:v for k,v in evidence.items() if k!='receipt'},indent=2))
        finally:
            server.shutdown();server.server_close();thread.join(5)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--jdk',type=Path,required=True)
    parser.add_argument('--build-tools',type=Path,required=True)
    parser.add_argument('--execution',type=Path,required=True)
    args = parser.parse_args()
    for field in ("output", "jdk", "build_tools", "execution"):
        setattr(args, field, getattr(args, field).resolve())
    os.chdir(PLATFORM / "server")
    verify(args)
