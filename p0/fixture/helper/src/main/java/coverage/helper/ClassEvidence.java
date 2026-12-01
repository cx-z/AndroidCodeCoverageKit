package coverage.helper;

import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import org.objectweb.asm.ClassReader;
import org.objectweb.asm.tree.*;
import org.jacoco.core.instr.Instrumenter;

/** P0 symbolic bytecode evidence. Labels use instruction positions, never constant-pool indices. */
public final class ClassEvidence {
    private static String encode(String value) {
        return Base64.getEncoder().encodeToString(value.getBytes(StandardCharsets.UTF_8));
    }

    private static int position(AbstractInsnNode label) {
        int index = 0;
        AbstractInsnNode cursor = label;
        while (cursor.getPrevious() != null) cursor = cursor.getPrevious();
        while (cursor != label) {
            if (cursor.getOpcode() >= 0) index++;
            cursor = cursor.getNext();
        }
        return index;
    }

    /** Preserve every operand kind; unsupported future ASM nodes fail instead of losing evidence. */
    private static String operation(AbstractInsnNode node) {
        String value = Integer.toString(node.getOpcode());
        if (node instanceof InsnNode) return value;
        if (node instanceof IntInsnNode) return value + ":" + ((IntInsnNode) node).operand;
        if (node instanceof VarInsnNode) return value + ":" + ((VarInsnNode) node).var;
        if (node instanceof TypeInsnNode) return value + ":" + encode(((TypeInsnNode) node).desc);
        if (node instanceof FieldInsnNode) {
            FieldInsnNode n = (FieldInsnNode) node;
            return value + ":" + encode(n.owner) + ":" + encode(n.name) + ":" + encode(n.desc);
        }
        if (node instanceof MethodInsnNode) {
            MethodInsnNode n = (MethodInsnNode) node;
            return value + ":" + encode(n.owner) + ":" + encode(n.name) + ":" + encode(n.desc) + ":" + n.itf;
        }
        if (node instanceof InvokeDynamicInsnNode) {
            InvokeDynamicInsnNode n = (InvokeDynamicInsnNode) node;
            return value + ":" + encode(n.name) + ":" + encode(n.desc) + ":" + encode(n.bsm.toString())
                + ":" + encode(Arrays.deepToString(n.bsmArgs));
        }
        if (node instanceof JumpInsnNode) return value + ":" + position(((JumpInsnNode) node).label);
        if (node instanceof LdcInsnNode) {
            Object constant = ((LdcInsnNode) node).cst;
            return value + ":" + constant.getClass().getName() + ":" + encode(constant.toString());
        }
        if (node instanceof IincInsnNode) {
            IincInsnNode n = (IincInsnNode) node;
            return value + ":" + n.var + ":" + n.incr;
        }
        if (node instanceof TableSwitchInsnNode) {
            TableSwitchInsnNode n = (TableSwitchInsnNode) node;
            List<Integer> labels = new ArrayList<>();
            for (LabelNode label : n.labels) labels.add(position(label));
            return value + ":" + n.min + ":" + n.max + ":" + position(n.dflt) + ":" + labels;
        }
        if (node instanceof LookupSwitchInsnNode) {
            LookupSwitchInsnNode n = (LookupSwitchInsnNode) node;
            List<Integer> labels = new ArrayList<>();
            for (LabelNode label : n.labels) labels.add(position(label));
            return value + ":" + n.keys + ":" + position(n.dflt) + ":" + labels;
        }
        if (node instanceof MultiANewArrayInsnNode) {
            MultiANewArrayInsnNode n = (MultiANewArrayInsnNode) node;
            return value + ":" + encode(n.desc) + ":" + n.dims;
        }
        throw new IllegalArgumentException("unsupported instruction " + node.getClass());
    }

    /** Emits Base64-delimited records for Python's immutable source/index prototype. */
    public static void main(String[] args) throws Exception {
        Path root = Paths.get(args[0]);
        List<Path> paths = new ArrayList<>();
        try (java.util.stream.Stream<Path> stream = Files.walk(root)) {
            stream.filter(p -> p.toString().endsWith(".class")).sorted().forEach(paths::add);
        }
        for (Path path : paths) {
            byte[] bytes = Files.readAllBytes(path);
            ClassNode cls = new ClassNode();
            new ClassReader(bytes).accept(cls, ClassReader.SKIP_FRAMES);
            if (args.length > 1 && !cls.name.startsWith(args[1])) continue;
            final long[] probes = {-1, 0};
            new Instrumenter((id, name, count, visitor) -> {
                probes[0] = id; probes[1] = count; visitor.visitInsn(1); return 1;
            }).instrument(bytes, cls.name);
            System.out.printf("C\t%s\t%s\t%s\t%d\t%d\t%s%n", cls.name,
                cls.sourceFile == null ? "-" : cls.sourceFile,
                HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes)),
                probes[0], probes[1], encode(cls.sourceDebug == null ? "" : cls.sourceDebug));
            for (MethodNode method : cls.methods) {
                String identity = encode(method.name + method.desc);
                List<String> exceptions = new ArrayList<>();
                for (TryCatchBlockNode block : method.tryCatchBlocks)
                    exceptions.add(position(block.start) + ":" + position(block.end) + ":"
                        + position(block.handler) + ":" + block.type);
                System.out.printf("M\t%s\t%s\t%d\t%s%n", cls.name, identity, method.access,
                    encode(exceptions.toString()));
                int line = -1, index = 0;
                for (AbstractInsnNode node : method.instructions) {
                    if (node instanceof LineNumberNode) line = ((LineNumberNode) node).line;
                    if (node.getOpcode() >= 0) System.out.printf("I\t%s\t%s\t%d\t%d\t%s%n",
                        cls.name, identity, index++, line, encode(operation(node)));
                }
            }
        }
    }
}
