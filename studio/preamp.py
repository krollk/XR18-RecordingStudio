"""Explicit input gain/USB trim/phantom edits; never replayed or scene-linked."""
import asyncio
from .room_math import number
from .storage import StudioError


def available(room, passive=False):
    studio = room.studio
    if studio.state in ('routing', 'maintenance', 'backing-up') or studio.usb_audio.active or studio.stereo_return.active:
        if passive: return False
        raise StudioError('Input controls are unavailable during routing or maintenance. Stop Mix playback first.')
    return True


def scalar(raw, path):
    values = raw.get(path)
    if not isinstance(values, list) or len(values) != 1:
        raise StudioError('XR18 returned incomplete input settings. Read the input again.')
    return values[0]


def sources(channel):
    return [f'/ch/{channel:02d}/{p}' for p in ('config/insrc', 'config/rtnsrc', 'preamp/rtnsw')]


def source(raw, channel):
    values = [scalar(raw, p) for p in sources(channel)]
    if any(type(v) is not int or not 0 <= v <= limit for v, limit in zip(values, (18, 17, 1))):
        raise StudioError('XR18 returned an unsupported input source')
    return values


async def snapshots(room, channels):
    client = room.client
    paths = [p for c in channels for p in sources(c)]
    before = await client.read(paths)
    selected = {c: source(before, c) for c in channels}
    parameters = [f'/ch/{c:02d}/{p}' for c in channels for p in ('config/name', 'preamp/rtntrim')]
    parameters += [f'/headamp/{s+1:02d}/{p}' for s in sorted({v[0] for v in selected.values() if v[0] < 16})
                   for p in ('gain', 'phantom')]
    raw = await client.read(parameters)
    after = await client.read(paths)
    if before != after:
        raise StudioError('Input routing changed. Read the input again.', 409)
    result = []
    for channel in channels:
        analog, usb_return, usb = selected[channel]
        value = dict(channel=channel, identity=client.device, epoch=room.epoch,
                     name=str(scalar(raw, f'/ch/{channel:02d}/config/name')).strip() or f'Channel {channel}',
                     physical_input=analog+1 if analog < 16 else None,
                     analog_input=analog+1 if analog < 18 else None, usb_return=usb_return+1,
                     usb=bool(usb), gain_db=None, phantom=None,
                     usb_trim_db=round(number(scalar(raw, f'/ch/{channel:02d}/preamp/rtntrim'), 0, 1)*36-18, 1))
        if analog < 16:
            normalized = number(scalar(raw, f'/headamp/{analog+1:02d}/gain'), 0, 1)
            powered = scalar(raw, f'/headamp/{analog+1:02d}/phantom')
            if type(powered) is not int or powered not in (0, 1):
                raise StudioError('XR18 did not confirm phantom power state')
            value.update(gain_db=round(normalized*144)/2-12, phantom=bool(powered))
        result.append(value)
    return result


async def snapshot(room, channel):
    return (await snapshots(room, [channel]))[0]


async def command(room, payload):
    channel, action = payload.get('channel'), payload.get('action', 'get')
    if action not in ('get', 'get-all', 'gain', 'usb-trim', 'phantom'):
        raise StudioError('Unknown input hardware action', 400)
    if action != 'get-all' and (type(channel) is not int or not 1 <= channel <= 16):
        raise StudioError('Input controls are available on channels 1–16', 400)
    if not available(room, passive=action == 'get-all'):
        return {'available': False, 'channels': []}
    async with room.studio.mixer_lock, room.lock:
        if not available(room, passive=action == 'get-all'):
            return {'available': False, 'channels': []}
        await room.connect()
        epoch, client = room.epoch, room.client
        info = (await client.read(['/xinfo']))['/xinfo']
        if len(info) < 3 or info[1] != client.device or not str(info[2]).startswith('XR18'):
            raise StudioError('Console identity changed. Reconnect the verified XR18.', 409)
        if action == 'get-all':
            channels = await snapshots(room, list(range(1, 17)))
            if epoch != room.epoch:
                raise StudioError('Console connection changed. Read the inputs again.', 409)
            return dict(channels=channels, identity=client.device, epoch=epoch)
        current = await snapshot(room, channel)
        if action == 'get':
            return current
        available(room)
        if epoch != room.epoch or payload.get('identity') != client.device or payload.get('epoch') != epoch:
            raise StudioError('Console connection changed. Read the input again.', 409)
        expected = payload.get('expected')
        guards = ('physical_input', 'analog_input', 'usb', 'usb_return', 'gain_db', 'usb_trim_db', 'phantom')
        if not isinstance(expected, dict) or any(expected.get(k) != current[k] for k in guards):
            raise StudioError('Input settings changed. Read the input again before adjusting it.', 409)
        if action != 'usb-trim' and not current['physical_input']:
            raise StudioError('This analogue source has no mic preamp or phantom power.', 409)
        if action == 'usb-trim':
            field, minimum, maximum, step = 'usb_trim_db', -18, 18, 10
            path = f'/ch/{channel:02d}/preamp/rtntrim'
        elif action == 'gain':
            field, minimum, maximum, step = 'gain_db', -12, 60, 2
            path = f"/headamp/{current['physical_input']:02d}/gain"
        else:
            field = 'phantom'
            path = f"/headamp/{current['physical_input']:02d}/phantom"
        if action != 'phantom':
            target = number(payload.get(field), minimum, maximum)
            if abs(target*step-round(target*step)) > 1e-6:
                raise StudioError('Mic gain uses 0.5 dB steps' if action == 'gain' else 'USB trim uses 0.1 dB steps', 400)
            wire = (target-minimum)/(maximum-minimum)
        else:
            if type(payload.get('phantom')) is not bool or payload.get('confirmed') is not True:
                raise StudioError('Confirm the 48V change for this physical input', 400)
            target, wire = payload['phantom'], int(payload['phantom'])
        if current[field] == target:
            return current
        client.send(path, wire)
        for _ in range(2):
            await asyncio.sleep(.05)
            actual = await snapshot(room, channel)
            if epoch != room.epoch or any(actual[k] != current[k] for k in ('physical_input', 'analog_input', 'usb', 'usb_return')):
                raise StudioError('Input routing changed during the edit. Read the input again.', 409)
            if actual[field] != target:
                raise StudioError('XR18 did not confirm the input change. Read its current settings before retrying.', 409)
        return actual
