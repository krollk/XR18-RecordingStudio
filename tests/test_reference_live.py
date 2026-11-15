import asyncio,os,subprocess,wave,json
from pathlib import Path
import pytest
from studio.engine import Engine

def test_native_mixer_offsets_tempo_and_live_gains(tmp_path):
    if os.name!='posix':pytest.skip('Linux native mixer')
    header=(Path(__file__).parents[1]/'engine/reference_timeline.h').resolve()
    source=tmp_path/'check.cpp';binary=tmp_path/'check'
    source.write_text('#include "'+str(header)+'"\n'+r'''
#include <cassert>
#include <array>
int main(){
  ReferenceTimeline grid;grid.beats={.1,.3,.5};grid.downbeats={true,false,true};grid.duration=2;
  grid.cues.push_back({.3,.5,std::vector<float>(400,.5f)});
  ReferenceTimeline::Settings s{0,1,0,1,0,0};grid.reset(s);
  std::vector<int32_t> data(8000*18);grid.process(data.data(),8000,0,8000);
  assert(data[799*18+16]==0);assert(data[802*18+16]!=0);
  s.offset=.05;s.scale=2;grid.reset(s);std::fill(data.begin(),data.end(),0);grid.process(data.data(),8000,0,8000);
  assert(data[1199*18+16]==0);assert(data[1202*18+16]!=0);assert(data[4402*18+16]!=0);
  s={0,1,0,0,1,0};grid.reset(s);std::fill(data.begin(),data.end(),0);grid.process(data.data(),8000,0,8000);
  assert(data[2399*18+16]==0);assert(data[2400*18+16]>0);assert(data[2800*18+16]==0);
  s={0,1,1,0,0,0};grid.reset(s);std::fill(data.begin(),data.end(),100000000);grid.process(data.data(),8000,0,8000);
  assert(data[500*18+16]>49000000&&data[500*18+16]<51000000);
  s.reference=0;grid.publish(s);std::fill(data.begin(),data.end(),100000000);grid.process(data.data(),8000,8000,8000);
  assert(data[7999*18+16]==0);assert(data[0]>-1&&data[0]<1);
  grid.isolated_count_in=true;grid.count_in_start=.2;grid.count_in_end=.5;
  grid.count_in_interval=.1;grid.count_in_beats=3;
  s={0,1,1,0,1,0};grid.reset(s);std::fill(data.begin(),data.end(),100000000);
  grid.process(data.data(),8000,0,8000);
  assert(data[1599*18+16]>49000000);
  assert(data[1600*18+16]==0&&data[2400*18+16]==0);
  assert(data[4000*18+16]>49000000);
  grid.count_in_finished=true;std::fill(data.begin(),data.end(),100000000);
  grid.process(data.data(),8000,0,8000);
  assert(data[2400*18+16]>49000000);
}
''')
    subprocess.run(['g++','-std=c++17','-O2',str(source),'-o',str(binary)],check=True)
    subprocess.run([str(binary)],check=True)

async def test_live_changes_keep_reference_cursor_and_epoch(tmp_path):
    binary=Path(os.environ.get('XR_TEST_ENGINE','build/xr18-engine')).absolute()
    if os.name!='posix' or not binary.exists():pytest.skip('Linux engine build')
    track=tmp_path/'reference.wav'
    with wave.open(str(track),'wb') as w:
        w.setparams((2,2,48000,0,'NONE','not compressed'));w.writeframes(b'\0'*48000*4*3)
    socket=tmp_path/'engine.sock';process=subprocess.Popen([str(binary),'--socket',str(socket),'--simulate'])
    try:
        for _ in range(100):
            if socket.exists():break
            await asyncio.sleep(.02)
        engine=Engine(str(socket));settings={'offset_seconds':0,'tempo_scale':1,'reference_gain':.6,'click_gain':.5,'voice_gain':.5,'route':0}
        result=await engine.call('play',rate=48000,frames=144000,tracks=[{'path':str(track),'outputs':[17,18]}],reference=True,
            reference_plan={'anchors':[{'seconds':.1,'beat':1},{'seconds':.6,'beat':2}],'cues':[]},reference_settings=settings)
        assert result['reference_live']
        await asyncio.sleep(.1);before=await engine.call('status')
        await engine.call('reference-update',settings={**settings,'offset_seconds':.1,'tempo_scale':.9,'reference_gain':.2})
        await asyncio.sleep(.1);after=await engine.call('status')
        assert after['reference_frame']>before['reference_frame'] and after['reference_epoch']==before['reference_epoch']
        assert after['mode']=='playing' and not after['reference_pending'] and not after['error']
        await engine.call('stop')
    finally:process.terminate();process.wait(timeout=5)
