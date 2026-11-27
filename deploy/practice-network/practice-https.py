#!/usr/bin/env python3
"""Add a public SNI hostname to the existing Studio gateway or renew its certificate."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

ROOT = Path("/var/lib/xr18-practice-https")
GATEWAY = Path("/etc/xr18-studio/recovery-nginx.conf")
COMMON = GATEWAY.with_name("practice-gateway-routes.inc")
BACKUP = GATEWAY.with_name("recovery-nginx.before-practice")
TOKEN = Path("/etc/xr18-studio/duckdns.token")
LIVE = ROOT / "live"


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def put(path, data, mode=0o644):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fchmod(out.fileno(), mode)
            os.fsync(out.fileno())
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def point_live(target):
    link = ROOT / "live.next"
    link.unlink(missing_ok=True)
    link.symlink_to(target, target_is_directory=True)
    link.replace(LIVE)


def make_gateway(original, host):
    # Split only the known single-server gateway layout. Both names then use the
    # same live routes, forwarded peer address, request limits and Recovery UI.
    head, start, body = original.partition("    server {\n")
    if not start or original.count(start) != 1 or not body.endswith("    }\n}\n"):
        raise ValueError("Unrecognised gateway layout")
    tls, marker, routes = body.partition("        ssl_protocols ")
    if not marker or not re.fullmatch(
            r"        listen 0\.0\.0\.0:8443 ssl;\n        ssl_certificate /[^;\n]+;\n"
            r"        ssl_certificate_key /[^;\n]+;\n", tls):
        raise ValueError("Unrecognised gateway TLS settings")
    common = marker + routes.removesuffix("    }\n}\n")
    include = f"        include {COMMON};\n    }}\n"
    second = (f"        listen 0.0.0.0:8443 ssl;\n        server_name {host};\n"
              f"        ssl_certificate {LIVE}/chain.pem;\n        ssl_certificate_key {LIVE}/key.pem;\n")
    return head + start + tls + include + start + second + include + "}\n", common


def wait_for_idle():
    with urlopen("http://127.0.0.1:8080/api/status", timeout=5) as reply:
        status = json.load(reply)
    if (status.get("state") != "idle" or status.get("armed") or status.get("active")
            or status.get("soundcheck", {}).get("return_available")
            or status.get("render", {}).get("state") in {"queued", "rendering"}
            or status.get("appliance", {}).get("job", {}).get("state") == "running"):
        sys.exit("Studio is busy. Retry the gateway change when idle.")


def served(host):
    with socket.create_connection(("127.0.0.1", 8443), timeout=4) as sock:
        with ssl.create_default_context().wrap_socket(sock, server_hostname=host) as tls:
            return tls.getpeercert(binary_form=True)


def apply(host, cert, key, installing):
    chain = cert.read_bytes()
    leaf = ssl.PEM_cert_to_DER_cert(chain.decode().split("-----END CERTIFICATE-----", 1)[0] + "-----END CERTIFICATE-----")
    if not installing:
        try:
            if served(host) == leaf:
                return
        except (ssl.SSLError, OSError):
            pass
    wait_for_idle()
    run("openssl", "verify", "-verify_hostname", host, "-purpose", "sslserver", "-untrusted", cert, cert)
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key)
    version = ROOT / hashlib.sha256(chain).hexdigest()
    version.mkdir(exist_ok=True, mode=0o700)
    put(version / "chain.pem", chain, 0o600)
    put(version / "key.pem", key.read_bytes(), 0o600)
    old_target = LIVE.readlink() if LIVE.is_symlink() else None
    current = GATEWAY.read_bytes()
    change = False
    if installing:
        base = BACKUP.read_bytes() if BACKUP.exists() else current
        candidate, routes = make_gateway(base.decode(), host)
        if current not in (base, candidate.encode()):
            sys.exit("The live gateway differs from its saved configuration. Review before changing it.")
        if COMMON.exists() and COMMON.read_bytes() != routes.encode():
            sys.exit("The shared routes have changed. Review before reinstalling.")
        if not BACKUP.exists():
            put(BACKUP, current)
        put(COMMON, routes.encode())
        change = current != candidate.encode()
    elif f"server_name {host};" not in current.decode():
        sys.exit("The public hostname is missing from the gateway. Run the installer first.")
    try:
        point_live(version)
        if change:
            put(GATEWAY, candidate.encode())
        run("/usr/sbin/nginx", "-t", "-c", GATEWAY)
        run("systemctl", "reload", "xr18-gateway")
        for _ in range(20):
            try:
                if served(host) == leaf:
                    print("Verified the live public certificate.")
                    return
            except (ssl.SSLError, OSError):
                pass
            time.sleep(0.3)
        raise RuntimeError("Public HTTPS did not serve the expected certificate")
    except BaseException:
        if change:
            put(GATEWAY, current)
        if old_target:
            point_live(old_target)
        elif LIVE.is_symlink():
            LIVE.unlink()
        run("/usr/sbin/nginx", "-t", "-c", GATEWAY)
        run("systemctl", "reload", "xr18-gateway")
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "renew"))
    parser.add_argument("hostname")
    args = parser.parse_args()
    host = args.hostname
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.duckdns\.org", host):
        parser.error("Supply the full Studio Duck DNS hostname.")
    os.umask(0o077)
    certs = ROOT / "acme/certificates"
    cert, key = certs / (host + ".crt"), certs / (host + ".key")
    with (ROOT / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == "renew":
            due = subprocess.run(["openssl", "x509", "-in", cert, "-noout", "-checkend", str(30 * 86400)],
                                 stdout=subprocess.DEVNULL).returncode
            if due:
                email = (ROOT / "account-email").read_text().strip()
                # Some provider errors include an authenticated request URL. Keep
                # client output out of the system journal, including on failure.
                result = subprocess.run(["/usr/bin/lego", "--path", ROOT / "acme", "--email", email,
                                         "--domains", host, "--dns", "duckdns", "--dns.resolvers", "1.1.1.1:53",
                                         "renew", "--days", "30"], stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, env={**os.environ,
                                        "DUCKDNS_TOKEN_FILE": str(TOKEN), "DUCKDNS_PROPAGATION_TIMEOUT": "240"})
                if result.returncode:
                    sys.exit("Certificate renewal failed. Check internet access, clock and Duck DNS credentials.")
        apply(host, cert, key, args.action == "install")


if __name__ == "__main__":
    main()
