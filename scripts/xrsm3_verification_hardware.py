"""Phase 3: isolated full app, real ALSA, reversible silent XR18 loopback."""
import asyncio, copy, hashlib, json, math, struct, subprocess, sys, time, wave
from pathlib import Path
from urllib.request import urlopen
from aiohttp import web, ClientSession

ROOT=Path('/home/xradmin/xrsm-3/listener-verification')
CANDIDATE=ROOT/'candidate'
sys.path[:0]=[str(CANDIDATE),str(CANDIDATE/'tests')]
from studio.config import Config
from studio.web import create_app, STUDIO
from studio.routing import RoutingClient
from studio.stereo_return import TARGET, identity, write
from studio.mixer import osc_string
from studio.song_reference_store import structure
from test_songs import song

def shell(*args): return subprocess.run(args,check=True)
def usb_write(client,values):
    for p,v in values.items():
        client.sock.sendto(osc_string(p)+osc_string(',i')+struct.pack('>i',v),client.peer)
        time.sleep(.02)
    assert all(client.read(values)[p]==[v] for p,v in values.items())

async def main():
    before=json.load(urlopen('http://127.0.0.1:8080/api/status'))
    assert before['state']=='idle' and not before['armed'] and not before['active']
    assert not before['click_return_active'] and not before['stereo_return_active']
    assert not before['soundcheck']['return_available']
    host=before['console']['ip'];device=before['console']['device']
    work=ROOT/('hardware'+(sys.argv[1] if len(sys.argv)>1 else ''));work.mkdir(exist_ok=False)
    drive=work/'drive';drive.mkdir()
    source=work/'song-cloud-jobs/test/reference/reference.webm';source.parent.mkdir(parents=True)
    # Deterministic non-periodic signal makes individual source positions distinguishable.
    with wave.open(str(source),'wb') as out:
        out.setparams((2,2,48000,48*48000,'NONE','not compressed'))
        for second in range(48):
            out.writeframes(b''.join(struct.pack('<hh',*(int(2500*math.sin(2*math.pi*(173*(i/48000)+7*(i/48000)**2))),)*2)
                for i in range(second*48000,(second+1)*48000)))
    value=song();value['title']='Isolated XRSM-3 hardware verification'
    value['arrangement']['sections'][0]['bars']=32
    value['arrangement']['cues']=[{'id':'check','section_id':'intro','bar':2,'text':'Check alignment'},{'id':'check2','section_id':'intro','bar':16,'text':'Check alignment'}]
    key=hashlib.sha256(source.read_bytes()).hexdigest()
    value['audio_quality']={'source_manifest':{'audio_sha256':key,'decoded_duration_seconds':48}}
    times=[.25]
    for i in range(75): times.append(times[-1]+.45+.12*(1+math.sin(i*.31))/2)
    mapping={'audio_sha256':key,'structure_sha256':structure(value),'anchors':[
        {'seconds':t,'section_id':'intro','bar':1+i//4,'beat':1+i%4} for i,t in enumerate(times)]}
    usb={f'/routing/usb/{n}/{field}':v for n in (17,18) for field,v in [('src',n-1),('pos',2)]}
    report={'production_release':before['appliance']['current'],'checks':{},'events':[]}
    (work/'before-status.json').write_text(json.dumps(before,indent=2))
    cfg=Config(drive=drive,require_mount=False,reserve_bytes=0,minimum_minutes=1,
        socket=str(work/'engine.sock'),routing_backup=work/'routing.json',
        engine=str(CANDIDATE/'build/xr18-engine'),mixer_ip=host,host='127.0.0.1',port=8093)
    process=capture=runner=None
    with RoutingClient(host) as client:
        identity(client,device)
        original={p:v[0] for p,v in client.read(TARGET).items()}
        original_usb={p:v[0] for p,v in client.read(usb).items()}
        (work/'routing-before.json').write_text(json.dumps({'aux':original,'usb':original_usb},indent=2))
        shell('systemctl','stop','xr18-web.service','xr18-engine.service')
        try:
            quiet=dict(original)
            quiet.update({'/rtn/aux/mix/lr':0,'/rtn/aux/mix/on':0,'/rtn/aux/preamp/rtntrim':.5})
            for i in range(1,11):
                quiet[f'/rtn/aux/mix/{i:02d}/level']=0.
                quiet[f'/rtn/aux/mix/{i:02d}/grpon']=0
            write(client,quiet);usb_write(client,usb)
            with (work/'engine.log').open('w') as log:
                process=subprocess.Popen([cfg.engine,'--socket',cfg.socket],stdout=log,stderr=log)
                for _ in range(200):
                    if Path(cfg.socket).exists():break
                    await asyncio.sleep(.05)
                app=create_app(cfg);runner=web.AppRunner(app);await runner.setup()
                await web.TCPSite(runner,cfg.host,cfg.port).start()
                studio=app[STUDIO]
                async with ClientSession() as http:
                    async def api(action=None, expected=200, endpoint='songs', **payload):
                        if action:payload['action']=action
                        if action in ('reference-start','reference-prepare'):
                            payload['options']={'reference':True,'click':True,'voice':True,'reference_volume':.65,'click_volume':.6,'voice_volume':.75,'route':'mono','count_in':payload.pop('count_in','off')}
                        async with http.post('http://127.0.0.1:8093/api/'+endpoint,json=payload,headers={'X-Studio-Client':'1'}) as response:
                            data=await response.json()
                            assert response.status==expected,(response.status,data)
                            return data
                    async def position():
                        for _ in range(100):
                            p=(await api('reference-position'))['position']
                            if p and not p['pending']:return p
                            await asyncio.sleep(.05)
                        raise AssertionError('Position never settled')
                    status=await api('reference-status',song=value)
                    assert status['timing']=='missing'
                    await api('reference-start',song=value,accept_unverified=True,expected=422)
                    report['checks']['missing_map_blocks_start']=True
                    status=await api('reference-map',song=value,map=mapping)
                    assert status['timing']=='unverified'
                    source.unlink()
                    await api('reference-retain',song=value)
                    report['checks']['retained_original_survives_cache_removal']=True
                    await api('reference-start',song=value,expected=422)
                    report['checks']['unverified_requires_acknowledgement']=True
                    changed=copy.deepcopy(value);changed['arrangement']['sections'][0]['bars']+=1
                    assert (await api('reference-status',song=changed))['timing']=='missing'
                    report['checks']['edited_arrangement_invalidates_map']=True
                    prepared=await api('reference-prepare',song=value,accept_unverified=True)
                    assert not any('Check alignment' in w for w in prepared['warnings']),prepared
                    report['checks']['mapped_spoken_cue_prepared']=True
                    # One uninterrupted pass captures the actual mixed reference and mapped click.
                    with (work/'capture.log').open('w') as log2:
                        capture=subprocess.Popen(['arecord','-D','hw:XR18','-t','raw','-f','S24_3LE','-r','48000','-c','18','-d','52',str(work/'capture.raw')],stderr=log2)
                        await asyncio.sleep(.5)
                        run=await api('reference-start',song=value,accept_unverified=True)
                        rendered=list(studio.songs.reference.store.root.glob(key+'/live-reference-*.wav'))
                        assert len(rendered)==1
                        report['rendered']=str(rendered[0])
                        report['plan']=studio.songs.reference.run['plan']
                        report['live_changes']=[]
                        for when,action,change in [
                            (6,'mix',{'options':{'reference':False,'click':False,'voice':False}}),
                            (10,'mix',{'options':{'reference':True,'reference_volume':.4}}),
                            (14,'mix',{'options':{'reference_volume':.8}}),
                            (18,'mix',{'options':{'reference':False,'click':True,'click_volume':.6}}),
                            (22,'align',{'delta_seconds':.125,'bpm':value['bpm']*1.1}),
                            (30,'mix',{'options':{'reference':True,'voice':True}}),
                            (35,'save-alignment',{})]:
                            while (await position())['seconds']<when:await asyncio.sleep(.05)
                            before_change=await position()
                            # Bypass the start/prepare defaults: live changes are partial option updates.
                            await api('reference-'+action,**run,**change)
                            after_change=await position()
                            assert after_change['epoch']==before_change['epoch'] and after_change['seconds']>=before_change['seconds']
                            report['live_changes'].append({'action':action,'before':before_change,'after':after_change,'change':change})
                        report['checks']['live_mix_and_alignment_do_not_seek_audio']=True
                        report['checks']['alignment_saved_while_playing']=True
                        for _ in range(110):
                            await asyncio.sleep(.5)
                            assert not studio.engine_status.get('error'),studio.engine_status
                            assert studio.engine_status.get('xruns',0)==0,studio.engine_status
                            if studio.state=='idle':break
                        assert studio.state=='idle'
                        assert await asyncio.to_thread(capture.wait,10)==0
                    saved=await api('reference-status',song=value)
                    assert saved['alignment']['offset_seconds']==.125 and saved['alignment']['bpm']==value['bpm']*1.1
                    report['checks']['saved_alignment_reloaded']=True
                    report['adjusted_anchors']=saved['anchors']
                    report['source_anchors']=mapping['anchors']
                    # Keep only the test return, not microphone channels.
                    shell('ffmpeg','-v','error','-y','-f','s24le','-ar','48000','-ac','18','-i',str(work/'capture.raw'),'-af','pan=stereo|c0=c16|c1=c17','-c:a','pcm_s24le',str(work/'return.wav'))
                    (work/'capture.raw').unlink()
                    assert 'overrun' not in (work/'capture.log').read_text().lower()
                    report['checks']['linear_eof_and_no_xruns']=True
                    navlog=(work/'navigation-capture.log').open('w')
                    capture=subprocess.Popen(['arecord','-D','hw:XR18','-t','raw','-f','S24_3LE','-r','48000','-c','18','-d','16',str(work/'navigation.raw')],stderr=navlog)
                    await asyncio.sleep(.3)
                    run=await api('reference-start',song=value,accept_unverified=True)
                    await api(endpoint='arm',record_click=True,run_id=run['run_id'],expected=409)
                    report['checks']['recording_excluded']=True
                    adjusted=(await api('reference-status',song=value))['anchors']
                    for index in (8,3,40,1):
                        await asyncio.sleep(.3)
                        await api('reference-pause',**run)
                        p=await position();assert p['paused']
                        await asyncio.sleep(.35)
                        assert (await position())['seconds']==p['seconds']
                        target=adjusted[index]
                        await api('reference-seek',**run,**target)
                        p=await position()
                        assert p['paused'] and abs(p['seconds']-target['seconds'])<=1/48000
                        assert p['anchor']['bar']==target['bar'] and p['anchor']['beat']==target['beat']
                        report['events'].append(p)
                        resumed_at=time.monotonic()
                        await api('reference-resume',**run)
                        for _ in range(40):
                            await asyncio.sleep(.05)
                            resumed=await position()
                            if resumed['seconds']>p['seconds']:break
                        assert resumed['seconds']>p['seconds'],(p,resumed,studio.engine_status)
                        p['resume_progress_seconds']=time.monotonic()-resumed_at
                        await asyncio.sleep(.25)
                    await api('reference-stop',**run)
                    assert studio.state=='idle' and not studio.click_return.active
                    assert await asyncio.to_thread(capture.wait,20)==0
                    navlog.close()
                    shell('ffmpeg','-v','error','-y','-f','s24le','-ar','48000','-ac','18','-i',str(work/'navigation.raw'),'-af','pan=stereo|c0=c16|c1=c17','-c:a','pcm_s24le',str(work/'navigation.wav'))
                    (work/'navigation.raw').unlink()
                    assert 'overrun' not in (work/'navigation-capture.log').read_text().lower()
                    report['checks']['pause_resume_and_bidirectional_beat_bar_navigation']=True
                    report['checks']['stop_restores_return']=True
                    with (work/'count-in-capture.log').open('w') as countlog:
                        capture=subprocess.Popen(['arecord','-D','hw:XR18','-t','raw','-f','S24_3LE','-r','48000','-c','18','-d','14',str(work/'count-in.raw')],stderr=countlog)
                        await asyncio.sleep(.3)
                        run=await api('reference-start',song=value,accept_unverified=True,count_in='4')
                        await asyncio.sleep(.7)
                        p=await position();assert p['count_in'] and p['count_in']['bars']==4
                        report['count_in_initial']=p
                        report['count_in_plan']=studio.songs.reference.run['plan']
                        report['count_in_padding']=studio.songs.reference.run['padding']
                        report['count_in_alignment']=studio.songs.reference.run['alignment']
                        info=await api('reference-status',song=value)
                        await api('reference-verify-section',song=value,section_id='intro',checked=True,basis=info['verification']['basis'])
                        checked=await api('reference-status',song=value)
                        assert checked['verification']['sections']==['intro'] and checked['position']['run_id']==run['run_id']
                        await api('reference-verify-section',song=value,section_id='intro',checked=False,basis=info['verification']['basis'])
                        report['checks']['listener_check_during_playback_no_restart']=True
                        await asyncio.sleep(8)
                        p=await position();assert not p['count_in'] and p['anchor']
                        report['checks']['four_bar_count_in_enters_first_section']=True
                        await api('reference-stop',**run)
                        assert await asyncio.to_thread(capture.wait,20)==0
                    shell('ffmpeg','-v','error','-y','-f','s24le','-ar','48000','-ac','18','-i',str(work/'count-in.raw'),'-af','pan=stereo|c0=c16|c1=c17','-c:a','pcm_s24le',str(work/'count-in.wav'))
                    (work/'count-in.raw').unlink()
                    print(json.dumps(report),flush=True)
        finally:
            if runner:await runner.cleanup()
            for proc in (process,capture):
                if proc and proc.poll() is None:proc.terminate();proc.wait(timeout=10)
            for raw in (work/'capture.raw',work/'navigation.raw',work/'count-in.raw'):
                if raw.exists():
                    try:
                        shell('ffmpeg','-v','error','-y','-f','s24le','-ar','48000','-ac','18','-i',str(raw),'-af','pan=stereo|c0=c16|c1=c17','-c:a','pcm_s24le',str(raw.with_suffix('.return.wav')))
                    finally:raw.unlink()
            try:
                write(client,original);usb_write(client,original_usb)
                report['routing_restored']=all(abs(client.read(TARGET)[p][0]-v)<.0015 for p,v in original.items())
                report['usb_restored']=all(client.read(usb)[p]==[v] for p,v in original_usb.items())
            finally:
                shell('systemctl','start','xr18-engine.service','xr18-web.service')
                (work/'report.json').write_text(json.dumps(report,indent=2))

if __name__=='__main__':asyncio.run(main())

