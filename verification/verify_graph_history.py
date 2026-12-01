"""Real Java control/exception/lambda/loop history proofs and discriminating negatives."""
import argparse
import copy
import json
from pathlib import Path
from verify_history_structure import compile_versions
from ioscoverage.analysis.android.history import inherit
from ioscoverage.analysis.android.publication import file_identity

SOURCE = '''package fixture;
public class History {
    static int mode = 1;
    static int sink;
    public static int login() { return 101; } // login
    public static int fragment() {
        int kept = 10; // kept
        if (mode > 0) { // guard
            int edited = 20; // edited
            int independent = 40; // independent
            return kept + edited + independent; // result
        }
        return kept;
    }
    public static int risky(boolean fail) {
        try {
            int editedTry = 20; // edited_try
            if (fail) throw new IllegalArgumentException();
            int safe = 40; // safe_try
            return safe + editedTry; // result_try
        } catch (IllegalArgumentException error) { // catch_type
            int keptCatch = 50; // kept_catch
            int editedCatch = 60; // edited_catch
            return keptCatch + editedCatch; // result_catch
        }
    }
    public static int loop() {
        int editedLoop = 20; // edited_loop
        int total = 0;
        for (int i = 0; i < 2; i++) {
            int independentLoop = 40; // kept_loop
            total += independentLoop;
        }
        return total + editedLoop; // result_loop
    }
    public static void lambda() {
        Runnable action = () -> { sink = 4; }; // kept_lambda
        action.run();
    }
    public static int partial(boolean first) { if(first) return 1; else return 2; } // partial
    public static void exercise(boolean hit) {
        if (hit) { login(); fragment(); risky(false); risky(true); loop(); lambda(); partial(true); }
    }
}
'''


def verify(args):
    """Only real original classes and their own exec enter the production helper."""
    args.output.mkdir()
    edited = SOURCE.replace('int edited = 20','int edited = 30').replace('int editedTry = 20','int editedTry = 30').replace(
        'int editedCatch = 60','int editedCatch = 70').replace('int editedLoop = 20','int editedLoop = 30')
    builds = compile_versions(args,dict(A=SOURCE,Edit=edited,Shift='// shifted\n'*8+edited,
        Guard=edited.replace('if (mode > 0)','if (mode >= 0)'),
        Catch=edited.replace('catch (IllegalArgumentException error)','catch (RuntimeException error)'),
        Pool=edited.replace('    static int sink;','    static final String extraPoolEntry = \"pool-shift\";\n    static int sink;')))
    reference = dict(directory=args.output/'A/completed',build_id=builds['A']['build_id'],git_sha=builds['A']['git_sha'],input_sha=builds['A']['input_sha'],
                     completion_sha=file_identity(args.output/'A/completed/complete.json')['sha256'])
    checks = []
    for name,b in builds.items():
        if name=='A': continue
        formal = inherit(b['bundle'],b['lines'],b['structure'],[reference],(args.output/name/'engine/class-metadata.tsv').read_text())
        by_line = {line['line']:line for line in formal}
        labels = {row.split('//')[-1].strip():i for i,row in enumerate(b['source'].splitlines(),1) if '//' in row}
        states = {label:by_line[number]['state'] for label,number in labels.items() if number in by_line}
        for label in ('login','safe_try','kept_loop','kept_lambda'):
            assert states[label]=='covered',(name,label,states)
        if name!='Guard': assert states['independent']=='covered',(name,states)
        else: assert states['independent']=='uncovered',(name,states)
        if name!='Catch': assert states['kept_catch']=='covered',(name,states)
        else: assert states['kept_catch']=='uncovered',(name,states)
        for label in ('edited','edited_try','edited_catch','edited_loop','result','result_try','result_catch','result_loop','partial'):
            assert states[label]=='uncovered',(name,label,states)
        assert [(l['covered'],l['missed']) for l in formal]==[(l['covered'],l['missed']) for l in b['lines']]
        (args.output/(name+'-formal.json')).write_text(json.dumps(formal,indent=2))
        checks.append(dict(version=name,states=states,current_counters_unchanged=True))
    # Exact symbols and source/module/root identity remain required, independent of text.
    b=builds['Edit']
    for field in ('module_id','source_root_id','source_path'):
        broken=copy.deepcopy(b['bundle']);index=json.loads(broken['class-index.json'])
        for c in index['classes']:c[field]='different'
        broken['class-index.json']=json.dumps(index).encode()
        invalid=inherit(broken,b['lines'],b['structure'],[reference],(args.output/'Edit/engine/class-metadata.tsv').read_text())
        assert not any(l.get('historical_evidence') for l in invalid)
    # Keep the caller line unchanged while changing the actual imported owner.
    from types import SimpleNamespace
    symbols=args.output/'symbols';symbols.mkdir()
    first='package fixture; public class First { public static int choose() { return 1; } }'
    second=first.replace('First','Second')
    caller=SOURCE.replace('package fixture;','package fixture;\nimport static fixture.First.choose;').replace('if (mode > 0)','if (choose() > 0)')
    symbolic=compile_versions(SimpleNamespace(output=symbols,java=args.java),dict(
        A={'History.java':caller,'First.java':first,'Second.java':second},
        B={'History.java':caller.replace('import static fixture.First.choose','import static fixture.Second.choose'),'First.java':first,'Second.java':second}))
    a,b=symbolic['A'],symbolic['B']
    reference=dict(directory=symbols/'A/completed',build_id=a['build_id'],git_sha=a['git_sha'],input_sha=a['input_sha'],
                   completion_sha=file_identity(symbols/'A/completed/complete.json')['sha256'])
    formal=inherit(b['bundle'],b['lines'],b['structure'],[reference],(symbols/'B/engine/class-metadata.tsv').read_text())
    number=next(i for i,text in enumerate(caller.splitlines(),1) if text.strip().endswith('// independent'))
    assert next(l for l in formal if l['path']=='History.java' and l['line']==number)['state']=='uncovered'
    checks.append(dict(symbolic_owner_changed_with_same_caller_text='rejected'))
    (args.output/'evidence.json').write_text(json.dumps(checks,indent=2))
    print('Real branch/loop/exception/lambda dependency slices and changed-guard/catch/module negatives passed.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--java',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    verify(p.parse_args())
