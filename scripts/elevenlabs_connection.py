"""Enroll a scoped alignment key encrypted end-to-end; never log its value."""
import json,os,pwd,re,subprocess,sys
from pathlib import Path
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import padding,rsa

ENROLL=Path('/run/xr18-elevenlabs-enroll')
PRIVATE=Path('/var/lib/xr18-studio/private')
CREDENTIAL=PRIVATE/'elevenlabs-token.cred'
NAME='elevenlabs-api-token'
PUBLIC=Path('/home/xradmin/elevenlabs-enrollment-public.pem')
ENCRYPTED=Path('/home/xradmin/elevenlabs-token.encrypted')

def valid(raw):return bool(re.fullmatch(rb'[A-Za-z0-9_-]{20,256}',raw))
def read_token():
    info=CREDENTIAL.stat()
    if not CREDENTIAL.is_file() or CREDENTIAL.is_symlink() or info.st_uid or info.st_mode&0o077:
        raise ValueError('Alignment credential permissions are unsafe.')
    result=subprocess.run(['systemd-creds','decrypt','--name='+NAME,str(CREDENTIAL),'-'],
        check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    value=result.stdout.strip()
    if not valid(value):raise ValueError('Invalid alignment credential format.')
    return value.decode('ascii')

def main():
    if os.geteuid()!=0:raise ValueError('Enrollment requires root on the Pi.')
    os.umask(0o077)
    if sys.argv[1]=='prepare':
        if CREDENTIAL.exists():raise ValueError('Connection already exists; no overwrite.')
        ENROLL.mkdir(mode=0o700,exist_ok=False)
        key=rsa.generate_private_key(public_exponent=65537,key_size=3072)
        (ENROLL/'private.pem').write_bytes(key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        PUBLIC.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo));PUBLIC.chmod(0o644)
        print(json.dumps({'prepared':True,'public_key':str(PUBLIC),'credential_stored':False}))
    elif sys.argv[1]=='store':
        if CREDENTIAL.exists():raise ValueError('Connection already exists; no overwrite.')
        encrypted=ENCRYPTED.read_bytes()
        if len(encrypted)!=384:raise ValueError('Invalid encrypted enrollment.')
        key=serialization.load_pem_private_key((ENROLL/'private.pem').read_bytes(),password=None)
        raw=key.decrypt(encrypted,padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=None))
        if not valid(raw):raise ValueError('Invalid credential format.')
        info=PRIVATE.stat()
        if PRIVATE.is_symlink() or info.st_uid not in (0,pwd.getpwnam('xr18-studio').pw_uid) or info.st_mode&0o077:
            raise ValueError('Private storage permissions are unsafe.')
        pending=PRIVATE/'elevenlabs-token.pending'
        if pending.exists():raise ValueError('Previous enrollment needs inspection.')
        subprocess.run(['systemd-creds','encrypt','--with-key=host','--name='+NAME,'-',str(pending)],
            input=raw,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        pending.chmod(0o600);pending.replace(CREDENTIAL)
        if read_token().encode('ascii')!=raw:raise ValueError('Credential round-trip check failed.')
        (ENROLL/'private.pem').unlink();ENROLL.rmdir();ENCRYPTED.unlink()
        print(json.dumps({'stored':True,'encrypted':True,'owner_only':True,'round_trip_verified':True,'plaintext_files_created':False}))
    else:raise ValueError('Unsupported enrollment operation.')
if __name__=='__main__':
    try:main()
    except Exception:
        print('Alignment credential enrollment failed; inspect configuration without exposing credentials.',file=sys.stderr)
        raise SystemExit(1)
