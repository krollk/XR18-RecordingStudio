"""Rotatable cloud keys encrypted with a systemd-delivered, machine-bound key."""
import base64,hashlib,json,os,re,stat,tempfile
from datetime import datetime,timezone
from pathlib import Path
import aiohttp
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .storage import StudioError

PROVIDERS={
    'replicate':{'name':'Replicate','purpose':'Cloud song structure, downbeats, chords and transcription fallback',
        'console_url':'https://replicate.com/account/api-tokens','permissions':'API token with model prediction and file-upload access'},
    'elevenlabs':{'name':'ElevenLabs','purpose':'Align published lyrics to the album audio',
        'console_url':'https://elevenlabs.io/app/developers/api-keys','permissions':'Forced Alignment: Access; User: Access. Set an account credit cap.'}}

def validate_key(provider,key):
    pattern={'replicate':r'r8_[A-Za-z0-9_-]{20,200}','elevenlabs':r'[A-Za-z0-9_-]{20,256}'}.get(provider)
    if not pattern:raise StudioError('Unknown cloud service.',400)
    if not isinstance(key,str) or not re.fullmatch(pattern,key):raise StudioError('Enter a valid '+PROVIDERS[provider]['name']+' API key without whitespace.',400)
    return key

class ProviderStore:
    def __init__(self,state,drive=None,master=None):
        self.directory=Path(state)/'private';self.drive=Path(drive).resolve() if drive else None
        self._master=master
    def master(self):
        if self._master is not None:return self._master
        directory=os.environ.get('CREDENTIALS_DIRECTORY')
        try:value=(Path(directory)/'provider-vault-key').read_bytes() if directory else b''
        except OSError:value=b''
        if len(value)!=32:raise StudioError('Cloud key rotation is not installed on this Pi.',503)
        return value
    def path(self,provider):
        if provider not in PROVIDERS:raise StudioError('Unknown cloud service.',400)
        path=self.directory/('provider-'+provider+'.enc')
        if self.directory.is_symlink() or path.is_symlink() or (self.drive and path.resolve().is_relative_to(self.drive)):
            raise StudioError('Repair the private cloud credential path.',503)
        for item in (self.directory,path):
            if not item.exists():continue
            info=item.stat()
            if os.name=='posix' and (info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)&0o077):
                raise StudioError('Cloud credentials must be owner-only on private Pi storage.',503)
        if path.exists() and (not path.is_file() or path.stat().st_size>8192):raise StudioError('Invalid cloud credential file.',503)
        return path
    def configured(self,provider):return self.path(provider).is_file()
    def load(self,provider):
        path=self.path(provider)
        try:
            envelope=json.loads(path.read_text());nonce=base64.b64decode(envelope['nonce'],validate=True)
            raw=AESGCM(self.master()).decrypt(nonce,base64.b64decode(envelope['ciphertext'],validate=True),('xr18-cloud-key/v1/'+provider).encode())
            record=json.loads(raw);validate_key(provider,record['key']);return record
        except StudioError:raise
        except Exception:raise StudioError(PROVIDERS[provider]['name']+' key cannot be read. Replace it in Settings.',503) from None
    def save(self,provider,key,label):
        validate_key(provider,key)
        if not isinstance(label,str) or not 1<=len(label.strip())<=80 or any(ord(c)<32 for c in label):raise StudioError('Use a key label of 1–80 characters.',400)
        path=self.path(provider);self.directory.mkdir(mode=0o700,parents=True,exist_ok=True);self.path(provider)
        record={'key':key,'label':label.strip(),'updated_at':datetime.now(timezone.utc).isoformat()}
        nonce=os.urandom(12);encrypted=AESGCM(self.master()).encrypt(nonce,json.dumps(record).encode(),('xr18-cloud-key/v1/'+provider).encode())
        envelope={'version':1,'nonce':base64.b64encode(nonce).decode(),'ciphertext':base64.b64encode(encrypted).decode()}
        fd,tmp=tempfile.mkstemp(prefix='.provider-',dir=self.directory)
        try:
            with os.fdopen(fd,'w') as stream:
                if os.name=='posix':os.fchmod(stream.fileno(),0o600)
                json.dump(envelope,stream);stream.flush();os.fsync(stream.fileno())
            os.replace(tmp,path)
        finally:Path(tmp).unlink(missing_ok=True)
        return self.status(provider)
    def status(self,provider):
        configured=self.configured(provider);result={'id':provider,**PROVIDERS[provider],'configured':configured,'storage':'Encrypted on the Pi'}
        if configured:
            record=self.load(provider)
            result.update(label=record['label'],updated_at=record['updated_at'],fingerprint=hashlib.sha256(record['key'].encode()).hexdigest()[:12])
        return result
    def remove(self,provider):self.path(provider).unlink(missing_ok=True)

def runtime_token(provider):
    state=Path(os.environ.get('STATE_DIRECTORY','/var/lib/xr18-studio').split(':')[0])
    store=ProviderStore(state)
    if store.configured(provider):return store.load(provider)['key']
    # Compatibility for releases before migration; a disconnected vault entry
    # is represented explicitly, so old systemd credentials cannot revive it.
    raise StudioError(PROVIDERS[provider]['name']+' is not connected. Open Settings → Song lookup.',503)

async def check_key(provider,key):
    validate_key(provider,key)
    url={'replicate':'https://api.replicate.com/v1/account','elevenlabs':'https://api.elevenlabs.io/v1/user/subscription'}[provider]
    headers={'Authorization':'Bearer '+key} if provider=='replicate' else {'xi-api-key':key}
    try:
        async with aiohttp.ClientSession(headers=headers,timeout=aiohttp.ClientTimeout(total=12,connect=6),trust_env=False) as session:
            async with session.get(url,allow_redirects=False) as response:
                if response.status!=200:raise StudioError(PROVIDERS[provider]['name']+' connection check returned HTTP '+str(response.status)+'. The saved key was not changed.',502)
                raw=bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    raw.extend(chunk)
                    if len(raw)>65536:raise StudioError('Cloud account response exceeds its limit.',502)
                data=json.loads(raw)
    except StudioError:raise
    except Exception:raise StudioError(PROVIDERS[provider]['name']+' connection check failed. The saved key was not changed.',503) from None
    result={'reachable':True,'checked_at':datetime.now(timezone.utc).isoformat(),'message':PROVIDERS[provider]['name']+' key accepted.'}
    if provider=='elevenlabs':
        result['allowance']={k:data.get(k) for k in ('tier','character_count','character_limit','max_credit_limit_extension','allowed_to_extend_character_limit','current_overage')}
        result['message']+=' Account access works; the alignment endpoint is checked when a song runs.'
    return result
