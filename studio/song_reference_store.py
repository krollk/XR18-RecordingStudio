"""Immutable recording assets and explicit musical anchors on the recording drive."""
import hashlib
import json
import math
import os
import re
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import wave
from .storage import StudioError, atomic_json


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''): h.update(chunk)
    return h.hexdigest()


def structure(song):
    value = [song.get('meter'), song.get('pulse'),
             [(s['id'], s.get('bars'), s.get('meter')) for s in
              (song.get('arrangement') or {}).get('sections', [])]]
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def research_grid_sections(song, duration):
    """Recover the section clock used to place cues in a projected research draft."""
    from .song_playability import finite
    quality = song.get('audio_quality') or {}
    grid = quality.get('grid')
    plan = quality.get('section_plan')
    sections = (song.get('arrangement') or {}).get('sections', [])
    if (not isinstance(grid, dict) or not isinstance(plan, dict) or not sections
            or song.get('meter') != '4/4' or not finite(song.get('bpm')) or song['bpm'] != grid.get('bpm')):
        return []
    entries = plan.get('sections')
    if not isinstance(entries, list) or len(entries) != len(sections):
        return []
    cursor = 0
    previous = None
    for section, entry in zip(sections, entries):
        begin, end = section.get('start_seconds'), section.get('end_seconds')
        bars, bpm = section.get('bars'), section.get('bpm')
        if (not isinstance(entry, dict) or entry.get('id') != section['id'] or entry.get('start_index') != cursor
                or section.get('meter') != '4/4' or type(bars) is not int or bars < 1
                or section.get('bar_count') != bars or section.get('start_bar') != cursor+1
                or section.get('end_bar') != cursor+bars
                or not finite(begin) or not finite(end) or not 0 <= begin < end <= duration
                or (previous is None and begin != song.get('first_downbeat_seconds'))
                or (previous is not None and begin != previous)
                or not finite(bpm) or not 30 <= bpm <= 300 or abs(end-begin-bars*240/bpm) > .001):
            return []
        cursor += bars
        previous = end
    if cursor*4 > 20000 or previous != duration:
        return []
    return sections


def manually_counted_sections(song, manifest):
    """Map owner-supplied section counts to a retained grid for this recording."""
    from .song_playability import finite
    quality = song.get('audio_quality') or {}
    grid = quality.get('standalone_grid') or {}
    if not isinstance(grid,dict):
        return []
    edges = grid.get('boundaries')
    if (grid.get('section_mapping_available') is not False or
            not manifest.get('audio_sha256') or (quality.get('source_manifest') or {}).get('audio_sha256') != manifest['audio_sha256']
            or grid.get('audio_sha256', manifest['audio_sha256']) != manifest['audio_sha256']
            or not isinstance(edges,list) or not 2 <= len(edges) <= 5001 or not all(finite(t) for t in edges)
            or edges[0] < 0 or edges[-1] != manifest['decoded_duration_seconds']
            or any(b <= a for a,b in zip(edges,edges[1:]))):
        return []
    sections = (song.get('arrangement') or {}).get('sections',[])
    if not sections or any((s.get('meter') or song.get('meter')) != '4/4'
                           or type(s.get('bars')) is not int or s['bars'] < 1 for s in sections):
        return []
    if sum(s['bars'] for s in sections) != len(edges)-1:
        return []
    mapped = []
    cursor = 0
    for section in sections:
        end = cursor+section['bars']
        # Conflicting pre-existing source boundaries require an explicit timeline edit.
        if any(t is not None and (not finite(t) or abs(t-edge) > .35) for t,edge in (
                (section.get('start_seconds'),edges[cursor]),(section.get('end_seconds'),edges[end]))):
            return []
        mapped.append(dict(section,start_seconds=edges[cursor],end_seconds=edges[end]))
        cursor = end
    return mapped


class ReferenceStore:
    def __init__(self, storage, state):
        self.storage, self.state = storage, Path(state)
        self.root = storage.root / '.song-references'

    def asset(self, song):
        quality=song.get('audio_quality')
        manifest = quality.get('source_manifest') if isinstance(quality,dict) else None
        manifest=manifest if isinstance(manifest,dict) else {}
        key = manifest.get('audio_sha256', '')
        if not isinstance(key,str) or len(key) != 64 or any(c not in '0123456789abcdef' for c in key):
            raise StudioError('This song has no identified reference audio. Research an exact recording first.', 422)
        duration=manifest.get('decoded_duration_seconds')
        if type(duration) not in (int,float) or not math.isfinite(duration) or not 0<duration<=1800:
            raise StudioError('Reference duration is missing or invalid. Recover its original manifest.',422)
        return self.storage.safe(self.root / key), manifest

    def retain(self, song):
        self.storage.check()
        folder, manifest = self.asset(song)
        target = folder / 'reference.webm'
        if target.exists():
            if digest(target) != manifest['audio_sha256']:
                raise StudioError('Retained reference failed its fingerprint check. Original audio must be recovered.', 422)
            return folder
        for group in ('song-cloud-jobs', 'song-local-jobs', 'song-playability'):
            for source in (self.state / group).rglob('reference.webm'):
                if source.is_symlink() or source.stat().st_size > 30*1024*1024: continue
                if digest(source) != manifest['audio_sha256']: continue
                self.storage.check(self.storage.config.reserve_bytes + source.stat().st_size)
                folder.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=folder, delete=False) as temporary:
                    stage = Path(temporary.name)
                try:
                    shutil.copyfile(source, stage)
                    if digest(stage) != manifest['audio_sha256']: raise StudioError('Reference changed while copying.')
                    with stage.open('r+b') as stream: os.fsync(stream.fileno())
                    stage.replace(target)
                    atomic_json(folder / 'manifest.json', manifest)
                finally:
                    stage.unlink(missing_ok=True)
                return folder
        raise StudioError('Exact reference audio is missing. Recover the original bytes; another recording will not be substituted.', 404)

    def map_path(self, song):
        folder, _ = self.asset(song)
        workspace = song.get('_reference_workspace')
        if workspace is not None:
            if not isinstance(workspace, str) or not re.fullmatch('[a-f0-9]{32}', workspace):
                raise StudioError('Invalid song reference workspace.', 422)
            owner = hashlib.sha256(song['id'].encode()).hexdigest()
            folder = folder / 'workspaces' / owner / workspace
        return self.storage.safe(folder / ('map-' + structure(song) + '.json'))

    def validate_map(self, song, value):
        _, manifest = self.asset(song)
        if not isinstance(value, dict) or value.get('audio_sha256') != manifest['audio_sha256']:
            raise StudioError('Timing map belongs to a different recording.', 422)
        if value.get('structure_sha256') != structure(song):
            raise StudioError('Timing map does not match this arrangement. Review its section and bar assignments.', 422)
        anchors = value.get('anchors')
        if not isinstance(anchors, list) or len(anchors) > 20000:
            raise StudioError('Timing maps can contain up to 20,000 explicit beat anchors.', 422)
        from .songs import beats, METERS
        section_list=(song.get('arrangement') or {}).get('sections', [])
        sections = {s['id']: s for s in section_list}
        if len(sections)!=len(section_list): raise StudioError('Resolve duplicate section IDs before mapping reference audio.',422)
        last, positions = -1, set()
        order = {s: i for i,s in enumerate(sections)}
        previous = (-1, 0, 0)
        for a in anchors:
            if not isinstance(a, dict): raise StudioError('Invalid timing anchor.', 422)
            t, sid, bar, beat = (a.get(k) for k in ('seconds','section_id','bar','beat'))
            section = sections.get(sid)
            meter = (section or {}).get('meter') or song.get('meter')
            if (type(t) not in (int,float) or not math.isfinite(t) or not last < t < manifest['decoded_duration_seconds']
                or not section or type(bar) is not int or type(beat) is not int or meter not in METERS
                or not 1 <= bar <= (section.get('bars') or 0) or not 1 <= beat <= beats(meter, song.get('pulse','dotted'))):
                raise StudioError('Timing anchors must be ordered, in the audio, and inside valid section bars/beats.', 422)
            position = (order[sid],bar,beat)
            if position <= previous or position in positions: raise StudioError('Musical positions must be unique and ordered.',422)
            positions.add(position); previous=position; last=t
        # Importing a map is not acoustic verification.
        review=value.get('review',{})
        if not isinstance(review,dict): raise StudioError('Invalid timing review.',422)
        def text(value,limit):
            if not isinstance(value,str) or len(value)>limit: raise StudioError('Invalid timing review text.',422)
            return value
        edited = review.get('edited_grid')
        if edited is not None:
            fields = {'state', 'section_id', 'boundary_seconds', 'origin_seconds', 'calibration'}
            if (not isinstance(edited, dict) or set(edited) - {'sections'} != fields
                    or edited['state'] not in ('pending', 'provisional', 'reused')
                    or not isinstance(edited['section_id'], str) or edited['section_id'] not in sections):
                raise StudioError('Invalid edited timing span.', 422)
            if 'sections' in edited:
                states = edited['sections']
                if (not isinstance(states, dict) or set(states) - sections.keys()
                        or any(state not in ('pending', 'provisional', 'reused') for state in states.values())
                        or states.get(edited['section_id']) != edited['state']):
                    raise StudioError('Invalid recovery state for this section.', 422)
            for field in ('boundary_seconds', 'origin_seconds'):
                t = edited[field]
                if t is not None and (type(t) not in (int, float) or not 0 <= t < manifest['decoded_duration_seconds']):
                    raise StudioError('Invalid edited timing boundary.', 422)
            if edited['calibration'] is not None:
                from .reference_alignment import validate
                from .songs import tempo
                if not isinstance(edited['calibration'], dict) or edited['origin_seconds'] is None or not tempo(song.get('bpm')):
                    raise StudioError('Invalid saved calibration for the edited timing.', 422)
                edited = {**edited, 'calibration': validate(edited['calibration'], song['bpm'])}
        if len(anchors) < 2 and (not edited or edited['state'] != 'pending'):
            raise StudioError('Timing map needs at least two explicit beat anchors.', 422)
        notes=review.get('sections',[]);limitations=review.get('limitations',[]);ranges=review.get('unmapped_ranges',[])
        if not all(isinstance(v,list) for v in (notes,limitations,ranges)) or len(notes)>len(sections) or len(limitations)>100 or len(ranges)>1000:
            raise StudioError('Invalid timing review entries.',422)
        clean_notes=[];seen=set()
        for entry in notes:
            if not isinstance(entry,dict) or entry.get('section_id') not in sections or entry['section_id'] in seen:
                raise StudioError('Invalid timing review section.',422)
            seen.add(entry['section_id'])
            clean_notes.append({'section_id':entry['section_id'],'note':text(entry.get('note'),2000)})
        clean_ranges=[];end=-1
        for entry in ranges:
            if not isinstance(entry,dict): raise StudioError('Invalid unmapped range.',422)
            a,b=entry.get('start'),entry.get('end')
            if (type(a) not in (int,float) or type(b) not in (int,float) or not math.isfinite(a) or not math.isfinite(b)
                or not 0<=a<b<=manifest['decoded_duration_seconds'] or a<end):
                raise StudioError('Invalid unmapped range.',422)
            if any(a<=anchor['seconds']<b for anchor in anchors):raise StudioError('Unmapped ranges cannot contain click anchors.',422)
            clean_ranges.append({'start':a,'end':b,'reason':text(entry.get('reason'),1000)});end=b
        clean_review={'summary':text(review.get('summary',''),2000),'sections':clean_notes,
                      'limitations':[text(v,3000) for v in limitations],'unmapped_ranges':clean_ranges}
        if edited is not None:
            clean_review['edited_grid'] = edited
        return {'version':1,'audio_sha256':manifest['audio_sha256'],'structure_sha256':structure(song),
                'verified':False,'anchors':anchors,'review':clean_review}

    def retained_source(self, song):
        folder, manifest = self.asset(song)
        audio = self.storage.safe(folder / 'reference.webm')
        try:
            info = audio.stat()
        except FileNotFoundError:
            return manifest, 'missing'
        return manifest, 'retained' if stat.S_ISREG(info.st_mode) and info.st_size > 0 else 'missing'

    def status(self, song):
        try:
            manifest, asset = self.retained_source(song)
            result = {'asset': asset,
                      'audio_sha256': manifest['audio_sha256'], 'structure_sha256':structure(song),
                      'timing':'missing','anchors':[],
                      'message':'No timing map. Import recording-specific beat anchors to enable reference playback.'}
            path = self.map_path(song)
            if path.exists():
                value = self.validate_map(song, json.loads(path.read_text()))
                result.update(anchors=value['anchors'], review=value['review'])
                edited = value['review'].get('edited_grid')
                if len(value['anchors']) >= 2:
                    result.update(timing='unverified',
                        message='Unverified timing map: beat positions have not been acoustically confirmed. Gaps and the tail have no inferred clicks.')
                if edited and edited['state'] == 'pending':
                    result['message'] = 'Earlier reference beats retained. Estimate or remap the affected timing.'
            elif research_grid_sections(song, manifest['decoded_duration_seconds']) or manually_counted_sections(song,manifest):
                result['can_prepare_review'] = True
                result['message'] = 'Research timing is available. Open a section timeline to prepare the review map.'
            return result
        except (StudioError, ValueError, KeyError, OSError) as error:
            return {'asset':'unavailable','timing':'unavailable','anchors':[],'message':str(error)}

    def import_map(self, song, value):
        self.retain(song)
        checked = self.validate_map(song, value)
        path = self.map_path(song)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, checked)
        return self.status(song)

    def prepare_research_grid(self, song):
        quality = song.get('audio_quality') or {}
        if not isinstance(quality, dict) or not quality.get('source_manifest'):
            return False
        _, manifest = self.asset(song)
        if self.map_path(song).exists():
            return False
        sections = research_grid_sections(song, manifest['decoded_duration_seconds'])
        manual = not sections
        if manual:
            sections = manually_counted_sections(song,manifest)
            if not sections:
                return False
        anchors = []
        from .song_playability import finite
        evidence = quality.get('standalone_grid') if manual else quality.get('beat_anchors')
        if not isinstance(evidence,dict):
            evidence = {}
        boundaries, measured = evidence.get('boundaries'), evidence.get('bars')
        total = sum(section['bars'] for section in sections)
        if manual and measured is None:
            measured = [None]*total
        if not (isinstance(boundaries,list) and len(boundaries)==total+1 and all(finite(t) for t in boundaries)
                and all(a < b for a,b in zip(boundaries,boundaries[1:]))
                and isinstance(measured,list) and len(measured)==total):
            boundaries = measured = None
        cursor = model_bars = 0
        for section in sections:
            start, end = section['start_seconds'], section['end_seconds']
            count = section['bars']
            use_anchors = boundaries and boundaries[cursor]==start and boundaries[cursor+count]==end
            for index in range(count):
                left,right = (boundaries[cursor+index:cursor+index+2] if use_anchors else
                              (start+(end-start)*index/count,start+(end-start)*(index+1)/count))
                times = measured[cursor+index] if use_anchors else None
                if (isinstance(times,list) and len(times)==4 and all(finite(t) for t in times)
                        and times[0]==left and all(a < b for a,b in zip(times,[*times[1:],right]))):
                    model_bars += 1
                else:
                    times = [left+(right-left)*i/4 for i in range(4)]
                anchors.extend({'seconds':t,'section_id':section['id'],'bar':index+1,'beat':beat}
                               for beat,t in enumerate(times,1))
            cursor += count
        self.import_map(song, {'audio_sha256': manifest['audio_sha256'], 'structure_sha256': structure(song),
            'anchors': anchors, 'review': {
                'summary': ('Recorded downbeats assigned using the current section counts. Review each boundary.'
                            if manual else 'Estimated review grid from the research section boundaries and bar counts.'),
                'limitations': [f'{model_bars} of {total} bars use audio-model beat times. The remaining beats are interpolated. Check timing against the recording.'],
            }})
        return True

    def create_bpm_grid(self, song):
        """Explicit listening aid, never an acoustic analysis or a replacement map."""
        from .songs import beats
        if self.map_path(song).exists():
            return self.status(song)
        _, manifest = self.asset(song)
        duration = manifest['decoded_duration_seconds']
        anchors = []
        seconds = 0.0
        for section in song['arrangement']['sections']:
            bpm = section.get('bpm') or song['bpm']
            count = beats(section.get('meter') or song['meter'], song.get('pulse','dotted'))
            for bar in range(1, section['bars'] + 1):
                for beat in range(1, count + 1):
                    if seconds < duration:
                        anchors.append({'seconds':seconds,'section_id':section['id'],'bar':bar,'beat':beat})
                    seconds += 60 / bpm
        if len(anchors) < 2:
            raise StudioError('The recording or arrangement is too short for a BPM grid.',422)
        value = {'audio_sha256':manifest['audio_sha256'],'structure_sha256':structure(song),
            'anchors':anchors,'review':{
                'summary':'Estimated BPM grid, not measured from the audio. Use the reference waveform and Grid BPM to align by ear, then Save alignment.',
                'sections':[{'section_id':s['id'],'note':'Estimated from saved BPM and bar counts. This section boundary has not been verified against the recording.'} for s in song['arrangement']['sections']],
                'limitations':['Generated only for listening alignment. Tempo drift and section boundaries are unverified. Existing maps for other arrangements are preserved.'],
                'unmapped_ranges':([{'start':seconds,'end':duration,'reason':'Beyond the saved arrangement; audio only.'}] if seconds < duration else [])}}
        return self.import_map(song,value)

    def render(self, song, rate, reference=True, click=True, options=None, clips=None):
        """Pre-render bounded chunks, then use the native buffered WAV transport."""
        folder = self.retain(song)
        if not self.map_path(song).is_file():
            raise StudioError('Timing map is missing or no longer matches this arrangement. Import reviewed recording-specific anchors.',422)
        value = self.validate_map(song, json.loads(self.map_path(song).read_text()))
        from .reference_mix import mix_options, cue_events
        mix=mix_options(options if options is not None else {'reference':reference,'click':click})
        events,warnings=cue_events(song,value,clips or {}) if mix['voice'] else ([],[])
        value['playback_warnings']=warnings
        key = hashlib.sha256(json.dumps(['mix-v2',value,rate,mix,events,
            [(e['path'],digest(Path(e['path']))) for e in events]],sort_keys=True).encode()).hexdigest()
        output = folder/('play-'+key+'.wav')
        cache_manifest=output.with_suffix('.json')
        if output.exists() and cache_manifest.exists():
            try:
                if digest(output)==json.loads(cache_manifest.read_text()).get('sha256'):
                    with wave.open(str(output)) as w:
                        if w.getnchannels()==2 and w.getsampwidth()==2 and w.getframerate()==rate:
                            return output,w.getnframes(),value
            except (OSError,ValueError,wave.Error): pass  # Derived files can be regenerated from the verified original.
        import array
        from bisect import bisect_right
        duration = self.asset(song)[1]['decoded_duration_seconds']
        self.storage.check(self.storage.config.reserve_bytes + int(duration*rate*12)+1024*1024)
        with tempfile.TemporaryDirectory(dir=folder) as temporary:
            pcm=Path(temporary)/'source.wav';stage=Path(temporary)/'play.wav'
            subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(folder/'reference.webm'),
                            '-ar',str(rate),'-ac','2','-c:a','pcm_s16le',str(pcm)],check=True,timeout=120)
            anchors=[round(a['seconds']*rate) for a in value['anchors']]
            speech=[]
            for event in events:
                with wave.open(event['path']) as clip:
                    if clip.getnchannels()!=1 or clip.getsampwidth()!=2 or clip.getframerate()!=rate:
                        raise StudioError('Speech clip format does not match the reference mix.',422)
                    speech.append((round(event['seconds']*rate),array.array('h',clip.readframes(clip.getnframes()))))
            with wave.open(str(pcm)) as source, wave.open(str(stage),'wb') as target:
                frames=source.getnframes()
                if anchors[-1]>=frames: raise StudioError('Timing map extends beyond decoded audio.',422)
                target.setparams((2,2,rate,frames,'NONE','not compressed'))
                at=0
                while data:=source.readframes(4096):
                    samples=array.array('h',data)
                    active_speech=[(start,clip) for start,clip in speech if start<at+len(samples)//2 and start+len(clip)>at]
                    for i in range(len(samples)//2):
                        j=bisect_right(anchors,at+i)-1
                        elapsed=(at+i-anchors[j])/rate if j>=0 else 1
                        pulse=.2*mix['click_volume']*math.sin(2*math.pi*1760*elapsed)*math.exp(-240*elapsed) if mix['click'] and elapsed<.018 else 0
                        voice=sum(clip[at+i-start]/32768 for start,clip in active_speech if 0<=at+i-start<len(clip))*.3*mix['voice_volume']
                        mono=(samples[2*i]+samples[2*i+1])/65536
                        for ch in (0,1):
                            sample=(mono*.5*mix['reference_volume'] if mix['reference'] else 0)+pulse+voice
                            if (mix['route']=='left' and ch==1) or (mix['route']=='right' and ch==0):sample=0
                            samples[2*i+ch]=round(max(-.99,min(.99,sample))*32767)
                    target.writeframes(samples.tobytes());at+=len(samples)//2
            with stage.open('r+b') as stream: os.fsync(stream.fileno())
            stage.replace(output)
            from .storage import sync_dir
            sync_dir(folder)
            atomic_json(cache_manifest,{'sha256':digest(output),'frames':frames,'sample_rate':rate})
        return output,frames,value

    def prepare_live(self,song,rate,clips,*,source=None):
        """Decode immutable reference once; clicks and speech are mixed by the audio thread."""
        folder=self.retain(song)
        if not self.map_path(song).is_file():raise StudioError('A matching timing map is required.',422)
        mapping=self.validate_map(song,json.loads(self.map_path(song).read_text()))
        output, frames = source if source is not None else self._live_decode(song, folder, rate)
        from .reference_mix import cue_events
        events,warnings=cue_events(song,mapping,clips)
        boundaries=[a['seconds'] for a in mapping['anchors'] if a['beat']==1]
        for event in events:
            event['end_seconds']=next(t for t in boundaries if t>event['seconds'])
            event['duration_seconds']=clips[event['text']]['seconds']
        mapping['playback_warnings']=warnings
        return output,frames,mapping,{'anchors':mapping['anchors'],'cues':events}

    def _live_decode(self, song, folder, rate):
        from .timing_cache import file_stamp, read_cache, write_cache
        output=folder/f'live-reference-{rate}.wav';manifest=output.with_suffix('.json')
        expected = read_cache(manifest)
        stamp = file_stamp(output.stat()) if output.is_file() else None
        if stamp and expected.get('sha256') and (expected.get('stamp') == stamp or
                (digest(output) == expected['sha256'] and file_stamp(output.stat()) == stamp)):
            if expected.get('stamp') != stamp:
                write_cache(manifest, {'sha256': expected['sha256'], 'stamp': stamp})
        else:
            duration=self.asset(song)[1]['decoded_duration_seconds']
            self.storage.check(self.storage.config.reserve_bytes+int(duration*rate*4)+1024*1024)
            with tempfile.TemporaryDirectory(dir=folder) as temporary:
                stage=Path(temporary)/'reference.wav'
                subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(folder/'reference.webm'),'-ar',str(rate),'-ac','2','-c:a','pcm_s16le',str(stage)],check=True,timeout=120)
                with stage.open('r+b') as stream:os.fsync(stream.fileno())
                stage.replace(output)
                stamp = file_stamp(output.stat())
                atomic_json(manifest,{'sha256':digest(output),'stamp':stamp})
        with wave.open(str(output)) as audio:
            if audio.getnchannels()!=2 or audio.getsampwidth()!=2 or audio.getframerate()!=rate:raise StudioError('Invalid reference decode.',422)
            frames=audio.getnframes()
        return output, frames
