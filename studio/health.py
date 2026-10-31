"""Low-frequency appliance observations, separate from the audio thread."""
import os
import re
from pathlib import Path
import shutil
import subprocess
import time


def read_health(device=""):
    result = {"checked_at": time.time(), "temperature_c": None, "power": "Unavailable",
              "load": None, "uptime_seconds": None, "usb": "Unavailable"}
    match = re.fullmatch(r"(?:plug)?hw:(?:CARD=)?([^,]+)(?:,.*)?", device)
    if match:
        try:
            cards = re.findall(r"^\s*(\d+)\s+\[([^\]]+)\]", Path("/proc/asound/cards").read_text(), re.M)
            result["usb"] = "Detected" if any(match[1] in (number, name.strip()) for number, name in cards) else "Not detected"
        except OSError:
            pass
    try:
        result["temperature_c"] = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
    except (OSError, ValueError):
        pass
    try:
        result["load"] = os.getloadavg()[0]
        result["uptime_seconds"] = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, AttributeError):
        pass
    command = shutil.which("vcgencmd")
    if command:
        try:
            value = subprocess.run([command, "get_throttled"], capture_output=True, text=True, timeout=2, check=True)
            bits = int(value.stdout.strip().split("=")[1], 16)
            result["power"] = "Undervoltage now" if bits & 1 else "Throttling now" if bits & 0xe else "Earlier power/thermal warning" if bits & 0xf0000 else "Healthy"
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            pass
    return result
