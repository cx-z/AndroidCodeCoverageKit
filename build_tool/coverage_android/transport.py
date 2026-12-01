"""Packaging-only HTTP transport with no redirects and no credential diagnostics."""

import http.client
import json
import tempfile
import uuid
from urllib.parse import urlsplit

from .identity import encoded


class PackagingClient:
    """One endpoint and credential owner, never serialized into build inputs."""

    def __init__(self, endpoint, token):
        url = urlsplit(endpoint)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username
                or url.password or url.query or url.fragment or url.path not in ("", "/")):
            raise ValueError("server URL must be an HTTP(S) origin")
        if not token or any(c in token for c in "\r\n"):
            raise ValueError("packaging credential is missing or invalid")
        self.url, self.token = url, token

    def request(self, method, path, body=None, content_type="application/json", length=None):
        """Refuse redirects, bound response size, and close sockets on all failures."""
        connection_type = http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
        connection = connection_type(self.url.hostname, self.url.port, timeout=120)
        headers = {"Authorization": "Bearer " + self.token, "Content-Type": content_type}
        if length is not None:
            headers["Content-Length"] = str(length)
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            raw = response.read(16 * 1024 * 1024 + 1)
            if len(raw) > 16 * 1024 * 1024 or response.status not in (200, 201):
                raise ValueError("packaging HTTP request failed (status %d)" % response.status)
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("packaging response must be an object")
            return value
        finally:
            connection.close()

    def register(self, manifest, artifacts):
        """Spool multipart privately; do not load a large APK into process memory."""
        boundary = "coverage-" + uuid.uuid4().hex
        with tempfile.TemporaryFile() as body:
            def field(name, raw, filename=None):
                suffix = '' if filename is None else '; filename="' + filename + '"'
                body.write(('--' + boundary + '\r\nContent-Disposition: form-data; name="' + name + '"' + suffix + '\r\n\r\n').encode())
                if filename is None:
                    body.write(raw)
                else:
                    with raw.open('rb') as stream:
                        while True:
                            chunk = stream.read(1024 * 1024)
                            if not chunk:
                                break
                            body.write(chunk)
                body.write(b'\r\n')
            field("manifest", encoded(manifest))
            for role, path in artifacts.items():
                field(role, path, manifest["artifacts"][role]["filename"])
            body.write(('--' + boundary + '--\r\n').encode())
            length = body.tell()
            body.seek(0)
            return self.request("POST", "/api/v1/builds", body,
                                "multipart/form-data; boundary=" + boundary, length)
