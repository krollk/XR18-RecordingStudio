"""Check fixed unlock expiry without real credentials, network or wall-clock waits."""
from collections import deque
from types import SimpleNamespace
import pytest
from studio import ai_settings
from studio.storage import StudioError


def test_four_hour_cookie_and_server_expiry_agree(monkeypatch):
    now=[100.0]
    monkeypatch.setattr(ai_settings.time,'monotonic',lambda:now[0])
    manager=ai_settings.AISettings.__new__(ai_settings.AISettings)
    manager.sessions={};manager.auth_attempts=deque();manager.lookup_attempts=deque()
    manager.store=SimpleNamespace(configured=lambda:True)
    request=SimpleNamespace(cookies={},scheme='https',host='studio.test',secure=True,remote='192.168.1.2')
    response=manager.grant(request,'test-only-not-a-real-credential')
    cookie=response.cookies[ai_settings.COOKIE]
    assert int(cookie['max-age'])==14400
    assert cookie['httponly'] and cookie['secure'] and cookie['samesite']=='Strict'
    request.cookies={ai_settings.COOKIE:cookie.value}
    session=manager.session(request)
    assert session.expires==14500.0
    now[0]=100+900
    assert manager.session(request) is session
    now[0]=100+14400-1
    assert manager.session(request) is session
    assert session.expires==14500.0  # Activity does not silently extend the session.
    now[0]=100+14400
    with pytest.raises(StudioError,match='Unlock song lookup'):
        manager.session(request)
    assert not manager.sessions
