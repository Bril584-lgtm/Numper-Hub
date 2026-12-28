"""Numper Hub — FastAPI backend."""
import asyncio
import json
import re
import sys
import time
from pathlib import Path

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

import httpx
import urllib.parse
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

from config import TMDB_API_KEY

HISTORY_FILE = Path(__file__).parent / "history.json"

_stream_cache: dict = {}
_STREAM_TTL = 900  # 15 min — CDN URLs (storm.vodvidl, speedsterwave) expire fast

app = FastAPI(title="Numper Hub", docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
async def _warmup_browser():
    """Pre-launch the shared Playwright browser so first extraction is instant."""
    try:
        from sources.playwright_extractor import _get_browser
        await _get_browser()
        print("[startup] Playwright browser ready")
    except Exception as e:
        print(f"[startup] Browser warmup failed: {e}")

STATIC = Path(__file__).parent / "static"

_cache: dict = {}
_CACHE_TTL = 1800  # 30 min

_PROXY_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Accept": "*/*",
}


def _cached(key: str, ttl: int = _CACHE_TTL):
    entry = _cache.get(key)
    if entry and time.time() - entry[1] < ttl:
        return entry[0]
    return None


def _store(key: str, val):
    _cache[key] = (val, time.time())
    return val


# ─── Pages ────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def hub():
    return (STATIC / "hub.html").read_text(encoding="utf-8")


@app.get("/movies", response_class=HTMLResponse)
async def movies_page():
    return (STATIC / "movies.html").read_text(encoding="utf-8")


@app.get("/spanish", response_class=HTMLResponse)
async def spanish_page():
    return (STATIC / "spanish.html").read_text(encoding="utf-8")


@app.get("/hentai", response_class=HTMLResponse)
async def hentai_page():
    return (STATIC / "hentai.html").read_text(encoding="utf-8")


@app.get("/anime", response_class=HTMLResponse)
async def anime_page():
    return (STATIC / "anime.html").read_text(encoding="utf-8")


@app.get("/music", response_class=HTMLResponse)
async def music_page():
    return (STATIC / "music.html").read_text(encoding="utf-8")


@app.get("/favicon.ico")
async def favicon():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="#e50914"/>'
           '<path d="M9 23V9l14 14V9" fill="none" stroke="#fff" stroke-width="3.5"/></svg>')
    return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


# ─── Music ────────────────────────────────────────────────────────────────────

@app.get("/api/music/home")
async def api_music_home():
    cached = _cached("music_home", 1800)
    if cached:
        return cached
    from sources.music import get_home
    data = await get_home()
    return _store("music_home", data)


@app.get("/api/music/search")
async def api_music_search(q: str = Query(..., min_length=1)):
    from sources.music import search
    return {"results": await search(q, limit=20)}


@app.get("/api/music/suggest")
async def api_music_suggest(q: str = Query(..., min_length=1)):
    from sources.music import search
    return {"results": await search(q, limit=8)}


@app.get("/api/music/song")
async def api_music_song(id: str = Query(...)):
    cached = _cached(f"music:song:{id}", 3600)
    if cached:
        return cached
    from sources.music import get_song
    data = await get_song(id)
    if not data or not data.get("url"):
        raise HTTPException(status_code=404, detail="Song not found or no stream available")
    return _store(f"music:song:{id}", data)


@app.get("/api/music/album")
async def api_music_album(id: str = Query(...)):
    cached = _cached(f"music:album:{id}", 3600)
    if cached:
        return cached
    from sources.music import get_album
    data = await get_album(id)
    if not data:
        raise HTTPException(status_code=404, detail="Album not found")
    return _store(f"music:album:{id}", data)


@app.get("/api/music/artist")
async def api_music_artist(id: str = Query(...)):
    cached = _cached(f"music:artist:{id}", 1800)
    if cached:
        return cached
    from sources.music import get_artist_songs
    data = await get_artist_songs(id)
    return _store(f"music:artist:{id}", data)


# ─── Health / key check ───────────────────────────────────────────────────────

@app.get("/api/status")
async def api_status():
    return {"tmdb_key": bool(TMDB_API_KEY), "ok": bool(TMDB_API_KEY)}


# ─── Movies home ──────────────────────────────────────────────────────────────

@app.get("/api/movies/home")
async def api_movies_home():
    cached = _cached("movies_home")
    if cached:
        return cached
    from sources.tmdb import fetch_home
    data = await fetch_home()
    return _store("movies_home", data)


@app.get("/api/spanish/home")
async def api_spanish_home():
    cached = _cached("spanish_home")
    if cached:
        return cached
    from sources.tmdb import fetch_spanish_home
    data = await fetch_spanish_home()
    return _store("spanish_home", data)


@app.get("/api/movies/tv-home")
async def api_movies_tv_home():
    cached = _cached("movies_tv_home")
    if cached:
        return cached
    from sources.tmdb import fetch_tv_home
    data = await fetch_tv_home()
    return _store("movies_tv_home", data)


@app.get("/api/spanish/tv-home")
async def api_spanish_tv_home():
    cached = _cached("spanish_tv_home")
    if cached:
        return cached
    from sources.tmdb import fetch_spanish_tv_home
    data = await fetch_spanish_tv_home()
    return _store("spanish_tv_home", data)


@app.get("/api/movies/browse")
async def api_movies_browse(
    letter: str = Query(default="A"),
    page: int = Query(default=1, ge=1),
    type: str = Query(default="movie"),
):
    from sources.tmdb import browse_by_letter
    return await browse_by_letter(letter, page, media_type=type)


@app.get("/api/spanish/browse")
async def api_spanish_browse(
    letter: str = Query(default="A"),
    page: int = Query(default=1, ge=1),
    type: str = Query(default="movie"),
):
    from sources.tmdb import browse_by_letter
    return await browse_by_letter(letter, page, media_type=type, language="es-MX", spanish_only=True)


# ─── Search ───────────────────────────────────────────────────────────────────

@app.get("/api/movies/search")
async def api_movies_search(q: str = Query(..., min_length=1)):
    from sources.tmdb import search
    return {"results": await search(q)}


@app.get("/api/spanish/search")
async def api_spanish_search(q: str = Query(..., min_length=1)):
    from sources.tmdb import search_spanish
    return {"results": await search_spanish(q)}


# ─── Details ──────────────────────────────────────────────────────────────────

@app.get("/api/details")
async def api_details(id: int = Query(...), type: str = Query(...), lang: str = Query(default="en-US")):
    cache_key = f"details:{id}:{type}:{lang}"
    cached = _cached(cache_key, 3600)
    if cached:
        return cached
    from sources.tmdb import get_details
    data = await get_details(id, type, lang)
    return _store(cache_key, data)


@app.get("/api/season")
async def api_season(id: int = Query(...), season: int = Query(..., ge=1)):
    cache_key = f"season:{id}:{season}"
    cached = _cached(cache_key, 3600)
    if cached:
        return cached
    from sources.tmdb import get_season_episodes
    eps = await get_season_episodes(id, season)
    return _store(cache_key, {"episodes": eps})


# ─── Streaming ────────────────────────────────────────────────────────────────

@app.get("/api/stream/movie")
async def api_stream_movie(id: int = Query(...), source: str = Query(default="auto"), bust: bool = Query(default=False)):
    cache_key = f"stream:movie:{id}:{source}"
    if not bust:
        cached = _cached(cache_key, _STREAM_TTL)
        if cached:
            return cached
    from sources.vidsrc import get_movie_stream
    result = await get_movie_stream(id, source=source)
    if "error" in result:
        raise HTTPException(status_code=502, detail=result["error"])
    return _store(cache_key, result)


@app.get("/api/stream/tv")
async def api_stream_tv(id: int = Query(...), season: int = Query(..., ge=1), ep: int = Query(..., ge=1), source: str = Query(default="auto"), bust: bool = Query(default=False)):
    cache_key = f"stream:tv:{id}:{season}:{ep}:{source}"
    if not bust:
        cached = _cached(cache_key, _STREAM_TTL)
        if cached:
            return cached
    from sources.vidsrc import get_tv_stream
    result = await get_tv_stream(id, season, ep, source=source)
    if "error" in result:
        raise HTTPException(status_code=502, detail=result["error"])
    return _store(cache_key, result)


# ─── Suggest ──────────────────────────────────────────────────────────────────

@app.get("/api/suggest")
async def api_suggest(q: str = Query(..., min_length=1), lang: str = Query(default="en-US")):
    from sources.tmdb import search
    results = await search(q, language=lang)
    return {"results": [{"title": r["title"], "thumb": r["thumb"], "type": r["type"], "year": r["year"]} for r in results[:8]]}


# ─── Anime ────────────────────────────────────────────────────────────────────

def _load_history() -> dict:
    if HISTORY_FILE.exists():
        try: return json.loads(HISTORY_FILE.read_text())
        except Exception: pass
    return {}

def _save_history(h: dict):
    HISTORY_FILE.write_text(json.dumps(h, indent=2))

def _rewrite_m3u8(content: str, base_url: str, explicit_ref: str = "") -> str:
    parsed_base = urllib.parse.urlparse(base_url)
    origin = f"{parsed_base.scheme}://{parsed_base.netloc}"

    qs = urllib.parse.parse_qs(parsed_base.query)
    is_storm = "vodvidl" in parsed_base.netloc or "storm.vodvidl" in base_url

    embedded_hdrs: dict = {}
    if "headers" in qs:
        try:
            embedded_hdrs = json.loads(urllib.parse.unquote(qs["headers"][0]))
        except Exception:
            pass

    # Storm.vodvidl CDN validates Referer: vidlink.pro — the embedded ?headers= param
    # points to megacloud.live which returns 403. Always use vidlink.pro for storm URLs.
    if is_storm:
        effective_ref = "https://vidlink.pro/"
    elif explicit_ref:
        effective_ref = explicit_ref
    elif embedded_hdrs.get("referer"):
        effective_ref = embedded_hdrs["referer"]
    else:
        effective_ref = ""

    ref_param = ("&ref=" + urllib.parse.quote(effective_ref, safe="")) if effective_ref else ""

    if is_storm:
        # Relative paths in storm M3U8s already include auth/headers/host query params.
        # Resolve them back to full storm.vodvidl URLs — DON'T rewrite to vod2 CDN.
        base_no_qs = base_url.split("?")[0]
        base_dir = base_no_qs.rsplit("/", 1)[0] + "/"

        def _abs(uri: str) -> str:
            if uri.startswith("http"):
                return uri
            if uri.startswith("/"):
                return f"{origin}{uri}"
            return base_dir + uri
    else:
        base_dir = base_url.rsplit("/", 1)[0] + "/"

        def _abs(uri: str) -> str:
            if uri.startswith("http"):
                return uri
            if uri.startswith("/"):
                return origin + uri
            return base_dir + uri

    lines = []
    for line in content.splitlines():
        s = line.strip()
        if not s:
            lines.append(line)
            continue
        if s.startswith("#"):
            def _rep(m):
                return f'URI="/api/proxy?url={urllib.parse.quote(_abs(m.group(1)), safe="")}{ref_param}"'
            lines.append(re.sub(r'URI="([^"]+)"', _rep, s))
        else:
            lines.append(f"/api/proxy?url={urllib.parse.quote(_abs(s), safe='')}{ref_param}")
    return "\n".join(lines)

_JIKAN_BASE = "https://api.jikan.moe/v4"
_JIKAN_BATCH = 3
_JIKAN_COOLDOWN = 600  # after an outage, go straight to AniList for 10 min
_jikan_down_until = 0.0

async def _jikan_page(c, lup, jpage, sfw=True):
    params = {"page": jpage, "limit": 25, "order_by": "popularity", "sort": "asc"}
    if lup and lup != "#": params["letter"] = lup
    if sfw: params["sfw"] = "true"
    try:
        r = await c.get(f"{_JIKAN_BASE}/anime", params=params)
        if r.status_code == 429: return {}
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"[jikan] page {jpage} failed: {e!r}")
        return None

@app.get("/api/anime/home")
async def api_anime_home(nsfw: bool = False):
    cache_key = f"anime_home:{'nsfw' if nsfw else 'safe'}"
    cached = _cached(cache_key)
    if cached: return cached
    from sources.anilist_home import fetch_home_data
    data = await fetch_home_data(nsfw=nsfw)
    if not data["trending"]: return data  # upstream hiccup: don't cache an empty page
    return _store(cache_key, data)

@app.get("/api/anime/suggest")
async def api_anime_suggest(q: str = Query(..., min_length=1)):
    gql = "query($s:String){Page(page:1,perPage:8){media(search:$s,type:ANIME,sort:SEARCH_MATCH){title{romaji english}coverImage{medium}format}}}"
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.post("https://graphql.anilist.co",
                json={"query": gql, "variables": {"s": q}},
                headers={"Content-Type": "application/json", "Accept": "application/json"})
            media = r.json().get("data", {}).get("Page", {}).get("media", [])
        results = []
        for m in media:
            t = m.get("title") or {}
            title = t.get("english") or t.get("romaji") or ""
            if title:
                results.append({"title": title, "thumb": (m.get("coverImage") or {}).get("medium", ""), "format": m.get("format", "")})
        return {"results": results}
    except Exception:
        return {"results": []}

async def _anilist_browse(letter: str, page: int, nsfw: bool):
    from sources.anime_browse import browse
    try:
        return await browse(letter, page, nsfw=nsfw)
    except Exception as e:
        print(f"[anime browse] {e!r}")
        raise HTTPException(status_code=503, detail="Anime catalogue is unavailable right now")

@app.get("/api/anime/browse")
async def api_anime_browse(letter: str = Query(default="A"), page: int = Query(default=1, ge=1), nsfw: bool = False, dub: bool = False):
    global _jikan_down_until
    lup = letter[:1].upper() if letter[:1].isalpha() else "#"
    if time.time() < _jikan_down_until:
        return await _anilist_browse(lup, page, nsfw)
    jikan_start = (page - 1) * _JIKAN_BATCH + 1
    sfw = not nsfw
    async with httpx.AsyncClient(timeout=httpx.Timeout(12, connect=3)) as c:
        pages_data = await asyncio.gather(*[_jikan_page(c, lup, jikan_start + i, sfw=sfw) for i in range(_JIKAN_BATCH)])
    if all(d is None for d in pages_data):
        _jikan_down_until = time.time() + _JIKAN_COOLDOWN
        return await _anilist_browse(lup, page, nsfw)
    _ADULT = {"rx - hentai", "r+ - mild nudity"}
    results, has_next, total = [], False, 0
    for data in pages_data:
        if not data: continue
        pag = data.get("pagination") or {}
        if not total: total = (pag.get("items") or {}).get("total", 0)
        has_next = pag.get("has_next_page", False)
        for m in (data.get("data") or []):
            title = (m.get("title_english") or m.get("title") or "").strip()
            if not title: continue
            first = title[0].upper()
            if lup == "#":
                if first.isalpha(): continue
            elif first != lup: continue
            rating = (m.get("rating") or "").lower()
            if not nsfw and any(r in rating for r in _ADULT): continue
            imgs = m.get("images") or {}
            jpg = imgs.get("jpg") or {}
            results.append({"title": title, "thumb": jpg.get("large_image_url") or jpg.get("image_url") or "", "format": m.get("type") or "", "score": int((m.get("score") or 0) * 10), "year": m.get("year") or 0})
    return {"results": results, "has_next": has_next, "total": total}

@app.get("/api/anime/search")
async def api_anime_search(q: str = Query(..., min_length=1), dub: bool = False, nsfw: bool = False):
    from sources import router as sr
    results = await sr.search_all(q, dub=dub, nsfw=nsfw)
    return {"results": results}

@app.get("/api/anime/stream")
async def api_anime_stream(source: str = Query(...), id: str = Query(...), ep: int = Query(..., ge=1), dub: bool = False):
    cache_key = f"astream:{source}:{id}:{ep}:{dub}"
    cached = _stream_cache.get(cache_key)
    if cached:
        result, ts = cached
        if time.time() - ts < _STREAM_TTL: return result
    from sources import router as sr
    result = await sr.get_stream(source, id, ep, dub=dub)
    if "error" in result: raise HTTPException(status_code=502, detail=result["error"])
    _stream_cache[cache_key] = (result, time.time())
    return result

@app.get("/api/anime/sources")
async def api_anime_sources(source: str = Query(...), id: str = Query(...), ep: int = Query(..., ge=1), dub: bool = False):
    from sources import allanime
    if source == "allanime":
        srcs = await allanime.get_episode_sources(id, str(ep), dub=dub)
        return {"sources": [{"name": s["name"], "url": s["url"], "stype": s.get("stype", "")} for s in srcs]}
    return {"sources": []}

@app.get("/api/anime/resolve")
async def api_anime_resolve(embed_url: str = Query(...), name: str = Query(default="")):
    from sources import allanime, playwright_extractor
    url = embed_url
    if "fast4speed" in url or (url.startswith("http") and url.endswith(".mp4")):
        return {"url": f"/api/proxy?url={urllib.parse.quote(url, safe='')}", "type": "mp4", "source": name}
    if ".m3u8" in url or ".mp4" in url.split("?")[0]:
        return {"url": url, "type": "hls" if ".m3u8" in url else "mp4", "source": name}
    if "/apivtwo/" in url or "/clock" in url:
        direct = await allanime.resolve_clock(url)
        if direct: return {"url": direct, "type": "hls" if ".m3u8" in direct else "mp4", "source": name}
    try:
        stream = await playwright_extractor.extract_stream(embed_url)
        if stream: return {"url": stream, "type": "hls" if ".m3u8" in stream else "mp4", "source": name}
    except Exception: pass
    raise HTTPException(status_code=502, detail=f"Could not resolve: {name}")

@app.get("/api/anime/episodes")
async def api_anime_episodes(source: str = Query(...), id: str = Query(...)):
    from sources import router as sr
    count = await sr.get_episode_count(source, id)
    return {"count": count}

@app.get("/api/anime/skiptimes")
async def api_anime_skiptimes(mal_id: int = Query(...), ep: int = Query(..., ge=1)):
    if not mal_id: return {"found": False, "results": []}
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.get(f"https://api.aniskip.com/v2/skip-times/{mal_id}/{ep}", params={"types[]": ["op", "recap", "ed"]})
            return r.json()
    except Exception:
        return {"found": False, "results": []}

@app.get("/api/anime/subtitles")
async def api_anime_subtitles(title: str = Query(...), ep: int = Query(..., ge=1)):
    from sources.subtitles import fetch as fetch_subs
    subs = await fetch_subs(title, ep)
    return {"subtitles": subs}

@app.get("/api/anime/history")
async def get_anime_history():
    return _load_history()

@app.post("/api/anime/history")
async def save_anime_history(body: dict):
    h = _load_history()
    key = f"{body['source']}:{body['id']}"
    h[key] = {"title": body.get("title",""), "source": body.get("source",""), "id": body.get("id",""), "ep": body.get("ep",1), "dub": body.get("dub",False), "thumb": body.get("thumb","")}
    _save_history(h)
    return {"ok": True}


# ─── Hentai ───────────────────────────────────────────────────────────────────

@app.exception_handler(httpx.TransportError)
async def upstream_unreachable(request: Request, exc: httpx.TransportError):
    """A third-party site being down is a 503 with a reason, not a crash."""
    print(f"[upstream] {request.url.path}: {exc!r}")
    return JSONResponse(status_code=503, content={"detail": "The site this section depends on is unreachable"})


@app.get("/api/hentai/home")
async def api_hentai_home():
    cached = _cached("hentai:home", 1800)
    if cached:
        return cached
    from sources.hanime import browse
    trending, new_rel, alltime = await asyncio.gather(
        browse("views_month", 0),
        browse("created_at_unix", 0),
        browse("views_all", 0),
    )
    data = {
        "featured": trending[:8],
        "rows": [
            {"label": "🔥 Trending This Month", "items": trending},
            {"label": "✨ New Releases",         "items": new_rel},
            {"label": "👁 All-Time Most Viewed", "items": alltime},
        ],
    }
    return _store("hentai:home", data)


@app.get("/api/hentai/browse")
async def api_hentai_browse(order: str = Query(default="views_month"), page: int = Query(default=0, ge=0)):
    cache_key = f"hentai:browse:{order}:{page}"
    cached = _cached(cache_key, 1800)
    if cached:
        return cached
    from sources.hanime import browse
    results = await browse(order_by=order, page=page)
    return _store(cache_key, {"results": results})


@app.get("/api/hentai/search")
async def api_hentai_search(q: str = Query(..., min_length=1), page: int = Query(default=0, ge=0)):
    from sources.hanime import search
    results = await search(q, page=page)
    return {"results": results}


@app.get("/api/hentai/video")
async def api_hentai_video(id: str = Query(...)):
    cache_key = f"hentai:video:{id}"
    cached = _cached(cache_key, 3600)
    if cached:
        return cached
    from sources.hanime import get_video
    data = await get_video(id)
    return _store(cache_key, data)


# ─── Image proxy (for CDNs that check Referer) ───────────────────────────────

@app.get("/api/imgproxy")
async def img_proxy(url: str = Query(...)):
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
                "Referer": "https://hanime.tv/",
                "Accept": "image/webp,image/*,*/*",
            }, follow_redirects=True)
        ctype = r.headers.get("content-type", "image/webp")
        return Response(
            content=r.content,
            media_type=ctype,
            headers={"Cache-Control": "public, max-age=86400", "Access-Control-Allow-Origin": "*"},
        )
    except Exception:
        raise HTTPException(status_code=502, detail="Image fetch failed")


# ─── Proxy ────────────────────────────────────────────────────────────────────

@app.get("/api/proxy")
async def proxy(url: str = Query(...), ref: str = Query(default=""), request: Request = None):
    range_header = request.headers.get("range") if request else None
    parsed = urllib.parse.urlparse(url)
    cdn_origin = f"{parsed.scheme}://{parsed.netloc}"

    # Some CDNs embed required headers inside the URL's own ?headers= param (e.g. storm.vodvidl.site)
    qs = urllib.parse.parse_qs(parsed.query)
    embedded: dict = {}
    if "headers" in qs:
        try:
            embedded = json.loads(urllib.parse.unquote(qs["headers"][0]))
        except Exception:
            pass

    # Embedded headers (baked into the CDN URL by the embed service) take priority —
    # they reflect what the CDN actually validates, not the page-level browser referer.
    if embedded.get("referer"):
        use_referer = embedded["referer"]
        use_origin = embedded.get("origin", cdn_origin)
    elif ref:
        ref_parsed = urllib.parse.urlparse(ref)
        use_referer = ref
        use_origin = f"{ref_parsed.scheme}://{ref_parsed.netloc}"
    else:
        use_referer = cdn_origin + "/"
        use_origin = cdn_origin

    # Storm.vodvidl CDN validates Referer: vidlink.pro — override embedded headers for it.
    is_storm = "vodvidl" in parsed.netloc or "storm.vodvidl" in url
    if is_storm:
        use_referer = "https://vidlink.pro/"
        use_origin = "https://vidlink.pro"

    req_headers = {**_PROXY_HEADERS, "Origin": use_origin, "Referer": use_referer}
    if range_header:
        req_headers["Range"] = range_header

    rewrite_url = url
    is_m3u8 = ".m3u8" in url.split("?")[0].lower()

    # Always use curl_cffi (Chrome TLS fingerprint) for all proxy fetches —
    # many CDNs block python-httpx's TLS handshake.
    from curl_cffi.requests import AsyncSession

    # Manifests are small text: buffer + rewrite child URLs to route back through us.
    if is_m3u8:
        async with AsyncSession(impersonate="chrome120") as s:
            r = await s.get(url, headers=req_headers, allow_redirects=True, timeout=30)
        print(f"[proxy] m3u8 {r.status_code} ref={use_referer[:40]} {url[:60]}")
        resp_headers = {"Access-Control-Allow-Origin": "*", "Cache-Control": "no-cache"}
        if r.status_code >= 400:
            return Response(status_code=r.status_code, content=b"", headers=resp_headers)
        effective_ref = embedded.get("referer") or ref
        rewritten = _rewrite_m3u8(r.text, rewrite_url, explicit_ref=effective_ref)
        return Response(content=rewritten, media_type="application/vnd.apple.mpegurl", headers=resp_headers)

    # Video segments / mp4 files: STREAM the body — never buffer gigabytes into memory.
    session = AsyncSession(impersonate="chrome120")
    stream_cm = session.stream("GET", url, headers=req_headers, allow_redirects=True, timeout=None)
    r = await stream_cm.__aenter__()
    print(f"[proxy] stream {r.status_code} ref={use_referer[:40]} {url[:60]}")

    ctype = r.headers.get("content-type", "application/octet-stream")
    resp_headers = {"Access-Control-Allow-Origin": "*"}
    for h in ("content-range", "accept-ranges", "content-length"):
        if h in r.headers:
            resp_headers[h] = r.headers[h]

    async def _body():
        try:
            async for chunk in r.aiter_content():
                yield chunk
        finally:
            await stream_cm.__aexit__(None, None, None)
            await session.close()

    return StreamingResponse(_body(), status_code=r.status_code, media_type=ctype, headers=resp_headers)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=7778, reload=False)
