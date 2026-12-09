"""Crest -> transparent PNG (owner 2026-12-10). Some crests (TheSportsDB's NiP...) come
as a pale logo on an opaque white square, invisible on our dark UI. The background is
whatever solid colour touches the corners: flood-fill it from all four corners to alpha 0.
Crests that already have transparency pass through unchanged (re-encoded as PNG)."""
from __future__ import annotations

import asyncio
import hashlib
import io
from pathlib import Path
from urllib.parse import urlparse

import httpx

CACHE = Path("data/logo_png")
ALLOWED = ("thesportsdb.com", "espncdn.com", "api-sports.io", "media.api-sports.io")
TOL = 38  # colour distance still counted as "background"


def _allowed(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return urlparse(url).scheme == "https" and any(host == d or host.endswith("." + d) for d in ALLOWED)


def make_transparent(raw: bytes) -> bytes:
    from PIL import Image

    im = Image.open(io.BytesIO(raw)).convert("RGBA")
    im.thumbnail((128, 128))
    w, h = im.size
    px = im.load()
    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    if all(px[c][3] < 20 for c in corners):  # already transparent around the crest
        out = io.BytesIO()
        im.save(out, "PNG")
        return out.getvalue()
    bg = px[0, 0][:3]

    def near(p) -> bool:
        return p[3] > 0 and sum(abs(p[i] - bg[i]) for i in range(3)) <= TOL

    seen = set()
    stack = [c for c in corners if near(px[c])]
    while stack:
        x, y = stack.pop()
        if (x, y) in seen or not (0 <= x < w and 0 <= y < h) or not near(px[x, y]):
            continue
        seen.add((x, y))
        r, g, b, _ = px[x, y]
        px[x, y] = (r, g, b, 0)
        stack.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


async def transparent_logo(url: str) -> Path | None:
    if not _allowed(url):
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".png")
    if path.exists():
        return path
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
            r = await c.get(url, headers={"User-Agent": "okhttp/4.9"})
            r.raise_for_status()
        data = await asyncio.to_thread(make_transparent, r.content)
    except Exception:
        return None
    path.write_bytes(data)
    return path
