package platform.coverage;

import java.util.*;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.tree.*;
import org.objectweb.asm.tree.analysis.*;

/** Per-method reaching-value and edge evidence over original, uninstrumented instructions. */
public final class MethodFlow extends SourceInterpreter {
    private int operations;
    private static final class BudgetExceeded extends RuntimeException { }
    private final Map<AbstractInsnNode,Set<AbstractInsnNode>> dependencies = new IdentityHashMap<>();

    private MethodFlow() { super(Opcodes.ASM9); }

    /** Union all reaching producer sets; Analyzer owns fixed-point iteration and merge semantics. */
    private void depend(AbstractInsnNode instruction,SourceValue... values) {
        if(++operations>200000) throw new BudgetExceeded();
        Set<AbstractInsnNode> producers = dependencies.computeIfAbsent(instruction,key -> Collections.newSetFromMap(new IdentityHashMap<>()));
        for(SourceValue value:values) if(value!=null) producers.addAll(value.insns);
    }

    @Override public SourceValue copyOperation(AbstractInsnNode instruction,SourceValue value) {
        depend(instruction,value); return super.copyOperation(instruction,value);
    }
    @Override public SourceValue unaryOperation(AbstractInsnNode instruction,SourceValue value) {
        depend(instruction,value); return super.unaryOperation(instruction,value);
    }
    @Override public SourceValue binaryOperation(AbstractInsnNode instruction,SourceValue a,SourceValue b) {
        depend(instruction,a,b); return super.binaryOperation(instruction,a,b);
    }
    @Override public SourceValue ternaryOperation(AbstractInsnNode instruction,SourceValue a,SourceValue b,SourceValue c) {
        depend(instruction,a,b,c); return super.ternaryOperation(instruction,a,b,c);
    }
    @Override public SourceValue naryOperation(AbstractInsnNode instruction,List<? extends SourceValue> values) {
        depend(instruction,values.toArray(new SourceValue[0])); return super.naryOperation(instruction,values);
    }
    @Override public void returnOperation(AbstractInsnNode instruction,SourceValue value,SourceValue expected) {
        depend(instruction,value); super.returnOperation(instruction,value,expected);
    }

    /** Emit reachable CFG with branch-case and ordered catch labels, plus transitive proof inputs. */
    public static void append(StringBuilder rows,String owner,String identity,MethodNode method,
                              Map<AbstractInsnNode,Integer> positions) throws AnalyzerException {
        if(method.instructions.size()==0) return;
        if(method.instructions.size()>20000 || (long)method.maxLocals*method.instructions.size()>2000000) {
            rows.append("G\t").append(owner).append('\t').append(identity).append("\tbounded_out\n");
            return;
        }
        MethodFlow interpreter=new MethodFlow();
        Set<String> edges=new TreeSet<>();
        Analyzer<SourceValue> analyzer=new Analyzer<SourceValue>(interpreter) {
            private void edge(int from,int to,String kind) {
                AbstractInsnNode node=method.instructions.get(from);
                if(node.getOpcode()<0) return;
                edges.add(positions.get(node)+"\t"+positions.get(method.instructions.get(to))+"\t"+kind);
            }
            @Override protected void newControlFlowEdge(int from,int to) {
                AbstractInsnNode node=method.instructions.get(from);
                if(node instanceof JumpInsnNode) {
                    edge(from,to,method.instructions.indexOf(((JumpInsnNode)node).label)==to?"jump":"next");
                } else if(node instanceof TableSwitchInsnNode) {
                    TableSwitchInsnNode s=(TableSwitchInsnNode)node;
                    if(method.instructions.indexOf(s.dflt)==to) edge(from,to,"default");
                    for(int i=0;i<s.labels.size();i++) if(method.instructions.indexOf(s.labels.get(i))==to) edge(from,to,"case:"+(s.min+i));
                } else if(node instanceof LookupSwitchInsnNode) {
                    LookupSwitchInsnNode s=(LookupSwitchInsnNode)node;
                    if(method.instructions.indexOf(s.dflt)==to) edge(from,to,"default");
                    for(int i=0;i<s.labels.size();i++) if(method.instructions.indexOf(s.labels.get(i))==to) edge(from,to,"case:"+s.keys.get(i));
                } else edge(from,to,"next");
            }
            @Override protected boolean newControlFlowExceptionEdge(int from,TryCatchBlockNode handler) {
                int order=0;
                for(TryCatchBlockNode h:method.tryCatchBlocks) {
                    int start=method.instructions.indexOf(h.start),end=method.instructions.indexOf(h.end);
                    if(start<=from && from<end) {
                        if(h==handler) break;
                        order++;
                    }
                }
                edge(from,method.instructions.indexOf(handler.handler),"catch:"+order+":"+(handler.type==null?"*":handler.type));
                return true;
            }
        };
        Frame<SourceValue>[] frames;
        try { frames=analyzer.analyze(owner,method); }
        catch(AnalyzerException | BudgetExceeded error) {
            rows.append("G\t").append(owner).append('\t').append(identity).append("\tgraph_unavailable\n");
            return;
        }
        for(int i=0;i<method.instructions.size();i++) {
            AbstractInsnNode node=method.instructions.get(i);
            if(node.getOpcode()<0) continue;
            int position=positions.get(node);
            rows.append("R\t").append(owner).append('\t').append(identity).append('\t').append(position)
                .append('\t').append(frames[i]==null?0:1).append('\n');
            Set<Integer> producers=new TreeSet<>();
            for(AbstractInsnNode producer:interpreter.dependencies.getOrDefault(node,Collections.emptySet())) {
                if(producer.getOpcode()>=0) producers.add(positions.get(producer));
            }
            for(int producer:producers) rows.append("D\t").append(owner).append('\t').append(identity).append('\t')
                .append(position).append('\t').append(producer).append('\n');
        }
        for(String edge:edges) rows.append("E\t").append(owner).append('\t').append(identity).append('\t').append(edge).append('\n');
    }
}
