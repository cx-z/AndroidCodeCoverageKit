package platform.coverage;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.stream.Stream;
import org.jacoco.core.analysis.Analyzer;
import org.jacoco.core.analysis.CoverageBuilder;
import org.jacoco.core.analysis.IClassCoverage;
import org.jacoco.core.analysis.IMethodCoverage;
import org.jacoco.core.analysis.ICounter;
import org.jacoco.core.data.ExecutionData;
import org.jacoco.core.instr.Instrumenter;
import org.jacoco.core.tools.ExecFileLoader;
import org.jacoco.report.IReportVisitor;
import org.jacoco.report.MultiSourceFileLocator;
import org.jacoco.report.xml.XMLFormatter;

/** Engine stage only. Caller must prove same-Build ownership and publish completion. */
public final class SameBuildReport {
    /** Validate every input independently before OR merging; never infer Build from class ID. */
    public static void main(String[] args) throws Exception {
        if (args.length < 3) throw new IllegalArgumentException("classes output-directory exec...");
        Path output = Paths.get(args[1]);
        if (Files.exists(output)) throw new IllegalArgumentException("output already exists");
        int profileStart = 2;
        java.util.Set<String> analysisClasses = null;
        boolean skipMethodStructure = false;
        while (profileStart < args.length && args[profileStart].startsWith("--")) {
            String option = args[profileStart++];
            if (option.equals("--analysis-classes") && analysisClasses == null && profileStart < args.length) {
                analysisClasses = new java.util.HashSet<>(Files.readAllLines(Paths.get(args[profileStart++]),StandardCharsets.UTF_8));
                if (analysisClasses.isEmpty()) throw new IllegalArgumentException("empty analysis selection");
            } else if (option.equals("--skip-method-structure") && !skipMethodStructure) {
                // The server must fully validate its immutable external graph first.
                // This affects graph extraction only, never exec validation or OR.
                skipMethodStructure = true;
            } else {
                throw new IllegalArgumentException("unknown, duplicate or incomplete option: " + option);
            }
        }
        if (profileStart == args.length) throw new IllegalArgumentException("exec required");
        Map<String, byte[]> originals = new TreeMap<>();
        Map<String, long[]> identities = new TreeMap<>();
        StringBuilder metadata = new StringBuilder();
        try (Stream<Path> paths = Files.walk(Paths.get(args[0]))) {
            for (Path path : (Iterable<Path>) paths.filter(p -> p.toString().endsWith(".class"))::iterator) {
                if (Files.isSymbolicLink(path)) throw new IllegalArgumentException("symlink original");
                byte[] raw = Files.readAllBytes(path);
                org.objectweb.asm.ClassReader reader = new org.objectweb.asm.ClassReader(raw);
                String name = reader.getClassName();
                org.objectweb.asm.tree.ClassNode node = new org.objectweb.asm.tree.ClassNode();
                reader.accept(node,org.objectweb.asm.ClassReader.SKIP_FRAMES);
                java.util.Base64.Encoder encoder = java.util.Base64.getEncoder();
                metadata.append(name).append('\t')
                    .append(encoder.encodeToString((node.sourceFile == null ? "" : node.sourceFile).getBytes(StandardCharsets.UTF_8))).append('\t')
                    .append(encoder.encodeToString((node.sourceDebug == null ? "" : node.sourceDebug).getBytes(StandardCharsets.UTF_8))).append('\n');
                if (identities.containsKey(name)) throw new IllegalArgumentException("duplicate class");
                if (analysisClasses == null || analysisClasses.contains(name)) originals.put(name,raw);
                long[] expected = {org.jacoco.core.internal.data.CRC64.classId(raw),0};
                new Instrumenter((id, internalName, probes, visitor) -> {
                    if (!name.equals(internalName) || id != expected[0]) throw new IllegalArgumentException("instrumenter identity mismatch");
                    expected[1] = probes;
                    visitor.visitInsn(1);
                    return 1;
                }).instrument(raw,name);
                identities.put(name,expected);
            }
        }
        if (originals.isEmpty()) throw new IllegalArgumentException("empty originals");
        if (analysisClasses != null && !identities.keySet().containsAll(analysisClasses))
            throw new IllegalArgumentException("analysis selection has unknown class");
        ExecFileLoader merged = new ExecFileLoader();
        for (int index = profileStart; index < args.length; index++) {
            File file = new File(args[index]);
            if (!file.isFile() || Files.isSymbolicLink(file.toPath()) || file.length() == 0 || file.length() > 32 * 1024 * 1024)
                throw new IllegalArgumentException("invalid execution input");
            ExecFileLoader input = new ExecFileLoader();
            input.load(file);
            if (input.getSessionInfoStore().getInfos().isEmpty()) throw new IllegalArgumentException("missing exec session");
            for (ExecutionData data : input.getExecutionDataStore().getContents()) {
                long[] expected = identities.get(data.getName());
                if (expected == null || expected[0] != data.getId() || expected[1] != data.getProbes().length)
                    throw new IllegalArgumentException("execution class/name/probe mismatch");
            }
            // ExecFileLoader owns JaCoCo's bitwise OR semantics and session union.
            merged.load(file);
        }
        CoverageBuilder coverage = new CoverageBuilder();
        Analyzer analyzer = new Analyzer(merged.getExecutionDataStore(),coverage);
        for (Map.Entry<String,byte[]> entry : originals.entrySet())
            if (analysisClasses == null || analysisClasses.contains(entry.getKey())) analyzer.analyzeClass(entry.getValue(),entry.getKey());
        StringBuilder rows = new StringBuilder("class\tsource\tmethod\tline\tcovered\tmissed\n");
        List<IClassCoverage> classes = new ArrayList<>(coverage.getClasses());
        classes.sort(Comparator.comparing(IClassCoverage::getName));
        for (IClassCoverage cls : classes) {
            if (cls.isNoMatch()) throw new IllegalArgumentException("unmatched class");
            for (IMethodCoverage method : cls.getMethods()) {
                for (int line = method.getFirstLine(); line <= method.getLastLine(); line++) {
                    ICounter instructions = method.getLine(line).getInstructionCounter();
                    if (instructions.getTotalCount() != 0) rows.append(cls.getName()).append('\t').append(cls.getSourceFileName())
                        .append('\t').append(method.getName()).append(method.getDesc()).append('\t').append(line)
                        .append('\t').append(instructions.getCoveredCount()).append('\t').append(instructions.getMissedCount()).append('\n');
                }
            }
        }
        ByteArrayOutputStream xml = new ByteArrayOutputStream();
        IReportVisitor visitor = new XMLFormatter().createVisitor(xml);
        visitor.visitInfo(merged.getSessionInfoStore().getInfos(),merged.getExecutionDataStore().getContents());
        visitor.visitBundle(coverage.getBundle("same-build"),new MultiSourceFileLocator(4));
        visitor.visitEnd();
        // No output is created for semantic failures. These files are engine
        // intermediates, never an immutable platform success on their own.
        Files.createDirectory(output);
        merged.save(output.resolve("merged.exec").toFile(),false);
        Files.write(output.resolve("jacoco.xml"),xml.toByteArray());
        if (!skipMethodStructure) {
            try (java.io.BufferedWriter structure = Files.newBufferedWriter(output.resolve("method-structure.tsv"),StandardCharsets.UTF_8)) {
                for (byte[] original : originals.values()) {
                    StringBuilder rowsForClass = new StringBuilder();
                    MethodStructure.append(rowsForClass,original);
                    structure.write(rowsForClass.toString());
                }
            }
        }
        Files.write(output.resolve("method-lines.tsv"),rows.toString().getBytes(StandardCharsets.UTF_8));
        Files.write(output.resolve("class-metadata.tsv"),metadata.toString().getBytes(StandardCharsets.UTF_8));
    }
}
