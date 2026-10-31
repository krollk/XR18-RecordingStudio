import copy
import hashlib
import json
import asyncio
import struct
import subprocess
import wave
import pytest
from studio.service import Studio, default_mix, valid_mix
from studio.mix_groups import audio_mix
from studio.storage import StudioError
from studio.edits import EditConflict
from test_storage import saved
from test_mix_audition import payload
from studio.engine import Engine


def grouped(manifest):
    mix=default_mix(manifest)
    mix['channels'][0]['gain_db']=-20
    mix['channels'][1]['gain_db']=-10
    mix.update(groups=[{'id':'band','name':'Band','members':[1,18],'icon':'drums'}],gains={'band':6},icons={'18':'keys'})
    return mix


def test_group_balance_off_restore_headroom_and_metadata(config,fake_engine):
    s=Studio(config,fake_engine); m=saved(s.storage)
    mix=valid_mix(grouped(m),m)
    assert [c['gain_db'] for c in audio_mix(mix)['channels']]==[-14,-4]
    off=copy.deepcopy(mix);off['gains']['band']=-60
    assert all(c['mute'] for c in audio_mix(off)['channels'])
    assert off['channels']==mix['channels']
    off['gains']['band']=6
    assert audio_mix(off)==audio_mix(mix)
    loud=copy.deepcopy(mix);loud['channels'][1]['gain_db']=9;loud['gains']['band']=12
    loud=valid_mix(loud,m)
    assert loud['gains']['band']==3 and [c['gain_db'] for c in audio_mix(loud)['channels']]==[-17,12]
    changed=copy.deepcopy(mix);changed['groups'][0]['name']='Other';changed['icons']['18']='piano'
    assert s._mix_hash(changed)==s._mix_hash(mix)
    plain=default_mix(m)
    assert s._mix_hash(plain)==hashlib.sha256(json.dumps(plain,sort_keys=True).encode()).hexdigest()


@pytest.mark.parametrize('change',[
    lambda m:m['groups'][0].update(members=[1,2]),
    lambda m:m['groups'].append({'id':'dup','name':'Duplicate','members':[1],'icon':'auto'}),
    lambda m:m['gains'].update(band=float('nan')),
    lambda m:m['icons'].update({'3':'drums'}),
])
def test_invalid_group_layers_do_not_save(config,fake_engine,change):
    s=Studio(config,fake_engine);manifest=saved(s.storage);mix=grouped(manifest);change(mix)
    with pytest.raises(StudioError):valid_mix(mix,manifest)


def test_individual_off_is_distinct_from_legacy_minimum_and_mute(config,fake_engine):
    s=Studio(config,fake_engine); manifest=saved(s.storage)
    legacy=default_mix(manifest);legacy['channels'][0]['gain_db']=-60
    before_hash=s._mix_hash(legacy)
    normalized=valid_mix(legacy,manifest)
    assert not audio_mix(normalized)['channels'][0]['mute']
    assert audio_mix(normalized)['channels'][0]['gain_db']==-60
    assert s._mix_hash(normalized)==before_hash
    normalized['channels'][0]['off']=False
    assert s._mix_hash(valid_mix(normalized,manifest))==before_hash
    normalized['channels'][0]['off']=True
    changed=valid_mix(normalized,manifest)
    assert changed['channels'][0]['gain_db']==-60 and not changed['channels'][0]['mute']
    assert audio_mix(changed)['channels'][0]['mute'] and 'off' not in audio_mix(changed)['channels'][0]
    assert s._mix_hash(changed)!=before_hash
    normalized['channels'][0]['off']='yes'
    with pytest.raises(StudioError):valid_mix(normalized,manifest)


def test_off_members_do_not_limit_headroom_or_change_mute_solo(config,fake_engine):
    s=Studio(config,fake_engine); manifest=saved(s.storage);mix=grouped(manifest)
    mix['channels'][0].update(gain_db=12,off=True,solo=True)
    mix['channels'][1].update(gain_db=-10,mute=True)
    mix['gains']['band']=12;mix['restore_gains']={'band':6}
    validated=valid_mix(mix,manifest)
    assert validated['gains']['band']==12 and validated['restore_gains']['band']==12
    resolved=audio_mix(validated)
    assert resolved['channels'][0]['mute'] and resolved['channels'][0]['solo']
    assert resolved['channels'][1]['gain_db']==2 and resolved['channels'][1]['mute']
    off=copy.deepcopy(validated);off['gains']['band']=-60
    assert valid_mix(off,manifest)['restore_gains']['band']==12
    assert s._mix_hash({**validated,'restore_gains':{'band':3}})==s._mix_hash(validated)
    with pytest.raises(StudioError):valid_mix({**mix,'restore_gains':{'band':-60}},manifest)


@pytest.mark.parametrize('gain',[6,22])
async def test_groups_scoped_to_generation_history_and_render_engine(config,fake_engine,gain):
    s=Studio(config,fake_engine);manifest=saved(s.storage);saved(s.storage)
    t=s.take_detail('Rehearsal','take-0001');p=payload(t);p['mix']=grouped(manifest)
    p['mix']['channels'][0]['off']=True
    p['mix']['gains']={'band':gain}
    p['mix']['restore_gains']={'band':gain}
    result=await s.command('mix',p)
    assert s.take_detail('Rehearsal','take-0002')['mix']['groups']==[]
    assert not s.room.directory.exists()
    await s.command('play',{'session':'Rehearsal','take':'take-0001','mode':'audition'})
    call=next(v for k,v in reversed(fake_engine.calls) if k=='play')
    assert call['mix']==audio_mix(result['mix'])
    with pytest.raises(EditConflict):await s.command('mix',p)
    p.update(revision=result['mix_history']['revision'],action='undo')
    undone=await s.command('mix',p)
    assert undone['mix']['groups']==[]
    assert not undone['mix']['channels'][0].get('off',False)
    p.update(revision=undone['mix_history']['revision'],action='redo')
    redone=await s.command('mix',p)
    assert redone['mix']['groups']==result['mix']['groups']
    assert redone['mix']['channels'][0]['off'] and redone['mix']['restore_gains']=={'band':gain}
    await s.command('stop',{})
    restarted=Studio(config,fake_engine)
    assert restarted.take_detail('Rehearsal','take-0001')['mix']==redone['mix']


def test_quiet_group_reaches_mix_ceiling_and_restores(config,fake_engine):
    s=Studio(config,fake_engine); manifest=saved(s.storage); mix=grouped(manifest)
    for c in mix['channels']: c['gain_db']=-60
    mix['gains']['band']=72; mix['restore_gains']={'band':72}
    validated=valid_mix(mix,manifest)
    assert [c['gain_db'] for c in audio_mix(validated)['channels']]==[12,12]
    off=copy.deepcopy(validated); off['gains']['band']=-60
    off=valid_mix(off,manifest)
    assert off['restore_gains']['band']==72 and all(c['mute'] for c in audio_mix(off)['channels'])
    off['gains']['band']=off['restore_gains']['band']
    assert audio_mix(valid_mix(off,manifest))==audio_mix(validated)
    # The common ceiling still limits every active member.
    mix['channels'][0]['gain_db']=-59
    assert valid_mix(mix,manifest)['gains']['band']==71
    with pytest.raises(StudioError): valid_mix({**mix,'gains':{'band':73}},manifest)
    with pytest.raises(StudioError): valid_mix({**mix,'restore_gains':{'band':73}},manifest)


@pytest.mark.parametrize('rate',[44100,48000])
@pytest.mark.parametrize('gain',[-35,22])
async def test_grouped_audition_matches_render_including_deep_attenuation(config,native_process,rate,gain):
    engine=Engine(config.socket)
    tracks=[]
    for i in (1,2):
        p=config.drive/f'ch-{i:02d}.wav'
        with wave.open(str(p),'wb') as f:
            f.setparams((1,3,rate,rate,'NONE','not compressed'));f.writeframes(int(.25*8388608).to_bytes(3,'little',signed=True)*rate)
        tracks.append({'path':str(p),'outputs':[i]})
    mix={'master_db':0,'channels':[{'input':i,'gain_db':-40 if i==1 else -30,'pan':-1 if i==1 else 1,'mute':False,'solo':False} for i in (1,2)],
         'groups':[{'id':'g','name':'G','members':[1,2],'icon':'auto'}],'gains':{'g':gain}}
    resolved=audio_mix(mix)
    await engine.call('play',rate=rate,tracks=tracks,frames=rate,mix=resolved,loop={'enabled':True,'start':0,'end':.8})
    await asyncio.sleep(.15);status=await engine.call('status')
    expected=[.25*10**((-40+gain)/20),.25*10**((-30+gain)/20)]
    assert status['meters'][:16]==[0]*16 and status['meters'][16:]==pytest.approx(expected,abs=1e-8)
    job={'rate':rate,'frames':rate,'directory':str(config.drive),'mix':resolved,'output':str(config.drive/'mix.wav')}
    spec=config.drive/'render.json';spec.write_text(json.dumps(job))
    await asyncio.to_thread(subprocess.run,[config.engine,'--render',str(spec)],check=True,capture_output=True)
    result=await asyncio.to_thread(subprocess.run,['ffmpeg','-v','error','-i',job['output'],'-f','f32le','-'],check=True,capture_output=True)
    assert struct.unpack('<ff',result.stdout[:8])==pytest.approx(expected,abs=2e-7)
    mix['gains']['g']=-60
    await engine.call('mix-update',mix=audio_mix(mix));await asyncio.sleep(.2)
    assert max((await engine.call('status'))['meters'])<1e-7
    # A quiet legacy input remains finite; the new independent Off flag silences
    # just that input in both live audition and rendered stereo.
    mix['gains']['g']=0
    mix['channels'][0].update(gain_db=-60,off=True)
    mix['channels'][1]['gain_db']=-60
    resolved=audio_mix(mix)
    await engine.call('mix-update',mix=resolved);await asyncio.sleep(.2)
    expected=[0,.25*10**(-60/20)]
    assert (await engine.call('status'))['meters'][16:]==pytest.approx(expected,abs=1e-8)
    job['mix']=resolved;spec.write_text(json.dumps(job))
    await asyncio.to_thread(subprocess.run,[config.engine,'--render',str(spec)],check=True,capture_output=True)
    result=await asyncio.to_thread(subprocess.run,['ffmpeg','-v','error','-i',job['output'],'-f','f32le','-'],check=True,capture_output=True)
    assert struct.unpack('<ff',result.stdout[:8])==pytest.approx(expected,abs=2e-7)
    await engine.call('stop')

