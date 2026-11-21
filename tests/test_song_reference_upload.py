import hashlib
import io
import json
import os
import shutil
import time
from types import SimpleNamespace
import wave

import pytest

from studio.song_map import research_input
from studio.song_reference_upload import ReferenceUploads, UPLOAD_TTL
from studio.storage import StudioError


def request(data, *, disconnect=False):
    async def chunks(_):
        yield data
        if disconnect:
            raise ConnectionResetError
    return SimpleNamespace(content_type='application/octet-stream', content_length=None,
                           content=SimpleNamespace(iter_chunked=chunks))


def wav():
    stream = io.BytesIO()
    with wave.open(stream, 'wb') as audio:
        audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        audio.writeframes(bytes(16000))
    return stream.getvalue()


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'), reason='ffmpeg and ffprobe required')
async def test_audio_is_normalized_fingerprinted_and_claimed_once(tmp_path):
    uploads = ReferenceUploads(tmp_path/'intake')
    audio = wav()
    prepared = await uploads.receive(request(audio))
    assert prepared['duration_seconds'] == pytest.approx(1, abs=.02)
    job = tmp_path/'job'
    job.mkdir()
    for _ in range(2):
        uploads.claim(prepared['upload_id'],job)
    reference = job/'reference'
    manifest = json.loads((reference/'reference-manifest.json').read_text())
    assert manifest['original_audio_sha256'] == hashlib.sha256(audio).hexdigest()
    assert manifest['audio_sha256'] == hashlib.sha256((reference/'reference.webm').read_bytes()).hexdigest()
    assert manifest['analysis_offset_seconds']==0
    assert not list(uploads.root.iterdir())
    with pytest.raises(StudioError, match='already been used'):
        uploads.claim(prepared['upload_id'],tmp_path/'different-job')


async def test_invalid_oversized_and_interrupted_uploads_leave_no_files(tmp_path, monkeypatch):
    uploads = ReferenceUploads(tmp_path/'intake')
    with pytest.raises(StudioError) as missing:
        await uploads.receive(request(b'another container'))
    assert missing.value.status==415
    with pytest.raises(StudioError) as partial:
        await uploads.receive(request(b'a partial recording',disconnect=True))
    assert partial.value.status==422
    monkeypatch.setattr('studio.song_reference_upload.MAX_UPLOAD_BYTES', 8)
    with pytest.raises(StudioError) as too_large:
        await uploads.receive(request(b'9' * 9))
    assert too_large.value.status==413
    assert not list(uploads.root.iterdir())


def test_expiry_and_recording_consent(tmp_path):
    identifier = 'a'*32
    candidate = tmp_path/identifier
    candidate.mkdir()
    (candidate/'reference.webm').write_bytes(b'audio')
    old = time.time()-UPLOAD_TTL-5
    os.utime(candidate, (old, old))
    uploads = ReferenceUploads(tmp_path)
    with pytest.raises(StudioError, match='expired'):
        uploads.claim(identifier,tmp_path/'job')
    uploads.purge()
    assert not candidate.exists()
    query = {'title':'Fixture','artist':'Test','upload_id':identifier}
    assert research_input(query)['allow_cloud_audio'] is False
    assert research_input({**query,'allow_cloud_audio':True})['allow_cloud_audio'] is True
    with pytest.raises(StudioError, match='file or a reference URL'):
        research_input({**query,'audio_reference_url':'https://www.youtube.com/watch?v=Kler5kYbRqM'})
