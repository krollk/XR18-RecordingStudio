"""Serve disposable copies of song metadata with the installed Pi timing code."""
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from urllib.request import urlopen

from aiohttp import web

release = Path('/opt/xr18-studio/current').resolve(strict=True)
sys.path.insert(0, str(release))
from studio.config import Config
from studio.edits import Document
from studio.songs import Songs
from studio.storage import Storage, StudioError


def require_idle():
    with urlopen('http://127.0.0.1:8080/api/status', timeout=5) as response:
        s = json.load(response)
    if s['state'] != 'idle' or s['armed'] or s['active'] or not s['engine_online']:
        raise StudioError('The appliance must be idle for this check.')
    if Path('/opt/xr18-studio/current').resolve() != release:
        raise StudioError('The installed release changed during this check.')


def make_app(config, scratch, state):
    storage = Storage(config)
    studio = SimpleNamespace(config=config, storage=storage, state='idle', lock=asyncio.Lock(),
                             _require_idle=require_idle)
    songs = Songs(studio)
    prod_paths = (songs.document.path, songs.document.journal)
    baseline = tuple(path.read_bytes() if path.exists() else None for path in prod_paths)
    def live_unchanged():
        return all((hashlib.sha256(p.read_bytes()).digest() if p.exists() else None) ==
                   (hashlib.sha256(value).digest() if value is not None else None)
                   for p, value in zip(prod_paths, baseline))
    songs.timing_repair.root = state / 'timing-repairs'
    store = songs.reference.store
    def retained(song):
        folder, _ = store.asset(song)
        if not (folder/'reference.webm').is_file():
            raise StudioError('A retained reference is required for this fixture.')
        return folder
    store.retain = retained  # read existing audio; never restore/copy into the production reference store

    async def reset(_):
        require_idle()
        assert live_unchanged(), 'Production metadata changed during measurement'
        # A new directory per sample keeps history length and files equal without touching originals.
        folder = Path(tempfile.mkdtemp(dir=scratch))
        for p, content in zip(prod_paths, baseline):
            if content is not None:
                (folder/p.name).write_bytes(content)
        songs.document = Document(folder/prod_paths[0].name, {'version': 1, 'songs': []},
                                  storage.safe, max_bytes=4*1024*1024)
        song = next(s for s in songs.read()['songs'] if s['title']=='Whiskey In The Jar')
        section_index = next(i for i,s in enumerate(song['arrangement']['sections']) if s['name']=='Verse 1')
        return web.json_response({'song_id':song['id'], 'section_index':section_index, 'release':release.name,
            'copy_bytes':[len(v) if v is not None else 0 for v in baseline]})

    allowed = {'read', 'reference-status', 'reference-summary', 'reference-summaries', 'session',
               'timing-repair-timeline-open', 'timing-repair-timeline', 'timing-repair-timeline-apply'}
    async def command(request):
        payload = await request.json()
        if payload.get('action') not in allowed: raise web.HTTPForbidden()
        start = time.perf_counter()
        try:
            result = await songs.command(payload)
            response = web.json_response(result)
            response.headers['X-Fixture-Server-Ms'] = str((time.perf_counter()-start)*1000)
            return response
        except StudioError as error:
            return web.json_response({'error':str(error)}, status=error.status)

    async def audio(request):
        clip = request.match_info['clip']
        if len(clip)!=64 or any(c not in '0123456789abcdef' for c in clip): raise web.HTTPNotFound()
        return web.FileResponse(songs.timing_repair.path(request.match_info['job'])/('review-'+clip+'.wav'))

    async def info(_):
        return web.json_response({'production_metadata_unchanged':live_unchanged()})

    app=web.Application(client_max_size=2*1024*1024)
    app.router.add_post('/reset',reset)
    app.router.add_post('/api/songs',command)
    app.router.add_get('/api/timing-review-audio/{job}/{clip}',audio)
    app.router.add_get('/fixture',info)
    return app


if __name__ == '__main__':
    config=Config.load('/etc/xr18-studio.toml')
    require_idle()
    with tempfile.TemporaryDirectory(prefix='.xrsm19-',dir=config.drive) as scratch, \
         tempfile.TemporaryDirectory(prefix='.xrsm19-',dir=config.routing_backup.parent) as state:
        web.run_app(make_app(config,scratch,Path(state)),host='127.0.0.1',port=5219)
