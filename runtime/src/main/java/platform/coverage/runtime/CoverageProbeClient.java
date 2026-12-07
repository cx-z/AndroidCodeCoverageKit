package platform.coverage.runtime;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import org.json.JSONObject;

/** Explicit network diagnostics, independent of host cookies, interceptors and business payloads. */
final class CoverageProbeClient {
    /** Only SDK-authored diagnostic messages are safe to expose; transport exception text is suppressed. */
    static final class Failure extends IllegalStateException {
        Failure(String message) { super(message); }
    }
    /** GET health sends no Authorization; the probe uses only the current package's restricted token. */
    String execute(String origin, String token, boolean probe) throws Exception {
        long started = System.nanoTime();
        byte[] payload = new JSONObject().put("schema_version", 1)
            .put("kind", "code-coverage-kit-network-probe").put("nonce", UUID.randomUUID().toString())
            .put("created_at", System.currentTimeMillis()).toString().getBytes(StandardCharsets.UTF_8);
        String sha = QueueFiles.sha(payload);
        HttpURLConnection request = (HttpURLConnection)new URL(origin + (probe ? "/api/v1/probes" : "/health")).openConnection();
        try {
            request.setInstanceFollowRedirects(false);
            request.setUseCaches(false);
            request.setConnectTimeout(8000);
            request.setReadTimeout(15000);
            if (probe) {
                String boundary = "coverage-probe-" + UUID.randomUUID();
                ByteArrayOutputStream body = new ByteArrayOutputStream();
                body.write(("--" + boundary + "\r\nContent-Disposition: form-data; name=\"sha256\"\r\n\r\n" + sha +
                    "\r\n--" + boundary + "\r\nContent-Disposition: form-data; name=\"file\"; filename=\"coverage-probe.json\"\r\n" +
                    "Content-Type: application/json\r\n\r\n").getBytes(StandardCharsets.UTF_8));
                body.write(payload);
                body.write(("\r\n--" + boundary + "--\r\n").getBytes(StandardCharsets.UTF_8));
                request.setRequestMethod("POST");
                request.setDoOutput(true);
                request.setRequestProperty("Authorization", "Bearer " + token);
                request.setRequestProperty("Content-Type", "multipart/form-data; boundary=" + boundary);
                request.setFixedLengthStreamingMode(body.size());
                try (java.io.OutputStream output = request.getOutputStream()) { body.writeTo(output); }
            }
            int code = request.getResponseCode();
            if (code == 401 || code == 403) throw new Failure("鉴权失败：当前测试包的上传凭证不属于该服务器。");
            if (code != (probe ? 201 : 200)) throw new Failure("服务端拒绝请求（HTTP " + code + "）。");
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            try (InputStream input = request.getInputStream()) {
                byte[] buffer = new byte[4096];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    bytes.write(buffer, 0, count);
                    if (bytes.size() > 65536) throw new Failure("服务端响应过大。");
                }
            }
            JSONObject response = new JSONObject(new String(bytes.toByteArray(), StandardCharsets.UTF_8));
            long elapsed = java.util.concurrent.TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
            if (!probe) {
                if (!"ok".equals(response.getString("status")) || response.getString("server_version").isEmpty() ||
                    response.getString("instance_id").isEmpty()) throw new Failure("/health 响应无效。");
                return "连接成功\n服务版本：" + response.getString("server_version") + "\n实例 ID：" + response.getString("instance_id") +
                    "\n服务时间：" + response.getString("server_time") + "\n耗时：" + elapsed + " ms\n注意：/health 不验证 Token。";
            }
            Object size = response.get("size");
            if (!"accepted".equals(response.getString("status")) || !Boolean.TRUE.equals(response.get("sha256_matches")) ||
                !sha.equals(response.getString("sha256")) || !(size instanceof Integer || size instanceof Long) ||
                response.getLong("size") != payload.length || response.getString("probe_id").isEmpty() ||
                response.getString("received_at").isEmpty()) throw new Failure("测试文件响应的大小或 SHA-256 校验失败。");
            return "测试文件上传成功\nProbe ID：" + response.getString("probe_id") + "\n大小：" + payload.length +
                " 字节\nSHA-256：" + sha + "\n服务端接收时间：" + response.getString("received_at") + "\n耗时：" + elapsed + " ms";
        } finally { request.disconnect(); }
    }
}
