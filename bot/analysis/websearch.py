"""Our own web search + page reader for the AI research passes.

The API gateway's server-side web_search / web_fetch tools return
`error_code='unavailable'` (confirmed 2026-10-15 on every model and tool version), so
the research passes were coming back empty ("форма, составы, таблица ... отсутствуют").
Instead the model gets two ordinary client tools that we execute ourselves:

- web_search(query): DuckDuckGo's plain-HTML endpoint (no key, no JS), top results
  with title / url / snippet; restricted to allowed domains via `site:` when the
  pass is source-specific (HLTV, Flashscore, football-lineups...).
- fetch_page(url): GET the page and return its visible text, trimmed.

Pages behind bot protection (Cloudflare 403 etc.) simply come back as an error string
-- never bypassed.
"""
from __future__ import annotations

import html as _html
import os
import re
from urllib.parse import parse_qs, unquote, urlparse

import httpx

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
MAX_RESULTS = 8
PAGE_CHARS = 7000

TOOLS = [
    {
        "name": "web_search",
        "description": "Поиск в интернете (Google). Возвращает до 8 результатов: заголовок, ссылка, "
                       "фрагмент. Пиши конкретные запросы, можно на английском и русском.",
        "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    },
    {
        "name": "fetch_page",
        "description": "Открыть страницу по ссылке и получить её текст (первые ~7000 символов).",
        "input_schema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]},
    },
]

_RESULT = re.compile(r'class="result__a" href="([^"]+)"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</a>', re.S)


def _clean(s: str) -> str:
    return _html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def _real_url(href: str) -> str:
    if "uddg=" in href:
        return unquote(parse_qs(urlparse(href if href.startswith("http") else "https:" + href).query).get("uddg", [href])[0])
    return href if href.startswith("http") else "https:" + href


def _allowed(url: str, domains: list[str] | None) -> bool:
    if not domains:
        return True
    host = urlparse(url).netloc.lower()
    return any(host == d or host.endswith("." + d) for d in domains)


# Serper (Google results via API, owner 2026-12-09): the gateway's search models stopped
# searching after the relay key change (they answer "нет доступа к интернету"). When
# SERPER_API_KEY is set it is THE search provider and the gateway fast path is skipped.
SERPER_URL = "https://google.serper.dev/search"


def serper_available() -> bool:
    return bool(os.environ.get("SERPER_API_KEY", "").strip())


async def _serper_search(client: httpx.AsyncClient, query: str, domains: list[str] | None) -> str:
    q = query
    if domains:
        q += " (" + " OR ".join(f"site:{d}" for d in domains[:5]) + ")"
    try:
        r = await client.post(SERPER_URL, headers={"X-API-KEY": os.environ["SERPER_API_KEY"].strip()},
                              json={"q": q, "num": MAX_RESULTS}, timeout=20)
        r.raise_for_status()
        d = r.json()
    except (httpx.HTTPError, ValueError, KeyError):
        return ""
    out = []
    ab = d.get("answerBox") or {}
    if ab.get("answer") or ab.get("snippet"):
        out.append(f"Быстрый ответ: {ab.get('answer') or ab.get('snippet')}")
    sp = d.get("sportsResults") or {}
    if sp:
        out.append("Спорт-виджет Google: " + str(sp)[:1500])
    for it in (d.get("organic") or [])[:MAX_RESULTS]:
        url = it.get("link", "")
        if not _allowed(url, domains):
            continue
        out.append(f"- {it.get('title', '')}\n  {url}\n  {it.get('date', '')} {it.get('snippet', '')}".rstrip())
    return "\n".join(out)


SEARCH_MODEL = os.environ.get("WEBSEARCH_MODEL", "gpt-5.6-luna")
# the gateway search is slow (70-140 s, 2026-10-26): cap each pass so an analysis never hangs
RESEARCH_TIMEOUT = 90


async def _gateway_search(client: httpx.AsyncClient, query: str, domains: list[str] | None) -> str:
    """Web search through the gateway's OpenAI-compatible Responses API with the
    built-in web_search tool (2026-10-25): DuckDuckGo and Bing started serving the
    server a captcha, so this is the primary search now. Cheap model (×0.38)."""
    base = os.environ.get("ANTHROPIC_BASE_URL", "").rstrip("/")
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not base or not key:
        return ""
    tool: dict = {"type": "web_search"}
    if domains:
        tool["filters"] = {"allowed_domains": domains[:10]}
    prompt = (f"Найди в интернете: {query}\n"
              + (f"Ищи только на сайтах: {', '.join(domains)}.\n" if domains else "")
              + "Дай 5-8 самых полезных результатов: заголовок, ссылка и ключевые факты с цифрами "
                "(счета, даты, статистика). Только найденное, без выдумок, по-русски.")
    try:
        r = await client.post(f"{base}/v1/responses", headers={"Authorization": f"Bearer {key}"},
                              json={"model": SEARCH_MODEL, "tools": [tool], "input": prompt}, timeout=120)
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError):
        return ""
    if not any(o.get("type") == "web_search_call" for o in data.get("output", [])):
        return ""  # the model answered from memory ("нет доступа к интернету") -- not a search result
    texts = [c.get("text", "") for o in data.get("output", []) if o.get("type") == "message"
             for c in o.get("content", []) if c.get("text")]
    return "\n".join(texts).strip()


def gateway_available() -> bool:
    return bool(os.environ.get("ANTHROPIC_BASE_URL") and os.environ.get("ANTHROPIC_API_KEY"))


async def research(client: httpx.AsyncClient, instructions: str, task: str, domains: list[str] | None = None) -> str:
    """A whole research pass in one call: the gateway's search model gets the pass's
    instructions + the match, searches the web on its own (several queries) and returns
    the fact list. "" on any failure."""
    base = os.environ.get("ANTHROPIC_BASE_URL", "").rstrip("/")
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not base or not key:
        return ""
    tool: dict = {"type": "web_search"}
    if domains:
        tool["filters"] = {"allowed_domains": domains[:10]}
    try:
        r = await client.post(f"{base}/v1/responses", headers={"Authorization": f"Bearer {key}"},
                              json={"model": SEARCH_MODEL, "tools": [tool], "instructions": instructions,
                                    "max_tool_calls": 3, "reasoning": {"effort": "low"},
                                    "input": task + "\nНайди это в интернете и выпиши факты по инструкции."},
                              timeout=RESEARCH_TIMEOUT)
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError):
        return ""
    if not any(o.get("type") == "web_search_call" for o in data.get("output", [])):
        return ""  # no real search happened (relay key without web search, 2026-12)
    texts = [c.get("text", "") for o in data.get("output", []) if o.get("type") == "message"
             for c in o.get("content", []) if c.get("text")]
    return "\n".join(texts).strip()


# Tavily (owner 2026-12-09, free plan ~1000 searches/month): used only where ESPN has no
# data (KHL, Euroleague, tennis, esports...), with a hard daily cap so the month lasts.
TAVILY_URL = "https://api.tavily.com/search"
TAVILY_DAILY_CAP = int(os.environ.get("TAVILY_DAILY_CAP", "30"))
_tavily_used: dict[str, int] = {}


def tavily_available() -> bool:
    return bool(os.environ.get("TAVILY_API_KEY", "").strip())


def tavily_left_today() -> int:
    from datetime import datetime, timezone

    return TAVILY_DAILY_CAP - _tavily_used.get(datetime.now(timezone.utc).date().isoformat(), 0)


def _tavily_take() -> bool:
    from datetime import datetime, timezone

    day = datetime.now(timezone.utc).date().isoformat()
    if _tavily_used.get(day, 0) >= TAVILY_DAILY_CAP:
        return False
    _tavily_used.clear() if day not in _tavily_used else None
    _tavily_used[day] = _tavily_used.get(day, 0) + 1
    return True


async def _tavily_search(client: httpx.AsyncClient, query: str, domains: list[str] | None) -> str:
    body: dict = {"query": query, "max_results": 6, "search_depth": "basic", "include_answer": True}
    if domains:
        body["include_domains"] = domains[:10]
    try:
        r = await client.post(TAVILY_URL, json=body, timeout=30,
                              headers={"Authorization": f"Bearer {os.environ['TAVILY_API_KEY'].strip()}"})
        r.raise_for_status()
        d = r.json()
    except (httpx.HTTPError, ValueError, KeyError):
        return ""
    out = [f"Краткий ответ: {d['answer']}"] if d.get("answer") else []
    for it in (d.get("results") or [])[:6]:
        out.append(f"- {it.get('title', '')}\n  {it.get('url', '')}\n  {(it.get('content') or '')[:600]}")
    return "\n".join(out)


async def search(client: httpx.AsyncClient, query: str, domains: list[str] | None = None) -> str:
    if serper_available():
        return await _serper_search(client, query, domains) or "Ничего не найдено."
    if tavily_available():
        if not _tavily_take():
            return "Лимит поиска на сегодня исчерпан."
        return await _tavily_search(client, query, domains) or "Ничего не найдено."
    found = await _gateway_search(client, query, domains)
    if found:
        return found
    q = query
    if domains:
        q += " " + " OR ".join(f"site:{d}" for d in domains[:3])
    try:
        r = await client.post("https://html.duckduckgo.com/html/", data={"q": q},
                              headers={"User-Agent": UA}, timeout=15)
        r.raise_for_status()
    except httpx.HTTPError as e:
        return f"Ошибка поиска: {e.__class__.__name__}"
    out = []
    for href, title, snippet in _RESULT.findall(r.text):
        url = _real_url(_html.unescape(href))
        if "duckduckgo.com/y.js" in url or not _allowed(url, domains):
            continue
        out.append(f"- {_clean(title)}\n  {url}\n  {_clean(snippet)}")
        if len(out) >= MAX_RESULTS:
            break
    return "\n".join(out) or "Ничего не найдено."


async def fetch(client: httpx.AsyncClient, url: str, domains: list[str] | None = None) -> str:
    if not url.startswith("http"):
        return "Некорректная ссылка."
    if not _allowed(url, domains):
        return "Эта ссылка вне разрешённых сайтов для этого поиска."
    try:
        r = await client.get(url, headers={"User-Agent": UA, "Accept-Language": "ru,en;q=0.8"},
                             timeout=15, follow_redirects=True)
    except httpx.HTTPError as e:
        return f"Страница недоступна: {e.__class__.__name__}"
    if r.status_code != 200:
        return f"Страница недоступна (HTTP {r.status_code})."
    text = r.text
    text = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", text)
    text = _clean(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text[:PAGE_CHARS] or "Пустая страница."
