"""Loopback-only diagnostics and drive operations for the independent Recovery page."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket


APPLIANCE = "/run/xr18-appliance.sock"
STUDIO = "/run/xr18-gateway-web/studio.sock"
DRIVE_POSTS = {"/recovery/api/retry-drive": "retry_drive", "/recovery/api/check-drive": "check_drive"}


def appliance_call(operation):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(8)
        connection.connect(APPLIANCE)
        connection.sendall(json.dumps({"op": operation}).encode() + b"\n")
        with connection.makefile("rb") as stream:
            reply = stream.readline(8193)
    if len(reply) > 8192 or not reply.endswith(b"\n"):
        raise ValueError("Invalid appliance response")
    return json.loads(reply)


def studio_responds():
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(1)
            connection.connect(STUDIO)
            connection.sendall(b"GET /api/status HTTP/1.1\r\nHost: studio\r\nX-XR18-Client-IP: 127.0.0.1\r\nConnection: close\r\n\r\n")
            with connection.makefile("rb") as stream:
                return stream.readline(128).startswith(b"HTTP/1.1 200 ")
    except OSError:
        return False


class RecoveryHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def respond(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def call(self, operation):
        try:
            reply = appliance_call(operation)
            if reply.get("ok"):
                if operation == "recovery_status" and reply["services"]["web"] == "active" and not studio_responds():
                    reply["services"]["web"] = "unresponsive"
                self.respond(200 if operation == "recovery_status" else 202, reply)
            else:
                # Only return the helper's known user-facing refusal reasons.
                refusals = {"Wait a few seconds before repeating this drive operation.", "Another maintenance operation is running."}
                message = reply.get("error")
                if message in refusals:
                    self.respond(409, {"error": message})
                else:
                    self.respond(503, {"error": "Pi recovery controls are unavailable."})
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            self.respond(503, {"error": "Pi recovery controls are unavailable."})

    def do_GET(self):
        if self.path == "/recovery/api/status":
            self.call("recovery_status")
        else:
            self.respond(404, {"error": "Unknown recovery endpoint."})

    def do_POST(self):
        host = self.headers.get("Host")
        operation = DRIVE_POSTS.get(self.path)
        if operation is None:
            self.respond(404, {"error": "Unknown recovery endpoint."})
        elif (not host or self.headers.get("Origin") != "https://" + host
              or self.headers.get("X-Studio-Client") != "1"):
            self.respond(403, {"error": "Run drive operations from this Studio’s HTTPS Recovery page."})
        elif (self.headers.get("Content-Type") != "application/json"
              or self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length") != "2"
              or self.rfile.read(2) != b"{}"):
            self.respond(400, {"error": "Drive operations do not take any options."})
        else:
            self.call(operation)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8766), RecoveryHandler) as server:
        server.serve_forever()
