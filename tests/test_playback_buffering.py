"""Exercise the real native writer with partial PCM writes and slow reopening."""
import asyncio,json,os,subprocess,time,wave,struct
from pathlib import Path
import pytest
from studio.engine import Engine

@pytest.fixture
def paced_engine(tmp_path):
    binary=Path(os.environ.get('XR_TEST_ENGINE','build/xr18-engine')).absolute()
    if os.name!='posix' or not binary.exists():pytest.skip('Build the Linux native engine')
    shim=tmp_path/'pcm-shim.so'
    subprocess.run(['cc','-shared','-fPIC','-O2',str(Path(__file__).with_name('playback_pcm_shim.c')),'-o',str(shim),'-ldl'],check=True)
    sock=tmp_path/'engine.sock'; log=tmp_path/'opens'; samples=tmp_path/'samples'
    env={**os.environ,'LD_PRELOAD':str(shim),'XR_TEST_OPEN_LOG':str(log),'XR_TEST_SAMPLES':str(samples)}
    process=subprocess.Popen([str(binary),'--socket',str(sock),'--device','null'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    for _ in range(100):
        if sock.exists():break
        assert process.poll() is None
        time.sleep(.02)
    assert sock.exists()
    track=tmp_path/'input17-test.wav';frames=48000
    with wave.open(str(track),'wb') as w:
        w.setparams((1,3,48000,frames,'NONE','not compressed'))
        w.writeframes(b''.join((n+1).to_bytes(3,'little') for n in range(frames)))
    yield Engine(str(sock)),track,frames,log,samples
    process.terminate()
    try:process.wait(timeout=5)
    except subprocess.TimeoutExpired:process.kill();process.wait()

async def wait_frames(engine,minimum):
    for _ in range(200):
        s=await engine.call('status')
        assert not s['error'],s
        if s['frames']>=minimum:return s
        await asyncio.sleep(.005)
    pytest.fail('Playback did not advance')

async def start(engine,track,frames):
    await engine.call('play',rate=48000,tracks=[{'path':str(track),'outputs':[17]}],frames=frames)
    await wait_frames(engine,1000)

async def test_pause_keeps_partial_audio_and_does_not_reopen(paced_engine):
    engine,track,frames,log,samples=paced_engine
    await start(engine,track,frames)
    for _ in range(4):
        await engine.call('pause');await asyncio.sleep(.04)
        paused=await engine.call('status');await asyncio.sleep(.20)
        held=await engine.call('status')
        assert not held['error'],held
        assert held['mode']=='paused' and held['frames']==paused['frames']
        assert len(log.read_text().splitlines())==2,'Pause reopened the audio file'
        await engine.call('resume');await wait_frames(engine,held['frames']+1000)
    for _ in range(300):
        result=await engine.call('status')
        if result['mode']=='idle':break
        await asyncio.sleep(.01)
    assert result['frames']==frames and result['xruns']==0 and not result['error'],result
    values=struct.unpack('<'+'i'*(samples.stat().st_size//4),samples.read_bytes())
    assert values==tuple((n+1)<<8 for n in range(frames)),'Audio samples were skipped, repeated or altered across pause/resume'

async def test_slow_seek_refill_keeps_usb_clock_running(paced_engine):
    engine,track,frames,log,samples=paced_engine
    await start(engine,track,frames)
    await engine.call('pause');await asyncio.sleep(.04)
    await engine.call('seek',seconds=.5)
    await asyncio.sleep(.28)
    status=await engine.call('status')
    assert not status['error'] and status['mode']=='paused',status
    assert len(log.read_text().splitlines())==3,'Slow reopen was not exercised'
    await engine.call('resume');result=await wait_frames(engine,25000)
    assert result['xruns']==0
    await engine.call('stop')
