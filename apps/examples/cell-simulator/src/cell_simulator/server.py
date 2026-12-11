"""HTTP layer of the cell simulator (standard library only)."""
from __future__ import annotations

import hmac
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from .model import CellDevice, Submission, ValidationError

MAX_BODY_BYTES = 64 * 1024
COMMAND_PATH = re.compile(r"^/commands/([^/]{1,128})$")


def make_server(device: CellDevice, host: str = "0.0.0.0", port: int = 8080,
                admin_token: Optional[str] = None) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        server_version = "cell-simulator"

        def log_message(self, fmt, *args):  # one line per request on stderr
            super().log_message(fmt, *args)

        # ----- helpers -----

        def _send(self, status: int, body: dict | list | str, content_type: str = "application/json") -> None:
            payload = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _reply(self, submission: Submission) -> None:
            if submission.drop:
                self.close_connection = True  # no reply at all: the client sees a disconnect
                return
            self._send(submission.http_status, submission.body)

        def _json_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY_BYTES:
                raise ValidationError("body too large")
            raw = self.rfile.read(length) if length else b""
            try:
                return json.loads(raw) if raw else None
            except json.JSONDecodeError as exc:
                raise ValidationError(f"invalid JSON: {exc.msg}") from exc

        def _admin_allowed(self) -> bool:
            if not admin_token:
                return True
            supplied = self.headers.get("Authorization", "")
            return hmac.compare_digest(supplied, f"Bearer {admin_token}")

        def _guard(self, fn) -> None:
            try:
                fn()
            except ValidationError as exc:
                self._send(400, {"error": "INVALID_REQUEST", "detail": str(exc)})

        # ----- routes -----

        def do_GET(self):  # noqa: N802
            path = self.path.split("?")[0]
            if path == "/healthz":
                self._send(200, {"status": "ok"})
            elif path == "/state":
                self._send(200, device.state())
            elif path == "/metrics":
                self._send(200, device.metrics_text(), "text/plain; version=0.0.4")
            elif path == "/faults":
                if not self._admin_allowed():
                    return self._send(401, {"error": "UNAUTHORIZED"})
                self._send(200, device.get_faults())
            elif (match := COMMAND_PATH.match(path)):
                record = device.get_command(match.group(1))
                if record is None:
                    self._send(404, {"error": "NOT_FOUND"})
                else:
                    self._send(200, record)
            else:
                self._send(404, {"error": "NOT_FOUND"})

        def do_POST(self):  # noqa: N802
            path = self.path.split("?")[0]
            if path == "/commands":
                def run():
                    body = self._json_body()
                    if not isinstance(body, dict):
                        raise ValidationError("the body must be an object")
                    self._reply(device.submit(body.get("commandId"), body.get("type"), body.get("params")))
                self._guard(run)
            elif path in ("/reset", "/faults"):
                if not self._admin_allowed():
                    return self._send(401, {"error": "UNAUTHORIZED"})
                if path == "/reset":
                    self._reply(device.reset())
                else:
                    self._guard(lambda: self._send(200, device.set_faults(self._json_body(), append=True)))
            else:
                self._send(404, {"error": "NOT_FOUND"})

        def do_PUT(self):  # noqa: N802
            if self.path.split("?")[0] != "/faults":
                return self._send(404, {"error": "NOT_FOUND"})
            if not self._admin_allowed():
                return self._send(401, {"error": "UNAUTHORIZED"})
            self._guard(lambda: self._send(200, device.set_faults(self._json_body())))

        def do_DELETE(self):  # noqa: N802
            if self.path.split("?")[0] != "/faults":
                return self._send(404, {"error": "NOT_FOUND"})
            if not self._admin_allowed():
                return self._send(401, {"error": "UNAUTHORIZED"})
            device.clear_faults()
            self._send(200, [])

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    host = os.environ.get("BIND", "0.0.0.0")
    token = os.environ.get("ADMIN_TOKEN") or None
    server = make_server(CellDevice(), host, port, token)
    print(f"cell-simulator listening on {host}:{port} (admin token {'required' if token else 'not set'})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
