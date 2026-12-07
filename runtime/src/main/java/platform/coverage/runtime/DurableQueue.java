package platform.coverage.runtime;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import org.json.JSONObject;

/** Immutable cumulative snapshots, retained under their original package credentials. */
final class DurableQueue {
    private final File root;
    private static final long MAX_BYTES = 128L * 1024 * 1024;

    DurableQueue(File root) throws Exception {
        this.root = root;
        QueueFiles.mkdir(root);
        recover(root);
    }

    /** Complete an interrupted snapshot only after validating its original immutable identity. */
    private void recover(File directory) throws Exception {
        File[] children = directory.listFiles();
        if (children == null) throw new IllegalStateException("queue recovery enumeration failed");
        for (File child : children) {
            if (!child.isDirectory()) continue;
            if (child.getName().startsWith(".tmp-")) {
                if (!new File(child,"envelope.json").isFile() || !new File(child,"payload.exec").isFile()) continue;
                JSONObject envelope = load(child);
                JSONObject metadata = envelope.getJSONObject("metadata");
                payload(child,envelope);
                String build = metadata.getString("build_id"),launch = metadata.getString("launch_id"),run = metadata.getString("run_id");
                for (String id : new String[]{build,launch,run})
                    if (!UUID.fromString(id).toString().equals(id)) throw new IllegalStateException("recovery identity invalid");
                File expected = new File(root,build+"/main/"+launch);
                if (!child.getParentFile().getCanonicalFile().equals(expected.getCanonicalFile()))
                    throw new IllegalStateException("recovery cannot rebind package identity");
                File target = new File(expected,run);
                if (target.exists()) throw new IllegalStateException("recovery conflict; both objects retained");
                for (String name : new String[]{"envelope.json","payload.exec"})
                    try (java.io.FileOutputStream stream = new java.io.FileOutputStream(new File(child,name),true)) { stream.getFD().sync(); }
                QueueFiles.sync(child);
                if (!child.renameTo(target)) throw new IllegalStateException("snapshot recovery rename failed");
                QueueFiles.sync(expected);
            } else recover(child);
        }
    }

    String installation() throws Exception {
        File identity = new File(root, "installation");
        if (!identity.exists()) QueueFiles.publish(identity, UUID.randomUUID().toString().getBytes(StandardCharsets.UTF_8));
        String value = new String(QueueFiles.read(identity), StandardCharsets.UTF_8);
        if (!UUID.fromString(value).toString().equals(value)) throw new IllegalStateException("installation identity invalid");
        return value;
    }

    private long size(File file) throws Exception {
        if (!file.isDirectory()) return file.length();
        long result = 0;
        File[] children = file.listFiles();
        if (children == null) throw new IllegalStateException("queue unreadable");
        for (File child : children) result += size(child);
        return result;
    }

    void save(JSONObject metadata, JSONObject connection, byte[] execution) throws Exception {
        if (execution.length < 5 || execution[0] != 1 || (execution[1] & 255) != 0xc0 || (execution[2] & 255) != 0xc0 ||
            execution[3] != 0x10 || execution[4] != 7)
            throw new IllegalStateException("runtime returned invalid exec");
        byte[] metadataBytes = QueueFiles.canonical(metadata);
        JSONObject envelope = new JSONObject().put("metadata", metadata).put("sha256", QueueFiles.sha(execution))
            .put("size", execution.length).put("metadata_sha256", QueueFiles.sha(metadataBytes)).put("connection", connection);
        byte[] envelopeBytes = envelope.toString().getBytes(StandardCharsets.UTF_8);
        if (size(root) + execution.length + envelopeBytes.length > MAX_BYTES)
            throw new IllegalStateException("queue full; pending snapshots retained");
        File parent = new File(root, metadata.getString("build_id") + "/main/" + metadata.getString("launch_id"));
        QueueFiles.mkdir(parent);
        File staging = new File(parent, ".tmp-" + metadata.getString("run_id"));
        QueueFiles.mkdir(staging);
        QueueFiles.publish(new File(staging, "payload.exec"), execution);
        QueueFiles.publish(new File(staging, "envelope.json"), envelopeBytes);
        File complete = new File(parent, metadata.getString("run_id"));
        if (complete.exists() || !staging.renameTo(complete)) throw new IllegalStateException("snapshot publish failed");
        QueueFiles.sync(parent);
    }

    List<File> pending() throws Exception {
        List<File> result = new ArrayList<>();
        collect(root, result);
        return result;
    }

    /** Tiny owner-confined accumulator for one read-only queue traversal. */
    static final class Counts {
        int pending;
        int uploaded;
    }

    /** Counts never trigger recovery, receipt re-sync or payload cleanup. */
    Counts counts() throws Exception {
        Counts counts = new Counts();
        count(root, counts);
        return counts;
    }

    private void count(File directory, Counts counts) throws Exception {
        File[] children = directory.listFiles();
        if (children == null) throw new IllegalStateException("queue enumeration failed");
        for (File child : children) {
            if (!child.isDirectory() || child.getName().startsWith(".tmp-")) continue;
            File receipt = new File(child, "receipt.json");
            if (new File(child, "envelope.json").exists()) {
                if (receipt.exists()) {
                    verifyReceipt(child, load(child), new JSONObject(new String(QueueFiles.read(receipt), StandardCharsets.UTF_8)));
                    counts.uploaded++;
                } else counts.pending++;
            } else count(child, counts);
        }
    }

    private void collect(File directory, List<File> result) throws Exception {
        File[] children = directory.listFiles();
        if (children == null) throw new IllegalStateException("queue enumeration failed");
        for (File child : children) {
            if (child.isDirectory() && !child.getName().startsWith(".tmp-")) {
                if (new File(child, "envelope.json").exists()) {
                    // Receipt validation precedes acknowledgement and payload cleanup.
                    if (!new File(child,"receipt.json").exists()) result.add(child);
                    else {
                        JSONObject envelope = load(child);
                        verifyReceipt(child, envelope, new JSONObject(new String(QueueFiles.read(new File(child,"receipt.json")),StandardCharsets.UTF_8)));
                        // Recovery after receipt rename, before directory sync or
                        // cleanup: re-persist that receipt before deleting payload.
                        try (java.io.FileOutputStream stream = new java.io.FileOutputStream(new File(child,"receipt.json"),true)) {
                            stream.getFD().sync();
                        }
                        QueueFiles.sync(child);
                        File payload = new File(child,"payload.exec");
                        if (payload.exists()) payload(child,envelope);
                        if (payload.exists() && !payload.delete()) throw new IllegalStateException("confirmed payload cleanup failed");
                        QueueFiles.sync(child);
                    }
                } else collect(child, result);
            }
        }
    }

    JSONObject load(File directory) throws Exception {
        return new JSONObject(new String(QueueFiles.read(new File(directory,"envelope.json")), StandardCharsets.UTF_8));
    }

    byte[] payload(File directory, JSONObject envelope) throws Exception {
        byte[] raw = QueueFiles.read(new File(directory,"payload.exec"));
        if (raw.length != envelope.getLong("size") || !QueueFiles.sha(raw).equals(envelope.getString("sha256")) ||
            !QueueFiles.sha(QueueFiles.canonical(envelope.getJSONObject("metadata"))).equals(envelope.getString("metadata_sha256")))
            throw new IllegalStateException("pending snapshot identity changed");
        return raw;
    }

    void verifyReceipt(File directory, JSONObject envelope, JSONObject receipt) throws Exception {
        JSONObject metadata = envelope.getJSONObject("metadata");
        for (String key : new String[]{"run_id","cycle_id","build_id","profile_format"})
            if (!metadata.get(key).equals(receipt.get(key))) throw new IllegalStateException("receipt identity mismatch");
        for (String key : new String[]{"sha256","metadata_sha256"})
            if (!envelope.get(key).equals(receipt.get(key))) throw new IllegalStateException("receipt digest mismatch");
        for (String key : new String[]{"build_registered","analyzable","idempotent_replay"})
            if (!(receipt.get(key) instanceof Boolean)) throw new IllegalStateException("invalid receipt boolean");
        boolean uploaded = receipt.getString("run_state").equals("uploaded");
        Object size = receipt.get("size");
        if (receipt.getBoolean("build_registered") != uploaded || receipt.getBoolean("analyzable") != uploaded ||
            !(size instanceof Integer || size instanceof Long) || !(receipt.get("received_at") instanceof String) || receipt.getString("received_at").isEmpty())
            throw new IllegalStateException("inconsistent receipt");
        if (receipt.getLong("size") != envelope.getLong("size") || !receipt.getString("status").equals("accepted") ||
            !(receipt.getString("run_state").equals("uploaded") || receipt.getString("run_state").equals("pending_build")))
            throw new IllegalStateException("receipt state mismatch");
    }

    void acknowledge(File directory, JSONObject envelope, JSONObject receipt) throws Exception {
        verifyReceipt(directory, envelope, receipt);
        payload(directory,envelope);
        File target = new File(directory,"receipt.json");
        QueueFiles.publish(target, receipt.toString().getBytes(StandardCharsets.UTF_8));
        // Keep the durable receipt/envelope; only confirmed bytes may be removed.
        File payload = new File(directory,"payload.exec");
        if (payload.exists() && !payload.delete()) throw new IllegalStateException("confirmed payload cleanup failed");
        QueueFiles.sync(directory);
    }
}
