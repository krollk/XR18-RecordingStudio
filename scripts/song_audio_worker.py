"""Isolated, resumable audio tools for the Pi-hosted song agent.

This process never receives API credentials or writes the song library.
"""
from pathlib import Path
import argparse
import gc
import hashlib
import importlib.metadata
import json
import os
import subprocess
import sys
import time

from .verify_song_audio import (check_identity, youtube_id, spoken_text,
                                      transcription_anchors, compare_onsets)
from .song_audio_music import fit_music, lyric_regions

MODEL_REVISIONS = {'medium.en':'a29b04bd15381511a9af671baec01072039215e3',
                   'small.en':'d1d751a5f8271d482d14ca55d9e2deeebbae577f',
                   'adefossez/HTDemucs':'cbc8a9b1a87023b7fd74e7b3412e6321c0eab003'}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    path = Path(path)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2), encoding='utf8')
    temporary.replace(path)


def progress(root, stage, **values):
    write(root/'worker-progress.json', {'stage': stage, 'time': time.time(), **values})


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def versions():
    return {name: importlib.metadata.version(name) for name in
            ('demucs', 'stable-ts', 'faster-whisper', 'torch', 'librosa', 'yt-dlp')}


def decode(path, rate=16000):
    import numpy as np
    return np.frombuffer(subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(path), '-ac', '1',
        '-ar', str(rate), '-f', 'f32le', '-'], timeout=90), dtype=np.float32).copy()


def prepare(root):
    song, ref = read(root/'song.json'), read(root/'reference.json')
    metadata = song.get('source_map', {}).get('song', song)
    duration = song.get('duration_seconds')
    if type(duration) not in (float, int) or not 0 < duration <= 900:
        raise ValueError('Audio verification supports recordings up to 15 minutes.')
    video = youtube_id(ref['url'])
    canonical = 'https://www.youtube.com/watch?v='+video
    common = [sys.executable, '-m', 'yt_dlp', '--ignore-config', '--no-playlist', '--no-plugin-dirs', '--socket-timeout', '20',
              '--retries', '0', '--extractor-retries', '0']
    progress(root, 'Checking official recording metadata')
    info = json.loads(subprocess.check_output(common+['--skip-download', '--dump-single-json', canonical], timeout=90))
    checks = check_identity(info, video=video, title=ref['track'], artist=metadata['artist'], album=ref['album'],
                            channel=ref['channel_id'], duration=duration)
    progress(root, 'Retrieving reference audio')
    output = subprocess.check_output(common+['--no-progress', '--max-filesize', '30M', '-f', 'bestaudio',
             '--print', 'after_move:filepath', '-o', str(root/'reference.%(ext)s'), canonical], timeout=180).decode().strip()
    path = Path(output).resolve()
    if path.parent != root.resolve() or not path.is_file() or path.stat().st_size > 30*1024*1024:
        raise ValueError('Reference retrieval did not produce a bounded audio file.')
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    wave = decode(path)
    duration = len(wave)/16000
    if not 0 < duration <= 905 or abs(duration-info['duration']) > 3:
        raise ValueError('Decoded reference duration is outside the supported limit.')
    manifest = {k:info.get(k) for k in ('id','track','artist','album','channel','channel_id','release_date','duration')}
    manifest.update(url=canonical, audio_sha256=sha, audio_filename=path.name, decoded_duration_seconds=duration,
                    checks=checks, selected_release_evidence=ref.get('evidence', []),
                    mastering_identity='Official digital album metadata match; original pressing mastering not established')
    manifest.update(retrieved_by='raspberry_pi', versions=versions())
    write(root/'reference-manifest.json', manifest)
    progress(root, 'Reference audio ready')


def separation_key(manifest):
    return signature({'audio': manifest['audio_sha256'], 'demucs': versions()['demucs'],
        'model': 'htdemucs', 'model_revision':MODEL_REVISIONS['adefossez/HTDemucs'],
        'segment':4,'shifts':1,'core_seconds':30,'context_seconds':4,'output':'float32_no_rescale','workflow':2})


def separate(root):
    manifest = read(root/'reference-manifest.json')
    audio = root/manifest['audio_filename']
    if hashlib.sha256(audio.read_bytes()).hexdigest() != manifest['audio_sha256']:
        raise ValueError('Reference audio changed after validation.')
    stem_dir = root/'stems/htdemucs/reference'
    marker = root/'stems-sha256.txt'
    stem_key = separation_key(manifest)
    if (not marker.exists() or marker.read_text() != stem_key or
            any(not (stem_dir/(name+'.wav')).is_file() for name in ('vocals','bass','other','drums'))):
        progress(root, 'Separating vocals, bass and percussion')
        from huggingface_hub.constants import HF_HUB_CACHE
        model_ref = Path(HF_HUB_CACHE)/'models--adefossez--HTDemucs/refs/main'
        if not model_ref.exists() or model_ref.read_text().strip() != MODEL_REVISIONS['adefossez/HTDemucs']:
            raise ValueError('The pinned separation model is not installed. Run the isolated runtime setup first.')
        from .song_audio_separation import separate_chunks
        separate_chunks(root,audio,stem_key,progress,write)
        marker.write_text(stem_key)


def measure(root):
    import numpy as np
    import torch
    import librosa
    torch.set_num_threads(3)
    manifest = read(root/'reference-manifest.json')
    audio = root/manifest['audio_filename']
    stem_dir = root/'stems/htdemucs/reference'
    stem_key = separation_key(manifest)
    if (root/'stems-sha256.txt').read_text() != stem_key:
        raise ValueError('Run the separate stage before measuring harmony')
    if hashlib.sha256(audio.read_bytes()).hexdigest() != manifest['audio_sha256']:
        raise ValueError('Reference audio changed after validation.')
    feature_file = root/'features.npz'
    feature_marker = root/'features-sha256.txt'
    feature_key = signature({'stems':stem_key, 'librosa':versions()['librosa'], 'workflow':2})
    if not feature_file.exists() or not feature_marker.exists() or feature_marker.read_text() != feature_key:
        progress(root, 'Measuring percussion and harmony')
        features = {}
        for name in ('drums', 'bass', 'other'):
            wave = decode(stem_dir/(name+'.wav'), 22050)
            if name == 'drums':
                envelope = librosa.onset.onset_strength(y=wave, sr=22050, hop_length=256)
                _, beats = librosa.beat.beat_track(onset_envelope=envelope, sr=22050, hop_length=256, trim=False, units='time')
                features['drums_beats'] = beats
                features['drums_onset'] = envelope
            else:
                features[name+'_chroma'] = librosa.feature.chroma_cqt(y=wave, sr=22050, hop_length=512,
                    n_octaves=5, fmin=librosa.note_to_hz('C2'))
        # Full mix is a separately processed view, not an independent performance.
        features['mix_chroma'] = librosa.feature.chroma_cqt(y=decode(audio,22050), sr=22050,
            hop_length=512, n_octaves=5, fmin=librosa.note_to_hz('C2'))
        np.savez_compressed(feature_file, **features)
        feature_marker.write_text(feature_key)
    progress(root, 'Comparing the score with measured harmony')
    from studio.song_audio_profiles import score_for_analysis
    song = score_for_analysis(read(root/'song.json'), read(root/'reference.json'))
    write(root/'analysis-song.json', song)
    music = fit_music(song, np.load(feature_file), manifest['decoded_duration_seconds'])
    write(root/'music-report.json', music)
    write(root/'regions.json', lyric_regions(song, music, manifest['decoded_duration_seconds']))
    progress(root, 'Musical timing comparison ready')


def align(root):
    import stable_whisper
    import torch
    from faster_whisper.utils import download_model
    torch.set_num_threads(3)
    song = read(root/'analysis-song.json')
    regions = read(root/'regions.json')
    rows = [r for sec in song['arrangement']['sections'] for r in sec['lyrics']]
    manifest = read(root/'reference-manifest.json')
    if hashlib.sha256((root/manifest['audio_filename']).read_bytes()).hexdigest() != manifest['audio_sha256']:
        raise ValueError('Reference audio changed before lyric alignment.')
    spec = {'text':[r['text'] for r in rows], 'regions':regions,
            'audio_sha256':manifest['audio_sha256'], 'versions':versions(), 'workflow':5,
            'separation_key':separation_key(manifest),
            'model_revisions':MODEL_REVISIONS,
            'device':'cpu', 'compute_type':'int8', 'saved_timestamps_used_for_inference':False}
    text_hash = signature(spec)[:20]
    directory = root/'alignment'/text_hash
    directory.mkdir(parents=True, exist_ok=True)
    write(root/'analysis-input.json', {**{k:v for k,v in spec.items() if k != 'text'},
          'worker_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
    waves = {'vocals':decode(root/'stems/htdemucs/reference/vocals.wav'),
             'mix':decode(root/manifest['audio_filename'])}
    passes = {}
    model, current_model = None, None
    def load_model(name):
        path=download_model(name, revision=MODEL_REVISIONS[name], use_auth_token=False)
        return stable_whisper.load_faster_whisper(path, device='cpu', compute_type='int8', cpu_threads=3)
    transcript_path = directory/'transcription.json'
    if not transcript_path.exists():
        progress(root, 'Transcribing vocals without supplied lyrics', model='medium.en')
        model = load_model('medium.en')
        current_model = 'medium.en'
        result = model.transcribe(waves['vocals'], language='en', regroup=False,
                                  condition_on_previous_text=False, vad=False, verbose=None)
        write(transcript_path, result.to_dict())
    anchors = transcription_anchors([r['text'] for r in rows], read(transcript_path), allow_missing=True)
    write(root/'transcription-anchors.json', anchors)
    for pass_name, model_name, wave_name in (('medium_vocals','medium.en','vocals'),
                                             ('medium_mix','medium.en','mix'),
                                             ('small_vocals','small.en','vocals')):
        segments = []
        for index, region in enumerate(regions):
            path = directory/f'{pass_name}-{index}.json'
            if not path.exists():
                progress(root, 'Aligning lyric lines', model=model_name, view=wave_name,
                         passage=index+1, passages=len(regions))
                if current_model != model_name:
                    del model
                    gc.collect()
                    model = load_model(model_name)
                    current_model = model_name
                crop = waves[wave_name][int(region['start']*16000):int(region['end']*16000)].copy()
                text = '\n'.join(spoken_text(r['text']) for r in rows[region['first']:region['last']+1])
                result = model.align(crop, text, language='en', original_split=True, vad=False,
                                     nonspeech_skip=None, verbose=None)
                result.offset_time(region['start'])
                write(path, result.to_dict())
            segments.extend(read(path)['segments'])
        passes[pass_name] = {'segments': segments}
    write(root/'alignment.json', passes)
    report = compare_onsets(rows, passes, anchors, manifest['decoded_duration_seconds'])
    report.update(audio_sha256=manifest['audio_sha256'], device='raspberry_pi_cpu',
                  paid_api_calls=0, saved_timestamps_used_for_inference=False)
    write(root/'lyric-report.json', report)
    progress(root, 'Local alignment ready')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=('prepare','separate','measure','align','all'))
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    root = args.directory.resolve()
    root.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault('OMP_NUM_THREADS','1')
    os.environ.setdefault('OPENBLAS_NUM_THREADS','1')
    if args.phase == 'all':
        # Release each stage's native-library memory before loading the next
        # model. Children remain in the supervisor's process group so recording
        # pauses and cancellation still cover the entire job.
        for phase in ('prepare', 'separate', 'measure', 'align'):
            result = subprocess.run([sys.executable, '-m', __package__+'.song_audio_worker',
                                     phase, str(root)])
            if result.returncode:
                # Preserve the child's detailed failure checkpoint.
                raise SystemExit(result.returncode)
        return
    try:
        {'prepare':prepare, 'separate':separate, 'measure':measure, 'align':align}[args.phase](root)
    except Exception as error:
        progress(root, 'failed', error=str(error)[:500])
        raise


if __name__ == '__main__':
    main()
