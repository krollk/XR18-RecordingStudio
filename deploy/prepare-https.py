#!/usr/bin/env python3
"""Create a private, name-constrained CA and HTTPS certificate on the Pi.

This prepares certificates only. It does not restart services or trust the CA
on any client. The CA private key never leaves the Pi.
"""
import argparse
from datetime import datetime, timedelta, timezone
import grp
import ipaddress
import os
from pathlib import Path
import re

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def write_new(path, value, mode):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(descriptor, "wb") as output:
        output.write(value)
        output.flush()
        os.fsync(output.fileno())


def prepare(directory, hostname, addresses, group=None):
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.local", hostname):
        raise ValueError("Use the studio's .local hostname")
    ips = [ipaddress.ip_address(value) for value in addresses]
    pki, tls = directory / "pki", directory / "tls"
    if any(path.is_symlink() for path in (directory, pki, tls)):
        raise ValueError("Certificate directories must not be symlinks")
    directory.mkdir(mode=0o755, parents=True, exist_ok=True)
    pki.mkdir(mode=0o700, exist_ok=True)
    tls.mkdir(mode=0o750, exist_ok=True)
    os.chmod(pki, 0o700)
    os.chmod(tls, 0o750)
    if group is not None: os.chown(tls, 0, group)
    paths = [pki / "ca.key", pki / "ca.crt", tls / "server.key", tls / "server.crt"]
    if any(path.exists() or path.is_symlink() for path in paths):
        raise ValueError("Certificate files already exist; preserve them and use the documented renewal procedure")
    now = datetime.now(timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "XR18 Studio Local CA")])
    permitted = [x509.DNSName(hostname)] + [x509.IPAddress(ipaddress.ip_network(str(ip) + ("/32" if ip.version == 4 else "/128"))) for ip in ips]
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=3650))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
          .add_extension(x509.NameConstraints(permitted_subtrees=permitted, excluded_subtrees=None), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    server_key = ec.generate_private_key(ec.SECP256R1())
    server_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])
    server = (x509.CertificateBuilder().subject_name(server_name).issuer_name(ca_name)
              .public_key(server_key.public_key()).serial_number(x509.random_serial_number())
              .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365))
              .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
              .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
              .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
              .add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname)] + [x509.IPAddress(ip) for ip in ips]), critical=False)
              .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
              .sign(ca_key, hashes.SHA256()))
    private = lambda key: key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    write_new(paths[0], private(ca_key), 0o600)
    write_new(paths[1], ca.public_bytes(serialization.Encoding.PEM), 0o644)
    write_new(paths[2], private(server_key), 0o640)
    write_new(paths[3], server.public_bytes(serialization.Encoding.PEM), 0o644)
    if group is not None:
        for path in paths[2:]: os.chown(path, 0, group)
    return ca.fingerprint(hashes.SHA256()).hex(":").upper()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hostname", default="xr18-soundengineer.local")
    parser.add_argument("--ip", action="append", required=True)
    args = parser.parse_args()
    if os.geteuid() != 0: parser.error("Run as root on the Pi")
    fingerprint = prepare(Path("/etc/xr18-studio"), args.hostname, args.ip,
                          grp.getgrnam("xr18-studio").gr_gid)
    print("Prepared the studio CA and HTTPS certificate.")
    print("CA SHA-256: " + fingerprint)
    print("Public certificate: /etc/xr18-studio/pki/ca.crt")
    print("TLS certificate: /etc/xr18-studio/tls/server.crt")
    print("TLS private key: /etc/xr18-studio/tls/server.key")


if __name__ == "__main__": main()
