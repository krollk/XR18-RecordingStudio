import copy
import importlib.util
from pathlib import Path

import pytest

spec=importlib.util.spec_from_file_location('cloud_finalize',Path(__file__).parents[1]/'scripts/song_cloud_finalize.py')
module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)


class Library:
    def __init__(self):
        self.songs=[{'id':'original','title':'Unchanged original'}]
        self.revision=1
        self.saves=0
        self.conflict=False
    async def api(self,payload):
        if payload['action']=='import': return {'songs':copy.deepcopy(payload['document']['songs'])}
        if payload['action']=='read': return {'songs':copy.deepcopy(self.songs),'revision':self.revision}
        assert payload['action']=='save'
        self.saves+=1
        if self.conflict:
            self.conflict=False
            self.songs.append({'id':'concurrent','title':'User addition'})
            self.revision+=1
            raise module.LibraryConflict()
        assert payload['revision']==self.revision
        self.songs=copy.deepcopy(payload['songs']); self.revision+=1
        return {'songs':copy.deepcopy(self.songs),'revision':self.revision}


async def test_new_cloud_version_preserves_original_and_is_idempotent(tmp_path):
    library=Library()
    song={'id':'cloud-job','title':'New measured version'}
    result=await module.commit_new_song(song,tmp_path,library.api)
    assert result['original_songs_preserved']
    assert library.songs==[{'id':'original','title':'Unchanged original'},song]
    assert (await module.commit_new_song(song,tmp_path,library.api))['already_saved']
    assert library.saves==1


async def test_concurrent_user_addition_survives_revision_retry(tmp_path):
    library=Library(); library.conflict=True
    await module.commit_new_song({'id':'cloud-job','title':'New'},tmp_path,library.api)
    assert [s['id'] for s in library.songs]==['original','concurrent','cloud-job']


async def test_ambiguous_save_is_not_replayed(tmp_path):
    library=Library()
    async def api(payload):
        result=await library.api(payload)
        if payload['action']=='save': raise TimeoutError('Reply lost after save')
        return result
    song={'id':'cloud-job','title':'New'}
    with pytest.raises(TimeoutError): await module.commit_new_song(song,tmp_path,api)
    assert library.saves==1
    assert (await module.commit_new_song(song,tmp_path,library.api))['already_saved']
    assert library.saves==1


async def test_colliding_song_id_never_overwrites_existing_song(tmp_path):
    library=Library()
    with pytest.raises(ValueError,match='nothing overwritten'):
        await module.commit_new_song({'id':'original','title':'Replacement'},tmp_path,library.api)
    assert library.saves==0
