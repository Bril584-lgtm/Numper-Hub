"""GogoAnime (gogoanime.by) source — independent fallback when AllAnime is down.

Site migrated from anitaku.pe (now bot-walled) to a WordPress "player-type-link"
theme. Episode pages expose a mix of servers: some carry a direct embed URL
(data-plain-url, e.g. megaplay.su) that's handed straight to Playwright; others
only carry an encrypted payload that must be replayed through the site's own
player.php endpoint, which sits behind a Cloudflare Turnstile challenge — those
are skipped rather than automated around.
"""
import html
import re
import httpx
from . import playwright_extractor

BASE = "https://gogoanime.by"
AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
HEADERS = {"User-Agent": AGENT, "Referer": BASE}

_ARTICLE_RE = re.compile(
    r'<a href="https://gogoanime\.by/series/([^"/]+)/" itemprop="url" title="([^"]+)"[^>]*>.*?'
    r'<img src="([^"]+)"[^>]*class="ts-post-image.*?'
    r'</a>',
    re.S,
)

_EP_ITEM_RE = re.compile(
    r'class="episode-item" data-episode-number="(\d+)">\s*<a href="([^"]+)">',
    re.S,
)

_PLAYER_LI_RE = re.compile(r"<li class='player-type-link[^']*'(.*?)>", re.S)


def _attr(attrs: str, name: str) -> str:
    m = re.search(rf"data-{name}=['\"]([^'\"]*)['\"]", attrs)
    return html.unescape(m.group(1)) if m else ""


async def search(query: str, dub: bool = False) -> list[dict]:
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=15, follow_redirects=True) as client:
            r = await client.get(f"{BASE}/", params={"s": query})
            html_text = r.text
    except Exception:
        return []

    results = []
    for m in _ARTICLE_RE.finditer(html_text):
        slug, title, thumb = m.group(1), html.unescape(m.group(2)), m.group(3)
        is_dub = "dub" in title.lower() or "dub" in slug.lower()
        if dub and not is_dub:
            continue
        if not dub and is_dub:
            continue
        results.append({
            "id": slug,
            "title": title,
            "episodes": 0,
            "thumb": thumb,
            "source": "gogoanime",
        })
    return results[:20]


async def _fetch_episode_map(slug: str) -> dict[int, str]:
    async with httpx.AsyncClient(headers=HEADERS, timeout=15, follow_redirects=True) as client:
        r = await client.get(f"{BASE}/series/{slug}/")
        html_text = r.text
    return {int(num): url for num, url in _EP_ITEM_RE.findall(html_text)}


async def get_episode_count(slug: str) -> int:
    try:
        eps = await _fetch_episode_map(slug)
        return max(eps, default=0)
    except Exception:
        return 0


async def get_stream(slug: str, ep: int, dub: bool = False) -> dict:
    try:
        eps = await _fetch_episode_map(slug)
    except Exception as e:
        return {"error": f"GogoAnime fetch failed: {e}"}

    ep_url = eps.get(ep)
    if not ep_url:
        return {"error": "GogoAnime: episode not found"}

    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=15, follow_redirects=True) as client:
            r = await client.get(ep_url)
            html_text = r.text
    except Exception as e:
        return {"error": f"GogoAnime fetch failed: {e}"}

    plain_urls = [_attr(m.group(1), "plain-url") for m in _PLAYER_LI_RE.finditer(html_text)]
    embed_url = next((u for u in plain_urls if u), "")

    if not embed_url:
        # Last-resort: plain <iframe src="..."> somewhere on the page
        m = re.search(r'<iframe[^>]+src="(https?://[^"]+)"', html_text)
        if m:
            embed_url = m.group(1)

    if not embed_url:
        return {"error": "GogoAnime: no direct-embed server available for this episode (other servers require solving a Cloudflare challenge)"}

    try:
        stream = await playwright_extractor.extract_stream(embed_url)
        if stream:
            stype = "hls" if ".m3u8" in stream else "mp4"
            return {"url": stream, "type": stype, "source": "gogoanime"}
    except Exception as e:
        return {"error": f"GogoAnime Playwright failed: {e}"}

    return {"error": "GogoAnime: stream extraction failed"}
