package platform.coverage.runtime;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicReference;
import java.util.zip.GZIPInputStream;
import okhttp3.mockwebserver.Dispatcher;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;
import org.json.JSONObject;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import static org.junit.Assert.*;

public class CoverageConsoleNetworkTest {
    private MockWebServer server;
    private String origin;

    @Before public void start() throws Exception {
        server = new MockWebServer();
        server.start();
        String url = server.url("/").toString();
        origin = url.substring(0, url.length() - 1);
    }

    @After public void stop() throws Exception { server.shutdown(); }

    @Test public void healthIsUnauthenticatedAndValidatesServerIdentity() throws Exception {
        AtomicReference<String> authorization = new AtomicReference<>();
        route("/health", exchange -> {
            authorization.set(exchange.getHeader("Authorization"));
            return respond(200, "{\"status\":\"ok\",\"server_version\":\"test\",\"instance_id\":\"fixture\",\"server_time\":\"now\"}");
        });
        String result = new CoverageProbeClient().execute(origin, "fixture-secret", false);
        assertTrue(result.contains("连接成功"));
        assertTrue(result.contains("fixture"));
        assertNull(authorization.get());
    }

    @Test public void probeUsesRestrictedTokenAndChecksSizeAndSHA() throws Exception {
        AtomicReference<String> authorization = new AtomicReference<>();
        AtomicReference<String> body = new AtomicReference<>();
        route("/api/v1/probes", exchange -> {
            authorization.set(exchange.getHeader("Authorization"));
            String request = new String(exchange.getBody().clone().readByteArray(), StandardCharsets.UTF_8);
            body.set(request);
            String sha = request.split("\r\n\r\n", 2)[1].split("\r\n", 2)[0];
            String payload = request.substring(request.indexOf("Content-Type: application/json\r\n\r\n") +
                "Content-Type: application/json\r\n\r\n".length()).split("\r\n--", 2)[0];
            String response = "{\"status\":\"accepted\",\"probe_id\":\"fixture\",\"size\":" +
                payload.getBytes(StandardCharsets.UTF_8).length + ",\"sha256\":\"" + sha +
                "\",\"sha256_matches\":true,\"received_at\":\"now\"}";
            return respond(201, response);
        });
        assertTrue(new CoverageProbeClient().execute(origin, "fixture-secret", true).contains("测试文件上传成功"));
        assertEquals("Bearer fixture-secret", authorization.get());
        assertFalse(body.get().contains("fixture-secret"));
        assertFalse(body.get().contains("device_id"));
    }

    @Test public void rejectsBadProbeAcknowledgement() throws Exception {
        route("/api/v1/probes", exchange -> {
            exchange.getBody().clone().readByteArray();
            return respond(201, "{\"status\":\"accepted\",\"probe_id\":\"fixture\",\"size\":1.5,\"sha256\":\"wrong\",\"sha256_matches\":true,\"received_at\":\"now\"}");
        });
        try {
            new CoverageProbeClient().execute(origin, "fixture-secret", true);
            fail("Accepted mismatched probe receipt");
        } catch (IllegalStateException expected) { assertTrue(expected.getMessage().contains("校验失败")); }
    }

    @Test public void diagnosticsNeverFollowRedirects() throws Exception {
        route("/health", exchange -> new MockResponse().setResponseCode(302).addHeader("Location", origin + "/redirected"));
        try {
            new CoverageProbeClient().execute(origin, "fixture-secret", false);
            fail("Accepted redirect");
        } catch (IllegalStateException expected) { assertTrue(expected.getMessage().contains("302")); }
        assertEquals(1, server.getRequestCount());
    }

    @Test public void rejectsIncompleteHealthIdentity() throws Exception {
        route("/health", exchange -> respond(200, "{\"status\":\"ok\",\"server_version\":\"\",\"instance_id\":\"fixture\"}"));
        try {
            new CoverageProbeClient().execute(origin, "fixture-secret", false);
            fail("Accepted incomplete health identity");
        } catch (CoverageProbeClient.Failure expected) { assertTrue(expected.getMessage().contains("响应无效")); }
    }

    @Test public void legacyUploadKeepsOriginalDestinationWhenNoOverrideWasRequested() throws Exception {
        route("/api/v1/runs", exchange -> respond(201, "{\"status\":\"accepted\"}"));
        JSONObject envelope = new JSONObject().put("metadata", new JSONObject().put("run_id", "original-run"))
            .put("sha256", "fixture-sha").put("connection", new JSONObject()
                .put("server_url", origin).put("run_upload_token", "original-token"));
        String original = envelope.toString();
        assertEquals("accepted", new RunUploader().send(envelope, new byte[]{1, 2, 3}).getString("status"));
        assertEquals(original, envelope.toString());
        assertEquals(1, server.getRequestCount());
    }

    @Test public void uploadOverridesOnlyDestinationAndRetainsOriginalTokenAndEnvelope() throws Exception {
        AtomicReference<String> authorization = new AtomicReference<>();
        AtomicReference<String> contentEncoding = new AtomicReference<>();
        AtomicReference<String> multipart = new AtomicReference<>();
        route("/api/v1/runs", exchange -> {
            authorization.set(exchange.getHeader("Authorization"));
            contentEncoding.set(exchange.getHeader("Content-Encoding"));
            multipart.set(new String(read(new GZIPInputStream(new ByteArrayInputStream(exchange.getBody().clone().readByteArray()))), StandardCharsets.UTF_8));
            return respond(201, "{\"status\":\"accepted\"}");
        });
        JSONObject envelope = new JSONObject().put("metadata", new JSONObject().put("run_id", "original-run")
            .put("cycle_id", "original-cycle").put("build_id", "original-build"))
            .put("sha256", "fixture-sha").put("connection", new JSONObject()
                .put("server_url", "http://old-server.local:8765").put("run_upload_token", "original-token"));
        String original = envelope.toString();
        new RunUploader().send(envelope, new byte[]{1, 2, 3}, origin);
        assertEquals(original, envelope.toString());
        assertEquals("Bearer original-token", authorization.get());
        assertEquals("gzip", contentEncoding.get());
        assertTrue(multipart.get().contains("original-cycle"));
        assertTrue(multipart.get().contains("original-build"));
        assertFalse(multipart.get().contains("original-token"));
    }

    private static byte[] read(InputStream input) throws java.io.IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        byte[] buffer = new byte[4096];
        int count;
        while ((count = input.read(buffer)) != -1) output.write(buffer, 0, count);
        return output.toByteArray();
    }

    private interface ResponseFactory { MockResponse response(RecordedRequest request) throws Exception; }

    private void route(String path, ResponseFactory factory) {
        server.setDispatcher(new Dispatcher() {
            @Override public MockResponse dispatch(RecordedRequest request) {
                if (!path.equals(request.getPath())) return new MockResponse().setResponseCode(404);
                try { return factory.response(request); }
                catch (Exception error) { throw new AssertionError(error); }
            }
        });
    }

    private static MockResponse respond(int code, String body) {
        return new MockResponse().setResponseCode(code).addHeader("Content-Type", "application/json").setBody(body);
    }
}
