"""Ready-made picks and expresses, built only from real AI analyses (bot/analysis/ai.py).

A background job analyses the day's top matches on its own so the "Готовые прогнозы"
feed and the expresses fill up without anyone tapping a match first. Expresses combine
2-4 of those picks (different matches, confidence medium/high) into total odds 2-6; the
express is exactly as good as its legs -- no extra "AI selection" claim beyond that.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from itertools import combinations

from bot.analysis.ai import Analyzer
from bot.analysis.catalog import SPORTS, get_full_line
from bot.analysis.results import predicted_outcome, score_text
from bot.db.repository import Repository

logger = logging.getLogger(__name__)

MSK = timezone(timedelta(hours=3))
# Daily auto-analysis of the most popular matches in every sport (owner 2026-10-03):
# per-sport quota for matches in the next 24h; popularity = top league (football) and
# market depth (how many lines the bookmaker offers -- big matches get the most).
SPORT_QUOTA = {"football": 8, "hockey": 4, "basketball": 4, "tennis": 4, "esports": 3,
               "table_tennis": 2, "volleyball": 3, "combat": 4}
DAILY_TARGET = sum(SPORT_QUOTA.values())
PER_RUN = 6               # model calls per job run (spreads cost/latency over the day)
RUN_EVERY_S = 3600
ACTIVE_HOURS = range(8, 23)
EXPRESS_LEG_ODDS = (1.3, 2.4)
EXPRESS_TOTAL = (1.8, 6.0)  # 2 safe legs (~1.35 each) still make an express
EXPRESS_COUNT = 3
EXPRESSES_ENABLED = False
AUTO_ANALYSIS = False  # owner 2026-10-23: tokens only when a user taps «Анализировать»  # owner 2026-10-19: "не делай больше экспрессы и удали их"
# How far ahead the app shows already-analysed matches (list verdicts, «Готовые
# прогнозы») -- as far as the «Главные матчи» block reaches, so a midweek UCL game
# analysed 3 days early isn't missing its «разобран» mark (owner 2026-10-17).
SHOWN_PICKS_HOURS = 168


def _stat_hit(winner_result: str | None, result: str | None) -> str | None:
    if winner_result == "win" or result == "win":
        return "win"
    if winner_result == "lose" or result == "lose":
        return "lose"
    return None


def pick_from_row(row) -> dict:
    payload = json.loads(row["payload"])
    return {
        "match_id": row["match_id"],
        "sport": row["sport"] if "sport" in row.keys() else "football",
        "team_a": row["team_a"],
        "team_b": row["team_b"],
        "league": row["league"],
        "start_utc": row["start_utc"],
        "label": row["option_label"],
        "odds": row["odds"],
        "confidence": row["confidence"],
        "summary": payload.get("summary", ""),
        "reasoning": payload.get("reasoning", ""),
        "result": row["result"],
        "predicted": predicted_outcome(row["payload"]),
        "probabilities": payload.get("probabilities"),
        "winner_result": row["winner_result"] if "winner_result" in row.keys() else None,
        # What the card's badge shows (owner 2026-10-09: "если одна из двух событий в
        # матче стоит галочка -- значит прогноз зашёл") -- a hit if EITHER the
        # predicted winner won OR the pick itself (e.g. a total) hit, matching
        # Repository._STAT_HIT_SQL so the app shows the same verdict it's counted by.
        "stat_result": _stat_hit(row["winner_result"] if "winner_result" in row.keys() else None, row["result"]),
        "score": score_text(row),
        "skip": bool(payload.get("skip")),
        "skip_reason": payload.get("skip_reason", ""),
        "popular": bool(row["popular"]) if "popular" in row.keys() else False,
    }


def upcoming_picks(repo: Repository, now: datetime | None = None, hours: int = 48) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    rows = repo.ai_analyses_between(now.isoformat(), (now + timedelta(hours=hours)).isoformat())
    return [pick_from_row(r) for r in rows]


def build_expresses(picks: list[dict], count: int = EXPRESS_COUNT, exclude: frozenset[str] = frozenset()) -> list[dict]:
    # Only high-confidence picks from top tournaments, never one the AI said to skip
    # (owner 2026-10-17: expresses passed 14 of 51 with "средняя" and minor leagues in).
    legs = [p for p in picks if p["confidence"] in ("высокая", "очень высокая")
            and p.get("popular", True) and not p.get("skip")
            and EXPRESS_LEG_ODDS[0] <= p["odds"] <= EXPRESS_LEG_ODDS[1]]
    rank = {"очень высокая": 0, "высокая": 1, "средняя": 2}
    legs.sort(key=lambda p: (rank.get(p["confidence"], 3), p["odds"]))
    out: list[dict] = []
    used: set[str] = set()
    for size in (3, 2, 4):
        for combo in combinations(legs, size):
            ids = {p["match_id"] for p in combo}
            if ids & used or len(ids) < size or "|".join(sorted(ids)) in exclude:
                continue
            total = 1.0
            for p in combo:
                total *= p["odds"]
            if EXPRESS_TOTAL[0] <= total <= EXPRESS_TOTAL[1]:
                out.append({"legs": list(combo), "total_odds": round(total, 2)})
                used |= ids
            if len(out) >= count:
                return out
    return out


def express_key(express: dict) -> str:
    return "|".join(sorted(p["match_id"] for p in express["legs"]))


def express_message(express: dict, full: bool) -> str:
    """Bot chat text for a freshly built express (full for MAX, teaser otherwise)."""
    import html

    if not full:
        return (f"🔥 <b>Экспресс дня готов!</b>\n\n{len(express['legs'])} матча, общий кэф "
                f"<b>{express['total_odds']:.2f}</b>. Ставки и обоснование — в MAX-доступе.")
    lines = [f"🔥 <b>Ваш экспресс готов!</b> Общий кэф <b>{express['total_odds']:.2f}</b>", ""]
    for i, p in enumerate(express["legs"], 1):
        start = datetime.fromisoformat(p["start_utc"]).astimezone(MSK).strftime("%d.%m %H:%M")
        emoji = SPORTS.get(p.get("sport", "football"), {}).get("emoji", "⚽")
        lines.append(f"{i}. {emoji} <b>{html.escape(p['team_a'])} — {html.escape(p['team_b'])}</b> · {start} МСК")
        lines.append(f"   🎯 {html.escape(p['label'])} @ <b>{p['odds']:.2f}</b> · уверенность: {html.escape(p['confidence'])}")
    lines += ["", "Экспресс проигрывает, если не зашла хоть одна ставка. Аналитика, а не гарантия. 18+"]
    return "\n".join(lines)


async def push_new_expresses(repo: Repository, bot, webapp_url: str, admin_chat_ids: frozenset[int]) -> int:
    """Send every not-yet-sent express: full to users with access, a once-a-day teaser to
    the rest. Each express goes out once (sent_expresses)."""
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

    from bot.core import billing

    now = datetime.now(timezone.utc)
    if now.astimezone(MSK).hour not in ACTIVE_HOURS:
        return 0  # nobody wants a push at 3 a.m.
    fresh = [e for e in build_expresses(upcoming_picks(repo, now)) if not repo.express_sent(express_key(e))]
    if not fresh:
        return 0
    day_start = now.astimezone(MSK).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    teaser_today = repo.expresses_sent_since(day_start.isoformat()) == 0
    button = [[InlineKeyboardButton(text="📡 Открыть в Матч Радаре", web_app=WebAppInfo(url=webapp_url))]] if webapp_url else []
    sent = 0
    for express in fresh:
        repo.mark_express_sent(express_key(express))
        for user in repo.get_all_users():
            full = billing.has_access(user, now, admin_chat_ids)
            if not full and not teaser_today:
                continue
            try:
                await bot.send_message(
                    user.chat_id, express_message(express, full), parse_mode="HTML",
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=button) if button else None,
                    disable_notification=user.muted,
                )
                sent += 1
            except Exception:
                pass  # blocked the bot / deleted account
            await asyncio.sleep(0.05)
        teaser_today = False  # at most one teaser a day for non-subscribers
    return sent


MORNING_HOUR, EVENING_HOUR = 10, 21
GOOD_DAY_RATE = 0.6


async def _broadcast(repo: Repository, bot, webapp_url: str, text_for) -> int:
    """text_for(user) -> str | None; sends to every user, skipping None."""
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

    markup = (InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📡 Открыть Матч Радар",
              web_app=WebAppInfo(url=webapp_url))]]) if webapp_url else None)
    sent = 0
    for user in repo.get_all_users():
        text = text_for(user)
        if not text:
            continue
        try:
            await bot.send_message(user.chat_id, text, parse_mode="HTML", reply_markup=markup,
                                   disable_notification=user.muted)
            sent += 1
        except Exception:
            pass  # blocked the bot / deleted account
        await asyncio.sleep(0.05)
    return sent


async def daily_pushes(repo: Repository, bot, webapp_url: str, admin_chat_ids: frozenset[int],
                       news_chat_id: int | None = None) -> None:
    """A reason to open the app every day (owner 2026-10-12): 10:00 MSK «экспресс дня
    готов» (full for MAX, total-odds teaser for free), 21:00 MSK «итог дня» -- how
    many of today's AI forecasts came in. Each fires once per day."""
    import html

    from bot.core import billing

    now = datetime.now(timezone.utc)
    local = now.astimezone(MSK)
    day = local.date().isoformat()
    # Expresses removed from the product (owner 2026-10-19) -- no morning express push.
    if EXPRESSES_ENABLED and local.hour >= MORNING_HOUR and local.hour < EVENING_HOUR and not repo.alert_sent(f"push_am_{day}"):
        expresses = build_expresses(upcoming_picks(repo, now, hours=24))
        if expresses:
            repo.mark_alert_sent(f"push_am_{day}")
            e = expresses[0]
            repo.mark_express_sent(express_key(e))
            teaser = (f"🔥 <b>Экспресс дня готов!</b> Общий кэф <b>{e['total_odds']:.2f}</b>\n\n"
                      f"{len(e['legs'])} матча: " + ", ".join(html.escape(f"{p['team_a']} — {p['team_b']}") for p in e["legs"])
                      + "\n\n🔒 Исходы — в MAX. Первая неделя всего за 149 ₽.")
            n = await _broadcast(repo, bot, webapp_url,
                                 lambda u: express_message(e, True) if billing.has_access(u, now, admin_chat_ids) else teaser)
            logger.info("Morning express push: %s", n)
    if local.hour >= EVENING_HOUR and not repo.alert_sent(f"push_pm_{day}"):
        start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        rows = repo.day_results((start - timedelta(hours=6)).isoformat(), now.isoformat())
        repo.mark_alert_sent(f"push_pm_{day}")
        wins = sum(r["stat_hit"] == "win" for r in rows)
        # only good days (owner 2026-12-10): «3 из 9 зашли» every evening drives people away
        if len(rows) >= 2 and wins / len(rows) >= GOOD_DAY_RATE:
            lines = [f"📊 <b>Итог дня: {wins} из {len(rows)} прогнозов ИИ зашли</b>", ""]
            for r in rows[:8]:
                mark = "✅" if r["stat_hit"] == "win" else "❌"
                lines.append(f"{mark} {html.escape(r['team_a'])} — {html.escape(r['team_b'])} {html.escape(r['score'] or '')}")
            text = "\n".join(lines)
            n = await _broadcast(repo, bot, webapp_url, lambda u: text)
            logger.info("Evening results push: %s", n)
            if news_chat_id is not None and wins:
                await post_day_results_to_channel(bot, news_chat_id, rows, wins)


async def post_day_results_to_channel(bot, chat_id: int, rows, wins: int) -> None:
    """Evening «Итог дня» in the channel (owner 2026-10-23): the forecasts that came in,
    with the AI's bet and the real score, plus the honest day total."""
    import html

    lines = ["📊 <b>Итог дня от ИИ Матч Радар</b>", ""]
    for r in rows:
        if r["stat_hit"] != "win":
            continue
        if r["result"] == "win":
            what = f"🎯 {html.escape(r['option_label'] or '')} @ {r['odds']:.2f}"
        else:  # the bet missed, the predicted winner won -- say exactly that
            pred = predicted_outcome(r["payload"])
            who = {"1": r["team_a"], "2": r["team_b"], "X": "ничья"}.get(pred, "")
            what = f"🏁 Угадан победитель: {html.escape(who)}"
        lines.append(f"✅ <b>{html.escape(r['team_a'])} — {html.escape(r['team_b'])}</b> {html.escape(r['score'] or '')}\n"
                     f"     {what}")
    lines += ["", f"Всего за день: <b>{wins} из {len(rows)}</b> прогнозов зашли.",
              "Разбор любого матча — в приложении Матч Радар 👇"]
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    try:
        # the 👇 pointed at nothing (owner 2026-12-11): a real button into the bot
        me = await bot.get_me()
        markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="📡 Открыть МАТЧ РАДАР", url=f"https://t.me/{me.username}?start=channel_results")]])
        await bot.send_message(chat_id, "\n".join(lines), parse_mode="HTML", reply_markup=markup)
    except Exception:
        logger.exception("Channel day results post failed")


# One football + one hockey match of the day analysed automatically every morning (owner
# 2026-10-23) -- they open instantly; everything else is analysed only on a user's tap.
FEATURED_HOUR = 9
FEATURED_SPORTS = ("football", "hockey")


async def featured_daily(analyzer: Analyzer, repo: Repository, now: datetime) -> None:
    local = now.astimezone(MSK)
    key = f"featured_{local.date().isoformat()}"
    if local.hour < FEATURED_HOUR or repo.alert_sent(key):
        return
    repo.mark_alert_sent(key)
    line = await get_full_line()
    for sport in FEATURED_SPORTS:
        pool = [m for m in line if m.sport == sport and m.is_popular and m.options
                and now < m.start_utc <= now + timedelta(hours=24)]
        if not pool:
            continue
        m = min(pool, key=lambda m: (m.priority, m.start_utc))
        try:
            await analyzer.analyze(m)
            logger.info("Featured %s of the day analysed: %s — %s", sport, m.team_a, m.team_b)
        except Exception:
            logger.exception("Featured analysis failed for %s", m.id)


def popular_to_analyse(matches, have: set[str], now: datetime) -> list:
    """Most popular not-yet-analysed matches of the next 24h, filling each sport's quota."""
    soon = [m for m in matches if now < m.start_utc <= now + timedelta(hours=24) and m.options]
    out = []
    for sport, quota in SPORT_QUOTA.items():
        pool = [m for m in soon if m.sport == sport]
        done = sum(m.id in have for m in pool)
        pool = [m for m in pool if m.id not in have]
        pool.sort(key=lambda m: (m.priority, -len(m.options), m.start_utc))
        out += pool[:max(0, quota - done)]
    # earliest kick-offs first, so nothing starts before it gets analysed
    return sorted(out, key=lambda m: m.start_utc)


FIGHT_HIGHLIGHT_SPORTS = ("combat",)
FIGHT_HIGHLIGHT_EVERY = timedelta(days=3)  # owner 2026-10-07: "редко пость самую интересную инфу"


def fight_highlight_message(pick: dict) -> str:
    import html

    emoji = SPORTS.get(pick["sport"], {}).get("emoji", "🥊")
    start = datetime.fromisoformat(pick["start_utc"]).astimezone(MSK).strftime("%d.%m %H:%M")
    lines = [
        f"{emoji} <b>Большой бой на подходе!</b>", "",
        f"<b>{html.escape(pick['team_a'])} — {html.escape(pick['team_b'])}</b>",
        f"🏆 {html.escape(pick['league'])} · {start} МСК",
    ]
    if pick.get("summary"):
        lines += ["", html.escape(pick["summary"])]
    lines += ["", f"🧠 Прогноз ИИ: {html.escape(pick['label'])} · уверенность {pick['confidence']}",
              "", "⚠️ Это только анализ ИИ, а не гарантия результата. 18+"]
    return "\n".join(lines)


async def post_fight_highlight(repo: Repository, bot, chat_id: int, now: datetime) -> bool:
    """Rarely (at most once every FIGHT_HIGHLIGHT_EVERY) posts the single most confident
    upcoming MMA/boxing pick -- among popular (is_popular) matches -- to the news
    channel, so a big UFC/boxing card gets a heads-up there without turning the channel
    into a combat-sports feed."""
    if repo.fight_highlights_since((now - FIGHT_HIGHLIGHT_EVERY).isoformat()):
        return False
    rank = {"очень высокая": 0, "высокая": 1, "средняя": 2}
    candidates = [p for p in upcoming_picks(repo, now, hours=72)
                 if p["sport"] in FIGHT_HIGHLIGHT_SPORTS and p["confidence"] in rank
                 and not repo.fight_highlight_posted(p["match_id"])]
    if not candidates:
        return False
    candidates.sort(key=lambda p: (rank[p["confidence"]], p["start_utc"]))
    pick = candidates[0]
    try:
        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

        me = await bot.get_me()
        await bot.send_message(chat_id, fight_highlight_message(pick), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="📡 Открыть МАТЧ РАДАР", url=f"https://t.me/{me.username}?start=channel_fight")]]))
    except Exception:
        logger.exception("Fight highlight post failed")
        return False
    repo.mark_fight_highlight_posted(pick["match_id"])
    return True


async def run_daily_picks(analyzer: Analyzer, repo: Repository, bot=None, webapp_url: str = "",
                          admin_chat_ids: frozenset[int] = frozenset(), news_chat_id: int | None = None) -> None:
    while True:
        try:
            now = datetime.now(timezone.utc)
            if AUTO_ANALYSIS and now.astimezone(MSK).hour in ACTIVE_HOURS:
                have = {p["match_id"] for p in upcoming_picks(repo, now, hours=24)}
                for match in popular_to_analyse(await get_full_line(), have, now)[:PER_RUN]:
                    try:
                        await analyzer.analyze(match)
                    except Exception:
                        logger.exception("Daily analysis failed for %s", match.id)
            await featured_daily(analyzer, repo, now)
            if bot is not None:
                # Scheduled 10:00 / 21:00 pushes replace the old "every new express"
                # stream (owner 2026-10-12).
                await daily_pushes(repo, bot, webapp_url, admin_chat_ids, news_chat_id)
                from bot.core.morning import ask_optin, morning_push

                await ask_optin(repo, bot)
                await morning_push(repo, bot, webapp_url, admin_chat_ids)
                if news_chat_id is not None and await post_fight_highlight(repo, bot, news_chat_id, now):
                    logger.info("Fight highlight posted to the channel")
        except Exception:
            logger.exception("Daily AI picks run failed")
        await asyncio.sleep(RUN_EVERY_S)
