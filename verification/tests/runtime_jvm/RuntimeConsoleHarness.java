package platform.coverage.runtime;

import android.app.Application;
import com.sun.net.httpserver.HttpServer;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.BooleanSupplier;
import java.util.zip.GZIPInputStream;
import org.json.JSONObject;

/** Real runtime orchestration with temporary files and a loopback server; no Android durability claims. */
public final class RuntimeConsoleHarness {
    private static final byte[] EXEC = {1, (byte)0xc0, (byte)0xc0, 0x10, 7, 0};
    private final File root;
    private final DurableQueue queue;
    private final HttpServer server;
    private final String origin;
    private final List<File> pending = new ArrayList<>();
    private final AtomicInteger requests = new AtomicInteger();
    private final AtomicReference<Throwable> serverFailure = new AtomicReference<>();
    private final CountDownLatch firstRequest = new CountDownLatch(1);
    private final CountDownLatch secondRequest = new CountDownLatch(1);
    private final CountDownLatch releaseFirst = new CountDownLatch(1);
    private final CountDownLatch releaseSecond = new CountDownLatch(1);
    private final boolean countCase;

    private RuntimeConsoleHarness(boolean countCase, File root) throws Exception {
        this.countCase = countCase;
        this.root = root;
        Files.createDirectories(root.toPath());
        queue = new DurableQueue(new File(root, "coverage-v1"));
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        origin = "http://127.0.0.1:" + server.getAddress().getPort();
        server.createContext("/api/v1/runs", exchange -> {
            try {
                ByteArrayOutputStream body = new ByteArrayOutputStream();
                try (GZIPInputStream input = new GZIPInputStream(exchange.getRequestBody())) {
                    byte[] buffer = new byte[4096];
                    int count;
                    while ((count = input.read(buffer)) != -1) body.write(buffer, 0, count);
                }
                String text = new String(body.toByteArray(), StandardCharsets.UTF_8);
                File match = null;
                for (File file : pending)
                    if (text.contains(queue.load(file).getJSONObject("metadata").getString("run_id"))) match = file;
                check(match != null, "unexpected Run identity");
                check("Bearer fixture-original-secret".equals(exchange.getRequestHeaders().getFirst("Authorization")), "token rebound");
                int index = requests.incrementAndGet();
                if (countCase && index == 1) { firstRequest.countDown(); check(releaseFirst.await(10, TimeUnit.SECONDS), "first release"); }
                if (countCase && index == 2) { secondRequest.countDown(); check(releaseSecond.await(10, TimeUnit.SECONDS), "second release"); }
                byte[] response = receipt(queue.load(match)).toString().getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(201, response.length);
                exchange.getResponseBody().write(response);
            } catch (Throwable error) {
                serverFailure.set(error);
                exchange.sendResponseHeaders(500, -1);
            } finally { exchange.close(); }
        });
        server.start();
        JSONObject metadata = new JSONObject().put("schema_version", 2).put("platform", "android")
            .put("coverage_engine", "jacoco").put("jacoco_version", "0.8.16").put("process_scope", "main")
            .put("application_id", "fixture.runtime").put("build_id", UUID.randomUUID().toString())
            .put("cycle_id", UUID.randomUUID().toString()).put("variant", "debug")
            .put("server_url", origin).put("run_upload_token", "fixture-current-secret");
        File asset = new File(root, "coverage/build.json");
        asset.getParentFile().mkdirs();
        Files.write(asset.toPath(), metadata.toString().getBytes(StandardCharsets.UTF_8));
    }

    private File seed(boolean acknowledged) throws Exception {
        JSONObject metadata = new JSONObject().put("schema_version", 2).put("platform", "android")
            .put("profile_format", "jacoco_exec").put("run_id", UUID.randomUUID().toString())
            .put("build_id", UUID.randomUUID().toString()).put("cycle_id", UUID.randomUUID().toString())
            .put("launch_id", UUID.randomUUID().toString());
        queue.save(metadata, new JSONObject().put("server_url", origin).put("run_upload_token", "fixture-original-secret"), EXEC);
        File path = new File(root, "coverage-v1/" + metadata.getString("build_id") + "/main/" +
            metadata.getString("launch_id") + "/" + metadata.getString("run_id"));
        if (acknowledged) queue.acknowledge(path, queue.load(path), receipt(queue.load(path)));
        else pending.add(path);
        return path;
    }

    private static JSONObject receipt(JSONObject envelope) throws Exception {
        JSONObject result = new JSONObject().put("status", "accepted").put("run_state", "uploaded")
            .put("build_registered", true).put("analyzable", true).put("idempotent_replay", false).put("received_at", "fixture-time");
        for (String key : new String[]{"run_id", "cycle_id", "build_id", "profile_format"})
            result.put(key, envelope.getJSONObject("metadata").get(key));
        for (String key : new String[]{"sha256", "metadata_sha256", "size"}) result.put(key, envelope.get(key));
        return result;
    }

    private void recovery() throws Exception {
        File old = seed(false);
        byte[] original = Files.readAllBytes(new File(old, "envelope.json").toPath());
        CoverageRuntime runtime = CoverageRuntime.install(new Application(root));
        await(() -> runtime.consoleState().message.contains("运行状态：capture unavailable"));
        CoverageConsoleState state = runtime.consoleState();
        check(state.canConfigure && state.canRestoreDefault && state.canUploadProbe && state.canUploadCoverage, "capture disabled independent operations");
        runtime.saveServerURL("http://10.0.0.2:8765");
        await(() -> runtime.consoleState().userOverride);
        check(runtime.consoleState().tone == CoverageConsoleState.Tone.SUCCESS, "saved address has wrong presentation state");
        runtime.restoreServerURL();
        await(() -> !runtime.consoleState().userOverride);
        check(requests.get() == 0, "configuration unexpectedly contacted service");
        runtime.upload("http://127.0.0.1:1");
        await(() -> runtime.consoleState().message.contains("只允许私有 IPv4"));
        check(runtime.consoleState().tone == CoverageConsoleState.Tone.FAILURE, "validation failure has wrong presentation state");
        check(requests.get() == 0, "manual loopback edit bypassed LAN policy");
        runtime.upload(runtime.consoleState().serverURL);
        await(() -> runtime.status().startsWith("durable receipts: 1; retained failures: 0"));
        check(new File(old, "receipt.json").isFile() && !new File(old, "payload.exec").exists(), "pending not recovered");
        check(java.util.Arrays.equals(original, Files.readAllBytes(new File(old, "envelope.json").toPath())), "envelope changed");
        check(!runtime.consoleState().message.contains("fixture-original-secret"), "credential in UI");
        check(serverFailure.get() == null, "HTTP assertion failed");
    }

    private void preparationFailure() throws Exception {
        Class.forName("org.jacoco.agent.rt.RT").getField("version").set(null, "0.8.16.202610240946");
        File damaged = seed(true);
        Files.write(new File(damaged, "receipt.json").toPath(), "fixture-private-error-marker".getBytes(StandardCharsets.UTF_8));
        CoverageRuntime runtime = CoverageRuntime.install(new Application(root));
        await(() -> runtime.consoleState().message.contains("运行状态：snapshot durable"));
        runtime.upload();
        await(() -> runtime.status().startsWith("operation failed; pending retained"));
        await(() -> runtime.consoleState().tone == CoverageConsoleState.Tone.FAILURE);
        check(!runtime.status().contains("fixture-private-error-marker"), "exception text leaked");
        check(requests.get() == 0, "failed preparation started networking");
    }

    private void snapshots() throws Exception {
        Class.forName("org.jacoco.agent.rt.RT").getField("version").set(null, "0.8.16.202610240946");
        CoverageRuntime runtime = CoverageRuntime.install(new Application(root));
        await(() -> runtime.consoleState().summary.contains("pending：1  uploaded：0"));
        runtime.onActivityStarted(new android.app.Activity());
        runtime.onActivityStopped(new android.app.Activity());
        await(() -> runtime.consoleState().summary.contains("pending：2  uploaded：0"));
        check(requests.get() == 0, "lifecycle snapshot uploaded automatically");
    }

    private void counts() throws Exception {
        File history = seed(true);
        for (int i = 1; i < 8; i++) seed(true);
        for (int i = 0; i < 3; i++) seed(false);
        CoverageRuntime runtime = CoverageRuntime.install(new Application(root));
        await(() -> runtime.consoleState().message.contains("运行状态：capture unavailable"));
        check(runtime.consoleState().summary.contains("pending：3  uploaded：8"), "initial receipt counts");
        runtime.upload(runtime.consoleState().serverURL);
        check(firstRequest.await(10, TimeUnit.SECONDS), "first request missing");
        await(() -> runtime.consoleState().tone == CoverageConsoleState.Tone.WORKING);
        // Alter an old receipt after batch preparation. A callback scan would now fail immediately.
        Files.write(new File(history, "receipt.json").toPath(), "damaged-history".getBytes(StandardCharsets.UTF_8));
        releaseFirst.countDown();
        check(secondRequest.await(10, TimeUnit.SECONDS), "second request missing");
        await(() -> runtime.consoleState().summary.contains("pending：2  uploaded：9"));
        releaseSecond.countDown();
        await(() -> runtime.status().startsWith("durable receipts: 3; retained failures: 0"));
        await(() -> runtime.consoleState().summary.contains("本地计数暂不可用"));
        check(serverFailure.get() == null, "HTTP assertion failed");
    }

    private static void await(BooleanSupplier condition) throws Exception {
        long end = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
        while (!condition.getAsBoolean()) {
            if (System.nanoTime() > end) throw new AssertionError("runtime condition timed out");
            Thread.sleep(10);
        }
    }

    private static void check(boolean condition, String reason) { if (!condition) throw new AssertionError(reason); }

    public static void main(String[] args) {
        RuntimeConsoleHarness harness = null;
        try {
            harness = new RuntimeConsoleHarness(args[0].equals("counts"), new File(args[1]));
            if (args[0].equals("preparation")) harness.preparationFailure();
            else if (args[0].equals("counts")) harness.counts();
            else if (args[0].equals("snapshots")) harness.snapshots();
            else harness.recovery();
            harness.server.stop(0);
            System.out.println("PASS " + args[0]);
            System.exit(0); // Runtime executors are intentionally process-owned.
        } catch (Throwable error) {
            error.printStackTrace();
            if (harness != null) harness.server.stop(0);
            System.exit(1);
        }
    }
}
