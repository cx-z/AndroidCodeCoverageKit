"""Own a fresh disposable real-APK two-Build P3 pipeline and stop only its own service."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from create_runtime_fixture import create,PLATFORM
from verify_graph_history import SOURCE
from verify_history_pipeline import verify


def run(args):
    root=args.output.resolve()
    if root.exists() or root.parent!=Path('/private/tmp'):
        raise ValueError('new direct /private/tmp output required')
    root.mkdir(mode=0o700)
    (root/'p3-fixture.json').write_text(json.dumps(dict(kind='android-p3-fixture')))
    source=root/'source';create(source)
    base=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()
    file=source/'app/src/main/java/fixture/History.java';file.parent.mkdir();file.write_text(SOURCE)
    subprocess.run(['git','-C',str(source),'add','.'],check=True)
    subprocess.run(['git','-C',str(source),'-c','user.name=Fixture','-c','user.email=fixture@example.test','commit','-qm','A graph fixture'],check=True)
    output=root/'pipeline'
    command=[sys.executable,str(PLATFORM/'android_sdk/verification/serve_host_pipeline.py'),'--output',str(output),'--repository',str(source),
        '--target-ref',base,'--variant','primaryDebug','--application-id','coverage.fixture.p2','--version-name','1','--version-code','1',
        '--jdk',str(args.java.parent.parent),'--gradle',str(args.gradle),'--apksigner',str(args.apksigner),'--serve-seconds','3600']
    with (root/'server.log').open('wb') as log:
        process=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            end=time.monotonic()+300
            while not (output/'ready.json').is_file():
                if process.poll() is not None:raise AssertionError('isolated build/service failed; inspect private server.log')
                if time.monotonic()>end:raise AssertionError('APK build readiness timeout')
                time.sleep(.2)
            verify(argparse.Namespace(output=output,java=args.java,gradle=args.gradle,apksigner=args.apksigner))
            from verify_p3_projection import verify as projection
            projection(output)
            print('P3 pipeline and projection checks complete; browser fixture inputs ready.',flush=True)
        finally:
            process.terminate()
            try:process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=10)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--java',type=Path,required=True);p.add_argument('--gradle',type=Path,required=True);p.add_argument('--apksigner',type=Path,required=True)
    run(p.parse_args())
