package platform.coverage.runtime;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import java.util.zip.GZIPOutputStream;
import org.json.JSONObject;

/** No timers or automatic networking: invoked only by the user's upload operation. */
final class RunUploader {
    JSONObject send(JSONObject envelope, byte[] payload) throws Exception {
        return send(envelope, payload, envelope.getJSONObject("connection").getString("server_url"));
    }

    /** The batch may override only the destination; the original envelope and token remain unchanged. */
    JSONObject send(JSONObject envelope, byte[] payload, String serverURL) throws Exception {
        JSONObject metadata = envelope.getJSONObject("metadata");
        JSONObject connection = envelope.getJSONObject("connection");
        URL origin = new URL(serverURL);
        if (!(origin.getProtocol().equals("http") || origin.getProtocol().equals("https")) ||
            origin.getUserInfo() != null || origin.getQuery() != null || origin.getRef() != null ||
            !(origin.getPath().equals("") || origin.getPath().equals("/"))) throw new IllegalStateException("invalid server origin");
        String boundary = "coverage-" + UUID.randomUUID();
        ByteArrayOutputStream multipart = new ByteArrayOutputStream();
        field(multipart,boundary,"metadata",QueueFiles.canonical(metadata),null);
        field(multipart,boundary,"sha256",envelope.getString("sha256").getBytes(StandardCharsets.UTF_8),null);
        field(multipart,boundary,"profile",payload,metadata.getString("run_id") + ".exec");
        multipart.write(("--" + boundary + "--\r\n").getBytes(StandardCharsets.UTF_8));
        ByteArrayOutputStream compressed = new ByteArrayOutputStream();
        try (GZIPOutputStream gzip = new GZIPOutputStream(compressed)) { multipart.writeTo(gzip); }
        byte[] body = compressed.toByteArray();
        Exception failure = null;
        for (int attempt = 0; attempt < 3; attempt++) {
            HttpURLConnection request = (HttpURLConnection)new URL(origin,"/api/v1/runs").openConnection();
            try {
                request.setInstanceFollowRedirects(false);
                request.setConnectTimeout(15000);
                request.setReadTimeout(30000);
                request.setRequestMethod("POST");
                request.setDoOutput(true);
                request.setRequestProperty("Authorization","Bearer " + connection.getString("run_upload_token"));
                request.setRequestProperty("Content-Type","multipart/form-data; boundary=" + boundary);
                request.setRequestProperty("Content-Encoding","gzip");
                request.setFixedLengthStreamingMode(body.length);
                try (java.io.OutputStream output = request.getOutputStream()) { output.write(body); }
                int status = request.getResponseCode();
                if (status >= 500) { failure = new IllegalStateException("upload server failure; retained"); continue; }
                if (status != 200 && status != 201 && status != 202)
                    throw new IllegalStateException("upload rejected (" + status + "); retained");
                ByteArrayOutputStream response = new ByteArrayOutputStream();
                try (InputStream input = request.getInputStream()) {
                    byte[] buffer = new byte[4096];
                    int count;
                    while ((count = input.read(buffer)) != -1) {
                        response.write(buffer,0,count);
                        if (response.size() > 65536) throw new IllegalStateException("oversized receipt; retained");
                    }
                }
                JSONObject receipt = new JSONObject(new String(response.toByteArray(),StandardCharsets.UTF_8));
                return receipt;
            } catch (java.io.IOException error) {
                failure = new IllegalStateException("upload unavailable; retained");
            } finally { request.disconnect(); }
        }
        throw failure == null ? new IllegalStateException("upload failed; retained") : failure;
    }

    private void field(ByteArrayOutputStream output, String boundary, String name, byte[] bytes, String filename) throws Exception {
        String disposition = "--" + boundary + "\r\nContent-Disposition: form-data; name=\"" + name + "\"";
        if (filename != null) disposition += "; filename=\"" + filename + "\"";
        output.write((disposition + "\r\n\r\n").getBytes(StandardCharsets.UTF_8));
        output.write(bytes);
        output.write(new byte[]{13,10});
    }
}
