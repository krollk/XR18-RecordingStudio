import asyncio
import io
import tarfile
from aiohttp.test_utils import TestClient, TestServer
import pytest
from dataclasses import replace
from studio.web import create_app, STUDIO
from test_service import PAYLOAD
from studio import service
from studio.routing import profile


async def test_reference_gap_excerpt_uses_saved_recording_and_requested_times(config, fake_engine):
    import hashlib
    import shutil
    import wave
    from test_song_reference_store import fixture
    if not shutil.which('ffmpeg'):
        pytest.skip('The boundary excerpt requires ffmpeg.')
    app = create_app(config, fake_engine)
    songs = app[STUDIO].songs
    song, _, folder = fixture(app[STUDIO])
    recording = folder / 'reference.webm'
    with wave.open(str(recording), 'wb') as source:
        source.setparams((1, 2, 16000, 0, 'NONE', ''))
        source.writeframes(bytes(2 * 16000 * 4))
    sha = hashlib.sha256(recording.read_bytes()).hexdigest()
    song['audio_quality']['source_manifest'].update(audio_sha256=sha, decoded_duration_seconds=4)
    songs.save({'songs': [song], 'revision': songs.read()['revision']})
    songs.reference.store.retain(song)
    url = f"/api/reference-gap-audio/{song['id']}/{sha}"
    async with TestClient(TestServer(app)) as client:
        reply = await client.get(url+'?start=1&end=3')
        assert reply.status == 200 and reply.content_type == 'audio/wav'
        with wave.open(io.BytesIO(await reply.read()), 'rb') as clip:
            assert clip.getnframes() == clip.getframerate() * 2
        assert (await client.get(url+'?start=3&end=1')).status == 422
        assert (await client.get(url.replace(sha, '0'*64)+'?start=1&end=2')).status == 409


async def test_restart_closes_browser_sockets_without_shutdown_timeout(config, fake_engine):
    import asyncio
    from aiohttp import WSMsgType
    app = create_app(config, fake_engine)
    async with TestClient(TestServer(app)) as client:
        ws = await client.ws_connect("/ws")
        await ws.receive_json()
        await asyncio.wait_for(app.shutdown(), timeout=2)
        message = await ws.receive(timeout=2)
        assert message.type in (WSMsgType.CLOSE, WSMsgType.CLOSED)


async def live_reply(ws, request_id):
    for _ in range(30):
        message = await ws.receive_json(timeout=2)
        if message.get("type") == "command-result" and message.get("id") == request_id:
            return message
    raise AssertionError("No command reply")


async def test_room_readback_does_not_block_transport_on_same_socket(config,fake_engine,monkeypatch):
    from test_service import record
    async with TestClient(TestServer(create_app(config,fake_engine))) as client:
        studio=client.server.app[STUDIO]
        await record(studio);await studio.command("play",{})
        entered=asyncio.Event();release=asyncio.Event()
        async def slow_room(payload):
            entered.set();await release.wait();return {"ready":True}
        monkeypatch.setattr(studio.room,"command",slow_room)
        ws=await client.ws_connect("/ws")
        await ws.send_json({"client":"xr18-studio","id":"room","command":"room","payload":{}})
        await asyncio.wait_for(entered.wait(),1)
        await ws.send_json({"client":"xr18-studio","id":"seek","command":"seek","payload":{"seconds":.04}})
        try:
            reply=await asyncio.wait_for(live_reply(ws,"seek"),1)
            assert "result" in reply
        finally: release.set()
        assert "result" in await live_reply(ws,"room")
        await ws.close()


async def test_fast_meters_continue_during_pending_control_and_on_browser_reconnect(config,fake_engine,monkeypatch):
    import time
    from studio.room_transport import RoomTransport
    from test_room_control import meter_packet
    async with TestClient(TestServer(create_app(config,fake_engine))) as client:
        studio=client.server.app[STUDIO]
        c=RoomTransport("127.0.0.1","Desk")
        class Connection:
            def close(self): pass
        c.transport=Connection();c.device="Desk";studio.room.client=c
        entered=asyncio.Event();release=asyncio.Event()
        async def slow_room(payload):
            entered.set();await release.wait();return {"ready":True}
        monkeypatch.setattr(studio.room,"command",slow_room)
        async def samples():
            while True:
                c.receive(meter_packet([-12]*18));await asyncio.sleep(.05)
        producer=asyncio.create_task(samples())
        a=await client.ws_connect("/ws?room_meters=1");b=await client.ws_connect("/ws?room_meters=1")
        async def next_meter(ws):
            while True:
                msg=await ws.receive_json(timeout=1)
                if msg.get("type")=="room-meters":return msg
        try:
            assert (await a.receive_json())["state"]=="idle"
            await a.send_json({"client":"xr18-studio","id":"room","command":"room","payload":{}})
            await asyncio.wait_for(entered.wait(),1)
            start=time.monotonic();frames=[]
            while len(frames)<12: frames.append(await next_meter(a))
            assert time.monotonic()-start<.95 # Old polling took over seven seconds.
            assert all(f["fresh"] and f["identity"]=="Desk" for f in frames)
            assert all(b["sequence"]>a["sequence"] for a,b in zip(frames,frames[1:]))
            assert (await next_meter(b))["fresh"]
            await b.close();b=await client.ws_connect("/ws?room_meters=1")
            assert (await next_meter(b))["sequence"]>=frames[-1]["sequence"]
            # Tabs with the previous UI keep working until they are refreshed.
            old=await client.ws_connect("/ws")
            try:
                for _ in range(3):assert "engine" in await old.receive_json(timeout=1)
            finally:await old.close()
            producer.cancel()
            await asyncio.gather(producer,return_exceptions=True)
            c.close()
            while (await next_meter(a))["fresh"]: pass
            release.set()
            assert "result" in await live_reply(a,"room")
        finally:
            release.set();producer.cancel()
            await asyncio.gather(producer,return_exceptions=True)
            await a.close();await b.close()


async def test_live_loop_switch_validation_reconnect_and_competing_clients(config, fake_engine):
    from test_service import record
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        studio = client.server.app[STUDIO]
        await record(studio)
        await studio.command("play", {})
        a = await client.ws_connect("/ws")
        b = await client.ws_connect("/ws")
        request = {"client": "xr18-studio", "id": "1", "command": "loop", "payload": {"enabled": True, "start": .02, "end": .09, "restart": True}}
        await a.send_json(request)
        reply = await live_reply(a, "1")
        assert reply["result"]["soundcheck"]["loop"] == {"enabled": True, "start": .02, "end": .09}
        for command, payload in (("loop", {"enabled": True, "start": .09, "end": .01}), ("arm", {}), ("seek", [])):
            await a.send_json({**request, "command": command, "payload": payload})
            assert "error" in await live_reply(a, "1")
        assert studio.playback_loop == {"enabled": True, "start": .02, "end": .09}
        await a.send_json(request)
        await b.send_json({**request, "payload": {"enabled": True, "start": .01, "end": .08, "restart": True}})
        assert "result" in await live_reply(a, "1")
        assert "result" in await live_reply(b, "1")
        await a.close()
        await b.close()
        assert studio.state == "playing"
        c = await client.ws_connect("/ws")
        assert (await c.receive_json())["soundcheck"]["loop"] == studio.playback_loop
        await c.send_json({**request, "id": "seek", "command": "seek", "payload": {"seconds": .04}})
        assert "result" in await live_reply(c, "seek")
        await c.close()
        with pytest.raises(Exception) as error:
            await client.ws_connect("/ws", headers={"Origin": "http://elsewhere.test"})
        assert error.value.status == 403


async def test_http_mixer_names_and_arm_snapshot(config, fake_engine, monkeypatch, fake_mixer):
    names = [{"input": i, "name": f"XR18 channel {i}"} for i in range(1, 19)]
    monkeypatch.setattr(service, "read_names", lambda ip: names)
    monkeypatch.setattr(service, "read_routing", lambda ip: {"device": "Test", "values": profile("recording")})
    config = replace(config, mixer_ip="127.0.0.1")
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        headers = {"X-Studio-Client": "1"}
        response = await client.post("/api/refresh-names", json={}, headers=headers)
        assert response.status == 200
        assert (await response.json())["mixer"]["channels"] == names
        response = await client.post("/api/arm", json={**PAYLOAD, "sync_names": True}, headers=headers)
        assert (await response.json())["armed"]["channels"][0]["name"] == "XR18 channel 1"
        assert (await client.post("/api/refresh-names", json={}, headers=headers)).status == 409
        ws = await client.ws_connect("/ws")
        assert (await ws.receive_json())["armed"]["channels"][0]["name"] == "XR18 channel 1"
        await ws.close()
        assert list(config.drive.iterdir()) == []


async def test_http_record_load_archive_and_browser_reconnect(config, fake_engine):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        headers = {"X-Studio-Client":"1"}
        assert (await client.get("/")).status == 200
        response = await client.post("/api/start", json={}, headers=headers)
        assert response.status == 409
        assert (await client.post("/api/arm",json=PAYLOAD,headers=headers)).status == 200
        assert not (config.drive / "recordings").exists()
        assert (await client.post("/api/start",json={},headers=headers)).status == 200
        ws = await client.ws_connect("/ws")
        assert (await ws.receive_json())["state"] == "recording"
        await ws.close()
        assert (await (await client.get("/api/status")).json())["state"] == "recording"
        ws = await client.ws_connect("/ws")
        assert (await ws.receive_json())["state"] == "recording"
        await ws.close()
        assert (await client.post("/api/stop",json={},headers=headers)).status == 200
        detail = await (await client.post("/api/load",json={"session":"Band","take":"take-0001"},headers=headers)).json()
        assert detail["status"] == "complete"
        audio = await client.get("/api/files/Band/take-0001/input1-voice.wav",headers={"Range":"bytes=0-11"})
        assert audio.status == 206 and (await audio.read()).startswith(b"RIFF")
        archive = await client.get("/api/archive/Band/take-0001")
        with tarfile.open(fileobj=io.BytesIO(await archive.read())) as tar:
            assert sorted(tar.getnames()) == ["take-0001/input1-voice.wav","take-0001/input18-keys.wav","take-0001/mix.json","take-0001/take.json"]


async def test_origin_and_input_boundaries(config, fake_engine):
    async with TestClient(TestServer(create_app(config, fake_engine))) as client:
        assert (await client.post("/api/arm",json=PAYLOAD)).status == 403
        assert (await client.post("/api/arm",json=PAYLOAD,headers={"X-Studio-Client":"1","Origin":"http://elsewhere.test"})).status == 403
        assert (await client.post("/api/arm",json={**PAYLOAD,"session":"../escape"},headers={"X-Studio-Client":"1"})).status == 400
        assert (await client.get("/api/takes/Band/take-0001")).status == 404


async def test_http_routing_controls_broadcast_verified_mode(config, fake_engine, monkeypatch):
    current = {"device": "Mixer", "values": profile("recording")}
    monkeypatch.setattr(service, "read_names", lambda ip: [{"input": i, "name": f"Input {i}"} for i in range(1, 19)])
    monkeypatch.setattr(service, "read_routing", lambda ip: dict(current))

    def apply(ip, target, save, expected):
        save(dict(current))
        current["values"] = target
        return dict(current)

    monkeypatch.setattr(service, "apply_routing", apply)
    async with TestClient(TestServer(create_app(replace(config, mixer_ip="127.0.0.1"), fake_engine))) as client:
        headers = {"X-Studio-Client": "1"}
        assert (await client.post("/api/routing", json={"mode": "playback"})).status == 403
        assert (await client.post("/api/routing", json={"mode": "bad"}, headers=headers)).status == 400
        response = await client.post("/api/routing", json={"mode": "playback"}, headers=headers)
        assert response.status == 200 and (await response.json())["routing"]["mode"] == "playback"
        ws = await client.ws_connect("/ws")
        assert (await ws.receive_json())["routing"]["backup_available"]
        await ws.close()
        assert (await client.post("/api/arm", json=PAYLOAD, headers=headers)).status == 200
        assert (await client.post("/api/routing", json={"mode": "recording"}, headers=headers)).status == 409
        assert (await client.post("/api/disarm", json={}, headers=headers)).status == 200
        response = await client.post("/api/routing", json={"mode": "restore"}, headers=headers)
        assert (await response.json())["routing"]["mode"] == "recording"
        assert list(config.drive.iterdir()) == []

