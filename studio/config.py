from dataclasses import dataclass
from pathlib import Path
import tomllib
import ipaddress
import os


@dataclass(frozen=True)
class Config:
    drive: Path = Path("/mnt/xr18")
    require_mount: bool = True
    drive_uuid: str = ""
    socket: str = "/run/xr18-studio/engine.sock"
    engine: str = "/opt/xr18-studio/build/xr18-engine"
    device: str = "hw:CARD=XR18,DEV=0"
    sample_rate: int = 48000
    reserve_bytes: int = 536870912
    minimum_minutes: int = 10
    host: str = "0.0.0.0"
    port: int = 8080
    mixer_ip: str = ""
    routing_backup: Path = Path("/var/lib/xr18-studio/routing-backup.json")
    sharing_socket: str = "/run/xr18-share-control.sock"
    appliance_socket: str = "/run/xr18-appliance.sock"
    tls_cert: str = ""
    tls_key: str = ""
    tls_port: int = 8443

    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            values = tomllib.load(f)["studio"]
        values["drive"] = Path(values["drive"])
        if "routing_backup" in values:
            values["routing_backup"] = Path(values["routing_backup"])
        # Service defaults allow rollback to old releases without introducing
        # unknown keys into their TOML configuration.
        values.setdefault("tls_cert", os.environ.get("XR18_TLS_CERT", ""))
        values.setdefault("tls_key", os.environ.get("XR18_TLS_KEY", ""))
        values.setdefault("tls_port", int(os.environ.get("XR18_TLS_PORT", "8443")))
        cfg = cls(**values)
        if bool(cfg.tls_cert) != bool(cfg.tls_key):
            raise ValueError("Configure both tls_cert and tls_key, or neither")
        if not 1 <= cfg.tls_port <= 65535 or (cfg.tls_cert and cfg.tls_port == cfg.port):
            raise ValueError("tls_port must be a valid port different from the HTTP port")
        if cfg.sample_rate not in (44100, 48000):
            raise ValueError("sample_rate must be 44100 or 48000")
        if cfg.reserve_bytes < 0 or cfg.minimum_minutes < 1:
            raise ValueError("Invalid storage reserve")
        if cfg.mixer_ip:
            ipaddress.IPv4Address(cfg.mixer_ip)
        return cfg

