"""Listener sign-off, separate from arrangements, maps and listening alignment."""
import hashlib,json
from . import reference_alignment as alignment
from .storage import StudioError,atomic_json

def section_bases(song,mapping,saved):
    prefix=[];result={}
    for section in song['arrangement']['sections']:
        prefix.append({k:section.get(k) for k in ('id','bars','meter','bpm')})
        content = {key: item for key, item in section.items() if key != 'timing_checked_prefix_signature'}
        value={'audio':mapping['audio_sha256'],'section':content,'preceding_structure':prefix,
               'meter':song.get('meter'),'pulse':song.get('pulse'),'bpm':song['bpm'],
               'alignment':saved,'anchors':[a for a in mapping['anchors'] if a['section_id']==section['id']],
               'cues':[c for c in song['arrangement'].get('cues',[]) if c['section_id']==section['id']]}
        edited = (mapping.get('review') or {}).get('edited_grid')
        if edited and any(item['id'] == edited['section_id'] for item in prefix):
            value['edited_grid'] = {key: edited[key] for key in ('state', 'section_id', 'boundary_seconds')}
        result[section['id']]=hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
    return result

def record_path(store,song):
    key=hashlib.sha256(song['id'].encode()).hexdigest()
    return store.map_path(song).parent/f'map-listener-{key}.verification.json'

def records(store,song,mapping,saved):
    path=record_path(store,song)
    if path.exists():return json.loads(path.read_text()).get('sections',{})
    legacy=store.map_path(song).with_suffix('.verification.json')
    value=json.loads(legacy.read_text()) if legacy.exists() else {}
    basis={'map':alignment.fingerprint(mapping),'alignment':saved,'arrangement':song['arrangement'],'bpm':song['bpm']}
    token=hashlib.sha256(json.dumps(basis,sort_keys=True).encode()).hexdigest()
    bases=section_bases(song,mapping,saved)
    return {sid:bases[sid] for sid in value.get('sections',[]) if value.get('basis')==token and sid in bases}

def migrate(store,song,mapping):
    saved,_=alignment.load(store,song,mapping)
    path=record_path(store,song)
    if not path.exists():atomic_json(path,{'sections':records(store,song,mapping,saved),'method':'checked-by-ear'})

def status(store,song,mapping):
    if mapping.get('timing') in ('missing','unavailable'):
        try:
            path=record_path(store,song)
            prior=json.loads(path.read_text()).get('sections',{}) if path.exists() else {}
        except StudioError:prior={}
        return {'basis':'','section_bases':{},'sections':[],
                'needs_review':bool(prior),'available':False}
    saved,_=alignment.load(store,song,mapping)
    basis={'map':alignment.fingerprint(mapping),'alignment':saved,
           'arrangement':song['arrangement'],'bpm':song['bpm']}
    token=hashlib.sha256(json.dumps(basis,sort_keys=True).encode()).hexdigest()
    bases=section_bases(song,mapping,saved);value=records(store,song,mapping,saved)
    valid=[sid for sid,key in bases.items() if value.get(sid)==key]
    return {'basis':token,'section_bases':bases,'sections':valid,
            'needs_review':any(sid in bases and sid not in valid for sid in value),'available':not saved.get('stale',False)}

def check(store,song,mapping,section_id,checked,basis):
    current=status(store,song,mapping)
    if not current['available'] or basis!=current['basis']:
        raise StudioError('Alignment changed. Refresh and check this section again.',409)
    if type(checked) is not bool or section_id not in {s['id'] for s in song['arrangement']['sections']}:
        raise StudioError('Choose a section and a checked state.',400)
    saved,_=alignment.load(store,song,mapping);sections=records(store,song,mapping,saved)
    if checked:sections[section_id]=current['section_bases'][section_id]
    else:sections.pop(section_id,None)
    atomic_json(record_path(store,song),{'sections':sections,'method':'checked-by-ear'})

