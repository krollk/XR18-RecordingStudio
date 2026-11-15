"""Exercise the staged review backend on a private copy of Whisky, not the live library."""
import asyncio,base64,copy,hashlib,io,json,sys,wave
from pathlib import Path
from types import SimpleNamespace
ROOT=Path('/home/xradmin/xrsm-5-v22-deploy')
sys.path.insert(0,str(ROOT/'candidate'))
from studio.edits import Document
from studio.storage import atomic_json
from studio.timing_repair import TimingRepair
from studio.timing_review import items
from studio.web import timing_review_audio, boundaries, STUDIO
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer

async def main():
    source=Path('/home/xradmin/xrsm-5-v2-audio/whiskey.webm')
    evidence=json.loads(Path('/home/xradmin/xrsm-5-v2-deploy/app-validation.json').read_text())['research']['latest']
    assert hashlib.sha256(source.read_bytes()).hexdigest()==evidence['mapping']['audio_sha256']
    root=ROOT/'review-test';root.mkdir(exist_ok=True)
    reference=root/'reference.webm'
    if not reference.exists():reference.symlink_to(source)
    document=Document(root/'songs.json',{'version':1,'songs':[copy.deepcopy(evidence['song'])]})
    studio=SimpleNamespace(lock=asyncio.Lock(),_require_idle=lambda:None,config=SimpleNamespace(routing_backup=root/'state'/'routing.json'),storage=SimpleNamespace(check=lambda:None))
    store=SimpleNamespace(retain=lambda song:root,asset=lambda song:(root,song['audio_quality']['source_manifest']))
    repair=TimingRepair(SimpleNamespace(studio=studio,document=document,read=document.read,reference=SimpleNamespace(store=store)))
    repair.context=lambda song:evidence['mapping']
    evidence['revision']=document.read()['revision'];repair.path(evidence['id']).mkdir(parents=True,exist_ok=True)
    atomic_json(repair.path(evidence['id'])/'job.json',evidence)
    before=document.read();results=[]
    app=web.Application(middlewares=[boundaries]);app[STUDIO]=SimpleNamespace(songs=SimpleNamespace(timing_repair=repair))
    app.router.add_get('/api/timing-review-audio/{identifier}/{clip}',timing_review_audio)
    client=TestClient(TestServer(app));await client.start_server()
    for name in ('Verse 3','Chorus 2'):
        for kind in ('lyric','chord','uncertain'):
            key,(_,_,row,_) = next((k,v) for k,v in items(evidence).items() if v[0]['name']==name and v[1]==kind and v[2].get('start_seconds') is not None)
            reply=await repair.command({'action':'timing-repair-listen','id':evidence['id'],'item':key,'revision':before['revision']})
            response=await client.get(reply['audio']);assert response.status==200
            assert response.headers['Content-Type']=='audio/wav'
            assert "media-src 'self'" in response.headers['Content-Security-Policy']
            raw=await response.read();
            ranged=await client.get(reply['audio'],headers={'Range':'bytes=0-43'});assert ranged.status==206 and len(await ranged.read())==44
            (root/(name.replace(' ','-')+'-'+kind+'.wav')).write_bytes(raw)
            with wave.open(io.BytesIO(raw)) as wav:
                duration=wav.getnframes()/wav.getframerate()
                assert wav.getnchannels()==1 and 3<=duration<=13.51
                assert reply['onset_seconds']==row['start_seconds']
                assert abs(reply['onset_seconds']-reply['start_seconds']-1.5)<.001
            results.append({'section':name,'kind':kind,'start':reply['start_seconds'],'onset':reply['onset_seconds'],'duration':duration})
    await client.close()
    assert document.read()==before
    assert repair.read(evidence['id'])==evidence
    report={'clips':results,'test_library_unchanged':True,'candidate_unchanged':True}
    (ROOT/'listen-validation.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
asyncio.run(main())
