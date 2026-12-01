package coverage.helper;

import java.net.URLClassLoader;
import java.nio.file.*;
import org.jacoco.core.instr.Instrumenter;
import org.jacoco.core.runtime.OfflineInstrumentationAccessGenerator;
import org.jacoco.agent.rt.RT;

/** Separate-JVM history fixture: produces genuine probes for each independently compiled Build. */
public final class OfflineRun {
    public static void main(String[] args) throws Exception {
        Path original = Paths.get(args[0]), transformed = Paths.get(args[1]);
        Instrumenter instrumenter = new Instrumenter(new OfflineInstrumentationAccessGenerator());
        try (java.util.stream.Stream<Path> paths = Files.walk(original)) {
            for (Path path : (Iterable<Path>) paths.filter(p -> p.toString().endsWith(".class"))::iterator) {
                Path output = transformed.resolve(original.relativize(path));
                Files.createDirectories(output.getParent());
                Files.write(output, instrumenter.instrument(Files.readAllBytes(path), path.toString()));
            }
        }
        try (URLClassLoader loader = new URLClassLoader(new java.net.URL[]{transformed.toUri().toURL()}, OfflineRun.class.getClassLoader())) {
            loader.loadClass("fixture.History").getMethod("exercise", boolean.class)
                .invoke(null, Boolean.parseBoolean(args[3]));
            Files.write(Paths.get(args[2]), RT.getAgent().getExecutionData(false));
        }
    }
}
