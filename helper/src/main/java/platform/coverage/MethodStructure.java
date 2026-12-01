package platform.coverage;

import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.IdentityHashMap;
import java.util.Map;
import org.objectweb.asm.*;
import org.objectweb.asm.tree.*;

/** Lossless symbolic operands and instruction-coordinate control/exception boundaries. */
public final class MethodStructure {
    private MethodStructure() { }

    /** Typed, length-delimited constants avoid pool-index and toString aliasing. */
    private static void constant(DataOutputStream out, Object value) throws Exception {
        if (value instanceof Integer) { out.writeByte('I'); out.writeInt((Integer)value); }
        else if (value instanceof Long) { out.writeByte('J'); out.writeLong((Long)value); }
        else if (value instanceof Float) { out.writeByte('F'); out.writeInt(Float.floatToRawIntBits((Float)value)); }
        else if (value instanceof Double) { out.writeByte('D'); out.writeLong(Double.doubleToRawLongBits((Double)value)); }
        else if (value instanceof String) { out.writeByte('S'); string(out,(String)value); }
        else if (value instanceof Type) { out.writeByte('T'); string(out,((Type)value).getDescriptor()); }
        else if (value instanceof Handle) {
            Handle h=(Handle)value; out.writeByte('H'); out.writeInt(h.getTag());
            string(out,h.getOwner()); string(out,h.getName()); string(out,h.getDesc()); out.writeBoolean(h.isInterface());
        } else if (value instanceof ConstantDynamic) {
            ConstantDynamic c=(ConstantDynamic)value; out.writeByte('C'); string(out,c.getName()); string(out,c.getDescriptor());
            constant(out,c.getBootstrapMethod()); out.writeInt(c.getBootstrapMethodArgumentCount());
            for(int i=0;i<c.getBootstrapMethodArgumentCount();i++) constant(out,c.getBootstrapMethodArgument(i));
        } else throw new IllegalArgumentException("unsupported constant");
    }

    /** UTF-8 bytes are length-delimited rather than bounded modified UTF. */
    private static void string(DataOutputStream out,String value) throws Exception {
        byte[] bytes=value.getBytes(StandardCharsets.UTF_8); out.writeInt(bytes.length); out.write(bytes);
    }

    /** Serialize the actual operand content of every supported ASM instruction. */
    private static String operation(AbstractInsnNode n,Map<AbstractInsnNode,Integer> positions) throws Exception {
        ByteArrayOutputStream bytes=new ByteArrayOutputStream(); DataOutputStream out=new DataOutputStream(bytes);
        out.writeInt(n.getOpcode());
        if(n instanceof InsnNode) { }
        else if(n instanceof IntInsnNode) out.writeInt(((IntInsnNode)n).operand);
        else if(n instanceof VarInsnNode) out.writeInt(((VarInsnNode)n).var);
        else if(n instanceof TypeInsnNode) string(out,((TypeInsnNode)n).desc);
        else if(n instanceof FieldInsnNode) {
            FieldInsnNode f=(FieldInsnNode)n; string(out,f.owner); string(out,f.name); string(out,f.desc);
        } else if(n instanceof MethodInsnNode) {
            MethodInsnNode m=(MethodInsnNode)n; string(out,m.owner); string(out,m.name); string(out,m.desc); out.writeBoolean(m.itf);
        } else if(n instanceof InvokeDynamicInsnNode) {
            InvokeDynamicInsnNode d=(InvokeDynamicInsnNode)n; string(out,d.name); string(out,d.desc); constant(out,d.bsm);
            out.writeInt(d.bsmArgs.length); for(Object a:d.bsmArgs) constant(out,a);
        } else if(n instanceof JumpInsnNode) out.writeInt(positions.get(((JumpInsnNode)n).label));
        else if(n instanceof LdcInsnNode) constant(out,((LdcInsnNode)n).cst);
        else if(n instanceof IincInsnNode) { out.writeInt(((IincInsnNode)n).var); out.writeInt(((IincInsnNode)n).incr); }
        else if(n instanceof TableSwitchInsnNode) {
            TableSwitchInsnNode s=(TableSwitchInsnNode)n; out.writeInt(s.min); out.writeInt(s.max); out.writeInt(positions.get(s.dflt));
            out.writeInt(s.labels.size()); for(LabelNode l:s.labels) out.writeInt(positions.get(l));
        } else if(n instanceof LookupSwitchInsnNode) {
            LookupSwitchInsnNode s=(LookupSwitchInsnNode)n; out.writeInt(positions.get(s.dflt)); out.writeInt(s.keys.size());
            for(int i=0;i<s.keys.size();i++) { out.writeInt(s.keys.get(i)); out.writeInt(positions.get(s.labels.get(i))); }
        } else if(n instanceof MultiANewArrayInsnNode) { string(out,((MultiANewArrayInsnNode)n).desc); out.writeInt(((MultiANewArrayInsnNode)n).dims); }
        else throw new IllegalArgumentException("unsupported instruction");
        return Base64.getEncoder().encodeToString(bytes.toByteArray());
    }

    /** Emit independent method records; labels normalize only to executable positions. */
    public static void append(StringBuilder rows,byte[] original) throws Exception {
        ClassNode cls=new ClassNode(); new ClassReader(original).accept(cls,ClassReader.EXPAND_FRAMES);
        for(MethodNode method:cls.methods) {
            Map<AbstractInsnNode,Integer> positions=new IdentityHashMap<>(); int index=0;
            for(AbstractInsnNode n:method.instructions) { positions.put(n,index); if(n.getOpcode()>=0) index++; }
            String id=Base64.getEncoder().encodeToString((method.name+method.desc).getBytes(StandardCharsets.UTF_8));
            StringBuilder handlers=new StringBuilder();
            for(TryCatchBlockNode h:method.tryCatchBlocks) handlers.append(positions.get(h.start)).append(':').append(positions.get(h.end))
                .append(':').append(positions.get(h.handler)).append(':').append(h.type==null?"*":h.type).append(';');
            rows.append("M\t").append(cls.name).append('\t').append(id).append('\t').append(method.access).append('\t')
                .append(Base64.getEncoder().encodeToString(handlers.toString().getBytes(StandardCharsets.UTF_8))).append('\n');
            org.objectweb.asm.commons.AnalyzerAdapter frame = new org.objectweb.asm.commons.AnalyzerAdapter(cls.name,method.access,method.name,method.desc,null);
            MethodFlow.append(rows,cls.name,id,method,positions);
            int line=-1;
            for(AbstractInsnNode n:method.instructions) {
                if(n instanceof LineNumberNode) line=((LineNumberNode)n).line;
                n.accept(frame);
                if(n.getOpcode()>=0) rows.append("I\t").append(cls.name).append('\t').append(id).append('\t').append(positions.get(n))
                    .append('\t').append(line).append('\t').append(operation(n,positions)).append('\t')
                    .append(frame.stack==null?-1:frame.stack.size()).append('\n');
            }
        }
    }
}
