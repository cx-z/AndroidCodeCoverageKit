"""Real host prepare/build/register gates against a new isolated server and Cycle.

No repacking, production credentials, real registry writes, remote messages or
Git mutations. The optional live service receives explicitly authorized device
uploads after the distribution gate. End it with SIGTERM after verification.
"""

import argparse
import json
import logging
import os
from pathlib import Path
import signal
import sys
import threading
import time
import uuid
from urllib.parse import urlsplit

PLATFORM = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(PLATFORM / 'server'),str(PLATFORM / 'android_sdk/build_tool')]
from coverage_android.__main__ import prepare,build,finalize,register
from coverage_android.identity import git,durable_json
from ioscoverage.projects import ProjectRegistry
from ioscoverage.runtime import RuntimePaths
from ioscoverage.server.bootstrap import create_server
from ioscoverage.integrations.gitlab_mr import GitLabMRClient
from ioscoverage.lifecycle.runtime_lock import RuntimeProcessLock
from http_faults import install as install_faults


def run(args):
    if not args.resume:
        args.output.mkdir(mode=0o700,parents=True,exist_ok=False)
    repository = args.repository.resolve()
    sha = git(repository,'rev-parse','HEAD').decode().strip()
    target = git(repository,'rev-parse',args.target_ref+'^{commit}').decode().strip()
    base = git(repository,'merge-base',sha,target).decode().strip()
    registry = ProjectRegistry.from_document(dict(schema_version=2,projects=[dict(project='host-android-fixture',
        display_name='Host Android Fixture',repository_path=str(repository),gitlab=dict(host=args.gitlab_host,project_path=args.gitlab_project),
        platform='android',coverage_engine='jacoco',allowed_application_ids=[args.application_id])]))
    paths = RuntimePaths.from_root(args.output / 'runtime')
    paths.prepare_directories()
    durable_json(paths.projects_file,registry.to_document())
    durable_json(paths.root / 'config/android_analysis.json',dict(java=str(args.jdk.resolve() / 'bin/java'),helper_home=str(PLATFORM / 'android_sdk/helper/build/install/android-coverage-helper')))
    logger = logging.getLogger('host-fixture')
    logger.addHandler(logging.NullHandler())
    logger.propagate = False
    done = threading.Event()
    signal.signal(signal.SIGTERM,lambda *_:done.set())
    signal.signal(signal.SIGINT,lambda *_:done.set())
    with RuntimeProcessLock(paths.server_lock) as lease:
        previous = json.loads((args.output / 'config.json').read_bytes()) if args.resume else None
        port = urlsplit(previous['server_url']).port if previous else 0
        gitlab_client = GitLabMRClient(args.gitlab_token_file,registry) if args.gitlab_token_file else None
        server = create_server('127.0.0.1',port,'fixture-operator',paths,registry,packaging_token='fixture-packaging',
            run_upload_token='fixture-run',enable_repository_sync=False,runtime_process_lock=lease,logger=logger,
            gitlab_mr_client=gitlab_client,anonymous_read=bool(args.mr_iid))
        install_faults(server,args.output,done)
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            cycle_id = previous['cycle_id'] if previous else str(uuid.uuid4())
            if not previous:
                with server.config.coverage_store._database() as db:
                    db.execute("INSERT INTO coverage_cycles VALUES (?,1,'host-android-fixture',NULL,NULL,?,?,?,'active','fixture','fixture')",(cycle_id,args.target_ref,base,sha))
            if args.mr_iid:
                with server.config.coverage_store._database() as db:
                    db.execute("UPDATE coverage_cycles SET mr_iid=?,mr_url=? WHERE id=?",(str(args.mr_iid),
                        'https://'+args.gitlab_host+'/'+args.gitlab_project+'/merge_requests/'+str(args.mr_iid),cycle_id))
            origin = 'http://127.0.0.1:'+str(server.server_port)
            config = args.output / 'config.json'
            if not previous:
                durable_json(config,dict(repository=str(repository),server_url=origin,cycle_id=cycle_id,target_ref=args.target_ref,
                app_project=':app',variant=args.variant,application_id=args.application_id,version_name=args.version_name,
                version_code=args.version_code,toolchain=dict(agp='8.10.1',gradle='8.13',kotlin='1.8.10',jdk='21')))
            os.environ['COVERAGE_PACKAGING_TOKEN'] = 'fixture-packaging'
            os.environ['COVERAGE_RUN_UPLOAD_TOKEN'] = 'fixture-run'
            os.environ['JAVA_HOME'] = str(args.jdk.resolve())
            work = args.output / 'work'
            if not args.resume:
                print('Preparing fixed host source identity',flush=True)
                prepare(argparse.Namespace(work=work,config=config))
                print('Building selected host variant',flush=True)
                build(argparse.Namespace(work=work,gradle=args.gradle,java=args.jdk / 'bin/java',helper=PLATFORM / 'android_sdk/helper/build/install/android-coverage-helper'))
            elif not (work / 'manifest.json').exists():
                print('Resuming validation of frozen compiler/APK outputs',flush=True)
                finalize(argparse.Namespace(work=work,java=args.jdk / 'bin/java',helper=PLATFORM / 'android_sdk/helper/build/install/android-coverage-helper'))
            destination = args.output / 'distribution'
            if not args.serve_only:
                print('Registering and GET/APK-verifying exact artifacts',flush=True)
                destination = args.output / ('resume-distribution-'+uuid.uuid4().hex if destination.exists() else 'distribution')
                register(argparse.Namespace(work=work,apksigner=args.apksigner,distribution=destination))
            manifest = json.loads((work / 'manifest.json').read_bytes())
            durable_json(args.output / 'ready.json',dict(port=server.server_port,cycle_id=cycle_id,build_id=manifest['build_id'],apk=str(destination / 'app.apk')))
            print('Verified host distribution ready; isolated server waiting for explicit device upload',flush=True)
            done.wait(args.serve_seconds)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--repository',type=Path,required=True)
    p.add_argument('--target-ref',required=True)
    p.add_argument('--variant',required=True)
    p.add_argument('--application-id',required=True)
    p.add_argument('--version-name',required=True)
    p.add_argument('--version-code',type=int,required=True)
    p.add_argument('--gradle',type=Path,required=True)
    p.add_argument('--jdk',type=Path,required=True)
    p.add_argument('--apksigner',type=Path,required=True)
    p.add_argument('--serve-seconds',type=int,default=1800)
    p.add_argument('--resume',action='store_true',help='Resume only a stopped disposable test service and frozen outputs')
    p.add_argument('--serve-only',action='store_true',help='With --resume, serve previously registered immutable inputs without rebuilding/rebinding')
    p.add_argument('--gitlab-host',default='git.example.test')
    p.add_argument('--gitlab-project',default='fixture/android')
    p.add_argument('--mr-iid',type=int,help='Bind a real read-only MR in this disposable runtime')
    p.add_argument('--gitlab-token-file',type=Path,help='Existing owner-only read-only credential; never logged')
    args = p.parse_args()
    if args.serve_only and not args.resume:
        p.error('--serve-only requires --resume')
    args.output = args.output.resolve()
    os.chdir(PLATFORM / 'server')
    run(args)
