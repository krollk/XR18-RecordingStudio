"""Independent Pi-side validation and additive import; no audio inference."""
import importlib.util
import hashlib
import json
from pathlib import Path
import sys

import aiohttp

BASE = Path('/opt/xr18-studio/cloud-analysis')
SOURCE = Path('/var/lib/xr18-studio/song-local-jobs/96c74017-4aa2-4c80-bcd4-168a830a2143')
SHA = '4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea'


class LibraryConflict(Exception):
    pass


async def local_api(payload):
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25),trust_env=False) as client:
        async with client.post('http://127.0.0.1:8080/api/songs',json=payload,
                headers={'X-Studio-Client':'1'},allow_redirects=False) as response:
            result=await response.json()
            if response.status==409: raise LibraryConflict('Library changed while preparing the new version.')
            if response.status!=200: raise ValueError('Studio rejected the new song: '+str(result.get('error','unknown error')))
            return result


async def commit_new_song(song, folder, api=local_api):
    checked=await api({'action':'import','document':{'version':1,'songs':[song]}})
    normalized=checked['songs'][0]
    if normalized['id']!=song['id']: raise ValueError('Studio changed the new song identity during validation.')
    song.clear(); song.update(normalized)
    for attempt in range(2):
        before=await api({'action':'read'})
        same=next((item for item in before['songs'] if item['id']==song['id']),None)
        if same is not None:
            if same!=song: raise ValueError('A different song already uses the new analysis ID; nothing overwritten.')
            return {'song_id':song['id'],'already_saved':True,'original_songs_preserved':True}
        (folder/'library-before-import.json').write_text(json.dumps(before,indent=2),encoding='utf8')
        try:
            await api({'action':'save','revision':before['revision'],'songs':before['songs']+[song]})
        except LibraryConflict:
            if attempt==0: continue
            raise
        # A connection interruption is deliberately not caught and replayed. On
        # resume the stable new-song ID establishes whether the save succeeded.
        after=await api({'action':'read'})
        old={item['id']:item for item in before['songs']}
        current={item['id']:item for item in after['songs']}
        if any(current.get(identifier)!=value for identifier,value in old.items()):
            raise ValueError('Library changed during import; inspect the preserved snapshot before continuing.')
        if current.get(song['id'])!=song: raise ValueError('The new cloud draft was not confirmed in the library.')
        return {'song_id':song['id'],'original_songs_preserved':True,'library_revision':after['revision']}


async def run(runner):
    outputs=runner.folder/'outputs'
    read=lambda name: json.loads((outputs/name).read_text(encoding='utf8'))
    manifest=read('reference-manifest.json')
    validation=read('full-validation.json')
    if manifest.get('audio_sha256')!=SHA or validation.get('pipeline_completed') is not True:
        raise ValueError('Full cloud analysis did not pass its audio/coverage gate.')
    reviews={model:read('review-'+model+'.json') for model in ('gpt-6.1-sol','gpt-6-astra')}
    for model,review in reviews.items():
        if review.get('source_audio_sha256')!=SHA or review.get('artifacts_unchanged') is not True:
            raise ValueError(model+' did not confirm an unchanged, matching analysis input.')
        if review.get('acceptable_as_partial_draft') is not True:
            raise ValueError(model+' identified a blocking quality issue; inspect its review before importing.')
        if review.get('lyric_row_count')!=69 or review.get('chord_event_count')!=146:
            raise ValueError(model+' reported incomplete lyric/chord coverage.')
    sys.path.insert(0,'/opt/xr18-studio/current')
    builder=BASE/'result_builder.py'
    stat=builder.stat()
    if stat.st_uid!=0 or stat.st_mode&0o022: raise ValueError('Unsafe result-builder permissions.')
    spec=importlib.util.spec_from_file_location('studio.cloud_result_builder',builder)
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    baseline=json.loads((SOURCE/'song.json').read_text(encoding='utf8'))
    usage=[{k:row.get(k) for k in ('model','stage','status','usage','seconds','response_id')} for row in runner.job['results']]
    source,quality,song,assessment=module.build_result(baseline,read('analysis-song.json'),read('music-report.json'),
        read('lyric-report.json'),manifest,execution_location='openai_cloud',api_usage=usage)
    if assessment['text_rows']!=69 or assessment['chord_events']!=146:
        raise ValueError('Independent importer detected incomplete event coverage.')
    song['id']='cloud-sympathy-'+runner.job['id']
    song['audio_analysis_job_id']=runner.job['id']
    inputs_hash=hashlib.sha256(builder.read_bytes()+(SOURCE/'song.json').read_bytes()+b''.join(
        (outputs/name).read_bytes() for name in ('analysis-song.json','music-report.json','lyric-report.json','reference-manifest.json'))).hexdigest()
    if runner.job.get('finalization_inputs_hash')==inputs_hash and (outputs/'draft.json').exists():
        song=read('draft.json')  # Keep generated IDs stable after an uncertain save.
    else:
        for name,value in (('song-map.json',source),('quality-report.json',quality),('draft.json',song),('assessment.json',assessment)):
            (outputs/name).write_text(json.dumps(value,indent=2,allow_nan=False),encoding='utf8')
        runner.job['finalization_inputs_hash']=inputs_hash; runner.save()
    result=await commit_new_song(song,runner.folder)
    (outputs/'draft.json').write_text(json.dumps(song,indent=2,allow_nan=False),encoding='utf8')
    runner.job.update(song=song,assessment=assessment,import_result=result,reviews=reviews,status='ready')
    runner.save(f"Saved a separate cloud-checked song: {assessment['corroborated_lyrics']}/69 lyric onsets and "
                f"{assessment['corroborated_chords']}/146 chord changes passed agreement checks. Remaining cues are labelled for review.")
