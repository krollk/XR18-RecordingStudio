"""Small RIFF/RF64 reader used to verify recordings without loading audio."""
import struct


def inspect_wav(path):
    with open(path, "rb") as f:
        kind, _, wave = struct.unpack("<4sI4s", f.read(12))
        if kind not in (b"RIFF", b"RF64") or wave != b"WAVE":
            raise ValueError("Not a WAV/RF64 file")
        data64 = None
        fmt = None
        while header := f.read(8):
            tag, length = struct.unpack("<4sI", header)
            if tag == b"ds64":
                _, data64, _ = struct.unpack("<QQQ", f.read(24))
                f.seek(length - 24 + (length & 1), 1)
            elif tag == b"fmt ":
                fmt = struct.unpack("<HHIIHH", f.read(16))
                f.seek(length - 16 + (length & 1), 1)
            elif tag == b"data":
                if not fmt:
                    raise ValueError("WAV has no format")
                size = data64 if length == 0xFFFFFFFF else length
                if size is None:
                    raise ValueError("RF64 has no data length")
                start = f.tell()
                available = f.seek(0, 2) - start
                if size > available or size % fmt[4]:
                    raise ValueError("Truncated WAV data")
                return {"frames": size // fmt[4], "channels": fmt[1], "sample_rate": fmt[2], "bits": fmt[5]}
            else:
                f.seek(length + (length & 1), 1)
    raise ValueError("WAV has no audio data")

