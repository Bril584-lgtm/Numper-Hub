"""Stream extraction — race all embed sources via Playwright for fastest result."""
import asyncio
from .playwright_extractor import extract_stream

_SOURCES = {
    # ── Tier 1: confirmed working ─────────────────────────────────────────────
    "vidlink": {
        "movie": lambda i: f"https://vidlink.pro/movie/{i}",
        "tv": lambda i, s, e: f"https://vidlink.pro/tv/{i}/{s}/{e}",
        "target": "vodvidl",
        "referer": "https://vidlink.pro/",
        "origin": "https://vidlink.pro",
    },
    "videasy": {
        "movie": lambda i: f"https://player.videasy.net/movie/{i}",
        "tv": lambda i, s, e: f"https://player.videasy.net/tv/{i}/{s}/{e}",
        "target": "mooncarpet",
        "referer": "https://player.videasy.net/",
        "origin": "https://player.videasy.net",
    },
    # ── Tier 2: generally reliable ────────────────────────────────────────────
    "autoembed": {
        "movie": lambda i: f"https://autoembed.co/movie/tmdb/{i}",
        "tv": lambda i, s, e: f"https://autoembed.co/tv/tmdb/{i}-{s}-{e}",
        "target": "",
        "referer": "https://autoembed.co/",
        "origin": "https://autoembed.co",
    },
    "vidsrc.to": {
        "movie": lambda i: f"https://vidsrc.to/embed/movie/{i}",
        "tv": lambda i, s, e: f"https://vidsrc.to/embed/tv/{i}/{s}/{e}",
        "target": "",
        "referer": "https://vidsrc.to/",
        "origin": "https://vidsrc.to",
    },
}

# Priority: T1 proven fast → T2 reliable fallbacks
_PRIORITY = [
    "vidlink", "videasy",       # T1 — confirmed working, fast CDNs
    "autoembed", "vidsrc.to",   # T2 — reliable fallbacks
]


async def _validate_stream(url: str, cfg: dict) -> bool:
    """Confirm the extracted URL actually serves media before we hand it to the
    player. Kills the race bug where a source (e.g. videasy) extracts fast but
    returns a CDN URL that 403s and can never be proxied."""
    from curl_cffi.requests import AsyncSession
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": cfg["referer"],
        "Origin": cfg["origin"],
    }
    is_hls = ".m3u8" in url.split("?")[0].lower()
    try:
        async with AsyncSession(impersonate="chrome120") as s:
            if is_hls:
                r = await s.get(url, headers=headers, allow_redirects=True, timeout=12)
                return r.status_code < 400 and "#EXTM3U" in r.text[:200]
            headers["Range"] = "bytes=0-1"
            r = await s.get(url, headers=headers, allow_redirects=True, timeout=12)
            return r.status_code in (200, 206)
    except Exception:
        return False


async def _try_source(name: str, embed_url: str, cfg: dict) -> dict | None:
    try:
        stream = await extract_stream(embed_url, target_domain=cfg["target"])
        if stream and await _validate_stream(stream, cfg):
            return {
                "url": stream,
                "type": "hls" if ".m3u8" in stream else "mp4",
                "source": name,
                "referer": cfg["referer"],
                "origin": cfg["origin"],
            }
    except Exception:
        pass
    return None


async def _race(embeds: list[tuple]) -> dict:
    """Launch all sources concurrently, return the first working stream."""
    tasks = {asyncio.create_task(_try_source(name, url, cfg)): name for name, url, cfg in embeds}
    pending = set(tasks.keys())
    while pending:
        done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            try:
                result = task.result()
            except Exception:
                result = None
            if result:
                for t in pending:
                    t.cancel()
                print(f"[vidsrc] winner: {result['source']} url={result['url'][:60]}")
                return result
    return {"error": "All sources exhausted — no stream found"}


async def get_movie_stream(tmdb_id: int, source: str = "auto") -> dict:
    if source != "auto" and source in _SOURCES:
        cfg = _SOURCES[source]
        result = await _try_source(source, cfg["movie"](tmdb_id), cfg)
        return result or {"error": f"Source {source} returned no stream"}
    embeds = [(name, _SOURCES[name]["movie"](tmdb_id), _SOURCES[name]) for name in _PRIORITY]
    return await _race(embeds)


async def get_tv_stream(tmdb_id: int, season: int, episode: int, source: str = "auto") -> dict:
    if source != "auto" and source in _SOURCES:
        cfg = _SOURCES[source]
        result = await _try_source(source, cfg["tv"](tmdb_id, season, episode), cfg)
        return result or {"error": f"Source {source} returned no stream"}
    embeds = [(name, _SOURCES[name]["tv"](tmdb_id, season, episode), _SOURCES[name]) for name in _PRIORITY]
    return await _race(embeds)
