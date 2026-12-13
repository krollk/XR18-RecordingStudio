"""Song research over protected connections, with local key administration."""
import asyncio
from collections import deque
import hashlib
import ipaddress
import json
import secrets
import time
from urllib.parse import urlsplit

from aiohttp import web

from .ai_credentials import CredentialStore, api_key
from .song_lookup import (MODEL, MODEL_LABEL, MODELS, LookupFailure, lookup_options, lookup_song,
                          openai_request, research_options, selected_model)
from .storage import StudioError
from .song_agent import SongAgentJobs
from .song_local import LocalAudioJobs
from .song_cloud import CloudAudioJobs
from .music_provider import reachable as music_reachable
from .provider_credentials import ProviderStore,PROVIDERS,check_key,validate_key
from .stem_jobs import StemJobs
from .song_repair import SongRepair
from .song_research_budget import WEB_MODEL

STEM_JOBS = web.AppKey("stem_jobs", StemJobs)
REPAIR_COOKIE = "xr18_song_repair"


def local_connection(request):
    try:
        # Require a numeric loopback Host as well as the actual socket peer.
        # Neither DNS names nor X-Forwarded-* can turn LAN HTTP into a trusted hop.
        host = urlsplit("http://" + request.host).hostname
        return ipaddress.ip_address(request.remote).is_loopback and ipaddress.ip_address(host).is_loopback
    except (ValueError, TypeError):
        return False


def protected_connection(request):
    return request.secure or local_connection(request)


def require_key_admin(request):
    if not local_connection(request):
        raise StudioError("Change provider keys through a local browser or SSH tunnel to the Pi.", 403)


class AISettings:
    def __init__(self, config, songs=None):
        self.songs = songs
        self.store = CredentialStore(config.routing_backup.parent, config.drive)
        self.providers = ProviderStore(config.routing_backup.parent, config.drive)
        self.provider_checks = {}
        self.auth_attempts = deque()
        self.lookup_attempts = deque()
        self.last_test = 0.0
        self.credentials_lock = asyncio.Lock()
        self.lookup_lock = asyncio.Lock()
        self.agent_jobs = SongAgentJobs(config.routing_backup.parent)
        self.local_jobs = LocalAudioJobs(config.routing_backup.parent)
        self.cloud_jobs = CloudAudioJobs(config.routing_backup.parent, songs)
        self.research_connections = {}
        self.repair = SongRepair(songs) if songs is not None else None

    async def research_ready(self, key, force=False):
        fingerprint = hashlib.sha256(key.encode()).hexdigest()
        cached = self.research_connections.get(fingerprint)
        if not force and cached and cached['expires'] > time.monotonic(): return cached['result']
        try:
            async def alignment_ready():
                return await check_key('elevenlabs',self.providers.load('elevenlabs')['key'])
            checks = await asyncio.gather(openai_request(key, 'GET', '/models/' + WEB_MODEL),
                openai_request(key, 'GET', '/models/gpt-6.1-sol'),
                music_reachable(), alignment_ready(), return_exceptions=True)
            if isinstance(checks[0], Exception): raise checks[0]
            unavailable = [label for label, check in zip(('OpenAI evidence review','Replicate music analysis','ElevenLabs alignment'),checks[1:])
                           if isinstance(check, Exception)]
            message = ('Research can start. '+ ' and '.join(unavailable)+' unavailable. Fallbacks will be attempted.'
                       if unavailable else 'OpenAI research, Replicate music analysis and ElevenLabs alignment are reachable.')
            result = {'available': True, 'message': message, 'unavailable_providers': unavailable}
        except Exception as error:
            result = {'available': False, 'message': str(error) if isinstance(error, StudioError) else 'Agent connection is unavailable.'}
        self.research_connections = {fingerprint: {'expires':time.monotonic()+60, 'result':result}}
        return result

    def purge(self):
        now = time.monotonic()
        while self.auth_attempts and self.auth_attempts[0] <= now - 60: self.auth_attempts.popleft()
        while self.lookup_attempts and self.lookup_attempts[0] <= now - 3600: self.lookup_attempts.popleft()

    def lookup_limit(self):
        self.purge()
        now = time.monotonic()
        if len(self.lookup_attempts) >= 20 or (self.lookup_attempts and now - self.lookup_attempts[-1] < 10):
            raise StudioError("Song lookup is limited to one request per 10 seconds and 20 per hour on this Pi.", 429)
        self.lookup_attempts.append(now)

    async def handle_repair(self, request, action, payload, key):
        if self.repair is None:
            raise StudioError("Song repair is unavailable.", 503)
        cookie = request.cookies.get(REPAIR_COOKIE, "")
        new_owner = not cookie or len(cookie) != 43
        if new_owner:
            cookie = secrets.token_urlsafe(32)
        owner = hashlib.sha256(cookie.encode() + b"\0" + key.encode()).hexdigest()
        self.repair.purge()
        result = await self.repair.command(action, payload, owner, key, self.lookup_limit)
        response = web.json_response(result)
        if new_owner:
            response.set_cookie(REPAIR_COOKIE, cookie, httponly=True, secure=request.secure,
                                samesite="Strict", path="/api/openai")
        return response

    def lookup_key(self):
        return self.store.load_managed(self.providers.master)

    def check_current_key(self, key):
        if self.lookup_key() != key:
            raise StudioError("The saved OpenAI key changed during this request.", 409)

    def status(self, request):
        configured = self.store.configured()
        protected = protected_connection(request)
        version, ready, error = None, False, None
        if protected and configured:
            try:
                version = self.store.version()
                if version == 2:
                    self.lookup_key()
                    ready = True
            except StudioError as failure:
                error = str(failure)
        return {"configured": configured, "ready": ready, "migration_required": version == 1,
                "credential_error": error, "protected_connection": protected,
                "local_setup": local_connection(request), "model": MODEL, "model_label": MODEL_LABEL}

    def auth_limit(self):
        self.purge()
        if len(self.auth_attempts) >= 5:
            raise StudioError("Too many migration attempts. Wait a minute before trying again.", 429)
        self.auth_attempts.append(time.monotonic())

    async def handle(self, request):
        action = request.match_info["action"]
        if action == "status": return web.json_response(self.status(request))
        if action == "options": return web.json_response(research_options())
        if not protected_connection(request):
            raise StudioError("Open Setup through an SSH tunnel at 127.0.0.1, or use trusted HTTPS, before entering credentials.", 403)
        origin = request.headers.get("Origin")
        if origin and origin != request.scheme + "://" + request.host:
            raise StudioError("The integration request must come from this studio origin.", 403)
        processing = action in ('research-upload', 'research-start', 'cloud-start', 'agent-start', 'agent-resume',
                                'repair-start', 'repair-apply', 'stems-start', 'stems-retry', 'lookup')
        if processing and self.songs is not None:
            self.songs.require_processing()
        if action == 'research-upload':
            return web.json_response(await self.cloud_jobs.uploads.receive(request))
        # Limit both fixed-length and chunked bodies before decoding secrets.
        raw = bytearray()
        body_limit = 300 * 1024 if action in ("research-start", "agent-start", "local-start") else 128 * 1024 if action == "lookup" else 8192
        async for chunk in request.content.iter_chunked(4096):
            raw.extend(chunk)
            if len(raw) > body_limit: raise StudioError("The integration request is too large.", 413)
        try: payload = json.loads(raw)
        except (ValueError, UnicodeError): raise StudioError("Send a valid JSON object.", 400) from None
        if not isinstance(payload, dict): raise StudioError("Send a JSON object.", 400)
        if processing and self.songs is not None:
            self.songs.require_processing()  # Capture may have started while receiving the body.
        if action=='connections':
            status = self.status(request)
            key = self.lookup_key() if status['ready'] else None
            services=[{'id':'openai','name':'OpenAI','purpose':'Song discovery and review of cloud measurements',
                'configured':status['configured'],'label':'OpenAI project key',
                'fingerprint':hashlib.sha256(key.encode()).hexdigest()[:12] if key else None,
                'error':status['credential_error'],
                'console_url':'https://platform.openai.com/api-keys','storage':'Encrypted on the Pi'}]
            for provider in PROVIDERS:
                try:services.append({**self.providers.status(provider),**self.provider_checks.get(provider,{})})
                except StudioError as error:services.append({'id':provider,**PROVIDERS[provider],'configured':False,'error':str(error)})
            return web.json_response({'services':services,'public_sources':[
                {'name':'LRCLIB','purpose':'Published lyrics and source timing candidates','credential_required':False},
                {'name':'YouTube public album audio','purpose':'Reference retrieval on the Pi','credential_required':False}],
                'rotation_available':local_connection(request)})
        # A random job ID grants read-only access to that job, not use of the API key.
        # Audio jobs remain visible if the OpenAI key is removed.
        if action == "agent-status":
            return web.json_response(self.agent_jobs.status(payload.get("job_id")))
        if action == "cloud-status":
            return web.json_response(self.cloud_jobs.status(payload.get("job_id")))
        if action == "research-log":
            return web.json_response(self.cloud_jobs.audit(payload.get("job_id")))
        if action == "research-history":
            return web.json_response(await asyncio.to_thread(self.cloud_jobs.latest, payload.get("song_id")))
        # Local analysis uses no saved key or paid API. Keep the same trusted
        # connection/origin checks without requiring a provider key.
        if action == "local-options": return web.json_response({'available':False, 'scope':'Local model analysis has been retired.'})
        if action == "local-status": return web.json_response(self.local_jobs.status(payload.get("job_id")))
        if action in ("local-start", "local-resume"):
            raise StudioError('Local model analysis has been retired. Use Research song.', 410)
        if action == "local-cancel": return web.json_response(await self.local_jobs.cancel(payload.get("job_id")))
        if action in ("save", "migrate", "remove"):
            if action != "migrate":
                require_key_admin(request)
            if self.credentials_lock.locked(): raise StudioError("Another credential change is in progress.", 409)
            async with self.credentials_lock:
                if action == "remove":
                    if payload.get("confirm") is not True: raise StudioError("Confirm removal of the saved key.", 400)
                    await asyncio.to_thread(self.store.remove)
                elif action == "migrate":
                    if self.store.version() != 1:
                        raise StudioError("There is no legacy OpenAI key to migrate.", 409)
                    self.auth_limit()
                    key = await asyncio.to_thread(self.store.unlock, payload.get("passphrase"))
                    await asyncio.to_thread(self.store.save_managed, key, self.providers.master)
                else:
                    key = api_key(payload.get("api_key"))
                    if payload.get("billing_acknowledged") is not True:
                        raise StudioError("Acknowledge separate OpenAI API billing before saving.", 400)
                    self.providers.master()
                    # Validate a replacement before touching the working key.
                    if self.store.configured():
                        await openai_request(key,'GET','/models/'+MODEL)
                    await asyncio.to_thread(self.store.save_managed, key, self.providers.master)
                self.research_connections.clear()
                if self.repair is not None:
                    await self.repair.close()
                return web.json_response(self.status(request))
        if action in ('connection-test','connection-save','connection-remove'):
            if action == 'connection-test':
                self.lookup_key()
            else:
                require_key_admin(request)
            provider=payload.get('provider')
            if provider not in PROVIDERS:raise StudioError('Unknown cloud service.',400)
            if self.credentials_lock.locked():raise StudioError('Another credential change is in progress.',409)
            async with self.credentials_lock:
                if action=='connection-test':
                    result=await check_key(provider,self.providers.load(provider)['key'])
                    self.provider_checks[provider]=result
                    return web.json_response(result)
                if any(not task.done() for task in self.cloud_jobs.tasks.values()):
                    raise StudioError('Wait for the current research job to finish before changing cloud keys.',409)
                if action=='connection-remove':
                    if payload.get('confirm') is not True:raise StudioError('Confirm removal of this connection.',400)
                    await asyncio.to_thread(self.providers.remove,provider)
                    self.provider_checks.pop(provider,None);self.research_connections.clear()
                    return web.json_response({'message':'Connection removed from this Pi. Revoke the old key separately at the provider.'})
                key=validate_key(provider,payload.get('api_key'))
                result=await check_key(provider,key)
                saved=await asyncio.to_thread(self.providers.save,provider,key,payload.get('label'))
                self.provider_checks[provider]=result;self.research_connections.clear()
                return web.json_response({'service':{**saved,**result},'message':'New key checked and saved encrypted. The Pi uses it for the next job. You can now revoke the old key at the provider.'})
        if action == 'research-start' and payload.get('upload_id') and payload.get('allow_cloud_audio', False) is False:
            return web.json_response(await self.cloud_jobs.start('', {**payload,'mode':'research'}))
        key = self.lookup_key()
        if action.startswith('repair-'):
            return await self.handle_repair(request, action, payload, key)
        if action in ('stems-start', 'stems-retry', 'stems-cancel'):
            jobs = request.app[STEM_JOBS]
            resume_id = None
            if action == 'stems-retry' and 'resume_job_id' in payload:
                resume_id = payload['resume_job_id']
                if not isinstance(resume_id, str) or len(resume_id) != 32:
                    raise StudioError('Choose a split to resume.', 400)
            result = (await jobs.cancel(payload.get('song_id')) if action == 'stems-cancel' else
                      await jobs.start(payload.get('song_id'), retry=action == 'stems-retry', resume_id=resume_id,
                                       output_format=payload.get('output_format')))
            return web.json_response(result)
        if action == 'research-ready': return web.json_response(await self.research_ready(key))
        if action == 'research-start':
            ready = await self.research_ready(key, force=True)
            if self.songs is not None:
                self.songs.require_processing()
            if not ready['available'] and not (payload.get('audio_reference_url') or payload.get('upload_id')):
                raise StudioError(ready['message'], 503)
            self.check_current_key(key)
            return web.json_response(await self.cloud_jobs.start(key, {**payload, 'mode':'research'}))
        if action == "cloud-start":
            return web.json_response(await self.cloud_jobs.start(key, payload))
        if action == "agent-start":
            return web.json_response(await self.agent_jobs.start(key, payload))
        if action == "agent-resume":
            return web.json_response(await self.agent_jobs.resume(key, payload.get("job_id")))
        if action == "agent-cancel":
            return web.json_response(await self.agent_jobs.cancel(key, payload.get("job_id")))
        if self.lookup_lock.locked(): raise StudioError("An OpenAI request is already running. Wait for it to finish.", 409)
        async with self.lookup_lock:
            if action == "test":
                model = selected_model(payload.get("model", MODEL))
                now = time.monotonic()
                if now - self.last_test < 3: raise StudioError("Wait a few seconds before testing again.", 429)
                self.last_test = now
                await openai_request(key, "GET", "/models/" + model)
                self.check_current_key(key)
                return web.json_response({"ok": True, "model": model, "message": f"Key accepted and {MODELS[model]} accessible. A song lookup separately checks billing and web-search access."})
            if action == "lookup":
                from .song_map import research_input
                query = {**research_input(payload), **lookup_options(payload), "debug": payload.get("debug", False)}
                self.lookup_limit()
                try:
                    result = await lookup_song(key, query)
                except LookupFailure as error:
                    self.check_current_key(key)
                    return web.json_response({"error": str(error), "debug": error.trace}, status=error.status)
                self.check_current_key(key)
                return web.json_response(result)
        raise StudioError("Unknown integration operation.", 404)


SETTINGS = web.AppKey("openai_settings", AISettings)


async def handle_ai(request):
    # Do not let provider bodies, invalid JSON, exception details or paths pass
    # through the app's general-purpose error reporter.
    try:
        return await request.app[SETTINGS].handle(request)
    except StudioError:
        raise
    except Exception:
        if request.match_info["action"].startswith("stems-"):
            raise StudioError("Studio could not update the Replicate split. Check the saved reference and Song lookup connection.", 503) from None
        raise StudioError("The OpenAI settings operation failed. Check the private store and connection on the Pi.", 503) from None


def register_ai(app, config, stem_jobs, *, songs=None):
    manager = AISettings(config, songs)
    app[SETTINGS] = manager
    app[STEM_JOBS] = stem_jobs
    app.router.add_get("/api/openai/{action:status|options}", handle_ai)
    app.router.add_post("/api/openai/{action:save|migrate|remove|test|lookup|agent-start|agent-status|agent-resume|agent-cancel|local-options|local-start|local-status|local-resume|local-cancel|cloud-start|cloud-status|research-ready|research-start|research-log|research-history|connections|connection-test|connection-save|connection-remove|stems-start|stems-retry|stems-cancel|repair-start|repair-status|repair-cancel|repair-apply}", handle_ai)
    app.router.add_post('/api/openai/{action:research-upload}', handle_ai)

    async def lifetime(app):
        # Retired local neural analysis must never restart in the background.
        async def expire_uploads():
            while True:
                try:
                    manager.cloud_jobs.uploads.purge()
                except OSError:
                    pass
                await asyncio.sleep(3600)

        expiry = asyncio.create_task(expire_uploads())
        try: yield
        finally:
            expiry.cancel()
            await asyncio.gather(expiry,return_exceptions=True)
            await manager.agent_jobs.close()
            await manager.local_jobs.close()
            await manager.cloud_jobs.close()
            if manager.repair is not None:
                await manager.repair.close()
    app.cleanup_ctx.append(lifetime)
