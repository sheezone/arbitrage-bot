"""Free match context from ESPN's open site JSON (no key, no signup) -- owner 2026-12-09.

After the relay key change the gateway's web search stopped working, so the analysis
was running on odds alone. ESPN publishes, per game: injuries for both teams, each
team's last five games, the season series / head-to-head, its own win-probability
model (BPI / predictor), standings and fresh news. This module finds the game on the
league scoreboard by date + both team names (our names are Russian, ESPN's English,
so names are transliterated and fuzzy-matched -- both teams of one game must match),
then condenses the game summary into a short text block for the prompt.

Best effort throughout: any failure returns "" and the analysis runs on the rest.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

import httpx

logger = logging.getLogger(__name__)

SITE = "https://site.api.espn.com/apis/site/v2/sports"
# ESPN's edge 403s User-Agents containing "Mozilla"/"bot" (see bot/webapp/team_form.py)
HEADERS = {"User-Agent": "okhttp/4.9"}
TIMEOUT = 12.0
MAX_CHARS = 4500

# Our league string (betcity/fonbet, Russian) -> ESPN sport/league path. First match wins.
LEAGUES: list[tuple[tuple[str, ...], str]] = [
    (("НХЛ", "NHL"), "hockey/nhl"),
    (("НБА", "NBA"), "basketball/nba"),
    (("НФЛ", "NFL"), "football/nfl"),
    (("Лига Чемпионов УЕФА", "Лига чемпионов УЕФА"), "soccer/uefa.champions"),
    (("Лига Европы УЕФА",), "soccer/uefa.europa"),
    (("Лига конференций",), "soccer/uefa.europa.conf"),
    (("Лига наций УЕФА",), "soccer/uefa.nations"),
    (("Англия. Премьер-Лига",), "soccer/eng.1"),
    (("Англия. Чемпионшип",), "soccer/eng.2"),
    (("Испания. Примера",), "soccer/esp.1"),
    (("Италия. Серия А",), "soccer/ita.1"),
    (("Германия. Бундеслига",), "soccer/ger.1"),
    (("Франция. Лига 1",), "soccer/fra.1"),
    (("Нидерланды. Эредивизи",), "soccer/ned.1"),
    (("Португалия. Премьер-Лига", "Португалия. Примейра"), "soccer/por.1"),
    (("Россия. Премьер-Лига",), "soccer/rus.1"),
    (("Турция. Суперлига",), "soccer/tur.1"),
    (("Испания. Кубок",), "soccer/esp.copa_del_rey"),
    (("Англия. Кубок",), "soccer/eng.fa"),
    (("Германия. Кубок",), "soccer/ger.dfb_pokal"),
]

_TR = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "",
    "э": "e", "ю": "yu", "я": "ya",
}
# common Russian renderings of English city/club words
_WORDS = {"нью": "new", "сент": "saint", "сан": "san", "лос": "los", "анджелес": "angeles", "йорк": "york",
          "стэйт": "state", "стейт": "state", "сити": "city", "юнайтед": "united", "сиксерс": "76ers"}


def league_path(league: str) -> str | None:
    for keys, path in LEAGUES:
        if any(k.lower() in (league or "").lower() for k in keys):
            return path
    return None


def _latin(name: str) -> str:
    words = re.split(r"[\s\-]+", name.lower())
    out = []
    for w in words:
        w = _WORDS.get(w, w)
        out.append("".join(_TR.get(ch, ch) for ch in w))
    s = " ".join(out)
    # k/c and similar sound-alikes: compare on a folded alphabet
    return re.sub(r"[^a-z0-9 ]", "", s)


def _fold(s: str) -> str:
    s = re.sub(r"[^a-z0-9 ]", "", s.lower())
    return s.replace("c", "k").replace("ck", "k").replace("x", "ks").replace("w", "v").replace("ph", "f")


def _variants(team: dict) -> list[str]:
    keys = ("displayName", "shortDisplayName", "name", "location", "nickname", "abbreviation")
    return [_fold(str(team.get(k, ""))) for k in keys if team.get(k)]


def name_score(ours: str, team: dict) -> float:
    cands = {_fold(_latin(ours))}
    try:
        from bot.webapp.football_stats import resolve_search_name

        cands.add(_fold(resolve_search_name(ours)))
    except Exception:
        pass
    best = 0.0
    for c in cands:
        for v in _variants(team):
            if not c or not v:
                continue
            if c == v:
                return 1.0
            r = SequenceMatcher(None, c, v).ratio()
            if len(c) >= 4 and (c in v or v in c):
                r = max(r, 0.85)
            best = max(best, r)
    return best


async def _get(client: httpx.AsyncClient, url: str, params: dict | None = None) -> dict | None:
    try:
        r = await client.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError):
        return None


async def find_event(client: httpx.AsyncClient, path: str, team_a: str, team_b: str,
                     start_utc: datetime | None) -> str | None:
    day = (start_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    dates = [(day + timedelta(days=d)).strftime("%Y%m%d") for d in (0, -1, 1)]
    boards = await asyncio.gather(*[_get(client, f"{SITE}/{path}/scoreboard", {"dates": d}) for d in dates])
    best_id, best = None, 0.0
    for board in boards:
        for ev in (board or {}).get("events", []):
            try:
                comps = ev["competitions"][0]["competitors"]
                t1, t2 = comps[0]["team"], comps[1]["team"]
            except (KeyError, IndexError):
                continue
            straight = (name_score(team_a, t1), name_score(team_b, t2))
            crossed = (name_score(team_a, t2), name_score(team_b, t1))
            pair = max(straight, crossed, key=lambda p: (min(p), sum(p)))
            if min(pair) >= 0.55 and sum(pair) > best:
                best_id, best = str(ev.get("id")), sum(pair)
    return best_id


def _injuries(data: dict) -> list[str]:
    out = []
    for block in data.get("injuries") or []:
        team = (block.get("team") or {}).get("displayName", "")
        items = []
        for inj in (block.get("injuries") or [])[:10]:
            ath = (inj.get("athlete") or {})
            pos = ((ath.get("position") or {}).get("abbreviation") or "")
            det = inj.get("details") or {}
            why = det.get("type") or ""
            ret = det.get("returnDate") or ""
            items.append(f"{ath.get('displayName', '?')}{f' ({pos})' if pos else ''} — {inj.get('status', '')}"
                         + (f", {why}" if why else "") + (f", вернётся ~{ret[:10]}" if ret else ""))
        if team:
            out.append(f"{team}: " + ("; ".join(items) if items else "травмированных нет"))
    return out


def _last_five(data: dict) -> list[str]:
    out = []
    for block in data.get("lastFiveGames") or []:
        team = (block.get("team") or {}).get("displayName", "")
        games = []
        for g in (block.get("events") or [])[:5]:
            res = g.get("gameResult", "")
            opp = (g.get("opponent") or {}).get("displayName", "")
            at = "в гостях у" if g.get("atVs") == "@" else "дома с"
            games.append(f"{res} {g.get('score', '')} {at} {opp}".strip())
        if team and games:
            out.append(f"{team}: " + ", ".join(games))
    return out


def _series(data: dict) -> list[str]:
    out = []
    for s in data.get("seasonseries") or []:
        if s.get("summary"):
            out.append(s["summary"])
        for e in (s.get("events") or [])[:4]:
            comps = e.get("competitors") or []
            if len(comps) == 2:
                out.append(" — ".join(f"{(c.get('team') or {}).get('abbreviation', '')} {c.get('score', '')}" for c in comps)
                           + f" ({(e.get('date') or '')[:10]})")
    for h in (data.get("headToHeadGames") or [])[:1]:
        for e in (h.get("events") or [])[:5]:
            out.append(f"{(e.get('gameDate') or '')[:10]}: {e.get('homeTeamScore', '')}:{e.get('awayTeamScore', '')} "
                       f"{e.get('gameResult', '')}".strip())
    return out


def _predictor(data: dict) -> str:
    p = data.get("predictor") or {}
    home, away = p.get("homeTeam") or {}, p.get("awayTeam") or {}
    hp, ap = home.get("gameProjection"), away.get("gameProjection")
    if hp is None and ap is None:
        return ""
    return f"Модель ESPN: хозяева {hp}% / гости {ap}%"


def _news(data: dict) -> list[str]:
    arts = ((data.get("news") or {}).get("articles") or [])[:5]
    return [f"{a.get('headline', '')} — {a.get('description', '')}".strip(" —") for a in arts if a.get("headline")]


def _team_form(data: dict, start: datetime | None) -> dict[str, dict]:
    """Per team from lastFiveGames: W/D/L, scored/conceded per game, days of rest."""
    out = {}
    for block in data.get("lastFiveGames") or []:
        team = block.get("team") or {}
        tid, name = str(team.get("id", "")), team.get("displayName", "")
        w = d = l = 0
        gf = ga = n = 0
        last = None
        for g in (block.get("events") or [])[:5]:
            try:
                hs, as_ = int(g.get("homeTeamScore")), int(g.get("awayTeamScore"))
            except (TypeError, ValueError):
                continue
            home = str(g.get("homeTeamId")) == tid
            f, a = (hs, as_) if home else (as_, hs)
            gf, ga, n = gf + f, ga + a, n + 1
            r = g.get("gameResult", "")
            w, d, l = w + (r == "W"), d + (r == "D"), l + (r == "L")
            try:
                gd = datetime.fromisoformat(g["gameDate"].replace("Z", "+00:00"))
                last = gd if last is None or gd > last else last
            except (KeyError, ValueError):
                pass
        if name and n:
            rest = (start - last).days if (start and last) else None
            out[name] = {"w": w, "d": d, "l": l, "gf": gf / n, "ga": ga / n, "n": n, "rest": rest}
    return out


def _poisson_1x2(la: float, lb: float) -> tuple[int, int, int, int]:
    """P1 / X / P2 and P(total > 2.5) in % from two Poisson goal rates."""
    from math import exp, factorial

    pa = [exp(-la) * la ** k / factorial(k) for k in range(11)]
    pb = [exp(-lb) * lb ** k / factorial(k) for k in range(11)]
    p1 = sum(pa[i] * pb[j] for i in range(11) for j in range(11) if i > j)
    px = sum(pa[i] * pb[i] for i in range(11))
    over = 1 - sum(pa[i] * pb[j] for i in range(11) for j in range(11) if i + j <= 2)
    return round(p1 * 100), round(px * 100), round((1 - p1 - px) * 100), round(over * 100)


def calc_block(data: dict, path: str, start: datetime | None) -> str:
    """«Готовые расчёты» (owner 2026-12-11): numbers the AI starts from and only adjusts
    for injuries / motivation -- form rates, expected score, rest days."""
    form = _team_form(data, start)
    comp = ((data.get("header") or {}).get("competitions") or [{}])[0]
    sides = {}
    for c in comp.get("competitors") or []:
        sides[c.get("homeAway")] = (c.get("team") or {}).get("displayName", "")
    home, away = sides.get("home"), sides.get("away")
    if not home or not away or home not in form or away not in form:
        return ""
    h, a = form[home], form[away]
    lines = ["Расчёт по последним матчам (ESPN), стартовая точка для прогноза:"]
    for nm, f, side in ((home, h, "дома"), (away, a, "в гостях")):
        rest = f["rest"]
        tired = " — ИГРАЛИ ВЧЕРА (усталость)" if rest is not None and rest <= 1 else ""
        lines.append(f"- {nm} ({side}): {f['w']}В-{f['d']}Н-{f['l']}П за {f['n']}, забивают {f['gf']:.1f}, "
                     f"пропускают {f['ga']:.1f} за игру" + (f", отдых {rest} дн.{tired}" if rest is not None else ""))
    exp_h = (h["gf"] + a["ga"]) / 2
    exp_a = (a["gf"] + h["ga"]) / 2
    if path.startswith("soccer"):
        lh, la = max(.2, exp_h * 1.1), max(.2, exp_a * .9)  # home advantage
        p1, px, p2, over = _poisson_1x2(lh, la)
        lines.append(f"- Ожидаемые голы: {lh:.1f} : {la:.1f} → П1 {p1}% / Х {px}% / П2 {p2}%, ТБ 2.5 — {over}%")
    else:
        lines.append(f"- Ожидаемый счёт: {exp_h:.1f} : {exp_a:.1f}, ожидаемый тотал ≈ {exp_h + exp_a:.1f}")
    lines.append("Используй эти цифры как базу и поправляй их только конкретными фактами (травмы, составы, мотивация).")
    return "\n".join(lines)


def _lineups(data: dict) -> list[str]:
    """Confirmed starting lineups when ESPN already has them (~1 h before kick-off)."""
    out = []
    for r in data.get("rosters") or []:
        team = (r.get("team") or {}).get("displayName", "")
        starters = [(p.get("athlete") or {}).get("displayName", "") for p in (r.get("roster") or []) if p.get("starter")]
        if team and starters:
            out.append(f"{team}: " + ", ".join(s for s in starters if s))
    return out


def summarize(data: dict) -> str:
    parts = []
    comp = ((data.get("header") or {}).get("competitions") or [{}])[0]
    teams = []
    for c in comp.get("competitors") or []:
        rec = ", ".join(r.get("summary", "") for r in (c.get("record") or [])[:2] if r.get("summary"))
        side = "хозяева" if c.get("homeAway") == "home" else "гости"
        teams.append(f"{(c.get('team') or {}).get('displayName', '')} ({side}{', ' + rec if rec else ''})")
    if teams:
        parts.append("Команды: " + " vs ".join(teams))
    if pr := _predictor(data):
        parts.append(pr)
    for title, rows in (("Стартовые составы (подтверждены)", _lineups(data)), ("Травмы", _injuries(data)), ("Последние 5 игр", _last_five(data)),
                        ("Личные встречи / серия сезона", _series(data)), ("Новости ESPN", _news(data))):
        if rows:
            parts.append(f"{title}:\n" + "\n".join(f"- {r}" for r in rows))
    return "\n".join(parts)[:MAX_CHARS]


# W/D/L strips per match for the app's form dots (owner 2026-12-14), picked up by the analyzer
FORMS: dict[str, dict] = {}


def _form_strings(data: dict) -> dict | None:
    comp = ((data.get("header") or {}).get("competitions") or [{}])[0]
    ids = {c.get("homeAway"): str((c.get("team") or {}).get("id", "")) for c in comp.get("competitors") or []}
    out = {}
    for block in data.get("lastFiveGames") or []:
        tid = str((block.get("team") or {}).get("id", ""))
        side = "a" if tid == ids.get("home") else "b" if tid == ids.get("away") else None
        res = [g.get("gameResult", "") for g in (block.get("events") or []) if g.get("gameResult") in ("W", "D", "L")]
        if side and res:
            out[side] = "".join(res[-5:])  # ESPN lists oldest first, same as the app
    return out if len(out) == 2 else None


async def match_context(match) -> str:
    """ESPN facts for one match as a prompt block, or "" (unknown league / not found)."""
    path = league_path(getattr(match, "league", "") or "")
    if not path:
        return ""
    start = getattr(match, "start_utc", None)
    if start is not None and start.year < 2000:
        start = None
    try:
        async with httpx.AsyncClient() as client:
            event_id = await find_event(client, path, match.team_a, match.team_b, start)
            if not event_id:
                return ""
            data = await _get(client, f"{SITE}/{path}/summary", {"event": event_id})
            text = summarize(data or {})
            calc = calc_block(data or {}, path, start)
            form = _form_strings(data or {})
            if form and getattr(match, "id", None):
                FORMS[match.id] = form
            if calc:
                text = calc + "\n\n" + text
    except Exception:
        logger.warning("ESPN context failed for %s", getattr(match, "id", "?"), exc_info=True)
        return ""
    return f"Данные ESPN (официальная статистика, свежие):\n{text}" if text else ""
