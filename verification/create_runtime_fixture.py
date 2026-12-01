"""Create a disposable source-only Activity fixture for the actual SDK/build pipeline.

Only the new temporary repository receives fixture commits. Production metadata,
runtime dependency and artifacts are supplied by the real prepare/build tool.
"""

import argparse
from pathlib import Path
import shutil
import subprocess

PLATFORM = Path(__file__).resolve().parents[2]


def create(output):
    output = output.resolve()
    if output.exists():
        raise ValueError('fixture destination already exists')
    shutil.copytree(PLATFORM / 'android_sdk/p0/fixture',output,
                    ignore=shutil.ignore_patterns('build','.gradle','.kotlin'))
    script = output / 'app/build.gradle'
    script.write_text(script.read_text().replace("applicationId 'coverage.fixture.p0'","applicationId 'coverage.fixture.p2'"))
    manifest = output / 'app/src/main/AndroidManifest.xml'
    manifest.write_text(manifest.read_text().replace('<application','<application android:usesCleartextTraffic="true"'))
    activity = output / 'app/src/main/java/coverage/fixture/MainActivity.kt'
    text = activity.read_text().replace('private var sequence = 0',
        'private var sequence = 0\n    private lateinit var sdk: platform.coverage.runtime.CoverageRuntime')
    text = text.replace('val layout = LinearLayout(this)',
        'sdk = platform.coverage.runtime.CoverageRuntime.install(application)\n        val layout = LinearLayout(this)')
    text = text.replace('button("Snapshot") { snapshot() }',
        'button("SDK upload") { sdk.upload() }\n        button("SDK status") { status.text = sdk.status() }')
    activity.write_text(text)
    def git(*args):
        subprocess.run(['git','-C',str(output),*args],check=True,capture_output=True)
    git('init','-q')
    git('add','.')
    git('-c','user.name=Coverage Fixture','-c','user.email=fixture@example.test','commit','-qm','fixed SDK Activity fixture')
    print('Created source-only temporary SDK fixture:',output)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    create(p.parse_args().output)
