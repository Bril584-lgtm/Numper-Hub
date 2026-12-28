"""A-Z anime catalogue from AniList — used when the Jikan API is unreachable.

AniList has no "starts with" filter, so we index its most popular titles once
and page through that index per letter.
"""
import asyncio
import time

import httpx

ANILIST_URL = "https://graphql.anilist.co"
PER_PAGE = 48
_PAGES_PER_REQUEST = 10   # 50 titles each; AniList charges roughly one rate-limit point per page
_REQUESTS = 2             # 1,000 titles, inside AniList's 30-points-a-minute limit
_FULL_TTL = 86400
_PARTIAL_TTL = 120

_index: dict = {}         # nsfw -> (titles, expires_at)
_lock = asyncio.Lock()


def _query(first_page: int, nsfw: bool) -> str:
    adult = "" if nsfw else ",isAdult:false,genre_not_in:[\"Ecchi\"]"
    fields = "title{romaji english}coverImage{large}format averageScore seasonYear"
    return "{" + " ".join(
        f"p{p}:Page(page:{p},perPage:50){{media(type:ANIME,sort:POPULARITY_DESC{adult}){{{fields}}}}}"
        for p in range(first_page, first_page + _PAGES_PER_REQUEST)
    ) + "}"


async def _fetch(client: httpx.AsyncClient, first_page: int, nsfw: bool) -> list[dict]:
    r = await client.post(ANILIST_URL, json={"query": _query(first_page, nsfw)})
    r.raise_for_status()
    pages = r.json().get("data") or {}
    return [m for page in pages.values() if page for m in page.get("media") or []]


async def _load(nsfw: bool) -> list[dict]:
    async with _lock:
        entry = _index.get(nsfw)
        if entry and time.time() < entry[1]:
            return entry[0]
        async with httpx.AsyncClient(timeout=15) as client:
            batches = await asyncio.gather(
                *[_fetch(client, 1 + i * _PAGES_PER_REQUEST, nsfw) for i in range(_REQUESTS)],
                return_exceptions=True,
            )
        good = [b for b in batches if not isinstance(b, BaseException)]
        if not good:
            if entry:
                return entry[0]
            raise RuntimeError(f"AniList unavailable: {batches[0]!r}")

        seen, titles = set(), []
        for m in (m for batch in good for m in batch):
            names = m.get("title") or {}
            title = (names.get("english") or names.get("romaji") or "").strip()
            if not title or title.lower() in seen:
                continue
            seen.add(title.lower())
            titles.append({
                "title": title,
                "thumb": (m.get("coverImage") or {}).get("large") or "",
                "format": m.get("format") or "",
                "score": m.get("averageScore") or 0,
                "year": m.get("seasonYear") or 0,
            })
        ttl = _FULL_TTL if len(good) == _REQUESTS else _PARTIAL_TTL
        _index[nsfw] = (titles, time.time() + ttl)
        return titles


async def browse(letter: str, page: int, nsfw: bool = False) -> dict:
    """letter is 'A'-'Z', or '#' for titles that don't start with a letter."""
    titles = await _load(nsfw)
    if letter == "#":
        matches = [t for t in titles if not t["title"][0].isalpha()]
    else:
        matches = [t for t in titles if t["title"][0].upper() == letter]
    start = (page - 1) * PER_PAGE
    return {
        "results": matches[start:start + PER_PAGE],
        "has_next": start + PER_PAGE < len(matches),
        "total": len(matches),
    }
