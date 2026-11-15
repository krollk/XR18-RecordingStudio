"""Prepare small clips and source text without model inference or paid calls."""
import difflib
import hashlib
import json
from pathlib import Path
import re
import subprocess

BASE = Path('/var/lib/xr18-studio/song-cloud-jobs/e4f174a5-32d1-41ad-b376-a8e353b4db1e')
SOURCE = Path('/var/lib/xr18-studio/song-local-jobs/96c74017-4aa2-4c80-bcd4-168a830a2143')
SHA = '4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea'


def norm(text):
    return re.findall(r"[a-z]+(?:'[a-z]+)?", text.lower().replace('’', "'"))


def main():
    folder = BASE/'replicate'; folder.mkdir(mode=0o700, exist_ok=True)
    if hashlib.sha256((SOURCE/'reference.webm').read_bytes()).hexdigest() != SHA:
        raise ValueError('Reference fingerprint changed')
    song = json.loads((SOURCE/'song.json').read_text())
    lines = [r for s in song['arrangement']['sections'] for r in s.get('lyrics', [])]
    wanted, owners = [], []
    for i, line in enumerate(lines):
        parts = norm(line['text']); wanted.extend(parts); owners.extend([i+1]*len(parts))
    heard = json.loads((BASE/'native-transcribe-whisper-1-30-40.json').read_text())
    recognized = [part for word in heard['words'] for part in norm(word['word'])]
    blocks = difflib.SequenceMatcher(None, wanted, recognized, autojunk=False).get_matching_blocks()
    anchors = [b for b in blocks if b.size >= 3]
    if not anchors: raise ValueError('No reliable source span matches the prior cloud transcript')
    first, last = min(b.a for b in anchors), max(b.a+b.size for b in anchors)
    coverage = sum(b.size for b in blocks if first <= b.a and b.a+b.size <= last)/len(recognized)
    if coverage < .8: raise ValueError('Short source selection has insufficient text coverage')
    selected = wanted[first:last]
    info = {'source_sha256': SHA, 'offset_seconds': 30, 'duration_seconds': 40,
            'selection_basis': 'Prior cloud transcript text matched to sourced lyrics; no old lyric timings used',
            'transcript_match_fraction': coverage, 'source_word_start': first,
            'source_word_end': last, 'word_line_ids': owners[first:last],
            'complete_line_ids': [i for i in sorted(set(owners[first:last]))
                if owners.count(i) == owners[first:last].count(i)],
            'transcript': ' '.join(selected)}
    (folder/'short-input.json').write_text(json.dumps(info, indent=2))
    for offset in (30, 35):
        output = folder/f'mix-{offset}-40.mp3'
        if not output.exists():
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-ss', str(offset),
                '-i', str(SOURCE/'reference.webm'), '-t', '40', '-ar', '44100', '-ac', '2',
                '-codec:a', 'libmp3lame', '-b:a', '192k', str(output)], check=True, timeout=60)
    print(json.dumps({k:v for k,v in info.items() if k not in ('transcript','word_line_ids')}))


if __name__ == '__main__': main()
