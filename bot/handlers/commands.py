"""The whole bot UI lives in a single message per chat that gets edited in place
(`_render`) rather than a growing feed of separate messages. /start is the only command
that (re)creates that message; every button press after that edits it, and free-text
answers (bankroll/threshold amounts) get deleted the instant they're read so the chat
stays down to one live message.

Two intentional exceptions: a one-time welcome note for new users (see `is_new_user`
below), and the small permanent line every /start sends to (re)attach the persistent
bottom reply keyboard -- a `ReplyKeyboardMarkup` can't share a message with the
dashboard's inline keyboard, has to be re-sent (not just once ever) so anyone whose
client cached an older button layout picks up the current one, and is never deleted:
confirmed live that deleting that carrier message -- immediately or after a delay --
makes the keyboard itself disappear on at least one client.

Free-text answers include bankroll/threshold amounts and the "🧮 Калькулятор" input
(bankroll + two odds, space-separated in one message)."""
from __future__ import annotations

import asyncio
import html
import re
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable
from pathlib import Path

from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    ReplyKeyboardRemove,
    WebAppInfo,
    MenuButtonWebApp,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    KeyboardButton,
    LabeledPrice,
    LinkPreviewOptions,
    Message,
    PreCheckoutQuery,
    ReplyKeyboardMarkup,
    TelegramObject,
)

from bot.core import billing
from bot.core.flags import with_flag
from bot.core.emoji import button_texts, icon_button, icon_reply_button, vi
from bot.core.payments import credit_yookassa_sbp, poll_yookassa_sbp
from bot.core.arbitrage import OutcomeOdds, calc_arbitrage, calc_stakes
from bot.core.subscription import CHECK_CHANNEL_SUB_CALLBACK, gate_view, is_subscribed
from bot.core.monitor import (
    BOOKMAKER_URLS,
    GAME_EMOJI,
    game_icon,
    format_amount,
    format_match_start,
    format_odds_lines,
    format_stakes_lines,
    user_allows_arb,
    within_time_horizon,
)
from bot.core.state import LatestState
from bot.db.repository import Repository, UserSettings
from bot.handlers.states import Settings
from bot.providers.cryptobot import CryptoPayClient, CryptoPayError
from bot.providers import prodamus
from bot.providers.yookassa_api import YooKassaClient, YooKassaError
from bot.providers.yookassa_api import is_paid as yookassa_is_paid

router = Router()
logger = logging.getLogger(__name__)

MOSCOW_TZ = timezone(timedelta(hours=3))
_ASSETS = Path(__file__).resolve().parent.parent / "assets"
BANNER_PATH = _ASSETS / "banner.png"
RADAR_PATH = _ASSETS / "radar_avatar.png"
BANNER_REFERRAL_PATH = _ASSETS / "banner_referral.png"
BANNER_STATUS_ACTIVE_PATH = _ASSETS / "banner_status_active.png"
BANNER_STATUS_PAUSED_PATH = _ASSETS / "banner_status_paused.png"
BANNER_SEARCH_PATH = _ASSETS / "banner_search.png"
BANNER_SUBSCRIPTION_PATH = _ASSETS / "banner_subscription.png"
BANNER_THRESHOLD_PATH = _ASSETS / "banner_threshold.png"
BANNER_HELP_PATH = _ASSETS / "banner_help.png"
BANNER_STATS_PATH = _ASSETS / "banner_stats.png"
BANNER_BOOKMAKERS_PATH = _ASSETS / "banner_bookmakers.png"
BANNER_SETTINGS_PATH = _ASSETS / "banner_settings.png"

GAME_LABELS = {
    "cs2": "CS2",
    "dota2": "Dota 2",
    "lol": "LoL",
    "valorant": "Valorant",
    "tennis": "Теннис",
    "basketball": "Баскетбол",
    "football": "Футбол (тотал голов)",
    "hockey": "Хоккей (тотал шайб)",
    "boxing": "Бокс (тотал раундов)",
    "mma": "MMA (тотал раундов)",
    "volleyball": "Волейбол",
}

# The main section since 2026-10-02 (bot/handlers/analysis.py) -- first bottom button.
AI_BUTTON_TEXT = {"ru": "🧠 ИИ-анализ", "en": "🧠 AI analysis", "tg": "🧠 Таҳлили ИИ"}
SEARCH_BUTTON_TEXT_RU = "🔍 Поиск вилок"
SEARCH_BUTTON_TEXT_TG = "🔍 Ҷустуҷӯи вилкаҳо"
SEARCH_BUTTON_TEXT_EN = "🔍 Find arbs"
PROFILE_BUTTON_TEXT_RU = "👤 Мой профиль"
PROFILE_BUTTON_TEXT_TG = "👤 Профили ман"
PROFILE_BUTTON_TEXT_EN = "👤 My profile"
HELP_BUTTON_TEXT = "ℹ️ Помощь"
# Opens the language-selection inline menu (see _language_menu_view) rather than
# switching directly -- carries every language name so it needs no language argument
# like the other bottom-row buttons.
LANG_BUTTON_TEXT = "🌐 Язык / Забон / Language"

# One of these is user.language; anything else is treated as "ru" (see _lang).
LANGUAGE_CHOICES = {"ru": "🇷🇺 Русский", "en": "🇬🇧 English", "tg": "🇹🇯 Тоҷикӣ"}
LANG_SELECT_CALLBACK_PREFIX = "lang:set:"

_SEARCH_BUTTON_TEXT = {"ru": SEARCH_BUTTON_TEXT_RU, "en": SEARCH_BUTTON_TEXT_EN, "tg": SEARCH_BUTTON_TEXT_TG}
_PROFILE_BUTTON_TEXT = {"ru": PROFILE_BUTTON_TEXT_RU, "en": PROFILE_BUTTON_TEXT_EN, "tg": PROFILE_BUTTON_TEXT_TG}
_BUTTONS_BELOW_TEXT = {
    "ru": "👇 Кнопки снизу — быстрый доступ к разделам.",
    "en": "👇 Buttons below — quick access to the sections.",
    "tg": "👇 Тугмаҳои поён — дастрасии зуд ба бахшҳо.",
}


def _lang(language: str) -> str:
    return language if language in LANGUAGE_CHOICES else "ru"


def _search_button_text(language: str) -> str:
    return _SEARCH_BUTTON_TEXT[_lang(language)]


def _profile_button_text(language: str) -> str:
    return _PROFILE_BUTTON_TEXT[_lang(language)]


def _buttons_below_text(language: str) -> str:
    return _BUTTONS_BELOW_TEXT[_lang(language)]


def _language_menu_view(current_language: str = "ru") -> tuple[str, InlineKeyboardMarkup]:
    # Plain buttons, no "current" checkmark -- this message is deleted the moment a
    # choice is tapped (see on_select_language), so a marker would only ever flash.
    text = "🌐 Выберите язык / Забонро интихоб кунед / Choose your language"
    rows = [
        [InlineKeyboardButton(text=label, callback_data=f"{LANG_SELECT_CALLBACK_PREFIX}{code}")]
        for code, label in LANGUAGE_CHOICES.items()
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


# The dashboard message itself carries no inline keyboard (see _dashboard_view) -- this
# compact row is the only bottom-of-chat surface. What to search for (bankroll,
# threshold, games, time horizon) lives one level down inside "🔍 Поиск вилок" itself
# (see _search_view), right next to the results it controls; account-level things
# (pause, subscription, help) live inside "👤 Мой профиль" (see _profile_view). The
# language row opens a selection menu that switches user.language (persisted, see
# repo.set_language) and re-sends this same keyboard with the new labels -- see
# on_open_language_menu / on_select_language.
def _main_menu_keyboard(language: str = "ru") -> ReplyKeyboardMarkup:
    """Just the two top-level sections. Language is changed from inside «Мой профиль»
    (NAV_LANGUAGE) now, not a third bottom-bar button."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [icon_reply_button(AI_BUTTON_TEXT.get(language, AI_BUTTON_TEXT["ru"]))],
            [icon_reply_button(_profile_button_text(language))],  # vilki removed (owner 2026-10-19)
        ],
        resize_keyboard=True,
        is_persistent=True,
    )

TIME_HORIZONS = {1: "До 24 часов", 2: "Более 24 часов"}

NAV_DASHBOARD = "nav:dashboard"
NAV_PROFILE = "nav:profile"
NAV_SEARCH = "nav:search"
NAV_CANCEL = "nav:cancel"
NAV_BANKROLL = "nav:bankroll"
NAV_THRESHOLD = "nav:threshold"
NAV_HORIZON = "nav:horizon"
NAV_CALCULATOR = "nav:calculator"
NAV_SETTINGS = "nav:settings"
NAV_SUPPORT = "nav:support"
NAV_TOGGLE_ACTIVE = "nav:toggle_active"
NAV_ENABLE_VILKI = "nav:enable_vilki"
NAV_TOGGLE_MUTED = "nav:toggle_muted"
NAV_SUBSCRIPTION = "nav:subscription"
NAV_HELP = "nav:help"
NAV_REFERRAL = "nav:referral"
NAV_LANGUAGE = "nav:language"
# Both defined in bot/core/subscription.py -- the callback data and the (text, keyboard)
# gate screen are shared with the periodic re-check in core/monitor.py, which can't
# import from here (would be circular: this module already imports from monitor.py).
NAV_CHECK_CHANNEL_SUB = CHECK_CHANNEL_SUB_CALLBACK
_subscription_gate_view = gate_view

View = tuple[str, InlineKeyboardMarkup | None]


def _btn(text: str, data: str) -> InlineKeyboardButton:
    return icon_button(text, callback_data=data)


class SubscriptionGateMiddleware(BaseMiddleware):
    """Blocks every message/callback except /start and the check-subscription callback
    itself when the user isn't currently a member of the required channel. /start is
    deliberately let through untouched -- it handles its own gating inline (see
    cmd_start) so a brand-new user's referral/acquisition-source deep-link payload still
    gets captured on their very first /start even if they haven't subscribed yet;
    blocking it here first would lose that payload entirely."""

    def __init__(
        self, admin_chat_ids: frozenset[int], required_channel_id: int, required_channel_username: str
    ) -> None:
        self._admin_chat_ids = admin_chat_ids
        self._required_channel_id = required_channel_id
        self._required_channel_username = required_channel_username

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message):
            if event.text and event.text.startswith("/start"):
                return await handler(event, data)
            chat_id = event.chat.id
        elif isinstance(event, CallbackQuery):
            # Let the check-subscription button and the language flow through untouched:
            # picking a UI language must come BEFORE the gate (a brand-new user chooses
            # a language first, then is asked to subscribe -- see cmd_start / _send_start_ui).
            if event.data == NAV_CHECK_CHANNEL_SUB or (event.data or "").startswith(
                (LANG_SELECT_CALLBACK_PREFIX, NAV_LANGUAGE)
            ):
                return await handler(event, data)
            chat_id = event.message.chat.id if event.message else event.from_user.id
        else:
            return await handler(event, data)

        if chat_id in self._admin_chat_ids:
            return await handler(event, data)

        bot: Bot = data["bot"]
        if await is_subscribed(bot, self._required_channel_id, chat_id):
            return await handler(event, data)

        text, keyboard = _subscription_gate_view(self._required_channel_username)
        if isinstance(event, CallbackQuery):
            await event.answer("Сначала подпишитесь на канал", show_alert=True)
            if event.message:
                await event.message.answer(text, reply_markup=keyboard, parse_mode="HTML")
        else:
            await event.answer(text, reply_markup=keyboard, parse_mode="HTML")
        return None


def _dashboard_view(
    user: UserSettings, admin_chat_ids: frozenset[int] = frozenset(), daily_vilki_remaining: int | None = None
) -> View:
    now = datetime.now(timezone.utc)
    lang = user.language
    profile_btn = _profile_button_text(lang)
    if not billing.has_access(user, now, admin_chat_ids):
        # No longer a hard lock -- a lapsed trial/subscription still gets
        # billing.FREE_DAILY_VILKI_LIMIT distinct vilki/day for free (see
        # bot/core/monitor.py's _notify_group and _search_view). `daily_vilki_remaining`
        # is None only when a caller genuinely couldn't compute it (defensive fallback);
        # every real call site passes it through from the repo.
        remaining = daily_vilki_remaining if daily_vilki_remaining is not None else billing.FREE_DAILY_VILKI_LIMIT
        if lang == "tg":
            text = (
                f"{vi('fire')} <b>БОТИ АРБИТРАЖӢ</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n\n"
                f"{vi('hourglass')} Давраи озмоишӣ ба охир расид.\n"
                f"Ба таври ройгон боқӣ мондааст: <b>{remaining}/{billing.FREE_DAILY_VILKI_LIMIT}</b> "
                "вилка барои имрӯз.\n"
                "Барои вилкаҳои беохир обуна харед "
                f"(тугмаи «{profile_btn}» дар поён → «💳 Обуна»)."
            )
        elif lang == "en":
            text = (
                f"{vi('fire')} <b>ARBITRAGE BOT</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n\n"
                f"{vi('hourglass')} Your trial period is over.\n"
                f"Free vilki left today: <b>{remaining}/{billing.FREE_DAILY_VILKI_LIMIT}</b>.\n"
                "Subscribe for unlimited vilki "
                f"(the «{profile_btn}» button below → «💳 Subscription»)."
            )
        else:
            text = (
                f"{vi('fire')} <b>АРБИТРАЖНЫЙ БОТ</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n\n"
                f"{vi('hourglass')} Пробный период закончился.\n"
                f"Бесплатно осталось сегодня: <b>{remaining}/{billing.FREE_DAILY_VILKI_LIMIT}</b> вилок.\n"
                "Оформите подписку, чтобы получать вилки без ограничений "
                f"(кнопка «{profile_btn}» снизу → «💳 Подписка»)."
            )
        return text, None

    if lang == "en":
        status = "🟢 Active" if user.is_active else f"{vi('pause')} Paused"
        if billing.is_admin(user, admin_chat_ids):
            access_line = f"{vi('crown')} Unlimited access"
        else:
            left = billing.days_left(user, now)
            access_line = (
                f"{vi('hourglass')} Trial period · {left} day(s) left"
                if billing.on_trial(user, now)
                else f"{vi('check_color')} Subscription active · {left} day(s) left"
            )
        text = (
            f"{vi('fire')} <b>ARBITRAGE BOT</b>\n\n"
            f"{status}  ·  {access_line}\n\n"
            f"Settings — «{profile_btn}» below\n"
            f"{vi('down_arrow')} Controls — the buttons below"
        )
        return text, None

    if lang == "tg":
        status = "🟢 Фаъол" if user.is_active else f"{vi('pause')} Дар таваққуф"
        if billing.is_admin(user, admin_chat_ids):
            access_line = f"{vi('crown')} Дастрасии беохир"
        else:
            left = billing.days_left(user, now)
            access_line = (
                f"{vi('hourglass')} Давраи озмоишӣ · {left} рӯз монд"
                if billing.on_trial(user, now)
                else f"{vi('check_color')} Обуна фаъол · {left} рӯз монд"
            )
        text = (
            f"{vi('fire')} <b>БОТИ АРБИТРАЖӢ</b>\n\n"
            f"{status}  ·  {access_line}\n\n"
            f"Танзимот — «{profile_btn}» дар поён\n"
            f"{vi('down_arrow')} Идоракунӣ — тугмаҳои поён"
        )
        return text, None

    status = f"{vi('green')} Активен" if user.is_active else f"{vi('pause')} На паузе"
    if billing.is_admin(user, admin_chat_ids):
        access_line = f"{vi('crown')} Безлимитный доступ"
    else:
        left = billing.days_left(user, now)
        access_line = (
            f"{vi('hourglass')} Пробный период · осталось {left} дн."
            if billing.on_trial(user, now)
            else f"{vi('check_color')} Подписка активна · осталось {left} дн."
        )

    text = (
        f"{vi('fire')} <b>АРБИТРАЖНЫЙ БОТ</b>\n\n"
        f"{status}  ·  {access_line}\n\n"
        f"Настройки — «{profile_btn}» снизу\n"
        f"{vi('down_arrow')} Управление — кнопками снизу"
    )
    return text, None


def _back_keyboard(extra: list[InlineKeyboardButton] | None = None, target: str = NAV_PROFILE) -> InlineKeyboardMarkup:
    rows = [extra] if extra else []
    rows.append([_btn("◀️ Назад", target)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _profile_view(user: UserSettings, admin_chat_ids: frozenset[int] = frozenset()) -> View:
    now = datetime.now(timezone.utc)
    status = f"{vi('green')} Активен" if user.is_active else f"{vi('pause')} На паузе"
    if user.is_active and user.muted:
        status += f" ({vi('mute')} без звука)"
    pause_label = "⏸️ Поставить на паузу" if user.is_active else "▶️ Возобновить"
    mute_label = "🔔 Включить звук" if user.muted else "🔕 Тихий режим"
    if billing.is_admin(user, admin_chat_ids):
        access_line = f"{vi('crown')} Безлимитный доступ (админ)"
    else:
        left = billing.days_left(user, now)
        access_line = (
            f"{vi('hourglass')} Пробный период · осталось {left} дн."
            if billing.on_trial(user, now)
            else f"{vi('check_color')} Подписка активна · осталось {left} дн."
            if left > 0
            else "Доступ истёк"
        )

    text = f"{vi('case')} <b>МОЙ ПРОФИЛЬ</b>\n━━━━━━━━━━━━━━━━━━━━\n\nСтатус: {status}\n{access_line}"
    rows = [
        [_btn(pause_label, NAV_TOGGLE_ACTIVE), _btn(mute_label, NAV_TOGGLE_MUTED)],
        [_btn("💳 Подписка", NAV_SUBSCRIPTION)],
        [_btn("🤝 Партнёрская программа", NAV_REFERRAL)],
        [_btn("🌐 Язык / Language", NAV_LANGUAGE)],
        [_btn("ℹ️ Помощь", NAV_HELP)],
    ]
    if billing.is_admin(user, admin_chat_ids):
        rows.append([_btn("🛠 Админ-панель", NAV_ADMIN)])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


NAV_STATS = "nav:stats"


def _stats_view(repo: Repository) -> View:
    s = repo.get_opportunity_stats()
    text = (
        f"{vi('chart')} <b>СТАТИСТИКА ВИЛОК</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
        "<b>Сегодня:</b>\n"
        f"{vi('search')} Найдено вилок: <b>{s['today_count']}</b>\n"
        f"{vi('up')} Средняя прибыль: <b>{s['today_avg_profit']:.2f}%</b>\n"
        f"{vi('top')} Лучшая прибыль: <b>{s['today_best_profit']:.2f}%</b>\n\n"
        "<b>За всё время:</b>\n"
        f"{vi('search')} Найдено вилок: <b>{s['alltime_count']}</b>\n"
        f"{vi('up')} Средняя прибыль: <b>{s['alltime_avg_profit']:.2f}%</b>"
    )
    rows = [
        [_btn("🔄 Обновить", NAV_STATS)],
        [_btn("◀️ Назад", NAV_PROFILE)],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


NAV_ADMIN = "nav:admin"

_PAYMENT_PROVIDER_LABELS = {"stars": "⭐ Stars", "yookassa": "💳 Карта", "cryptobot": "💎 Крипто"}


def _admin_view(repo: Repository, admin_chat_ids: frozenset[int]) -> View:
    now = datetime.now(timezone.utc)
    users = repo.get_all_users()
    stats = billing.user_stats(users, now, admin_chat_ids)

    lines = [
        f"{vi('wrench')} <b>АДМИН-ПАНЕЛЬ</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        "",
        "<b>Пользователи:</b>",
        f"👥 Всего: <b>{stats['total']}</b> (админов: {stats['admin_count']})",
        f"{vi('hourglass')} На триале: <b>{stats['on_trial']}</b>",
        f"{vi('check_color')} С подпиской: <b>{stats['paying']}</b>",
        f"{vi('cross')} Доступ истёк: <b>{stats['expired']}</b>",
        f"{vi('pause')} На паузе: <b>{stats['paused']}</b>",
        f"{vi('link')} Пришли по рефералке: <b>{stats['referred']}</b>",
        "",
    ]

    payments = repo.get_payments_summary()
    lines.append("<b>Доход (по всем платежам):</b>")
    if not payments:
        lines.append("Пока нет оплат.")
    else:
        total_rub = 0.0
        for p in payments:
            label = _PAYMENT_PROVIDER_LABELS.get(p["provider"], p["provider"])
            lines.append(f"{label}: <b>{p['total']:.2f} {p['currency']}</b> ({p['count']} шт.)")
            total_rub += billing.to_rub_equivalent(p["total"], p["currency"])
        lines.append(f"{vi('money_bag')} Итого (≈₽): <b>{total_rub:.2f}₽</b>")
    lines.append("")

    recent = repo.get_recent_users(limit=8)
    lines.append("<b>Последние регистрации:</b>")
    for u in recent:
        joined = datetime.fromisoformat(u.trial_started_at).astimezone(MOSCOW_TZ).strftime("%d.%m %H:%M")
        if billing.is_admin(u, admin_chat_ids):
            status = "админ"
        elif not billing.has_access(u, now):
            status = "истёк"
        elif billing.on_trial(u, now):
            status = "триал"
        else:
            status = "подписка"
        lines.append(f"<code>{u.chat_id}</code> — {joined} — {status}")

    rows = [
        [_btn("🔄 Обновить", NAV_ADMIN)],
        [_btn("◀️ Назад", NAV_PROFILE)],
    ]
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


def _status_banner(user: UserSettings) -> Path:
    return BANNER_STATUS_ACTIVE_PATH if user.is_active else BANNER_STATUS_PAUSED_PATH


def _referral_view(user: UserSettings, repo: Repository, bot_username: str) -> View:
    referrals = repo.count_referrals(user.chat_id)
    link = f"https://t.me/{bot_username}?start={user.chat_id}" if bot_username else "—"
    text = (
        f"{vi('crown')} <b>ПАРТНЁРСКАЯ ПРОГРАММА</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
        f"{vi('party')} За каждого друга, который запустит бота по вашей ссылке, — "
        f"<b>+{billing.REFERRAL_BONUS_DAYS} дня бесплатного доступа</b>.\n\n"
        f"Плюс {billing.REFERRAL_COMMISSION_PCT:.0%} с каждой оплаты подписки друга — в виде "
        "скидки на свою следующую покупку (не вывод деньгами).\n\n"
        f"👥 Приглашено: <b>{referrals}</b>\n"
        f"{vi('money_bag')} Баланс скидки: <b>{user.referral_balance_rub:.2f}₽</b>\n\n"
        f"{vi('link')} Ваша ссылка:\n{link}"
    )
    rows = [
        [_btn("🔄 Обновить", NAV_REFERRAL)],
        [_btn("◀️ Назад", NAV_PROFILE)],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _help_view() -> View:
    text = (
        "ℹ️ <b>КАК ЭТО РАБОТАЕТ</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Сервис сравнивает коэффициенты российских лицензированных букмекеров "
        "(реестр ЕРАИ / ЦУПИС) и показывает расхождения в котировках на "
        "двухисходные события — это <b>информационно-аналитический инструмент</b>, "
        "а не гарантия выигрыша.\n\n"
        "<b>Пример расчёта:</b> БК1 — 2.10 на победу команды А, БК2 — 2.05 на "
        "победу команды Б. Бот рассчитывает, как распределился бы банкролл между "
        "исходами. Итог зависит от того, останутся ли коэффициенты прежними к "
        "моменту ставки, примет ли БК ставку и не изменит ли условия — реальный "
        "результат сервис не гарантирует.\n\n"
        "<b>Что отслеживается:</b>\n"
        "🎮 CS2, Dota 2, LoL, Valorant — победитель матча\n"
        "🎾 Теннис — победитель матча\n"
        "🏀 Баскетбол — победитель матча\n"
        "🏐 Волейбол — победитель матча\n"
        "⚽ Футбол, 🏒 Хоккей, 🥊 Бокс, 🥋 MMA — тотал (голов/шайб/раундов, "
        "Больше/Меньше), а не победитель: в этих видах возможна ничья, а "
        "тотал — это всегда ровно два исхода\n\n"
        "<b>Источники:</b> котировки российских лицензированных БК — Fonbet, PARI, "
        "Winline, Marathon, Zenit, Бетсити, Olimpbet, Melbet, Baltbet "
        "(через их открытые данные). Чем больше источников, тем больше шанс "
        "увидеть расхождение. Отслеживаются все виды спорта сразу.\n\n"
        "<b>Настройки внутри «🔍 Поиск вилок»:</b>\n"
        f"{vi('money_bag')} Банкролл — сумма, под которую бот рассчитывает точные ставки "
        "на каждый исход\n"
        f"{vi('chart')} Порог прибыли — минимальный % прибыли, при котором придёт "
        "уведомление\n"
        f"{vi('calendar')} Период — показывать вилки только на матчи, которые начнутся в течение "
        "24 часов или позже\n\n"
        "<b>Внутри «👤 Мой профиль»:</b> пауза или тихий режим (без звука) для уведомлений, подписка и "
        f"партнёрская программа ({billing.REFERRAL_COMMISSION_PCT:.0%} с оплат "
        "приглашённых — в виде скидки на свою подписку).\n\n"
        "Уведомления приходят автоматически, как только находится "
        "вилка. Кнопка «🔍 Поиск вилок» мгновенно "
        "показывает последний найденный результат без нового опроса "
        "источников.\n\n"
        f"Первые {billing.NEW_TRIAL_DAYS} дн. бесплатно (пробный MAX — 5 разборов в день), с подпиской — 10 в день. Дальше — "
        "платная подписка, раздел «👤 Мой профиль» → «💳 Подписка».\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"{vi('warn_color')} <b>18+.</b> Сервис не организует и не проводит азартные игры, не "
        "принимает ставки и не является букмекером. Это платный информационно-"
        "аналитический инструмент сравнения коэффициентов. Он не гарантирует доход "
        "и не является призывом к участию в азартных играх. Ставки вы делаете "
        "самостоятельно у лицензированных букмекеров и несёте все связанные риски. "
        "Использование сервиса означает согласие с офертой и политикой обработки "
        "персональных данных."
    )
    return text, _back_keyboard([_btn("✉️ Написать менеджеру", NAV_SUPPORT)], target=NAV_DASHBOARD)


def _support_prompt_view(error: str | None = None) -> View:
    text = (
        f"{vi('mail')} <b>НАПИСАТЬ МЕНЕДЖЕРУ</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
        "Опишите вопрос одним сообщением — менеджер ответит прямо в этом чате.\n\n"
        "Обычно отвечаем в течение часа."
    )
    if error:
        text = f"{vi('warn_color')} {error}\n\n{text}"
    return text, _back_keyboard([_btn("❌ Отмена", NAV_CANCEL)], target=NAV_HELP)


def _horizon_view(user: UserSettings) -> View:
    selected = set(user.time_horizons)
    rows = []
    for days, label in TIME_HORIZONS.items():
        mark = "✅" if days in selected else "⬜"
        rows.append([_btn(f"{mark} {label}", f"horizon:{days}")])
    rows.append([_btn("◀️ Назад", NAV_SETTINGS)])
    text = (
        f"{vi('calendar')} <b>ПЕРИОД ПОИСКА</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
        "Когда начинается матч. Можно отметить оба, чтобы видеть всё:"
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


NAV_BOOKMAKERS = "nav:bookmakers"
NAV_NOOP = "nav:noop"
# Hidden from the "Мои букмекеры" picker: no working source right now (both sit behind
# anti-bot walls -- Leon's JS challenge, Лига Ставок's QRATOR 401 -- checked 2026-09-26),
# so offering them as a filter would only promise vilki that can never arrive.
_UNAVAILABLE_BOOKMAKERS = frozenset({"leon", "ligastavok"})
_ALL_BOOKMAKER_KEYS = sorted(k for k in BOOKMAKER_URLS if k not in _UNAVAILABLE_BOOKMAKERS)

# Grouped for the toggle screen only (BOOKMAKER_URLS/user_allows_arb stay flat) -- direct
# sources are scraped/reached by this codebase's own provider modules, the rest only ever
# show up via the SureBet aggregator (see bot/providers/surebet.py). Purely cosmetic
# section headers; any key not listed here (there shouldn't be any) falls back into
# "Другие" so a newly added bookmaker never silently disappears from the screen.
_DIRECT_BOOKMAKERS = {"fonbet", "pari", "marathon", "baltbet", "zenit", "melbet", "leon", "olimpbet", "betcity", "winline"}
_AGGREGATOR_BOOKMAKERS = {"betboom", "ligastavok", "bet365", "1xbet", "pinnacle"}


def _selected_bookmakers(user: UserSettings) -> set[str]:
    """Empty allowed_bookmakers means "no restriction" (see user_allows_arb) -- resolve
    that to the full set here so the toggle screen always shows concrete checkmarks."""
    return set(user.allowed_bookmakers) if user.allowed_bookmakers else set(_ALL_BOOKMAKER_KEYS)


def _bookmaker_rows(keys: list[str], selected: set[str]) -> list[list[InlineKeyboardButton]]:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for key in keys:
        mark = "✅" if key in selected else "⬜"
        row.append(_btn(f"{mark} {key.upper()}", f"bk:{key}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return rows


def _bookmakers_view(user: UserSettings) -> View:
    selected = _selected_bookmakers(user)
    direct = sorted(k for k in _ALL_BOOKMAKER_KEYS if k in _DIRECT_BOOKMAKERS)
    aggregator = sorted(k for k in _ALL_BOOKMAKER_KEYS if k in _AGGREGATOR_BOOKMAKERS)
    other = sorted(k for k in _ALL_BOOKMAKER_KEYS if k not in _DIRECT_BOOKMAKERS and k not in _AGGREGATOR_BOOKMAKERS)

    rows: list[list[InlineKeyboardButton]] = []
    if direct:
        rows.append([_btn("— Прямые источники —", NAV_NOOP)])
        rows.extend(_bookmaker_rows(direct, selected))
    if aggregator:
        rows.extend(_bookmaker_rows(aggregator, selected))
    if other:
        rows.append([_btn("— Другие —", NAV_NOOP)])
        rows.extend(_bookmaker_rows(other, selected))
    rows.append([_btn("◀️ Назад", NAV_SETTINGS)])
    text = (
        f"{vi('bank_building')} <b>МОИ БУКМЕКЕРЫ</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
        "Вилки с отключёнными букмекерами не показываются и не присылаются. "
        "Отметьте только те конторы, где у вас есть аккаунт."
    )
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


NAV_SUB_METHOD_PREFIX = "sub_method:"


def _subscription_status_line(user: UserSettings, admin_chat_ids: frozenset[int]) -> str:
    now = datetime.now(timezone.utc)
    if billing.is_admin(user, admin_chat_ids):
        return f"{vi('crown')} Безлимитный доступ (админ)"
    left = billing.days_left(user, now)
    return f"Осталось дней доступа: <b>{left}</b>" if left > 0 else "Доступ истёк"


def _subscription_view(
    user: UserSettings,
    yookassa_enabled: bool,
    crypto_enabled: bool = False,
    admin_chat_ids: frozenset[int] = frozenset(),
    sbp_enabled: bool = False,
    yk_sbp_enabled: bool = False,
) -> View:
    """Top level: pick a payment method first (each has its own submenu of the 3 plans --
    see _subscription_method_view) rather than one screen listing every plan x every
    method at once, which got cramped once crypto joined Stars/card."""
    status = _subscription_status_line(user, admin_chat_ids)
    methods = [f"{vi('telegram')} Telegram Stars"]
    if yk_sbp_enabled or sbp_enabled:
        methods.append(f"{vi('sbp')} СБП — в приложении вашего банка")
    if yookassa_enabled:
        methods.append(f"{vi('mir')}{vi('visa')}{vi('mastercard')} Банковская карта")
    if crypto_enabled:
        methods.append(f"{vi('usdt')} Криптовалюта (USDT)")
    text = (
        f"{vi('cart')} <b>ПОДПИСКА</b>\n━━━━━━━━━━━━━━━━━━━━\n\n{status}\n\n"
        + "\n".join(methods)
        + "\n\nВыберите способ оплаты:"
    )
    rows = [[_btn("⭐ Telegram Stars", f"{NAV_SUB_METHOD_PREFIX}stars")]]
    if yk_sbp_enabled:
        rows.append([_btn("⚡ СБП", f"{NAV_SUB_METHOD_PREFIX}yksbp")])
    if sbp_enabled:
        rows.append([_btn("💳 СБП", f"{NAV_SUB_METHOD_PREFIX}sbp")])
    if yookassa_enabled:
        rows.append([_btn("💳 Банковская карта", f"{NAV_SUB_METHOD_PREFIX}rub")])
    if crypto_enabled:
        rows.append([_btn("💎 Криптовалюта (USDT)", f"{NAV_SUB_METHOD_PREFIX}crypto")])
    rows.append([_btn("◀️ Назад", NAV_PROFILE)])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


# Brand logo (custom emoji) shown before the method name in the plan-picker header;
# replaces the plain emoji at the start of the matching _METHOD_LABELS entry.
_METHOD_ICONS = {
    "stars": vi("telegram"),
    "rub": vi("mir") + vi("visa") + vi("mastercard"),
    "crypto": vi("usdt"),
    "sbp": vi("sbp"),
    "yksbp": vi("sbp"),
}

_METHOD_LABELS = {
    "stars": "⭐ TELEGRAM STARS",
    "rub": "💳 БАНКОВСКАЯ КАРТА",
    "crypto": "💎 КРИПТОВАЛЮТА (USDT)",
    "sbp": "💳 СБП",
    "yksbp": "⚡ СБП",
}


# Third-party bot that sells Telegram Stars (usually below the in-app price). Linked
# from the Stars payment screen so a user short on Stars can top up without leaving
# Telegram, then come back and pay.
STARS_SHOP_BOT_URL = "https://t.me/starslly_bot"


def _subscription_method_view(user: UserSettings, method: str, admin_chat_ids: frozenset[int]) -> View:
    status = _subscription_status_line(user, admin_chat_ids)
    label = _METHOD_LABELS.get(method, method.upper())
    icon = _METHOD_ICONS.get(method)
    if icon:
        label = icon + " " + label.split(" ", 1)[-1]
    text = f"{label}\n━━━━━━━━━━━━━━━━━━━━\n\n{status}\n\nВыберите тариф:"
    if method == "stars":
        text += (
            f"\n\n{vi('bulb')} Не хватает звёзд? Купить их можно прямо в Telegram через "
            f'<a href="{STARS_SHOP_BOT_URL}">@starslly_bot</a> (часто дешевле, чем в приложении), '
            "потом вернитесь сюда и оплатите."
        )
    plans = list(billing.PLANS)
    rows = []
    for plan in plans:
        if method == "stars":
            price = f"{plan.price_stars} ⭐"
        elif method in ("rub", "sbp", "yksbp"):
            price = f"{plan.price_rub}₽"
        else:
            price = f"{plan.price_usdt:g} USDT"
        rows.append([_btn(f"{plan.label} — {price}", f"sub:{plan.id}:{method}")])
    if method == "stars":
        rows.append([icon_button("⭐ Купить звёзды (@starslly_bot)", url=STARS_SHOP_BOT_URL)])
    rows.append([_btn("◀️ Назад", NAV_SUBSCRIPTION)])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def _input_prompt_view(label: str, example: str, error: str | None = None) -> View:
    text = f"{label}\nНапример: {example}"
    if error:
        text = f"{vi('warn_color')} {error}\n\n{text}"
    return text, _back_keyboard([_btn("❌ Отмена", NAV_CANCEL)], target=NAV_SEARCH)


BANKROLL_PRESETS = [500, 1000, 5000, 10000]
NAV_BANKROLL_PRESET_PREFIX = "bankroll_preset:"


def _bankroll_prompt_view(error: str | None = None) -> View:
    text, _keyboard = _input_prompt_view(f"{vi('money_bag')} Введите новый банкролл числом:", "100", error=error)
    preset_row = [_btn(str(p), f"{NAV_BANKROLL_PRESET_PREFIX}{p}") for p in BANKROLL_PRESETS]
    keyboard = InlineKeyboardMarkup(inline_keyboard=[preset_row, [_btn("❌ Отмена", NAV_CANCEL)]])
    return text, keyboard


_CALCULATOR_HEADER = f"{vi('calc')} <b>КАЛЬКУЛЯТОР ВИЛКИ</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"


def _calculator_step_view(label: str, example: str, step: str, total_steps: int = 3, error: str | None = None) -> View:
    """Step N/3 of the calculator's bankroll -> odds A -> odds B flow -- one number per
    message rather than the old single "1000 2.10 2.05" line, so there's nothing to
    mis-order and each answer validates (and can be corrected) on its own."""
    text = f"{_CALCULATOR_HEADER}Шаг {step}/{total_steps}\n{label}\nНапример: {example}"
    if error:
        text = f"{vi('warn_color')} {error}\n\n{text}"
    return text, _back_keyboard([_btn("❌ Отмена", NAV_CANCEL)], target=NAV_SEARCH)


def _calculator_bankroll_prompt(error: str | None = None) -> View:
    return _calculator_step_view(f"{vi('money_bag')} Введите банкролл (сумму на вилку):", "1000", step="1", error=error)


def _calculator_odds_a_prompt(error: str | None = None) -> View:
    return _calculator_step_view(f"{vi('up')} Введите коэффициент на первый исход:", "2.10", step="2", error=error)


def _calculator_odds_b_prompt(error: str | None = None) -> View:
    return _calculator_step_view(f"{vi('down')} Введите коэффициент на второй исход:", "2.05", step="3", error=error)


def _calculator_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [_btn("🧮 Ещё раз", NAV_CALCULATOR)],
            [_btn("◀️ Назад", NAV_SEARCH)],
        ]
    )


def _calculator_result_view(bankroll: float, odds_a: float, odds_b: float) -> View:
    outcome_a, outcome_b = "Исход 1", "Исход 2"
    odds_by_outcome = {
        outcome_a: [OutcomeOdds(outcome_a, "", odds_a)],
        outcome_b: [OutcomeOdds(outcome_b, "", odds_b)],
    }
    arb = calc_arbitrage(odds_by_outcome)
    stakes = calc_stakes(bankroll, arb.best_odds)

    odds_lines = [f"{vi('up')} <b>{outcome_a}</b>: {odds_a}", f"{vi('down')} <b>{outcome_b}</b>: {odds_b}"]

    lines = [
        _CALCULATOR_HEADER.rstrip(),
        "",
        f"{vi('money_bag')} Банкролл: <b>{format_amount(bankroll)}</b>",
        "<blockquote>" + "\n".join(odds_lines) + "</blockquote>",
    ]
    if arb.is_arbitrage:
        profit_amount = bankroll * arb.profit_pct / 100
        lines.append(f"{vi('top')} Расчётная разница: <b>{arb.profit_pct:.2f}%</b>")
        lines.append(f"{vi('coin')} Гарантированный выигрыш: <b>{format_amount(profit_amount)}</b>")
        lines.append("")
        lines.append(f"{vi('exchange')} <b>Ставки:</b>")
        stake_lines = [
            f"▫️ На {outcome_a}: <b>{format_amount(stakes[outcome_a])}</b>",
            f"▫️ На {outcome_b}: <b>{format_amount(stakes[outcome_b])}</b>",
        ]
        lines.append("<blockquote>" + "\n".join(stake_lines) + "</blockquote>")
    else:
        lines.append("")
        lines.append(f"{vi('warn_color')} Это не вилка — при таких коэффициентах убыток <b>{-arb.profit_pct:.2f}%</b>")

    return "\n".join(lines), _calculator_keyboard()


def _search_keyboard(notifications_on: bool = True) -> InlineKeyboardMarkup:
    enable_row = [] if notifications_on else [[_btn(f"🚀 Запустить поиск вилок ({billing.VILKI_RUN_DAYS} дня)", NAV_ENABLE_VILKI)]]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            *enable_row,
            [_btn("🔄 Обновить", NAV_SEARCH)],
            [_btn("⚙️ Настройки поиска", NAV_SETTINGS), _btn("🧮 Калькулятор", NAV_CALCULATOR)],
            [_btn("◀️ Назад", NAV_DASHBOARD)],
        ]
    )


def _settings_view() -> View:
    text = f"{vi('gear')} <b>НАСТРОЙКИ ПОИСКА</b>\n━━━━━━━━━━━━━━━━━━━━\n\nЧто и как показывать в «🔍 Поиск вилок»."
    rows = [
        [_btn("💰 Банкролл", NAV_BANKROLL), _btn("📊 Порог прибыли", NAV_THRESHOLD)],
        [_btn("📅 Период", NAV_HORIZON), _btn("🏦 Мои букмекеры", NAV_BOOKMAKERS)],
        [_btn("◀️ Назад", NAV_SEARCH)],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


# Telegram caps plain-text messages at 4096 chars; leaving headroom below that (rather
# than hitting the limit exactly) avoids a hard-to-predict off-by-a-few-entities failure.
# Confirmed live: with enough simultaneous matches (each now several lines with the
# blockquote/profit-amount additions), the unbounded listing blew past this and every
# "Обновить" press failed with "message is too long", silently breaking the screen.
_SEARCH_TEXT_BUDGET = 3500


def _visible_len(text: str) -> int:
    """Length Telegram counts against its message/caption limits -- after entity
    parsing, so HTML tags (<b>, <blockquote>, <tg-emoji ...>) don't count. Measuring
    the raw markup instead made custom-emoji-heavy screens drop vilki / fall back from
    photo to text for no reason."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)))


def _next_update_note(latest_state: LatestState, poll_interval_seconds: int) -> str:
    """A rough estimate, not a promise -- a cycle that triggers the high-profit recheck
    (see monitor.py) or hits a slow source can run well past poll_interval_seconds, so this
    is phrased as "~" and never shown as counting down to zero, just "скоро" once due."""
    elapsed = time.time() - latest_state.updated_at
    remaining = poll_interval_seconds - elapsed
    return f"~{max(1, round(remaining))} сек" if remaining > 3 else "скоро"


def _search_view(
    user: UserSettings,
    latest_state: LatestState,
    poll_interval_seconds: int = 20,
    repo: Repository | None = None,
    admin_chat_ids: frozenset[int] = frozenset(),
) -> View:
    if latest_state.updated_at == 0:
        text = f"{vi('search')} <b>ПОИСК ВИЛОК</b>\n━━━━━━━━━━━━━━━━━━━━\n\n{vi('hourglass')} Ещё идёт первая проверка, попробуйте через полминуты."
        return text, _search_keyboard(user.is_active)

    checked_at = datetime.fromtimestamp(latest_state.updated_at, tz=MOSCOW_TZ).strftime("%H:%M:%S МСК")
    next_update = _next_update_note(latest_state, poll_interval_seconds)
    now = datetime.now(timezone.utc)
    matches = [
        m
        for m in latest_state.matches
        if m.arb.profit_pct >= user.min_profit_pct
        and within_time_horizon(m.start_time_utc, user.time_horizons, now)
        and user_allows_arb(user.allowed_bookmakers, m.arb.best_odds)
    ]
    matches.sort(key=lambda m: m.arb.profit_pct, reverse=True)

    # Free daily cap once trial/subscription has lapsed (billing.FREE_DAILY_VILKI_LIMIT)
    # -- re-showing a match already counted today is always free (register_daily_vilki_view),
    # so this only ever trims matches the user hasn't seen yet today, best-profit-first.
    hit_daily_limit = False
    if repo is not None and not billing.has_access(user, now, admin_chat_ids):
        today = now.date().isoformat()
        allowed = []
        for m in matches:
            key = billing.opportunity_key(m.game, m.team_a, m.team_b, m.start_time_utc)
            if repo.register_daily_vilki_view(user.chat_id, key, today, billing.FREE_DAILY_VILKI_LIMIT):
                allowed.append(m)
            else:
                hit_daily_limit = True
        matches = allowed

    header = [f"{vi('search')} <b>ПОИСК ВИЛОК</b>", "━━━━━━━━━━━━━━━━━━━━", ""]
    if not user.is_active:
        header += [f"🔕 Поиск вилок выключен. Нажмите «🚀 Запустить» — бот будет присылать вилки {billing.VILKI_RUN_DAYS} дня.", ""]
    elif user.vilki_until:
        until = datetime.fromisoformat(user.vilki_until).astimezone(MOSCOW_TZ).strftime("%d.%m %H:%M")
        header += [f"🟢 Поиск вилок запущен до {until} МСК.", ""]
    if not matches:
        if hit_daily_limit:
            header.append(
                f"Бесплатный лимит на сегодня исчерпан ({billing.FREE_DAILY_VILKI_LIMIT}/"
                f"{billing.FREE_DAILY_VILKI_LIMIT}).\nОформите подписку для вилок без ограничений — "
                f"«{_profile_button_text(user.language)}» снизу → «💳 Подписка»."
            )
        else:
            header.append(f"Сейчас подходящих вилок нет.\nДанные на {checked_at} · след. проверка {next_update}.")
        return "\n".join(header), _search_keyboard(user.is_active)

    header.append(f"Найдено вилок: <b>{len(matches)}</b> (данные на {checked_at} · след. проверка {next_update})\n")

    blocks = []
    for m in matches:
        stakes = calc_stakes(user.bankroll, m.arb.best_odds)
        emoji = game_icon(m.game)
        block = [
            f"{emoji} <b>{GAME_LABELS.get(m.game, m.game.upper())}</b>",
            f"{vi('swords')} <b>{html.escape(with_flag(m.team_a))}</b> vs <b>{html.escape(with_flag(m.team_b))}</b>",
        ]
        if m.league:
            block.append(f"🏆 {html.escape(m.league)}")
        match_time = format_match_start(m.start_time_utc)
        if match_time:
            block.append(f"{vi('hourglass')} {match_time}")
        block.append(f"{vi('top')} Расчётная разница: <b>{m.arb.profit_pct:.2f}%</b>")
        profit_amount = user.bankroll * m.arb.profit_pct / 100
        block.append(f"{vi('coin')} Расчётный результат: <b>{format_amount(profit_amount)}</b>")
        block.append("")
        quote_lines = format_odds_lines(m.arb.best_odds) + ["", f"{vi('exchange')} <b>Ставки:</b>"] + format_stakes_lines(stakes)
        block.append("<blockquote>" + "\n".join(quote_lines) + "</blockquote>")
        block.append(f"{vi('warning')} Коэффициенты и % прибыли могут измениться у букмекера — проверяйте перед ставкой.")
        block.append("")
        blocks.append("\n".join(block))

    lines = list(header)
    shown = 0
    budget = _SEARCH_TEXT_BUDGET - sum(_visible_len(b) for b in header)
    for block in blocks:
        if shown > 0 and _visible_len(block) > budget:
            break
        lines.append(block)
        budget -= _visible_len(block)
        shown += 1

    if shown < len(matches):
        lines.append(f"…и ещё {len(matches) - shown} вилок (показаны лучшие по проценту прибыли).")

    if hit_daily_limit:
        lines.append(
            f"{vi('lock')} Бесплатный лимит на сегодня исчерпан ({billing.FREE_DAILY_VILKI_LIMIT}/"
            f"{billing.FREE_DAILY_VILKI_LIMIT}). Остальные вилки скрыты — оформите подписку "
            f"(«{_profile_button_text(user.language)}» снизу → «💳 Подписка»)."
        )

    return "\n".join(lines), _search_keyboard(user.is_active)


# Last screen rendered into each chat's menu message (text, inline keyboard, banner) --
# in-memory only, so move_menu_to_bottom can re-send exactly what the user was looking
# at. Lost on restart; then the dashboard is used as the fallback.
_LAST_VIEW: dict[int, tuple[str, Any, Path | None]] = {}


async def move_menu_to_bottom(
    bot: Bot, repo: Repository, chat_id: int, admin_chat_ids: frozenset[int] = frozenset()
) -> None:
    """Delete the menu message and re-send the same screen as the chat's last message,
    silently. Called after every vilka notification so the panel (dashboard,
    subscription, profile...) always stays at the very bottom, below the vilki."""
    user = repo.get_user(chat_id)
    if user is None or not user.menu_message_id:
        return
    view = _LAST_VIEW.get(chat_id)
    if view is None:
        text, keyboard = _dashboard_view(user, admin_chat_ids, _daily_vilki_remaining(repo, user, admin_chat_ids))
        view = (text, keyboard, BANNER_PATH)
    text, keyboard, photo_path = view
    try:
        await bot.delete_message(chat_id, user.menu_message_id)
    except Exception:
        pass
    if photo_path is not None:
        sent = await bot.send_photo(
            chat_id, FSInputFile(photo_path), caption=text, reply_markup=keyboard,
            parse_mode="HTML", disable_notification=True,
        )
    else:
        sent = await bot.send_message(
            chat_id, text, reply_markup=keyboard, parse_mode="HTML", disable_notification=True,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    repo.set_menu_message_id(chat_id, sent.message_id)


async def _render(
    bot: Bot,
    repo: Repository,
    chat_id: int,
    message_id: int | None,
    text: str,
    keyboard,
    *,
    photo_path: Path | None = None,
    fresh: bool = False,
) -> None:
    """Edit the tracked menu message in place; only send a new one if editing is
    impossible (first run, message type mismatch between photo/text, or the old
    message is gone/too old to edit). Photo screens use edit_message_media (not
    edit_message_caption) since different photo screens (dashboard/referral/profile
    status) each ship their own banner file -- a caption-only edit would leave a
    stale photo from whichever screen was shown before.

    A photo caption caps out at 1024 chars (vs. 4096 for plain text) -- the search
    screen's listing can blow well past that once several matches are found, so a
    caption too long for the banner silently falls back to a plain text render rather
    than raising and leaving the screen stuck."""
    if fresh and message_id:
        # Bottom-keyboard taps: the panel must show up at the bottom of the chat, and
        # exactly once -- delete the old panel (wherever it scrolled to) and send anew.
        try:
            await bot.delete_message(chat_id, message_id)
        except Exception:
            pass
        message_id = None
    if photo_path is not None and _visible_len(text) > 1024:
        photo_path = None
    _LAST_VIEW[chat_id] = (text, keyboard, photo_path)
    if message_id:
        try:
            if photo_path is not None:
                media = InputMediaPhoto(media=FSInputFile(photo_path), caption=text, parse_mode="HTML")
                await bot.edit_message_media(chat_id=chat_id, message_id=message_id, media=media, reply_markup=keyboard)
            else:
                await bot.edit_message_text(
                    chat_id=chat_id, message_id=message_id, text=text, reply_markup=keyboard, parse_mode="HTML",
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
            return
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                return
            try:
                await bot.delete_message(chat_id, message_id)
            except Exception:
                pass

    if photo_path is not None:
        sent = await bot.send_photo(
            chat_id, FSInputFile(photo_path), caption=text, reply_markup=keyboard, parse_mode="HTML"
        )
    else:
        sent = await bot.send_message(
            chat_id, text, reply_markup=keyboard, parse_mode="HTML",
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    repo.set_menu_message_id(chat_id, sent.message_id)


# How often _maybe_reattach_keyboard is allowed to silently re-send the persistent
# bottom keyboard to one user -- a visible one-line chat message each time, so this
# caps it well below "every button tap" while still healing a dropped keyboard within
# a session or two, not just whenever a vilka notification happens to fire.
KEYBOARD_REATTACH_COOLDOWN = timedelta(hours=6)


async def _maybe_reattach_keyboard(bot: Bot, repo: Repository, user: UserSettings) -> None:
    """Self-heal the persistent 🔍/👤 reply keyboard on user-initiated taps too, not
    only on the (much rarer, per-user) vilka notifications monitor.py already covers --
    see bot/core/monitor.py's _notify_group docstring for the underlying Telegram-client
    quirk this works around. Throttled via keyboard_reattached_at so tapping the same
    button repeatedly doesn't spam a fresh chat message every time."""
    now = datetime.now(timezone.utc)
    last = datetime.fromisoformat(user.keyboard_reattached_at) if user.keyboard_reattached_at else None
    if last is not None and now - last < KEYBOARD_REATTACH_COOLDOWN:
        return
    await bot.send_message(
        user.chat_id, _buttons_below_text(user.language), reply_markup=_main_menu_keyboard(user.language)
    )
    repo.set_keyboard_reattached_at(user.chat_id, now.isoformat())


def _daily_vilki_remaining(repo: Repository, user: UserSettings, admin_chat_ids: frozenset[int]) -> int | None:
    """None when the user has full access (trial/subscribed/admin) -- the caller only
    needs a number for the lapsed-access dashboard copy."""
    now = datetime.now(timezone.utc)
    if billing.has_access(user, now, admin_chat_ids):
        return None
    seen = repo.get_daily_vilki_seen_count(user.chat_id, now.date().isoformat())
    return max(0, billing.FREE_DAILY_VILKI_LIMIT - seen)


async def _render_dashboard(
    bot: Bot, repo: Repository, chat_id: int, admin_chat_ids: frozenset[int] = frozenset()
) -> None:
    user = repo.get_user(chat_id)
    text, keyboard = _dashboard_view(user, admin_chat_ids, _daily_vilki_remaining(repo, user, admin_chat_ids))
    await _render(bot, repo, chat_id, user.menu_message_id, text, keyboard, photo_path=BANNER_PATH)


def register_handlers(
    repo: Repository,
    latest_state: LatestState,
    yookassa_provider_token: str = "",
    admin_chat_ids: frozenset[int] = frozenset(),
    bot_username: str = "",
    poll_interval_seconds: int = 20,
    crypto_pay_client: CryptoPayClient | None = None,
    yookassa_client: YooKassaClient | None = None,
    webapp_url: str = "",
    required_channel_id: int | None = None,
    required_channel_username: str = "",
    prodamus_form_url: str = "",
    prodamus_npd_income_type: str = "",
    wins_channel_id: int | None = None,
) -> Router:
    # СБП via Prodamus needs a payform URL AND a public webhook target (WEBAPP_URL).
    sbp_enabled = bool(prodamus_form_url and webapp_url)

    # ---- App-first bot (owner, 2026-10-03): everything lives in the Mini App; the chat
    # bot is the entry card + notifications + payments. Old screens stay in the code but
    # are no longer reachable from the bot UI.
    support_cache: dict[str, list[str]] = {}

    async def _support_url(bot: Bot, chat_id: int) -> str | None:
        if "u" not in support_cache:
            names = []
            for admin_id in sorted(admin_chat_ids):
                try:
                    chat = await bot.get_chat(admin_id)
                    if chat.username:
                        names.append(chat.username)
                except Exception:
                    pass
            support_cache["u"] = names
        names = support_cache["u"]
        return f"https://t.me/{names[chat_id % len(names)]}" if names else None

    async def _app_entry(bot: Bot, chat_id: int) -> None:
        user = repo.get_user(chat_id)
        # drop the old bottom reply keyboard for good
        try:
            m = await bot.send_message(chat_id, "📡", reply_markup=ReplyKeyboardRemove())
            await bot.delete_message(chat_id, m.message_id)
        except Exception:
            pass
        if required_channel_id is not None and chat_id not in admin_chat_ids:
            if not await is_subscribed(bot, required_channel_id, chat_id):
                text, keyboard = _subscription_gate_view(required_channel_username)
                await bot.send_message(chat_id, text, reply_markup=keyboard, parse_mode="HTML")
                return
        ref = f"https://t.me/{bot_username}?start={chat_id}" if bot_username else ""
        text = (
            "📡 <b>Матч Радар</b> — ИИ разбирает матчи за вас\n\n"
            "🧠 Футбол, хоккей, баскетбол, теннис, киберспорт, бои\n"
            "📊 Форма, травмы, составы, судья, вратари — и готовая ставка\n"
            "✅ На картинке — реальные прогнозы ИИ, которые зашли\n\n"
            "Разберите свой матч в приложении 👇"
            + (f"\n\n🎁 Пригласите друга — <b>+{billing.REFERRAL_BONUS_DAYS} дня</b> бесплатно:\n{ref}" if ref else "")
            + "\n\n<i>Аналитика, а не гарантия выигрыша. 18+</i>"
        )
        rows = []
        if webapp_url:
            rows.append([InlineKeyboardButton(text="📡 Открыть Матч Радар", web_app=WebAppInfo(url=webapp_url))])
        support = await _support_url(bot, chat_id)
        if support:
            rows.append([InlineKeyboardButton(text="🎧 Поддержка", url=support)])
        if user and user.menu_message_id:
            try:
                await bot.delete_message(chat_id, user.menu_message_id)
            except Exception:
                pass
        # The start card shows the bot's own recent wins (owner 2026-10-24); the plain
        # radar picture stays as the fallback when there aren't enough settled wins yet.
        from aiogram.types import BufferedInputFile
        from bot.core.showcase import wins_card_png

        png = wins_card_png(repo)
        photo = BufferedInputFile(png, "matchradar_wins.png") if png else FSInputFile(RADAR_PATH)
        if not png:
            text = text.replace("✅ На картинке — реальные прогнозы ИИ, которые зашли\n", "")
        sent = await bot.send_photo(
            chat_id, photo, caption=text, parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows) if rows else None,
        )
        repo.set_menu_message_id(chat_id, sent.message_id)

    _OLD_BUTTONS = button_texts(
        list(_SEARCH_BUTTON_TEXT.values()) + list(_PROFILE_BUTTON_TEXT.values())
        + list(AI_BUTTON_TEXT.values()) + [HELP_BUTTON_TEXT, LANG_BUTTON_TEXT]
    )

    @router.message(F.text.in_(_OLD_BUTTONS))
    async def on_old_menu_button(message: Message, state: FSMContext, bot: Bot) -> None:
        """Taps on the retired bottom keyboard (cached on some clients) -> the app card."""
        await state.clear()
        try:
            await message.delete()
        except Exception:
            pass
        await _app_entry(bot, message.chat.id)
    @router.callback_query(F.data == NAV_CHECK_CHANNEL_SUB)
    async def on_check_channel_subscription(callback: CallbackQuery, bot: Bot) -> None:
        if required_channel_id is None or callback.message is None:
            await callback.answer()
            return

        if not await is_subscribed(bot, required_channel_id, callback.message.chat.id):
            await callback.answer("❌ Вы ещё не подписались на канал", show_alert=True)
            return

        await callback.answer("✅ Подписка подтверждена!")
        chat_id = callback.message.chat.id
        user = repo.get_user(chat_id)
        if user is None:
            repo.upsert_user(chat_id)
            user = repo.get_user(chat_id)

        # A user who only got here after subscribing may never have received the
        # persistent keyboard (the gate cut _send_start_ui short) -- (re)attach it.
        await bot.send_message(
            chat_id, _buttons_below_text(user.language), reply_markup=_main_menu_keyboard(user.language)
        )

        text, keyboard = _dashboard_view(user, admin_chat_ids, _daily_vilki_remaining(repo, user, admin_chat_ids))
        sent = await callback.message.answer_photo(
            FSInputFile(BANNER_PATH), caption=text, reply_markup=keyboard, parse_mode="HTML"
        )
        repo.set_menu_message_id(chat_id, sent.message_id)
        try:
            await callback.message.delete()
        except Exception:
            pass


    @router.message(Command("start"))
    async def cmd_start(message: Message, state: FSMContext, bot: Bot) -> None:
        await state.clear()
        is_new_user = repo.get_user(message.chat.id) is None
        if message.from_user:
            repo.save_user_name(message.chat.id, message.from_user.username, message.from_user.full_name)
        if webapp_url:
            # Per-chat menu button (2026-11-03): Telegram stopped applying updates to the
            # bot-wide default one, which kept pointing at a dead quick-tunnel URL.
            try:
                await bot.set_chat_menu_button(chat_id=message.chat.id, menu_button=MenuButtonWebApp(
                    text="📡 Матч Радар", web_app=WebAppInfo(url=f"{webapp_url.rstrip('/')}/?v={int(time.time())}")))
            except Exception:
                logger.warning("per-chat menu button failed for %s", message.chat.id)

        referred_by = None
        acquisition_source = None
        if is_new_user:
            # Deep-link payload: t.me/<bot>?start=<payload>. A numeric payload is a
            # referrer chat_id (self-referral and a payload pointing at a chat_id that
            # isn't a real user are both silently ignored rather than guessed at); any
            # other payload is treated as a free-text campaign tag for tracking where a
            # signup came from (see acquisition_source/get_acquisition_source_counts) --
            # e.g. a distinct link per paid ad post, t.me/<bot>?start=telega_ads1.
            parts = (message.text or "").split(maxsplit=1)
            if len(parts) == 2:
                payload = parts[1].strip()
                if payload.lstrip("-").isdigit():
                    candidate = int(payload)
                    if candidate != message.chat.id and repo.get_user(candidate) is not None:
                        referred_by = candidate
                elif payload:
                    acquisition_source = payload[:64]
        repo.upsert_user(message.chat.id, referred_by=referred_by, acquisition_source=acquisition_source)
        user = repo.get_user(message.chat.id)
        if is_new_user and referred_by is not None:
            repo.grant_bonus_days(referred_by, billing.REFERRAL_BONUS_DAYS)
            repo.add_bonus_expresses(referred_by, billing.REFERRAL_BONUS_EXPRESSES)
            try:
                await bot.send_message(
                    referred_by,
                    f"{vi('party')} По вашей ссылке пришёл новый пользователь — "
                    f"<b>+{billing.REFERRAL_BONUS_DAYS} дня</b> бесплатного доступа и "
                    f"<b>+{billing.REFERRAL_BONUS_EXPRESSES} экспресс</b> начислено! 🔥",
                    parse_mode="HTML",
                )
            except Exception:
                pass

        await _app_entry(bot, message.chat.id)
        try:
            await message.delete()
        except Exception:
            pass

    async def _send_start_ui(bot: Bot, chat_id: int, user: UserSettings, *, send_welcome: bool) -> None:
        """Attach the persistent keyboard, send the one-off welcome note, run the
        subscription gate, then (if past the gate) plant a fresh dashboard as the LAST
        message in the chat so the main panel is always at the bottom. Shared by /start
        and the very first language pick -- order is: language (already done by the
        caller) -> keyboard/welcome -> gate -> bot."""
        # Carrier for the persistent bottom menu. Deliberately NOT deleted: confirmed
        # live that deleting it makes the reply keyboard disappear on some clients.
        await bot.send_message(
            chat_id, _buttons_below_text(user.language), reply_markup=_main_menu_keyboard(user.language)
        )

        if send_welcome:
            trial_days = billing.NEW_REFERRED_TRIAL_DAYS if user.referred_by is not None else billing.NEW_TRIAL_DAYS
            trial_note = " (по реферальной ссылке — дольше обычного)" if user.referred_by is not None else ""
            await bot.send_message(
                chat_id,
                f"{vi('party')} <b>Добро пожаловать!</b>\n\n"
                f"Первые {trial_days} дн.{trial_note} — бесплатный доступ ко всем "
                "функциям MAX: <b>5 разборов матчей в день</b>. Купите MAX — и разборов станет "
                "<b>10 в день</b> (кнопка «💳 Подписка» на главном экране).\n\n"
                f"{vi('crown')} <b>Пригласите друга — получите ещё {billing.REFERRAL_BONUS_DAYS} дня бесплатно!</b>\n"
                "Отправьте ему свою ссылку — дни начислятся, как только он запустит бота:\n"
                + (f"https://t.me/{bot_username}?start={chat_id}" if bot_username
                   else "«👤 Мой профиль» → «Партнёрская программа»")
                + "\n\n"
                f"{vi('warn_color')} <b>18+.</b> Это информационно-аналитический сервис сравнения "
                "коэффициентов лицензированных букмекеров. Он не принимает ставки, не "
                "гарантирует доход и не является призывом к участию в азартных играх. "
                "Подробнее — кнопка «ℹ️ Помощь».",
                parse_mode="HTML",
            )

        if required_channel_id is not None and chat_id not in admin_chat_ids:
            if not await is_subscribed(bot, required_channel_id, chat_id):
                text, keyboard = _subscription_gate_view(required_channel_username)
                await bot.send_message(chat_id, text, reply_markup=keyboard, parse_mode="HTML")
                return

        if user.menu_message_id:
            try:
                await bot.delete_message(chat_id, user.menu_message_id)
            except Exception:
                pass
            repo.set_menu_message_id(chat_id, None)

        text, keyboard = _dashboard_view(user, admin_chat_ids, _daily_vilki_remaining(repo, user, admin_chat_ids))
        sent = await bot.send_photo(
            chat_id, FSInputFile(BANNER_PATH), caption=text, reply_markup=keyboard, parse_mode="HTML"
        )
        repo.set_menu_message_id(chat_id, sent.message_id)

    async def _dismiss(message: Message) -> None:
        try:
            await message.delete()
        except Exception:
            pass

    @router.message(F.text.in_(button_texts(_SEARCH_BUTTON_TEXT.values())))
    async def on_search_button(message: Message, state: FSMContext, bot: Bot) -> None:
        await state.clear()
        await _dismiss(message)
        # Old keyboards may still show the button -- vilki are gone (owner 2026-10-19).
        await bot.send_message(message.chat.id, "Поиск вилок отключён. Все прогнозы ИИ — в приложении «Матч Радар».",
                               reply_markup=_main_menu_keyboard(repo.get_user(message.chat.id).language))

    @router.message(F.text == LANG_BUTTON_TEXT)
    async def on_open_language_menu(message: Message, state: FSMContext, bot: Bot) -> None:
        # Back-compat: an old cached reply keyboard may still have this button.
        await state.clear()
        await _dismiss(message)
        chat_id = message.chat.id
        if repo.get_user(chat_id) is None:
            repo.upsert_user(chat_id)
        text, keyboard = _language_menu_view()
        await message.answer(text, reply_markup=keyboard)

    async def _post_win_to_channel(bot: Bot, win) -> None:
        """Approved win -> a news post in our channel (owner 2026-12-08: «посмотрите, что
        люди сделали благодаря боту»). Never the user's name. The coupon screenshot is
        attached only if they ticked «скриншот будет опубликован в канале» (consent_channel);
        otherwise only the legs, odds and payout the AI read from the coupon."""
        if not wins_channel_id:
            return
        import html as _html
        import json

        try:
            c = json.loads(win["data"])
        except Exception:
            return
        legs = c.get("legs") or []
        lines = ["🔥 <b>Ещё один выигрыш с МАТЧ РАДАР!</b>", ""]
        try:
            lines.append(f"Наш пользователь поставил по прогнозам бота и забрал <b>{float(c['payout']):g} ₽</b> "
                         f"со ставки {float(c['stake']):g} ₽ · общий кэф <b>{float(c['total_odds']):.2f}</b>")
        except Exception:
            lines.append("Наш пользователь поставил по прогнозам бота и выиграл!")
        lines.append("")
        for leg in legs[:10]:
            bot_mark = " 🤖" if leg.get("bot_pick") else ""
            lines.append(f"✅ {_html.escape(str(leg.get('team_a', '')))} — {_html.escape(str(leg.get('team_b', '')))}: "
                         f"{_html.escape(str(leg.get('bet', '')))} @ {_html.escape(str(leg.get('odds', '')))}{bot_mark}")
        if c.get("matched"):
            lines += ["", f"🤖 — исход разобрал ИИ МАТЧ РАДАР ({c['matched']} из {len(legs)})"]
        lines += ["", "📡 Получайте такие же разборы матчей от ИИ 👇"]
        kb = None
        if bot_username:
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                text="📡 Открыть МАТЧ РАДАР", url=f"https://t.me/{bot_username}?start=channel_win")]])
        try:
            # Screenshot only when the user ticked the channel consent (uploads from
            # 2026-12-08); older wins were consented as «анонимно» -> text only.
            img = Path(win["image_path"]) if c.get("consent_channel") and win["image_path"] else None
            if img is not None and img.exists():
                await bot.send_photo(wins_channel_id, FSInputFile(img), caption="\n".join(lines)[:1024],
                                     parse_mode="HTML", reply_markup=kb)
            else:
                await bot.send_message(wins_channel_id, "\n".join(lines)[:4000], parse_mode="HTML", reply_markup=kb,
                                       link_preview_options=LinkPreviewOptions(is_disabled=True))
        except Exception:
            logger.exception("Failed to post approved win #%s to channel %s", win["id"], wins_channel_id)

    @router.callback_query(F.data.in_({"mp:1", "mp:0"}))
    async def on_morning_push_choice(callback: CallbackQuery) -> None:
        """«Матч дня от ИИ» opt-in / opt-out (owner 2026-12-10)."""
        on = callback.data == "mp:1"
        repo.set_morning_push(callback.from_user.id, on)
        await callback.answer("Готово")
        text = ("✅ Буду присылать «Матч дня от ИИ» каждое утро в 10:00 МСК." if on
                else "🔕 Утренний «Матч дня» отключён. Включить снова: /match_day")
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await callback.message.answer(text)

    @router.message(Command("match_day"))
    async def on_match_day_cmd(message: Message) -> None:
        from bot.core.morning import ASK_TEXT, ask_markup

        await message.answer(ASK_TEXT, parse_mode="HTML", reply_markup=ask_markup())

    @router.callback_query(F.data.startswith("uwin:"))
    async def on_user_win_review(callback: CallbackQuery, bot: Bot) -> None:
        """Admin approves/rejects a shared winning coupon (owner 2026-10-24). Approval =
        +3 bonus analyses for the user and the win appears in the app's showcase."""
        if callback.from_user.id not in admin_chat_ids:
            await callback.answer("Только для админов", show_alert=True)
            return
        _, action, raw_id = callback.data.split(":")
        win = repo.get_user_win(int(raw_id))
        if win is None or win["status"] != "pending":
            await callback.answer("Уже рассмотрено")
            return
        if action == "ok":
            repo.set_user_win_status(win["id"], "approved")
            repo.add_bonus_analyses(win["chat_id"], 3)
            await _post_win_to_channel(bot, win)
            note = "✅ Ваш выигрыш одобрен и попал в витрину «Выигрыши» и в наш канал (анонимно). Начислено <b>+3 разбора</b> — спасибо!"
            verdict = "✅ Одобрено, +3 разбора начислено"
        else:
            repo.set_user_win_status(win["id"], "rejected")
            note = "Ваш купон не прошёл проверку. Присылайте выигрыши по прогнозам Матч Радар — за каждый +3 разбора."
            verdict = "❌ Отклонено"
        try:
            await bot.send_message(win["chat_id"], note, parse_mode="HTML")
        except Exception:
            pass
        try:
            await callback.message.edit_caption(caption=(callback.message.caption or "") + f"\n\n{verdict}",
                                                reply_markup=None)
        except Exception:
            pass
        await callback.answer(verdict)

    @router.callback_query(F.data == NAV_LANGUAGE)
    async def on_nav_language(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        await state.clear()
        assert callback.message is not None
        chat_id = callback.message.chat.id
        if repo.get_user(chat_id) is None:
            repo.upsert_user(chat_id)
        text, keyboard = _language_menu_view()
        await bot.send_message(chat_id, text, reply_markup=keyboard)
        await callback.answer()

    @router.callback_query(F.data.startswith(LANG_SELECT_CALLBACK_PREFIX))
    async def on_select_language(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        assert callback.message is not None
        chat_id = callback.message.chat.id
        new_language = callback.data[len(LANG_SELECT_CALLBACK_PREFIX):]
        if new_language not in LANGUAGE_CHOICES:
            await callback.answer()
            return

        user = repo.get_user(chat_id)
        if user is None:
            repo.upsert_user(chat_id)
            user = repo.get_user(chat_id)

        was_first = not user.lang_chosen
        repo.set_language(chat_id, new_language)
        repo.set_lang_chosen(chat_id)
        user.language = new_language
        user.lang_chosen = True
        await callback.answer()

        # The picker was a one-off prompt -- drop it so it doesn't linger in the chat.
        try:
            await callback.message.delete()
        except Exception:
            pass

        # Rebuild the working UI (keyboard with the new labels + dashboard) as the last
        # messages in the chat. On the very first pick this also runs the gate + welcome.
        await _send_start_ui(bot, chat_id, user, send_welcome=was_first)

    @router.message(F.text.in_(button_texts(_PROFILE_BUTTON_TEXT.values())))
    async def on_profile_button(message: Message, state: FSMContext, bot: Bot) -> None:
        await state.clear()
        await _dismiss(message)
        user = repo.get_user(message.chat.id)
        await _maybe_reattach_keyboard(bot, repo, user)
        text, keyboard = _profile_view(user, admin_chat_ids)
        try:
            await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard, photo_path=_status_banner(user), fresh=True)
        except Exception:
            # _render already falls back to delete+resend on a Telegram-side edit
            # failure -- this is the next layer down, for anything else (a network
            # blip, a forbidden/blocked-bot error, ...). Without it, a failure here
            # left the button looking like it silently did nothing; planting a brand
            # new message the same way /start does guarantees the tap always shows
            # something instead of just failing quietly.
            logger.exception("Failed to render profile for chat_id=%s -- falling back to a fresh message", message.chat.id)
            sent = await message.answer_photo(
                FSInputFile(_status_banner(user)), caption=text, reply_markup=keyboard, parse_mode="HTML"
            )
            repo.set_menu_message_id(message.chat.id, sent.message_id)

    @router.callback_query(F.data == NAV_PROFILE)
    async def on_nav_profile(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        await state.clear()
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _profile_view(user, admin_chat_ids)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=_status_banner(user),
        )
        await callback.answer()

    @router.callback_query(F.data == NAV_SETTINGS)
    async def on_nav_settings(callback: CallbackQuery, bot: Bot) -> None:
        text, keyboard = _settings_view()
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_SETTINGS_PATH,
        )
        await callback.answer()

    @router.callback_query(F.data == NAV_NOOP)
    async def on_nav_noop(callback: CallbackQuery) -> None:
        await callback.answer()

    @router.callback_query(F.data == NAV_HORIZON)
    async def on_nav_horizon(callback: CallbackQuery, bot: Bot) -> None:
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _horizon_view(user)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_SETTINGS_PATH,
        )
        await callback.answer()

    @router.callback_query(F.data.startswith("horizon:"))
    async def on_horizon_toggle(callback: CallbackQuery, bot: Bot) -> None:
        days = int(callback.data.split(":", 1)[1])
        user = repo.get_user(callback.message.chat.id)
        # Drop any leftover values from before the 1/3/30/90-day options were replaced by
        # just these two buckets, so a stale value never blocks toggling a real one.
        selected = set(user.time_horizons) & set(TIME_HORIZONS)
        if days in selected:
            if len(selected) == 1:
                await callback.answer("Нужно оставить хотя бы один вариант", show_alert=True)
                return
            selected.discard(days)
        else:
            selected.add(days)
        repo.set_time_horizons(callback.message.chat.id, sorted(selected))
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _horizon_view(user)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_SETTINGS_PATH,
        )
        await callback.answer()

    @router.callback_query(F.data == NAV_STATS)
    async def on_nav_stats(callback: CallbackQuery, bot: Bot) -> None:
        text, keyboard = _stats_view(repo)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_STATS_PATH,
        )
        await callback.answer()

    @router.callback_query(F.data == NAV_ADMIN)
    async def on_nav_admin(callback: CallbackQuery, bot: Bot) -> None:
        # Defense in depth: the button is only ever shown to admins in _profile_view, but
        # callback_data can be replayed/guessed, so check again before showing anything.
        if callback.message.chat.id not in admin_chat_ids:
            await callback.answer()
            return
        text, keyboard = _admin_view(repo, admin_chat_ids)
        await _render(bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard)
        await callback.answer()

    @router.callback_query(F.data == NAV_BOOKMAKERS)
    async def on_nav_bookmakers(callback: CallbackQuery, bot: Bot) -> None:
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _bookmakers_view(user)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_BOOKMAKERS_PATH,
        )
        await callback.answer()

    @router.callback_query(F.data.startswith("bk:"))
    async def on_bookmaker_toggle(callback: CallbackQuery, bot: Bot) -> None:
        key = callback.data.split(":", 1)[1]
        user = repo.get_user(callback.message.chat.id)
        selected = _selected_bookmakers(user)
        if key in selected:
            if len(selected) == 1:
                await callback.answer("Нужно оставить хотя бы одного букмекера", show_alert=True)
                return
            selected.discard(key)
        else:
            selected.add(key)
        # Selecting everything back is stored as empty (== "no restriction") rather than
        # the full explicit list -- functionally identical, but also covers any bookmaker
        # key added to BOOKMAKER_URLS later without silently excluding it for existing users.
        to_store = [] if selected == set(_ALL_BOOKMAKER_KEYS) else sorted(selected)
        repo.set_allowed_bookmakers(callback.message.chat.id, to_store)
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _bookmakers_view(user)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_BOOKMAKERS_PATH,
        )
        await callback.answer()

    @router.callback_query(F.data == NAV_TOGGLE_ACTIVE)
    async def on_nav_toggle_active(callback: CallbackQuery, bot: Bot) -> None:
        user = repo.get_user(callback.message.chat.id)
        if user.is_active:
            repo.set_active(callback.message.chat.id, False)
        else:
            repo.start_vilki(callback.message.chat.id, billing.VILKI_RUN_DAYS)
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _profile_view(user, admin_chat_ids)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=_status_banner(user),
        )
        await callback.answer("Пауза" if not user.is_active else "Возобновлено")

    @router.callback_query(F.data == NAV_ENABLE_VILKI)
    async def on_enable_vilki(callback: CallbackQuery, bot: Bot) -> None:
        chat_id = callback.message.chat.id
        user = repo.get_user(chat_id)
        if not billing.has_access(user, datetime.now(timezone.utc), admin_chat_ids):
            await callback.answer("Уведомления о вилках — для подписчиков. Оформите подписку в «💳 Подписка».", show_alert=True)
            return
        until = repo.start_vilki(chat_id, billing.VILKI_RUN_DAYS)
        until_txt = datetime.fromisoformat(until).astimezone(MOSCOW_TZ).strftime("%d.%m %H:%M")
        try:
            await callback.message.edit_text(
                f"🟢 Поиск вилок запущен до {until_txt} МСК. Новые вилки будут приходить сюда.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                    text="📡 Открыть Матч Радар", web_app=WebAppInfo(url=webapp_url))]]) if webapp_url else None,
            )
        except Exception:
            pass
        await callback.answer(f"Поиск вилок запущен на {billing.VILKI_RUN_DAYS} дня")

    @router.callback_query(F.data == NAV_TOGGLE_MUTED)
    async def on_nav_toggle_muted(callback: CallbackQuery, bot: Bot) -> None:
        user = repo.get_user(callback.message.chat.id)
        repo.set_muted(callback.message.chat.id, not user.muted)
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _profile_view(user, admin_chat_ids)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=_status_banner(user),
        )
        await callback.answer("Тихий режим включён" if user.muted else "Звук уведомлений включён")

    @router.callback_query(F.data == NAV_SUBSCRIPTION)
    async def on_nav_subscription(callback: CallbackQuery, bot: Bot) -> None:
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _subscription_view(
            user, bool(yookassa_provider_token), crypto_pay_client is not None, admin_chat_ids, sbp_enabled,
            yk_sbp_enabled=yookassa_client is not None,
        )
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_SUBSCRIPTION_PATH,
        )
        await callback.answer()

    @router.callback_query(F.data.startswith(NAV_SUB_METHOD_PREFIX))
    async def on_sub_method(callback: CallbackQuery, bot: Bot) -> None:
        method = callback.data[len(NAV_SUB_METHOD_PREFIX):]
        if method == "rub" and not yookassa_provider_token:
            await callback.answer("Оплата картой пока не подключена", show_alert=True)
            return
        if method == "crypto" and crypto_pay_client is None:
            await callback.answer("Оплата криптой пока не подключена", show_alert=True)
            return
        if method == "sbp" and not sbp_enabled:
            await callback.answer("Оплата через СБП пока не подключена", show_alert=True)
            return
        if method == "yksbp" and yookassa_client is None:
            await callback.answer("Оплата через СБП пока не подключена", show_alert=True)
            return
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _subscription_method_view(user, method, admin_chat_ids)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_SUBSCRIPTION_PATH,
        )
        await callback.answer()

    @router.callback_query(F.data == NAV_REFERRAL)
    async def on_nav_referral(callback: CallbackQuery, bot: Bot) -> None:
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _referral_view(user, repo, bot_username)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_REFERRAL_PATH,
        )
        await callback.answer()

    @router.callback_query(F.data == NAV_HELP)
    async def on_nav_help(callback: CallbackQuery, bot: Bot) -> None:
        text, keyboard = _help_view()
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_HELP_PATH,
        )
        await callback.answer()

    @router.callback_query(F.data == NAV_SUPPORT)
    async def on_nav_support(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        if not admin_chat_ids:
            await callback.answer("Поддержка временно недоступна", show_alert=True)
            return
        await state.set_state(Settings.waiting_support_message)
        text, keyboard = _support_prompt_view()
        await _render(bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard)
        await callback.answer()

    @router.callback_query(F.data == NAV_BANKROLL)
    async def on_nav_bankroll(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        await state.set_state(Settings.waiting_bankroll)
        text, keyboard = _bankroll_prompt_view()
        await _render(bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard)
        await callback.answer()

    @router.callback_query(F.data.startswith(NAV_BANKROLL_PRESET_PREFIX))
    async def on_bankroll_preset(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        amount = float(callback.data[len(NAV_BANKROLL_PRESET_PREFIX):])
        repo.set_bankroll(callback.message.chat.id, amount)
        await state.clear()
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _search_view(user, latest_state, poll_interval_seconds, repo, admin_chat_ids)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_SEARCH_PATH,
        )
        await callback.answer(f"Банкролл: {amount:.0f}")

    @router.callback_query(F.data == NAV_THRESHOLD)
    async def on_nav_threshold(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        await state.set_state(Settings.waiting_threshold)
        text, keyboard = _input_prompt_view(f"{vi('chart')} Введите минимальный процент прибыли для уведомления:", "1.5")
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_THRESHOLD_PATH,
        )
        await callback.answer()

    @router.callback_query(F.data == NAV_CALCULATOR)
    async def on_nav_calculator(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        await state.set_state(Settings.waiting_calc_bankroll)
        text, keyboard = _calculator_bankroll_prompt()
        await _render(bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard)
        await callback.answer()

    @router.callback_query(F.data == NAV_DASHBOARD)
    async def on_nav_dashboard(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        await state.clear()
        await _render_dashboard(bot, repo, callback.message.chat.id, admin_chat_ids)
        await callback.answer()

    @router.callback_query(F.data == NAV_CANCEL)
    async def on_nav_cancel(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        await state.clear()
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _search_view(user, latest_state, poll_interval_seconds, repo, admin_chat_ids)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_SEARCH_PATH,
        )
        await callback.answer("Отменено")

    @router.callback_query(F.data.startswith("sub:"))
    async def on_sub_pay(callback: CallbackQuery, bot: Bot) -> None:
        _, plan_id, method = callback.data.split(":", 2)
        plan = billing.PLANS_BY_ID.get(plan_id)
        if plan is None:
            await callback.answer()
            return

        if method == "crypto":
            await on_sub_pay_crypto(callback, plan, bot)
            return

        if method == "sbp":
            await on_sub_pay_sbp(callback, plan, bot)
            return

        if method == "yksbp":
            await on_sub_pay_yksbp(callback, plan, bot)
            return

        if method == "stars":
            currency, provider_token, original_amount = "XTR", "", float(plan.price_stars)
        else:
            if not yookassa_provider_token:
                await callback.answer("Оплата картой пока не подключена", show_alert=True)
                return
            currency, provider_token, original_amount = "RUB", yookassa_provider_token, float(plan.price_rub)

        user = repo.get_user(callback.message.chat.id)
        discounted, discount_used = billing.referral_discount(original_amount, currency, user.referral_balance_rub)
        amount = round(discounted) if currency == "XTR" else round(discounted * 100)
        description = "Доступ к уведомлениям о вилках Арбитражного бота"
        if discount_used > 0:
            description += f" (скидка за рефералов: -{discount_used:.0f})"

        await bot.send_invoice(
            chat_id=callback.message.chat.id,
            title=f"Подписка на {plan.label}",
            description=description,
            payload=plan.id,
            provider_token=provider_token,
            currency=currency,
            prices=[LabeledPrice(label=plan.label, amount=amount)],
        )
        await callback.answer()

    async def on_sub_pay_crypto(callback: CallbackQuery, plan: billing.Plan, bot: Bot) -> None:
        if crypto_pay_client is None:
            await callback.answer("Оплата криптой пока не подключена", show_alert=True)
            return

        user = repo.get_user(callback.message.chat.id)
        discounted, discount_used = billing.referral_discount(
            plan.price_usdt, "USDT", user.referral_balance_rub
        )
        description = f"Подписка на {plan.label} — Арбитражный бот"
        if discount_used > 0:
            description += f" (скидка за рефералов: -{discount_used:.2f} USDT)"

        try:
            invoice = await crypto_pay_client.create_invoice(
                asset="USDT",
                amount=discounted,
                description=description,
                payload=f"{callback.message.chat.id}:{plan.id}",
            )
        except Exception:
            logger.exception("Failed to create CryptoBot invoice for chat_id=%s", callback.message.chat.id)
            await callback.answer("Не удалось создать счёт, попробуйте позже", show_alert=True)
            return

        text = (
            f"{vi('usdt')} <b>ОПЛАТА КРИПТОЙ</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Тариф: <b>{plan.label}</b>\nСумма: <b>{discounted:g} USDT</b>\n\n"
            "Оплатите по кнопке ниже, затем нажмите «✅ Проверить оплату»."
        )
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [icon_button("💎 Оплатить", url=invoice["bot_invoice_url"])],
                [_btn("✅ Проверить оплату", f"crypto_check:{invoice['invoice_id']}")],
                [_btn("◀️ Назад", NAV_SUBSCRIPTION)],
            ]
        )
        await _render(bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard)
        await callback.answer()

    async def on_sub_pay_sbp(callback: CallbackQuery, plan: billing.Plan, bot: Bot) -> None:
        if not sbp_enabled:
            await callback.answer("Оплата через СБП пока не подключена", show_alert=True)
            return
        chat_id = callback.message.chat.id
        user = repo.get_user(chat_id)
        discounted, discount_used = billing.referral_discount(
            float(plan.price_rub), "RUB", user.referral_balance_rub
        )
        # order_id round-trips through Prodamus untouched -- pack everything we need to
        # credit the right user back out of the webhook (see /api/prodamus/webhook).
        order_id = f"sbp-{chat_id}-{plan.id}-{int(time.time())}"
        product_name = f"Подписка на {plan.label} — Арбитражный бот"
        if discount_used > 0:
            product_name += f" (скидка: -{discount_used:.0f} ₽)"
        pay_url = prodamus.build_payment_url(
            prodamus_form_url,
            order_id=order_id,
            amount=discounted,
            product_name=product_name,
            notification_url=f"{webapp_url.rstrip('/')}/api/prodamus/webhook",
            success_url=f"https://t.me/{bot_username}" if bot_username else "",
            customer_extra=f"chat_id={chat_id}",
            npd_income_type=prodamus_npd_income_type,
        )
        text = (
            f"{vi('sbp')} <b>ОПЛАТА ЧЕРЕЗ СБП</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Тариф: <b>{plan.label}</b>\nСумма: <b>{discounted:.0f} ₽</b>\n\n"
            "Нажмите «Оплатить», выберите СБП и оплатите в приложении банка. "
            "Доступ продлится автоматически после оплаты — обычно в течение минуты. "
            "Если этого не произошло, нажмите «✅ Проверить оплату»."
        )
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [icon_button("💳 Оплатить", url=pay_url)],
                [_btn("✅ Проверить оплату", f"sbp_check:{order_id}:{plan.id}")],
                [_btn("◀️ Назад", NAV_SUBSCRIPTION)],
            ]
        )
        await _render(bot, repo, chat_id, callback.message.message_id, text, keyboard)
        await callback.answer()

    @router.callback_query(F.data.startswith("sbp_check:"))
    async def on_sbp_check(callback: CallbackQuery, bot: Bot) -> None:
        # The webhook is the source of truth and does the crediting -- this button only
        # reports whether it has landed yet (has_payment on the prodamus:<order_id> key).
        _, order_id, _plan_id = callback.data.split(":", 2)
        if not repo.has_payment(f"prodamus:{order_id}"):
            await callback.answer("Оплата ещё не поступила. Попробуйте через минуту.", show_alert=True)
            return
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _subscription_view(
            user, bool(yookassa_provider_token), crypto_pay_client is not None, admin_chat_ids, sbp_enabled,
            yk_sbp_enabled=yookassa_client is not None,
        )
        text = f"{vi('check_color')} <b>Оплата получена, подписка продлена!</b>\n\n" + text
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_SUBSCRIPTION_PATH,
        )
        await callback.answer("Оплачено!")

    # ---- СБП via ЮKassa REST API (see bot/providers/yookassa_api.py) ----
    # Payment status is polled, not pushed: a short background poll right after the
    # link is shown (auto-credits + messages the user), plus a manual "Проверить оплату"
    # button. Both go through bot/core/payments.py (idempotent on the payment id).

    async def on_sub_pay_yksbp(callback: CallbackQuery, plan: billing.Plan, bot: Bot) -> None:
        if yookassa_client is None:
            await callback.answer("Оплата через СБП пока не подключена", show_alert=True)
            return
        chat_id = callback.message.chat.id
        user = repo.get_user(chat_id)
        discounted, _discount_used = billing.referral_discount(
            float(plan.price_rub), "RUB", user.referral_balance_rub
        )
        try:
            payment = await yookassa_client.create_sbp_payment(
                amount_rub=discounted,
                description=f"Подписка на {plan.label}",
                return_url=f"https://t.me/{bot_username}" if bot_username else "https://t.me",
                metadata={"chat_id": str(chat_id), "plan_id": plan.id},
            )
            pay_url = payment["confirmation"]["confirmation_url"]
        except Exception:
            logger.exception("Failed to create ЮKassa СБП payment for chat_id=%s", chat_id)
            await callback.answer("Не удалось создать платёж, попробуйте позже", show_alert=True)
            return

        text = (
            f"{vi('sbp')} <b>ОПЛАТА ПО СБП</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Тариф: <b>{plan.label}</b>\nСумма: <b>{discounted:.0f} ₽</b>\n\n"
            "Нажмите «Оплатить», выберите свой банк и подтвердите платёж в приложении. "
            "Подписка продлится автоматически в течение минуты. "
            "Если этого не произошло, нажмите «✅ Проверить оплату»."
        )
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [icon_button("⚡ Оплатить по СБП", url=pay_url)],
                [_btn("✅ Проверить оплату", f"yksbp_check:{payment['id']}")],
                [_btn("◀️ Назад", NAV_SUBSCRIPTION)],
            ]
        )
        await _render(bot, repo, chat_id, callback.message.message_id, text, keyboard)
        await callback.answer()
        asyncio.create_task(poll_yookassa_sbp(bot, repo, yookassa_client, chat_id, payment["id"]))

    @router.callback_query(F.data.startswith("yksbp_check:"))
    async def on_yksbp_check(callback: CallbackQuery, bot: Bot) -> None:
        if yookassa_client is None:
            await callback.answer()
            return
        payment_id = callback.data.split(":", 1)[1]
        chat_id = callback.message.chat.id
        if not repo.has_payment(f"yookassa_sbp:{payment_id}"):
            try:
                payment = await yookassa_client.get_payment(payment_id)
            except Exception:
                logger.exception("Failed to check ЮKassa СБП payment %s", payment_id)
                await callback.answer("Не удалось проверить оплату, попробуйте ещё раз", show_alert=True)
                return
            if not yookassa_is_paid(payment):
                await callback.answer("Оплата ещё не поступила. Попробуйте через минуту.", show_alert=True)
                return
            if credit_yookassa_sbp(repo, chat_id, payment) is None:
                await callback.answer("Не удалось сопоставить платёж", show_alert=True)
                return

        user = repo.get_user(chat_id)
        text, keyboard = _subscription_view(
            user, bool(yookassa_provider_token), crypto_pay_client is not None, admin_chat_ids, sbp_enabled,
            yk_sbp_enabled=True,
        )
        text = f"{vi('check_color')} <b>Оплата получена, подписка продлена!</b>\n\n" + text
        await _render(
            bot, repo, chat_id, callback.message.message_id, text, keyboard, photo_path=BANNER_SUBSCRIPTION_PATH
        )
        await callback.answer("Оплачено!")

    @router.callback_query(F.data.startswith("crypto_check:"))
    async def on_crypto_check(callback: CallbackQuery, bot: Bot) -> None:
        if crypto_pay_client is None:
            await callback.answer()
            return
        invoice_id = int(callback.data.split(":", 1)[1])

        try:
            invoice = await crypto_pay_client.get_invoice(invoice_id)
        except Exception:
            logger.exception("Failed to check CryptoBot invoice_id=%s", invoice_id)
            await callback.answer("Не удалось проверить оплату, попробуйте ещё раз", show_alert=True)
            return

        if invoice is None or invoice.get("status") != "paid":
            await callback.answer("Пока не оплачено — оплатите и нажмите ещё раз", show_alert=True)
            return

        payload = invoice.get("payload") or ""
        payload_chat_id, _, plan_id = payload.partition(":")
        plan = billing.PLANS_BY_ID.get(plan_id)
        if not payload_chat_id.isdigit() or int(payload_chat_id) != callback.message.chat.id or plan is None:
            logger.warning("CryptoBot invoice_id=%s payload mismatch: %r", invoice_id, payload)
            await callback.answer("Не удалось сопоставить платёж", show_alert=True)
            return

        # A repeated tap of "Проверить оплату" after it already succeeded once must not
        # extend the subscription twice -- record_payment's INSERT OR IGNORE on the unique
        # charge id is what makes that safe, so check it *before* extending, not after.
        already_credited = repo.has_payment(f"cryptobot:{invoice_id}")
        if not already_credited:
            repo.extend_subscription(callback.message.chat.id, plan.days)
            repo.record_payment(
                callback.message.chat.id, plan.id, "cryptobot", float(invoice["amount"]), "USDT", f"cryptobot:{invoice_id}"
            )
            discount_used = max(0.0, plan.price_usdt - float(invoice["amount"]))
            if discount_used > 0:
                repo.consume_referral_balance(
                    callback.message.chat.id, billing.to_rub_equivalent(discount_used, "USDT")
                )
            buyer = repo.get_user(callback.message.chat.id)
            if buyer.referred_by is not None:
                commission_rub = billing.referral_commission_rub(float(invoice["amount"]), "USDT")
                repo.credit_referral_balance(buyer.referred_by, commission_rub)

        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _subscription_view(
            user, bool(yookassa_provider_token), crypto_pay_client is not None, admin_chat_ids, sbp_enabled,
            yk_sbp_enabled=yookassa_client is not None,
        )
        text = f"{vi('check_color')} <b>Оплата получена, подписка продлена!</b>\n\n" + text
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_SUBSCRIPTION_PATH,
        )
        await callback.answer("Оплачено!")

    @router.pre_checkout_query()
    async def on_pre_checkout(query: PreCheckoutQuery) -> None:
        await query.answer(ok=True)

    @router.message(F.successful_payment)
    async def on_successful_payment(message: Message, bot: Bot) -> None:
        payment = message.successful_payment
        plan = billing.PLANS_BY_ID.get(payment.invoice_payload)
        if plan is None:
            return
        provider = "stars" if payment.currency == "XTR" else "yookassa"
        charged = float(payment.total_amount) if provider == "stars" else payment.total_amount / 100
        repo.extend_subscription(message.chat.id, plan.days)
        repo.record_payment(
            message.chat.id, plan.id, provider, charged, payment.currency, payment.telegram_payment_charge_id
        )

        # Referral bookkeeping: the discount this buyer just spent comes out of their own
        # balance; a fresh commission on the amount they actually paid goes to whoever
        # referred them (if anyone did).
        original = float(plan.price_stars) if provider == "stars" else float(plan.price_rub)
        discount_used = max(0.0, original - charged)
        if discount_used > 0:
            repo.consume_referral_balance(message.chat.id, billing.to_rub_equivalent(discount_used, payment.currency))

        buyer = repo.get_user(message.chat.id)
        if buyer.referred_by is not None:
            commission_rub = billing.referral_commission_rub(charged, payment.currency)
            repo.credit_referral_balance(buyer.referred_by, commission_rub)

        await message.answer(f"{vi('check_color')} Подписка продлена на {plan.label}. Спасибо!", parse_mode="HTML")
        await _render_dashboard(bot, repo, message.chat.id, admin_chat_ids)

    @router.callback_query(F.data == NAV_SEARCH)
    async def on_nav_search(callback: CallbackQuery, bot: Bot) -> None:
        user = repo.get_user(callback.message.chat.id)
        text, keyboard = _search_view(user, latest_state, poll_interval_seconds, repo, admin_chat_ids)
        await _render(
            bot, repo, callback.message.chat.id, callback.message.message_id, text, keyboard,
            photo_path=BANNER_SEARCH_PATH,
        )
        await callback.answer()

    @router.message(Settings.waiting_bankroll)
    async def on_bankroll_value(message: Message, state: FSMContext, bot: Bot) -> None:
        raw = message.text or ""
        try:
            await message.delete()
        except Exception:
            pass

        user = repo.get_user(message.chat.id)
        try:
            amount = float(raw.replace(",", "."))
            if amount <= 0:
                raise ValueError
        except ValueError:
            text, keyboard = _bankroll_prompt_view(error="Нужно число больше нуля")
            await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard)
            return

        repo.set_bankroll(message.chat.id, amount)
        await state.clear()
        user = repo.get_user(message.chat.id)
        text, keyboard = _search_view(user, latest_state, poll_interval_seconds, repo, admin_chat_ids)
        await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard, photo_path=BANNER_SEARCH_PATH, fresh=True)

    @router.message(Settings.waiting_threshold)
    async def on_threshold_value(message: Message, state: FSMContext, bot: Bot) -> None:
        raw = message.text or ""
        try:
            await message.delete()
        except Exception:
            pass

        user = repo.get_user(message.chat.id)
        try:
            pct = float(raw.replace(",", "."))
            if pct < 0:
                raise ValueError
        except ValueError:
            text, keyboard = _input_prompt_view(
                f"{vi('chart')} Введите минимальный процент прибыли для уведомления:", "1.5", error="Нужно неотрицательное число"
            )
            await _render(
                bot, repo, message.chat.id, user.menu_message_id, text, keyboard, photo_path=BANNER_THRESHOLD_PATH
            )
            return

        repo.set_min_profit_pct(message.chat.id, pct)
        await state.clear()
        user = repo.get_user(message.chat.id)
        text, keyboard = _search_view(user, latest_state, poll_interval_seconds, repo, admin_chat_ids)
        await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard, photo_path=BANNER_SEARCH_PATH, fresh=True)

    @router.message(Settings.waiting_calc_bankroll)
    async def on_calc_bankroll_value(message: Message, state: FSMContext, bot: Bot) -> None:
        raw = message.text or ""
        try:
            await message.delete()
        except Exception:
            pass

        user = repo.get_user(message.chat.id)
        try:
            bankroll = float(raw.replace(",", "."))
            if bankroll <= 0:
                raise ValueError
        except ValueError:
            text, keyboard = _calculator_bankroll_prompt(error="Нужно число больше нуля")
            await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard)
            return

        await state.update_data(calc_bankroll=bankroll)
        await state.set_state(Settings.waiting_calc_odds_a)
        text, keyboard = _calculator_odds_a_prompt()
        await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard)

    @router.message(Settings.waiting_calc_odds_a)
    async def on_calc_odds_a_value(message: Message, state: FSMContext, bot: Bot) -> None:
        raw = message.text or ""
        try:
            await message.delete()
        except Exception:
            pass

        user = repo.get_user(message.chat.id)
        try:
            odds_a = float(raw.replace(",", "."))
            if odds_a <= 1:
                raise ValueError
        except ValueError:
            text, keyboard = _calculator_odds_a_prompt(error="Коэффициент должен быть больше 1")
            await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard)
            return

        await state.update_data(calc_odds_a=odds_a)
        await state.set_state(Settings.waiting_calc_odds_b)
        text, keyboard = _calculator_odds_b_prompt()
        await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard)

    @router.message(Settings.waiting_calc_odds_b)
    async def on_calc_odds_b_value(message: Message, state: FSMContext, bot: Bot) -> None:
        raw = message.text or ""
        try:
            await message.delete()
        except Exception:
            pass

        user = repo.get_user(message.chat.id)
        try:
            odds_b = float(raw.replace(",", "."))
            if odds_b <= 1:
                raise ValueError
        except ValueError:
            text, keyboard = _calculator_odds_b_prompt(error="Коэффициент должен быть больше 1")
            await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard)
            return

        data = await state.get_data()
        bankroll = data["calc_bankroll"]
        odds_a = data["calc_odds_a"]

        await state.clear()
        text, keyboard = _calculator_result_view(bankroll, odds_a, odds_b)
        await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard)

    @router.message(Settings.waiting_support_message)
    async def on_support_message(message: Message, state: FSMContext, bot: Bot) -> None:
        raw = (message.text or "").strip()
        try:
            await message.delete()
        except Exception:
            pass

        user = repo.get_user(message.chat.id)
        if not raw:
            text, keyboard = _support_prompt_view(error="Сообщение не может быть пустым")
            await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard)
            return

        who = f"@{message.from_user.username}" if message.from_user and message.from_user.username else "без username"
        header = f"{vi('mail')} <b>Новое сообщение от пользователя</b>\nchat_id: <code>{message.chat.id}</code> ({html.escape(who)})\n\n"
        forward_text = header + html.escape(raw) + "\n\n<i>Ответьте на это сообщение, чтобы отправить ответ пользователю.</i>"

        sent_to_any = False
        for admin_chat_id in admin_chat_ids:
            try:
                sent = await bot.send_message(admin_chat_id, forward_text, parse_mode="HTML")
                repo.record_support_message(admin_chat_id, sent.message_id, message.chat.id)
                sent_to_any = True
            except Exception:
                logger.exception("Failed to forward support message to admin_chat_id=%s", admin_chat_id)

        await state.clear()
        if sent_to_any:
            text, keyboard = _help_view()
            text = f"{vi('check_color')} Сообщение отправлено менеджеру. Ответ придёт в этот чат.\n\n" + text
        else:
            text, keyboard = _help_view()
            text = f"{vi('warn_color')} Не удалось отправить сообщение менеджеру, попробуйте позже.\n\n" + text
        await _render(bot, repo, message.chat.id, user.menu_message_id, text, keyboard, photo_path=BANNER_HELP_PATH)

    @router.message(F.reply_to_message, F.chat.id.in_(admin_chat_ids))
    async def on_support_reply(message: Message, bot: Bot) -> None:
        """An admin's plain Telegram reply to a forwarded support message (see
        on_support_message above) -- relayed back to that user as a message from the bot
        itself, not from the admin's personal account."""
        user_chat_id = repo.get_support_message_user(message.chat.id, message.reply_to_message.message_id)
        if user_chat_id is None:
            return  # a reply to something else entirely -- not ours to handle

        reply_text = message.text or message.caption
        if not reply_text:
            await message.reply("⚠️ Можно ответить только текстом.")
            return

        try:
            await bot.send_message(user_chat_id, f"{vi('mail')} <b>Ответ от менеджера:</b>\n\n{html.escape(reply_text)}", parse_mode="HTML")
            await message.reply("✅ Отправлено пользователю.")
        except Exception:
            logger.exception("Failed to relay support reply to user chat_id=%s", user_chat_id)
            await message.reply("⚠️ Не удалось отправить пользователю (возможно, заблокировал бота).")

    if required_channel_id is not None:
        gate = SubscriptionGateMiddleware(admin_chat_ids, required_channel_id, required_channel_username)
        router.message.middleware(gate)
        router.callback_query.middleware(gate)

    return router
