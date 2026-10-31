from dataclasses import dataclass
from pathlib import Path
import tomllib
import ipaddress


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

    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            values = tomllib.load(f)["studio"]
        values["drive"] = Path(values["drive"])
        if "routing_backup" in values:
            values["routing_backup"] = Path(values["routing_backup"])
        cfg = cls(**values)
        if cfg.sample_rate not in (44100, 48000):
            raise ValueError("sample_rate must be 44100 or 48000")
        if cfg.reserve_bytes < 0 or cfg.minimum_minutes < 1:
            raise ValueError("Invalid storage reserve")
        if cfg.mixer_ip:
            ipaddress.IPv4Address(cfg.mixer_ip)
        return cfg

