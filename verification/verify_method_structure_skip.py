"""Real JVM proof that graph omission preserves default output and strict exec validation."""

import argparse
import json
from pathlib import Path
import subprocess

# A test-only transformer counts actual append entries; production helper bytes
# and its installation manifest are never changed by verification.
AGENT = r'''import java.lang.instrument.*;
import java.security.ProtectionDomain;
import org.objectweb.asm.*;
public final class AppendProbe {
 public static void premain(String args, Instrumentation instrumentation) {
  instrumentation.addTransformer(new ClassFileTransformer() {
   public byte[] transform(ClassLoader loader,String name,Class<?> c,ProtectionDomain d,byte[] raw) {
    if (!name.equals("platform/coverage/MethodStructure")) return null;
    ClassReader reader=new ClassReader(raw); ClassWriter writer=new ClassWriter(ClassWriter.COMPUTE_MAXS);
    reader.accept(new ClassVisitor(Opcodes.ASM9,writer) {
     public MethodVisitor visitMethod(int access,String name,String desc,String sig,String[] exceptions) {
      MethodVisitor visitor=super.visitMethod(access,name,desc,sig,exceptions);
      if (!name.equals("append")) return visitor;
      return new MethodVisitor(Opcodes.ASM9,visitor) {
       public void visitCode() {
        super.visitCode(); visitFieldInsn(Opcodes.GETSTATIC,"java/lang/System","err","Ljava/io/PrintStream;");
        visitLdcInsn("A03B2_APPEND_ENTRY");
        visitMethodInsn(Opcodes.INVOKEVIRTUAL,"java/io/PrintStream","println","(Ljava/lang/String;)V",false);
       }
      };
     }
    },0); return writer.toByteArray();
   }
  });
 }
}'''
MAKER = r'''import java.nio.file.*;
import org.jacoco.core.tools.ExecFileLoader;
import org.jacoco.core.data.*;
public final class ExecMaker {
 public static void main(String[] args) throws Exception {
  ExecFileLoader loader=new ExecFileLoader();
  if (!args[2].equals("session")) loader.getSessionInfoStore().visitSessionInfo(new SessionInfo("fixture",1,2));
  for (String row:Files.readAllLines(Paths.get(args[0]))) {
   String[] f=row.split("\\t");long id=Long.parseUnsignedLong(f[1]);int count=Integer.parseInt(f[2]);String name=f[0];
   if (name.equals("B")) {
    if (args[2].equals("id")) id++;
    if (args[2].equals("name")) name="foreign";
    if (args[2].equals("probe")) count++;
   }
   boolean[] probes=new boolean[count];
   for (int i=0;i<count;i++) probes[i]=(i%2==0)==!args[2].equals("second");
   loader.getExecutionDataStore().put(new ExecutionData(id,name,probes));
  }
  loader.save(Paths.get(args[1]).toFile(),false);
 }
}'''


def verify(args):
    """Compile tiny classes/observer, then use actual argv and append observations."""
    args.output.mkdir()
    root=args.output; cp=str(args.helper/'lib/*')
    records=[]
    def run(argv,ok=True):
        result=subprocess.run([str(x) for x in argv],capture_output=True,text=True,timeout=120)
        records.append(dict(argv=[str(x) for x in argv],returncode=result.returncode,
                            stdout=result.stdout,stderr=result.stderr))
        assert (result.returncode==0)==ok,records[-1]
        return result
    classes=root/'classes';classes.mkdir()
    for name in ('A','B'):
        (root/(name+'.java')).write_text('public class '+name+' { public static int f(boolean x) { if(x) return 1; return 2; } }')
    run([args.java.parent/'javac','-g','--release','8','-d',classes,root/'A.java',root/'B.java'])
    inventory=run([args.java,'-cp',cp,'platform.coverage.ClassInventory',classes]).stdout
    (root/'inventory.tsv').write_text(inventory)
    (root/'AppendProbe.java').write_text(AGENT);(root/'ExecMaker.java').write_text(MAKER)
    observer=root/'observer';observer.mkdir()
    run([args.java.parent/'javac','-cp',cp,'-d',observer,root/'AppendProbe.java',root/'ExecMaker.java'])
    manifest=root/'probe-manifest.mf';manifest.write_text('Premain-Class: AppendProbe\n\n')
    agent=root/'probe.jar'
    run([args.java.parent/'jar','cfm',agent,manifest,'-C',observer,'.'])
    for mode in ('valid','second','id','name','probe','session'):
        run([args.java,'-cp',str(observer)+':'+cp,'ExecMaker',root/'inventory.tsv',root/(mode+'.exec'),mode])
    (root/'selection.txt').write_text('A\n');(root/'unknown.txt').write_text('missing\n')
    def helper(label,options,profiles=None,ok=True,count=0):
        output=root/label
        result=run([args.java,'-Xmx512m','-javaagent:'+str(agent),'-cp',cp,
            'platform.coverage.SameBuildReport',classes,output,*options,
            *([root/'valid.exec'] if profiles is None else profiles)],ok)
        assert result.stderr.count('A03B2_APPEND_ENTRY')==count,(label,result.stderr)
        if not ok:assert not output.exists()
        return output
    full=helper('full',[],count=2)
    skip=helper('skip',['--skip-method-structure'])
    assert not (skip/'method-structure.tsv').exists()
    for path in skip.iterdir():assert path.read_bytes()==(full/path.name).read_bytes(),path.name
    for mode in ('full','skip'):
        options=[] if mode=='full' else ['--skip-method-structure']
        selected=helper(mode+'-selected',options+['--analysis-classes',root/'selection.txt'],count=1 if mode=='full' else 0)
        merged=helper(mode+'-or',options,[root/'valid.exec',root/'second.exec'],count=2 if mode=='full' else 0)
        counters=[row.split('\t') for row in (merged/'method-lines.tsv').read_text().splitlines()[1:]]
        assert counters and all(int(row[-1])==0 and int(row[-2])>0 for row in counters)
        for negative in ('id','name','probe','session'):
            helper(mode+'-'+negative,options+['--analysis-classes',root/'selection.txt'],[root/(negative+'.exec')],False)
        helper(mode+'-unknown',options+['--analysis-classes',root/'unknown.txt'],ok=False)
    for suffix in ('selected','or'):
        for path in (root/('skip-'+suffix)).iterdir():
            assert path.read_bytes()==(root/('full-'+suffix)/path.name).read_bytes(),path.name
    partial=[row.split('\t') for row in (full/'method-lines.tsv').read_text().splitlines()[1:]]
    assert any(int(row[-1])>0 and int(row[-2])>0 for row in partial)
    for i,options in enumerate((['--unknown'],['--skip-method-structure']*2,
            ['--analysis-classes',root/'selection.txt']*2,['--analysis-classes'])):
        helper('invalid-'+str(i),options,ok=False)
    helper('no-exec',['--skip-method-structure'],[],False)
    for name,raw in [('truncated',(root/'valid.exec').read_bytes()[:-1]),('empty',b'')]:
        (root/(name+'.exec')).write_bytes(raw)
        helper(name,['--skip-method-structure'],[root/(name+'.exec')],False)
    (root/'commands.json').write_text(json.dumps(records,indent=2))
    print('Real helper: default/skip/selection/OR, append entries, invalid options and strict exec negatives passed.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--java',type=Path,required=True)
    parser.add_argument('--helper',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    verify(parser.parse_args())
