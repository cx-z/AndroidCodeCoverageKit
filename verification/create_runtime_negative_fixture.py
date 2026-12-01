"""Source-only SDK unavailable controls, deliberately outside the distribution gate.

Neither APK is an instrumented Build or a formal analysis fixture. They exercise
the real AAR with no agent or an actual older agent; no fake exec is produced.
Only the specified new temporary project is written, never the host checkout.
"""

import argparse
import json
from pathlib import Path
import uuid

PLATFORM = Path(__file__).resolve().parents[2]


def create(output):
    output.mkdir(mode=0o700,parents=True,exist_ok=False)
    (output/'settings.gradle').write_text("pluginManagement { repositories { google(); mavenCentral(); gradlePluginPortal() } }\ndependencyResolutionManagement { repositories { google(); mavenCentral() } }\nrootProject.name='sdk-unavailable-controls'\n")
    aar = PLATFORM/'android_sdk/runtime/build/outputs/aar/coverage-runtime-debug.aar'
    (output/'build.gradle').write_text("""plugins { id 'com.android.application' version '8.10.1' }
android {
 namespace 'coverage.fixture.unavailable'; compileSdk 35
 defaultConfig { applicationId 'coverage.fixture.unavailable'; minSdk 21; targetSdk 35; versionCode 1; versionName '1' }
 compileOptions { sourceCompatibility JavaVersion.VERSION_1_8; targetCompatibility JavaVersion.VERSION_1_8 }
 flavorDimensions 'agent'
 productFlavors { missing { dimension 'agent'; applicationIdSuffix '.missing' }; wrong { dimension 'agent'; applicationIdSuffix '.wrong' } }
 buildTypes { wrongAgent { initWith debug; debuggable true; enableAndroidTestCoverage = true; matchingFallbacks = ['debug'] } }
 testCoverage { jacocoVersion = '0.8.13' }
}
dependencies {
 implementation files('%s')
 wrongImplementation 'org.jacoco:org.jacoco.agent:0.8.13:runtime'
}
""" % str(aar))
    source = output/'src/main/java/coverage/fixture/unavailable';source.mkdir(parents=True)
    # Test-only bootstrap of the real old agent before providers. It creates no
    # probe entry and never calls getExecutionData: SDK must reject the version.
    (source/'App.java').write_text('''package coverage.fixture.unavailable;
public final class App extends android.app.Application {
 public App() {
  try {
   System.setProperty("jacoco-agent.output","none");
   java.lang.reflect.Method init = Class.forName("org.jacoco.agent.rt.internal_0e20598.Offline").getDeclaredMethod("getRuntimeData");
   init.setAccessible(true); init.invoke(null);
  } catch (ClassNotFoundException missing) {
   // Missing flavor deliberately has no agent.
  } catch (Exception failure) { throw new IllegalStateException("negative agent bootstrap failed",failure); }
 }
}
''')
    (source/'MainActivity.java').write_text('''package coverage.fixture.unavailable;
public final class MainActivity extends android.app.Activity {
 @Override public void onCreate(android.os.Bundle state) {
  super.onCreate(state);
  platform.coverage.runtime.CoverageRuntime sdk = platform.coverage.runtime.CoverageRuntime.install(getApplication());
  android.widget.Button status = new android.widget.Button(this);
  status.setText("SDK STATUS");
  status.setOnClickListener(v -> status.setText(sdk.status()));
  setContentView(status);
 }
}
''')
    (output/'src/main/AndroidManifest.xml').write_text('''<manifest xmlns:android="http://schemas.android.com/apk/res/android"><application android:name=".App" android:theme="@android:style/Theme.Material.Light.NoActionBar"><activity android:name=".MainActivity" android:exported="true"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity></application></manifest>''')
    for flavor in ('missing','wrong'):
        assets=output/('src/'+flavor+'/assets/coverage');assets.mkdir(parents=True)
        metadata=dict(schema_version=2,platform='android',coverage_engine='jacoco',process_scope='main',jacoco_version='0.8.16',
            application_id='coverage.fixture.unavailable.'+flavor,build_id=str(uuid.uuid4()),cycle_id=str(uuid.uuid4()),
            server_url='http://127.0.0.1:1',run_upload_token='unavailable-control-only',variant='wrongWrongAgent' if flavor=='wrong' else 'missingDebug')
        (assets/'build.json').write_text(json.dumps(metadata))
    print('Created SDK unavailable controls at',output)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    create(p.parse_args().output.resolve())
