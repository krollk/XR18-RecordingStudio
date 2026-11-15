"""Replicate access through the web service's encrypted, rotatable key store."""
import asyncio
import json
import re

import aiohttp
from .storage import StudioError


def token():
    from .provider_credentials import runtime_token
    return runtime_token('replicate')


async def request(session,method,path,*,payload=None,form=None,deadline=None):
    if not re.fullmatch(r'/(account|files|models/elevenlabs/scribe-v2(?:/predictions)?|predictions/[a-z0-9]+(?:/cancel)?)',path):
        raise ValueError('Unsupported cloud lyric endpoint.')
    headers={'Cancel-After':str(deadline)+'s'} if deadline else {}
    async with session.request(method,'https://api.replicate.com/v1'+path,json=payload,data=form,
            headers=headers,allow_redirects=False) as response:
        raw=bytearray()
        async for chunk in response.content.iter_chunked(16384):
            raw.extend(chunk)
            if len(raw)>4*1024*1024:raise ValueError('Cloud lyric response is too large.')
        if response.status>=300:raise StudioError('Cloud lyric service returned HTTP '+str(response.status)+'.',502)
        return json.loads(raw)


def client(timeout=15):
    return aiohttp.ClientSession(headers={'Authorization':'Bearer '+token()},
        timeout=aiohttp.ClientTimeout(total=timeout,connect=min(10,timeout)),trust_env=False)


async def reachable():
    try:
        async with client() as session:
            await asyncio.gather(request(session,'GET','/account'),
                request(session,'GET','/models/elevenlabs/scribe-v2'))
    except (aiohttp.ClientError,TimeoutError,ValueError):
        raise StudioError('Cloud lyric service is unavailable. Try again shortly.',503) from None
    return True
