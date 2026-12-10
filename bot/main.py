from __future__ import annotations

import asyncio
import os
import time
import logging
import socket

import uvicorn
from aiogram import Bot, Dispatcher, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramNetworkError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, BotCommand, MenuButtonWebApp, WebAppInfo

from bot.config import load_config
from bot.core.monitor import run_monitor_loop
from bot.core.state import LatestState
from bot.db.repository import Repository
from bot.handlers.commands import register_handlers
from bot.providers.baltbet import BaltbetProvider
from bot.providers.cryptobot import CryptoPayClient
from bot.providers.yookassa_api import YooKassaClient
from bot.providers.fonbet import FonbetProvider
from bot.providers.leon import LeonProvider
from bot.providers.marathon import MarathonProvider
from bot.providers.melbet import MelbetProvider
from bot.providers.oddspapi import OddsPapiProvider
from bot.providers.olimpbet import OlimpBetProvider
from bot.providers.pari import PariProvider
from bot.providers.surebet import SurebetFinder
from bot.providers.the_odds_api import TheOddsApiProvider
from bot.providers.betcity import BetcityProvider
from bot.providers.winline import WinlineProvider
from bot.providers.zenit import ZenitProvider
from bot.webapp.api import register_api

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

STARTUP_RETRY_ATTEMPTS = 5
STARTUP_RETRY_DELAY_SECONDS = 5


async def _get_me_with_retries(bot: Bot):
    """A single flaky network timeout during startup used to crash the whole process --
    confirmed live on the production VPS, systemd was restarting it every ~70 seconds on
    repeat TelegramNetworkError from this exact call. Retrying a handful of times here is
    far cheaper than a full process restart (which also drops the monitor loop and any
    in-flight browser/HTTP sessions)."""
    last_error: Exception | None = None
    for attempt in range(1, STARTUP_RETRY_ATTEMPTS + 1):
        try:
            return await bot.get_me()
        except TelegramNetworkError as e:
            last_error = e
            logger.warning("bot.get_me() failed (attempt %d/%d): %s", attempt, STARTUP_RETRY_ATTEMPTS, e)
            await asyncio.sleep(STARTUP_RETRY_DELAY_SECONDS)
    raise last_error


def _open_app_markup(_language: str = "ru"):
    url = os.environ.get("WEBAPP_URL", "").rstrip("/")
    if not url:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📡 Открыть Матч Радар", web_app=WebAppInfo(url=url))]])


VILKI_ENABLED = False
# Claude is spent ONLY when a user taps «Анализировать» (owner 2026-10-23: the hourly
# auto-analysis, scheduled pre-kickoff pass, AI news posts and AI logo lookups burned
# ~19M tokens a day, mostly on minor matches nobody opened). On-demand stays: the
# analysis itself and the «Подробный разбор за 60 мин» button.
AI_ON_DEMAND_ONLY = True


async def main() -> None:
    config = load_config()
    repo = Repository(config.db_path)

    # Confirmed live on the production VPS: resolving api.telegram.org's AAAA (IPv6)
    # record stalls for 100+ seconds before falling back to IPv4 -- a plain `curl -4`
    # to the same host responds in well under a second, and disabling IPv6 at the OS
    # level (sysctl) didn't fix it (still a DNS-resolution-time issue, not a routing
    # one). Forcing the connector to IPv4 here sidesteps it at the source rather than
    # depending on the retry/timeout hardening elsewhere to paper over a 100+ second hang.
    session = AiohttpSession()
    session._connector_init["family"] = socket.AF_INET
    bot = Bot(token=config.bot_token, session=session)
    dp = Dispatcher()
    state = LatestState()

    sources = [
        OddsPapiProvider(api_key=config.odds_api_key, base_url=config.odds_api_base_url),
        FonbetProvider(),
        PariProvider(),
        MarathonProvider(),
        BaltbetProvider(),
        ZenitProvider(),
        BetcityProvider(),
        WinlineProvider(),
        LeonProvider(),
        OlimpBetProvider(),
    ]
    # The Odds API only returns non-RF (EU) books -- every quote it yields would be
    # dropped by the RF-register filter, so it's just wasted requests then.
    if not config.licensed_bookmakers_only:
        sources.append(TheOddsApiProvider(api_key=config.the_odds_api_key))
    # Opt-in, heavier than everything else here (drives a real headless Chromium) --
    # see bot/providers/melbet.py's module docstring. Melbet IS an RF-registered
    # operator (see bot/core/bookmakers.py), so unlike The Odds API above this one
    # isn't tied to licensed_bookmakers_only at all -- ENABLE_MELBET alone decides it.
    if config.enable_melbet:
        sources.append(MelbetProvider())
    surebet_finder = SurebetFinder(api_token=config.surebet_api_token)
    # Off unless BOTH a token is set AND enable_crypto_payment is on -- 259-ФЗ ст. 14
    # bars RF residents/entities from accepting digital currency as payment.
    crypto_pay_client = (
        CryptoPayClient(api_token=config.cryptobot_api_token)
        if config.cryptobot_api_token and config.enable_crypto_payment
        else None
    )
    yookassa_client = (
        YooKassaClient(config.yookassa_shop_id, config.yookassa_secret_key)
        if config.yookassa_shop_id and config.yookassa_secret_key
        else None
    )

    me = await _get_me_with_retries(bot)

    analyzer = None
    settle_task: asyncio.Task | None = None
    picks_task: asyncio.Task | None = None
    if config.anthropic_api_key:
        from bot.analysis.ai import Analyzer
        from bot.analysis.results import run_settler

        analyzer = Analyzer(
            repo, config.anthropic_api_key, model=config.news_model,
            api_football_key=config.api_football_key, football_data_key=config.football_data_key,
            openscores_api_key=config.openscores_api_key,
            bot=bot, admin_chat_ids=config.admin_chat_ids,
        )
        settle_task = asyncio.create_task(run_settler(repo, bot, config.admin_chat_ids))
        from bot.core.reminders import run_reminders

        # trial-ending + "match in an hour" reminders (owner 2026-11-07)
        reminders_task = asyncio.create_task(run_reminders(repo, bot, config.admin_chat_ids, config.webapp_url))  # noqa: F841 (lives with the process)
        from bot.analysis.logos import run_logo_filler

        logos_task = asyncio.create_task(run_logo_filler(analyzer, repo, config.api_football_key))  # noqa: F841 (lives with the process)
        from bot.analysis.final_pass import run_final_pass, run_lessons

        # pre-kickoff final pass back on (owner 2026-12-11), lessons in their own weekly loop
        final_task = asyncio.create_task(run_final_pass(analyzer, repo))  # noqa: F841 (lives with the process)
        lessons_task = asyncio.create_task(run_lessons(analyzer, repo))  # noqa: F841 (lives with the process)
        from bot.analysis.picks import run_daily_picks

        picks_task = asyncio.create_task(run_daily_picks(
            analyzer, repo, bot, config.webapp_url, config.admin_chat_ids,
            news_chat_id=config.news_chat_id,
        ))
    # AI analysis lives in the Mini App only now (app-first bot, 2026-10-03); the chat-bot
    # AI screens (bot/handlers/analysis.py) are no longer registered.

    dp.include_router(
        register_handlers(
            repo,
            state,
            yookassa_provider_token=config.yookassa_provider_token,
            admin_chat_ids=config.admin_chat_ids,
            bot_username=me.username or "",
            poll_interval_seconds=config.poll_interval_seconds,
            crypto_pay_client=crypto_pay_client,
            yookassa_client=yookassa_client,
            webapp_url=config.webapp_url,
            required_channel_id=config.required_channel_id,
            required_channel_username=config.required_channel_username,
            prodamus_form_url=config.prodamus_form_url,
            prodamus_npd_income_type=config.prodamus_npd_income_type,
            wins_channel_id=config.news_chat_id or config.showcase_chat_id,
        )
    )

    # Mini App backend -- bound to 127.0.0.1 only (never exposed on the public interface
    # directly); reaching it from the outside needs a reverse proxy/tunnel in front (see
    # bot/webapp/api.py's module docstring and the deploy notes for how this VPS does it
    # via cloudflared, since there's no domain to put a normal TLS cert on). A no-op,
    # not an error, when WEBAPP_URL is unset -- same opt-in pattern as Melbet/crypto pay.
    webapp_task: asyncio.Task | None = None
    if config.webapp_url:
        webapp_app = register_api(
            repo,
            state,
            config.admin_chat_ids,
            api_football_key=config.api_football_key,
            bot=bot,
            required_channel_id=config.required_channel_id,
            required_channel_username=config.required_channel_username,
            prodamus_secret_key=config.prodamus_secret_key,
            football_data_key=config.football_data_key,
            yookassa_provider_token=config.yookassa_provider_token,
            yookassa_client=yookassa_client,
            bot_username=me.username or "",
            analyzer=analyzer,
        )
        uv_config = uvicorn.Config(webapp_app, host="127.0.0.1", port=config.webapp_port, log_level="warning")
        webapp_task = asyncio.create_task(uvicorn.Server(uv_config).serve())

    # Arbitrage ("вилки") search is switched off entirely (owner 2026-10-19: "вилки убери
    # и не анализируй их вообще") -- the monitor loop that polls every bookmaker never starts.
    monitor_task = None
    if VILKI_ENABLED:
      monitor_task = asyncio.create_task(
        run_monitor_loop(
            sources=sources,
            repo=repo,
            bot=bot,
            games=config.games,
            poll_interval_seconds=config.poll_interval_seconds,
            state=state,
            surebet_finder=surebet_finder,
            admin_chat_ids=config.admin_chat_ids,
            showcase_chat_id=config.showcase_chat_id,
            showcase_interval_seconds=config.showcase_interval_seconds,
            bot_username=me.username or "",
            required_channel_id=config.required_channel_id,
            required_channel_username=config.required_channel_username,
            licensed_bookmakers_only=config.licensed_bookmakers_only,
            # Silently refreshes the persistent bottom keyboard on every notification a
            # user gets -- see _notify_group's docstring for why (Telegram clients have
            # been seen dropping it with no action on our side that would explain it).
            # every notification carries an "open the app" button (app-first bot)
            keyboard_factory=_open_app_markup,
        )
    )


    news_task: asyncio.Task | None = None
    if config.news_chat_id and config.anthropic_api_key and not AI_ON_DEMAND_ONLY:
        from bot.core.news_channel import NewsPoster

        news_task = asyncio.create_task(
            NewsPoster(
                bot, repo, config.news_chat_id, config.anthropic_api_key,
                model=config.news_model,
                posts_per_day=config.news_posts_per_day,
                channel_username=config.required_channel_username,
                bot_username=me.username or "",
                admin_chat_ids=config.admin_chat_ids,
            ).run()
        )

    # «ГООООЛ!» channel posts were tried 2026-10-07 and the owner didn't want them
    # (bot/core/goal_alerts.py kept around unregistered rather than deleted, in case
    # that changes later).

    try:
        await bot.set_my_commands([BotCommand(command="start", description="Запуск бота / показать меню")])
    except TelegramNetworkError:
        logger.warning("set_my_commands failed on startup -- non-critical, continuing without it")

    if config.webapp_url:
        # The reply-keyboard "web_app" button (see commands.py's _main_menu_keyboard)
        # sends empty initData on at least Telegram Desktop -- confirmed live, the Mini
        # App loaded but every API call failed with "Missing Telegram init data" even
        # though the button worked and opened it. The chat menu button (next to the
        # message input) is Telegram's other, more thoroughly-supported Mini App launch
        # surface and doesn't have this problem -- set both so every client has one that
        # actually works, rather than relying on the reply-keyboard button alone.
        try:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="📡 Матч Радар",
                    # ?v= changes on every restart: Telegram clients cache the Mini App page
                    # by URL, so a new deploy would otherwise keep showing the old version.
                    web_app=WebAppInfo(url=f"{config.webapp_url}/?v={int(time.time())}"),
                )
            )
        except TelegramNetworkError:
            logger.warning("set_chat_menu_button failed on startup -- non-critical, continuing without it")

    try:
        await dp.start_polling(bot)
    finally:
        if monitor_task is not None:
            monitor_task.cancel()
        if webapp_task is not None:
            webapp_task.cancel()
        if news_task is not None:
            news_task.cancel()
        if settle_task is not None:
            settle_task.cancel()
        if picks_task is not None:
            picks_task.cancel()
        for source in sources:
            await source.close()
        await surebet_finder.close()
        if crypto_pay_client is not None:
            await crypto_pay_client.close()
        if yookassa_client is not None:
            await yookassa_client.close()
        repo.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
