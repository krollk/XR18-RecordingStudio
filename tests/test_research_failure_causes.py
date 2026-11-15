import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from studio.song_lookup import lookup_song, LookupFailure
from studio.storage import StudioError
from studio.song_research_budget import web_reservation,response_cost


def test_budget_error_is_preserved_before_any_provider_response(monkeypatch):
    monkeypatch.setattr('studio.song_lookup.search_lyrics',AsyncMock(return_value=[]))
    request=AsyncMock(side_effect=StudioError('Shared budget blocked discover-song: requires $4.05, $2.59 remains. No request was submitted.',402))
    with pytest.raises(LookupFailure,match='Shared budget blocked') as error:
        asyncio.run(lookup_song('private-key',{'title':'She Sells Sanctuary','artist':'The Cult','debug':True},request))
    assert error.value.status==402
    assert [e['event'] for e in error.value.trace]==['request','error']
    assert 'invalid song-map' not in str(error.value)
    assert request.await_count==1


def test_transport_value_error_is_not_claimed_to_be_a_bad_model_response(monkeypatch):
    monkeypatch.setattr('studio.song_lookup.search_lyrics',AsyncMock(return_value=[]))
    request=AsyncMock(side_effect=ValueError('private-key upstream allowance exhausted'))
    with pytest.raises(LookupFailure,match='request failed: ValueError') as error:
        asyncio.run(lookup_song('private-key',{'title':'Song','artist':'Artist','debug':True},request))
    assert 'private-key' not in str(error.value)
    assert 'private-key' not in json.dumps(error.value.trace)


def test_invalid_json_keeps_validation_failure_detail(monkeypatch):
    monkeypatch.setattr('studio.song_lookup.search_lyrics',AsyncMock(return_value=[]))
    response={'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':'not JSON'}]}]}
    with pytest.raises(LookupFailure,match='JSONDecodeError') as error:
        asyncio.run(lookup_song('private-key',{'title':'Song','artist':'Artist','debug':True},AsyncMock(return_value=response)))
    assert [e['event'] for e in error.value.trace]==['request','response','error']


def test_luna_reservation_covers_worst_case_cached_and_long_context_usage():
    reserved=web_reservation(16000,3)
    estimate,guard=response_cost('gpt-6-luna',{'input_tokens':922000,'output_tokens':16000,
        'input_tokens_details':{'cache_write_tokens':922000}},[{'type':'web_search_call'}]*3)
    assert reserved==pytest.approx(.2725)
    assert estimate<=guard<=reserved
    assert reserved<2.59
    with pytest.raises(ValueError):web_reservation(16000,4)
