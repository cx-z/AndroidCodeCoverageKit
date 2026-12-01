"""Real independent javac/exec inputs through production helper and formal history proof."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import uuid
import sys

PLATFORM = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(PLATFORM/'server'),str(PLATFORM/'android_sdk/p0')]
from verify_history import SOURCE, marker
SOURCE = SOURCE.replace('        return kept + edited;', '        int independent = 40; // independent\n        return kept + edited;')
from ioscoverage.analysis.android.lines import normalize
from ioscoverage.analysis.android.history import inherit, publish_snapshots
from ioscoverage.analysis.android.publication import write, publish, file_identity, identity
from ioscoverage.analysis.android.structure import methods


def compile_versions(args,variants,source_name='History.java',compiler=None):
    """Compile, independently execute and completion-protect each real fixture Build."""
    helper = PLATFORM/'android_sdk/helper/build/install/android-coverage-helper/lib/*'
    offline = PLATFORM/'android_sdk/p0/fixture/helper/build/install/helper/lib/*'
    builds = {}
    def run(*command):
        return subprocess.run(command,check=True,capture_output=True,text=True,timeout=120)
    for name,source in variants.items():
        root = args.output/name; root.mkdir()
        source_files = {source_name:source} if isinstance(source,str) else source
        for filename,text in source_files.items(): (root/filename).write_text(text)
        file = root/source_name
        subprocess.run(['git','-C',str(root),'init','-q'],check=True,capture_output=True)
        subprocess.run(['git','-C',str(root),'add',*[str(root/f) for f in source_files]],check=True,capture_output=True)
        subprocess.run(['git','-C',str(root),'-c','user.name=Coverage Fixture','-c','user.email=fixture@example.test','commit','-qm','fixed compiler inputs'],check=True,capture_output=True)
        git_sha=subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()
        build_id=str(uuid.uuid4())
        classes = root/'classes'; engine = root/'engine'
        if compiler:
            run(str(args.java),'-cp',compiler,'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler','-no-stdlib','-no-reflect',
                '-jvm-target','1.8','-classpath',compiler,'-d',str(classes),*[str(root/f) for f in source_files])
        else:
            run(str(args.java.parent/'javac'),'-g','--release','8','-d',str(classes),*[str(root/f) for f in source_files])
        run(str(args.java),'-Djacoco-agent.output=none','-Djacoco-agent.dumponexit=false','-cp',str(offline)+((':'+compiler) if compiler else ''),
            'coverage.helper.OfflineRun',str(classes),str(root/'instrumented'),str(root/'execution.exec'),'true' if name == 'A' else 'false')
        run(str(args.java),'-Xmx512m','-cp',str(helper),'platform.coverage.SameBuildReport',str(classes),str(engine),str(root/'execution.exec'))
        import base64
        filenames = {row.split('\t')[0]:base64.b64decode(row.split('\t')[1]).decode()
                     for row in (engine/'class-metadata.tsv').read_text().splitlines()}
        actual_ids = {row.split('\t')[0]:row.split('\t')[1] for row in run(str(args.java),'-cp',str(helper),'platform.coverage.ClassInventory',str(classes)).stdout.splitlines()}
        inventory = [dict(name=c.relative_to(classes).as_posix()[:-6],source_status='bound',module_id=':app',
            source_root_id='main',source_path=filenames[c.relative_to(classes).as_posix()[:-6]],
            class_id=actual_ids[c.relative_to(classes).as_posix()[:-6]],sha256=hashlib.sha256(c.read_bytes()).hexdigest()) for c in sorted(classes.rglob('*.class'))]
        source_index = dict(roots=[dict(source_root_id='main',kind='main')],files=[dict(source_root_id='main',
            module_id=':app',path=f,sha256=hashlib.sha256(text.encode()).hexdigest(),archive_path='source/'+f) for f,text in source_files.items()])
        bundle = {'class-index.json':json.dumps(dict(classes=inventory)).encode(),'source-index.json':json.dumps(source_index).encode(),
                  **{'source/'+f:text.encode() for f,text in source_files.items()}}
        lines = normalize(bundle,(engine/'method-lines.tsv').read_text(),(engine/'class-metadata.tsv').read_text(),[])
        staging = root/'staged'; staging.mkdir()
        import shutil
        shutil.copytree(engine,staging/'engine')
        write(staging/'source-index.json',json.loads(bundle['source-index.json']))
        write(staging/'class-index.json',json.loads(bundle['class-index.json']))
        write(staging/'line-evidence.json',dict(lines=lines))
        publish_snapshots(staging,bundle)
        inputs=dict(build_id=build_id,git_sha=git_sha,source_sha256={f:hashlib.sha256(t.encode()).hexdigest() for f,t in source_files.items()},
            classes={c['name']:c['sha256'] for c in inventory},execution=file_identity(root/'execution.exec'),
            engine=file_identity(PLATFORM/'android_sdk/helper/build/install/android-coverage-helper/engine.json'))
        sha=identity(inputs)
        write(staging/'inputs.json',inputs)
        publish(staging,root/'completed','cycle_input_set_sha256',sha)
        builds[name] = dict(bundle=bundle,lines=lines,structure=(engine/'method-structure.tsv').read_text(),source=source,build_id=build_id,git_sha=git_sha,input_sha=sha)
        methods(builds[name]['structure'])
    return builds


def kotlin_compiler():
    """Resolve only the existing locked Kotlin 1.8.10 compiler dependency coordinates."""
    coordinates = [('org.jetbrains.kotlin','kotlin-compiler-embeddable','1.8.10'),
        ('org.jetbrains.kotlin','kotlin-stdlib','1.8.10'),('org.jetbrains.kotlin','kotlin-script-runtime','1.8.10'),
        ('org.jetbrains.kotlin','kotlin-reflect','1.6.10'),('org.jetbrains.kotlin','kotlin-daemon-embeddable','1.8.10'),
        ('org.jetbrains.intellij.deps','trove4j','1.0.20200330'),('org.jetbrains','annotations','13.0')]
    jars = []
    for group,artifact,version in coordinates:
        found = list((Path.home()/'.gradle/caches/modules-2/files-2.1'/group/artifact/version).glob('*/'+artifact+'-'+version+'.jar'))
        if len(found) != 1:
            raise ValueError('missing/ambiguous locked compiler dependency')
        jars.append(str(found[0]))
    compiler = ':'.join(jars)
    return compiler


def verify(args):
    """Compile and execute each version independently; never merge cross-Build exec."""
    args.output.mkdir()
    helper = PLATFORM/'android_sdk/helper/build/install/android-coverage-helper/lib/*'
    offline = PLATFORM/'android_sdk/p0/fixture/helper/build/install/helper/lib/*'
    template = SOURCE
    source_name = 'History.java'
    compiler = None
    if args.kotlin:
        from verify_kotlin_history import SOURCE as kotlin_source
        template = kotlin_source.replace('        return kept + edited', '        val independent = 40 // independent\n        return kept + edited')
        source_name = 'History.kt'
        compiler = kotlin_compiler()
    variants = dict(A=template,B=template.replace('return 202','return 303'),
        C=template.replace('int edited = 20','int edited = 30').replace('val edited = 20','val edited = 30'),D='// shifted\n'*10+template,
        Restore=template,Control=template.replace('int kept = 10;','if (System.nanoTime() == 0) return 0; int kept = 10;').replace('val kept = 10','if (System.nanoTime() == 0L) return 0\n        val kept = 10'))
    builds = compile_versions(args,variants,source_name,compiler)
    old = builds['A']
    reference = dict(directory=args.output/'A/completed',build_id=builds['A']['build_id'],git_sha=builds['A']['git_sha'],input_sha=builds['A']['input_sha'],
        completion_sha=file_identity(args.output/'A/completed/complete.json')['sha256'])
    checks = []
    for name in ('B','C','D','Restore','Control'):
        b = builds[name]
        current = {line['line']:line for line in b['lines']}
        for label in ('login','kept'):
            assert current[marker(b['source'],label)]['state'] == 'uncovered'
        formal = {line['line']:line for line in inherit(b['bundle'],b['lines'],b['structure'],[reference],(args.output/name/'engine/class-metadata.tsv').read_text())}
        assert formal[marker(b['source'],'login')]['state'] == 'covered',name
        assert formal[marker(b['source'],'partial')]['state'] == 'uncovered',name
        if name == 'C':
            assert formal[marker(b['source'],'kept')]['state'] == 'covered'
            assert formal[marker(b['source'],'independent')]['state'] == 'covered'
            assert formal[marker(b['source'],'edited')]['state'] == 'uncovered'
            assert formal[marker(b['source'],'result')]['state'] == 'uncovered'
        if name == 'Control':
            assert formal[marker(b['source'],'kept')]['state'] == 'uncovered'
        assert [(l['covered'],l['missed']) for l in formal.values()] == [(l['covered'],l['missed']) for l in b['lines']]
        checks.append(dict(build=name,unchanged_method=True,partial_red=True,current_counters_unchanged=True))
        (args.output/(name+'-formal.json')).write_text(json.dumps(list(formal.values()),indent=2))
    (args.output/'evidence.json').write_text(json.dumps(checks,indent=2))
    print('Production helper/formal proof: real independent A/B/C/D/restore/control passed.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--kotlin',action='store_true')
    p.add_argument('--java',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    verify(p.parse_args())
