"""Exercise the real runtime/queue on a JVM with only Android platform APIs stubbed.

These tests do not model Android UI/lifecycle or directory fsync durability.
They use real serial executors, queue files, gzip HTTP and strict receipts.
"""

from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest


STUBS = {
    'android/content/Context.java': '''package android.content;
public class Context {
 public static final int MODE_PRIVATE=0; public static final String ACTIVITY_SERVICE="activity";
 public Object getSystemService(String name){throw new UnsupportedOperationException();}
 public SharedPreferences getSharedPreferences(String name,int mode){throw new UnsupportedOperationException();}
}''',
    'android/content/SharedPreferences.java': '''package android.content;
public interface SharedPreferences {
 String getString(String key,String fallback); Editor edit();
 interface Editor { Editor putString(String key,String value); Editor remove(String key); boolean commit(); }
}''',
    'android/content/Intent.java': '''package android.content;
public class Intent { public Intent(Context context,Class<?> type){} }''',
    'android/content/res/AssetManager.java': '''package android.content.res;
public class AssetManager {
 private final java.io.File root; public AssetManager(java.io.File root){this.root=root;}
 public java.io.InputStream open(String name)throws java.io.IOException{return new java.io.FileInputStream(new java.io.File(root,name));}
}''',
    'android/app/Activity.java': '''package android.app;
public class Activity extends android.content.Context { public void startActivity(android.content.Intent intent){} }''',
    'android/app/ActivityManager.java': '''package android.app;
public class ActivityManager {
 public static class RunningAppProcessInfo { public int pid=1; public String processName="fixture.runtime"; }
 public java.util.List<RunningAppProcessInfo> getRunningAppProcesses(){return java.util.Collections.singletonList(new RunningAppProcessInfo());}
}''',
    'android/app/Application.java': '''package android.app;
public class Application extends android.content.Context {
 private final java.io.File root; private final java.util.Map<String,String> values=new java.util.HashMap<>();
 public Application(java.io.File root){this.root=root;}
 public String getPackageName(){return "fixture.runtime";}
 public java.io.File getNoBackupFilesDir(){return root;}
 public android.content.res.AssetManager getAssets(){return new android.content.res.AssetManager(root);}
 public Object getSystemService(String name){return new ActivityManager();}
 public android.content.SharedPreferences getSharedPreferences(String name,int mode){
  return new android.content.SharedPreferences(){
   public String getString(String key,String fallback){return values.getOrDefault(key,fallback);}
   public Editor edit(){return new Editor(){
    public Editor putString(String key,String value){values.put(key,value);return this;}
    public Editor remove(String key){values.remove(key);return this;} public boolean commit(){return true;}
   };}
  };
 }
 public void registerActivityLifecycleCallbacks(ActivityLifecycleCallbacks value){}
 public interface ActivityLifecycleCallbacks {
  void onActivityStarted(Activity a); void onActivityStopped(Activity a); void onActivityCreated(Activity a,android.os.Bundle b);
  void onActivityResumed(Activity a); void onActivityPaused(Activity a); void onActivitySaveInstanceState(Activity a,android.os.Bundle b);
  void onActivityDestroyed(Activity a);
 }
}''',
    'android/os/Bundle.java': 'package android.os; public class Bundle {}',
    'android/os/Process.java': 'package android.os; public class Process { public static int myPid(){return 1;} }',
    'android/system/OsConstants.java': 'package android.system; public class OsConstants { public static final int O_RDONLY=0; }',
    'android/system/Os.java': '''package android.system;
public class Os {
 public static java.io.FileDescriptor open(String path,int flags,int mode){return new java.io.FileDescriptor();}
 public static void fsync(java.io.FileDescriptor fd){} public static void close(java.io.FileDescriptor fd){}
}''',
    'platform/coverage/runtime/CoverageConsoleActivity.java': 'package platform.coverage.runtime; public class CoverageConsoleActivity {}',
}

AGENT = {
    'org/jacoco/agent/rt/IAgent.java': '''package org.jacoco.agent.rt;
public interface IAgent { String getVersion(); byte[] getExecutionData(boolean reset); }''',
    'org/jacoco/agent/rt/RT.java': '''package org.jacoco.agent.rt;
public class RT {
 public static String version="old-fixture-version";
 public static IAgent getAgent(){return new Agent();}
 public static class Agent implements IAgent {
  public String getVersion(){return version;}
  public byte[] getExecutionData(boolean reset){if(reset)throw new AssertionError("reset probes");return new byte[]{1,(byte)0xc0,(byte)0xc0,0x10,7,0};}
 }
}''',
}


class RuntimeConsoleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='coverage-runtime-jvm-')
        cls.root = Path(cls.temp.name)
        java_home = Path(os.environ['JAVA_HOME']) if os.environ.get('JAVA_HOME') else None
        cls.java = str(java_home / 'bin/java') if java_home else shutil.which('java')
        javac = str(java_home / 'bin/javac') if java_home else shutil.which('javac')
        jar = os.environ.get('COVERAGE_TEST_JSON_JAR')
        jars = list((Path.home() / '.gradle/caches/modules-2/files-2.1/org.json/json/20240303').glob('*/json-20240303.jar'))
        if not jar and not jars:
            raise RuntimeError('Set COVERAGE_TEST_JSON_JAR to the org.json 20240303 test dependency')
        cls.jar = jar or str(jars[0])
        sdk = Path(__file__).resolve().parents[2]
        sources = []
        for name, content in STUBS.items():
            path = cls.root / 'stubs' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
            sources.append(str(path))
        for name in ['CoverageRuntime', 'CoverageConsoleState', 'CoverageServerConfiguration',
                     'CoverageProbeClient', 'DurableQueue', 'QueueFiles', 'RunUploader']:
            sources.append(str(sdk / 'runtime/src/main/java/platform/coverage/runtime' / (name + '.java')))
        sources.append(str(Path(__file__).parent / 'runtime_jvm/RuntimeConsoleHarness.java'))
        cls.classes = cls.root / 'classes'
        subprocess.run([javac, '-cp', cls.jar, '-d', str(cls.classes), *sources], check=True, capture_output=True)
        agent_sources = []
        for name, content in AGENT.items():
            path = cls.root / 'agent-sources' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
            agent_sources.append(str(path))
        cls.agent = cls.root / 'agent'
        subprocess.run([javac, '-d', str(cls.agent), *agent_sources], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def run_case(self, mode, agent=False):
        parts = [str(self.classes), self.jar] + ([str(self.agent)] if agent else [])
        result = subprocess.run([self.java, '-cp', os.pathsep.join(parts),
                                 'platform.coverage.runtime.RuntimeConsoleHarness', mode, str(self.root / ('case-' + mode))],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_agent_preserves_console_recovery_upload(self):
        self.run_case('missing')

    def test_wrong_agent_preserves_console_recovery_upload(self):
        self.run_case('wrong', agent=True)

    def test_upload_preparation_failure_updates_sanitized_public_status(self):
        self.run_case('preparation', agent=True)

    def test_callbacks_update_counts_without_rereading_historical_receipts(self):
        self.run_case('counts')

    def test_lifecycle_snapshots_increment_owner_counts(self):
        self.run_case('snapshots', agent=True)


if __name__ == '__main__':
    unittest.main()
