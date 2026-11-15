"""Experimental local verifier. Run --help; never edits the Studio song library.

The research stage supplies a resolved official album URL and metadata. No API
key, browser cookies, uploaded MP3, or existing cue times are used by inference.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def spoken_text(text):
    return re.sub(r"(?i)(?<!\w)['’]n['’](?!\w)", 'and', text)


def tokens(text):
    return re.findall(r'[a-z0-9]+', spoken_text(text).lower().replace("'", '').replace('’', ''))


def identity(text):
    return ''.join(tokens(text))


def youtube_id(url):
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port:
        raise ValueError('Use a public HTTPS YouTube watch URL.')
    if parsed.hostname in ('youtube.com', 'www.youtube.com', 'music.youtube.com') and parsed.path == '/watch':
        video = parse_qs(parsed.query).get('v', [''])[0]
    elif parsed.hostname == 'youtu.be':
        video = parsed.path.lstrip('/')
    else:
        raise ValueError('Only individual YouTube videos are supported by this prototype.')
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', video):
        raise ValueError('Invalid YouTube video ID.')
    return video


def check_identity(info, *, video, title, artist, album, channel, duration):
    checks = {
        'video': info.get('id') == video,
        'track': identity(info.get('track') or info.get('title') or '') == identity(title),
        'artist': identity(info.get('artist') or '') == identity(artist),
        'album': identity(info.get('album') or '') == identity(album),
        'channel': info.get('channel_id') == channel,
        'duration': isinstance(info.get('duration'), (int, float)) and
                    abs(info['duration'] - duration) <= max(5, duration * .02),
        'not_live': not info.get('is_live') and not info.get('was_live'),
    }
    if not all(checks.values()):
        raise ValueError('Reference metadata mismatch: ' + ', '.join(k for k, v in checks.items() if not v))
    return checks


def transcription_anchors(lines, transcript, *, allow_missing=False):
    """Monotonic text matching; this function receives no existing cue times."""
    expected = [word for line in lines for word in tokens(line)]
    # A recognizer can stretch a quiet word across an instrumental break.
    # Such a word is not a usable acoustic anchor (observed in the live trial).
    observed = [(value, word['start'], word['end'])
                for segment in transcript['segments'] for word in segment['words']
                if 0 < word['end'] - word['start'] <= 5
                for value in tokens(word['word'])]
    matching = difflib.SequenceMatcher(None, expected, [w[0] for w in observed], autojunk=False)
    matches = {block.a+i: observed[block.b+i] for block in matching.get_matching_blocks() for i in range(block.size)}
    cursor, anchors = 0, []
    for line in lines:
        count = len(tokens(line))
        matched = [matches[cursor+i] for i in range(count) if cursor+i in matches]
        if not matched:
            if not allow_missing:
                raise ValueError('No transcription anchor for lyric line ' + str(len(anchors)+1))
            anchors.append({'start': None, 'end': None, 'first_word_start': None, 'matched_fraction': 0})
            cursor += count
            continue
        anchors.append({'start': matched[0][1], 'end': matched[-1][2],
                        'first_word_start': matches[cursor][1] if cursor in matches else None,
                        'matched_fraction': len(matched)/count})
        cursor += count
    return anchors


def vocal_regions(anchors, duration):
    groups = [[0]]
    for i in range(1, len(anchors)):
        if anchors[i]['start'] - anchors[i-1]['end'] > 8:
            groups.append([])
        groups[-1].append(i)
    return [{'first': g[0], 'last': g[-1], 'start': max(0, anchors[g[0]]['start']-3),
             'end': min(duration, anchors[g[-1]]['end']+3)} for g in groups]


def valid_onset(segment, line, duration):
    words = segment.get('words') or []
    if not words or tokens(segment.get('text', '')) != tokens(line):
        return None
    word = words[0]
    start, end = word.get('start'), word.get('end')
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (start, end)):
        return None
    if not 0 <= start < end <= duration or word.get('probability', 0) < .15:
        return None
    return start


def compare_onsets(rows, passes, anchors, duration):
    """Heuristic corroboration, not calibrated confidence or word-end verification."""
    if any(len(value['segments']) != len(rows) for value in passes.values()):
        raise ValueError('Alignment did not preserve every lyric line.')
    report = []
    previous = {name: -1 for name in passes}
    for i, row in enumerate(rows):
        starts = {name: valid_onset(value['segments'][i], row['text'], duration) for name, value in passes.items()}
        for name, start in starts.items():
            if start is not None:
                if start <= previous[name]:
                    starts[name] = None
                previous[name] = max(previous[name], start)
        values = [v for v in starts.values() if v is not None]
        anchor = anchors[i]['first_word_start']
        estimate = statistics.median(values) if len(values) >= 2 else None
        corroborated = (len(values) == len(passes) and len(passes) >= 3 and max(values)-min(values) <= .35
                        and anchor is not None and abs(anchor-estimate) <= .5
                        and anchors[i]['matched_fraction'] >= .6)
        report.append({'line_number': row['line_number'], 'saved_start_seconds': row.get('start_seconds'),
                       'measured_start_estimate': round(estimate, 3) if estimate is not None else None,
                       'delta_seconds': round(estimate-row['start_seconds'], 3)
                       if estimate is not None and row.get('start_seconds') is not None else None,
                       'status': 'corroborated_estimate' if corroborated else 'needs_review',
                       'pass_onsets': starts, 'transcribed_first_word': anchor,
                       'transcription_text_match': round(anchors[i]['matched_fraction'], 3)})
    checked = [r for r in report if r['status'] == 'corroborated_estimate']
    deltas = [r['delta_seconds'] for r in checked if r['delta_seconds'] is not None]
    return {'status': 'audio_checked', 'all_timings_verified': False,
            'scope': 'lyric line onsets only; word ends, section boundaries, downbeats and bar grid not verified',
            'line_count': len(rows), 'corroborated_onsets': len(checked),
            'needs_review': [r['line_number'] for r in report if r['status'] == 'needs_review'],
            'median_delta_seconds': round(statistics.median(deltas), 3) if deltas else None,
            'thresholds': {'maximum_pass_spread_seconds': .35, 'maximum_transcription_difference_seconds': .5,
                           'minimum_first_word_probability': .15, 'minimum_transcription_text_match': .6,
                           'calibrated': False}, 'lines': report}


def run(args):
    started = time.monotonic()
    song_bytes = args.song.read_bytes()
    song = json.loads(song_bytes.decode('utf-8-sig'))
    if 'songs' in song:
        if len(song['songs']) != 1:
            raise ValueError('Provide a single-song export.')
        song = song['songs'][0]
    rows = [r for s in song['arrangement']['sections'] for r in s['lyrics']]
    if not 1 <= len(rows) <= 512 or any(not r.get('text') or not tokens(r['text']) for r in rows):
        raise ValueError('Every lyric line needs sourced text.')
    if [r.get('line_number') for r in rows] != list(range(1, len(rows)+1)):
        raise ValueError('Lyric line numbers must be contiguous and ordered.')
    metadata = song.get('source_map', {}).get('song', song)
    duration = song['duration_seconds']
    if not isinstance(duration, (int, float)) or not 0 < duration <= 900:
        raise ValueError('Prototype supports finite songs up to 15 minutes.')
    video = youtube_id(args.url)
    args.output.mkdir(parents=True, exist_ok=True)
    source = args.output / video
    source.mkdir(exist_ok=True)
    common = [sys.executable, '-m', 'yt_dlp', '--ignore-config', '--no-playlist', '--socket-timeout', '20',
              '--retries', '0', '--extractor-retries', '0']
    url = 'https://www.youtube.com/watch?v=' + video
    info = json.loads(subprocess.check_output(common + ['--skip-download', '--dump-single-json', url], timeout=90))
    reference_track = args.reference_track or metadata['title']
    checks = check_identity(info, video=video, title=reference_track, artist=metadata['artist'],
                            album=args.album, channel=args.channel_id, duration=duration)
    # No cookies, tokens, browser sessions or extractor overrides are accepted.
    filename = subprocess.check_output(common + ['--no-progress', '--max-filesize', '30M', '-f', 'bestaudio',
                 '--print', 'after_move:filepath', '-o', str(source/'reference.%(ext)s'), url], timeout=120).decode().strip()
    audio = Path(filename).resolve()
    if audio.parent != source.resolve() or not audio.is_file():
        raise ValueError('Audio download did not produce the expected local file.')
    audio_hash = digest(audio.read_bytes())
    versions = {name: importlib.metadata.version(name) for name in ('yt-dlp', 'stable-ts', 'demucs', 'torch', 'torchaudio')}
    lines = [r['text'] for r in rows]  # Only plain text crosses into inference below.
    spec = {'audio_sha256': audio_hash, 'lyrics_sha256': digest('\n'.join(lines).encode()),
            'versions': versions, 'workflow': 2, 'device': args.device,
            'passes': ['medium.en vocals', 'medium.en mix', 'small.en vocals'],
            'saved_timestamps_used_for_inference': False}
    analysis = source / digest(json.dumps(spec, sort_keys=True).encode())[:20]
    analysis.mkdir(exist_ok=True)
    write_json(analysis/'analysis-input.json', spec)
    manifest = {k: info.get(k) for k in ('id', 'webpage_url', 'track', 'artist', 'album', 'channel', 'channel_id', 'release_date', 'duration', 'format_id', 'acodec')}
    manifest.update(audio_sha256=audio_hash, metadata_checks=checks,
                    requested_song_title=metadata['title'], resolved_reference_track=reference_track,
                    mastering_identity='Metadata match only; exact original physical-release mastering not proven')
    write_json(analysis/'source.json', manifest)
    vocals = source/'stems/htdemucs/reference/vocals.wav'
    stem_marker = source/'stem-input-sha256.txt'
    separation_run = not vocals.exists() or not stem_marker.exists() or stem_marker.read_text() != audio_hash
    if separation_run:
        subprocess.run([sys.executable, '-m', 'demucs.separate', '-n', 'htdemucs', '-d', args.device,
                        '--two-stems', 'vocals', '-o', str(source/'stems'), str(audio)], check=True, timeout=1800)
        stem_marker.write_text(audio_hash)
    import numpy as np
    import stable_whisper
    import torch
    torch.set_num_threads(4)
    def decode(path):
        return np.frombuffer(subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(path), '-ac', '1',
                              '-ar', '16000', '-f', 'f32le', '-'], timeout=60), dtype=np.float32).copy()
    waves = {'mix': decode(audio), 'vocals': decode(vocals)}
    audio_duration = len(waves['mix'])/16000
    model = None
    inference_passes_run = 0
    transcription_path = analysis/'transcription.json'
    if not transcription_path.exists():
        inference_passes_run += 1
        model = stable_whisper.load_model('medium.en', device=args.device)
        result = model.transcribe(waves['vocals'], language='en', regroup=False,
                                  condition_on_previous_text=False, vad=True, verbose=None)
        result.save_as_json(str(transcription_path))
    anchors = transcription_anchors(lines, read_json(transcription_path))
    regions = vocal_regions(anchors, audio_duration)
    write_json(analysis/'vocal-regions.json', regions)
    passes = {}
    current_model = 'medium.en' if model is not None else None
    for name, model_name, wave_name in [('medium_vocals', 'medium.en', 'vocals'),
                                        ('medium_mix', 'medium.en', 'mix'), ('small_vocals', 'small.en', 'vocals')]:
        path = analysis/(name+'.json')
        if not path.exists():
            inference_passes_run += 1
            if current_model != model_name:
                del model
                if args.device == 'cuda':
                    torch.cuda.empty_cache()
                model = stable_whisper.load_model(model_name, device=args.device)
                current_model = model_name
            segments = []
            for region in regions:
                crop = waves[wave_name][int(region['start']*16000):int(region['end']*16000)].copy()
                text = '\n'.join(spoken_text(line) for line in lines[region['first']:region['last']+1])
                result = model.align(crop, text, language='en', original_split=True, vad=False,
                                     nonspeech_skip=None, verbose=None)
                result.offset_time(region['start'])
                segments.extend(result.to_dict()['segments'])
            write_json(path, {'segments': segments})
        passes[name] = read_json(path)
    report = compare_onsets(rows, passes, anchors, audio_duration)
    report.update(source=manifest, analysis=spec, input_song_sha256=digest(song_bytes),
                  decoded_duration_seconds=audio_duration, elapsed_seconds=round(time.monotonic()-started, 2),
                  paid_api_calls=0, library_modified=False, inference_passes_run=inference_passes_run,
                  separation_run=separation_run)
    write_json(analysis/'report.json', report)
    print(json.dumps({'report': str(analysis/'report.json'), 'corroborated_onsets': report['corroborated_onsets'],
                      'needs_review': report['needs_review'], 'median_delta_seconds': report['median_delta_seconds']}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('song', type=Path, help='Existing single-song JSON with sourced lyrics')
    parser.add_argument('--url', required=True, help='Official album reference found by song research')
    parser.add_argument('--album', required=True, help='Resolved album title, excluding optional edition description')
    parser.add_argument('--channel-id', required=True, help='Official source channel independently established during research')
    parser.add_argument('--reference-track', help='Exact resolved edition title; defaults to the song title, never fuzzy matched')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--device', choices=('cuda', 'cpu'), default='cuda')
    args = parser.parse_args()
    try:
        run(args)
    except (ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, 'Audio verification incomplete: '+str(error)+'\n')


if __name__ == '__main__':
    main()
