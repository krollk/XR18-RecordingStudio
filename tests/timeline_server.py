"""Disposable local integration API. Never uses a Pi, a provider or real songs."""
import copy
import math
import sys
import tempfile
import wave
from array import array
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if sys.platform == 'win32':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'.venv/Lib/site-packages'))
from aiohttp import web
from test_timing_timeline import ready
from studio.storage import StudioError, atomic_json
from studio import timing_repair


async def make_app(root):
    repair, job, document = ready(root)
    # The saved chart has three editable markers. The result should replace it
    # with just its mapped candidate when the listener chooses to preview.
    job['song']['arrangement']['sections'][1]['chords'] = [
        {'chord': symbol, 'bar': bar, 'beat': beat, 'duration_beats': length, 'timing_basis': 'estimated'}
        for symbol, bar, beat, length in [('A', 1, 1, 2), ('Dm', 1, 3, 2), ('A', 2, 1, 4)]]
    for line, onset in zip(job['song']['arrangement']['sections'][1]['lyrics'], (3.5, 5)):
        line['start_seconds'] = onset
    job['song']['arrangement']['sections'][1]['lyrics'][2]['text'] = (
        'This full lyric line is too long to fit on its marker card and still needs a place in the song.')
    job['song']['arrangement']['sections'][0]['chords'] = [
        {'chord': 'G', 'bar': 1, 'beat': 1, 'duration_beats': 3, 'timing_basis': 'transcription'},
        {'chord': 'F', 'bar': None, 'beat': None, 'duration_beats': 1, 'timing_basis': 'estimated'},
        {'chord': 'C', 'bar': 2, 'beat': 1, 'duration_beats': 4, 'timing_basis': 'transcription'},
        {'chord': 'E5', 'bar': 6, 'beat': 1, 'duration_beats': 1, 'timing_basis': 'estimated'}]
    destination = {**copy.deepcopy(job['song']), 'id': 'clipboard-destination', 'title': 'Clipboard destination'}
    destination['arrangement']['sections'][0]['chords'][0]['chord'] = 'E'
    updated = document.change(document.read()['revision'], {'version': 1, 'songs': [job['song'], destination]})
    job['revision'] = updated['revision']
    atomic_json(repair.path(job['id'])/'job.json', job)
    def library():
        value = document.read()
        return {**value['value'], 'revision': value['revision'], 'can_undo': value.get('can_undo', True), 'can_redo': value.get('can_redo', False), 'issues': {}}
    repair.songs.read = library
    repair.songs.reference = SimpleNamespace(store=SimpleNamespace(retain=lambda song: root, asset=lambda song: (root, {'decoded_duration_seconds': 10})))
    async def excerpt(reference, path, start, end):
        with wave.open(str(path), 'wb') as out:
            out.setparams((1, 2, 16000, 0, 'NONE', 'none'))
            out.writeframes(array('h', (int(6000*math.sin(2*math.pi*220*i/16000)*(1-(i % 8000)/8000)) for i in range(int((end-start)*16000)))).tobytes())
    timing_repair.excerpt = excerpt
    async def songs(request):
        payload = await request.json()
        try:
            if payload['action'] == 'read': return web.json_response(library())
            if payload['action'] == 'undo':
                document.change(payload['revision'], action='undo')
                return web.json_response(library())
            return web.json_response(await repair.command(payload))
        except StudioError as e:
            return web.json_response({'error': str(e)}, status=getattr(e, 'status', 422))
    async def audio(request):
        clip = request.match_info['clip']
        if len(clip) != 64 or any(c not in '0123456789abcdef' for c in clip): raise web.HTTPNotFound()
        return web.FileResponse(repair.path(request.match_info['job'])/('review-'+clip+'.wav'))
    app = web.Application()
    app.router.add_post('/api/songs', songs)
    app.router.add_get('/api/timing-review-audio/{job}/{clip}', audio)
    return app


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='xrsm17-') as directory:
        web.run_app(make_app(Path(directory)), host='127.0.0.1', port=5201)
