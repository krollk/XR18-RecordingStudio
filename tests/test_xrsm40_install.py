import hashlib
from unittest.mock import Mock
from urllib.error import URLError

import pytest

from deploy import install_xrsm40 as deploy


@pytest.fixture
def pi(tmp_path, monkeypatch):
    config = tmp_path/'studio.toml'
    config.write_text('[studio]\nport=8080\n')
    archive = tmp_path/deploy.PACKAGE
    archive.write_bytes(b'test archive')
    monkeypatch.setattr(deploy,'DIGEST',hashlib.sha256(archive.read_bytes()).hexdigest())
    monkeypatch.setattr(deploy,'CONFIG',config)
    monkeypatch.setattr(deploy,'DIRECTORY',tmp_path)
    monkeypatch.setattr(deploy,'CURRENT',tmp_path/deploy.BASE)
    monkeypatch.setattr(deploy.time,'sleep',lambda _: None)
    stage = Mock()
    monkeypatch.setattr(deploy.subprocess,'run',stage)
    return stage


def snapshot(release):
    return {'state':'idle','engine_online':True,'appliance':{
        'available':True, 'current':release, 'previous':deploy.BASE,'job':{'state':'complete'}}}


def test_verify_after_lost_update_acknowledgement(pi,tmp_path,monkeypatch):
    events = [snapshot(deploy.BASE), URLError('disconnected'), snapshot(deploy.TARGET)]
    calls = []
    def request(url, data=None):
        calls.append((url,data))
        event = events.pop(0)
        if isinstance(event,Exception):
            raise event
        if not events:
            monkeypatch.setattr(deploy,'CURRENT',tmp_path/deploy.TARGET)
        return event
    monkeypatch.setattr(deploy,'studio_request',request)
    deploy.install()
    assert [body for _,body in calls if body] == [
        {'action':'update','release':deploy.TARGET,'confirmed':True}]
    pi.assert_called_once()


def test_busy_recorder_and_corrupt_package_block_staging(pi,monkeypatch):
    request=Mock(return_value=dict(snapshot(deploy.BASE),state='recording'))
    monkeypatch.setattr(deploy,'studio_request',request)
    with pytest.raises(ValueError,match='idle'):
        deploy.install()
    (deploy.DIRECTORY/deploy.PACKAGE).write_bytes(b'damaged')
    with pytest.raises(ValueError,match='checksum'):
        deploy.install()
    request.assert_called_once()
    pi.assert_not_called()


def test_healthy_active_release_is_idempotent(pi,tmp_path,monkeypatch):
    monkeypatch.setattr(deploy,'CURRENT',tmp_path/deploy.TARGET)
    request=Mock(return_value=snapshot(deploy.TARGET))
    monkeypatch.setattr(deploy,'studio_request',request)
    deploy.install()
    request.assert_called_once()
    pi.assert_not_called()
