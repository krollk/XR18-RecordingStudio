"""Keep unchanged reference timing across a saved song's structure-key change."""
import copy
from . import reference_alignment as alignment,reference_verification as verification
from .song_reference_store import structure
from .storage import StudioError

def preserve(store,old,new):
    old_map=store.status(old)
    if old_map.get('timing')!='unverified':return
    try:
        if store.asset(new)[1]['audio_sha256']!=old_map['audio_sha256']:return
    except StudioError:return
    verification.migrate(store,old,old_map)
    old_saved,_=alignment.load(store,old,old_map)
    current=store.status(new)
    if current.get('timing')=='missing':
        candidate=copy.deepcopy(old_map);candidate['structure_sha256']=structure(new)
        try:store.validate_map(new,candidate)
        except StudioError:return  # No invented/reassigned beats for incompatible edits.
        current=store.import_map(new,candidate)
    if (current.get('timing')=='unverified' and old_map['anchors']==current['anchors']
        and old.get('bpm')==new.get('bpm') and not old_saved.get('stale')
        and not store.map_path(new).with_suffix('.alignment.json').exists()):
        alignment.save(store,new,current,old_saved,None)
