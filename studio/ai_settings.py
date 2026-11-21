"""Private integration endpoints, isolated from unauthenticated mixer controls."""
import asyncio
from collections import deque
import contextlib
from dataclasses import dataclass, field
import hashlib
import ipaddress
import json
import secrets
import time
from urllib.parse import urlsplit

from aiohttp import web

from .ai_credentials import CredentialStore, api_key, passphrase
from .song_lookup import (MODEL, MODEL_LABEL, MODELS, LookupFailure, lookup_options, lookup_song,
                          openai_request, research_options, selected_model)
from .storage import StudioError
from .song_agent import SongAgentJobs, request as agent_request, AGENT
from .song_local import LocalAudioJobs
from .song_cloud import CloudAudioJobs
from .music_provider import reachable as music_reachable
from .provider_credentials import ProviderStore,PROVIDERS,check_key,validate_key
from .stem_jobs import StemJobs
from .song_repair import SongRepair

COOKIE = "xr18_openai_session"
SESSION_SECONDS = 4 * 60 * 60
STEM_JOBS = web.AppKey("stem_jobs", StemJobs)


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


@dataclass(repr=False)
class Session:
    key: str = field(repr=False)
    expires: float
    origin: str


class AISettings:
    def __init__(self, config, songs=None):
        self.store = CredentialStore(config.routing_backup.parent, config.drive)
        self.providers = ProviderStore(config.routing_backup.parent, config.drive)
        self.provider_checks = {}
        self.sessions = {}
        self.auth_attempts = deque()
        self.lookup_attempts = deque()
        self.last_test = 0.0
        self.credentials_lock = asyncio.Lock()
        self.lookup_lock = asyncio.Lock()
        self.agent_jobs = SongAgentJobs(config.routing_backup.parent)
        self.local_jobs = LocalAudioJobs(config.routing_backup.parent)
        self.cloud_jobs = CloudAudioJobs(config.routing_backup.parent)
        self.research_connections = {}
        self.repair = SongRepair(songs) if songs is not None else None

    async def research_ready(self, session, force=False):
        fingerprint = hashlib.sha256(session.key.encode()).hexdigest()
        cached = self.research_connections.get(fingerprint)
        if not force and cached and cached['expires'] > time.monotonic(): return cached['result']
        try:
            async def alignment_ready():
                return await check_key('elevenlabs',self.providers.load('elevenlabs')['key'])
            checks = await asyncio.gather(agent_request(session.key, 'GET', '/agents/' + AGENT),
                openai_request(session.key, 'GET', '/models/gpt-6.1-sol'),
                music_reachable(), alignment_ready(), return_exceptions=True)
            failure = next((item for item in checks[:2] if isinstance(item, Exception)), None)
            if failure: raise failure
            unavailable = [label for label, check in zip(('Replicate music analysis','ElevenLabs alignment'),checks[2:])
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
        self.sessions = {token: session for token, session in self.sessions.items() if session.expires > now}
        if self.repair is not None:
            self.repair.purge(self.sessions)
        while self.auth_attempts and self.auth_attempts[0] <= now - 60: self.auth_attempts.popleft()
        while self.lookup_attempts and self.lookup_attempts[0] <= now - 3600: self.lookup_attempts.popleft()

    def lookup_limit(self):
        self.purge()
        now = time.monotonic()
        if len(self.lookup_attempts) >= 20 or (self.lookup_attempts and now - self.lookup_attempts[-1] < 10):
            raise StudioError("Song lookup is limited to one request per 10 seconds and 20 per hour on this Pi.", 429)
        self.lookup_attempts.append(now)

    def session(self, request, required=True):
        self.purge()
        token = request.cookies.get(COOKIE, "")
        identifier = hashlib.sha256(token.encode()).hexdigest() if len(token) <= 128 else ""
        session = self.sessions.get(identifier)
        if session and session.origin != request.scheme + "://" + request.host: session = None
        if required and not session: raise StudioError("Unlock song lookup in Setup first.", 401)
        return session

    def status(self, request):
        return {"configured": self.store.configured(), "unlocked": bool(self.session(request, False)),
                "protected_connection": protected_connection(request),
                "local_setup": local_connection(request), "model": MODEL, "model_label": MODEL_LABEL,
                "session_seconds": SESSION_SECONDS}

    def grant(self, request, key):
        # Each unlock replaces this browser's previous session. Limit retained
        # secrets even when the caller intentionally discards returned cookies.
        self.purge()
        previous = request.cookies.get(COOKIE, "")
        self.sessions.pop(hashlib.sha256(previous.encode()).hexdigest(), None)
        while len(self.sessions) >= 8: self.sessions.pop(next(iter(self.sessions)))
        token = secrets.token_urlsafe(32)
        self.sessions[hashlib.sha256(token.encode()).hexdigest()] = Session(
            key, time.monotonic() + SESSION_SECONDS, request.scheme + "://" + request.host)
        response = web.json_response({**self.status(request), "unlocked": True})
        response.set_cookie(COOKIE, token, httponly=True, secure=request.secure,
                            samesite="Strict", path="/api/openai", max_age=SESSION_SECONDS)
        return response

    def auth_limit(self):
        self.purge()
        if len(self.auth_attempts) >= 5:
            raise StudioError("Too many unlock attempts. Wait a minute before trying again.", 429)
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
        # Limit both fixed-length and chunked bodies before decoding secrets.
        raw = bytearray()
        body_limit = 300 * 1024 if action in ("agent-start", "local-start") else 128 * 1024 if action == "lookup" else 8192
        async for chunk in request.content.iter_chunked(4096):
            raw.extend(chunk)
            if len(raw) > body_limit: raise StudioError("The integration request is too large.", 413)
        try: payload = json.loads(raw)
        except (ValueError, UnicodeError): raise StudioError("Send a valid JSON object.", 400) from None
        if not isinstance(payload, dict): raise StudioError("Send a JSON object.", 400)
        if action=='connections':
            current=self.session(request,False)
            services=[{'id':'openai','name':'OpenAI','purpose':'Song discovery and review of cloud measurements',
                'configured':self.store.configured(),'unlocked':bool(current),'label':'OpenAI project key',
                'fingerprint':hashlib.sha256(current.key.encode()).hexdigest()[:12] if current else None,
                'console_url':'https://platform.openai.com/api-keys','storage':'Passphrase-encrypted on the Pi'}]
            for provider in PROVIDERS:
                try:services.append({**self.providers.status(provider),**self.provider_checks.get(provider,{})})
                except StudioError as error:services.append({'id':provider,**PROVIDERS[provider],'configured':False,'error':str(error)})
            return web.json_response({'services':services,'public_sources':[
                {'name':'LRCLIB','purpose':'Published lyrics and source timing candidates','credential_required':False},
                {'name':'YouTube public album audio','purpose':'Reference retrieval on the Pi','credential_required':False}],
                'rotation_available':bool(current),'session_seconds':SESSION_SECONDS})
        # A random job ID grants read-only access to that job, not use of the API key.
        # Audio jobs remain visible after the four-hour credential session expires.
        if action == "agent-status":
            return web.json_response(self.agent_jobs.status(payload.get("job_id")))
        if action == "cloud-status":
            return web.json_response(self.cloud_jobs.status(payload.get("job_id")))
        if action == "research-log":
            return web.json_response(self.cloud_jobs.audit(payload.get("job_id")))
        # Local analysis uses no saved key or paid API. Keep the same trusted
        # connection/origin checks, without requiring a credential unlock.
        if action == "local-options": return web.json_response({'available':False, 'scope':'Local model analysis has been retired.'})
        if action == "local-status": return web.json_response(self.local_jobs.status(payload.get("job_id")))
        if action in ("local-start", "local-resume"):
            raise StudioError('Local model analysis has been retired. Use Research song.', 410)
        if action == "local-cancel": return web.json_response(await self.local_jobs.cancel(payload.get("job_id")))
        if action == "lock":
            token = request.cookies.get(COOKIE, "")
            self.sessions.pop(hashlib.sha256(token.encode()).hexdigest(), None)
            self.purge()
            response = web.json_response(self.status(request))
            response.del_cookie(COOKIE, path="/api/openai", secure=request.secure, httponly=True, samesite="Strict")
            return response
        if action in ("save", "unlock", "remove"):
            if self.credentials_lock.locked(): raise StudioError("Another credential change is in progress.", 409)
            async with self.credentials_lock:
                if action == "remove":
                    self.session(request)
                    if payload.get("confirm") is not True: raise StudioError("Confirm removal of the saved key.", 400)
                    await asyncio.to_thread(self.store.remove)
                    self.sessions.clear()
                    response = web.json_response(self.status(request))
                    response.del_cookie(COOKIE, path="/api/openai", secure=request.secure, httponly=True, samesite="Strict")
                    return response
                self.auth_limit()
                phrase = passphrase(payload.get("passphrase"))
                configured = self.store.configured()
                if action == "unlock":
                    if not configured: raise StudioError("No API key has been saved.", 409)
                    key = await asyncio.to_thread(self.store.unlock, phrase)
                else:
                    key = api_key(payload.get("api_key"))
                    if configured:
                        self.session(request)
                        # Replacement requires the current passphrase as well as
                        # the session; it cannot silently change the owner secret.
                        await asyncio.to_thread(self.store.unlock, phrase)
                    elif not local_connection(request):
                        raise StudioError("First-time setup requires a local browser or SSH tunnel to the Pi.", 403)
                    if payload.get("billing_acknowledged") is not True:
                        raise StudioError("Acknowledge separate OpenAI API billing before saving.", 400)
                    # Validate a replacement before touching the working key.
                    if configured:
                        await openai_request(key,'GET','/models/'+MODEL)
                        self.session(request)
                    await asyncio.to_thread(self.store.save, key, phrase)
                    self.sessions.clear()
                return self.grant(request, key)
        session = self.session(request)
        if action.startswith('repair-'):
            owner = hashlib.sha256(request.cookies[COOKIE].encode()).hexdigest()
            return web.json_response(await self.repair.command(action, payload, owner, session.key, self.lookup_limit))
        if action in ('stems-start', 'stems-retry', 'stems-cancel'):
            jobs = request.app[STEM_JOBS]
            result = (await jobs.cancel(payload.get('song_id')) if action == 'stems-cancel' else
                      await jobs.start(payload.get('song_id'), retry=action == 'stems-retry'))
            return web.json_response(result)
        if action in ('connection-test','connection-save','connection-remove'):
            provider=payload.get('provider')
            if provider not in PROVIDERS:raise StudioError('Unknown cloud service.',400)
            if self.credentials_lock.locked():raise StudioError('Another credential change is in progress.',409)
            async with self.credentials_lock:
                if action=='connection-test':
                    result=await check_key(provider,self.providers.load(provider)['key'])
                    self.provider_checks[provider]=result
                    return web.json_response(result)
                self.auth_limit()
                await asyncio.to_thread(self.store.unlock,passphrase(payload.get('passphrase')))
                if any(not task.done() for task in self.cloud_jobs.tasks.values()):
                    raise StudioError('Wait for the current research job to finish before changing cloud keys.',409)
                if action=='connection-remove':
                    if payload.get('confirm') is not True:raise StudioError('Confirm removal of this connection.',400)
                    await asyncio.to_thread(self.providers.remove,provider)
                    self.provider_checks.pop(provider,None);self.research_connections.clear()
                    return web.json_response({'message':'Connection removed from this Pi. Revoke the old key separately at the provider.'})
                key=validate_key(provider,payload.get('api_key'))
                result=await check_key(provider,key)
                self.session(request) # A lock or expiry during the check cancels replacement.
                saved=await asyncio.to_thread(self.providers.save,provider,key,payload.get('label'))
                self.provider_checks[provider]=result;self.research_connections.clear()
                return web.json_response({'service':{**saved,**result},'message':'New key checked and saved encrypted. The Pi uses it for the next job. You can now revoke the old key at the provider.'})
        if action == 'research-ready': return web.json_response(await self.research_ready(session))
        if action == 'research-start':
            ready = await self.research_ready(session, force=True)
            if not ready['available']: raise StudioError(ready['message'], 503)
            return web.json_response(await self.cloud_jobs.start(session.key, {**payload, 'mode':'research'}))
        if action == "cloud-start":
            return web.json_response(await self.cloud_jobs.start(session.key, payload))
        if action == "agent-start":
            return web.json_response(await self.agent_jobs.start(session.key, payload))
        if action == "agent-resume":
            return web.json_response(await self.agent_jobs.resume(session.key, payload.get("job_id")))
        if action == "agent-cancel":
            return web.json_response(await self.agent_jobs.cancel(session.key, payload.get("job_id")))
        if self.lookup_lock.locked(): raise StudioError("An OpenAI request is already running. Wait for it to finish.", 409)
        async with self.lookup_lock:
            if action == "test":
                model = selected_model(payload.get("model", MODEL))
                now = time.monotonic()
                if now - self.last_test < 3: raise StudioError("Wait a few seconds before testing again.", 429)
                self.last_test = now
                await openai_request(session.key, "GET", "/models/" + model)
                self.session(request)
                return web.json_response({"ok": True, "model": model, "message": f"Key accepted and {MODELS[model]} accessible. A song lookup separately checks billing and web-search access."})
            if action == "lookup":
                from .song_map import research_input
                query = {**research_input(payload), **lookup_options(payload), "debug": payload.get("debug", False)}
                self.lookup_limit()
                try:
                    result = await lookup_song(session.key, query)
                except LookupFailure as error:
                    # Lock/expiry during a request suppresses its diagnostics too.
                    self.session(request)
                    return web.json_response({"error": str(error), "debug": error.trace}, status=error.status)
                self.session(request)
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


def register_ai(app, config, songs):
    manager = AISettings(config, songs)
    app[SETTINGS] = manager
    app[STEM_JOBS] = songs.stems
    app.router.add_get("/api/openai/{action:status|options}", handle_ai)
    app.router.add_post("/api/openai/{action:save|unlock|lock|remove|test|lookup|agent-start|agent-status|agent-resume|agent-cancel|local-options|local-start|local-status|local-resume|local-cancel|cloud-start|cloud-status|research-ready|research-start|research-log|connections|connection-test|connection-save|connection-remove|stems-start|stems-retry|stems-cancel|repair-start|repair-status|repair-cancel|repair-apply}", handle_ai)

    async def lifetime(app):
        async def sweep():
            while True:
                await asyncio.sleep(15)
                manager.purge()
        task = asyncio.create_task(sweep())
        # Retired local neural analysis must never restart in the background.
        try: yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError): await task
            manager.sessions.clear()
            await manager.agent_jobs.close()
            await manager.local_jobs.close()
            await manager.cloud_jobs.close()
            await manager.repair.close()
    app.cleanup_ctx.append(lifetime)
