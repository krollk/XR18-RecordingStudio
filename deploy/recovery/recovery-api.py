"""Loopback-only diagnostics and drive operations for the independent Recovery page."""
from http.client import HTTPException, HTTPResponse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket


monitor = None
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


def studio_status():
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(1)
            connection.connect(STUDIO)
            connection.sendall(b"GET /api/status HTTP/1.1\r\nHost: studio\r\nX-XR18-Client-IP: 127.0.0.1\r\nConnection: close\r\n\r\n")
            with HTTPResponse(connection) as response:
                response.begin()
                if response.status != 200 or response.length is None or response.length > 262144:
                    return None
                result = json.loads(response.read())
                return result if isinstance(result, dict) and result.get("state") else None
    except (OSError, ValueError, HTTPException):
        return None


def mixer_status(status):
    """Keep private controller data and raw network errors out of Recovery."""
    data = (status or {}).get("console")
    if not isinstance(data, dict):
        data = {}
    state = data.get("state")
    if state not in ("online", "offline", "checking", "disabled", "searching", "stale"):
        state = "unknown"
    age = data.get("last_read_age_ms")
    if type(age) is not int or age < 0:
        age = None
    device = data.get("device")
    device = device[:80] if isinstance(device, str) and device.strip() else None
    if state == "online" and (age is None or not device):
        state = "unknown"
    retry = data.get("retry_seconds")
    return {"state": state, "device": device, "last_read_age_ms": age,
            "retry_seconds": retry if type(retry) is int and 0 <= retry <= 30 else 0}


def recovery_status():
    reply = appliance_call("recovery_status")
    if not reply.get("ok"):
        return reply
    web = reply["services"]["web"]
    status = studio_status() if web == "active" else None
    # Expose only operating states. Never pass through private session data.
    capture = "unknown"
    if status:
        if status["state"] in ("starting", "reconciling"):
            capture = "unconfirmed"
        elif status["state"] != "idle" or status.get("armed") or status.get("active"):
            capture = "busy"
        else:
            capture = "interrupted" if status.get("capture_interrupted") or status.get("recovery_pending") else "idle"
    elif web == "active":
        reply["services"]["web"] = "unresponsive"
    reply["capture"] = capture
    reply["console"] = mixer_status(status)
    routing = "unknown"
    if status:
        soundcheck = status.get("soundcheck") or {}
        if soundcheck.get("recovery_required") or soundcheck.get("error"):
            routing = "recover"
        elif soundcheck.get("active") or soundcheck.get("return_available"):
            routing = "return"
        elif (status.get("routing") or {}).get("mode") == "recording":
            routing = "live"
    reply["routing"] = routing
    # If the controller is stopped the helper still independently verifies
    # the engine, file share and mount before accepting drive operations.
    if web not in ("inactive", "failed") and (capture not in ("idle", "interrupted") or routing in ("return", "recover")):
        reply["can_check"] = reply["can_retry"] = False
    return reply


class RecoveryHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def respond(self, status, value, *, download=False):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if download:
            self.send_header("Content-Disposition", 'attachment; filename="studio-diagnostics.json"')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def call(self, operation):
        try:
            reply = recovery_status()
            if reply.get("ok") and operation != "recovery_status":
                allowed = "can_retry" if operation == "retry_drive" else "can_check"
                if not reply.get(allowed):
                    self.respond(409, {"error": "Drive controls unavailable. Check Studio and confirm Stop before retrying."})
                    return
                reply = appliance_call(operation)
            if reply.get("ok"):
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
        elif self.path in ("/recovery/api/support", "/recovery/api/diagnostics"):
            download = self.path == "/recovery/api/diagnostics"
            value = None
            if monitor is not None:
                value = monitor.report() if download else monitor.summary()
            if value is None:
                self.respond(503, {"error":"Diagnostic history unavailable."})
            else:
                self.respond(200, value, download=download)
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
        try:
            from xr18_support import start
            monitor = start(studio_status, appliance_call)
        except Exception:
            # A partial host update must leave the independent controls usable.
            monitor = None
        server.serve_forever()
