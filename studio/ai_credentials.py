"""Pi-managed credentials and migration of the legacy passphrase envelope."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .storage import StudioError

AAD = b"xr18-studio/openai-key/v1"
MANAGED_AAD = b"xr18-studio/openai-key/v2"


def passphrase(value):
    if not isinstance(value, str) or not 16 <= len(value) <= 256:
        raise StudioError("Use an unlock passphrase of 16–256 characters.", 400)
    return value


def api_key(value):
    if not isinstance(value, str) or not re.fullmatch(r"sk-[A-Za-z0-9_-]{16,512}", value):
        raise StudioError("Enter an OpenAI project API key, without spaces or line breaks.", 400)
    if value.startswith("sk-admin-"):
        raise StudioError("Use a project key, not an organization Admin API key.", 400)
    return value


def derive_key(phrase, salt):
    return hashlib.scrypt(phrase.encode("utf-8"), salt=salt, n=2**15, r=8, p=1,
                          maxmem=64*1024*1024, dklen=32)


class CredentialStore:
    def __init__(self, state_directory: Path, recording_drive: Path):
        self.directory = state_directory / "private"
        self.path = self.directory / "openai-key.enc"
        self.drive = recording_drive.resolve()

    def _check(self):
        if self.directory.is_symlink() or self.path.is_symlink():
            raise StudioError("Repair the private credential storage path on the Pi.", 503)
        if self.path.resolve().is_relative_to(self.drive):
            raise StudioError("Credential storage must be outside the recording drive.", 503)
        if os.name == "posix" and self.directory.exists():
            info = self.directory.stat()
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise StudioError("The private credential directory must be owner-only (0700).", 503)
        if self.path.exists():
            info = self.path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > 8192:
                raise StudioError("Repair the encrypted credential file on the Pi.", 503)
            if os.name == "posix" and (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077):
                raise StudioError("The encrypted credential file must be owner-only (0600).", 503)

    def configured(self):
        self._check()
        return self.path.is_file()

    def save(self, key, phrase):
        key, phrase = api_key(key), passphrase(phrase)
        self._check()
        salt, nonce = os.urandom(16), os.urandom(12)
        ciphertext = AESGCM(derive_key(phrase, salt)).encrypt(nonce, key.encode("ascii"), AAD)
        encoded = lambda value: base64.b64encode(value).decode("ascii")
        record = {"version": 1, "salt": encoded(salt), "nonce": encoded(nonce),
                  "ciphertext": encoded(ciphertext)}
        self._write(record)

    def save_managed(self, key, master):
        key = api_key(key)
        nonce = os.urandom(12)
        ciphertext = AESGCM(master()).encrypt(nonce, key.encode("ascii"), MANAGED_AAD)
        self._write({"version": 2, "nonce": base64.b64encode(nonce).decode("ascii"),
                     "ciphertext": base64.b64encode(ciphertext).decode("ascii")})

    def _write(self, record):
        self._check()
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._check()
        descriptor, temporary = tempfile.mkstemp(prefix=".openai-", dir=self.directory)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                if os.name == "posix": os.fchmod(output.fileno(), 0o600)
                json.dump(record, output)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, self.path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def _record(self):
        self._check()
        try:
            record = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(record, dict) or record.get("version") not in (1, 2):
                raise ValueError()
            return record
        except FileNotFoundError:
            return None
        except (ValueError, UnicodeError):
            raise StudioError("The encrypted OpenAI key file is invalid. Replace it in Setup.", 503) from None

    def version(self):
        record = self._record() if self.configured() else None
        return record["version"] if record else None

    def load_managed(self, master):
        record = self._record()
        if record is None:
            raise StudioError("Connect an OpenAI project key in Setup → Song lookup.", 401)
        if record["version"] == 1:
            raise StudioError("Finish the one-time key migration in Setup → Song lookup.", 401)
        try:
            nonce, ciphertext = (base64.b64decode(record[field], validate=True) for field in ("nonce", "ciphertext"))
            if len(nonce) != 12:
                raise ValueError()
            return api_key(AESGCM(master()).decrypt(nonce, ciphertext, MANAGED_AAD).decode("ascii"))
        except (InvalidTag, ValueError, KeyError, TypeError, UnicodeError):
            raise StudioError("The saved OpenAI key cannot be read. Replace it in Setup.", 503) from None

    def unlock(self, phrase):
        passphrase(phrase)
        self._check()
        try:
            record = self._record()
            if not record or record["version"] != 1: raise ValueError()
            salt, nonce, ciphertext = (base64.b64decode(record[k], validate=True)
                                       for k in ("salt", "nonce", "ciphertext"))
            if len(salt) != 16 or len(nonce) != 12: raise ValueError()
            return api_key(AESGCM(derive_key(phrase, salt)).decrypt(nonce, ciphertext, AAD).decode("ascii"))
        except InvalidTag:
            raise StudioError("The passphrase is incorrect or the saved key cannot be unlocked.", 401) from None
        except (ValueError, KeyError, TypeError, UnicodeError):
            raise StudioError("The encrypted credential file is invalid. Restore it or remove it on the Pi.", 503) from None

    def remove(self):
        self._check()
        self.path.unlink(missing_ok=True)
