"""«Матч дня от ИИ» morning push, opt-in only (owner 2026-12-10: "кнопку сделай чтобы
человек нажал нужна ему эта подписка или нет").

- ask_optin: once, every user who was never asked gets «Присылать утром матч дня?» with
  ✅ Да / ❌ Нет buttons (callback mp:1 / mp:0 -> users.morning_push).
- morning_push: at MORNING_HOUR MSK, the day's top analysed match goes to users who said
  yes. Free users see the AI verdict (winner + %), MAX users also the AI bet. Every push
  carries «🔕 Не присылать» so it's one tap to stop.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
from datetime import datetime, timedelta, timezone

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from bot.core import billing
from bot.db.repository import Repository

logger = logging.getLogger(__name__)

MSK = timezone(timedelta(hours=3))
MORNING_HOUR = 10
ASK_KEY = "morning_optin_ask_v1"
YES, NO = "mp:1", "mp:0"
ASK_TEXT = ("☀️ <b>Хотите каждое утро получать «Матч дня от ИИ»?</b>\n\n"
            "Один главный матч дня: кто победит по мнению ИИ и с какой вероятностью. "
            "Одно сообщение в 10:00 МСК, отключить можно в любой момент.")


def ask_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Да, присылать", callback_data=YES),
                                                  InlineKeyboardButton(text="❌ Нет", callback_data=NO)]])


async def ask_optin(repo: Repository, bot) -> int:
    if repo.alert_sent(ASK_KEY) or not 12 <= datetime.now(MSK).hour < 21:
        return 0  # once, and in the daytime -- never a 1 a.m. broadcast
    repo.mark_alert_sent(ASK_KEY)
    sent = 0
    for cid in repo.morning_push_ids(None):
        try:
            await bot.send_message(cid, ASK_TEXT, parse_mode="HTML", reply_markup=ask_markup())
            sent += 1
        except Exception:
            pass  # blocked the bot
        await asyncio.sleep(0.05)
    logger.info("Morning push opt-in asked: %s", sent)
    return sent


def match_of_the_day(repo: Repository, now: datetime):
    rows = repo._conn.execute(
        "SELECT * FROM ai_analyses WHERE popular = 1 AND start_utc > ? AND start_utc <= ? AND json_valid(payload)",
        (now.isoformat(), (now + timedelta(hours=24)).isoformat())).fetchall()
    best, score = None, -1.0
    for r in rows:
        p = json.loads(r["payload"])
        if p.get("skip"):
            continue
        pr = p.get("probabilities") or {}
        top = max(pr.values() or [0])
        s = top + (15 if r["sport"] == "football" else 0)
        if s > score:
            best, score = (r, p), s
    return best


def push_text(row, payload: dict, full: bool) -> str:
    pr = payload.get("probabilities") or {}
    fav = max(("p1", "x", "p2"), key=lambda k: pr.get(k, 0))
    team = {"p1": row["team_a"], "p2": row["team_b"]}.get(fav)
    start = datetime.fromisoformat(row["start_utc"]).astimezone(MSK)
    if team is None:
        verdict = f"Ничья — <b>{pr.get('x')}%</b>"
    elif payload.get("double_chance"):
        verdict = f"Победа или ничья: <b>{html.escape(team)}</b> — <b>{pr[fav] + pr.get('x', 0)}%</b>"
    else:
        verdict = f"Победит <b>{html.escape(team)}</b> — <b>{pr[fav]}%</b>"
    lines = ["☀️ <b>Матч дня от ИИ</b>", "",
             f"{html.escape(row['team_a'])} — {html.escape(row['team_b'])}",
             f"{html.escape(row['league'] or '')} · {start:%H:%M} МСК", "", f"🏁 {verdict}"]
    if full and row["option_label"]:
        lines.append(f"🎯 Ставка ИИ: <b>{html.escape(row['option_label'])}</b> @ {row['odds']:.2f}")
    elif not full:
        lines += ["", "🔒 Ставка ИИ и полный разбор — в MAX."]
    lines += ["", "<i>Это анализ ИИ, а не гарантия. 18+</i>"]
    return "\n".join(lines)


async def morning_push(repo: Repository, bot, webapp_url: str, admins: frozenset[int]) -> int:
    now = datetime.now(timezone.utc)
    local = now.astimezone(MSK)
    key = f"morning_push_{local.date().isoformat()}"
    if local.hour < MORNING_HOUR or local.hour >= 14 or repo.alert_sent(key):
        return 0
    best = match_of_the_day(repo, now)
    if best is None:
        return 0  # nothing analysed yet today -- retry next run, until 14:00
    repo.mark_alert_sent(key)
    row, payload = best
    rows = [[InlineKeyboardButton(text="📡 Открыть разбор", web_app=WebAppInfo(url=webapp_url))]] if webapp_url else []
    rows.append([InlineKeyboardButton(text="🔕 Не присылать", callback_data=NO)])
    markup = InlineKeyboardMarkup(inline_keyboard=rows)
    sent = 0
    for cid in repo.morning_push_ids(1):
        user = repo.get_user(cid)
        if user is None:
            continue
        try:
            await bot.send_message(cid, push_text(row, payload, billing.has_access(user, now, admins)),
                                   parse_mode="HTML", reply_markup=markup, disable_notification=user.muted)
            sent += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    logger.info("Morning match-of-the-day push: %s", sent)
    return sent
