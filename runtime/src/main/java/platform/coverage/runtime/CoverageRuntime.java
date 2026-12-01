package platform.coverage.runtime;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.Application;
import android.content.Context;
import android.os.Bundle;
import android.os.Process;
import java.io.File;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.TimeZone;
import java.util.UUID;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import org.json.JSONObject;

/** One serial owner for probes, immutable disk objects, networking and receipts. */
public final class CoverageRuntime implements Application.ActivityLifecycleCallbacks {
    private static CoverageRuntime instance;
    private final ScheduledExecutorService owner = Executors.newSingleThreadScheduledExecutor();
    private final java.util.concurrent.ExecutorService network = Executors.newSingleThreadExecutor();
    private final Application application;
    private final String launch = UUID.randomUUID().toString();
    private volatile String status = "initializing";
    private JSONObject metadata;
    private DurableQueue queue;
    private Object agent;
    private Method capture;
    private int foregroundActivities;
    private List<File> uploadBatch;
    private int uploadIndex;
    private int uploaded;
    private int uploadFailures;
    private boolean snapshotSaved;
    private boolean uploading;
    private String lastUploadStatus = "not uploaded";

    /** Main-process only. A Coverage Debug host retains this object for its process lifetime. */
    public static synchronized CoverageRuntime install(Application application) {
        if (instance == null) instance = new CoverageRuntime(application);
        return instance;
    }

    private CoverageRuntime(Application application) {
        this.application = application;
        if (!isMainProcess(application)) {
            status = "unavailable: secondary process";
            owner.shutdown();
            network.shutdown();
            return;
        }
        application.registerActivityLifecycleCallbacks(this);
        owner.execute(() -> perform(() -> {
            queue = new DurableQueue(new File(application.getNoBackupFilesDir(),"coverage-v1"));
            byte[] raw;
            try (java.io.InputStream input = application.getAssets().open("coverage/build.json");
                 java.io.ByteArrayOutputStream output = new java.io.ByteArrayOutputStream()) {
                byte[] buffer = new byte[4096];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    output.write(buffer,0,count);
                    if (output.size() > 65536) throw new IllegalStateException("invalid metadata");
                }
                raw = output.toByteArray();
            }
            metadata = new JSONObject(new String(raw,StandardCharsets.UTF_8));
            if (metadata.getInt("schema_version") != 2 || !metadata.getString("platform").equals("android") ||
                !metadata.getString("coverage_engine").equals("jacoco") || !metadata.getString("jacoco_version").equals("0.8.16") ||
                !metadata.getString("process_scope").equals("main") || !metadata.getString("application_id").equals(application.getPackageName()))
                throw new IllegalStateException("metadata identity mismatch");
            for (String key : new String[]{"build_id","cycle_id"}) UUID.fromString(metadata.getString(key));
            Class<?> runtime = Class.forName("org.jacoco.agent.rt.RT");
            agent = runtime.getMethod("getAgent").invoke(null);
            Class<?> api = Class.forName("org.jacoco.agent.rt.IAgent");
            if (!"0.8.16.202610240946".equals(api.getMethod("getVersion").invoke(agent))) throw new IllegalStateException("runtime version mismatch");
            capture = api.getMethod("getExecutionData",boolean.class);
            save("initialization");
        }));
        owner.scheduleWithFixedDelay(() -> {
            if (foregroundActivities > 0) perform(() -> save("foreground_periodic"));
        },30,30,TimeUnit.SECONDS);
    }

    /** UI reads one immutable status string; it never accesses queue state. */
    public String status() { return status; }

    /** Explicit user operation. Snapshot first; then upload original pending objects. */
    public void upload() {
        if (owner.isShutdown()) return;
        owner.execute(() -> perform(() -> {
            if (uploading) { status = "upload already running"; return; }
            snapshotSaved = true;
            try { save("user_upload"); } catch (Exception error) { snapshotSaved = false; }
            if (queue == null) throw new IllegalStateException("queue unavailable");
            uploadBatch = queue.pending();
            uploadIndex = uploaded = uploadFailures = 0;
            uploading = true;
            uploadNext();
        }));
    }

    /** Only this owner reads queue state; the network executor receives frozen request values. */
    private void uploadNext() {
        while (uploadIndex < uploadBatch.size()) {
            final File directory = uploadBatch.get(uploadIndex++);
            final JSONObject envelope;
            final byte[] payload;
            try {
                envelope = queue.load(directory);
                payload = queue.payload(directory,envelope);
            } catch (Exception failure) {
                uploadFailures++;
                continue;
            }
            lastUploadStatus = "uploading saved snapshot";
            status = lastUploadStatus;
            network.execute(() -> {
                JSONObject receipt = null;
                boolean failed = false;
                try { receipt = new RunUploader().send(envelope,payload); }
                catch (Exception failure) { failed = true; }
                final JSONObject response = receipt;
                final boolean networkFailed = failed;
                owner.execute(() -> {
                    if (networkFailed) uploadFailures++;
                    else {
                        try { queue.acknowledge(directory,envelope,response); uploaded++; }
                        catch (Exception failure) { uploadFailures++; }
                    }
                    uploadNext();
                });
            });
            return;
        }
        uploading = false;
        uploadBatch = null;
        lastUploadStatus = "durable receipts: " + uploaded + "; retained failures: " + uploadFailures +
            (snapshotSaved ? "" : "; current snapshot unavailable");
        status = lastUploadStatus;
    }

    private void save(String reason) throws Exception {
        if (queue == null || capture == null || agent == null) throw new IllegalStateException("coverage unavailable");
        // false is essential: all snapshots remain cumulative within this launch.
        byte[] execution = (byte[])capture.invoke(agent,false);
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'",Locale.ROOT);
        format.setTimeZone(TimeZone.getTimeZone("UTC"));
        JSONObject run = new JSONObject().put("schema_version",2).put("platform","android")
            .put("profile_format","jacoco_exec").put("run_id",UUID.randomUUID().toString())
            .put("device_id",queue.installation()).put("process_id",Process.myPid()).put("launch_id",launch)
            .put("captured_at",format.format(new Date())).put("trigger_reason",reason)
            .put("app_state",foregroundActivities > 0 ? "foreground" : "background");
        for (String key : new String[]{"cycle_id","build_id","application_id","variant","jacoco_version"}) run.put(key,metadata.get(key));
        JSONObject connection = new JSONObject();
        for (String key : new String[]{"server_url","run_upload_token"}) connection.put(key,metadata.getString(key));
        queue.save(run,connection,execution);
        status = "snapshot durable; " + lastUploadStatus;
    }

    private interface Work { void run() throws Exception; }
    private void perform(Work work) {
        try { work.run(); } catch (Exception failure) {
            // Do not propagate exception text from reflection, HTTP or metadata;
            // these may contain private credentials. Pending objects stay intact.
            status = (agent == null || capture == null ? "capture unavailable" : "operation failed") +
                "; pending retained (" + failure.getClass().getSimpleName() + "); " + lastUploadStatus;
        }
    }

    private static boolean isMainProcess(Application application) {
        ActivityManager manager = (ActivityManager)application.getSystemService(Context.ACTIVITY_SERVICE);
        List<ActivityManager.RunningAppProcessInfo> processes = manager.getRunningAppProcesses();
        if (processes != null) for (ActivityManager.RunningAppProcessInfo process : processes)
            if (process.pid == Process.myPid()) return application.getPackageName().equals(process.processName);
        return false;
    }

    @Override public void onActivityStarted(Activity activity) {
        owner.execute(() -> { foregroundActivities++; });
    }
    @Override public void onActivityStopped(Activity activity) {
        owner.execute(() -> {
            foregroundActivities = Math.max(0,foregroundActivities - 1);
            if (foregroundActivities == 0) perform(() -> save("background"));
        });
    }
    @Override public void onActivityCreated(Activity activity, Bundle state) {}
    @Override public void onActivityResumed(Activity activity) {}
    @Override public void onActivityPaused(Activity activity) {}
    @Override public void onActivitySaveInstanceState(Activity activity, Bundle state) {}
    @Override public void onActivityDestroyed(Activity activity) {}
}
