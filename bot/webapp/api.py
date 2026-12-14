"""JSON API backing the Telegram Mini App (bot/webapp/static/*) -- the same data/actions
as the button-based bot UI in bot/handlers/commands.py, reusing its business logic
(billing, monitor helpers, repository) rather than reimplementing any of it. Every
endpoint requires a valid Telegram `initData` (see auth.py) in the `Authorization: tma
<initData>` header -- there is no other auth, so a request with a missing/invalid/expired
one is rejected outright rather than falling back to some anonymous/demo mode."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl

import httpx
from aiogram import Bot
from aiogram.types import LabeledPrice
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from bot.core import billing
from bot.core.emoji import vi
from bot.core.arbitrage import calc_stakes
from bot.analysis.ai import AI_FREE_PER_DAY, AI_PAID_PER_DAY, AI_TRIAL_PER_DAY
from bot.core.flags import national_flag
from bot.analysis.catalog import SPORTS, FootballMatch, _name_score, combat_disciplines, esports_games, football_countries, find_match, get_catalog, get_full_line, match_by_teams
from bot.analysis.picks import SHOWN_PICKS_HOURS, build_expresses, express_key, pick_from_row, upcoming_picks
from bot.core.monitor import BOOKMAKER_URLS, GAME_EMOJI, format_match_start, user_allows_arb, within_time_horizon
from bot.core.state import LatestState
from bot.core.subscription import is_subscribed
from bot.db.repository import Repository, UserSettings
from bot.handlers.commands import (
    BANKROLL_PRESETS,
    GAME_LABELS,
    TIME_HORIZONS,
    _ALL_BOOKMAKER_KEYS,
    _AGGREGATOR_BOOKMAKERS,
    _DIRECT_BOOKMAKERS,
)
from bot.providers import prodamus
from bot.providers.yookassa_api import YooKassaClient
from bot.providers.yookassa_api import is_paid as yookassa_is_paid
from bot.core.payments import credit_yookassa_sbp, poll_yookassa_sbp
from bot.webapp.auth import validate_init_data
from bot.webapp.football_stats import get_match_h2h, get_popular_upcoming_fixtures, search_team_logo
from bot.webapp.news import fetch_team_news, pick_popular_matches
from bot.webapp.football_data import get_team_form as fd_team_form
from bot.webapp.team_form import get_team_form, implied_probabilities
from bot.webapp.team_flags import get_team_flag
from bot.webapp.team_logos import get_nba_logo_url

logger = logging.getLogger(__name__)
_PENDING = object()  # _analyze_bg: the analysis is still running in the background

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Google News RSS is a live web search, not a fast local lookup -- 3 matches x 1 request
# each on every /api/news call would be slow and needlessly hammer it. News doesn't
# change second-to-second, so a short server-side cache is the right trade here. Lives as
# a local inside register_api (see below), NOT a module-level global -- a global would be
# shared across every register_api() call (e.g. each test's own app instance), leaking
# cached state between them instead of each app owning its own.
NEWS_CACHE_TTL_SECONDS = 600

# Separate, much longer cache for the real-fixtures lookup (get_popular_upcoming_fixtures)
# -- it costs 1-2 API-Football requests against the free tier's 100/day cap, so refreshing
# it on the same 10-minute cadence as headlines (up to 144x/day) would blow through the
# quota fast. An hour is plenty fresh for "what's kicking off in the next 24h".
FIXTURES_CACHE_TTL_SECONDS = 3600


def _ava_sig(cid: int) -> str:
    return hmac.new(_bot_token().encode(), f"ava:{cid}".encode(), hashlib.sha256).hexdigest()[:24]


def _bot_token() -> str:
    return os.environ.get("BOT_TOKEN", "")


def _auth(authorization: str | None) -> int:
    """Returns the caller's chat_id, or raises 401. `Authorization: tma <initData>` is
    Telegram's own recommended header scheme for Mini App backend calls."""
    if not authorization or not authorization.startswith("tma "):
        raise HTTPException(status_code=401, detail="Missing Telegram init data")
    user = validate_init_data(authorization[4:], _bot_token())
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired init data")
    for hook in _AUTH_HOOKS:
        hook(user)
    return int(user["id"])


# create_app() puts its "remember the caller's @username / name" hook here, so the
# admin panel can show nicknames instead of bare chat ids (owner 2026-11-06).
_AUTH_HOOKS: list = []


def _get_user(repo: Repository, chat_id: int) -> UserSettings:
    user = repo.get_user(chat_id)
    if user is None:
        # A real Telegram user who has never pressed /start in the bot itself -- the
        # Mini App is reached through the bot, so this shouldn't normally happen, but
        # upsert rather than 404 so it recovers gracefully if it ever does.
        repo.upsert_user(chat_id)
        user = repo.get_user(chat_id)
    return user


async def _user_out(
    user: UserSettings,
    admin_chat_ids: frozenset[int],
    bot: Bot | None,
    required_channel_id: int | None,
    required_channel_username: str,
) -> dict:
    now = datetime.now(timezone.utc)
    is_admin = billing.is_admin(user, admin_chat_ids)
    subscribed = (
        True
        if required_channel_id is None or is_admin or bot is None
        else await is_subscribed(bot, required_channel_id, user.chat_id)
    )
    return {
        "chat_id": user.chat_id,
        "bankroll": user.bankroll,
        "min_profit_pct": user.min_profit_pct,
        "time_horizons": user.time_horizons,
        "allowed_bookmakers": user.allowed_bookmakers,
        "is_active": user.is_active,
        "muted": user.muted,
        "is_admin": is_admin,
        "language": user.language,
        "has_access": billing.has_access(user, now, admin_chat_ids),
        "on_trial": billing.on_trial(user, now),
        "days_left": billing.days_left(user, now),
        # Mandatory-subscription gate (bot/core/subscription.py) -- mirrors the button
        # bot UI's gate. channel_required tells the frontend whether to even show a gate
        # screen at all; channel_username is what it links "📢 Подписаться" to.
        "channel_required": required_channel_id is not None,
        "is_subscribed": subscribed,
        "channel_username": required_channel_username,
    }


class CouponIn(BaseModel):
    image: str  # base64, no data: prefix
    media_type: str
    consent: bool = False
    consent_channel: bool = False  # 2026-12-08: agreed that the screenshot is posted to our channel


class ScreenshotIn(BaseModel):
    image: str  # base64, no data: prefix
    media_type: str


class PayIn(BaseModel):
    plan_id: str
    method: str  # "stars" | "card" | "sbp"


class SettingsIn(BaseModel):
    bankroll: float | None = None
    min_profit_pct: float | None = None
    time_horizons: list[int] | None = None
    allowed_bookmakers: list[str] | None = None
    muted: bool | None = None
    language: str | None = None


def register_api(
    repo: Repository,
    state: LatestState,
    admin_chat_ids: frozenset[int],
    api_football_key: str = "",
    bot: Bot | None = None,
    required_channel_id: int | None = None,
    required_channel_username: str = "",
    prodamus_secret_key: str = "",
    football_data_key: str = "",
    yookassa_provider_token: str = "",
    yookassa_client: YooKassaClient | None = None,
    bot_username: str = "",
    analyzer=None,
) -> FastAPI:
    """Builds and returns a fresh FastAPI app wired to the given Repository/LatestState --
    NOT a module-level singleton mutated in place. Call this once from bot/main.py with
    the same instances the bot's aiogram handlers and monitor loop use (one shared source
    of truth, not a second copy of the data); tests call it once per Repository too, and a
    shared mutable app would leak routes closed over a previous test's Repository across
    tests (confirmed live -- that's exactly what happened before this was a factory).

    Every route below MUST stay `async def`, never plain `def` -- confirmed by a test
    failure: FastAPI runs sync route functions in a worker-thread pool, but Repository's
    sqlite3 connection was opened on the main thread and sqlite3 objects can only be used
    from the thread that created them (raises ProgrammingError otherwise). `async def`
    routes run directly on the event loop's own thread instead, where Repository already
    lives."""
    app = FastAPI(title="Arbitrage Bot Mini App API")
    # Telegram loads the Mini App inside a webview whose effective origin isn't something
    # to rely on for CORS -- the real access control here is the initData check on every
    # route, not Origin, so this stays permissive rather than fighting webview quirks for
    # no security benefit.
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    seen_names: dict[int, tuple] = {}

    def _remember_name(tg_user: dict) -> None:
        cid = int(tg_user["id"])
        name = " ".join(p for p in (tg_user.get("first_name"), tg_user.get("last_name")) if p)
        val = (tg_user.get("username"), name)
        if seen_names.get(cid) == val:
            return
        seen_names[cid] = val
        try:
            repo.save_user_name(cid, *val)
        except Exception:
            logger.warning("save_user_name failed for %s", cid)

    _AUTH_HOOKS[:] = [_remember_name]

    news_cache: dict = {"at": 0.0, "payload": None}
    fixtures_cache: dict = {"at": 0.0, "payload": None}
    football_logo_cache: dict[str, str | None] = {}

    async def _require_subscribed(chat_id: int) -> None:
        """Mirrors the button bot UI's SubscriptionGateMiddleware (see
        handlers/commands.py) -- called right after _auth() on every endpoint except
        /api/me (which must always succeed so the frontend can read channel_required/
        is_subscribed and show its own gate screen instead of erroring out). A no-op
        when the gate isn't configured, bot wasn't passed in (e.g. most tests), or the
        caller is an admin."""
        if required_channel_id is None or bot is None:
            return
        # chat_id in admin_chat_ids is billing.is_admin's entire check -- doesn't need a
        # real UserSettings row, so this must NOT go through repo.get_user first (an
        # admin's very first request, before any row exists yet, would otherwise fall
        # through to the real subscription check and get wrongly 403'd).
        if chat_id in admin_chat_ids:
            return
        if not await is_subscribed(bot, required_channel_id, chat_id):
            raise HTTPException(status_code=403, detail="Требуется подписка на канал")

    @app.middleware("http")
    async def _no_cache(request, call_next):
        # Telegram's in-app WebView is known to cache static assets aggressively by URL
        # (confirmed live: a JS fix didn't take effect on a reopen of the same Mini App
        # until this was added) -- there's no build step/hashed filenames here to bust
        # that cache otherwise, so just refuse to let anything be cached at all.
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return response

    # ---------------- AI analysis (main section since 2026-10-02) ----------------
    MSK_TZ = timezone(timedelta(hours=3))

    def _is_skip(match_id: str) -> bool:
        row = repo.get_ai_analysis(match_id)
        if row is None:
            return False
        try:
            return bool(json.loads(row["payload"]).get("skip"))
        except ValueError:
            return False

    def _ai_quota(user, now) -> tuple[int | None, set[str]]:
        day = now.astimezone(MSK_TZ).date().isoformat()
        used = repo.ai_usage_today(user.chat_id, day)
        # an analysis where the AI itself said «лучше пропустить» doesn't use up the daily limit
        # (owner 2026-10-31) -- it still shows in the user's ready picks
        used = {m for m in used if not _is_skip(m)}
        if billing.is_admin(user, admin_chat_ids):
            return None, used
        if not billing.has_access(user, now, admin_chat_ids):
            return AI_FREE_PER_DAY, used
        return (AI_PAID_PER_DAY if repo.has_paid(user.chat_id) else AI_TRIAL_PER_DAY), used

    def _quota_out(chat_id: int, limit: int | None, used: set[str]) -> dict:
        """Bonus analyses (+3 per approved winning coupon) are spent one by one once the
        daily limit is used up -- so show them as part of today's limit: 0/5 with 3
        bonus reads 0/8 (owner 2026-12-08), and after spending one it stays x/8."""
        if limit is None:
            return {"limit": None, "used": len(used), "bonus": 0}
        bonus = repo.bonus_analyses(chat_id)
        spent_today = max(0, len(used) - limit)
        return {"limit": limit + bonus + spent_today, "used": len(used), "bonus": bonus}

    def _log(chat_id: int, action: str) -> None:
        # Admin "активность" screen (owner 2026-10-09): admins themselves are never
        # logged, so their own testing/poking around never pollutes the numbers.
        if chat_id in admin_chat_ids:
            return
        try:
            repo.log_activity(chat_id, action)
        except Exception:
            logger.exception("Activity log failed for %s/%s", chat_id, action)

    def _crests(d: dict) -> dict:
        sport = d.get("sport") or "football"
        return {**d, "team_a_logo": repo.team_logo(d["team_a"], sport) or None,
                "team_b_logo": repo.team_logo(d["team_b"], sport) or None}

    def _match_out(m) -> dict:
        return _crests({
            "id": m.id, "team_a": m.team_a, "team_b": m.team_b, "league": m.league, "sport": m.sport,
            "start_utc": m.start_utc.isoformat(), "start_label": format_match_start(m.start_utc.isoformat()),
            "team_a_flag": get_team_flag(m.team_a), "team_b_flag": get_team_flag(m.team_b), "popular": m.is_popular,
        })

    support_cache: dict[str, list[str]] = {}

    async def _support_username(chat_id: int) -> str | None:
        """«Поддержка» opens a DM with an admin. Users are split evenly between the admins
        that have a @username (owner: "50 на 50"), always the same admin for the same
        user (chat_id modulo), so a conversation doesn't hop between people."""
        if "u" not in support_cache:
            names = []
            for admin_id in sorted(admin_chat_ids):
                try:
                    chat = await asyncio.wait_for(bot.get_chat(admin_id), 4) if bot is not None else None  # Telegram hiccups must not hang /api/home
                except Exception:
                    chat = None
                if chat is not None and chat.username:
                    names.append(chat.username)
            if not names:
                return None  # Telegram unavailable -- retry next time instead of caching nothing
            support_cache["u"] = names
        names = support_cache["u"]
        return names[chat_id % len(names)] if names else None

    @app.get("/api/home")
    async def get_home(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        user = _get_user(repo, chat_id)
        _log(chat_id, "open_app")
        now = datetime.now(timezone.utc)
        wins, total = repo.ai_hit_rate()
        limit, used = _ai_quota(user, now)
        picks = upcoming_picks(repo, now)
        return {
            "has_access": billing.has_access(user, now, admin_chat_ids),
            "is_admin": billing.is_admin(user, admin_chat_ids),
            "hit_rate": {"wins": wins, "total": total, "min_total": 20},
            "winner_rate": repo.ai_winner_rate(),
            "ai_quota": _quota_out(chat_id, limit, used),
            "picks_count": len([p for p in picks if p["match_id"] in repo.ai_usage_matches(chat_id)]),
            "express_count": len(build_expresses(picks)),
            "vilki_count": len(state.matches),
            "bot_username": bot_username,
            "support_username": await _support_username(chat_id),
            "vilki_active": user.is_active,
            "vilki_until": user.vilki_until,
            "vilki_run_days": billing.VILKI_RUN_DAYS,
            "trial_days_left": billing.days_left(user, now)
            if billing.on_trial(user, now) and not billing.is_admin(user, admin_chat_ids) else 0,
            "bonus_expresses": repo.bonus_expresses(chat_id),
            "referral": {"days": billing.REFERRAL_BONUS_DAYS, "expresses": billing.REFERRAL_BONUS_EXPRESSES},
            "top_pick": _top_pick(picks, billing.has_access(user, now, admin_chat_ids)),
            "yesterday": _yesterday(now),
            "today_analyses": repo._conn.execute(
                "SELECT COUNT(*) FROM ai_analyses WHERE created_at >= ?", ((now - timedelta(hours=24)).isoformat(),)).fetchone()[0],
            "channel_bonus": {"username": CHANNEL_USERNAME, "days": CHANNEL_BONUS_DAYS,
                              "claimed": repo.alert_sent(f"chbonus_{chat_id}")} if CHANNEL_ID else None,
        }

    def _mini_verdict(p: dict) -> dict | None:
        """One-line AI verdict on a match-list card: who wins and how sure, no bet."""
        pr, pred = p.get("probabilities") or {}, p.get("predicted")
        if not pred:
            return None
        who = {"1": p["team_a"], "2": p["team_b"], "X": "Ничья"}[pred]
        pct = {"1": pr.get("p1"), "2": pr.get("p2"), "X": pr.get("x")}[pred]
        return {"who": who, "pct": pct, "confidence": p["confidence"], "skip": p.get("skip", False),
                "pred": pred, "p1": pr.get("p1") or 0, "x": pr.get("x") or 0, "p2": pr.get("p2") or 0}

    _CONF_RANK = {"очень высокая": 0, "высокая": 1, "средняя": 2, "низкая": 3, "очень низкая": 4}

    def _top_pick(picks: list[dict], access: bool) -> dict | None:
        """Home hero (2026-10-15 redesign): the AI's single most confident upcoming top
        match. The bet itself stays MAX-only, the predicted winner is shown to all."""
        pool = [p for p in picks if p.get("popular") and not p.get("skip") and p.get("probabilities")]
        if not pool:
            return None
        def top_pct(p: dict) -> int:
            pr = p["probabilities"]
            return max(pr.get("p1") or 0, pr.get("x") or 0, pr.get("p2") or 0)

        # most confident first, then the clearest favourite; low-confidence coin-flips
        # never headline the home screen
        pool = [p for p in pool if _CONF_RANK.get(p["confidence"], 5) <= 2] or \
            [p for p in pool if top_pct(p) >= 60]
        if not pool:
            return None
        p = min(pool, key=lambda p: (_CONF_RANK.get(p["confidence"], 5), -top_pct(p), p["start_utc"]))
        out = {k: p[k] for k in ("match_id", "sport", "team_a", "team_b", "league", "start_utc", "confidence",
                                 "probabilities", "predicted")}
        out["start_label"] = format_match_start(p["start_utc"])
        out["label"], out["odds"] = (p["label"], p["odds"]) if access else (None, None)
        if not access:  # owner 2026-12-14: the hero is a teaser, the verdict is MAX-only
            out["probabilities"], out["predicted"], out["confidence"] = None, None, None
        return _crests(out)

    def _yesterday(now: datetime) -> dict:
        msk = timezone(timedelta(hours=3))
        day0 = now.astimezone(msk).replace(hour=0, minute=0, second=0, microsecond=0)
        rows = repo.day_results((day0 - timedelta(days=1)).astimezone(timezone.utc).isoformat(),
                                day0.astimezone(timezone.utc).isoformat())
        wins = [r for r in rows if r["stat_hit"] == "win"]
        # «Вчера ИИ угадал» feed on the home screen (owner 2026-10-23): real hits only
        from bot.analysis.results import predicted_outcome, score_text

        def what_won(r) -> dict:
            # a hit counts if the bet came in OR the predicted winner won -- show WHICH one,
            # never a losing bet under a green tick (owner 2026-10-26)
            if r["result"] == "win":
                return {"label": r["option_label"], "odds": r["odds"], "kind": "bet"}
            pred = predicted_outcome(r["payload"])
            who = {"1": r["team_a"], "2": r["team_b"], "X": "ничья"}.get(pred, "")
            return {"label": f"Угадан победитель: {who}", "odds": None, "kind": "winner"}

        feed = [_crests({"team_a": r["team_a"], "team_b": r["team_b"], "sport": r["sport"], "league": r["league"],
                         "score": score_text(r), **what_won(r)}) for r in wins[:6]]
        return {"wins": len(wins), "total": len(rows), "feed": feed}

    ticker_cache: dict[str, object] = {"at": 0.0, "items": []}

    async def _ticker_items() -> list[dict]:
        """Home-screen news ticker (owner 2026-10-07): live scores of top matches, the
        AI's most confident picks of the day among popular matches, and the latest
        football headlines the news channel published. Cached for a minute."""
        import time as _time

        if _time.time() - ticker_cache["at"] < 60:
            return ticker_cache["items"]  # type: ignore[return-value]
        items: list[dict] = []
        try:
            from bot.core.goal_alerts import live_top_matches
            from bot.providers import fonbet

            async with httpx.AsyncClient(base_url=fonbet.BASE_URL, timeout=20, headers={"User-Agent": "Mozilla/5.0"}) as c:
                raw = (await c.get(fonbet.EVENTS_PATH, params={"lang": "ru", "scopeMarket": fonbet.SCOPE_MARKET})).json()
            for m in live_top_matches(raw)[:8]:
                minute = f" {m['minute']}'" if m["minute"] and 0 < m["minute"] <= 130 else ""
                items.append({"kind": "live", "text": f"🔴 LIVE{minute} · {m['team_a']} {m['s1']}:{m['s2']} {m['team_b']}"})
        except Exception:
            logger.warning("ticker: live scores unavailable", exc_info=True)
        rank = {"очень высокая": 0, "высокая": 1, "средняя": 2}
        picks = [p for p in upcoming_picks(repo, hours=24) if p["confidence"] in rank and p.get("probabilities")]
        picks.sort(key=lambda p: (rank[p["confidence"]], p["start_utc"]))
        for p in picks[:6]:
            pr, who = p["probabilities"], p["predicted"]
            fav = (f"{p['team_a']} {pr['p1']}%" if who == "1" else f"{p['team_b']} {pr['p2']}%" if who == "2"
                   else f"ничья {pr['x']}%")
            emoji = SPORTS.get(p.get("sport", "football"), {}).get("emoji", "⚽")
            items.append({"kind": "pick", "text": f"🧠 ИИ: {emoji} {p['team_a']} — {p['team_b']} · фаворит {fav}"})
        for title in repo.recent_news_titles(6):
            items.append({"kind": "news", "text": f"📰 {title}"})
        # interleave kinds so the strip doesn't read as three blocks
        by = {k: [i for i in items if i["kind"] == k] for k in ("live", "pick", "news")}
        mixed = []
        while any(by.values()):
            for k in ("live", "pick", "news"):
                if by[k]:
                    mixed.append(by[k].pop(0))
        ticker_cache.update(at=_time.time(), items=mixed)
        return mixed

    @app.get("/api/ticker")
    async def get_ticker(authorization: str | None = Header(default=None)):
        _auth(authorization)
        return {"items": await _ticker_items()}

    @app.post("/api/vilki/stop")
    async def post_vilki_stop(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        _get_user(repo, chat_id)
        repo.stop_vilki(chat_id)
        return {"ok": True}

    @app.post("/api/vilki/start")
    async def post_vilki_start(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        user = _get_user(repo, chat_id)
        if not billing.has_access(user, datetime.now(timezone.utc), admin_chat_ids):
            raise HTTPException(status_code=402, detail="Поиск вилок — для подписчиков MAX")
        return {"vilki_until": repo.start_vilki(chat_id, billing.VILKI_RUN_DAYS)}

    @app.get("/api/ai/matches")
    async def get_ai_matches(sport: str | None = None, game: str | None = None,
                             authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        _get_user(repo, chat_id)
        _log(chat_id, "ai_matches")
        try:
            matches = await get_catalog(sport if sport in SPORTS else None, game if sport in ("esports", "combat", "football") else None)
            if sport == "esports":
                games = await esports_games()
            elif sport == "combat":
                games = await combat_disciplines()
            elif sport == "football":
                games = await football_countries()
            else:
                games = []
        except Exception:
            matches, games = [], []
        verdicts = {p["match_id"]: _mini_verdict(p) for p in upcoming_picks(repo, hours=SHOWN_PICKS_HOURS)}
        # «Главные матчи дня» on top of every list (owner 2026-10-17): the top-tournament
        # matches of the next 24h for this sport (all sports on «Все»), whatever
        # country / game sub-filter is open.
        try:  # the full line, not the capped browsable list (UCL can sit past the cap)
            pool = [m for m in await get_full_line() if m.options and (sport not in SPORTS or m.sport == sport)]
        except Exception:
            pool = []
        now_ = datetime.now(timezone.utc)
        top: list = []
        for hours in (24, 72, 168):  # today's big games; else the nearest ones (up to a week)
            top = sorted((m for m in pool if m.is_popular and now_ < m.start_utc <= now_ + timedelta(hours=hours)),
                         key=lambda m: (m.start_utc, m.priority))[:8]
            if top:
                break

        def out(m):
            return {**_match_out(m), "analyzed": m.id in verdicts, "verdict": verdicts.get(m.id)}

        top_ids = {m.id for m in top}
        # inside the list, top-tournament matches go first too
        matches = sorted(matches, key=lambda m: (not m.is_popular, m.priority if m.is_popular else 0))
        return {"top": [out(m) for m in top],
                "matches": [out(m) for m in matches if m.id not in top_ids or game],
                "sports": [{"key": k, "emoji": v["emoji"], "name": v["name"]} for k, v in SPORTS.items()],
                "games": [{"name": g, "count": n, "flag": national_flag(g) if sport == "football" else None}
                          for g, n in games]}

    # An analysis takes 1.5-4 min, longer than Cloudflare's ~100 s request limit: the
    # tunnel dropped the request and Starlette cancelled the analysis halfway (owner
    # 2026-11-03: "идёт разбор-разбор, всё, он вылетает"). It now runs as a background
    # task keyed by match; a request waits up to ANALYSIS_WAIT s and otherwise answers
    # {"pending": true} -- the app asks again and picks up the same task.
    ANALYSIS_WAIT = 60
    inflight: dict[str, tuple[asyncio.Task, float]] = {}

    async def _analyze_bg(match, final: bool = False):
        """The analyzer's result, or None while it is still running in the background.
        Exceptions of the task are re-raised to the caller that collects it."""
        key = f"{match.id}|{int(final)}"
        now_ts = time.monotonic()
        for k, (t, at) in list(inflight.items()):
            if t.done() and now_ts - at > 600:
                inflight.pop(k, None)
        entry = inflight.get(key)
        if entry is None or (entry[0].done() and now_ts - entry[1] > 600):
            task = asyncio.create_task(analyzer.analyze(match, final=True) if final else analyzer.analyze(match))
            inflight[key] = entry = (task, now_ts)
        task = entry[0]
        done, _ = await asyncio.wait({task}, timeout=ANALYSIS_WAIT)
        if not done:
            return _PENDING
        inflight.pop(key, None)
        return task.result()

    async def _run_analysis(chat_id: int, user, match) -> dict:
        if analyzer is None:
            raise HTTPException(status_code=424, detail="ИИ-анализ временно недоступен")
        now = datetime.now(timezone.utc)
        limit, used = _ai_quota(user, now)
        # Opening a match the AI has ALREADY analysed (daily picks, other users, the
        # pre-kickoff pass) is just viewing -- it doesn't use up the daily quota (owner
        # 2026-10-17: "сделал 1 разбор, а показывает 2 из 5"). Only a fresh analysis counts.
        # Every match a user opens counts toward their daily limit and lands in THEIR
        # «Готовые прогнозы» -- even when another user's analysis is reused instantly
        # (owner 2026-10-23: "не более 5 готовых матчей у каждого человека").
        bonus_spent = False
        if limit is not None and match.id not in used and len(used) >= limit and repo.bonus_analyses(chat_id) > 0:
            # daily limit used up -- spend a bonus analysis (+3 per approved winning coupon)
            repo.add_bonus_analyses(chat_id, -1)
            bonus_spent = True
            used = set()
        if not bonus_spent and limit is not None and match.id not in used and len(used) >= limit:
            raise HTTPException(status_code=429, detail=(
                f"Разборы матчей доступны в MAX — до {AI_PAID_PER_DAY} разборов в день. Оформите подписку."
                if limit == AI_FREE_PER_DAY else
                f"В пробном MAX — {AI_TRIAL_PER_DAY} разборов в день, лимит на сегодня исчерпан. "
                f"Купите MAX — будет {AI_PAID_PER_DAY} разборов в день."
                if limit == AI_TRIAL_PER_DAY and not repo.has_paid(chat_id) else f"Лимит на сегодня: {limit}. Возвращайтесь завтра."))
        # 424, not 502/503: Cloudflare's tunnel swaps 502/503/504 bodies for its own error
        # page, so the user would only ever see "HTTP 502" instead of the reason.
        try:
            result = await _analyze_bg(match)
            if result is _PENDING:
                if bonus_spent:
                    repo.add_bonus_analyses(chat_id, 1)  # charged once, when the result is delivered
                return {"pending": True}
        except Exception as e:
            logger.exception("AI analysis failed for %s", match.id)
            if getattr(e, "status_code", None) in (402, 403) or "quota" in str(e).lower() or "balance" in str(e).lower():
                raise HTTPException(status_code=424, detail="ИИ временно недоступен — ведутся технические работы. Попробуйте позже.")
            result = None
        if result is None:
            raise HTTPException(status_code=424, detail="Не удалось разобрать этот матч, попробуйте позже")
        repo.record_ai_usage(chat_id, now.astimezone(MSK_TZ).date().isoformat(), match.id)
        if bonus_spent and result.get("skip"):
            repo.add_bonus_analyses(chat_id, 1)  # «лучше пропустить» doesn't cost a bonus analysis either
        wins, total = repo.ai_hit_rate()
        in_line = bool(match.options)
        out = _match_out(match) if in_line else {
            "id": match.id, "team_a": match.team_a, "team_b": match.team_b, "league": "",
            "start_utc": "", "start_label": "", "team_a_flag": get_team_flag(match.team_a),
            "team_b_flag": get_team_flag(match.team_b),
        }
        # A free user's very FIRST analysis shows the AI's bet in full (owner 2026-10-23):
        # let them see one forecast come in before asking to pay. That match stays open.
        free_key = f"free_open_{chat_id}"
        free_open = repo.get_ai_note(free_key)
        if not free_open and not billing.has_access(user, now, admin_chat_ids):
            repo.set_ai_note(free_key, match.id)
            free_open = match.id
        if free_open != match.id and not billing.has_access(user, now, admin_chat_ids) and result.get("pick"):
            # Free tier teases (owner 2026-10-12): who wins + the full разбор, but the
            # AI's bet and its confidence stay behind MAX.
            result = {**result, "pick": None, "confidence": None, "reasoning": "", "pick_locked": True}
        return {"match": out, "analysis": result, "in_line": in_line,
                "hit_rate": {"wins": wins, "total": total, "min_total": 20}}

    @app.get("/api/ai/picks/view")
    async def get_ai_pick_view(match_id: str, authorization: str | None = Header(default=None)):
        """Reopens an already-computed разбор from «Готовые прогнозы» in full (owner
        2026-10-09: tapping a pick card did nothing -- it only ever showed the one-line
        reasoning). Unlike /api/ai/analysis this never touches the live catalog or the
        AI: every pick shown there was already analysed by the daily job, so this is
        just reading ai_analyses back -- free, and works for matches that have since
        kicked off and dropped out of the line (settled/"recent" picks)."""
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        _get_user(repo, chat_id)
        _log(chat_id, "ai_analysis")
        row = repo.get_ai_analysis(match_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Разбор не найден")
        analysis = json.loads(row["payload"])
        out = _crests({
            "id": row["match_id"], "team_a": row["team_a"], "team_b": row["team_b"], "league": row["league"],
            "sport": row["sport"] if "sport" in row.keys() else "football",
            "start_utc": row["start_utc"], "start_label": format_match_start(row["start_utc"]),
            "team_a_flag": get_team_flag(row["team_a"]), "team_b_flag": get_team_flag(row["team_b"]),
        })
        wins, total = repo.ai_hit_rate()
        return {"match": out, "analysis": analysis, "in_line": bool(analysis.get("pick")),
                "hit_rate": {"wins": wins, "total": total, "min_total": 20}}

    @app.get("/api/ai/analysis")
    async def get_ai_analysis(match_id: str, authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        user = _get_user(repo, chat_id)
        _log(chat_id, "ai_analysis")
        match = await find_match(match_id)
        if match is None:
            raise HTTPException(status_code=404, detail="Матч уже начался или пропал из линии")
        return await _run_analysis(chat_id, user, match)

    @app.post("/api/ai/final")
    async def post_ai_final(match_id: str, authorization: str | None = Header(default=None)):
        """«Подробный разбор за 60 мин» button (owner 2026-10-20). The detailed pre-kickoff
        analysis (confirmed lineups, referee, line moves) opens from 60 minutes before
        the start: before that it says when; inside the window it's built on demand if
        the scheduled pass hasn't reached this match yet. MAX only."""
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        user = _get_user(repo, chat_id)
        now = datetime.now(timezone.utc)
        if not billing.has_access(user, now, admin_chat_ids):
            raise HTTPException(status_code=402, detail="Подробный разбор за час до матча — в MAX")
        match = await find_match(match_id)
        if match is None:
            raise HTTPException(status_code=404, detail="Матч уже начался или пропал из линии")
        row = repo.get_ai_analysis(match.id)
        if row is None or not json.loads(row["payload"]).get("final"):
            opens = match.start_utc - timedelta(minutes=60)
            if now < opens:
                raise HTTPException(status_code=425, detail=(
                    f"Подробный разбор откроется в {opens.astimezone(MSK_TZ):%H:%M} МСК — за 60 минут до начала, "
                    "когда известны составы, судья и движение линии."))
            if analyzer is None:
                raise HTTPException(status_code=424, detail="ИИ-анализ временно недоступен")
            try:
                res = await _analyze_bg(match, final=True)
                if res is _PENDING:
                    return {"pending": True}
                if res is None:
                    raise HTTPException(status_code=424, detail="Не удалось сделать разбор, попробуйте позже")
            except HTTPException:
                raise
            except Exception:
                logger.exception("on-demand final analysis failed for %s", match.id)
                raise HTTPException(status_code=424, detail="Не удалось сделать разбор, попробуйте позже")
        _log(chat_id, "ai_final")
        return {"ok": True}

    @app.get("/api/ai/analyze")
    async def get_ai_analyze(team_a: str, team_b: str, authorization: str | None = Header(default=None)):
        """Two user-typed (or screenshot-read) team names -> the line match if there is one
        (exact-ish name match first, then the AI picks among the closest candidates), else
        an analysis without odds."""
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        user = _get_user(repo, chat_id)
        _log(chat_id, "ai_analysis")
        team_a, team_b = team_a.strip()[:60], team_b.strip()[:60]
        if not team_a or not team_b or team_a.lower() == team_b.lower():
            raise HTTPException(status_code=400, detail="Введите две разные команды")
        if analyzer is None:
            raise HTTPException(status_code=424, detail="ИИ-анализ временно недоступен")
        try:
            line = await get_full_line()
        except Exception:
            line = []
        match = match_by_teams(line, team_a, team_b)
        if match is None and line:
            def closeness(m):
                return max(_name_score(q, t) for q in (team_a, team_b) for t in (m.team_a, m.team_b))
            candidates = sorted(line, key=closeness, reverse=True)[:40]
            try:
                picked = await analyzer.resolve_teams(team_a, team_b, candidates)
            except Exception:
                picked = ""
            match = next((m for m in candidates if m.id == picked), None)
        if match is None:
            key = "custom:" + "|".join(sorted([team_a.lower(), team_b.lower()]))
            match = FootballMatch(key, team_a, team_b, datetime(1970, 1, 1, tzinfo=timezone.utc), "")
        return await _run_analysis(chat_id, user, match)

    WIN_BONUS_ANALYSES = 3
    WINS_DIR = Path(os.environ.get("WINS_DIR", "data/wins"))

    @app.post("/api/wins/upload")
    async def post_win_upload(body: CouponIn, authorization: str | None = Header(default=None)):
        """«Поделиться выигрышем» (owner 2026-10-24): the AI reads the coupon, each leg is
        checked against the bot's own picks, admins approve/reject in the bot; approval
        gives the user +3 analyses and puts the win (as text, no screenshot) in the
        showcase. Explicit consent required; max 3 uploads a day."""
        import base64
        import uuid

        from bot.analysis.catalog import _name_score

        chat_id = _auth(authorization)
        _get_user(repo, chat_id)
        if not body.consent:
            raise HTTPException(status_code=400, detail="Отметьте согласие на публикацию выигрыша")
        if body.media_type not in ("image/jpeg", "image/png", "image/webp") or len(body.image) > 6_000_000:
            raise HTTPException(status_code=400, detail="Нужна картинка JPG/PNG до 4 МБ")
        since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        if repo.user_wins_since(chat_id, since) >= 3:
            raise HTTPException(status_code=429, detail="Не больше 3 купонов в день")
        if analyzer is None:
            raise HTTPException(status_code=424, detail="ИИ временно недоступен")
        try:
            c = await analyzer.read_coupon(body.image, body.media_type)
        except Exception:
            logger.exception("coupon read failed")
            c = None
        if not c or not c.get("is_coupon") or not c.get("legs"):
            raise HTTPException(status_code=422, detail="Не удалось распознать купон — пришлите чёткий скриншот")
        if not c.get("won"):
            raise HTTPException(status_code=422, detail="Похоже, этот купон не выигрышный")
        since14 = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        rows = repo._conn.execute("SELECT team_a, team_b, option_label, start_utc FROM ai_analyses WHERE start_utc >= ?",
                                  (since14,)).fetchall()
        matched = 0
        for leg in c["legs"]:
            best = max(rows, key=lambda r: _name_score(leg["team_a"], r["team_a"]) + _name_score(leg["team_b"], r["team_b"]),
                       default=None)
            if best is not None and _name_score(leg["team_a"], best["team_a"]) >= 0.8 and _name_score(leg["team_b"], best["team_b"]) >= 0.8:
                leg["bot_pick"] = best["option_label"]
                matched += 1
            else:
                leg["bot_pick"] = None
        c["matched"] = matched
        c["consent_channel"] = bool(body.consent_channel)
        WINS_DIR.mkdir(parents=True, exist_ok=True)
        path = WINS_DIR / f"{uuid.uuid4().hex}.{body.media_type.split('/')[1]}"
        path.write_bytes(base64.b64decode(body.image))
        win_id = repo.add_user_win(chat_id, str(path), json.dumps(c, ensure_ascii=False))
        lines = [f"📸 <b>Новый выигрыш на проверку #{win_id}</b>",
                 f"Кэф {c['total_odds']:.2f} · {c['stake']:g} ₽ → {c['payout']:g} ₽",
                 f"Совпало с матчами бота: <b>{matched} из {len(c['legs'])}</b>", ""]
        for leg in c["legs"]:
            mark = f"🤖 бот: {leg['bot_pick']}" if leg["bot_pick"] else "— бот не разбирал"
            lines.append(f"• {leg['team_a']} — {leg['team_b']}: {leg['bet']} @ {leg['odds']} ({mark})")
        from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup

        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Одобрить (+3 разбора)", callback_data=f"uwin:ok:{win_id}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"uwin:no:{win_id}")]])
        for admin in admin_chat_ids:
            try:
                await bot.send_photo(admin, BufferedInputFile(path.read_bytes(), path.name),
                                     caption="\n".join(lines)[:1000], reply_markup=kb, parse_mode="HTML")
            except Exception:
                logger.warning("win review to %s failed", admin)
        _log(chat_id, "win_upload")
        return {"ok": True, "matched": matched, "legs": len(c["legs"])}

    @app.post("/api/ai/screenshot")
    async def post_ai_screenshot(body: ScreenshotIn, authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        _get_user(repo, chat_id)
        _log(chat_id, "ai_screenshot")
        if analyzer is None:
            raise HTTPException(status_code=424, detail="ИИ-анализ временно недоступен")
        if body.media_type not in ("image/jpeg", "image/png", "image/webp") or len(body.image) > 6_000_000:
            raise HTTPException(status_code=400, detail="Нужна картинка JPG/PNG до 4 МБ")
        try:
            result = await analyzer.read_screenshot(body.image, body.media_type)
        except Exception:
            logger.exception("Screenshot reading failed")
            result = None
        if not result or not result.get("found") or not result.get("team_a") or not result.get("team_b"):
            raise HTTPException(status_code=422, detail="Не удалось найти матч на скриншоте — введите команды вручную")
        return {"team_a": result["team_a"], "team_b": result["team_b"]}

    def _lock(pick: dict) -> dict:
        return {**pick, "label": None, "odds": None, "reasoning": "", "locked": True}

    @app.get("/api/ai/picks")
    async def get_ai_picks(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        user = _get_user(repo, chat_id)
        _log(chat_id, "picks")
        pro = billing.has_access(user, datetime.now(timezone.utc), admin_chat_ids)
        # only the matches THIS user analysed (owner 2026-10-23)
        # admins see every analysed match from all users (owner 2026-10-31)
        if billing.is_admin(user, admin_chat_ids):
            mine = {r[0] for r in repo._conn.execute("SELECT match_id FROM ai_analyses")}
        else:
            mine = repo.ai_usage_matches(chat_id)
        upcoming = [_crests(p) for p in upcoming_picks(repo, hours=SHOWN_PICKS_HOURS) if p["match_id"] in mine]  # all not-yet-played ones; the 5/day limit resets at 00:00 MSK
        # Every match of theirs that has started (last 14 days), settled or not -- before
        # this only stat-counted settled ones showed, so a match "vanished" between kick-off
        # and settlement (and forever for minor leagues / fights). Owner 2026-10-27.
        now_ = datetime.now(timezone.utc)
        played = repo.ai_analyses_between((now_ - timedelta(days=14)).isoformat(), now_.isoformat())
        recent = [_crests(pick_from_row(r)) for r in reversed(played) if r["match_id"] in mine][:30]
        return {"pro": pro, "upcoming": upcoming if pro else [_lock(p) for p in upcoming], "recent": recent}

    # «Найти экспресс» (owner 2026-10-03): free -- 1 per 3 days, MAX -- 2 per MSK day,
    # admins -- unlimited. A found express is the user's to keep (shown in full).
    FREE_EXPRESS_EVERY = timedelta(days=3)
    PAID_EXPRESS_PER_DAY = 2

    def _express_quota(user, now) -> dict:
        if billing.is_admin(user, admin_chat_ids):
            return {"limit": None, "left": None, "next_at": None, "period": "day"}
        if billing.has_access(user, now, admin_chat_ids):
            day_start = now.astimezone(MSK_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
            used = len(repo.user_expresses_since(user.chat_id, day_start.astimezone(timezone.utc).isoformat()))
            left = max(0, PAID_EXPRESS_PER_DAY - used)
            return {"limit": PAID_EXPRESS_PER_DAY, "left": left, "period": "day",
                    "next_at": None if left else (day_start + timedelta(days=1)).isoformat()}
        # owner 2026-11-12: no search without a subscription -- MAX only
        # (referral bonus expresses still work, see post_find_express).
        return {"limit": 0, "left": 0, "period": "max", "next_at": None}

    def _my_expresses(chat_id: int, now) -> list[dict]:
        out = []
        for row in repo.user_expresses_since(chat_id, (now - timedelta(days=2)).isoformat()):
            e = json.loads(row["payload"])
            e["legs"] = [_crests({**p, **_pick_status(p["match_id"])}) for p in e["legs"]]
            e["found_at"] = row["found_at"]
            out.append(e)
        return out

    def _pick_status(match_id: str) -> dict:
        row = repo.get_ai_analysis(match_id)
        return {"result": row["result"], "score": row["score"]} if row else {}

    @app.post("/api/ai/express/find")
    async def post_find_express(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        user = _get_user(repo, chat_id)
        _log(chat_id, "express_find")
        now = datetime.now(timezone.utc)
        quota = _express_quota(user, now)
        use_bonus = quota["left"] == 0 and repo.bonus_expresses(chat_id) > 0
        if quota["left"] == 0 and not use_bonus:
            raise HTTPException(status_code=429, detail=(
                "Поиск доступен только с подпиской. Купите MAX — 2 экспресса каждый день."
                if quota["period"] == "max" else "Лимит: 2 экспресса в день. Возвращайтесь завтра."))
        seen = frozenset(r["express_key"] for r in repo.user_expresses_since(chat_id, (now - timedelta(days=2)).isoformat()))
        found = build_expresses(upcoming_picks(repo, now, hours=24), count=1, exclude=seen)
        if not found and analyzer is not None:
            # not enough fresh picks: analyse a few more popular matches right now
            from bot.analysis.catalog import get_full_line
            from bot.analysis.picks import popular_to_analyse

            have = {p["match_id"] for p in upcoming_picks(repo, now, hours=24)}
            # in parallel: the tunnel cuts requests at ~100s
            todo = popular_to_analyse(await get_full_line(), have, now)[:5]
            for match, res in zip(todo, await asyncio.gather(*(analyzer.analyze(m) for m in todo), return_exceptions=True)):
                if isinstance(res, Exception):
                    logger.warning("On-demand analysis failed for %s: %r", match.id, res)
            found = build_expresses(upcoming_picks(repo, now, hours=24), count=1, exclude=seen)
        if not found:
            raise HTTPException(status_code=424, detail="Сейчас не из чего собрать новый экспресс — попробуйте через час.")
        express = found[0]
        if use_bonus:
            repo.add_bonus_expresses(chat_id, -1)
        repo.save_user_express(chat_id, express_key(express), json.dumps(express, ensure_ascii=False))
        return {"express": {**express, "legs": [_crests(p) for p in express["legs"]]},
                "quota": _express_quota(user, now)}

    @app.get("/api/ai/express")
    async def get_ai_express(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        user = _get_user(repo, chat_id)
        _log(chat_id, "express")
        pro = billing.has_access(user, datetime.now(timezone.utc), admin_chat_ids)
        expresses = [{**e, "legs": [_crests(p) for p in e["legs"]]} for e in build_expresses(upcoming_picks(repo))]
        if not pro:
            # Free tier sees the matches and the total odds, picks hidden (owner 2026-10-12:
            # "кэф 4.2 -- открыть в MAX" is the hook).
            expresses = [{**e, "legs": [_lock(p) for p in e["legs"]], "locked": True} for e in expresses]
        now = datetime.now(timezone.utc)
        return {"pro": pro, "expresses": expresses, "mine": _my_expresses(chat_id, now),
                "bonus": repo.bonus_expresses(chat_id),
                "quota": _express_quota(user, now)}

    @app.get("/api/me")
    async def get_me(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        user = _get_user(repo, chat_id)
        return await _user_out(user, admin_chat_ids, bot, required_channel_id, required_channel_username)

    @app.post("/api/settings")
    async def post_settings(body: SettingsIn, authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        _get_user(repo, chat_id)  # ensures the row exists
        _log(chat_id, "settings")

        if body.bankroll is not None:
            if body.bankroll <= 0:
                raise HTTPException(status_code=400, detail="bankroll must be positive")
            repo.set_bankroll(chat_id, body.bankroll)
        if body.min_profit_pct is not None:
            if body.min_profit_pct < 0:
                raise HTTPException(status_code=400, detail="min_profit_pct must be >= 0")
            repo.set_min_profit_pct(chat_id, body.min_profit_pct)
        if body.time_horizons is not None:
            valid = [d for d in body.time_horizons if d in TIME_HORIZONS]
            if not valid:
                raise HTTPException(status_code=400, detail="need at least one valid time horizon")
            repo.set_time_horizons(chat_id, sorted(set(valid)))
        if body.language is not None and body.language in ("ru", "en", "tg"):
            repo.set_language(chat_id, body.language)
        if body.allowed_bookmakers is not None:
            valid_bk = [b for b in body.allowed_bookmakers if b in _ALL_BOOKMAKER_KEYS]
            # Selecting everything is stored as empty (== "no restriction"), same
            # convention as the button UI -- see commands.py's on_bookmaker_toggle.
            to_store = [] if set(valid_bk) == set(_ALL_BOOKMAKER_KEYS) else sorted(set(valid_bk))
            repo.set_allowed_bookmakers(chat_id, to_store)
        if body.muted is not None:
            repo.set_muted(chat_id, body.muted)

        return await _user_out(_get_user(repo, chat_id), admin_chat_ids, bot, required_channel_id, required_channel_username)

    @app.get("/api/bookmakers")
    async def get_bookmakers(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)  # any authenticated + subscribed user may read the static list
        await _require_subscribed(chat_id)
        def _row(key: str) -> dict:
            category = "direct" if key in _DIRECT_BOOKMAKERS else "aggregator" if key in _AGGREGATOR_BOOKMAKERS else "other"
            return {"key": key, "label": key.upper(), "url": BOOKMAKER_URLS.get(key), "category": category}
        return {"bookmakers": [_row(k) for k in _ALL_BOOKMAKER_KEYS], "presets": {"bankroll": BANKROLL_PRESETS}}

    @app.get("/api/stats")
    async def get_stats(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        return repo.get_opportunity_stats()

    @app.get("/api/news")
    async def get_news(authorization: str | None = Header(default=None)):
        """Real headlines for up to 3 "popular" matches -- deliberately NOT win-probability
        predictions/percentages. See bot/webapp/news.py's module docstring for why.

        Football matches come from real upcoming fixtures (next 24h, well-known leagues),
        NOT from bot/core/state.LatestState (which only ever holds matches an arb was
        actually found for) -- see get_popular_upcoming_fixtures's docstring. Other sports
        still fall back to the arb-derived pool, since there's no equivalent free
        fixture-calendar source for them."""
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)

        if news_cache["payload"] is not None and time.time() - news_cache["at"] < NEWS_CACHE_TTL_SECONDS:
            entries = news_cache["payload"]
        else:
            if fixtures_cache["payload"] is None or time.time() - fixtures_cache["at"] >= FIXTURES_CACHE_TTL_SECONDS:
                async with httpx.AsyncClient(headers={"User-Agent": "Mozilla/5.0"}) as client:
                    fixtures_cache["payload"] = await get_popular_upcoming_fixtures(client, api_football_key, limit=3)
                fixtures_cache["at"] = time.time()
            football_fixtures = fixtures_cache["payload"] or []

            async with httpx.AsyncClient(headers={"User-Agent": "Mozilla/5.0"}) as client:
                entries = []
                for fx in football_fixtures:
                    headlines = await fetch_team_news(client, fx["team_a"], fx["team_b"])
                    entries.append({
                        "game": "football",
                        "game_label": "Футбол",
                        "game_emoji": GAME_EMOJI.get("football", "⚽"),
                        "team_a": fx["team_a"],
                        "team_b": fx["team_b"],
                        "start_time_label": format_match_start(fx["start_time_utc"]),
                        "headlines": headlines,
                        # H2H (the heavier part -- extra API-Football requests, rate-limited
                        # to 1/day/match) is deliberately NOT fetched here for all 3 matches
                        # on every page load -- see /api/analysis, fetched only on click.
                        "can_analyze": True,
                    })

                existing_pairs = {(e["team_a"], e["team_b"]) for e in entries}
                remaining = 3 - len(entries)
                if remaining > 0:
                    for m in pick_popular_matches(state.matches, limit=remaining + len(entries)):
                        if len(entries) >= 3:
                            break
                        if (m.team_a, m.team_b) in existing_pairs:
                            continue
                        headlines = await fetch_team_news(client, m.team_a, m.team_b)
                        entries.append({
                            "game": m.game,
                            "game_label": GAME_LABELS.get(m.game, m.game.upper()),
                            "game_emoji": GAME_EMOJI.get(m.game, "🏆"),
                            "team_a": m.team_a,
                            "team_b": m.team_b,
                            "start_time_label": format_match_start(m.start_time_utc),
                            "headlines": headlines,
                            "can_analyze": m.game == "football",
                        })

            # `entries` itself is cached process-wide (shared across every user), so it
            # must never carry a per-user field -- already_analyzed is overlaid fresh
            # below, on every request, from this same cached list.
            news_cache["payload"] = entries
            news_cache["at"] = time.time()

        user = _get_user(repo, chat_id)
        is_admin = billing.is_admin(user, admin_chat_ids)
        today = datetime.now(timezone.utc).date().isoformat()
        out = [
            {
                **e,
                "already_analyzed": (
                    not is_admin and e["can_analyze"] and repo.has_analyzed_today(chat_id, e["team_a"], e["team_b"], today)
                ),
            }
            for e in entries
        ]
        return {"matches": out}

    @app.get("/api/analysis")
    async def get_analysis(
        team_a: str, team_b: str, authorization: str | None = Header(default=None)
    ):
        """On-demand H2H/form analysis for one of the 3 currently-popular matches --
        gated to once per (user, match) per UTC day so a click doesn't become an
        unlimited way to burn API-Football's 100-req/day free quota, but analysing one
        of the 3 popular matches doesn't lock out the other two the same day (confirmed
        live 2026-09-11: a single per-user flag made the button vanish for every OTHER
        match too, not just the one just analysed). Deliberately not part of /api/news's
        payload for that reason -- see the docstring there. Admins bypass the quota
        entirely (unlimited analyses), at the user's request."""
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        user = _get_user(repo, chat_id)
        is_admin = billing.is_admin(user, admin_chat_ids)

        today = datetime.now(timezone.utc).date().isoformat()
        if not is_admin and repo.has_analyzed_today(chat_id, team_a, team_b, today):
            raise HTTPException(status_code=429, detail="Этот матч уже анализировали сегодня (1 раз в день на матч)")

        # A valid pair is either one of the real upcoming fixtures currently cached (see
        # /api/news) or, for non-football, one from the arb-derived pool -- mirrors
        # exactly what /api/news is currently showing as analyzable.
        in_fixtures = any(
            fx["team_a"] == team_a and fx["team_b"] == team_b for fx in (fixtures_cache["payload"] or [])
        )
        match = None
        if not in_fixtures:
            picked = pick_popular_matches(state.matches, limit=3)
            match = next((m for m in picked if m.team_a == team_a and m.team_b == team_b), None)
            if match is None:
                raise HTTPException(status_code=404, detail="Матч больше не в списке популярных")
            if match.game != "football":
                raise HTTPException(status_code=400, detail="Анализ пока доступен только для футбола")

        # Market-implied win probabilities from the arb's own best odds -- only available
        # when this match came from the arb pool (a real upcoming fixture has no odds
        # attached). Not a model: just the bookmakers' prices with the margin removed,
        # the frontend labels it as such.
        implied = None
        if match is not None:
            probs = implied_probabilities(match.arb.best_odds)
            if probs:
                implied = {"source": "bookmaker_odds", "outcomes": probs}

        async with httpx.AsyncClient(headers={"User-Agent": "Mozilla/5.0"}) as client:
            h2h = await get_match_h2h(client, team_a, team_b, api_football_key)
            # Form/standings: football-data.org first (authoritative table + form for
            # ~10 top leagues when a key is set), ESPN's hidden JSON as the fallback for
            # everything it doesn't cover. Neither touches the API-Football day budget.
            form_a = await fd_team_form(client, team_a, football_data_key) or await get_team_form(client, team_a)
            form_b = await fd_team_form(client, team_b, football_data_key) or await get_team_form(client, team_b)
            headlines = await fetch_team_news(client, team_a, team_b)

        if not is_admin:
            repo.record_analysis_use(chat_id, team_a, team_b, today)
        return {
            "team_a": team_a,
            "team_b": team_b,
            "h2h": h2h,
            "form_a": form_a,
            "form_b": form_b,
            "implied": implied,
            "news": headlines,
            # Lineups / formations / structured injuries have no free source for
            # football (API-Football free, football-data.org free, ESPN soccer and
            # TheSportsDB all omit them) -- populated only if a paid provider is wired
            # later. The frontend renders the pitch when these are non-null.
            "lineup_a": None,
            "lineup_b": None,
        }

    async def _get_football_logo(client: httpx.AsyncClient, team_name: str) -> str | None:
        # Cached forever (a logo URL doesn't change) in this process's own dict, shared
        # across every user's poll -- /api/vilki is auto-refreshed every 20s client-side,
        # so without this a popular team would re-hit API-Football's 100/day free quota
        # on nearly every request. First lookup ever for a given team name pays the real
        # request; everything after is free.
        if team_name in football_logo_cache:
            return football_logo_cache[team_name]
        logo = await search_team_logo(client, team_name, api_football_key) if api_football_key else None
        football_logo_cache[team_name] = logo
        return logo

    @app.get("/api/vilki")
    async def get_vilki(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        await _require_subscribed(chat_id)
        user = _get_user(repo, chat_id)
        now = datetime.now(timezone.utc)

        matches = [
            m
            for m in state.matches
            if m.arb.profit_pct >= user.min_profit_pct
            and within_time_horizon(m.start_time_utc, user.time_horizons, now)
            and user_allows_arb(user.allowed_bookmakers, m.arb.best_odds)
        ]
        matches.sort(key=lambda m: m.arb.profit_pct, reverse=True)

        # Free daily cap once trial/subscription has lapsed (billing.FREE_DAILY_VILKI_LIMIT,
        # shared with the button-bot UI's _search_view and monitor.py's push notifications)
        # -- re-showing a match already counted today never costs another slot.
        daily_limit_hit = False
        if not billing.has_access(user, now, admin_chat_ids):
            today = now.date().isoformat()
            allowed = []
            for m in matches:
                key = billing.opportunity_key(m.game, m.team_a, m.team_b, m.start_time_utc)
                if repo.register_daily_vilki_view(chat_id, key, today, billing.FREE_DAILY_VILKI_LIMIT):
                    allowed.append(m)
                else:
                    daily_limit_hit = True
            matches = allowed

        async def _match_out(client: httpx.AsyncClient, m) -> dict:
            stakes = calc_stakes(user.bankroll, m.arb.best_odds)
            if m.game == "basketball":
                team_a_logo, team_b_logo = get_nba_logo_url(m.team_a), get_nba_logo_url(m.team_b)
            elif m.game == "football":
                team_a_logo = await _get_football_logo(client, m.team_a)
                team_b_logo = await _get_football_logo(client, m.team_b)
            else:
                team_a_logo = team_b_logo = None
            return {
                "game": m.game,
                "game_label": GAME_LABELS.get(m.game, m.game.upper()),
                "game_emoji": GAME_EMOJI.get(m.game, "🏆"),
                "team_a": m.team_a,
                "team_b": m.team_b,
                "team_a_flag": get_team_flag(m.team_a),
                "team_b_flag": get_team_flag(m.team_b),
                "team_a_logo": team_a_logo,
                "team_b_logo": team_b_logo,
                "league": m.league,
                "start_time_label": format_match_start(m.start_time_utc),
                "start_time_utc": m.start_time_utc or "",
                "profit_pct": m.arb.profit_pct,
                "profit_amount": user.bankroll * m.arb.profit_pct / 100,
                "legs": [
                    {
                        "outcome_name": o.outcome_name,
                        "bookmaker": o.bookmaker.upper(),
                        "bookmaker_url": BOOKMAKER_URLS.get(o.bookmaker.lower()),
                        "odds": o.odds,
                        "stake": stakes.get(o.outcome_name, 0.0),
                    }
                    for o in m.arb.best_odds
                ],
            }

        async with httpx.AsyncClient(headers={"User-Agent": "Mozilla/5.0"}) as client:
            match_outs = [await _match_out(client, m) for m in matches]

        return {
            "updated_at": state.updated_at,
            "matches": match_outs,
            "daily_limit_hit": daily_limit_hit,
            "daily_limit": billing.FREE_DAILY_VILKI_LIMIT if not billing.has_access(user, now, admin_chat_ids) else None,
        }

    # «Подпишись на канал — +1 день MAX» (owner 2026-10-31). The bot is an admin of the
    # channel, so membership is verified for real; one bonus per user, ever.
    CHANNEL_ID = int(os.environ["NEWS_CHAT_ID"]) if os.environ.get("NEWS_CHAT_ID", "").strip() else None
    CHANNEL_USERNAME = os.environ.get("REQUIRED_CHANNEL_USERNAME", "").lstrip("@")
    CHANNEL_BONUS_DAYS = 1

    @app.post("/api/channel/bonus")
    async def post_channel_bonus(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        _get_user(repo, chat_id)
        if not CHANNEL_ID or bot is None:
            raise HTTPException(status_code=404, detail="Акция недоступна")
        key = f"chbonus_{chat_id}"
        if repo.alert_sent(key):
            raise HTTPException(status_code=409, detail="Бонус за подписку уже получен 👍")
        if not await is_subscribed(bot, CHANNEL_ID, chat_id):
            raise HTTPException(status_code=400, detail="Сначала подпишитесь на канал, потом нажмите «Я подписался»")
        repo.mark_alert_sent(key)
        repo.grant_bonus_days(chat_id, CHANNEL_BONUS_DAYS)
        _log(chat_id, "channel_bonus")
        return {"ok": True, "days": CHANNEL_BONUS_DAYS}

    @app.get("/api/showcase")
    async def get_showcase(authorization: str | None = Header(default=None)):
        """«Прогнозы ИИ, которые зашли» for the first-launch screen and the home carousel
        (owner 2026-10-24): the bot's own verified wins only."""
        _auth(authorization)
        from bot.core.showcase import recent_wins

        wins, total = repo.ai_hit_rate()
        users = []
        for r in repo.approved_user_wins(6):
            d = json.loads(r["data"])
            users.append({"legs": [{"team_a": l["team_a"], "team_b": l["team_b"], "bet": l["bet"], "odds": l["odds"]}
                                   for l in d.get("legs", [])][:4],
                          "total_odds": d.get("total_odds"), "stake": d.get("stake"), "payout": d.get("payout"),
                          "matched": d.get("matched", 0), "n": len(d.get("legs", []))})
        return {"wins": [_crests(w) for w in recent_wins(repo, 6)], "hit": {"wins": wins, "total": total},
                "users": users}

    @app.get("/api/ai/stats_series")
    async def get_stats_series(authorization: str | None = Header(default=None)):
        """Chart data for the statistics screen (owner 2026-10-24): per MSK day over the
        last 21 days -- hits / judged among the stat matches, plus the cumulative rate;
        for admins also the AI bankroll curve."""
        chat_id = _auth(authorization)
        user = _get_user(repo, chat_id)
        hit = repo._STAT_HIT_SQL
        rows = repo._conn.execute(
            f"SELECT date(start_utc, '+3 hours') AS d, SUM({hit} = 'win') AS w, COUNT(*) AS n FROM ai_analyses "
            f"WHERE popular = 1 AND {hit} IN ('win','lose') AND start_utc >= datetime('now', '-21 days') "
            f"GROUP BY d ORDER BY d").fetchall()
        days, cw, cn = [], 0, 0
        for r in rows:
            cw, cn = cw + int(r["w"] or 0), cn + int(r["n"])
            days.append({"d": r["d"], "wins": int(r["w"] or 0), "total": int(r["n"]), "cum": round(cw / cn * 100)})
        out = {"days": days}
        if billing.is_admin(user, admin_chat_ids):
            from bot.analysis.bankroll import START_BANKROLL

            bal, bank = START_BANKROLL, []
            for r in repo._conn.execute("SELECT start_utc, payout, stake FROM ai_bets WHERE result IS NOT NULL "
                                        "ORDER BY start_utc").fetchall():
                bal += (r["payout"] or 0) - r["stake"]
                bank.append({"d": r["start_utc"][:10], "v": round(bal)})
            out["bank"] = bank
        return out

    @app.get("/api/admin/ai_bankroll")
    async def get_ai_bankroll(authorization: str | None = Header(default=None)):
        """Admin-only: the AI's own virtual 10 000-rub bankroll (owner 2026-10-06) --
        it stakes on its own confident picks, this just reports how that's going."""
        chat_id = _auth(authorization)
        user = _get_user(repo, chat_id)
        if not billing.is_admin(user, admin_chat_ids):
            raise HTTPException(status_code=403, detail="Только для администраторов")
        now = datetime.now(timezone.utc)
        week_start = (now.astimezone(MSK_TZ) - timedelta(days=now.astimezone(MSK_TZ).weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0)
        summary = repo.ai_bankroll_summary(week_start.astimezone(timezone.utc).isoformat())
        bets = [{**_crests({"team_a": b["team_a"], "team_b": b["team_b"], "sport": b["sport"]}),
                 "league": b["league"], "label": b["label"], "odds": b["odds"], "confidence": b["confidence"],
                 "stake": b["stake"], "result": b["result"], "payout": b["payout"], "placed_at": b["placed_at"]}
                for b in repo.ai_bets_since((now - timedelta(days=14)).isoformat())]
        # Value bank (owner 2026-12-08): flat 1000 ₽ only on winner picks where the AI's
        # % beats the margin-free market by VALUE_EDGE+ points. Forward test from VALUE_START.
        from bot.analysis.ai import VALUE_EDGE, VALUE_START

        vrows = repo._conn.execute(
            "SELECT result, odds FROM ai_analyses WHERE start_utc >= ? AND odds > 1 AND json_valid(payload) "
            "AND CAST(json_extract(payload, '$.edge') AS INTEGER) >= ? "
            "AND IFNULL(json_extract(payload, '$.skip'), 0) != 1", (VALUE_START, VALUE_EDGE)).fetchall()
        settled = [r for r in vrows if r["result"] in ("win", "lose")]
        value = {"start": VALUE_START, "edge": VALUE_EDGE, "bets": len(settled),
                 "wins": sum(r["result"] == "win" for r in settled),
                 "profit": round(sum(1000 * (r["odds"] - 1) if r["result"] == "win" else -1000 for r in settled)),
                 "pending": sum(r["result"] is None for r in vrows)}
        return {**summary, "week_start": week_start.isoformat(), "bets": bets, "value": value}

    @app.get("/api/admin/expresses")
    async def get_admin_expresses(authorization: str | None = Header(default=None)):
        """Admin-only: past expresses -- both the daily auto-built ones pushed to all
        users, and the ones individual users found with «Найти экспресс» (owner
        2026-10-10)."""
        chat_id = _auth(authorization)
        user = _get_user(repo, chat_id)
        if not billing.is_admin(user, admin_chat_ids):
            raise HTTPException(status_code=403, detail="Только для администраторов")

        def leg_out(row) -> dict:
            return {**_crests({"team_a": row["team_a"], "team_b": row["team_b"], "sport": row["sport"] if "sport" in row.keys() else "football"}),
                    "league": row["league"], "label": row["option_label"], "odds": row["odds"],
                    "confidence": row["confidence"], "result": row["result"], "score": row["score"]}

        daily = []
        for row in repo.recent_sent_expresses(30):
            legs = [leg_out(r) for mid in row["express_key"].split("|") if (r := repo.get_ai_analysis(mid)) is not None]
            if legs:
                total_odds = 1.0
                for leg in legs:
                    total_odds *= leg["odds"]
                daily.append({"sent_at": row["sent_at"], "legs": legs, "total_odds": round(total_odds, 2)})

        found = []
        for row in repo.recent_user_expresses(30):
            payload = json.loads(row["payload"])
            legs = [leg_out(r) for p in payload["legs"] if (r := repo.get_ai_analysis(p["match_id"])) is not None]
            found.append({"chat_id": row["chat_id"], "found_at": row["found_at"],
                         "legs": legs or [_crests(p) for p in payload["legs"]],
                         "total_odds": payload.get("total_odds")})

        def status(legs: list[dict]) -> str:
            """Express verdict: lose if any leg lost, win when every leg won, a leg that
            was never settled ("unknown") counts as void -- win if the rest won."""
            res = [leg.get("result") for leg in legs]
            if not res:
                return "pending"
            if "lose" in res:
                return "lose"
            if any(r is None for r in res):
                return "pending"
            return "win" if "win" in res else "void"

        for e in daily + found:
            e["status"] = status(e["legs"])
        done = [e for e in daily + found if e["status"] in ("win", "lose")]
        return {"daily": daily, "found": found,
                "summary": {"win": sum(e["status"] == "win" for e in done), "total": len(done)}}

    ACTION_LABELS = {
        "open_app": "Открыл приложение", "ai_matches": "Листал матчи ИИ", "ai_analysis": "Разбор матча",
        "ai_screenshot": "Разбор по скриншоту", "picks": "Готовые прогнозы", "express": "Экспрессы",
        "express_find": "Искал экспресс", "settings": "Настройки",
        "paywall": "Открыл оплату", "pay_click": "Нажал «оплатить»",
    }

    @app.get("/api/admin/user_picks")
    async def get_admin_user_picks(authorization: str | None = Header(default=None)):
        """Admin-only (owner 2026-10-23): which matches each user analysed and whether
        those forecasts came in, admins excluded. Shows the user's Telegram @username /
        name (owner 2026-11-06: "хочу посмотреть кто что делал"), chat id if unknown."""
        from bot.analysis.results import score_text

        chat_id = _auth(authorization)
        if not billing.is_admin(_get_user(repo, chat_id), admin_chat_ids):
            raise HTTPException(status_code=403, detail="Только для администраторов")
        hit = repo._STAT_HIT_SQL
        rows = repo._conn.execute(
            f"SELECT u.chat_id, u.day, a.team_a, a.team_b, a.league, a.sport, a.start_utc, a.option_label, "
            f"a.odds, a.score, a.final_score, {hit} AS stat_hit FROM ai_usage u JOIN ai_analyses a ON a.match_id = u.match_id "
            f"ORDER BY u.day DESC, a.start_utc DESC"
        ).fetchall()
        names = repo.user_names()
        users: dict[int, dict] = {}
        for r in rows:
            if r["chat_id"] in admin_chat_ids:
                continue
            u = users.setdefault(r["chat_id"], {
                "alias": names.get(r["chat_id"]) or f"ID {r['chat_id']}", "chat_id": r["chat_id"],
                "picks": [], "win": 0, "lose": 0})
            u["picks"].append({"day": r["day"], "team_a": r["team_a"], "team_b": r["team_b"], "league": r["league"],
                               "sport": r["sport"], "start_label": format_match_start(r["start_utc"]),
                               "label": r["option_label"], "odds": r["odds"], "score": score_text(r), "hit": r["stat_hit"]})
            if r["stat_hit"] in ("win", "lose"):
                u[r["stat_hit"]] += 1
        out = sorted(users.values(), key=lambda u: -len(u["picks"]))
        return {"users": out}

    @app.get("/api/admin/activity")
    async def get_admin_activity(authorization: str | None = Header(default=None)):
        """Admin-only: who actually used the app today and what they did most (owner
        2026-10-09) -- admins are excluded everywhere here, both as viewers and as
        logged activity (bot/webapp/api.py's _log never writes for an admin chat_id)."""
        chat_id = _auth(authorization)
        user = _get_user(repo, chat_id)
        if not billing.is_admin(user, admin_chat_ids):
            raise HTTPException(status_code=403, detail="Только для администраторов")
        now = datetime.now(timezone.utc)
        day_start = now.astimezone(MSK_TZ).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        summary = repo.activity_summary(day_start.isoformat(), admin_chat_ids)
        recent = repo.recent_active_users(day_start.isoformat(), admin_chat_ids, limit=30)
        names = repo.user_names()
        return {
            "active_users": summary["active_users"],
            "total_actions": summary["total_actions"],
            "actions": [{**a, "label": ACTION_LABELS.get(a["action"], a["action"])} for a in summary["actions"]],
            "users": [{"chat_id": r["chat_id"], "ava": f"/api/ava/{r['chat_id']}?s={_ava_sig(r['chat_id'])}", "name": names.get(r["chat_id"], ""), "count": r["n"], "last_at": r["last_at"],
                      "actions": r["actions"].split(",") if r["actions"] else []} for r in recent],
        }

    @app.get("/api/logo")
    async def get_logo(u: str):
        """Team crest as a transparent PNG (owner 2026-12-10: white-square crests like NiP
        were invisible on the dark UI). The solid background around the crest -- flood
        fill from the corners -- becomes transparent. Cached on disk forever."""
        from fastapi.responses import FileResponse

        from bot.webapp.logo_png import transparent_logo

        path = await transparent_logo(u)
        if path is None:
            raise HTTPException(status_code=404)
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})

    @app.get("/api/admin/funnel")
    async def get_admin_funnel(days: int = 7, authorization: str | None = Header(default=None)):
        """Admin «Воронка» (owner 2026-12-10): where people drop off between opening the
        app and paying -- distinct users per step over the last `days` days."""
        chat_id = _auth(authorization)
        if not billing.is_admin(_get_user(repo, chat_id), admin_chat_ids):
            raise HTTPException(status_code=403, detail="Только для администраторов")
        since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 90)))).isoformat()
        opt = {k: len(repo.morning_push_ids(v)) for k, v in (("yes", 1), ("no", 0), ("unasked", None))}
        return {"days": days, "steps": [{"key": k, "n": n} for k, n in repo.funnel(since, admin_chat_ids)],
                "morning_push": opt}

    _ava_cache: dict[int, tuple[float, bytes | None]] = {}

    @app.get("/api/ava/{cid}")
    async def get_avatar(cid: int, s: str = ""):
        """User avatar for admin lists (owner 2026-12-10). <img> can't send our auth
        header, so the URL carries an HMAC of the chat_id made by an admin endpoint;
        the bot token never reaches the client."""
        from fastapi.responses import Response

        if bot is None or not hmac.compare_digest(s, _ava_sig(cid)):
            raise HTTPException(status_code=404)
        hit = _ava_cache.get(cid)
        if hit is None or time.time() - hit[0] > 6 * 3600:
            data = None
            try:
                photos = await bot.get_user_profile_photos(cid, limit=1)
                if photos.photos:
                    f = await bot.get_file(photos.photos[0][0].file_id)  # smallest size
                    buf = await bot.download_file(f.file_path)
                    data = buf.read() if buf else None
            except Exception:
                data = None
            hit = _ava_cache[cid] = (time.time(), data)
        if not hit[1]:
            raise HTTPException(status_code=404)
        return Response(hit[1], media_type="image/jpeg", headers={"Cache-Control": "private, max-age=21600"})

    @app.get("/api/admin/subscribers")
    async def get_admin_subscribers(authorization: str | None = Header(default=None)):
        """Admin «Подписки» (owner 2026-12-08): every user with their status -- paid MAX,
        free MAX (trial / gifted days, never paid) or no access -- plus what they paid."""
        chat_id = _auth(authorization)
        user = _get_user(repo, chat_id)
        if not billing.is_admin(user, admin_chat_ids):
            raise HTTPException(status_code=403, detail="Только для администраторов")
        now = datetime.now(timezone.utc)
        names = repo.user_names()
        pays = repo.payments_by_user()
        out = []
        for u in repo.get_all_users():
            if u.chat_id in admin_chat_ids:
                continue
            access = billing.has_access(u, now, admin_chat_ids)
            p = pays.get(u.chat_id)
            status = ("paid" if p else "free") if access else "none"
            out.append({
                "chat_id": u.chat_id, "ava": f"/api/ava/{u.chat_id}?s={_ava_sig(u.chat_id)}", "name": names.get(u.chat_id, ""), "status": status,
                "ever_paid": bool(p), "access_end": billing.access_end(u, now).isoformat(),
                "joined": u.trial_started_at,
                "pay_count": p["count"] if p else 0, "paid_rub": round(p["total_rub"]) if p else 0,
                "last_paid_at": p["last_at"] if p else None,
            })
        order = {"paid": 0, "free": 1, "none": 2}
        out.sort(key=lambda r: (order[r["status"]], -(datetime.fromisoformat(r["access_end"]).timestamp())))
        return {
            "counts": {k: sum(r["status"] == k for r in out) for k in order},
            "ever_paid": sum(r["ever_paid"] for r in out),
            "revenue_rub": sum(r["paid_rub"] for r in out),
            "users": out,
        }

    @app.get("/api/admin/stats")
    async def get_admin_stats(authorization: str | None = Header(default=None)):
        """Admin-only aggregate view -- 403 for anyone not in admin_chat_ids, same check
        as _user_out's is_admin flag. Reuses existing Repository/billing helpers rather
        than any new aggregation logic, so this stays consistent with what those same
        numbers mean everywhere else in the bot."""
        chat_id = _auth(authorization)
        user = _get_user(repo, chat_id)
        if not billing.is_admin(user, admin_chat_ids):
            raise HTTPException(status_code=403, detail="Только для администраторов")

        now = datetime.now(timezone.utc)
        all_users = repo.get_all_users()
        has_access_count = sum(1 for u in all_users if billing.has_access(u, now, admin_chat_ids))
        names = repo.user_names()

        return {
            "total_users": len(all_users),
            "on_trial": sum(1 for u in all_users if billing.on_trial(u, now)),
            "has_access": has_access_count,
            "expired": len(all_users) - has_access_count,
            "active_notifications": sum(1 for u in all_users if u.is_active),
            "referred_count": sum(1 for u in all_users if u.referred_by is not None),
            "payments": repo.get_payments_summary(),
            "acquisition_sources": repo.get_acquisition_source_counts(),
            "opportunities": repo.get_opportunity_stats(),
            "ai": {
                **repo.ai_admin_stats(now.astimezone(MSK_TZ).date().isoformat()),
                "wins": repo.ai_hit_rate()[0], "settled": repo.ai_hit_rate()[1],
            },
            "recent_users": [
                {
                    "chat_id": u.chat_id, "ava": f"/api/ava/{u.chat_id}?s={_ava_sig(u.chat_id)}",
                    "name": names.get(u.chat_id, ""),
                    "trial_started_at": u.trial_started_at,
                    "has_access": billing.has_access(u, now, admin_chat_ids),
                    "acquisition_source": u.acquisition_source,
                    # "С какого по какое" -- access_start is when the trial (their only
                    # possible starting point) began; access_end is the later of trial
                    # end and any subscription_expires_at, same value the dashboard's
                    # own lock screen is driven by (billing.has_access).
                    "access_start": u.trial_started_at,
                    "access_end": billing.access_end(u, now).isoformat(),
                }
                for u in repo.get_recent_users(limit=10)
            ],
        }

    @app.post("/api/prodamus/webhook")
    async def prodamus_webhook(request: Request):
        """Prodamus payment notification (form-urlencoded + HMAC in the `Sign` header).
        Verifies the signature, then -- only for payment_status=success -- extends the
        buyer's subscription and credits referral bookkeeping. order_num is the order_id
        we set when building the link: "sbp-<chat_id>-<plan_id>-<ts>"."""
        if not prodamus_secret_key:
            raise HTTPException(status_code=404, detail="Not configured")

        raw = await request.body()
        # Prodamus posts application/x-www-form-urlencoded -- parsed directly (no
        # python-multipart dependency), then PHP-nested keys are reassembled.
        pairs = parse_qsl(raw.decode("utf-8", "replace"), keep_blank_values=True)
        data = prodamus.parse_php_form(pairs)
        sign = request.headers.get("Sign") or request.headers.get("sign") or data.get("signature", "")

        if not prodamus.verify_signature(data, prodamus_secret_key, sign):
            logger.warning(
                "Prodamus webhook signature mismatch: received=%r computed=%r body=%r",
                sign, prodamus.compute_signature(
                    {k: v for k, v in data.items() if k.lower() not in ("sign", "signature")},
                    prodamus_secret_key,
                ),
                raw[:2000],
            )
            raise HTTPException(status_code=403, detail="bad signature")

        if not prodamus.is_paid(data):
            return PlainTextResponse("OK")  # pending / test ping / other status -- ack, do nothing

        order_num = str(data.get("order_num") or data.get("order_id") or "")
        parts = order_num.split("-")
        if len(parts) < 4 or parts[0] != "sbp" or not parts[1].isdigit():
            logger.warning("Prodamus webhook: unrecognised order_num %r", order_num)
            return PlainTextResponse("OK")
        chat_id = int(parts[1])
        plan_id = parts[2]
        plan = billing.PLANS_BY_ID.get(plan_id)
        if plan is None:
            logger.warning("Prodamus webhook: unknown plan_id %r (order %r)", plan_id, order_num)
            return PlainTextResponse("OK")

        charge_key = f"prodamus:{order_num}"
        if repo.has_payment(charge_key):
            return PlainTextResponse("OK")  # already credited -- webhook can be re-delivered

        try:
            amount = float(str(data.get("sum") or data.get("amount") or plan.price_rub))
        except (TypeError, ValueError):
            amount = float(plan.price_rub)

        repo.extend_subscription(chat_id, plan.days)
        repo.record_payment(chat_id, plan.id, "prodamus", amount, "RUB", charge_key)

        discount_used = max(0.0, float(plan.price_rub) - amount)
        if discount_used > 0:
            repo.consume_referral_balance(chat_id, discount_used)
        buyer = repo.get_user(chat_id)
        if buyer is not None and buyer.referred_by is not None:
            repo.credit_referral_balance(
                buyer.referred_by, billing.referral_commission_rub(amount, "RUB")
            )

        if bot is not None:
            try:
                await bot.send_message(chat_id, f"{vi('check_color')} Подписка продлена на {plan.label}. Спасибо!", parse_mode="HTML")
            except Exception:
                logger.exception("Prodamus webhook: failed to notify chat_id=%s", chat_id)

        return PlainTextResponse("OK")

    # ---- Подписка / оплата (Mini App) ----
    # Stars and cards reuse Telegram's native invoice (createInvoiceLink -> tg.openInvoice
    # on the frontend); the bot's existing successful_payment handler credits it, since
    # the payload is the plan id exactly like the button bot's own invoices. СБП goes
    # through the ЮKassa REST API (bot/core/payments.py), polled -- no webhook.

    def _plans_for(user: UserSettings) -> list[billing.Plan]:
        if repo.has_paid_since(user.chat_id, billing.DISCOUNT_RESET_AT):
            return list(billing.PLANS)
        return [billing.FIRST_PLAN if p.id == "7d" else p for p in billing.PLANS]

    @app.get("/api/subscription")
    async def get_subscription(authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        user = _get_user(repo, chat_id)
        _log(chat_id, "paywall")
        now = datetime.now(timezone.utc)
        return {
            "is_admin": billing.is_admin(user, admin_chat_ids),
            "has_access": billing.has_access(user, now, admin_chat_ids),
            "on_trial": billing.on_trial(user, now),
            "days_left": billing.days_left(user, now),
            "referral_balance_rub": user.referral_balance_rub,
            "methods": {
                "stars": bot is not None,
                "card": bot is not None and bool(yookassa_provider_token),
                "sbp": yookassa_client is not None,
            },
            "plans": [
                {"id": p.id, "label": p.label, "days": p.days, "price_rub": p.price_rub, "price_stars": p.price_stars}
                for p in _plans_for(user)
            ],
        }

    @app.post("/api/pay")
    async def create_payment(body: PayIn, authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        user = _get_user(repo, chat_id)
        _log(chat_id, "pay_click")
        plan = next((p for p in _plans_for(user) if p.id == body.plan_id), None)
        if plan is None:
            raise HTTPException(status_code=400, detail="Неизвестный тариф")

        if body.method in ("stars", "card"):
            if bot is None or (body.method == "card" and not yookassa_provider_token):
                raise HTTPException(status_code=400, detail="Этот способ оплаты недоступен")
            if body.method == "stars":
                currency, token, original = "XTR", "", float(plan.price_stars)
            else:
                currency, token, original = "RUB", yookassa_provider_token, float(plan.price_rub)
            discounted, _ = billing.referral_discount(original, currency, user.referral_balance_rub)
            amount = round(discounted) if currency == "XTR" else round(discounted * 100)
            link = await bot.create_invoice_link(
                title=f"Подписка на {plan.label}",
                description="Доступ к уведомлениям о вилках Арбитражного бота",
                payload=plan.id,
                provider_token=token,
                currency=currency,
                prices=[LabeledPrice(label=plan.label, amount=amount)],
            )
            return {"type": "invoice", "link": link}

        if body.method == "sbp":
            if yookassa_client is None:
                raise HTTPException(status_code=400, detail="Оплата по СБП недоступна")
            discounted, _ = billing.referral_discount(float(plan.price_rub), "RUB", user.referral_balance_rub)
            try:
                payment = await yookassa_client.create_sbp_payment(
                    amount_rub=discounted,
                    description=f"Подписка на {plan.label}",
                    return_url=f"https://t.me/{bot_username}" if bot_username else "https://t.me",
                    metadata={"chat_id": str(chat_id), "plan_id": plan.id},
                )
                url = payment["confirmation"]["confirmation_url"]
            except Exception:
                logger.exception("Mini App: failed to create ЮKassa СБП payment for chat_id=%s", chat_id)
                raise HTTPException(status_code=424, detail="Не удалось создать платёж, попробуйте позже")
            asyncio.create_task(poll_yookassa_sbp(bot, repo, yookassa_client, chat_id, payment["id"]))
            return {"type": "sbp", "url": url, "payment_id": payment["id"]}

        raise HTTPException(status_code=400, detail="Неизвестный способ оплаты")

    @app.get("/api/pay/sbp/{payment_id}")
    async def sbp_status(payment_id: str, authorization: str | None = Header(default=None)):
        chat_id = _auth(authorization)
        if repo.has_payment(f"yookassa_sbp:{payment_id}"):
            return {"paid": True}
        if yookassa_client is None:
            return {"paid": False}
        try:
            payment = await yookassa_client.get_payment(payment_id)
        except Exception:
            return {"paid": False}
        if yookassa_is_paid(payment) and credit_yookassa_sbp(repo, chat_id, payment) is not None:
            return {"paid": True}
        return {"paid": False, "status": payment.get("status")}

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
