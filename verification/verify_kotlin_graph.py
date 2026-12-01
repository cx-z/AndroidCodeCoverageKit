"""Production graph/SMAP inheritance against real Kotlin 1.8.10 inline/state-machine classes."""
import argparse
import json
from pathlib import Path
from verify_history_structure import compile_versions,kotlin_compiler
from ioscoverage.analysis.android.history import inherit
from ioscoverage.analysis.android.publication import file_identity

HISTORY = '''package fixture
import kotlin.coroutines.*
object History {
    var sink = 0
    var mode = 1
    @JvmStatic fun login(): Int { return 101 } // login
    @JvmStatic fun other(): Int { return 202 }
    @JvmStatic fun fragment(): Int {
        val kept = 10 // kept
        if (mode > 0) {
            val edited = 20 // edited
            val independent = 40 // independent
            return kept + edited + independent // result
        }
        return kept
    }
    @JvmStatic fun inlinePath(): Int {
        val computed = inlineNumber<Int>(7) // inline_call
        return computed + 3 // inline_result
    }
    @JvmStatic fun defaulted(value: Int = 12): Int {
        val output = value + 2 // default_value
        return output
    }
    @JvmStatic fun lambdaPath() {
        val fn = { sink = 9 } // lambda_body
        fn()
    }
    suspend fun suspended(): Int {
        val first = suspendCoroutine<Int> { it.resume(5) } // suspend_first
        val edited = 20 // suspend_edited
        return first + edited // suspend_result
    }
    @JvmStatic fun partial(first: Boolean): Int { return if (first) 1 else 2 } // partial
    @JvmStatic fun exercise(hit: Boolean) {
        if (hit) {
            login(); fragment(); inlinePath(); defaulted(); lambdaPath(); partial(true)
            ::suspended.startCoroutine(object: Continuation<Int> {
                override val context = EmptyCoroutineContext
                override fun resumeWith(result: Result<Int>) { sink = result.getOrThrow() }
            })
        }
    }
}
'''
INLINE = '''package fixture
inline fun <reified T> inlineNumber(value: Int): Int {
    val output = value + 1 // inline_value
    return if (T::class == Int::class) output else value
}
'''


def verify(args):
    args.output.mkdir()
    variants = dict(A={'History.kt':HISTORY,'Inline.kt':INLINE},
        Local={'History.kt':HISTORY.replace('val edited = 20','val edited = 30'),'Inline.kt':INLINE},
        Shift={'History.kt':'// shift\n'*5+HISTORY,'Inline.kt':'// dependency shift\n'*3+INLINE},
        Inline={'History.kt':HISTORY,'Inline.kt':INLINE.replace('value + 1','value + 100')})
    builds = compile_versions(args,variants,'History.kt',kotlin_compiler())
    reference = dict(directory=args.output/'A/completed',build_id=builds['A']['build_id'],git_sha=builds['A']['git_sha'],input_sha=builds['A']['input_sha'],
                     completion_sha=file_identity(args.output/'A/completed/complete.json')['sha256'])
    results = []
    for name,b in builds.items():
        if name=='A':continue
        formal=inherit(b['bundle'],b['lines'],b['structure'],[reference],(args.output/name/'engine/class-metadata.tsv').read_text())
        by={(l['path'],l['line']):l for l in formal}
        states={}
        for file,source in variants[name].items():
            for number,text in enumerate(source.splitlines(),1):
                if '//' in text and (file,number) in by:
                    states[text.split('//')[-1].strip()]=by[file,number]['state']
        (args.output/(name+'-formal.json')).write_text(json.dumps(formal,indent=2))
        results.append(dict(version=name,states=states))
        for label in ('login','default_value','lambda_body'):
            assert states[label]=='covered',(name,label,states)
        if name=='Shift':
            assert states['suspend_first']=='covered',(name,states)
            assert states['suspend_result']=='covered',(name,states)
        assert states['partial']=='uncovered',(name,states)
        if name=='Local':
            assert states['independent']=='covered',(name,states)
            assert states['edited']=='uncovered',(name,states)
            assert states['result']=='uncovered',(name,states)
        if name=='Inline':
            assert states['inline_result']=='uncovered',(name,states)
        else:
            assert states['inline_result']=='covered',(name,states)
        assert [(l['covered'],l['missed']) for l in formal]==[(l['covered'],l['missed']) for l in b['lines']]
    (args.output/'evidence.json').write_text(json.dumps(results,indent=2))
    print('Real Kotlin inline/reified, default, lambda, coroutine SMAP/graph history and changed-inline rejection passed.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--java',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    verify(p.parse_args())
