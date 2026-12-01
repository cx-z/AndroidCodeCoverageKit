"""Real generic ASM-budget regression, reproducible derivative and optional byte comparison."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

PLATFORM = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(PLATFORM/'server'),str(PLATFORM/'android_sdk/build_tool')]
from ioscoverage.analysis.android.toolchain import verify_helper
from ioscoverage.storage.android_dex import defined_classes
from coverage_android.identity import durable_json


def verify(args):
    """Use actual JVM/D8/exec/report bytes; all writable artifacts stay in a new directory."""
    output = args.output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    home = args.helper.resolve()
    manifest = verify_helper(home)
    profile = manifest['profile']
    upstream = home/'upstream/org.jacoco.core-0.8.16.jar'
    libraries = [home/'lib'/name for name in manifest['jars']]
    derived_cp = os.pathsep.join(map(str,libraries))
    upstream_cp = os.pathsep.join(map(str,[upstream]+[p for p in libraries if p.name != profile['patched_core_filename']]))

    def run(label,command,success=True,env=None):
        environment = dict(os.environ) if env is None else dict(env)
        environment['JAVA_HOME'] = str(args.java.parent.parent)
        result = subprocess.run(list(map(str,command)),capture_output=True,timeout=180,env=environment)
        (output/(label+'.stdout')).write_bytes(result.stdout)
        (output/(label+'.stderr')).write_bytes(result.stderr)
        if success != (result.returncode == 0):
            raise AssertionError(label+': unexpected exit '+str(result.returncode))
        return result

    for label,tz in [('utc','UTC'),('shanghai','Asia/Shanghai')]:
        env = dict(os.environ,TZ=tz)
        jar = output/(label+'.jar')
        run(label,[args.java,'-cp',derived_cp,'platform.coverage.EngineBudgetPatch',upstream,jar],env=env)
        if hashlib.sha256(jar.read_bytes()).hexdigest() != profile['patched_core_sha256']:
            raise AssertionError('derivative is not reproducible')
    with zipfile.ZipFile(upstream) as before,zipfile.ZipFile(output/'utc.jar') as after:
        changed = [n for n in before.namelist() if before.read(n) != after.read(n)]
        if changed != ['org/jacoco/core/instr/Instrumenter$1.class'] or set(after.namelist())-set(before.namelist()) != {'META-INF/coverage-engine-profile.json'}:
            raise AssertionError('derivative changed more than the bounded writer')
    run('reject-derived-input',[args.java,'-cp',derived_cp,'platform.coverage.EngineBudgetPatch',output/'utc.jar',output/'wrong.jar'],False)

    source = output/'ComplexFlow.java'
    # Many live local variables and long branches trigger ASM's frame-rebuild budget.
    source.write_text('public class ComplexFlow { public static int run(boolean flag) {\n'+
        ''.join('int v%d=%d;\n'%(i,i) for i in range(1100))+
        'if(flag) {\n'+''.join('if(v%d>=0)v%d++;\n'%(i,i) for i in range(1100))+
        'v0=v0;'*3000+'\n}\nreturn '+
        '+'.join('v%d'%i for i in range(1100))+'; } }\n')
    classes = output/'classes'
    run('compile',[args.java.parent/'javac','-g','--release','8','-d',classes,source])
    run('compile-probe',[args.java.parent/'javac','-cp',derived_cp,'-d',output/'probe',
        PLATFORM/'android_sdk/verification/java/EngineProfileProbe.java'])
    def probe(cp,*arguments):
        return [args.java,'-Xmx512m','-XX:ActiveProcessorCount=2','-cp',str(output/'probe')+os.pathsep+cp,'EngineProfileProbe',*arguments]
    failed = run('default-limit',probe(upstream_cp,'instrument',classes),False)
    if b'LimitExceededException' not in failed.stderr: raise AssertionError('did not reproduce the default resource limit')
    run('bounded-profile',probe(derived_cp,'instrument',classes,output/'instrumented'))
    run('behavior',[args.java,'-Xverify:all','-cp',os.pathsep.join([str(output/'probe'),str(args.agent),derived_cp]),
        'EngineProfileProbe','execute',classes,output/'instrumented',output/'payload.exec'])
    inventory = run('inventory',[args.java,'-cp',derived_cp,'platform.coverage.ClassInventory',classes]).stdout
    run('report',[args.java,'-Xmx512m','-cp',derived_cp,'platform.coverage.SameBuildReport',classes,output/'report',output/'payload.exec'])
    dex = output/'dex'; dex.mkdir()
    run('d8',[args.d8,'--min-api','21','--lib',args.android_jar,'--classpath',args.agent,'--output',dex,output/'instrumented/ComplexFlow.class'])
    binding = defined_classes((dex/'classes.dex').read_bytes(),details=True)['ComplexFlow']['probe_binding']
    name,class_id,count = inventory.decode().strip().split('\t')
    if binding != (int(class_id),name,int(count)):
        raise AssertionError('D8 probe binding differs from the original class')
    count = 0
    if args.compare_classes:
        old = run('compare-upstream',probe(upstream_cp,'instrument',args.compare_classes)).stdout
        new = run('compare-profile',probe(derived_cp,'instrument',args.compare_classes)).stdout
        if old != new: raise AssertionError('existing instrumentation bytes changed')
        count = len(old.splitlines())
    durable_json(output/'evidence.json',dict(profile=profile,reproducible_across_timezones=True,
        changed_upstream_entries=changed,default_limit_reproduced=True,bounded_profile_passed=True,
        jvm_verified_behavior_unchanged=True,real_exec_report=True,d8_probe_binding_exact=True,
        existing_classes_byte_identical=count))
    print((output/'evidence.json').read_text())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('java','helper','agent','d8','android-jar','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--compare-classes',type=Path)
    verify(parser.parse_args())
