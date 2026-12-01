package platform.coverage;

import java.io.ByteArrayOutputStream;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.security.MessageDigest;
import java.time.LocalDateTime;
import java.util.HexFormat;
import java.util.TreeMap;
import java.util.jar.JarFile;
import java.util.zip.CRC32;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;
import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassVisitor;
import org.objectweb.asm.ClassWriter;
import org.objectweb.asm.MethodVisitor;
import org.objectweb.asm.Opcodes;

/** Reproducible bounded-computation adapter for the exact upstream JaCoCo core. */
public final class EngineBudgetPatch {
    public static final String PROFILE = "jacoco-0.8.16-asm-bounds-v1";
    public static final int MEMORY_BYTES = 268435456;
    public static final long OPERATIONS = 2000000000L;
    private static final String CORE_SHA = "5d2db23c5d698e5645f47f07d1b6019ccd03e15cc933d60d1d4e798ac6bd1f84";
    private static final String WRITER_SHA = "0c735c8e83b08cbc21b4ff6767b576c5048dde8f8d6564c5682e9e05f761ed31";
    private static final String WRITER = "org/jacoco/core/instr/Instrumenter$1.class";

    /** Reject altered upstream inputs; publish deterministic derived bytes atomically. */
    public static void main(String[] args) throws Exception {
        if (args.length != 2) throw new IllegalArgumentException("upstream-core.jar derived-core.jar");
        Path input = Path.of(args[0]), output = Path.of(args[1]);
        if (input.toRealPath().equals(output.toAbsolutePath().normalize()) || Files.isSymbolicLink(input)
                || !sha(Files.readAllBytes(input)).equals(CORE_SHA))
            throw new IllegalArgumentException("upstream core identity differs");
        TreeMap<String,byte[]> entries = new TreeMap<>();
        try (JarFile archive = new JarFile(input.toFile())) {
            var names = archive.entries();
            while (names.hasMoreElements()) {
                var entry = names.nextElement();
                try (var stream = archive.getInputStream(entry)) {
                    if (entries.put(entry.getName(),stream.readAllBytes()) != null)
                        throw new IllegalArgumentException("duplicate core entry");
                }
            }
        }
        byte[] original = entries.get(WRITER);
        if (original == null || !sha(original).equals(WRITER_SHA))
            throw new IllegalArgumentException("upstream writer identity differs");
        entries.put(WRITER,adapt(original));
        // The marker makes the derivative explicit even outside the build manifest.
        entries.put("META-INF/coverage-engine-profile.json",("{\"id\":\""+PROFILE+"\",\"memory_bytes\":"+MEMORY_BYTES+
            ",\"operations\":"+OPERATIONS+",\"upstream_core_sha256\":\""+CORE_SHA+"\"}\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (ZipOutputStream archive = new ZipOutputStream(bytes)) {
            for (var item : entries.entrySet()) {
                ZipEntry entry = new ZipEntry(item.getKey());
                // Avoid ZIP's pre-1980 sentinel, which emits a timezone-dependent UT extra field.
                entry.setTimeLocal(LocalDateTime.of(1980,1,2,0,0));
                entry.setMethod(ZipEntry.STORED);
                entry.setSize(item.getValue().length);
                CRC32 crc = new CRC32(); crc.update(item.getValue()); entry.setCrc(crc.getValue());
                archive.putNextEntry(entry); archive.write(item.getValue()); archive.closeEntry();
            }
        }
        byte[] result = bytes.toByteArray();
        Files.createDirectories(output.toAbsolutePath().getParent());
        if (Files.exists(output)) {
            if (Files.isSymbolicLink(output) || !sha(Files.readAllBytes(output)).equals(sha(result)))
                throw new IllegalArgumentException("derived core conflict");
        } else {
            Path staging = Files.createTempFile(output.toAbsolutePath().getParent(),".engine-",".tmp");
            Files.write(staging,result);
            try (FileChannel file = FileChannel.open(staging,StandardOpenOption.WRITE)) { file.force(true); }
            Files.move(staging,output,StandardCopyOption.ATOMIC_MOVE);
        }
        try (FileChannel file = FileChannel.open(output,StandardOpenOption.READ)) { file.force(true); }
        try (FileChannel directory = FileChannel.open(output.toAbsolutePath().getParent(),StandardOpenOption.READ)) { directory.force(true); }
        System.out.println(sha(result));
    }

    /** Insert only the public ASM limit setter in the pinned writer constructor. */
    private static byte[] adapt(byte[] raw) {
        ClassWriter writer = new ClassWriter(0);
        int[] constructors = {0}, returns = {0};
        new ClassReader(raw).accept(new ClassVisitor(Opcodes.ASM9,writer) {
            @Override public MethodVisitor visitMethod(int access,String name,String descriptor,String signature,String[] exceptions) {
                MethodVisitor next = super.visitMethod(access,name,descriptor,signature,exceptions);
                if (!name.equals("<init>")) return next;
                if (!descriptor.equals("(Lorg/jacoco/core/instr/Instrumenter;Lorg/objectweb/asm/ClassReader;I)V"))
                    throw new IllegalArgumentException("writer constructor differs");
                constructors[0]++;
                return new MethodVisitor(Opcodes.ASM9,next) {
                    @Override public void visitInsn(int opcode) {
                        if (opcode == Opcodes.RETURN) {
                            returns[0]++;
                            super.visitVarInsn(Opcodes.ALOAD,0);
                            super.visitLdcInsn(MEMORY_BYTES); super.visitLdcInsn(OPERATIONS);
                            super.visitMethodInsn(Opcodes.INVOKEVIRTUAL,"org/objectweb/asm/ClassWriter","setComputeLimits","(IJ)V",false);
                        }
                        super.visitInsn(opcode);
                    }
                    @Override public void visitMaxs(int stack,int locals) { super.visitMaxs(Math.max(stack,4),locals); }
                };
            }
        },0);
        if (constructors[0] != 1 || returns[0] != 1) throw new IllegalArgumentException("writer patch cardinality differs");
        return writer.toByteArray();
    }

    /** SHA-256 is the artifact identity, independent of filesystem timestamps. */
    private static String sha(byte[] raw) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(raw));
    }
}
