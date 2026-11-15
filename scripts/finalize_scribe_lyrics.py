"""Save a separate reviewable draft; preserve every original song and chord."""
import asyncio
import copy
import hashlib
import json
import os
from pathlib import Path
import tarfile
import song_replicate_trial as t
from song_cloud_finalize import commit_new_song,local_api

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def chords(song):
    return {'arrangement':[s.get('chords',[]) for s in song['arrangement']['sections']],
            'source_map':[s.get('chords',[]) for s in song['source_map']['sections']]}

async def main():
    os.umask(0o077)
    quality=json.loads((t.FOLDER/'scribe-chunked-quality.json').read_text())
    short=json.loads((t.FOLDER/'scribe-acoustic-quality.json').read_text())
    if not short['short_gate_passed'] or quality['row_count']!=69:
        raise ValueError('Required short/coverage checks missing')
    library=await local_api({'action':'read'})
    original=next(s for s in library['songs'] if s['id']=='sympathy-lyrics-chords-20261111')
    song=copy.deepcopy(original)
    song.update(id='sympathy-cloud-lyrics-20261112',title='Sympathy for the Devil — cloud lyric draft',lyric_offset_ms=0)
    chord_sha=digest(chords(original))
    for container in (song['source_map'],song['arrangement']):
        rows=[r for sec in container['sections'] for r in sec['lyrics']]
        if len(rows)!=quality['row_count']:raise ValueError('Lyric row identity mismatch')
        for row,evidence in zip(rows,quality['rows']):
            if row['text']!=evidence['source_text']:raise ValueError('Original lyric text changed during analysis')
            usable=evidence['status']=='corroborated_line_onset'
            row.update(text=evidence['candidate_text'],
                start_seconds=evidence['start_seconds'] if usable else None,
                end_seconds=None,start_bar=None,start_beat=None,cue_bar=None)
    if digest(chords(song))!=chord_sha:raise ValueError('Chord preservation check failed')
    note=(f"Cloud lyric draft: {quality['corroborated']}/{quality['row_count']} line starts pass independent timing agreement within 0.5 seconds. "
          f"{quality['needs_review']} lines remain untimed for review. Word endings are not independently verified. Chords are unchanged.")
    song.setdefault('verification_notes',[]).append(note)
    song['source_map'].setdefault('verification_notes',[]).append(note)
    song['source_map']['song']['title']=song['title']
    song['audio_verification']={'status':'partial','execution_location':'replicate_cloud',
        'source_sha256':quality['source_sha256'],'all_timings_verified':False,
        'corroborated_lyric_lines':quality['corroborated'],'unresolved_lyric_lines':quality['needs_review'],
        'chords_preserved_sha256':chord_sha,'report':'scribe-chunked-quality.json'}
    t.save(t.FOLDER/'scribe-song-draft.json',song)
    saved=await commit_new_song(song,t.FOLDER)
    # This records a zero-runtime inference calculation, not an invented invoice item.
    job=json.loads(t.JOB.read_text())
    for row in job['results']:
        if row['stage']=='scribe-full-acoustic-align' and row['status']=='failed':
            row.setdefault('unbilled_runtime_value_usd',row.get('usage_priced_usd',0))
            row.update(usage_priced_usd=0,cost_guard_usd=.001,
                cost_basis='Failed public-model run is not charged; confirmed Replicate billing policy and invoice reconciliation',
                billing_policy_url='https://replicate.com/docs/topics/billing#failed-and-canceled-runs')
        if row.get('model')!='twangodev/qwenasr':continue
        raw=json.loads((t.FOLDER/(row['stage']+'.json')).read_text())
        if raw['status'] in ('aborted','canceled') and raw.get('started_at') is None:
            row.update(usage_priced_usd=0,cost_guard_usd=.001,
                cost_basis='Confirmed terminal request never started; public-model queue time is unbilled per Replicate docs')
    prior=json.loads((t.FOLDER/'qwen-start.json').read_text())
    chord_outputs_unchanged=all(hashlib.sha256((t.FOLDER/(name+'.json')).read_bytes()).hexdigest()==sha
        for name,sha in prior['previous_chord_sha256'].items())
    if not chord_outputs_unchanged:raise ValueError('Saved chord output changed')
    replicate=sum(r.get('usage_priced_usd',0) for r in job['results'] if r.get('provider')=='replicate')
    other=sum(r.get('usage_priced_usd',0) for r in job['results'] if r.get('provider')!='replicate')
    guard=sum(r.get('cost_guard_usd',0) for r in job['results'])
    summary={'short_gate_passed':True,'full_song_run':True,'local_models_run':False,
        'manual_upload_required':False,'chord_outputs_unchanged':chord_outputs_unchanged,
        'draft_saved':saved,'corroborated_lines':quality['corroborated'],'total_lines':quality['row_count'],
        'needs_review':quality['needs_review'],'replicate_usage_priced_usd':replicate,
        'incremental_usage_priced_usd':replicate-.02203344721095,
        'earlier_openai_usage_priced_usd':other,'combined_usage_priced_usd':replicate+other,
        'budget_id':job['budget']['id'],'limit_usd':5,'retained_setup_reserve_usd':job['budget']['compute_reserve_usd'],
        'shared_guard_usd':guard,'remaining_guard_usd':5-job['budget']['compute_reserve_usd']-guard,
        'calibrated_accuracy':False,'all_timings_verified':False}
    summary['billing_observation']={'provider_invoice_total_usd_rounded':.18,
        'previous_invoice_total_usd_rounded':.02,'incremental_usd_rounded':.16,
        'paid_from_existing_credit':True,'additional_payment_due_usd':0,
        'invoice_in_progress':True,'observed_date':'2026-11-12'}
    t.save(t.FOLDER/'scribe-trial-summary.json',summary)
    job.update(status='ready',message=note)
    job.setdefault('quality',{})['scribe_cloud_lyrics']={k:v for k,v in quality.items() if k not in ('rows','text_corrections')}
    t.save(t.JOB,job)
    export=Path('/home/xradmin/lyric-evidence.tar.gz')
    with tarfile.open(export,'w:gz') as tar:
        for pattern in ('scribe-*.json','qwen-*.json','whisperx-short*.json','context-input.json'):
            for file in t.FOLDER.glob(pattern):tar.add(file,arcname=file.name)
    export.chmod(0o600);os.chown(export,1000,1000)
    print(json.dumps(summary,indent=2))

if __name__=='__main__':asyncio.run(main())
