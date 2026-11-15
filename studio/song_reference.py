"""Bounded public album-reference retrieval; never accepts arbitrary fetch URLs."""
import asyncio
import contextlib
import hashlib
import json
import math
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlsplit

import aiohttp

from .storage import StudioError, atomic_json

MAX_BYTES = 30 * 1024 * 1024
DOWNLOADER = Path(__file__).parent / "vendor" / "yt-dlp"

def canonical_audio_url(value):
    if not isinstance(value,str) or len(value)>2048 or any(ord(c)<32 for c in value):
        raise StudioError('Enter a public YouTube or YouTube Music audio reference URL.',400)
    value=value.strip()
    if not value:return ''
    try:
        parsed=urlsplit(value)
        if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port:
            raise ValueError()
        if parsed.hostname in ('youtube.com','www.youtube.com','music.youtube.com','m.youtube.com') and parsed.path=='/watch':
            ids=parse_qs(parsed.query).get('v',[])
            if len(ids)!=1:raise ValueError()
            video=ids[0]
        elif parsed.hostname=='youtu.be':video=parsed.path.removeprefix('/')
        else:raise ValueError()
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}',video):raise ValueError()
    except ValueError:
        raise StudioError('Use an HTTPS YouTube or YouTube Music link to one public video, not a playlist or another website.',400) from None
    return 'https://www.youtube.com/watch?v='+video


def explicit_identity(metadata,query):
    """Pin a user-chosen video without inventing missing album metadata."""
    title,artist=query['title'],query['artist']
    actual=metadata.get('track');performer=metadata.get('artist')
    video_title=metadata.get('title') or ''
    # Music videos often omit track/artist/album fields. In that case require
    # both requested identities in the published video title; never guess an album.
    words=lambda text:' '.join(re.findall(r'\w+',text.casefold()))
    contains=lambda phrase,text:' '+words(phrase)+' ' in ' '+words(text)+' '
    matched=(contains(title,actual) and norm(artist)==norm(performer)) if actual and performer else (
        contains(title,video_title) and contains(artist,video_title))
    if not matched:raise StudioError('The supplied video title/artist does not match the requested song. No alternative audio was selected.',422)
    return {'url':query['audio_reference_url'],'title':actual or title,'artist':performer or artist,
        'album':metadata.get('album') or '', 'channel_id':metadata.get('channel_id'),
        'video_title':video_title,'selection':'user_url',
        'identity_basis':'provider_music_metadata' if actual and performer else 'video_title_and_requested_song'}


async def retrieve_explicit(query,folder):
    url=canonical_audio_url(query['audio_reference_url']);folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    cached=folder/'reference-manifest.json';audio=folder/'reference.webm'
    if cached.exists() and audio.exists():
        manifest=json.loads(cached.read_text())
        if (manifest.get('url')==url and manifest.get('selection')=='user_url'
            and norm(manifest.get('requested_title',''))==norm(query['title'])
            and norm(manifest.get('requested_artist',''))==norm(query['artist'])
            and hashlib.sha256(audio.read_bytes()).hexdigest()==manifest.get('audio_sha256')):
            return audio,manifest
    if not DOWNLOADER.is_file():raise StudioError('The Pi reference downloader is not installed.',503)
    common=[sys.executable,str(DOWNLOADER),'--ignore-config','--no-playlist','--no-plugin-dirs','--socket-timeout','15','--retries','0','--no-progress']
    metadata=json.loads(await command([*common,'--skip-download','--dump-single-json',url],timeout=30))
    if metadata.get('id')!=parse_qs(urlsplit(url).query)['v'][0] or metadata.get('availability')!='public' or metadata.get('is_live'):
        raise StudioError('The supplied reference is not an accessible public recording. No alternative audio was selected.',422)
    if not metadata.get('channel_id'):raise StudioError('The supplied reference has no identifiable provider channel.',422)
    spec=explicit_identity(metadata,{**query,'audio_reference_url':url})
    audio,manifest=await download_reference(spec,metadata,folder,common)
    manifest.update(requested_title=query['title'],requested_artist=query['artist'])
    atomic_json(cached,manifest)
    return audio,manifest


def youtube_reference(spec, *, resolve_channel=False):
    if not isinstance(spec, dict): raise StudioError("Invalid reference request.", 422)
    parsed = urlsplit(spec.get("url", ""))
    video = parse_qs(parsed.query).get("v", [""])[0]
    if parsed.scheme != "https" or parsed.netloc not in ("www.youtube.com", "youtube.com") or parsed.path != "/watch" or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
        raise StudioError("Automatic reference retrieval requires a public YouTube watch URL.", 422)
    for field in ("title", "artist", "album", "channel_id"):
        if field == 'channel_id' and resolve_channel and not spec.get(field): continue
        if not isinstance(spec.get(field), str) or not 1 <= len(spec[field]) <= 240:
            raise StudioError("The agent must identify the title, artist, album and official channel before requesting audio.", 422)
    return video, "https://www.youtube.com/watch?v=" + video


async def command(args, *, timeout=90, limit=2 * 1024 * 1024):
    process = await asyncio.create_subprocess_exec(*map(str, args), stdout=asyncio.subprocess.PIPE,
                                                   stderr=asyncio.subprocess.DEVNULL)
    async def read():
        output = bytearray()
        while chunk := await process.stdout.read(65536):
            output.extend(chunk)
            if len(output) > limit: raise StudioError("Reference metadata exceeded the size limit.", 422)
        if await process.wait() != 0:
            raise StudioError("The Pi could not retrieve this public reference. No login or access-control bypass was attempted.", 422)
        return bytes(output)
    try: return await asyncio.wait_for(read(), timeout)
    finally:
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError): process.kill()
            await process.wait()


def norm(value):
    return re.sub(r"[^\w]+", "", value.casefold())


async def retrieve(spec, folder, *, resolve_channel=False):
    video, url = youtube_reference(spec, resolve_channel=resolve_channel)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cached = folder / "reference-manifest.json"
    if cached.exists():
        manifest = json.loads(cached.read_text(encoding="utf-8"))
        audio = folder / "reference.webm"
        if manifest.get("url") == url and audio.exists() and hashlib.sha256(audio.read_bytes()).hexdigest() == manifest.get("audio_sha256"):
            return audio, manifest
    if not DOWNLOADER.is_file(): raise StudioError("The Pi reference downloader is not installed.", 503)
    common = [sys.executable, str(DOWNLOADER), "--ignore-config", "--no-playlist", "--no-plugin-dirs",
              "--socket-timeout", "20", "--retries", "1", "--fragment-retries", "1", "--no-progress"]
    metadata = json.loads(await command([*common, "--skip-download", "--dump-single-json", url]))
    channel = spec.get('channel_id')
    if not channel and resolve_channel:
        # Only music-provider metadata may establish a channel; the title alone cannot.
        if not all(metadata.get(k) for k in ('track','artist','album','channel_id')):
            raise StudioError('The reference has no complete provider music metadata.',422)
        channel = metadata['channel_id']
    if metadata.get("id") != video or metadata.get("channel_id") != channel or metadata.get("is_live"):
        raise StudioError("Reference channel/video identity does not match the agent's evidence.", 422)
    for field, actual in (("title", metadata.get("track") or metadata.get("title")),
                          ("artist", metadata.get("artist")), ("album", metadata.get("album"))):
        if not actual or norm(actual) != norm(spec[field]):
            raise StudioError("Public reference metadata does not match the selected album recording.", 422)
    duration = metadata.get("duration")
    if type(duration) not in (int, float) or not 0 < duration <= 1800:
        raise StudioError("Reference duration exceeds the supported range.", 422)
    return await download_reference({**spec,'url':url},metadata,folder,common)


async def download_reference(spec,metadata,folder,common):
    url=spec['url'];duration=metadata.get('duration')
    if type(duration) not in (int,float) or not 0<duration<=1800:
        raise StudioError('Reference duration exceeds the supported range.',422)
    # Opus/WebM avoids a local re-encode and uploads the exact provider audio bytes.
    audio = folder / "reference.webm"
    await command([*common, "--max-filesize", str(MAX_BYTES), "--format", "bestaudio[ext=webm]",
                   "--output", str(audio), url], timeout=300)
    if not audio.exists() or not 0 < audio.stat().st_size <= MAX_BYTES:
        raise StudioError("The public audio is missing or exceeds the upload limit.", 422)
    raw = await command(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(audio)])
    decoded = float(json.loads(raw)["format"]["duration"])
    if not math.isfinite(decoded) or not 0 < decoded <= 1800 or abs(decoded - duration) > 3:
        raise StudioError("Downloaded reference duration conflicts with provider metadata.", 422)
    manifest = {"url": url, "video_id": metadata['id'], "title": spec['title'],
                "artist": spec['artist'], "album": spec['album'], "channel_id": metadata["channel_id"],
                "audio_sha256": hashlib.sha256(audio.read_bytes()).hexdigest(), "decoded_duration_seconds": decoded,
                "provider_duration_seconds": duration, "retrieved_by": "raspberry_pi", "bytes": audio.stat().st_size}
    if spec.get('selection')=='user_url':
        manifest.update({k:spec[k] for k in ('selection','identity_basis','video_title')})
    atomic_json(folder/'reference-manifest.json', manifest)
    return audio, manifest


async def upload(key, project, audio):
    if not 0 < audio.stat().st_size <= MAX_BYTES: raise StudioError("Audio upload is too large.", 422)
    with audio.open("rb") as stream:
        form = aiohttp.FormData()
        form.add_field("purpose", "user_data")
        form.add_field("expires_after[anchor]", "created_at")
        form.add_field("expires_after[seconds]", "86400")
        form.add_field("file", stream, filename="reference.webm", content_type="audio/webm")
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=180), trust_env=False) as client:
                async with client.post("https://api.openai.com/v1/files", data=form,
                        headers={"Authorization": "Bearer " + key, "OpenAI-Project": project}, allow_redirects=False) as response:
                    if response.status >= 300: raise StudioError(f"Reference upload returned HTTP {response.status}.", 502)
                    raw = await response.content.read(65537)
                    if len(raw) > 65536: raise StudioError("Unexpected audio upload response.", 502)
                    return json.loads(raw)["id"]
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError):
            raise StudioError("Reference upload was interrupted. Resume the saved job.", 503) from None
