package coverage.helper;

import java.io.File;
import org.jacoco.core.data.ExecutionData;
import org.jacoco.core.tools.ExecFileLoader;

/** Generates explicit wrong-ID/probe negative controls from a real device export. */
public final class CorruptExecution {
    public static void main(String[] args) throws Exception {
        ExecFileLoader source = new ExecFileLoader();
        source.load(new File(args[0]));
        ExecFileLoader target = new ExecFileLoader();
        boolean changed = false;
        for (ExecutionData data : source.getExecutionDataStore().getContents()) {
            if (!changed) {
                long id = args[2].equals("id") ? data.getId() ^ 1 : data.getId();
                int count = data.getProbes().length + (args[2].equals("probes") ? 1 : 0);
                boolean[] probes = java.util.Arrays.copyOf(data.getProbes(), count);
                probes[0] = true; // Exec writer omits entries with no hits; keep the negative control observable.
                target.getExecutionDataStore().put(new ExecutionData(id, data.getName(), probes));
                changed = true;
            } else target.getExecutionDataStore().put(data);
        }
        if (!changed) throw new IllegalArgumentException("control requires real entries");
        target.save(new File(args[1]), false);
    }
}
