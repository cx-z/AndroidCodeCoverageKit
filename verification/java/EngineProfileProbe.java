import java.net.URL;
import java.net.URLClassLoader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.TreeMap;
import org.jacoco.core.instr.Instrumenter;
import org.jacoco.core.runtime.OfflineInstrumentationAccessGenerator;
import org.objectweb.asm.ClassReader;

/** Real instrumentation and JVM behavior checks, independent of any consumer. */
public final class EngineProfileProbe {
    /** Emit instrumented-byte identities, or execute both versions and save real exec. */
    public static void main(String[] args) throws Exception {
        if (args[0].equals("instrument")) {
            Instrumenter engine = new Instrumenter(new OfflineInstrumentationAccessGenerator());
            TreeMap<String,String> identities = new TreeMap<>();
            try (var paths = Files.walk(Path.of(args[1]))) {
                for (Path path : paths.filter(p -> p.toString().endsWith(".class")).toList()) {
                    byte[] original = Files.readAllBytes(path);
                    String name = new ClassReader(original).getClassName();
                    byte[] covered = engine.instrument(original,name);
                    identities.put(name,HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(covered)));
                    if (args.length == 3) {
                        Path output = Path.of(args[2],name+".class");
                        Files.createDirectories(output.getParent()); Files.write(output,covered);
                    }
                }
            }
            for (var item : identities.entrySet()) System.out.println(item.getKey()+"\t"+item.getValue());
        } else if (args[0].equals("execute")) {
            System.setProperty("jacoco-agent.output","none");
            try (var original = new URLClassLoader(new URL[]{Path.of(args[1]).toUri().toURL()});
                 var covered = new URLClassLoader(new URL[]{Path.of(args[2]).toUri().toURL()})) {
                var before = original.loadClass("ComplexFlow").getMethod("run",boolean.class);
                var after = covered.loadClass("ComplexFlow").getMethod("run",boolean.class);
                for (boolean flag : new boolean[]{false,true}) {
                    Object expected = before.invoke(null,flag), actual = after.invoke(null,flag);
                    if (!expected.equals(actual)) throw new AssertionError("instrumentation changed behavior");
                    System.out.println(flag+" -> "+actual);
                }
                Object agent = Class.forName("org.jacoco.agent.rt.RT").getMethod("getAgent").invoke(null);
                byte[] exec = (byte[])Class.forName("org.jacoco.agent.rt.IAgent")
                    .getMethod("getExecutionData",boolean.class).invoke(agent,false);
                Files.write(Path.of(args[3]),exec);
            }
        } else throw new IllegalArgumentException("unknown probe operation");
    }
}
