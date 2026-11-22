"""Reviewable timing research against a frozen arrangement and recording."""
import asyncio
import copy
import json
import math
from uuid import uuid4
import aiohttp
from .edits import digest, EditConflict
from .storage import StudioError, atomic_json
from . import reference_alignment
from .timing_cache import matching_timing_jobs
from .song_forced_quality import assess, read_limited, tokens
from .song_cue import pair_decision


def grid(song, mapping):
    from .songs import beats
    offsets = {}; total = 0
    for section in song['arrangement']['sections']:
        count = beats(section.get('meter') or song['meter'], song.get('pulse', 'dotted'))
        offsets[section['id']] = (total, count)
        if not section.get('bars'): raise StudioError('Set all section lengths before timing research.', 422)
        total += section['bars']
    points = [(a['seconds'], offsets[a['section_id']][0] + a['bar'] - 1 +
               (a['beat'] - 1) / offsets[a['section_id']][1], 1/offsets[a['section_id']][1]) for a in mapping['anchors']]
    return offsets, points


def coordinate(seconds, points, mapping):
    if type(seconds) not in (int, float) or not math.isfinite(seconds): return None
    if any(r['start'] <= seconds < r['end'] for r in mapping.get('review', {}).get('unmapped_ranges', [])): return None
    for (a, x, pulse), (b, y, _) in zip(points, points[1:]):
        if a <= seconds < b:
            # Never bridge missing beats or recording discontinuities.
            if not 0 < y-x <= pulse+1e-8: return None
            return x + (seconds-a)/(b-a)*(y-x)
    return None


def neighbours(sections, index):
    return sections[max(0, index-1):index] + sections[index+1:index+2]


def lyric_words(text):
    return tuple(tokens(text or ''))


def saved_lyric_onset(line, section, offsets, points, mapping):
    if (line.get('timing_review') or {}).get('status') == 'unresolved':
        return None
    origin, pulses = offsets[section['id']]
    position = line.get('repair_position')
    if position is not None:
        start = position.get('start')
        return origin + start if start is not None else None
    bar, beat = line.get('start_bar'), line.get('start_beat')
    if type(bar) in (int, float) and bar >= 1 and bar == int(bar) and type(beat) in (int, float) and 1 <= beat < pulses + 1:
        source_origin = section.get('start_bar')
        source_origin = source_origin if type(source_origin) is int and source_origin > 0 else origin + 1
        return origin + bar - source_origin + (beat - 1) / pulses
    return coordinate(line.get('start_seconds'), points, mapping)


def same_lyric_onset(words, start, other_words, other_start, pulses):
    return bool(words and words == other_words and start is not None and
                other_start is not None and abs(start - other_start) <= .5 / pulses)


def proposals(song, mapping, section_id, decisions):
    offsets, points = grid(song, mapping)
    sections = song['arrangement']['sections']
    section_index = next(i for i, s in enumerate(sections) if s['id'] == section_id)
    section = sections[section_index]
    origin, _ = offsets[section_id]; rows = []
    nearby = []
    for neighbour in neighbours(sections, section_index):
        start, pulses = offsets[neighbour['id']]
        onsets = [(lyric_words(line['text']), saved_lyric_onset(line, neighbour, offsets, points, mapping))
                  for line in neighbour['lyrics']]
        nearby.append((neighbour, start, pulses, onsets))
    for index, line in enumerate(section['lyrics']):
        decision = decisions.get(index+1, {})
        start = coordinate(decision.get('start_seconds'), points, mapping)
        end = coordinate(decision.get('end_seconds'), points, mapping)
        reasons = list(decision.get('reasons', []))
        if not decision.get('accepted'): reasons.append('No stable alignment from both research windows.')
        if start is None: reasons.append('No supported reference beat at this onset.')
        elif not origin-1 <= start < origin+section['bars']:
            reasons.append('This phrase does not fit the edited section (up to one bar of pickup allowed).')
            for neighbour, neighbour_start, _, _ in nearby:
                if neighbour_start <= start < neighbour_start + neighbour['bars']:
                    reasons.append(f"The recording places this onset in {neighbour['name']}. Check the section boundary.")
        words = lyric_words(line['text'])
        for neighbour, _, pulses, onsets in nearby:
            if any(same_lyric_onset(words, start, other_words, other_start, pulses)
                   for other_words, other_start in onsets):
                reasons.append(f"A matching lyric in {neighbour['name']} has timing at this onset. Check which line belongs here.")
        if end is not None and start is not None and end <= start: reasons.append('Ending is before the onset.')
        rows.append({'kind':'lyrics', 'index':index, 'text':line['text'], 'status':'unresolved' if reasons else 'proposed',
                     'reasons':reasons, 'start_seconds':decision.get('start_seconds'), 'end_seconds':decision.get('end_seconds'),
                     'repair_position':{'start':start-origin if start is not None else None,
                                        'end':end-origin if end is not None else None}})
    for index, chord in enumerate(section.get('chords', [])):
        start = coordinate(chord.get('start_seconds'), points, mapping)
        fits = start is not None and origin <= start < origin+section['bars']
        rows.append({'kind':'chords','index':index,'text':chord['chord'], 'status':'proposed' if fits else 'unresolved',
                     'reasons':[] if fits else ['Existing chord evidence has no onset inside the edited section.'],
                     'start_seconds':chord.get('start_seconds'),
                     'repair_position':{'start':start-origin if fits else None,'end':None},
                     'basis':'Remapped existing chord timestamp; chord identity and onset were not re-analysed.'})
    return rows


def flag_overlapping_proposals(song, mapping, results):
    """Keep matching lyrics in adjacent sections from claiming the same onset."""
    offsets, _ = grid(song, mapping)
    sections = song['arrangement']['sections']
    by_id = {result['section_id']: result for result in results}
    changes = []
    for left, right in zip(sections, sections[1:]):
        left_result, right_result = by_id.get(left['id']), by_id.get(right['id'])
        if left_result is None or right_result is None:
            continue
        left_origin, left_pulses = offsets[left['id']]
        right_origin, right_pulses = offsets[right['id']]
        left_rows = [row for row in left_result.get('rows', []) if row['status'] == 'proposed']
        right_rows = [row for row in right_result.get('rows', []) if row['status'] == 'proposed']
        for a in left_rows:
            for b in right_rows:
                if same_lyric_onset(lyric_words(a['text']), left_origin + a['repair_position']['start'],
                                    lyric_words(b['text']), right_origin + b['repair_position']['start'],
                                    max(left_pulses, right_pulses)):
                    changes.extend(((a, right), (b, left)))
    for row, neighbour in changes:
        row['status'] = 'unresolved'
        reason = f"A matching proposal in {neighbour['name']} has timing at this onset. Check the section boundary."
        if reason not in row['reasons']:
            row['reasons'].append(reason)


async def research(reference, rows, bounds, folder):
    """Paired section alignment, then bounded phrase refinement for failures."""
    from .provider_credentials import runtime_token

    key = runtime_token('elevenlabs')
    folder.mkdir(parents=True,exist_ok=True)
    calls=0
    async with aiohttp.ClientSession(headers={'xi-api-key':key}, timeout=aiohttp.ClientTimeout(total=40), trust_env=False) as session:
        async def align(wanted, start, end, label):
            nonlocal calls
            if calls>=10: raise StudioError('Section research request limit reached.',422)
            calls+=1
            audio=folder/(label+'.wav')
            await excerpt(reference,audio,start,end)
            form=aiohttp.FormData()
            form.add_field('file',audio.read_bytes(),filename='reference.wav',content_type='audio/wav')
            form.add_field('text','\n'.join(r['text'] or '' for r in wanted))
            async with session.post('https://api.elevenlabs.io/v1/forced-alignment',data=form,allow_redirects=False) as response:
                raw=await read_limited(response.content)
                if response.status != 200:
                    raise StudioError(f'ElevenLabs forced alignment returned HTTP {response.status}. The saved song was preserved.', 422)
                result=json.loads(raw)
            atomic_json(folder/(label+'.json'),{'start':start,'end':end,'response':result})
            return assess(wanted,result,start,end-start,{})['lines']
        samples=[await align(rows,*bound,'section-'+str(i)) for i,bound in enumerate(bounds)]
        decisions={row['line_number']:pair_decision(row,a,b,bounds[0],bounds[1]) for row,a,b in zip(rows,*samples)}
        for index,row in enumerate(rows):
            if decisions[row['line_number']]['accepted'] or calls>=10: continue
            guesses=[sample[index].get('start_seconds') for sample in samples]
            if not all(type(t) in (int,float) and math.isfinite(t) for t in guesses) or abs(guesses[0]-guesses[1])>.3: continue
            onset=sum(guesses)/2
            following=[sample[index+1].get('start_seconds') for sample in samples] if index+1<len(rows) else []
            next_onset=min((t for t in following if type(t) in (int,float) and t>onset+.5),default=onset+9)
            end=min(bounds[0][1],next_onset-.12,onset+9)
            for abbreviated in (False,True):
                if calls+2>10 or end-onset<.4: break
                words=tokens(row['text'])
                if abbreviated and len(words)<6: break
                wanted={**row,'text':' '.join(words[:6])} if abbreviated else row
                windows=[(max(bounds[0][0],onset-1.2),end),(max(bounds[1][0],onset-1.6),min(bounds[1][1],end+.25))]
                q=[(await align([wanted],*w,f'phrase-{index}-{abbreviated}-{n}'))[0] for n,w in enumerate(windows)]
                d=pair_decision(row,q[0],q[1],windows[0],windows[1],abbreviated)
                if d['accepted']:
                    if abbreviated:d.update(end_seconds=None,scope='line onset',ending_measured=False)
                    d['refinement']='phrase onset' if abbreviated else 'phrase boundaries'
                    decisions[row['line_number']]=d;break
        atomic_json(folder/'decisions.json',decisions)
        return decisions


async def excerpt(reference,audio,start,end):
    proc=await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-v','error','-y','-ss',str(start),'-i',str(reference),
        '-t',str(end-start),'-ac','1','-ar','16000','-c:a','pcm_s16le',str(audio),stderr=asyncio.subprocess.PIPE)
    try: await asyncio.wait_for(proc.communicate(),30)
    except BaseException:
        if proc.returncode is None:proc.kill();await proc.wait()
        raise
    if proc.returncode:raise StudioError('Reference excerpt conversion failed.',422)


async def research_chords(reference,song,mapping,section_id,folder):
    from pathlib import Path
    section=next(s for s in song['arrangement']['sections'] if s['id']==section_id)
    offsets,points=grid(song,mapping);origin,count=offsets[section_id]
    anchors=[a for a in mapping['anchors'] if a['section_id']==section_id]
    start=anchors[0]['seconds']
    following=next((a['seconds'] for a in mapping['anchors'] if a['seconds']>anchors[-1]['seconds']),None)
    if following is None:raise StudioError('No reference anchor closes this section; chord research cannot infer its ending.',422)
    end=following
    if end-start>150:raise StudioError('Chord research section exceeds 150 seconds.',422)
    folder.mkdir(parents=True,exist_ok=True)
    audio=folder/'chords.wav';await excerpt(reference,audio,start,end)
    options={'reference_sha256':mapping['audio_sha256'],'grid':[a['seconds']-start for a in anchors]+[end-start]}
    atomic_json(folder/'chord-options.json',options)
    interpreter=Path('/opt/xr18-studio/song-audio-venv/bin/python')
    if not interpreter.exists():raise StudioError('Local audio research worker is not installed.',503)
    # The service has no writable home and the audio environment is immutable.
    # Numba needs an explicit cache in our writable state directory.
    cache=folder.parent.parent/'numba-cache';cache.mkdir(exist_ok=True)
    proc=await asyncio.create_subprocess_exec(str(interpreter),'-B',str(Path(__file__).with_name('timing_audio_worker.py')),str(audio),str(folder/'chords.json'),str(folder/'chord-options.json'),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,
        env={**__import__('os').environ,'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','NUMBA_NUM_THREADS':'1','NUMBA_CACHE_DIR':str(cache.resolve())})
    try:_,worker_error=await asyncio.wait_for(proc.communicate(),240)
    except BaseException:
        if proc.returncode is None:proc.kill();await proc.wait()
        raise
    if proc.returncode:
        atomic_json(folder/'chord-worker-error.json',{'error':worker_error.decode(errors='replace')[-8000:]})
        raise StudioError('Local acoustic chord analysis failed; existing chords are preserved.',422)
    output=json.loads((folder/'chords.json').read_text());chart=[];unresolved=[]
    for event in output['chord_segments']:
        t=start+event['start_time'];position=coordinate(t,points,mapping)
        finish=coordinate(min(end-1e-5,start+event['end_time']),points,mapping)
        if not event['supported'] or position is None or finish is None:
            unresolved.append({'start_seconds':t,'end_seconds':start+event['end_time'],'candidate':event['chord'],'reason':'Harmonic measurements disagree or lack a clear chord; review this audio passage.'});continue
        relative=position-origin;ending=finish-origin
        if not 0<=relative<section['bars']:continue
        chart.append({'chord':event['chord'].replace(':maj','').replace(':min','m'),'bar':math.floor(relative)+1,'beat':1+(relative%1)*count,
            'start_seconds':t,'duration_beats':(ending-relative)*count,'timing_basis':'estimated','source_url':None,
            'repair_position':{'start':relative,'end':ending}})
    return {'events':chart,'unresolved':unresolved,'beat_check':output['beat_check'],
        'basis':'Fresh harmonic analysis of the synced recording. A 5 suffix indicates a root/fifth estimate with unresolved major/minor quality. Inversions and extensions need listening review.'}


class TimingRepair:
    def __init__(self, songs):
        self.songs = songs
        self.root = songs.studio.config.routing_backup.parent / 'timing-repairs'
        self.tasks = {}

    def path(self, identifier):
        if not isinstance(identifier, str) or len(identifier) != 32 or any(c not in '0123456789abcdef' for c in identifier):
            raise StudioError('Invalid timing research ID.', 400)
        return self.root / identifier

    def read(self, identifier):
        path = self.path(identifier) / 'job.json'
        if not path.exists(): raise StudioError('Timing research not found.', 404)
        job = json.loads(path.read_text())
        if job['status'] == 'running' and identifier not in self.tasks:
            job.update(status='interrupted', message='Research was interrupted. The saved song is unchanged.')
        return job

    def context(self, song):
        store = self.songs.reference.store
        mapping = store.status(song)
        if mapping.get('timing') != 'unverified': raise StudioError('Prepare the retained reference timing map first.', 422)
        if mapping.get('asset') != 'retained': raise StudioError('Retain the exact reference recording before timing research.', 422)
        alignment, _ = reference_alignment.load(store, song, mapping)
        if alignment.get('stale'): raise StudioError('Review the stale reference alignment first.', 409)
        return reference_alignment.adjusted(mapping, alignment, song['bpm'])

    async def run(self, job):
        path = self.path(job['id'])
        try:
            song=job['song'];store=self.songs.reference.store
            folder=await asyncio.to_thread(store.retain,song)
            duration=store.asset(song)[1]['decoded_duration_seconds']
            results=[]
            for sid in job.get('section_ids',[job.get('section_id')]):
                section=next(s for s in song['arrangement']['sections'] if s['id']==sid)
                job['message']='Researching '+section['name']+' against the synced recording.'
                atomic_json(path/'job.json',job)
                anchors=job['mapping']['anchors'];selected=[a for a in anchors if a['section_id']==sid]
                if len(selected)<2:
                    results.append({'section_id':sid,'name':section['name'],'error':'No supported reference anchors for this section. Review the reference mapping.'});continue
                start=max(0,selected[0]['seconds']-3);end=min(duration,selected[-1]['seconds']+16)
                if end-start>150:
                    results.append({'section_id':sid,'name':section['name'],'error':'This section is too long for bounded research.'});continue
                work=path/digest(sid);work.mkdir(exist_ok=True)
                lines=[{'text':line['text'] or '', 'line_number':i+1} for i,line in enumerate(section['lyrics'])]
                result={'section_id':sid,'name':section['name'],'rows':[]}
                if any(r['text'].strip() for r in lines):
                    try:
                        decisions=await research(folder/'reference.webm',lines,[(start,end),(max(0,start-.7),min(duration,end+.7))],work)
                        result['rows']=[r for r in proposals(song,job['mapping'],sid,decisions) if r['kind']=='lyrics']
                    except Exception as error:
                        result['lyric_error']=str(error) if isinstance(error,StudioError) else 'Lyric analysis failed; existing evidence preserved.'
                job['message']='Analysing chord changes in '+section['name']+'.'
                atomic_json(path/'job.json',job)
                try:result['chords']=await research_chords(folder/'reference.webm',song,job['mapping'],sid,work)
                except Exception as error:result['chord_error']=str(error) if isinstance(error,StudioError) else 'Chord analysis failed; existing chords preserved.'
                results.append(result)
            if len(results) > 1:
                flag_overlapping_proposals(song, job['mapping'], results)
            job.update(status='ready',sections=results,rows=[{**r,'section_id':section['section_id'],'section_name':section['name']} for section in results for r in section.get('rows',[])],
                       message='Research complete. Review the proposed corrections; the saved arrangement is unchanged.')
        except asyncio.CancelledError:
            job.update(status='cancelled', message='Research cancelled. Saved song unchanged.')
        except Exception as error:
            job.update(status='failed', message=str(error) if isinstance(error, StudioError) else 'Timing research failed. Saved song unchanged.')
        finally:
            atomic_json(path/'job.json', job)
            self.tasks.pop(job['id'], None)

    def timeline_bounds(self, song, segments):
        metadata = self.songs.reference.store.asset(song)[1]
        beginning = max(0, segments[0]['start'] - .5)
        ending = min(metadata['decoded_duration_seconds'], segments[-1]['end'] + .5)
        if not 0 < ending-beginning <= 150:
            raise StudioError('The review timeline must fit within 150 seconds of retained audio.', 422)
        return beginning, ending

    def ready_job(self, payload, current):
        job = self.read(payload.get('id'))
        if payload.get('revision') != current['revision'] or job['status'] != 'ready' or job['revision'] != current['revision']:
            raise EditConflict()
        song = next((s for s in current['value']['songs'] if s['id'] == job['song']['id']), None)
        if song != job['song'] or digest(self.context(song)) != digest(job['mapping']):
            raise EditConflict()
        return job, song

    async def timeline_data(self, job, song, section_id, *, saved_only=False):
        from .timing_timeline import model, peaks, review_peaks
        data = model(job, section_id, saved_only=saved_only)
        store = self.songs.reference.store
        beginning, ending = self.timeline_bounds(song, data['segments'])
        clip_id = digest({'timeline': data['section_id'], 'mapping': job['mapping'], 'start': beginning, 'end': ending})
        clip = self.path(job['id']) / ('review-' + clip_id + '.wav')
        values = None
        if not clip.exists():
            reference = await asyncio.to_thread(store.retain, song)
            pending = clip.with_suffix('.pending.wav')
            try:
                await excerpt(reference/'reference.webm', pending, beginning, ending)
                values = await asyncio.to_thread(peaks, pending)
                pending.replace(clip)
            finally:
                pending.unlink(missing_ok=True)
        return {**data, 'audio': f"/api/timing-review-audio/{job['id']}/{clip_id}",
                'start_seconds': beginning, 'end_seconds': ending,
                'peaks': await asyncio.to_thread(review_peaks, clip, values)}

    async def command(self, payload):
        action = payload['action']
        if action == 'timing-repair-inspect':
            from .songs import check_record
            from .timing_health import health
            song=check_record(copy.deepcopy(payload.get('song')))
            section_id = payload.get('section_id')
            if 'section_id' in payload and not any(
                section['id'] == section_id for section in (song.get('arrangement') or {}).get('sections', [])
            ):
                raise StudioError('Choose a section in this song.', 422)
            current=self.songs.document.read()
            latest=None
            if self.root.exists():
                for path in sorted(self.root.glob('*/job.json'),key=lambda p:p.stat().st_mtime,reverse=True):
                    job=self.read(path.parent.name)
                    if (job.get('version')==2 and job['song']['id']==song['id'] and
                        (section_id is None or section_id in job.get('section_ids', []))):
                        latest={**job,'stale':job['revision']!=current['revision'] or job['song']!=song};break
            return {**health(song),'latest':latest}
        if action == 'timing-repair-status':
            job=self.read(payload.get('id'))
            return {**job,'stale':job['revision']!=self.songs.document.read()['revision']}
        if action == 'timing-repair-cancel':
            job = self.read(payload.get('id')); task = self.tasks.get(job['id'])
            if task:
                task.cancel()
                try: await task
                except asyncio.CancelledError: pass
                self.tasks.pop(job['id'], None)
                job.update(status='cancelled', message='Research cancelled. Saved song unchanged.')
                atomic_json(self.path(job['id'])/'job.json', job)
            elif job['status'] == 'ready':
                job.update(status='cancelled', message='Candidate rejected. Saved song unchanged.')
                atomic_json(self.path(job['id'])/'job.json', job)
            return self.read(job['id'])
        async with self.songs.studio.lock:
            self.songs.studio._require_idle()
            current = self.songs.document.read()
            if payload.get('revision') != current['revision']: raise EditConflict()
            if action == 'timing-repair-timeline-open':
                song = next((s for s in current['value']['songs'] if s['id'] == payload.get('song_id')), None)
                sid = payload.get('section_id')
                if song is None: raise StudioError('Save the song before opening its timeline.', 404)
                if not any(s['id'] == sid for s in (song.get('arrangement') or {}).get('sections', [])):
                    raise StudioError('Choose a section in this song.', 422)
                store = self.songs.reference.store
                if (song.get('audio_quality') or {}).get('section_plan'):
                    await asyncio.to_thread(store.prepare_research_grid, song)
                mapping = self.context(song)
                # Reuse current evidence (and its browser draft) where available.
                # Opening a clean section requires no research/provider request.
                candidates = await asyncio.to_thread(
                    matching_timing_jobs, self.root, song['id'], sid, current['revision'],
                )
                for identifier in candidates:
                    try:
                        previous = self.read(identifier)
                        matches = (
                            previous.get('version') == 2 and previous.get('status') == 'ready'
                            and sid in previous.get('section_ids', [])
                            and previous.get('revision') == current['revision']
                            and previous.get('song') == song
                            and digest(previous.get('mapping')) == digest(mapping)
                        )
                    except (OSError, ValueError, StudioError, KeyError, TypeError, AttributeError):
                        continue
                    if matches:
                        job = previous
                        break
                else:
                    job = {'id': uuid4().hex, 'version': 2, 'status': 'ready', 'manual_timeline': True,
                           'song': copy.deepcopy(song), 'mapping': mapping, 'revision': current['revision'],
                           'section_ids': [sid], 'sections': [], 'message': 'Edit the saved section against its recording.'}
                    from .timing_timeline import section_grid
                    section_grid(job, sid)
                    path = self.path(job['id'])
                    path.mkdir(parents=True)
                    atomic_json(path/'job.json', job)
                if payload.get('include_timeline') is True:
                    saved_only = payload.get('view') == 'saved'
                    response = {
                        'id': job['id'], 'status': job['status'], 'section_ids': job['section_ids'],
                        'timeline': await self.timeline_data(job, song, sid, saved_only=saved_only),
                    }
                    if saved_only:
                        from .timing_timeline import model
                        response['has_research'] = any(row['section_id'] == sid for row in job['sections'])
                        if response['has_research']:
                            prior = model(job, sid)
                            response['legacy_draft_baseline'] = {lane: prior[lane] for lane in ('chords', 'lyrics')}
                    return response
                return job
            if action == 'timing-repair-start':
                if self.tasks: raise StudioError('Timing research is already running.', 409)
                song = next((s for s in current['value']['songs'] if s['id'] == payload.get('song_id')), None)
                if song is None: raise StudioError('Save the song first.', 404)
                from .timing_health import health
                requested=payload.get('section_ids')
                if requested is None: requested=[payload['section_id']] if payload.get('section_id') else health(song)['affected_ids']
                valid={s['id'] for s in song['arrangement']['sections']}
                if not isinstance(requested,list) or not 1<=len(requested)<=32 or any(not isinstance(s,str) or s not in valid for s in requested):
                    raise StudioError('Choose 1-32 affected sections.',422)
                requested=list(dict.fromkeys(requested))
                mapping=self.context(song)
                job={'id':uuid4().hex,'version':2,'status':'running','song':copy.deepcopy(song),'revision':current['revision'],
                     'section_ids':requested,'mapping':mapping,'message':'Researching affected sections; your arrangement is frozen.'}
                path = self.path(job['id']); path.mkdir(parents=True)
                atomic_json(path/'job.json', job)
                self.tasks[job['id']] = asyncio.create_task(self.run(job))
                return job
            if action not in ('timing-repair-apply','timing-repair-review','timing-repair-listen','timing-repair-apply-selected', 'timing-repair-timeline', 'timing-repair-timeline-apply'): raise StudioError('Unknown timing research operation.', 400)
            job, song = self.ready_job(payload, current)
            if action == 'timing-repair-timeline':
                if payload.get('view') == 'preview':
                    from .timing_timeline import research_preview
                    return research_preview(job, payload.get('section_id'))
                return await self.timeline_data(job, song, payload.get('section_id'),
                                                saved_only=payload.get('view') == 'saved')
            if action == 'timing-repair-timeline-apply':
                from .timing_timeline import apply, model
                from .timing_review import items
                from .songs import check_record
                self.songs.studio.storage.check()
                sid = apply(job, song, payload)
                check_record(song)
                lanes = [lane for lane in ('chords', 'lyrics') if payload.get(lane) is not None]
                from .timing_health import accept_lanes
                section = next(row for row in song['arrangement']['sections'] if row['id'] == sid)
                accept_lanes(section, lanes)
                updated = await asyncio.to_thread(self.songs.versions.minor, current, song, sid, lanes)
                job.setdefault('original_song', copy.deepcopy(job['song']))
                job['song'] = copy.deepcopy(song)
                job['revision'] = updated['revision']
                # Retire only evidence in the accepted lane, preventing an old
                # per-item proposal from overwriting this human correction.
                accepted = [k for k, (r, kind, _, _) in items(job).items() if r['section_id'] == sid and
                            payload.get('lyrics' if kind == 'lyric' else 'chords') is not None]
                job['applied'] = list(dict.fromkeys(job.get('applied', []) + accepted))
                job['timeline_applied'] = list(dict.fromkeys(job.get('timeline_applied', []) + [sid]))
                job.setdefault('timeline_history', []).append({'section_id': sid, 'revision': updated['revision'],
                    'chords': payload.get('chords') is not None, 'lyrics': payload.get('lyrics') is not None})
                job['message'] = 'Listening review applied and added to Version history.'
                await asyncio.to_thread(atomic_json, self.path(job['id'])/'job.json', job)
                library = await asyncio.to_thread(self.songs.read)
                if payload.get('include_timeline'):
                    return {'library': library, 'timeline': model(job, sid, saved_only=payload.get('view') == 'saved')}
                return library
            if action != 'timing-repair-apply':
                from .timing_review import items, apply_selected
                evidence=items(job);key=payload.get('item')
                if action in ('timing-repair-review','timing-repair-listen'):
                    if key not in evidence:raise StudioError('Unknown proposed change.',422)
                    result,kind,row,supported=evidence[key]
                    if action=='timing-repair-review':
                        choice=payload.get('choice')
                        if choice not in ('accept','defer','pending') or (choice=='accept' and not supported):raise StudioError('Uncertain changes must remain for review.',422)
                        if key in job.get('applied',[]):raise StudioError('This change has already been applied.',409)
                        job.setdefault('choices',{})[key]=choice
                        atomic_json(self.path(job['id'])/'job.json',job)
                        return job
                    start=row.get('start_seconds')
                    if start is None:raise StudioError('No recording position is available for this change.',422)
                    store=self.songs.reference.store
                    reference=await asyncio.to_thread(store.retain,song)
                    metadata=store.asset(song)[1]
                    clip_id=digest(key)
                    clip=self.path(job['id'])/('review-'+clip_id+'.wav')
                    beginning=max(0,start-1.5)
                    ending=min(metadata['decoded_duration_seconds'],max(start+3,min(row.get('end_seconds') or start+6,start+12)))
                    await excerpt(reference/'reference.webm',clip,beginning,ending)
                    return {'audio':f"/api/timing-review-audio/{job['id']}/{clip_id}",'start_seconds':beginning,'onset_seconds':start}
                self.songs.studio.storage.check()
                selected=apply_selected(job,song)
                from .songs import check_record
                check_record(song)
                updated=await asyncio.to_thread(self.songs.versions.commit,current,label='Apply accepted timing changes')
                job.setdefault('original_song',copy.deepcopy(job['song']))
                job['song']=copy.deepcopy(song);job['revision']=updated['revision']
                job['applied']=job.get('applied',[])+selected
                job['message']='Accepted changes applied. Remaining proposals are still available for review.'
                atomic_json(self.path(job['id'])/'job.json',job)
                return self.songs.read()
            self.songs.studio.storage.check()
            if job.get('version')==2:
                raise StudioError('Reload the review panel and use Apply accepted changes. Whole-batch acceptance is disabled.',409)
            else:
                section = next(s for s in song['arrangement']['sections'] if s['id'] == job['section_id'])
                for row in job['rows']:
                    item = section[row['kind']][row['index']]
                    item['repair_position'] = row['repair_position'] if row['status'] == 'proposed' else {'start':None,'end':None}
                    item['timing_review'] = {'status':row['status'],'reasons':row['reasons'],'job_id':job['id']}
                    if row['status'] == 'proposed':
                        item['start_seconds'] = row['start_seconds']
                        if row['kind'] == 'lyrics': item['end_seconds'] = row.get('end_seconds')
            from .songs import check_record
            check_record(song)
            await asyncio.to_thread(self.songs.versions.commit, current, label='Accept reviewed timing corrections')
            return self.songs.read()
