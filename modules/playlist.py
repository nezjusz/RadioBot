import asyncio
from urllib.parse import urljoin

import aiohttp


async def resolve_stream_url(playlist_url: str, depth: int = 3) -> str | None:
    """Resolve an m3u/m3u8 playlist link to a direct streamable audio URL.

    Follows nested playlists (a playlist that only points to another playlist)
    up to `depth` levels. Returns the first concrete media URL found.
    """
    if depth <= 0:
        return None

    timeout = aiohttp.ClientTimeout(total=20)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(playlist_url) as resp:
                if resp.status != 200:
                    return None
                text = await resp.text()
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return None

    return _parse_playlist(text, playlist_url, depth)


def _parse_playlist(text: str, base_url: str, depth: int) -> str | None:
    candidates: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("http://") or line.startswith("https://"):
            candidates.append(line)
        else:
            candidates.append(urljoin(base_url, line))

    for candidate in candidates:
        if _looks_like_playlist(candidate) and depth > 1:
            nested = _fetch_and_parse(candidate, depth - 1)
            if nested:
                return nested
        else:
            return candidate
    return None


async def _fetch_and_parse(url: str, depth: int) -> str | None:
    timeout = aiohttp.ClientTimeout(total=20)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return None
                text = await resp.text()
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return None
    return _parse_playlist(text, url, depth)


def _looks_like_playlist(url: str) -> bool:
    lowered = url.lower().split("?")[0]
    return lowered.endswith(".m3u") or lowered.endswith(".m3u8")


async def get_first_stream(playlist_url: str) -> str | None:
    return await resolve_stream_url(playlist_url)
