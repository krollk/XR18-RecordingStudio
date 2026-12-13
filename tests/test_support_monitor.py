"""Exercise only the isolated Recovery listener and simulated controllers."""
from pathlib import Path
import importlib
import json
import tarfile
import threading

import pytest

from test_recovery import load, recovery_http

BOOT = 'b49330a7-f7f4-47ad-8b62-5e42c85345b2'
PRIVATE = 'private-stage-manager'
SECRET = '/mnt/gigs/' + PRIVATE
DIGEST = 'a' * 64


@pytest.fixture
def recovery():
    return load(Path("recovery/recovery-api.py"))


@pytest.fixture
def rig(tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.syspath_prepend(str(Path('deploy/recovery').resolve()))
    support = importlib.import_module('xr18_support')
    state = SimpleNamespace(now=12000, token='private-release', builds=0, operations=[])
    state.studio = {
        "state": "idle", "free_bytes": 123456789, "engine_online": True, "sample_rate": 48000,
        "health": {"power":"Healthy", "usb":"Detected", "temperature_c":50, "user":PRIVATE},
        "engine": {"mode":"idle","xruns":0,"error":SECRET, "meters":[0.9]},
        "mixer": {"ip":"192.0.2.77", "channels":[{"name":PRIVATE}]},
        "console":{"device":PRIVATE, "state":"online", "last_read_age_ms":150},
        "routing":{"mode":"recording", "live_inputs":SECRET},
        "pairings":{PRIVATE:"token"}, "path":SECRET,
    }
    state.host = {"ok":True, "links":[{"interface":PRIVATE,"carrier":True}],
                  "network":[{"address":"192.0.2.77"}],
                  "services":{"web":"active","engine":"active","sharing":"failed","gateway":"active"},
                  "activation":{"state":"rolled_back", "monotonic_ms":9000, "same_boot":True, "error":SECRET}}

    def appliance(op):
        state.operations.append(op)
        return state.host

    def fingerprint(**kwargs):
        state.builds += 1
        return {"schema":1, "state":"matched", "release_id":PRIVATE,
                "components":{"backend":{"sha256":DIGEST,"state":"matched","notes":SECRET},
                              PRIVATE: {"sha256":DIGEST}}, "secret":SECRET}

    state.path = tmp_path / 'history.json'
    state.monitor = support.Monitor(state.path, lambda: state.studio, appliance, boot_id=BOOT,
                                    clock=lambda: state.now, build=fingerprint, token=lambda: state.token)
    return state


def get(connection, path='/recovery/api/diagnostics'):
    connection.request('GET', path)
    response = connection.getresponse()
    data = response.read()
    for marker in [PRIVATE, SECRET, BOOT, '192.0.2.77', 'private-release', 'meters', 'pairings']:
        assert marker.encode() not in data
    return response, json.loads(data)


def test_pre_upgrade_monitor_is_explicitly_unavailable(recovery):
    with recovery_http(recovery) as connection:
        response, data = get(connection)
        assert response.status == 503 and 'error' in data


def test_download_has_no_side_effects_or_identifiers_and_survives_studio_loss(rig, recovery, monkeypatch):
    rig.monitor.collect()
    rig.now += 10_000
    rig.studio = None
    rig.monitor.collect()
    monkeypatch.setattr(recovery, 'monitor', rig.monitor)
    with recovery_http(recovery) as connection:
        response, data = get(connection)
        assert response.status == 200
        assert response.getheader('Content-Disposition') == 'attachment; filename="studio-diagnostics.json"'
        assert response.getheader('Cache-Control') == 'no-store'
        assert response.getheader('Content-Type') == 'application/json'
        assert data['facts']['web'] == 'unresponsive'
        assert data['facts']['capture'] == 'unknown'
        assert data['history']['boots'][-1]['initial']['power'] == 'healthy'
        assert data['activation'] == {'state':'rolled_back','monotonic_ms':9000, 'same_boot':True}
        assert data['build']['components']['backend']['sha256'] == DIGEST
        assert data['build']['verified_at_ms'] == 12000
        assert get(connection, '/recovery/api/diagnostics?name=raw')[0].status == 404
        summary = get(connection, '/recovery/api/support')[1]
        assert summary['boots'] == 1 and summary['incidents'] > 0
        assert summary['storage'] == 'ready' and summary['build'] == 'matched'
        assert 'history' not in summary
    assert rig.operations == ['support_status'] * 2 and rig.builds == 1


def test_controller_details_and_unknown_activation_are_never_copied(rig):
    rig.host['activation'] = {"state":PRIVATE,"monotonic_ms":1000,"same_boot":PRIVATE}
    rig.host['services']['engine'] = {"name":SECRET}
    rig.studio['routing'] = PRIVATE
    rig.studio['state'] = 'recording'
    rig.studio['active'] = {"session":PRIVATE}
    rig.studio['engine'] = {"xruns":1, "capture_queue_high_water_blocks":100,
                            "capture_queue_capacity_blocks":128, "capture_sync_max_ms":432.9}
    rig.studio['health']['usb'] = 'Not detected'
    rig.monitor.collect()
    data = rig.monitor.report()
    assert PRIVATE not in json.dumps(data)
    assert data['facts']['audio'] == 'overrun' and data['facts']['usb'] == 'missing'
    assert data['facts']['transport'] == 'recording' and data['facts']['capture'] == 'busy'
    assert data['facts']['activation'] == 'unknown'
    assert data['telemetry']['peak_blocks'] == 100
    assert data['build']['state'] == 'deferred' and not rig.builds


def test_changed_pointer_cannot_claim_cached_build_while_armed(rig):
    rig.monitor.collect()
    rig.now += 3000
    rig.token = "different"
    rig.studio.update(armed={"session":SECRET}, capture_protected=True)
    rig.monitor.collect()
    assert rig.monitor.report()['build']['state'] == 'deferred'
    assert rig.builds == 1
    rig.studio.update(armed=None, capture_protected=False)
    rig.now += 3000
    rig.monitor.collect()
    assert rig.builds == 2 and rig.monitor.report()['build']['state'] == 'matched'


def test_no_live_claims_when_helper_unavailable_or_clock_stale(rig):
    rig.host = None
    rig.studio['engine'].update(capture_queue_capacity_blocks=128, capture_queue_high_water_blocks=122)
    rig.studio.update(state='recording')
    rig.monitor.collect()
    before = rig.monitor.report()
    assert before['facts']['helper'] == 'offline'
    assert before['facts']['audio'] == 'pressure'
    rig.now += 60000
    assert rig.monitor.report()['stale']
    assert rig.monitor.summary()['stale']


def test_a_stalled_sampler_never_blocks_download_or_recovery(rig, monkeypatch, recovery):
    rig.monitor.collect()
    entered, release = threading.Event(), threading.Event()

    def stall(*_):
        entered.set()
        assert release.wait(3)

    monkeypatch.setattr(rig.monitor.history, 'observe', stall)
    monkeypatch.setattr(recovery, 'monitor', rig.monitor)
    worker = threading.Thread(target=rig.monitor.collect)
    worker.start()
    try:
        assert entered.wait(2)
        with recovery_http(recovery) as connection:
            assert get(connection)[0].status == 200
            assert worker.is_alive()
    finally:
        release.set()
        worker.join(3)


def test_host_install_and_package_include_independent_sampler(tmp_path):
    installer = load(Path('install-recovery.py'))
    package = load(Path('../scripts/package_appliance_maintenance.py'))
    dest = tmp_path / 'host.tar'
    package.package(dest)
    with tarfile.open(dest) as archive:
        for name in ('xr18_build.py','xr18_history.py','xr18_support.py','xr18-recovery.service','xr18-recovery.conf'):
            assert name in archive.getnames()
            assert name in installer.FILES.values()
        unit = archive.extractfile('xr18-recovery.service').read().decode()
        assert 'StateDirectory=' not in unit and 'ReadWritePaths=-/var/lib/xr18-recovery\n' in unit
        directory = archive.extractfile('xr18-recovery.conf').read().decode()
        assert directory.split() == ['d', '/var/lib/xr18-recovery', '0700', 'xr18-studio', 'xr18-studio', '-']
        assert 'ProtectSystem=strict' in unit and 'User=xr18-studio' in unit


def test_history_open_never_delays_recovery_start(rig, monkeypatch, recovery):
    support = importlib.import_module('xr18_support')
    attempts = []

    def fail(path):
        attempts.append(path)
        raise OSError(SECRET)

    monkeypatch.setattr(support, "History", fail)
    monitor = support.Monitor(rig.path, lambda: rig.studio, lambda op: rig.host, boot_id=BOOT,
                              clock=lambda: rig.now, build=None, token=None)
    assert not attempts
    monkeypatch.setattr(recovery, "monitor", monitor)
    monkeypatch.setattr(recovery, "recovery_status", lambda: {"ok": True})
    with recovery_http(recovery) as connection:
        assert get(connection)[0].status == 503
        assert get(connection, "/recovery/api/status")[0].status == 200
        monitor.collect()
        assert attempts == [rig.path]
        assert get(connection)[1]["history"] == {"storage": "unavailable", "boots": []}


@pytest.mark.parametrize("transport", ["playing", "paused", "songs", "routing", "analysing",
                                        "recovering", "editing-audio", "exporting"])
def test_other_transport_retains_mode_and_busy_interlock(transport, rig):
    rig.studio.update(state=transport, capture_protected=False)
    rig.monitor.collect()
    data = rig.monitor.report()
    assert data["facts"]["transport"] == transport
    assert data["facts"]["capture"] == "busy"  # Same conservative interlock as Recovery.
    assert data["build"]["state"] == "deferred"
    assert not rig.builds
