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
    private boolean metadataReady;
    private DurableQueue queue;
    private DurableQueue.Counts queueCounts;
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
    private CoverageServerConfiguration configuration;
    private boolean diagnosing;
    private String batchServerURL;
    private long configurationRevision;
    private String consoleMessage = "等待验证：GET /health 不鉴权，上传使用测试包内受限凭证。";
    private CoverageConsoleState.Tone consoleTone = CoverageConsoleState.Tone.IDLE;
    private String coverageSummary = "正在读取本地 Coverage 状态…";
    private int lastSnapshotSize;
    private long lastSnapshotMilliseconds;
    private volatile CoverageConsoleState consoleState = new CoverageConsoleState("", false,
        "正在读取本地 Coverage 状态…", "正在初始化…", false, false, false, false, false, 0, CoverageConsoleState.Tone.IDLE);

    /** Main-process only. A Coverage Debug host retains this object for its process lifetime. */
    public static synchronized CoverageRuntime install(Application application) {
        if (instance == null) instance = new CoverageRuntime(application);
        return instance;
    }

    private CoverageRuntime(Application application) {
        this.application = application;
        if (!isMainProcess(application)) {
            status = "unavailable: secondary process";
            consoleState = new CoverageConsoleState("", false, "仅支持主进程", status, false, false, false, false, false, 0, CoverageConsoleState.Tone.FAILURE);
            owner.shutdown();
            network.shutdown();
            return;
        }
        application.registerActivityLifecycleCallbacks(this);
        owner.execute(() -> perform(() -> {
            configuration = new CoverageServerConfiguration(application);
            queue = new DurableQueue(new File(application.getNoBackupFilesDir(),"coverage-v1"));
            rescanQueueCounts();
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
            metadataReady = true;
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

    /** Open the SDK-owned console without any host UI, theme or networking dependency. */
    public void openConsole(Activity activity) {
        activity.startActivity(new android.content.Intent(activity, CoverageConsoleActivity.class));
    }

    /** The main thread reads one immutable snapshot and never traverses queue files. */
    CoverageConsoleState consoleState() { return consoleState; }

    /** Explicit configuration edits run on the same owner as capture and batch preparation. */
    void saveServerURL(String text) {
        consoleAction(() -> {
            String url = CoverageServerConfiguration.normalize(text);
            configuration.save(url);
            configurationRevision++;
            consoleMessage = "地址已保存\nServer URL：" + url;
            consoleTone = CoverageConsoleState.Tone.SUCCESS;
        });
    }

    /** Restore the current package default; pending identity and credentials stay untouched. */
    void restoreServerURL() {
        consoleAction(() -> {
            if (!metadataReady || metadata.optString("server_url").isEmpty())
                throw new IllegalStateException("当前测试包缺少默认服务地址。");
            configuration.restore();
            configurationRevision++;
            consoleMessage = "已恢复包内默认地址，本地 pending 和覆盖计数未改变。";
            consoleTone = CoverageConsoleState.Tone.SUCCESS;
        });
    }

    /** Validate and freeze the typed URL when the user explicitly starts a diagnostic. */
    void diagnose(String text, boolean probe) {
        consoleAction(() -> {
            final String url = prepareServerURL(text, probe);
            final String token = probe ? metadata.getString("run_upload_token") : "";
            diagnosing = true;
            consoleMessage = probe ? "正在上传测试文件…" : "正在检查连接…";
            consoleTone = CoverageConsoleState.Tone.WORKING;
            network.execute(() -> {
                String result;
                boolean success = false;
                try { result = new CoverageProbeClient().execute(url, token, probe); success = true; }
                catch (CoverageProbeClient.Failure error) { result = error.getMessage(); }
                catch (java.net.SocketTimeoutException error) { result = "请求超时，请检查服务、Wi-Fi 和 VPN。"; }
                catch (java.net.UnknownHostException error) { result = "地址解析失败，请检查 IP 或 .local 主机名。"; }
                catch (Exception error) { result = "网络或响应校验失败，请检查服务地址、Wi-Fi、VPN 和系统网络设置。"; }
                final String message = result;
                final boolean succeeded = success;
                owner.execute(() -> {
                    diagnosing = false;
                    consoleMessage = message;
                    consoleTone = succeeded ? CoverageConsoleState.Tone.SUCCESS : CoverageConsoleState.Tone.FAILURE;
                    publishConsoleState();
                });
            });
        });
    }

    /** Validate before persisting; merely opening the page never saves or contacts the service. */
    private String prepareServerURL(String text, boolean requiresPackageToken) throws Exception {
        if (requiresPackageToken && (!metadataReady || metadata.optString("run_upload_token").trim().isEmpty()))
            throw new IllegalStateException("当前测试包缺少有效的 Coverage 元数据或受限上传凭证。");
        String url = CoverageServerConfiguration.normalize(text);
        // An obsolete package URL must not prevent a valid user correction from being saved.
        String packageURL = metadataReady ? metadata.optString("server_url") : "";
        if (configuration.override() != null || !url.equals(packageURL)) {
            configuration.save(url);
            configurationRevision++;
        }
        return url;
    }

    /** Keep console operations serialized; only known local validation messages reach the UI. */
    private void consoleAction(Work work) {
        consoleAction(work, false);
    }

    /** Upload preparation also preserves the public status API's sanitized failure signal. */
    private void consoleAction(Work work, boolean uploadOperation) {
        if (owner.isShutdown()) return;
        owner.execute(() -> {
            if (uploading || diagnosing) return;
            try { work.run(); }
            catch (Exception error) {
                if (uploadOperation) reportFailure(error);
                consoleTone = CoverageConsoleState.Tone.FAILURE;
                consoleMessage = error instanceof IllegalArgumentException || error instanceof IllegalStateException
                    ? error.getMessage() : "Coverage 配置或本地数据不可用，未发起请求。";
            }
            refreshCoverageSummary();
            publishConsoleState();
        });
    }

    /** Publish only public metadata and an immutable form state; credentials are never exposed. */
    private void publishConsoleState() {
        String override = configuration == null ? null : configuration.override();
        consoleState = new CoverageConsoleState(override != null ? override : metadata == null ? "" : metadata.optString("server_url"),
            override != null, coverageSummary, consoleMessage + "\n\n运行状态：" + status,
            uploading || diagnosing, configuration != null,
            configuration != null && metadataReady && !metadata.optString("server_url").isEmpty(),
            configuration != null && metadataReady && !metadata.optString("run_upload_token").trim().isEmpty(),
            configuration != null && queue != null, configurationRevision,
            uploading || diagnosing ? CoverageConsoleState.Tone.WORKING : consoleTone);
    }

    /** Full validation is limited to initialization, batch boundaries and recovery after a save failure. */
    private void rescanQueueCounts() {
        try { queueCounts = queue == null ? null : queue.counts(); }
        catch (Exception error) { queueCounts = null; }
    }

    /** Render owner-maintained counters without reading historical files on every upload callback. */
    private void refreshCoverageSummary() {
        if (queue == null) return;
        String counts = queueCounts == null ? "本地计数暂不可用，已保留原始数据。"
            : "pending：" + queueCounts.pending + "  uploaded：" + queueCounts.uploaded;
        JSONObject current = metadata == null ? new JSONObject() : metadata;
        coverageSummary = "Cycle：" + current.optString("cycle_id", "无") + "\nBuild：" + current.optString("build_id", "无") +
            "\nVariant：" + current.optString("variant", "无") + "\n" + counts +
            "\n最近上传失败：" + uploadFailures + "（失败数据继续保留）\n跨启动合并：Android 暂不支持，逐份上传原始 .exec。";
        if (lastSnapshotSize > 0) coverageSummary += "\n最近快照：" + lastSnapshotSize + " 字节，" + lastSnapshotMilliseconds + " ms";
    }

    /** Explicit user operation. Snapshot first; then upload original pending objects. */
    public void upload() {
        upload(null);
    }

    /** Freeze the effective destination for this batch while retaining each Run's original token. */
    void upload(String text) {
        consoleAction(() -> {
            String effective = configuration.override();
            // Untouched trusted package defaults retain the legacy per-envelope route, including isolated fixtures.
            boolean packageDefault = effective == null && (text == null || metadataReady && text.trim().equals(metadata.optString("server_url")));
            batchServerURL = packageDefault ? null : prepareServerURL(text != null ? text : effective, false);
            snapshotSaved = true;
            try { save("user_upload"); } catch (Exception error) { snapshotSaved = false; }
            if (queue == null) throw new IllegalStateException("queue unavailable");
            uploadBatch = queue.pending();
            rescanQueueCounts();
            uploadIndex = uploaded = uploadFailures = 0;
            uploading = true;
            consoleMessage = "正在刷新并上传覆盖数据…";
            consoleTone = CoverageConsoleState.Tone.WORKING;
            refreshCoverageSummary();
            uploadNext();
        }, true);
    }

    /** Only this owner reads queue state; the network executor receives frozen request values. */
    private void uploadNext() {
        while (uploadIndex < uploadBatch.size()) {
            final File directory = uploadBatch.get(uploadIndex++);
            final JSONObject envelope;
            final byte[] payload;
            final String destination;
            try {
                envelope = queue.load(directory);
                payload = queue.payload(directory,envelope);
                destination = batchServerURL != null ? batchServerURL : envelope.getJSONObject("connection").getString("server_url");
            } catch (Exception failure) {
                uploadFailures++;
                continue;
            }
            lastUploadStatus = "uploading saved snapshot";
            status = lastUploadStatus;
            network.execute(() -> {
                JSONObject receipt = null;
                boolean failed = false;
                try { receipt = new RunUploader().send(envelope,payload,destination); }
                catch (Exception failure) { failed = true; }
                final JSONObject response = receipt;
                final boolean networkFailed = failed;
                owner.execute(() -> {
                    if (networkFailed) uploadFailures++;
                    else {
                        try {
                            queue.acknowledge(directory,envelope,response);
                            uploaded++;
                            if (queueCounts != null) { queueCounts.pending--; queueCounts.uploaded++; }
                        } catch (Exception failure) {
                            uploadFailures++;
                            // A receipt may already be durable; reconcile once at the batch boundary.
                            queueCounts = null;
                        }
                    }
                    uploadNext();
                    refreshCoverageSummary();
                    publishConsoleState();
                });
            });
            return;
        }
        uploading = false;
        uploadBatch = null;
        lastUploadStatus = "durable receipts: " + uploaded + "; retained failures: " + uploadFailures +
            (snapshotSaved ? "" : "; current snapshot unavailable");
        status = lastUploadStatus;
        consoleMessage = "覆盖数据上传结束\n已确认：" + uploaded + "；失败保留：" + uploadFailures +
            (snapshotSaved ? "" : "\n最新快照生成失败，已尝试上传此前保留数据。");
        consoleTone = uploadFailures == 0 && snapshotSaved ? CoverageConsoleState.Tone.SUCCESS : CoverageConsoleState.Tone.FAILURE;
        rescanQueueCounts();
        refreshCoverageSummary();
    }

    private void save(String reason) throws Exception {
        long started = System.nanoTime();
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
        try { queue.save(run,connection,execution); }
        catch (Exception failure) { queueCounts = null; throw failure; }
        if (queueCounts != null) queueCounts.pending++;
        lastSnapshotSize = execution.length;
        lastSnapshotMilliseconds = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
        status = "snapshot durable; " + lastUploadStatus;
    }

    private interface Work { void run() throws Exception; }
    private void perform(Work work) {
        try { work.run(); } catch (Exception failure) {
            reportFailure(failure);
        }
        if (queueCounts == null && !uploading) rescanQueueCounts();
        refreshCoverageSummary();
        publishConsoleState();
    }

    /** Never expose reflection, transport or metadata exception text through the public status API. */
    private void reportFailure(Exception failure) {
        status = (agent == null || capture == null ? "capture unavailable" : "operation failed") +
            "; pending retained (" + failure.getClass().getSimpleName() + "); " + lastUploadStatus;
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
