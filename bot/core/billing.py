"""Pure trial/subscription logic: no I/O, no side effects, easy to unit-test in isolation.
`now` must always be timezone-aware UTC (matches how trial_started_at/subscription_expires_at
are stored -- see bot/db/repository.py)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from bot.db.repository import UserSettings

# Owner 2026-10-03: new users get MAX for 1 day (2 via a friend's link). Users who
# started before the change keep the old 5/7-day trial they were promised.
TRIAL_DAYS = 1  # owner 2026-11-07: MAX for 1 day, then analyses are subscription-only
TRIAL_CHANGED_AT = "2026-10-03T03:00:00+00:00"
OLD_TRIAL_DAYS, OLD_REFERRED_TRIAL_DAYS = 5, 7
# A user who signed up via someone's referral link gets a longer trial -- extra incentive
# to actually use a referral link instead of just starting the bot cold. Kept strictly
# above TRIAL_DAYS so "referred = more" stays true.
REFERRED_TRIAL_DAYS = 2
# Trials started between TRIAL_CHANGED_AT and NEW_TRIAL_AT keep the 3/4 days promised
# then (owner 2026-10-15: "всем при первом заходе 3 дня бесплатно").
NEW_TRIAL_AT = "2026-11-07T12:00:00+00:00"
MID_TRIAL_DAYS, MID_REFERRED_TRIAL_DAYS = 3, 4
NEW_TRIAL_DAYS, NEW_REFERRED_TRIAL_DAYS = TRIAL_DAYS, REFERRED_TRIAL_DAYS
# Free days credited to the referrer for each new user who starts the bot via their link.
REFERRAL_BONUS_DAYS = 3
# ...plus an instant reward: one extra «Найти экспресс» on top of the normal limit.
REFERRAL_BONUS_EXPRESSES = 1


@dataclass(frozen=True)
class Plan:
    id: str
    days: int
    label: str
    price_rub: int
    price_stars: int
    price_usdt: float


# Stars prices are a rough RUB equivalent at time of writing (~1 Star ~= 1.4 RUB) --
# Telegram's Stars exchange rate drifts over time, so treat these as a starting point
# to revisit, not a permanently fixed peg. Same for price_usdt (see USDT_TO_RUB_RATE below).
PLANS: list[Plan] = [
    Plan(id="7d", days=7, label="7 дней", price_rub=299, price_stars=200, price_usdt=3.5),
    # 30 days at 499 instead of 999 (owner 2026-10-15: "выгодный" option next to the week).
    Plan(id="30d_sale", days=30, label="30 дней — выгодно", price_rub=499, price_stars=350, price_usdt=5.75),
]
# No longer sold (removed from the subscription screen 2026-09-25); kept resolvable in
# PLANS_BY_ID so an invoice issued before removal still credits correctly.
RETIRED_PLANS: list[Plan] = [
    Plan(id="360d", days=360, label="360 дней", price_rub=6990, price_stars=5000, price_usdt=78.0),
    Plan(id="30d", days=30, label="30 дней", price_rub=999, price_stars=700, price_usdt=11.0),
]

# Admin-only, 30₽ for 1 day -- exists purely to let an admin run a real payment through a
# gateway (ЮKassa, Prodamus, Stars, crypto) end-to-end without spending a real plan's
# worth of money. Deliberately NOT in PLANS (never rendered on the public subscription
# screen -- _subscription_method_view appends it itself only when the viewer is an
# admin), but IS in PLANS_BY_ID below so every existing plan_id -> Plan lookup (webhooks,
# Stars pre-checkout, /api endpoints) resolves it exactly like a real plan without any of
# them needing to special-case it.
TEST_PLAN = Plan(id="test30", days=1, label="Тест (админ)", price_rub=30, price_stars=21, price_usdt=0.35)

# Once a user's trial/subscription lapses, they aren't fully cut off any more -- they
# keep seeing this many DISTINCT vilki per calendar day for free, forever, as a
# perpetual freemium tier (see Repository.register_daily_vilki_view for the actual
# per-user counter). Admins and anyone with billing.has_access()==True are unlimited
# and never consult this at all.
FREE_DAILY_VILKI_LIMIT = 5

# «Запустить» turns vilka search on for this many days, then it switches itself off.
VILKI_RUN_DAYS = 3


def opportunity_key(game: str, team_a: str, team_b: str, start_time_utc: str) -> str:
    """Stable per-match identity for the free daily-vilki counter -- deliberately looser
    than monitor.py's own bookmaker-hash-including dedup key (that one exists to avoid
    re-notifying on an unchanged price; this one just needs to recognise "the same
    match again today" so re-showing it never costs the user a free slot)."""
    return f"{game}:{team_a}:{team_b}:{start_time_utc}"

# First purchase is cheaper (owner 2026-10-12: "первую подписку дешёвую, а вторую уже
# 299") -- shown INSTEAD of the 7-day plan to anyone who has never paid.
FIRST_PLAN = Plan(id="7d_first", days=7, label="7 дней — первая покупка", price_rub=149, price_stars=100, price_usdt=1.75)
# Owner 2026-12-06: first-purchase discount reset for everyone -- only payments made
# after this moment use it up, so past buyers can take 149 once more.
DISCOUNT_RESET_AT = "2026-12-06T19:30:00+00:00"

PLANS_BY_ID: dict[str, Plan] = {p.id: p for p in [*PLANS, *RETIRED_PLANS, TEST_PLAN, FIRST_PLAN]}

# Referral program: 1 tier only (no sub-referrals), credited as a discount balance the
# referrer can spend on their own future subscription purchases -- not a cash payout,
# since there's no integration here for sending real money out. STARS_TO_RUB_RATE matches
# the same rough peg used for PLANS above, needed to compare/convert between the two
# currencies a payment (and therefore a commission) can arrive in.
REFERRAL_COMMISSION_PCT = 0.20
STARS_TO_RUB_RATE = 1.4
# Same rough-peg caveat as STARS_TO_RUB_RATE -- revisit if RUB/USD drifts a lot from ~90.
USDT_TO_RUB_RATE = 90.0

_CURRENCY_TO_RUB_RATE = {"RUB": 1.0, "USDT": USDT_TO_RUB_RATE}


def to_rub_equivalent(amount: float, currency: str) -> float:
    return amount * _CURRENCY_TO_RUB_RATE.get(currency, STARS_TO_RUB_RATE)


def from_rub_equivalent(amount_rub: float, currency: str) -> float:
    return amount_rub / _CURRENCY_TO_RUB_RATE.get(currency, STARS_TO_RUB_RATE)


def referral_discount(original_amount: float, currency: str, balance_rub: float) -> tuple[float, float]:
    """(discounted_amount, discount_used_in_that_currency). Never discounts the full way
    to zero -- a real invoice needs a positive amount -- and never uses more balance than
    available."""
    available = from_rub_equivalent(max(0.0, balance_rub), currency)
    discount = max(0.0, min(available, original_amount - 1))
    return original_amount - discount, discount


def referral_commission_rub(payment_amount: float, currency: str) -> float:
    """Commission credited to the referrer, in RUB-equivalent, for one payment."""
    return REFERRAL_COMMISSION_PCT * to_rub_equivalent(payment_amount, currency)


def _trial_end(user: UserSettings) -> datetime:
    if datetime.fromisoformat(user.trial_started_at) < datetime.fromisoformat(TRIAL_CHANGED_AT):
        days = OLD_REFERRED_TRIAL_DAYS if user.referred_by is not None else OLD_TRIAL_DAYS
    elif datetime.fromisoformat(user.trial_started_at) < datetime.fromisoformat(NEW_TRIAL_AT):
        days = MID_REFERRED_TRIAL_DAYS if user.referred_by is not None else MID_TRIAL_DAYS
    else:
        days = REFERRED_TRIAL_DAYS if user.referred_by is not None else TRIAL_DAYS
    return datetime.fromisoformat(user.trial_started_at) + timedelta(days=days)


def _access_end(user: UserSettings) -> datetime:
    """The later of trial end and subscription end -- a purchase during an active
    trial simply extends coverage, it never shortens it."""
    trial_end = _trial_end(user)
    if user.subscription_expires_at:
        return max(trial_end, datetime.fromisoformat(user.subscription_expires_at))
    return trial_end


def access_end(user: UserSettings, now: datetime) -> datetime:
    """Public wrapper around _access_end -- `now` is accepted but unused (access_end
    doesn't actually depend on it, only trial_started_at/subscription_expires_at do) and
    kept for symmetry with has_access/days_left so callers don't need to know which
    functions do and don't need a clock."""
    return _access_end(user)


def is_admin(user: UserSettings, admin_chat_ids: frozenset[int]) -> bool:
    return user.chat_id in admin_chat_ids


def has_access(user: UserSettings, now: datetime, admin_chat_ids: frozenset[int] = frozenset()) -> bool:
    if is_admin(user, admin_chat_ids):
        return True
    return now < _access_end(user)


def on_trial(user: UserSettings, now: datetime) -> bool:
    """True while access is still covered by the free trial specifically (as opposed
    to a paid subscription) -- used to label the dashboard's status line correctly even
    if the user has a since-expired subscription_expires_at sitting alongside an
    active trial."""
    return now < _trial_end(user)


def days_left(user: UserSettings, now: datetime) -> int:
    """Whole days remaining until access expires, rounded up (so a few hours left still
    shows as 1, not 0); 0 once access has actually expired."""
    remaining = (_access_end(user) - now).total_seconds()
    return max(0, math.ceil(remaining / 86400))


def user_stats(users: list[UserSettings], now: datetime, admin_chat_ids: frozenset[int]) -> dict:
    """Aggregate counts for the admin panel (see bot/handlers/commands.py's admin view).
    Every real (non-admin) user falls into exactly one of on_trial / paying / expired, so
    those three always sum to total - admin_count."""
    total = len(users)
    admin_count = sum(1 for u in users if is_admin(u, admin_chat_ids))
    paused = sum(1 for u in users if not u.is_active)
    referred = sum(1 for u in users if u.referred_by is not None)

    on_trial_count = paying_count = expired_count = 0
    for u in users:
        if is_admin(u, admin_chat_ids):
            continue
        if not has_access(u, now):
            expired_count += 1
        elif on_trial(u, now):
            on_trial_count += 1
        else:
            paying_count += 1

    return {
        "total": total,
        "admin_count": admin_count,
        "paused": paused,
        "referred": referred,
        "on_trial": on_trial_count,
        "paying": paying_count,
        "expired": expired_count,
    }
