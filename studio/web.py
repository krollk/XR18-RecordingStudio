import argparse
import asyncio
import contextlib
import ipaddress
import io
import json
import logging
import math
import os
import ssl
import signal
from pathlib import Path
import queue
import re
import tarfile
import tempfile
import threading
from urllib.parse import urlsplit, quote

from aiohttp import web, WSMsgType
from cryptography import x509
from .config import Config
from .engine import Engine
from .service import Studio
from .transfers import AudioResponse, Transfers
from .storage import StudioError, track_filename
from .edits import EditConflict
from .ai_settings import register_ai
from .showtime import Showtime, now_ms

STATIC = Path(__file__).parent / "static"
LOG = logging.getLogger(__name__)
STUDIO = web.AppKey("studio", Studio)
TRANSFERS = web.AppKey("transfers", Transfers)
SOCKETS = web.AppKey("sockets", set)
READ_LIMIT = web.AppKey("read_limit", asyncio.Semaphore)
PAIRING_ORIGINS = web.AppKey("pairing_origins", tuple)
SHOWTIME = web.AppKey("showtime", Showtime)
SHOWTIME_API = "/api/showtime/v1/"


@web.middleware
async def boundaries(request, handler):
    try:
        if request.headers.get("Authorization") and request.path != "/api/personal-mix/v1/member" and not (
            request.path.startswith(SHOWTIME_API) and request.path != SHOWTIME_API + "presets"
        ):
            raise StudioError("Member credentials are restricted to personal mixes and Showtime", 403)
        # Browser writes require same-origin JSON and a custom header, including
        # requests with a missing Origin (e.g. direct CLI calls). No CORS enabled.
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            raise StudioError("Cross-origin requests are not permitted", 403)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            audio_upload = request.path == '/api/openai/research-upload'
            content_type = 'application/octet-stream' if audio_upload else 'application/json'
            if request.content_type != content_type or request.headers.get("X-Studio-Client") != "1":
                body = 'audio bytes' if audio_upload else 'JSON'
                raise StudioError(f"Send same-origin {body} with X-Studio-Client: 1", 403)
        response = await handler(request)
    except StudioError as error:
        response = web.json_response({"error": str(error), "code": "edit_conflict" if isinstance(error, EditConflict) else "request_failed"}, status=error.status)
    except (json.JSONDecodeError, TypeError, KeyError, ValueError) as error:
        response = web.json_response({"error": str(error)}, status=400)
    except OSError as error:
        response = web.json_response({"error": str(error)}, status=503)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'"
    if request.path.startswith("/api/") or request.path in ("/", "/static/ui/index.html"):
        response.headers["Cache-Control"] = "no-store"
    return response


async def status(request):
    return web.json_response(request.app[STUDIO].snapshot(display=True))


async def timing_review_audio(request):
    repair = request.app[STUDIO].songs.timing_repair
    identifier = request.match_info['identifier']
    clip = request.match_info['clip']

    def resolve():
        repair.read(identifier)
        if len(clip) != 64 or any(c not in '0123456789abcdef' for c in clip):
            raise StudioError('Invalid recording excerpt.', 404)
        path = repair.path(identifier) / ('review-' + clip + '.wav')
        if not path.is_file() or path.is_symlink():
            raise StudioError('Listen to this change to prepare its excerpt.', 404)
        return path

    async with request.app[READ_LIMIT]:
        path = await asyncio.to_thread(resolve)
    return AudioResponse(request.app[TRANSFERS], path, headers={'Content-Type': 'audio/wav'})


async def reference_gap_audio(request):
    from .timing_repair import excerpt
    studio = request.app[STUDIO]
    songs = studio.songs

    def require_encoder():
        if studio.capture_protected:
            raise StudioError('Wait until recording finishes before generating an excerpt.', 409)

    require_encoder()
    async with request.app[READ_LIMIT]:
        require_encoder()
        song = await asyncio.to_thread(songs.saved_song, request.match_info['song_id'])
        store = songs.reference.store
        folder, manifest = await asyncio.to_thread(store.asset, song)
        if manifest['audio_sha256'] != request.match_info['sha']:
            raise StudioError('The reference recording changed. Preview the gap again.', 409)
        start, end = float(request.query['start']), float(request.query['end'])
        end = min(end, manifest['decoded_duration_seconds'])
        if not (0 <= start < end and end - start <= 30):
            raise StudioError('Choose up to 30 seconds inside the recording.', 422)
        require_encoder()
        with tempfile.TemporaryDirectory() as directory:
            clip = Path(directory) / 'boundary.wav'
            await excerpt(store.storage.safe(folder / 'reference.webm'), clip, start, end)
            return web.Response(body=await asyncio.to_thread(clip.read_bytes), content_type='audio/wav')


def pairing_origin(authority):
    try:
        url = urlsplit(f"https://{authority}")
        host, port = url.hostname, url.port
        if not host or url.username is not None or url.path or url.query or url.fragment:
            return None
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if host == "localhost" or host.endswith(".localhost") or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", host):
                return None
        else:
            if address.is_loopback or address.is_unspecified or address.is_multicast or "%" in host:
                return None
            host = f"[{address}]" if address.version == 6 else str(address)
        if port == 0:
            return None
        return f"https://{host}" + (f":{port}" if port not in (None, 443) else "")
    except ValueError:
        return None


def certificate_pairing_origins(config):
    if not (config.tls_cert and config.tls_key):
        return ()
    try:
        leaf = x509.load_pem_x509_certificates(Path(config.tls_cert).read_bytes())[0]
        names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return ()
    addresses = [f"[{ip}]" if ip.version == 6 else str(ip) for ip in names.get_values_for_type(x509.IPAddress)]
    hosts = addresses + names.get_values_for_type(x509.DNSName)
    return tuple(origin for host in hosts if (origin := pairing_origin(f"{host}:{config.tls_port}")))


async def personal_mix(request):
    manager = request.app[STUDIO].personal_mixes
    action = request.match_info["action"]
    if action == "capabilities" and request.method == "GET":
        return web.json_response(manager.capabilities())
    payload = await request.json()
    if not isinstance(payload, dict): raise StudioError("Send a JSON object", 400)
    if action == "manage":
        result = await manager.manage(payload)
        if payload.get("action") == "pair-code":
            current = pairing_origin(request.host) if request.secure else None
            origins = list(dict.fromkeys(filter(None, (current, *request.app[PAIRING_ORIGINS]))))[:3]
            result = {**result, "studio_id": manager.capabilities()["studio_id"], "origins": origins}
    elif action == "pair":
        result = await manager.pair(payload, request.remote or "unknown")
    elif action == "member":
        auth = request.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        key = manager.pairing(token)["profile"]
        result = await manager.member(key, payload, credential=token)
    else:
        raise StudioError("Unknown personal mix endpoint", 404)
    return web.json_response(result)


async def showtime_request(request):
    received = now_ms()
    showtime = request.app[SHOWTIME]
    action = request.match_info['action']
    if action == 'presets':
        if request.method == 'POST':
            payload = await request.json()
            return web.json_response(showtime.save_settings(payload.get('mode'), payload.get('options')))
        return web.json_response({mode: showtime.settings(mode) for mode in ('band', 'reference')})
    auth = request.headers.get('Authorization', '')
    token = auth[7:] if auth.startswith('Bearer ') else ''
    pairing = await showtime.studio.personal_mixes.checked_pairing(token)
    if action == 'events':
        return await showtime.events(request, token)
    if action == 'state':
        return web.json_response({**showtime.snapshot(), 'controller': pairing.get('showtime_control') is True})
    if action == 'clock':
        return web.json_response({'instance': showtime.instance, 'received_ms': received, 'sent_ms': now_ms()})
    if action == 'chart':
        return web.json_response(await showtime.running_chart(request.match_info['run_id']))
    if action == 'catalog' and 'song_id' in request.match_info:
        return web.json_response(await asyncio.to_thread(showtime.catalog_chart, request.match_info['song_id']))
    if action in ('catalog', 'pack', 'asset'):
        from .practice_opus import FORMAT as OPUS_FORMAT
        audio_format = OPUS_FORMAT if request.query.get('practice_audio') == OPUS_FORMAT else None
        if action == 'catalog':
            return web.json_response(await asyncio.to_thread(showtime.catalogue, audio_format))
        manifest, paths = await showtime.pack(request.match_info['song_id'], audio_format, asset_request=action == 'asset')
        if action == 'pack':
            return web.json_response(manifest)
        sha = request.match_info['sha']
        if sha not in paths:
            raise StudioError('This practice asset has changed. Refresh the song pack.', 409)
        return AudioResponse(request.app[TRANSFERS], paths[sha], headers={'Content-Type': manifest['assets'][sha]['type']})
    if action == 'command':
        payload = await request.json()
        if not isinstance(payload, dict):
            raise StudioError('Send a Showtime command object.', 400)
        worker = asyncio.create_task(showtime.control(payload, token))
        try:
            return web.json_response(await asyncio.shield(worker))
        except asyncio.CancelledError:
            await worker
            raise
    raise StudioError('Unknown Showtime resource.', 404)


async def sessions(request):
    async with request.app[READ_LIMIT]:
        result = await asyncio.to_thread(request.app[STUDIO].storage.sessions)
    return web.json_response({"sessions": result})


async def takes(request):
    async with request.app[READ_LIMIT]:
        result = await asyncio.to_thread(request.app[STUDIO].storage.takes, request.match_info["session"])
    return web.json_response({"takes": result})


async def take(request):
    return web.json_response(request.app[STUDIO].take_detail(**dict(request.match_info)))


async def command(request):
    if request.match_info['command'] == 'songs':
        request = request.clone(client_max_size=8*1024*1024)
    payload = await request.json()
    if not isinstance(payload, dict):
        raise StudioError("Request body must be an object", 400)
    result = await request.app[STUDIO].command(request.match_info["command"], payload)
    return web.json_response(result)


async def websocket(request):
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=65536)
    await ws.prepare(request)
    request.app[SOCKETS].add(ws)
    fast_meters=request.query.get("room_meters")=="1"
    fast_songs=request.query.get("song_clock")=="1"
    compact_status=request.query.get("compact_status")=="1"
    async def updates():
        next_status=0
        last_appliance=None
        last_meters=None
        last_song=None
        clock=asyncio.get_running_loop().time
        while not ws.closed:
            # One bounded sender samples current state; it never queues old meter
            # frames behind a slow browser or waits for a fader's console readback.
            try:
                async with asyncio.timeout(2):
                    if clock()>=next_status:
                        snapshot = request.app[STUDIO].snapshot(display=True)
                        if compact_status:
                            appliance = json.dumps(snapshot['appliance'], sort_keys=True)
                            if appliance == last_appliance:
                                snapshot.pop('appliance')
                                snapshot['status_partial'] = True
                            else:
                                last_appliance = appliance
                        await ws.send_json(snapshot)
                        next_status=clock()+.2
                    if fast_songs:
                        frame=request.app[STUDIO].song_clock_frame()
                        key=(frame["run_id"],frame.get("sequence"))
                        if key!=last_song:
                            await ws.send_json(frame)
                            last_song=key
                    meters=request.app[STUDIO].room.meter_frame() if fast_meters else None
                    if meters:
                        key=(meters["identity"],meters["epoch"],meters["sequence"],meters["fresh"])
                        if key!=last_meters:
                            await ws.send_json(meters)
                            last_meters=key
            except (TimeoutError,ConnectionError):
                await ws.close()
                return
            await asyncio.sleep(.02 if fast_meters or fast_songs else .2)
    task = asyncio.create_task(updates())
    pending=set()
    async def execute(msg):
        request_id=None
        try:
            message=msg.json()
            if not isinstance(message,dict): raise StudioError("Invalid live command",400)
            if fast_songs and message.get("type")=="song-clock-ping":
                stamp=message.get("client_ms")
                if type(stamp) not in (int,float) or not math.isfinite(stamp) or stamp<0:
                    raise StudioError("Invalid display clock sample",400)
                await ws.send_json({"type":"song-clock-sync","client_ms":stamp,"server_ms":asyncio.get_running_loop().time()*1000})
                return
            request_id=message.get("id")
            if not isinstance(request_id,str) or not 1<=len(request_id)<=64:
                request_id=None;raise StudioError("Invalid command id",400)
            if message.get("client")!="xr18-studio" or message.get("command") not in ("loop","seek","mix-update","room"):
                raise StudioError("Unsupported live command",400)
            payload=message.get("payload",{})
            if not isinstance(payload,dict): raise StudioError("Command payload must be an object",400)
            result=await request.app[STUDIO].command(message["command"],payload)
            reply={"type":"command-result","id":request_id,"result":result}
        except (StudioError,OSError,ValueError,KeyError,TypeError) as error:
            reply={"type":"command-result","id":request_id,"error":str(error),"code":"edit_conflict" if isinstance(error,EditConflict) else "request_failed"}
        if not ws.closed:
            with contextlib.suppress(ConnectionError): await ws.send_json(reply)
    try:
        async for msg in ws:
            if msg.type == WSMsgType.ERROR:
                break
            if msg.type == WSMsgType.TEXT:
                if len(pending)>=32:
                    await ws.close(code=1008,message=b"Too many pending controls");break
                operation=asyncio.create_task(execute(msg))
                pending.add(operation)
                operation.add_done_callback(pending.discard)
    finally:
        request.app[SOCKETS].discard(ws)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, ConnectionError):
            await task
        if pending: await asyncio.gather(*pending,return_exceptions=True)
    return ws


async def download(request):
    studio, transfers = request.app[STUDIO], request.app[TRANSFERS]
    session, take = request.match_info["session"], request.match_info["take"]
    filename = request.match_info["filename"]

    def resolve():
        manifest = studio.storage.manifest(session, take)
        directory = studio.storage.generation(session, take, manifest)
        if filename in ("mix.wav", "preview.mp3"):
            path = studio.preview_path(session, take, filename)
        elif filename in [track_filename(c) for c in manifest["channels"]]:
            path = studio.storage.safe(directory / filename)
        else:
            raise StudioError("Unknown audio file", 404)
        return directory, path

    directory, path = await transfers.pin(resolve)
    response = AudioResponse(transfers, path, directory=directory)
    if request.query.get("download") == "1":
        response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


async def room_export_download(request):
    studio, transfers = request.app[STUDIO], request.app[TRANSFERS]
    fields = tuple(request.match_info[key] for key in ('session', 'take', 'generation', 'identifier', 'filename'))
    attachment = request.query.get('download') == '1'

    def resolve():
        path, metadata = studio.room_exports.download(*fields)
        headers = {}
        if attachment:
            name = f"{metadata['session']} - {metadata['take']} - {metadata['section']['name']} - Main LR{path.suffix}"
            headers['Content-Disposition'] = "attachment; filename*=UTF-8''" + quote(name, safe='')
        return path.parent.parent.parent, path, headers

    directory, path, headers = await transfers.pin(resolve)
    return AudioResponse(transfers, path, directory=directory, headers=headers)


async def archive(request):
    studio, transfers = request.app[STUDIO], request.app[TRANSFERS]
    session, take = request.match_info["session"], request.match_info["take"]

    def resolve():
        manifest = studio.storage.manifest(session, take)
        directory = studio.storage.generation(session, take, manifest)
        return directory, manifest, studio.mix(session, take)

    async with transfers.archives:
        directory, manifest, mix = await transfers.pin(resolve)
        try:
            return await stream_archive(request, directory, take, manifest, mix)
        finally:
            studio.storage.unpin(directory, defer_cleanup=True)


async def stream_archive(request, directory, take, manifest, mix):
    chunks = queue.Queue(maxsize=1)
    cancelled = threading.Event()
    errors = []
    def put(value):
        while not cancelled.is_set():
            try:
                chunks.put(value, timeout=0.2)
                return
            except queue.Full:
                pass
        raise InterruptedError("Download cancelled")
    class Sink:
        def write(self, data):
            put(data)
            return len(data)
    def produce():
        try:
            with tarfile.open(fileobj=Sink(), mode="w|") as tar:
                for name, data in (("take.json", manifest), ("mix.json", mix)):
                    raw = json.dumps(data, indent=2).encode()
                    info = tarfile.TarInfo(f"{take}/{name}")
                    info.size = len(raw)
                    tar.addfile(info, io.BytesIO(raw))
                for c in manifest["channels"]:
                    filename = track_filename(c)
                    tar.add(directory / filename, arcname=f"{take}/{filename}", recursive=False)
        except InterruptedError:
            pass
        except Exception as error:
            errors.append(error)
        finally:
            with contextlib.suppress(InterruptedError):
                put(None)
    worker = threading.Thread(target=produce, daemon=True)
    response = web.StreamResponse(headers={"Content-Type": "application/x-tar", "Content-Disposition": f'attachment; filename="{take}.tar"'})
    try:
        await response.prepare(request)
        if request.method == "HEAD":
            return response
        worker.start()
        while True:
            data = await asyncio.to_thread(chunks.get)
            if data is None:
                break
            await request.app[TRANSFERS].pace(len(data))
            async with asyncio.timeout(30):
                await response.write(data)
        if errors:
            raise errors[0]
        await response.write_eof()
        return response
    finally:
        cancelled.set()
        if worker.ident:
            # Cancelling to_thread(chunks.get) does not stop the blocked reader.
            with contextlib.suppress(queue.Full):
                chunks.put_nowait(None)
            await asyncio.to_thread(worker.join)


def create_app(config, engine=None):
    app = web.Application(middlewares=[boundaries], client_max_size=1024*1024)
    studio = Studio(config, engine or Engine(config.socket))
    showtime = Showtime(studio)
    app[SHOWTIME] = showtime
    app[STUDIO] = studio
    app[TRANSFERS] = Transfers(studio)
    app[PAIRING_ORIGINS] = certificate_pairing_origins(config)
    app[SOCKETS] = set()
    app[READ_LIMIT] = asyncio.Semaphore(2)
    register_ai(app, config, studio.songs.stems, songs=studio.songs)
    async def close_browsers(app):
        showtime.closing = True
        await asyncio.gather(*(ws.close(code=1001, message=b"Studio restarting") for ws in tuple(app[SOCKETS])))
    app.on_shutdown.append(close_browsers)
    app.router.add_get("/api/status", status)
    app.router.add_get('/api/timing-review-audio/{identifier}/{clip}', timing_review_audio)
    app.router.add_get('/api/reference-gap-audio/{song_id}/{sha}', reference_gap_audio)
    app.router.add_get("/api/personal-mix/v1/{action:capabilities}", personal_mix)
    app.router.add_post("/api/personal-mix/v1/{action:manage|pair|member}", personal_mix)
    app.router.add_get(SHOWTIME_API + "{action:state|clock|events|catalog|presets}", showtime_request)
    app.router.add_get(SHOWTIME_API + "{action:catalog}/{song_id}/chart", showtime_request)
    app.router.add_get(SHOWTIME_API + "{action:chart}/{run_id}", showtime_request)
    app.router.add_get(SHOWTIME_API + "{action:pack}/{song_id}", showtime_request)
    app.router.add_get(SHOWTIME_API + "{action:asset}/{song_id}/{sha}", showtime_request)
    app.router.add_post(SHOWTIME_API + "{action:command|presets}", showtime_request)
    app.router.add_get("/api/sessions", sessions)
    app.router.add_get("/api/sessions/{session}/takes", takes)
    app.router.add_get("/api/takes/{session}/{take}", take)
    app.router.add_get("/api/files/{session}/{take}/{filename}", download)
    app.router.add_get("/api/archive/{session}/{take}", archive)
    app.router.add_get('/api/room-exports/{session}/{take}/{generation}/{identifier}/{filename}',room_export_download)
    app.router.add_post("/api/{command}", command)
    app.router.add_get("/ws", websocket)
    async def index(request):
        return web.FileResponse(STATIC / "ui" / "index.html" if (STATIC / "ui" / "index.html").exists() else STATIC / "index.html")
    app.router.add_get("/", index)
    app.router.add_static("/static", STATIC)
    async def lifetime(app):
        lock = None
        if os.name == "posix":
            import fcntl
            lock = open(config.socket + ".web.lock", "w")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                lock.close()
                raise RuntimeError("Another web service owns the audio engine") from None
        publisher = None
        try:
            await studio.startup()
            publisher = asyncio.create_task(showtime.publish())
            yield
        finally:
            if publisher:
                publisher.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await publisher
            await studio.close()
            if lock:
                lock.close()
    app.cleanup_ctx.append(lifetime)
    return app


async def start_web_sites(runner, config):
    sites = [web.TCPSite(runner, config.host, config.port)]
    if config.tls_cert and config.tls_key:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(config.tls_cert, config.tls_key)
        sites.append(web.TCPSite(runner, config.host, config.tls_port, ssl_context=tls))
    for site in sites: await site.start()
    return sites


async def serve(config):
    # Both listeners share one runner, one application and one engine owner.
    runner = web.AppRunner(create_app(config))
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(signum, stopped.set)
    try:
        await runner.setup()
        await start_web_sites(runner, config)
        await stopped.wait()
    finally:
        await runner.cleanup()


def main():
    parser = argparse.ArgumentParser(description="XR18 Studio web controller")
    parser.add_argument("--config", default="config.local.toml")
    args = parser.parse_args()
    config = Config.load(args.config)
    logging.basicConfig(level=logging.INFO)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve(config))


if __name__ == "__main__":
    main()

