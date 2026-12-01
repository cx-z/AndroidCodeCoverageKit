package platform.coverage.runtime;

import android.system.Os;
import android.system.OsConstants;
import java.io.File;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Iterator;
import java.util.List;
import org.json.JSONObject;

/** Private disk primitives. All callers are confined to the runtime's serial owner. */
final class QueueFiles {
    static byte[] read(File file) throws Exception {
        if (file.length() > 32 * 1024 * 1024) throw new IllegalStateException("queue file exceeds limit");
        try (FileInputStream stream = new FileInputStream(file);
             java.io.ByteArrayOutputStream output = new java.io.ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int count;
            while ((count = stream.read(buffer)) != -1) {
                output.write(buffer, 0, count);
                if (output.size() > 32 * 1024 * 1024) throw new IllegalStateException("queue file exceeds limit");
            }
            return output.toByteArray();
        }
    }

    static String sha(byte[] bytes) throws Exception {
        StringBuilder result = new StringBuilder();
        for (byte b : MessageDigest.getInstance("SHA-256").digest(bytes)) result.append(String.format(java.util.Locale.ROOT,"%02x", b & 255));
        return result.toString();
    }

    /** Canonical primitive-only metadata matches the server's UTF-8 sorted JSON hash. */
    static byte[] canonical(JSONObject object) throws Exception {
        List<String> keys = new ArrayList<>();
        Iterator<String> iterator = object.keys();
        while (iterator.hasNext()) keys.add(iterator.next());
        Collections.sort(keys);
        StringBuilder json = new StringBuilder("{");
        for (String key : keys) {
            if (json.length() > 1) json.append(',');
            Object value = object.get(key);
            if (!(value instanceof String || value instanceof Number || value instanceof Boolean))
                throw new IllegalArgumentException("metadata must contain primitives");
            json.append(JSONObject.quote(key)).append(':').append(value instanceof String ? JSONObject.quote((String)value) : value.toString());
        }
        return json.append('}').toString().getBytes(StandardCharsets.UTF_8);
    }

    static void sync(File directory) throws Exception {
        if (!directory.isDirectory()) throw new IllegalStateException("directory unavailable");
        FileDescriptor descriptor = Os.open(directory.getAbsolutePath(), OsConstants.O_RDONLY, 0);
        try { Os.fsync(descriptor); } finally { Os.close(descriptor); }
    }

    static void mkdir(File directory) throws Exception {
        if (directory.isDirectory()) return;
        File parent = directory.getParentFile();
        if (parent != null && !parent.isDirectory()) mkdir(parent);
        if (!directory.mkdir() && !directory.isDirectory()) throw new IllegalStateException("queue directory unavailable");
        sync(directory);
        if (parent != null) sync(parent);
    }

    /** New immutable file: write, fsync, validate, rename, directory fsync. */
    static void publish(File target, byte[] bytes) throws Exception {
        if (target.exists()) throw new IllegalStateException("immutable queue file already exists");
        File temporary = new File(target.getParentFile(), ".tmp-" + java.util.UUID.randomUUID());
        try (FileOutputStream stream = new FileOutputStream(temporary)) {
            stream.write(bytes);
            stream.getFD().sync();
        }
        if (!sha(bytes).equals(sha(read(temporary)))) throw new IllegalStateException("queue write verification failed");
        if (!temporary.renameTo(target)) throw new IllegalStateException("queue rename failed");
        sync(target.getParentFile());
    }
}
