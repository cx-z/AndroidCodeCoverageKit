package platform.coverage;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.TreeMap;
import java.util.Map;
import java.util.stream.Stream;
import org.jacoco.core.instr.Instrumenter;

/** Derive expected identity from exact pre-JaCoCo bytes, with no execution input. */
public final class ClassInventory {
    /** Buffer output so malformed inputs cannot yield a seemingly complete index. */
    public static void main(String[] args) throws Exception {
        if (args.length != 1) throw new IllegalArgumentException("classes directory required");
        Map<String, String> rows = new TreeMap<>();
        java.util.Set<String> seen = new java.util.HashSet<>();
        try (Stream<Path> paths = Files.walk(Paths.get(args[0]))) {
            for (Path path : (Iterable<Path>) paths.filter(p -> p.toString().endsWith(".class"))::iterator) {
                if (Files.isSymbolicLink(path)) throw new IllegalArgumentException("symlink class");
                byte[] raw = Files.readAllBytes(path);
                String internalName = new org.objectweb.asm.ClassReader(raw).getClassName();
                if (!seen.add(internalName)) throw new IllegalArgumentException("duplicate class");
                final boolean[] visited = {false};
                new Instrumenter((id, name, count, visitor) -> {
                    visited[0] = true;
                    String row = name + "\t" + Long.toUnsignedString(id) + "\t" + count;
                    String previous = rows.put(name,row);
                    // Interfaces may request the same accessor for both their
                    // initialization method and clinit. It is one class identity.
                    if (!internalName.equals(name) || previous != null && !previous.equals(row))
                        throw new IllegalArgumentException("inconsistent class probe identity");
                    visitor.visitInsn(1);
                    return 1;
                }).instrument(raw, path.toString());
                // Interfaces without executable code can still be legitimate input.
                if (!visited[0]) {
                    org.objectweb.asm.ClassReader reader = new org.objectweb.asm.ClassReader(raw);
                    String name = reader.getClassName();
                    long id = org.jacoco.core.internal.data.CRC64.classId(raw);
                    if (rows.put(name, name + "\t" + Long.toUnsignedString(id) + "\t0") != null)
                        throw new IllegalArgumentException("duplicate class");
                }
            }
        }
        if (rows.isEmpty()) throw new IllegalArgumentException("empty class scope");
        for (String row : rows.values()) System.out.println(row);
    }
}
