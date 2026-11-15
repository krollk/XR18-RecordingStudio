"""Enroll an existing Replicate token without plaintext files or logged secrets."""
import json
import os
import pwd
from pathlib import Path
import re
import subprocess
import sys

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ENROLL = Path('/run/xr18-replicate-enroll')
PRIVATE = Path('/var/lib/xr18-studio/private')
CREDENTIAL = PRIVATE / 'replicate-token.cred'
NAME = 'replicate-api-token'


def read_token():
    info = CREDENTIAL.stat()
    if not CREDENTIAL.is_file() or CREDENTIAL.is_symlink() or info.st_uid or info.st_mode & 0o077:
        raise ValueError('Replicate credential permissions are unsafe.')
    result = subprocess.run(['systemd-creds', 'decrypt', '--name='+NAME, str(CREDENTIAL), '-'],
                            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    value = result.stdout.decode('ascii').strip()
    if not re.fullmatch(r'r8_[A-Za-z0-9_-]{20,128}', value):
        raise ValueError('Invalid Replicate credential format.')
    return value


def main():
    if os.geteuid() != 0: raise ValueError('Run credential enrollment as root on the Pi.')
    os.umask(0o077)
    if sys.argv[1] == 'prepare':
        if CREDENTIAL.exists(): raise ValueError('An existing connection is already stored; no overwrite.')
        ENROLL.mkdir(mode=0o700, exist_ok=False)
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        (ENROLL/'private.pem').write_bytes(key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        public = key.public_key().public_bytes(serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo)
        path = Path('/home/xradmin/replicate-enrollment-public.pem')
        path.write_bytes(public); os.chmod(path, 0o644)
        print(json.dumps({'prepared': True, 'public_key': str(path), 'credential_stored': False}))
    elif sys.argv[1] == 'store':
        if CREDENTIAL.exists(): raise ValueError('An existing connection is already stored; no overwrite.')
        encrypted = Path('/home/xradmin/replicate-token.encrypted').read_bytes()
        if len(encrypted) != 384: raise ValueError('Invalid encrypted enrollment.')
        key = serialization.load_pem_private_key((ENROLL/'private.pem').read_bytes(), password=None)
        raw = key.decrypt(encrypted, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                               algorithm=hashes.SHA256(), label=None))
        if not re.fullmatch(rb'r8_[A-Za-z0-9_-]{20,128}', raw): raise ValueError('Invalid token format.')
        info = PRIVATE.stat()
        if PRIVATE.is_symlink() or info.st_uid not in (0, pwd.getpwnam('xr18-studio').pw_uid) or info.st_mode & 0o077:
            raise ValueError('Private storage permissions are unsafe.')
        temporary = PRIVATE/'replicate-token.pending'
        if temporary.exists(): raise ValueError('Previous enrollment requires inspection.')
        subprocess.run(['systemd-creds', 'encrypt', '--with-key=host', '--name='+NAME, '-', str(temporary)],
                       input=raw, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        os.chmod(temporary, 0o600)
        temporary.replace(CREDENTIAL)
        if read_token().encode('ascii') != raw: raise ValueError('Credential round-trip check failed.')
        (ENROLL/'private.pem').unlink(); ENROLL.rmdir()
        Path('/home/xradmin/replicate-token.encrypted').unlink()
        print(json.dumps({'stored': True, 'encrypted': True, 'owner_only': True,
                          'plaintext_files_created': False, 'round_trip_verified': True}))
    else:
        raise ValueError('Unknown enrollment operation.')


if __name__ == '__main__':
    try: main()
    except Exception:
        print('Credential enrollment did not complete; inspect configuration without exposing credentials.', file=sys.stderr)
        raise SystemExit(1)
