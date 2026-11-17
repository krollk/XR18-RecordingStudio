import hashlib
import shutil
from unittest.mock import patch
import wave

import pytest

from studio.service import Studio
from studio.storage import StudioError
from test_song_reference_store import fixture


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg is required to decode the waveform')
async def test_waveform_uses_retained_audio_and_invalidates_replaced_bytes(config, fake_engine, tmp_path):
    studio = Studio(config, fake_engine)
    song, _, job = fixture(studio)
    # Synthetic half-second of silence and a pulse at 250 ms.
    with wave.open(str(job / 'reference.webm'), 'wb') as wav:
        wav.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        wav.writeframes(bytes(4000) + (16384).to_bytes(2, 'little', signed=True) + bytes(3998))
    source = job / 'reference.webm'
    song['audio_quality']['source_manifest'].update(
        audio_sha256=hashlib.sha256(source.read_bytes()).hexdigest(), decoded_duration_seconds=.5)
    action = {'action': 'reference-waveform', 'song': song}
    with pytest.raises(StudioError, match='retained recording is missing'):
        await studio.songs.command(action)
    folder = studio.songs.reference.store.retain(song)
    source.unlink()
    first = await studio.songs.command(action)
    assert first['duration'] == .5
    assert first['peaks'][25] == .5
    assert first['peaks'][:25] == [0] * 25 and first['peaks'][26:] == [0] * 24
    with patch('studio.reference_waveform.subprocess.run', side_effect=AssertionError('should reuse cached peaks')):
        assert await studio.songs.command(action) == first
    assert not any('reference-peaks' in name for name in studio.backups.inventory()[0])
    (folder / 'reference.webm').write_bytes(b'wrong recording')
    with pytest.raises(StudioError, match='fingerprint check'):
        await studio.songs.command(action)
