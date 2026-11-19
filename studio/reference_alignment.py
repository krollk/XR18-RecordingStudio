"""Explicit, revision-checked listening alignment; never edits the song arrangement."""
import hashlib,json,math
from .storage import StudioError,atomic_json

def fingerprint(mapping):
    return hashlib.sha256(json.dumps([mapping['audio_sha256'],mapping['structure_sha256'],mapping['anchors']],sort_keys=True).encode()).hexdigest()

def validate(value,base):
    offset=value.get('offset_seconds',0);bpm=value.get('bpm',base)
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in (offset,bpm)) or not -120<=offset<=120 or not base/2<=bpm<=base*2:
        raise StudioError('Use an offset within 120 seconds and BPM between half and twice the original tempo.',422)
    return {'offset_seconds':offset,'bpm':bpm}

def load(store,song,mapping):
    base=song['bpm']
    if type(base) not in (int,float) or not math.isfinite(base) or base<=0:raise StudioError('Set a valid song BPM before aligning the reference.',422)
    path=store.map_path(song).with_suffix('.alignment.json');key=fingerprint(mapping)
    default={'offset_seconds':0,'bpm':base}
    if not path.exists():return default,None
    raw=path.read_bytes();value=json.loads(raw)
    revision=hashlib.sha256(raw).hexdigest()
    if value.get('map_sha256')!=key or value.get('base_bpm')!=base:return {**default,'stale':True},revision
    return validate(value,base),revision

def save(store,song,mapping,value,revision):
    path=store.map_path(song).with_suffix('.alignment.json')
    actual=hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
    if actual!=revision:raise StudioError('Saved alignment changed in another session. Revert to reload it before saving.',409)
    current=store.status(song)
    if current.get('timing')!='unverified' or fingerprint(current)!=fingerprint(mapping):
        raise StudioError('The timing map changed. Restart playback before saving alignment.',409)
    atomic_json(path,{**validate(value,song['bpm']),'base_bpm':song['bpm'],'map_sha256':fingerprint(mapping),'basis':'user-listening-adjustment','verified':False})
    return load(store,song,mapping)

def adjusted(mapping,alignment,base):
    origin=mapping['anchors'][0]['seconds'];scale=base/alignment['bpm'];offset=alignment['offset_seconds']
    def time(t):return origin+(t-origin)*scale+offset
    return {**mapping,'anchors':[{**a,'seconds':time(a['seconds'])} for a in mapping['anchors']],
        'review':{**mapping.get('review',{}),'unmapped_ranges':[
            {**r,'start':time(r['start']),'end':time(r['end'])} for r in mapping.get('review',{}).get('unmapped_ranges',[])]}}

def settings(options,alignment,base):
    from .reference_stems import STEMS
    return {'offset_seconds':alignment['offset_seconds'],'tempo_scale':base/alignment['bpm'],
        'stem_mode': options.get('reference_source', 'master') == 'stems',
        'stem_gains': [options.get('stems', {}).get(k, {}).get('volume', 1.) if
                       options.get('stems', {}).get(k, {}).get('enabled', True) else 0 for k in STEMS],
        **{k+'_gain':options[k+'_volume'] if options[k] else 0 for k in ('reference','click','voice')},
        'route':{'mono':0,'left':1,'right':2}[options['route']]}
