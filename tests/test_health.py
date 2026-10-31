from pathlib import Path
import pytest
from studio.health import read_health


@pytest.mark.parametrize("device,expected", [("hw:CARD=XR18,DEV=0", "Detected"), ("hw:2,0", "Detected"), ("hw:CARD=Missing,DEV=0", "Not detected"), ("default", "Unavailable")])
def test_usb_presence_matches_the_configured_card(monkeypatch, device, expected):
    real_read = Path.read_text
    def read(path, *args, **kwargs):
        if str(path) == "/proc/asound/cards":
            return " 0 [Headphones     ]: bcm2835 - Headphones\n 2 [XR18           ]: USB-Audio - XR18\n"
        return real_read(path, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", read)
    assert read_health(device)["usb"] == expected
