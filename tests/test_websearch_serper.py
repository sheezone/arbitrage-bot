import asyncio

import httpx

from bot.analysis import websearch


def _client(payload: dict, seen: list) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=payload)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_serper_is_used_when_key_set(monkeypatch):
    monkeypatch.setenv("SERPER_API_KEY", "test-key")
    payload = {
        "answerBox": {"answer": "Warriors 118-110"},
        "organic": [
            {"title": "Pelicans vs Warriors", "link": "https://www.espn.com/nba/game/1", "snippet": "Curry 31 pts", "date": "Dec 7, 2026"},
            {"title": "Other", "link": "https://example.org/x", "snippet": "zzz"},
        ],
    }
    seen: list = []

    async def run():
        async with _client(payload, seen) as c:
            return await websearch.search(c, "pelicans warriors", ["espn.com"])

    out = asyncio.run(run())
    assert seen and seen[0].url == websearch.SERPER_URL
    assert seen[0].headers["X-API-KEY"] == "test-key"
    assert "site:espn.com" in seen[0].content.decode()
    assert "Warriors 118-110" in out
    assert "https://www.espn.com/nba/game/1" in out and "Curry 31 pts" in out
    assert "example.org" not in out  # filtered by allowed domains


def test_gateway_answer_without_real_search_is_ignored(monkeypatch):
    monkeypatch.delenv("SERPER_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://relay.test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    payload = {"output": [{"type": "message", "content": [{"text": "У меня нет доступа к интернету"}]}]}

    async def run():
        async with _client(payload, []) as c:
            return await websearch.research(c, "instr", "task")

    assert asyncio.run(run()) == ""
