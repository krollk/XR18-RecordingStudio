"""One bounded correction: add preceding audio; retain the same target lyric cues."""
import asyncio
import fcntl
import json
import os
import subprocess
import aiohttp
import song_replicate_trial as trial
from run_replicate_short import stage
from prepare_replicate_short import SOURCE, norm
from replicate_connection import read_token
from check_replicate_short import lyrics


async def main():
    os.umask(0o077)
    with (trial.FOLDER/'controller.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        prior = json.loads((trial.FOLDER/'short-input.json').read_text())
        song = json.loads((SOURCE/'song.json').read_text())
        words, owners = [], []
        for i,row in enumerate([r for s in song['arrangement']['sections'] for r in s.get('lyrics', [])]):
            parts = norm(row['text']); words.extend(parts); owners.extend([i+1]*len(parts))
        info = {**prior, 'offset_seconds': 0, 'duration_seconds': 70,
            'transcript': ' '.join(words[:prior['source_word_end']]),
            'word_line_ids': owners[:prior['source_word_end']],
            'complete_line_ids': [i for i in prior['complete_line_ids'] if i != 3],
            'source_word_start': 0, 'selection_basis': 'Same assessed lyric lines; added preceding audio context'}
        trial.save(trial.FOLDER/'context-input.json', info)
        audio = trial.FOLDER/'mix-0-70.mp3'
        if not audio.exists():
            subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(SOURCE/'reference.webm'),
                '-t','70','-ar','44100','-ac','2','-codec:a','libmp3lame','-b:a','192k',str(audio)], check=True,timeout=60)
        async with aiohttp.ClientSession(headers={'Authorization':'Bearer '+read_token()},
                timeout=aiohttp.ClientTimeout(total=90,connect=15),trust_env=False) as session:
            uploaded = await trial.upload(session,audio)
            vocals = await stage(session,'vocals','specialist-context-vocals',
                {'audio':uploaded['urls']['get'],'stem':'vocals','model_name':'htdemucs','shifts':1,'output_format':'wav'})
            stable = await stage(session,'crosscheck','specialist-context-crosscheck',
                {'audio_file':vocals['vocals'],'transcript':info['transcript'],'show_probabilities':True})
            independent = await stage(session,'transcribe','specialist-context-whisperx',
                {'audio_file':vocals['vocals'],'language':'en','align_output':True,'diarization':False,'temperature':0})
            report = json.loads((trial.FOLDER/'short-quality.json').read_text())
            report['context_correction'] = lyrics(info,stable['wordstamps'],
                [w for s in independent['segments'] for w in s.get('words',[])])
            report['short_gate_passed'] = report['context_correction']['passed'] and report['chords']['passed']
            trial.save(trial.FOLDER/'context-quality.json',report)
            job=json.loads(trial.JOB.read_text());job.update(status='ready',message='Cloud short correction completed; see quality report.')
            trial.save(trial.JOB,job)
            print(json.dumps(report['context_correction'],indent=2))
            print(json.dumps({'short_gate_passed':report['short_gate_passed'],'full_submitted':False}))


if __name__ == '__main__': asyncio.run(main())
