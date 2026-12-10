"""Plain sqlite3 access, no ORM -- the schema is small and stable enough not to need one."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

_SCHEMA_PATH = Path(__file__).parent / "schema.sql"


@dataclass
class UserSettings:
    chat_id: int
    bankroll: float
    min_profit_pct: float
    watched_games: list[str]
    is_active: bool
    menu_message_id: int | None
    trial_started_at: str
    subscription_expires_at: str | None
    time_horizons: list[int]
    referred_by: int | None
    referral_balance_rub: float
    expiry_reminder_sent_for: str | None
    allowed_bookmakers: list[str]
    muted: bool
    last_analysis_date: str | None = None
    acquisition_source: str | None = None
    language: str = "ru"
    lang_chosen: bool = False
    keyboard_reattached_at: str | None = None
    vilki_until: str | None = None


class Repository:
    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA_PATH.read_text(encoding="utf-8"))
        self._migrate()
        self._conn.commit()

    def _migrate(self) -> None:
        # schema.sql's CREATE TABLE IF NOT EXISTS doesn't add columns to an already-existing
        # table on disk, so new columns need an explicit, idempotent ALTER TABLE here.
        columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(users)")}
        if "menu_message_id" not in columns:
            self._conn.execute("ALTER TABLE users ADD COLUMN menu_message_id INTEGER")
        if "trial_started_at" not in columns:
            self._conn.execute("ALTER TABLE users ADD COLUMN trial_started_at TEXT")
            # Backfill existing rows so upgrading to this feature grants them a fresh
            # trial from today rather than leaving trial_started_at NULL forever.
            self._conn.execute(
                "UPDATE users SET trial_started_at = ? WHERE trial_started_at IS NULL",
                (datetime.now(timezone.utc).isoformat(),),
            )
        if "subscription_expires_at" not in columns:
            self._conn.execute("ALTER TABLE users ADD COLUMN subscription_expires_at TEXT")
        if "time_horizon_days" not in columns:
            self._conn.execute("ALTER TABLE users ADD COLUMN time_horizon_days INTEGER NOT NULL DEFAULT 3")
        if "time_horizons" not in columns:
            self._conn.execute("ALTER TABLE users ADD COLUMN time_horizons TEXT NOT NULL DEFAULT '3'")
            # Carry over whatever single value existing users already had under the old,
            # single-select column so upgrading to multi-select doesn't reset anyone.
            self._conn.execute("UPDATE users SET time_horizons = CAST(time_horizon_days AS TEXT)")
        if "referred_by" not in columns:
            self._conn.execute("ALTER TABLE users ADD COLUMN referred_by INTEGER")
        if "referral_balance_rub" not in columns:
            self._conn.execute("ALTER TABLE users ADD COLUMN referral_balance_rub REAL NOT NULL DEFAULT 0")
        if "expiry_reminder_sent_for" not in columns:
            # Stores the exact access-end timestamp a reminder was already sent for --
            # comparing against the *current* access end (not just a boolean) means a
            # renewal that pushes the deadline out automatically re-arms the reminder for
            # the new deadline, with no separate "reset on purchase" step needed.
            self._conn.execute("ALTER TABLE users ADD COLUMN expiry_reminder_sent_for TEXT")
        if "allowed_bookmakers" not in columns:
            # Empty string = no restriction (every bookmaker allowed) -- the common case,
            # so a fresh/upgraded user sees everything by default rather than nothing.
            self._conn.execute("ALTER TABLE users ADD COLUMN allowed_bookmakers TEXT NOT NULL DEFAULT ''")
        if "muted" not in columns:
            # Separate from is_active (which stops notifications entirely): muted still
            # sends them, just silently (disable_notification) -- so someone can keep
            # getting vilki without a ping for every one.
            self._conn.execute("ALTER TABLE users ADD COLUMN muted INTEGER NOT NULL DEFAULT 0")
        if "last_analysis_date" not in columns:
            # "YYYY-MM-DD" (UTC) of the user's last on-demand match analysis -- see
            # /api/analysis in bot/webapp/api.py. NULL means never used. Compared against
            # today's date, not a rolling 24h window, so the daily quota resets at UTC
            # midnight rather than exactly 24h after first use.
            self._conn.execute("ALTER TABLE users ADD COLUMN last_analysis_date TEXT")
        if "acquisition_source" not in columns:
            # Free-text tag from a /start deep-link payload that isn't a numeric referrer
            # chat_id (e.g. t.me/<bot>?start=telega_ads1) -- lets a paid post/campaign be
            # tagged so signups from it can be counted later (see
            # get_acquisition_source_counts). NULL for anyone who just pressed /start
            # cold or came via a numeric referral link.
            self._conn.execute("ALTER TABLE users ADD COLUMN acquisition_source TEXT")
        if "language" not in columns:
            # "ru" / "en" / "tg" -- the button bot UI's language, set via the language
            # menu (see handlers/commands.py). Independent of the Mini App's own
            # language, which is a pure frontend localStorage preference with no server
            # state at all.
            self._conn.execute("ALTER TABLE users ADD COLUMN language TEXT NOT NULL DEFAULT 'ru'")
        if "lang_chosen" not in columns:
            # 1 once the user has explicitly picked a UI language. A brand-new user is
            # shown the language picker before anything else (see cmd_start); existing
            # users are already onboarded, so backfill them to 1.
            self._conn.execute("ALTER TABLE users ADD COLUMN lang_chosen INTEGER NOT NULL DEFAULT 0")
            self._conn.execute("UPDATE users SET lang_chosen = 1")
        if "keyboard_reattached_at" not in columns:
            # When the persistent bottom keyboard (🔍 Поиск вилок / 👤 Мой профиль) was
            # last silently re-sent to this user -- see set_keyboard_reattached_at and
            # handlers/commands.py's _maybe_reattach_keyboard. Telegram clients have been
            # seen dropping that keyboard on their own (no ReplyKeyboardRemove anywhere
            # in this codebase); re-sending it on every single button tap would spam a
            # visible chat message each time, so this timestamp throttles it to at most
            # once per KEYBOARD_REATTACH_COOLDOWN.
            self._conn.execute("ALTER TABLE users ADD COLUMN keyboard_reattached_at TEXT")
        if "daily_vilki_date" not in columns:
            # Free-tier daily cap (billing.FREE_DAILY_VILKI_LIMIT) on distinct vilki a
            # user past their trial/subscription can see -- see register_daily_vilki_view.
            # daily_vilki_seen is a comma-joined list of opportunity keys (billing.
            # opportunity_key) already shown today; reset (implicitly, by date mismatch)
            # rather than cleared by a cron job, so no scheduled task is needed.
            self._conn.execute("ALTER TABLE users ADD COLUMN daily_vilki_date TEXT")
            self._conn.execute("ALTER TABLE users ADD COLUMN daily_vilki_seen TEXT NOT NULL DEFAULT ''")
        ai_cols = {row["name"] for row in self._conn.execute("PRAGMA table_info(ai_analyses)")}
        if ai_cols and "sport" not in ai_cols:
            self._conn.execute("ALTER TABLE ai_analyses ADD COLUMN sport TEXT NOT NULL DEFAULT 'football'")
        if ai_cols and "popular" not in ai_cols:
            self._conn.execute("ALTER TABLE ai_analyses ADD COLUMN popular INTEGER NOT NULL DEFAULT 1")
        if "bonus_expresses" not in columns:
            # «Найти экспресс» credits earned by inviting friends (+1 per friend)
            self._conn.execute("ALTER TABLE users ADD COLUMN bonus_expresses INTEGER NOT NULL DEFAULT 0")
        if "bonus_analyses" not in columns:
            # extra AI analyses on top of the daily limit (+3 per approved winning coupon)
            self._conn.execute("ALTER TABLE users ADD COLUMN bonus_analyses INTEGER NOT NULL DEFAULT 0")
        if ai_cols and "winner_result" not in ai_cols:
            # did the AI's predicted winner (argmax of its probabilities) actually win
            self._conn.execute("ALTER TABLE ai_analyses ADD COLUMN winner_result TEXT")
        if ai_cols and "final_score" not in ai_cols:
            # hockey: score incl. OT/shootout -- who won the game, for the winner stat
            self._conn.execute("ALTER TABLE ai_analyses ADD COLUMN final_score TEXT")
        if "morning_push" not in columns:
            # «Матч дня» morning push opt-in (owner 2026-12-10): NULL = not asked, 1 yes, 0 no
            self._conn.execute("ALTER TABLE users ADD COLUMN morning_push INTEGER")
        if "vilki_until" not in columns:
            # Vilka search runs for VILKI_RUN_DAYS after the user presses «Запустить», then
            # switches itself off (owner, 2026-10-03). NULL = no expiry (users who had it
            # on before this rule keep it as it was).
            self._conn.execute("ALTER TABLE users ADD COLUMN vilki_until TEXT")

    def upsert_user(self, chat_id: int, referred_by: int | None = None, acquisition_source: str | None = None) -> None:
        """`referred_by`/`acquisition_source` only ever take effect for a genuinely new
        row -- ON CONFLICT DO NOTHING means an existing user's referrer/source can never
        be silently overwritten by a later /start with a different link."""
        self._conn.execute(
            # is_active=0: since 2026-10-02 the bot leads with AI analysis, vilka
            # notifications are opt-in (the "🔔 Включить уведомления" button in Поиск вилок).
            "INSERT INTO users (chat_id, trial_started_at, referred_by, acquisition_source, is_active) "
            "VALUES (?, ?, ?, ?, 0) ON CONFLICT(chat_id) DO NOTHING",
            (chat_id, datetime.now(timezone.utc).isoformat(), referred_by, acquisition_source),
        )
        self._conn.commit()

    def extend_subscription(self, chat_id: int, days: int) -> None:
        user = self.get_user(chat_id)
        now = datetime.now(timezone.utc)
        current = _parse_iso(user.subscription_expires_at) if user and user.subscription_expires_at else None
        base = max(now, current) if current else now
        new_expiry = base + timedelta(days=days)
        self._conn.execute(
            "UPDATE users SET subscription_expires_at = ? WHERE chat_id = ?",
            (new_expiry.isoformat(), chat_id),
        )
        self._conn.commit()

    def grant_bonus_days(self, chat_id: int, days: int) -> None:
        """Add free days on top of whatever access the user has now -- unlike
        extend_subscription, counted from the end of an active TRIAL too, so a user
        still on trial actually gains the days instead of them vanishing inside it."""
        from bot.core import billing

        user = self.get_user(chat_id)
        if user is None:
            return
        now = datetime.now(timezone.utc)
        base = max(now, billing.access_end(user, now))
        self._conn.execute(
            "UPDATE users SET subscription_expires_at = ? WHERE chat_id = ?",
            ((base + timedelta(days=days)).isoformat(), chat_id),
        )
        self._conn.commit()

    # --- AI analysis -------------------------------------------------------------
    def get_ai_analysis(self, match_id: str) -> sqlite3.Row | None:
        return self._conn.execute("SELECT * FROM ai_analyses WHERE match_id = ?", (match_id,)).fetchone()

    def save_ai_analysis(self, match_id: str, team_a: str, team_b: str, league: str, start_utc: str,
                         payload: str, option_id: str, option_kind: str, option_line: float,
                         option_label: str, odds: float, confidence: str, sport: str = "football",
                         popular: bool = True) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO ai_analyses (match_id, team_a, team_b, league, start_utc, payload, option_id, "
            "option_kind, option_line, option_label, odds, confidence, created_at, sport, popular) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (match_id, team_a, team_b, league, start_utc, payload, option_id, option_kind, option_line,
             option_label, odds, confidence, datetime.now(timezone.utc).isoformat(), sport, int(popular)),
        )
        self._conn.commit()

    def unsettled_ai_analyses(self, started_before_iso: str) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM ai_analyses WHERE result IS NULL AND start_utc < ?", (started_before_iso,)
        ).fetchall()

    def settle_ai_analysis(self, match_id: str, result: str, score: str, final_score: str | None = None) -> None:
        self._conn.execute(
            "UPDATE ai_analyses SET result = ?, score = ?, final_score = ?, settled_at = ? WHERE match_id = ?",
            (result, score, final_score, datetime.now(timezone.utc).isoformat(), match_id),
        )
        self._conn.commit()

    # A pick counts as a hit if EITHER of the two things the AI predicted came true
    # (owner 2026-10-09, after "если одна из двух событий в матче стоит галочка --
    # значит прогноз зашёл": a card can show both "ЦСКА 86%" (winner_result) and a
    # totals bet (result) -- if either one actually hit, the card is a win overall,
    # even when the other one missed). Only counts as a miss when at least one of the
    # two was actually settled and neither hit; NULL (unsettled) if neither resolved.
    # The winner call only counts for a clear favourite -- AI's top probability >= 60%
    # (owner 2026-10-14: tennis went 1/6 on coin-flips). Probabilities may be stored
    # as 0-1 or 0-100, so both scales are normalised.
    _TOP_PROB_SQL = (
        "(SELECT MAX(v) FROM (SELECT CASE WHEN p > 1 THEN p / 100.0 ELSE p END AS v FROM ("
        "SELECT CAST(json_extract(CASE WHEN json_valid(payload) THEN payload ELSE '{}' END, '$.probabilities.p1') AS REAL) AS p UNION ALL "
        "SELECT CAST(json_extract(CASE WHEN json_valid(payload) THEN payload ELSE '{}' END, '$.probabilities.x') AS REAL) UNION ALL "
        "SELECT CAST(json_extract(CASE WHEN json_valid(payload) THEN payload ELSE '{}' END, '$.probabilities.p2') AS REAL))))"
    )
    # owner 2026-10-21: "если выиграли — закинь в стату" -- the AI's favourite counts at any
    # probability again (wins AND losses alike), no 60% cut-off.
    _FAV_SQL = f"IFNULL({_TOP_PROB_SQL}, 0) > 0"
    _STAT_HIT_SQL = (
        # matches the AI itself advised to skip ("skip": true) don't count (2026-10-15)
        # esports temporarily out of the public statistics (owner 2026-10-25)
        "CASE WHEN sport IN ('esports') THEN NULL WHEN json_extract(CASE WHEN json_valid(payload) THEN payload ELSE '{}' END, '$.skip') = 1 THEN NULL ELSE "
        # a bet on the winner itself is the same coin-flip, so it's filtered too
        f"CASE WHEN (winner_result = 'win' AND {_FAV_SQL}) OR (result = 'win' AND ({_FAV_SQL} "
        f"OR option_kind NOT IN ('1x2','winner'))) THEN 'win' "
        f"WHEN (winner_result = 'lose' AND {_FAV_SQL}) OR (result = 'lose' AND ({_FAV_SQL} "
        f"OR option_kind NOT IN ('1x2','winner'))) THEN 'lose' END END"
    )

    def ai_hit_rate(self, since_iso: str = "") -> tuple[int, int]:
        """(hits, settled) among POPULAR matches only (owner 2026-10-05: no noname
        fixtures in the public stats), since `since_iso` (match start)."""
        hit = self._STAT_HIT_SQL
        row = self._conn.execute(
            f"SELECT SUM({hit} = 'win'), COUNT(*) FROM ai_analyses "
            f"WHERE {hit} IN ('win','lose') AND popular = 1 AND start_utc >= ?",
            (since_iso,),
        ).fetchone()
        return int(row[0] or 0), int(row[1] or 0)

    # -- AI's own virtual bankroll --------------------------------------------------
    def ai_bankroll_balance(self) -> float:
        from bot.analysis.bankroll import START_BANKROLL

        row = self._conn.execute(
            "SELECT SUM(payout - stake) FROM ai_bets WHERE result IS NOT NULL"
        ).fetchone()
        return START_BANKROLL + (row[0] or 0.0)

    def day_results(self, since_iso: str, until_iso: str) -> list[sqlite3.Row]:
        """Popular, already-judged picks whose match started in [since, until) -- the
        evening «итог дня» push."""
        hit = self._STAT_HIT_SQL
        return self._conn.execute(
            f"SELECT *, {hit} AS stat_hit FROM ai_analyses WHERE popular = 1 AND {hit} IN ('win','lose') "
            f"AND start_utc >= ? AND start_utc < ? ORDER BY start_utc", (since_iso, until_iso),
        ).fetchall()

    def has_paid(self, chat_id: int) -> bool:
        return self._conn.execute("SELECT 1 FROM payments WHERE chat_id = ? LIMIT 1", (chat_id,)).fetchone() is not None

    def payments_by_user(self) -> dict[int, dict]:
        """chat_id -> {count, total_rub, last_at, last_plan} for the admin «Подписки» screen."""
        from bot.core import billing

        out: dict[int, dict] = {}
        for r in self._conn.execute(
            "SELECT chat_id, plan_id, amount, currency, paid_at FROM payments ORDER BY paid_at"
        ):
            d = out.setdefault(r["chat_id"], {"count": 0, "total_rub": 0.0, "last_at": None, "last_plan": None})
            d["count"] += 1
            d["total_rub"] += billing.to_rub_equivalent(float(r["amount"] or 0), r["currency"])
            d["last_at"], d["last_plan"] = r["paid_at"], r["plan_id"]
        return out

    def has_paid_since(self, chat_id: int, since_iso: str) -> bool:
        return self._conn.execute(
            "SELECT 1 FROM payments WHERE chat_id = ? AND paid_at >= ? LIMIT 1", (chat_id, since_iso)
        ).fetchone() is not None

    def ai_pending_stake(self) -> float:
        return float(self._conn.execute("SELECT SUM(stake) FROM ai_bets WHERE result IS NULL").fetchone()[0] or 0.0)

    def ai_bet_exists(self, match_id: str) -> bool:
        return self._conn.execute("SELECT 1 FROM ai_bets WHERE match_id = ?", (match_id,)).fetchone() is not None

    def place_ai_bet(self, match_id: str, team_a: str, team_b: str, sport: str, league: str,
                     label: str, odds: float, confidence: str, stake: float, start_utc: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO ai_bets (match_id, team_a, team_b, sport, league, label, odds, "
            "confidence, stake, placed_at, start_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (match_id, team_a, team_b, sport, league, label, odds, confidence, stake,
             datetime.now(timezone.utc).isoformat(), start_utc),
        )
        self._conn.commit()

    def pending_ai_bets(self, started_before_iso: str) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM ai_bets WHERE result IS NULL AND start_utc < ?", (started_before_iso,)
        ).fetchall()

    def settle_ai_bet(self, match_id: str, result: str, payout: float) -> None:
        self._conn.execute(
            "UPDATE ai_bets SET result = ?, payout = ?, settled_at = ? WHERE match_id = ?",
            (result, payout, datetime.now(timezone.utc).isoformat(), match_id),
        )
        self._conn.commit()

    def ai_bets_since(self, since_iso: str, limit: int = 100) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM ai_bets WHERE placed_at >= ? ORDER BY placed_at DESC LIMIT ?", (since_iso, limit)
        ).fetchall()

    def ai_bankroll_summary(self, week_start_iso: str) -> dict:
        from bot.analysis.bankroll import START_BANKROLL

        settled = self._conn.execute("SELECT SUM(payout - stake), COUNT(*) FROM ai_bets WHERE result IS NOT NULL").fetchone()
        week = self._conn.execute(
            "SELECT SUM(payout - stake), COUNT(*) FROM ai_bets WHERE result IS NOT NULL AND placed_at >= ?",
            (week_start_iso,),
        ).fetchone()
        wins = self._conn.execute("SELECT COUNT(*) FROM ai_bets WHERE result = 'win'").fetchone()[0]
        pending = self._conn.execute("SELECT COUNT(*), SUM(stake) FROM ai_bets WHERE result IS NULL").fetchone()
        return {
            "balance": round(START_BANKROLL + (settled[0] or 0.0), 2),
            "start_bankroll": START_BANKROLL,
            "bets_settled": settled[1] or 0,
            "wins": wins,
            "losses": self._conn.execute("SELECT COUNT(*) FROM ai_bets WHERE result = 'lose'").fetchone()[0],
            "voids": self._conn.execute("SELECT COUNT(*) FROM ai_bets WHERE result = 'void'").fetchone()[0],
            "week_profit": round(week[0] or 0.0, 2),
            "week_bets": week[1] or 0,
            "pending_bets": pending[0] or 0,
            "pending_stake": round(pending[1] or 0.0, 2),
        }

    def bonus_analyses(self, chat_id: int) -> int:
        row = self._conn.execute("SELECT bonus_analyses FROM users WHERE chat_id = ?", (chat_id,)).fetchone()
        return int(row[0]) if row else 0

    def add_bonus_analyses(self, chat_id: int, n: int) -> None:
        self._conn.execute("UPDATE users SET bonus_analyses = MAX(0, bonus_analyses + ?) WHERE chat_id = ?", (n, chat_id))
        self._conn.commit()

    def add_user_win(self, chat_id: int, image_path: str, data: str) -> int:
        cur = self._conn.execute(
            "INSERT INTO user_wins (chat_id, image_path, data, created_at) VALUES (?, ?, ?, ?)",
            (chat_id, image_path, data, datetime.now(timezone.utc).isoformat()))
        self._conn.commit()
        return int(cur.lastrowid)

    def get_user_win(self, win_id: int) -> sqlite3.Row | None:
        return self._conn.execute("SELECT * FROM user_wins WHERE id = ?", (win_id,)).fetchone()

    def set_user_win_status(self, win_id: int, status: str) -> None:
        self._conn.execute("UPDATE user_wins SET status = ? WHERE id = ?", (status, win_id))
        self._conn.commit()

    def user_wins_since(self, chat_id: int, since_iso: str) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM user_wins WHERE chat_id = ? AND created_at >= ?",
                                  (chat_id, since_iso)).fetchone()[0]

    def approved_user_wins(self, limit: int = 6) -> list[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM user_wins WHERE status = 'approved' ORDER BY id DESC LIMIT ?",
                                  (limit,)).fetchall()

    def bonus_expresses(self, chat_id: int) -> int:
        row = self._conn.execute("SELECT bonus_expresses FROM users WHERE chat_id = ?", (chat_id,)).fetchone()
        return int(row[0]) if row else 0

    def add_bonus_expresses(self, chat_id: int, n: int) -> None:
        self._conn.execute("UPDATE users SET bonus_expresses = MAX(0, bonus_expresses + ?) WHERE chat_id = ?", (n, chat_id))
        self._conn.commit()

    def save_user_express(self, chat_id: int, key: str, payload: str) -> None:
        self._conn.execute(
            "INSERT INTO user_expresses (chat_id, express_key, payload, found_at) VALUES (?, ?, ?, ?)",
            (chat_id, key, payload, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def user_expresses_since(self, chat_id: int, since_iso: str) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM user_expresses WHERE chat_id = ? AND found_at >= ? ORDER BY found_at DESC",
            (chat_id, since_iso),
        ).fetchall()

    def fight_highlight_posted(self, match_id: str) -> bool:
        return self._conn.execute("SELECT 1 FROM fight_highlights WHERE match_id = ?", (match_id,)).fetchone() is not None

    def mark_fight_highlight_posted(self, match_id: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO fight_highlights (match_id, posted_at) VALUES (?, ?)",
            (match_id, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def fight_highlights_since(self, since_iso: str) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM fight_highlights WHERE posted_at >= ?", (since_iso,)).fetchone()[0]

    def set_morning_push(self, chat_id: int, on: bool) -> None:
        self._conn.execute("UPDATE users SET morning_push = ? WHERE chat_id = ?", (1 if on else 0, chat_id))
        self._conn.commit()

    def morning_push_ids(self, value: int | None) -> list[int]:
        q = "morning_push IS NULL" if value is None else f"morning_push = {int(value)}"
        return [r[0] for r in self._conn.execute(f"SELECT chat_id FROM users WHERE {q}").fetchall()]

    def funnel(self, since_iso: str, exclude: frozenset[int]) -> list[tuple[str, int]]:
        """Distinct users per step since `since_iso` (admin «Воронка», owner 2026-12-10)."""
        ex = exclude or frozenset({0})
        qm = ",".join("?" * len(ex))

        def users(action: str) -> int:
            return self._conn.execute(
                f"SELECT COUNT(DISTINCT chat_id) FROM user_activity WHERE action = ? AND created_at >= ? "
                f"AND chat_id NOT IN ({qm})", (action, since_iso, *ex)).fetchone()[0]

        paid = self._conn.execute(
            f"SELECT COUNT(DISTINCT chat_id) FROM payments WHERE paid_at >= ? AND chat_id NOT IN ({qm})",
            (since_iso, *ex)).fetchone()[0]
        new = self._conn.execute(
            f"SELECT COUNT(*) FROM (SELECT chat_id FROM user_activity WHERE chat_id NOT IN ({qm}) GROUP BY chat_id HAVING MIN(created_at) >= ?)", (*ex, since_iso)).fetchone()[0]
        return [("new", new), ("open_app", users("open_app")), ("ai_matches", users("ai_matches")),
                ("ai_analysis", users("ai_analysis")), ("paywall", users("paywall")),
                ("pay_click", users("pay_click")), ("paid", paid)]

    def log_activity(self, chat_id: int, action: str) -> None:
        self._conn.execute(
            "INSERT INTO user_activity (chat_id, action, created_at) VALUES (?, ?, ?)",
            (chat_id, action, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def activity_summary(self, since_iso: str, exclude_chat_ids: frozenset[int] = frozenset()) -> dict:
        """Admin "активность" screen (owner 2026-10-09): who actually used the app
        today and what they did most, admins excluded entirely."""
        exclude = exclude_chat_ids or frozenset({0})  # NOT IN () is invalid SQL, keep a harmless id
        qmarks = ",".join("?" * len(exclude))
        rows = self._conn.execute(
            f"SELECT action, COUNT(*), COUNT(DISTINCT chat_id) FROM user_activity "
            f"WHERE created_at >= ? AND chat_id NOT IN ({qmarks}) GROUP BY action ORDER BY COUNT(*) DESC",
            (since_iso, *exclude),
        ).fetchall()
        active_users = self._conn.execute(
            f"SELECT COUNT(DISTINCT chat_id) FROM user_activity WHERE created_at >= ? AND chat_id NOT IN ({qmarks})",
            (since_iso, *exclude),
        ).fetchone()[0]
        return {
            "active_users": active_users,
            "actions": [{"action": r[0], "count": r[1], "users": r[2]} for r in rows],
            "total_actions": sum(r[1] for r in rows),
        }

    def recent_active_users(self, since_iso: str, exclude_chat_ids: frozenset[int] = frozenset(), limit: int = 30) -> list[sqlite3.Row]:
        exclude = exclude_chat_ids or frozenset({0})
        qmarks = ",".join("?" * len(exclude))
        return self._conn.execute(
            f"SELECT chat_id, COUNT(*) AS n, MAX(created_at) AS last_at, GROUP_CONCAT(DISTINCT action) AS actions "
            f"FROM user_activity WHERE created_at >= ? AND chat_id NOT IN ({qmarks}) "
            f"GROUP BY chat_id ORDER BY last_at DESC LIMIT ?",
            (since_iso, *exclude, limit),
        ).fetchall()

    def add_ai_token_usage(self, n: int) -> int:
        self._conn.execute(
            "INSERT INTO ai_token_usage (id, total) VALUES (1, ?) "
            "ON CONFLICT(id) DO UPDATE SET total = total + excluded.total",
            (n,),
        )
        self._conn.commit()
        row = self._conn.execute("SELECT total FROM ai_token_usage WHERE id = 1").fetchone()
        return int(row[0]) if row else n

    def ai_token_usage(self) -> int:
        row = self._conn.execute("SELECT total FROM ai_token_usage WHERE id = 1").fetchone()
        return int(row[0]) if row else 0

    def reset_ai_token_usage(self) -> None:
        self._conn.execute("INSERT OR REPLACE INTO ai_token_usage (id, total) VALUES (1, 0)")
        self._conn.execute("DELETE FROM ai_budget_alerts")
        self._conn.commit()

    def get_ai_note(self, key: str) -> str:
        row = self._conn.execute("SELECT text FROM ai_notes WHERE key = ?", (key,)).fetchone()
        return row[0] if row else ""

    def set_ai_note(self, key: str, text: str) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO ai_notes (key, text, updated_at) VALUES (?, ?, ?)",
            (key, text, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def ai_recent_misses(self, since_iso: str) -> list[sqlite3.Row]:
        """Popular picks that lost (bet or predicted winner) since `since_iso` -- raw
        material for the weekly lessons pass."""
        return self._conn.execute(
            "SELECT * FROM ai_analyses WHERE popular = 1 AND start_utc >= ? "
            "AND (result = 'lose' OR winner_result = 'lose') ORDER BY start_utc DESC LIMIT 40",
            (since_iso,),
        ).fetchall()

    # --- Telegram names (admin panel) --------------------------------------------
    def save_user_name(self, chat_id: int, username: str | None, full_name: str | None) -> None:
        self._conn.execute(
            "INSERT INTO user_names (chat_id, username, full_name, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET username = excluded.username, full_name = excluded.full_name, "
            "updated_at = excluded.updated_at",
            (chat_id, username or None, full_name or None, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def user_names(self) -> dict[int, str]:
        """chat_id -> "@username · Имя" (or just the name / just the @username)."""
        out = {}
        for r in self._conn.execute("SELECT chat_id, username, full_name FROM user_names"):
            parts = [f"@{r['username']}" if r["username"] else "", r["full_name"] or ""]
            out[r["chat_id"]] = " · ".join(p for p in parts if p)
        return out

    def alert_sent(self, key: str) -> bool:
        return self._conn.execute("SELECT 1 FROM ai_budget_alerts WHERE key = ?", (key,)).fetchone() is not None

    def mark_alert_sent(self, key: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO ai_budget_alerts (key, sent_at) VALUES (?, ?)",
            (key, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def goal_score(self, event_id: str) -> tuple[int, int] | None:
        row = self._conn.execute("SELECT score1, score2 FROM goal_alerts WHERE event_id = ?", (event_id,)).fetchone()
        return (row[0], row[1]) if row else None

    def set_goal_score(self, event_id: str, s1: int, s2: int) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO goal_alerts (event_id, score1, score2, updated_at) VALUES (?, ?, ?, ?)",
            (event_id, s1, s2, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def team_logo(self, name: str, sport: str) -> str | None:
        """Crest URL, '' if looked up and not found, None if never looked up."""
        row = self._conn.execute("SELECT url FROM team_logos WHERE name = ? AND sport = ?", (name, sport)).fetchone()
        return row[0] if row else None

    def save_team_logo(self, name: str, sport: str, url: str) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO team_logos (name, sport, url, checked_at) VALUES (?, ?, ?, ?)",
            (name, sport, url, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def set_ai_winner_result(self, match_id: str, result: str) -> None:
        self._conn.execute("UPDATE ai_analyses SET winner_result = ? WHERE match_id = ?", (result, match_id))
        self._conn.commit()

    def ai_winner_unscored(self) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM ai_analyses WHERE winner_result IS NULL AND score IS NOT NULL AND score != ''"
        ).fetchall()

    def ai_winner_rate(self) -> dict:
        """Hit rate overall and per sport (popular matches only) -- see _STAT_HIT_SQL
        for what counts as a hit (win pick -> predicted winner; totals pick -> the
        total itself)."""
        hit = self._STAT_HIT_SQL
        rows = self._conn.execute(
            f"SELECT sport, SUM({hit} = 'win'), COUNT(*) FROM ai_analyses "
            f"WHERE {hit} IN ('win','lose') AND popular = 1 GROUP BY sport"
        ).fetchall()
        by_sport = {r[0]: {"wins": int(r[1] or 0), "total": int(r[2])} for r in rows}
        return {"wins": sum(v["wins"] for v in by_sport.values()),
                "total": sum(v["total"] for v in by_sport.values()), "by_sport": by_sport}

    def ai_analyses_between(self, start_from_iso: str, start_to_iso: str) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM ai_analyses WHERE start_utc >= ? AND start_utc < ? ORDER BY start_utc",
            (start_from_iso, start_to_iso),
        ).fetchall()

    def ai_recent_settled(self, limit: int = 20) -> list[sqlite3.Row]:
        hit = self._STAT_HIT_SQL
        return self._conn.execute(
            f"SELECT * FROM ai_analyses WHERE {hit} IN ('win','lose') AND popular = 1 "
            f"ORDER BY start_utc DESC LIMIT ?", (limit,)
        ).fetchall()

    def ai_admin_stats(self, day: str) -> dict:
        total = self._conn.execute("SELECT COUNT(*) FROM ai_analyses").fetchone()[0]
        today_uses = self._conn.execute("SELECT COUNT(*), COUNT(DISTINCT chat_id) FROM ai_usage WHERE day = ?", (day,)).fetchone()
        all_uses = self._conn.execute("SELECT COUNT(*), COUNT(DISTINCT chat_id) FROM ai_usage").fetchone()
        return {"analyses_total": total, "uses_today": today_uses[0], "users_today": today_uses[1],
                "uses_total": all_uses[0], "users_total": all_uses[1]}

    def express_sent(self, key: str) -> bool:
        return self._conn.execute("SELECT 1 FROM sent_expresses WHERE express_key = ?", (key,)).fetchone() is not None

    def mark_express_sent(self, key: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO sent_expresses (express_key, sent_at) VALUES (?, ?)",
            (key, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def expresses_sent_since(self, since_iso: str) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM sent_expresses WHERE sent_at >= ?", (since_iso,)).fetchone()[0]

    def recent_sent_expresses(self, limit: int = 30) -> list[sqlite3.Row]:
        """Daily auto-built expresses pushed out to users (bot/analysis/picks.py's
        push_new_expresses) -- for the admin "прошлые экспрессы" screen. Only
        express_key + sent_at are stored here; the caller rebuilds each leg from
        express_key's match ids via get_ai_analysis."""
        return self._conn.execute(
            "SELECT * FROM sent_expresses ORDER BY sent_at DESC LIMIT ?", (limit,)
        ).fetchall()

    def recent_user_expresses(self, limit: int = 30) -> list[sqlite3.Row]:
        """Expresses a user actually found with the «Найти экспресс» button, across ALL
        users -- for the admin "прошлые экспрессы" screen (unlike user_expresses_since,
        not scoped to one chat_id)."""
        return self._conn.execute(
            "SELECT * FROM user_expresses ORDER BY found_at DESC LIMIT ?", (limit,)
        ).fetchall()

    def ai_usage_matches(self, chat_id: int) -> set[str]:
        """Every match this user ever opened an analysis of -- their «Готовые прогнозы»."""
        return {r[0] for r in self._conn.execute("SELECT match_id FROM ai_usage WHERE chat_id = ?", (chat_id,))}

    def ai_usage_today(self, chat_id: int, day: str) -> set[str]:
        rows = self._conn.execute("SELECT match_id FROM ai_usage WHERE chat_id = ? AND day = ?", (chat_id, day)).fetchall()
        return {r[0] for r in rows}

    def record_ai_usage(self, chat_id: int, day: str, match_id: str) -> None:
        self._conn.execute("INSERT OR IGNORE INTO ai_usage (chat_id, day, match_id) VALUES (?, ?, ?)", (chat_id, day, match_id))
        self._conn.commit()

    def news_already_posted(self, source_url: str) -> bool:
        return self._conn.execute("SELECT 1 FROM news_posts WHERE source_url = ?", (source_url,)).fetchone() is not None

    def record_news_post(self, source_url: str, title: str, published: bool = False) -> None:
        """Every considered source URL lands here (so it's never re-picked); published
        marks the ones that actually went out."""
        self._conn.execute(
            "INSERT OR REPLACE INTO news_posts (source_url, title, posted_at, published) VALUES (?, ?, ?, ?)",
            (source_url, title, datetime.now(timezone.utc).isoformat(), int(published)),
        )
        self._conn.commit()

    def recent_news_titles(self, limit: int = 40) -> list[str]:
        rows = self._conn.execute(
            "SELECT title FROM news_posts WHERE published = 1 ORDER BY posted_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [r[0] for r in rows]

    def news_posts_since(self, since_iso: str) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM news_posts WHERE published = 1 AND posted_at >= ?", (since_iso,)
        ).fetchone()[0]

    def record_payment(
        self, chat_id: int, plan_id: str, provider: str, amount: float, currency: str, telegram_charge_id: str
    ) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO payments "
            "(chat_id, plan_id, provider, amount, currency, telegram_charge_id, paid_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (chat_id, plan_id, provider, amount, currency, telegram_charge_id, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def has_payment(self, telegram_charge_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM payments WHERE telegram_charge_id = ?", (telegram_charge_id,)
        ).fetchone()
        return row is not None

    def set_bankroll(self, chat_id: int, bankroll: float) -> None:
        self._conn.execute("UPDATE users SET bankroll = ? WHERE chat_id = ?", (bankroll, chat_id))
        self._conn.commit()

    def set_min_profit_pct(self, chat_id: int, pct: float) -> None:
        self._conn.execute(
            "UPDATE users SET min_profit_pct = ? WHERE chat_id = ?", (pct, chat_id)
        )
        self._conn.commit()

    def set_watched_games(self, chat_id: int, games: list[str]) -> None:
        self._conn.execute(
            "UPDATE users SET watched_games = ? WHERE chat_id = ?",
            (",".join(games), chat_id),
        )
        self._conn.commit()

    def start_vilki(self, chat_id: int, days: int) -> str:
        """Turn vilka notifications on for `days` days; returns the expiry (ISO)."""
        until = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
        self._conn.execute("UPDATE users SET is_active = 1, vilki_until = ? WHERE chat_id = ?", (until, chat_id))
        self._conn.commit()
        return until

    def stop_vilki(self, chat_id: int) -> None:
        self._conn.execute("UPDATE users SET is_active = 0, vilki_until = NULL WHERE chat_id = ?", (chat_id,))
        self._conn.commit()

    def expire_vilki(self, now_iso: str) -> list[int]:
        """Switch off every user whose vilka run has ended; returns their chat_ids."""
        rows = self._conn.execute(
            "SELECT chat_id FROM users WHERE is_active = 1 AND vilki_until IS NOT NULL AND vilki_until <= ?", (now_iso,)
        ).fetchall()
        ids = [r[0] for r in rows]
        if ids:
            self._conn.executemany("UPDATE users SET is_active = 0, vilki_until = NULL WHERE chat_id = ?", [(i,) for i in ids])
            self._conn.commit()
        return ids

    def set_active(self, chat_id: int, is_active: bool) -> None:
        self._conn.execute(
            "UPDATE users SET is_active = ? WHERE chat_id = ?", (int(is_active), chat_id)
        )
        self._conn.commit()

    def set_muted(self, chat_id: int, muted: bool) -> None:
        self._conn.execute("UPDATE users SET muted = ? WHERE chat_id = ?", (int(muted), chat_id))
        self._conn.commit()

    def set_language(self, chat_id: int, language: str) -> None:
        self._conn.execute("UPDATE users SET language = ? WHERE chat_id = ?", (language, chat_id))
        self._conn.commit()

    def set_lang_chosen(self, chat_id: int) -> None:
        self._conn.execute("UPDATE users SET lang_chosen = 1 WHERE chat_id = ?", (chat_id,))
        self._conn.commit()

    def set_keyboard_reattached_at(self, chat_id: int, when: str) -> None:
        self._conn.execute("UPDATE users SET keyboard_reattached_at = ? WHERE chat_id = ?", (when, chat_id))
        self._conn.commit()

    def _todays_seen_vilki(self, chat_id: int, today: str) -> list[str]:
        row = self._conn.execute(
            "SELECT daily_vilki_date, daily_vilki_seen FROM users WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        if row is None or row["daily_vilki_date"] != today:
            return []
        return [k for k in (row["daily_vilki_seen"] or "").split(",") if k]

    def get_daily_vilki_seen_count(self, chat_id: int, today: str) -> int:
        """Read-only -- for showing "N/limit today" without consuming a slot (dashboard/
        search headers)."""
        return len(self._todays_seen_vilki(chat_id, today))

    def register_daily_vilki_view(self, chat_id: int, match_key: str, today: str, limit: int) -> bool:
        """Free-tier daily cap on distinct vilki (see billing.FREE_DAILY_VILKI_LIMIT):
        returns whether `match_key` may be shown to this user today. Showing the SAME
        match again today is always free (doesn't consume another slot) -- only a
        genuinely new opportunity counts against `limit`. Callers with full access
        (billing.has_access) should never call this at all, not pass a huge limit."""
        seen = self._todays_seen_vilki(chat_id, today)
        if match_key in seen:
            return True
        if len(seen) >= limit:
            return False
        seen.append(match_key)
        self._conn.execute(
            "UPDATE users SET daily_vilki_date = ?, daily_vilki_seen = ? WHERE chat_id = ?",
            (today, ",".join(seen), chat_id),
        )
        self._conn.commit()
        return True

    def set_time_horizons(self, chat_id: int, days: list[int]) -> None:
        self._conn.execute(
            "UPDATE users SET time_horizons = ? WHERE chat_id = ?",
            (",".join(str(d) for d in days), chat_id),
        )
        self._conn.commit()

    def credit_referral_balance(self, chat_id: int, amount_rub: float) -> None:
        self._conn.execute(
            "UPDATE users SET referral_balance_rub = referral_balance_rub + ? WHERE chat_id = ?",
            (amount_rub, chat_id),
        )
        self._conn.commit()

    def consume_referral_balance(self, chat_id: int, amount_rub: float) -> None:
        self._conn.execute(
            "UPDATE users SET referral_balance_rub = MAX(0, referral_balance_rub - ?) WHERE chat_id = ?",
            (amount_rub, chat_id),
        )
        self._conn.commit()

    def count_referrals(self, chat_id: int) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS c FROM users WHERE referred_by = ?", (chat_id,)).fetchone()
        return row["c"]

    def set_menu_message_id(self, chat_id: int, message_id: int | None) -> None:
        self._conn.execute(
            "UPDATE users SET menu_message_id = ? WHERE chat_id = ?", (message_id, chat_id)
        )
        self._conn.commit()

    def get_user(self, chat_id: int) -> UserSettings | None:
        row = self._conn.execute("SELECT * FROM users WHERE chat_id = ?", (chat_id,)).fetchone()
        if row is None:
            return None
        return _row_to_user(row)

    def get_active_users(self) -> list[UserSettings]:
        rows = self._conn.execute("SELECT * FROM users WHERE is_active = 1").fetchall()
        return [_row_to_user(r) for r in rows]

    def any_vilki_active(self) -> bool:
        """True while at least one user has vilka search switched on -- lets the monitor
        loop skip its (CPU- and request-heavy) fetch cycle entirely when nobody's
        looking (owner 2026-10-05: "никто их не ищет -- не запускай поиск, экономь
        ресурсы"). is_active is exactly this on/off switch (bot/handlers/commands.py's
        pause button, /api/vilki/start -- not a generic "user exists" flag)."""
        return self._conn.execute("SELECT 1 FROM users WHERE is_active = 1 LIMIT 1").fetchone() is not None

    def get_all_users(self) -> list[UserSettings]:
        """Unlike get_active_users, includes users who paused notifications -- used for
        things that are account-level rather than a notification preference, e.g. the
        expiry reminder: a paused user's subscription still runs out either way."""
        rows = self._conn.execute("SELECT * FROM users").fetchall()
        return [_row_to_user(r) for r in rows]

    def get_recent_users(self, limit: int = 10) -> list[UserSettings]:
        rows = self._conn.execute(
            "SELECT * FROM users ORDER BY trial_started_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_user(r) for r in rows]

    def get_acquisition_source_counts(self) -> list[dict]:
        """Signup counts grouped by acquisition_source (see upsert_user) -- lets a paid
        post/campaign tagged via a distinct t.me/<bot>?start=<tag> link be measured
        against the others. Rows with no tag (organic /start, or a numeric referral
        link) are grouped under source=None, sorted last."""
        rows = self._conn.execute(
            "SELECT acquisition_source, COUNT(*) AS c FROM users "
            "GROUP BY acquisition_source ORDER BY acquisition_source IS NULL, c DESC"
        ).fetchall()
        return [{"source": r["acquisition_source"], "count": r["c"]} for r in rows]

    def get_payments_summary(self) -> list[dict]:
        """One row per (provider, currency) pair actually seen in payments -- e.g.
        stars/XTR, yookassa/RUB, cryptobot/USDT -- with a count and the raw summed
        amount in that currency (converting to a common unit is the caller's job, see
        bot/core/billing.py's to_rub_equivalent)."""
        rows = self._conn.execute(
            "SELECT provider, currency, COUNT(*) AS c, SUM(amount) AS total "
            "FROM payments GROUP BY provider, currency ORDER BY total DESC"
        ).fetchall()
        return [{"provider": r["provider"], "currency": r["currency"], "count": r["c"], "total": r["total"]} for r in rows]

    def get_showcase_state(self) -> tuple[str | None, str | None]:
        """(last_key, last_posted_at_iso) -- persisted so a process restart (a deploy,
        which happens often) doesn't reset the showcase throttle/dedup in memory and
        cause an immediate repost of whatever's currently the best find. Confirmed live
        2026-08-29: that in-memory-only version reposted the same match repeatedly across
        a string of same-day deploys."""
        row = self._conn.execute("SELECT last_key, last_posted_at FROM showcase_state WHERE id = 1").fetchone()
        return (row["last_key"], row["last_posted_at"]) if row else (None, None)

    def set_showcase_state(self, last_key: str, last_posted_at_iso: str) -> None:
        self._conn.execute(
            "INSERT INTO showcase_state (id, last_key, last_posted_at) VALUES (1, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET last_key = excluded.last_key, last_posted_at = excluded.last_posted_at",
            (last_key, last_posted_at_iso),
        )
        self._conn.commit()

    def record_showcase_post(self, chat_id: int, message_id: int, showcase_key: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO showcase_posts (chat_id, message_id, showcase_key, posted_at) VALUES (?, ?, ?, ?)",
            (chat_id, message_id, showcase_key, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def find_duplicate_showcase_posts(self, lookback_hours: int = 72) -> list[tuple[int, int]]:
        """[(chat_id, message_id), ...] for every showcase post that shares a showcase_key
        with an earlier one within the lookback window -- i.e. every duplicate except the
        first (kept) copy. A safety net on top of set_showcase_state's in-the-loop dedup,
        for a periodic cleanup pass (see run_monitor_loop's showcase-cleanup check)."""
        since = (datetime.now(timezone.utc) - timedelta(hours=lookback_hours)).isoformat()
        rows = self._conn.execute(
            "SELECT chat_id, message_id, showcase_key, posted_at FROM showcase_posts "
            "WHERE posted_at >= ? ORDER BY showcase_key, posted_at ASC",
            (since,),
        ).fetchall()
        seen_keys: set[str] = set()
        duplicates: list[tuple[int, int]] = []
        for row in rows:
            if row["showcase_key"] in seen_keys:
                duplicates.append((row["chat_id"], row["message_id"]))
            else:
                seen_keys.add(row["showcase_key"])
        return duplicates

    def delete_showcase_posts(self, chat_id: int, message_ids: list[int]) -> None:
        self._conn.executemany(
            "DELETE FROM showcase_posts WHERE chat_id = ? AND message_id = ?",
            [(chat_id, mid) for mid in message_ids],
        )
        self._conn.commit()

    def set_expiry_reminder_sent(self, chat_id: int, access_end_iso: str) -> None:
        self._conn.execute(
            "UPDATE users SET expiry_reminder_sent_for = ? WHERE chat_id = ?", (access_end_iso, chat_id)
        )
        self._conn.commit()

    def set_last_analysis_date(self, chat_id: int, date_str: str) -> None:
        self._conn.execute(
            "UPDATE users SET last_analysis_date = ? WHERE chat_id = ?", (date_str, chat_id)
        )
        self._conn.commit()

    def has_analyzed_today(self, chat_id: int, team_a: str, team_b: str, today: str) -> bool:
        """The 1/day quota on /api/analysis (bot/webapp/api.py) is per-match, not a
        single flag for the whole user -- analysing one popular match must not lock the
        other two shown the same day."""
        row = self._conn.execute(
            "SELECT 1 FROM match_analysis_uses WHERE chat_id = ? AND team_a = ? AND team_b = ? AND used_on = ?",
            (chat_id, team_a, team_b, today),
        ).fetchone()
        return row is not None

    def record_analysis_use(self, chat_id: int, team_a: str, team_b: str, today: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO match_analysis_uses (chat_id, team_a, team_b, used_on) VALUES (?, ?, ?, ?)",
            (chat_id, team_a, team_b, today),
        )
        self._conn.commit()

    def set_allowed_bookmakers(self, chat_id: int, bookmakers: list[str]) -> None:
        self._conn.execute(
            "UPDATE users SET allowed_bookmakers = ? WHERE chat_id = ?", (",".join(bookmakers), chat_id)
        )
        self._conn.commit()

    def has_seen_opportunity(self, fixture_id: str, bookmakers_hash: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM seen_opportunities WHERE fixture_id = ? AND bookmakers_hash = ?",
            (fixture_id, bookmakers_hash),
        ).fetchone()
        return row is not None

    def mark_opportunity_seen(self, fixture_id: str, bookmakers_hash: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO seen_opportunities (fixture_id, bookmakers_hash, notified_at) "
            "VALUES (?, ?, ?)",
            (fixture_id, bookmakers_hash, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def log_opportunity(self, profit_pct: float) -> None:
        """One row per genuinely new arbitrage opportunity (call this alongside
        mark_opportunity_seen, which already guarantees "once per unique opportunity"
        regardless of how many users end up notified) -- feeds the stats screen."""
        self._conn.execute(
            "INSERT INTO opportunity_log (found_at, profit_pct) VALUES (?, ?)",
            (datetime.now(timezone.utc).isoformat(), profit_pct),
        )
        self._conn.commit()

    def get_opportunity_stats(self) -> dict:
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        today = self._conn.execute(
            "SELECT COUNT(*) AS c, AVG(profit_pct) AS avg_p, MAX(profit_pct) AS max_p "
            "FROM opportunity_log WHERE found_at >= ?",
            (today_start,),
        ).fetchone()
        alltime = self._conn.execute(
            "SELECT COUNT(*) AS c, AVG(profit_pct) AS avg_p FROM opportunity_log"
        ).fetchone()
        return {
            "today_count": today["c"],
            "today_avg_profit": today["avg_p"] or 0.0,
            "today_best_profit": today["max_p"] or 0.0,
            "alltime_count": alltime["c"],
            "alltime_avg_profit": alltime["avg_p"] or 0.0,
        }

    def record_support_message(self, admin_chat_id: int, admin_message_id: int, user_chat_id: int) -> None:
        """Remembers which user a message forwarded into an admin's chat came from, so a
        plain Telegram reply to it (see get_support_message_user) can be relayed back."""
        self._conn.execute(
            "INSERT OR REPLACE INTO support_messages (admin_chat_id, admin_message_id, user_chat_id, created_at) "
            "VALUES (?, ?, ?, ?)",
            (admin_chat_id, admin_message_id, user_chat_id, datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()

    def get_support_message_user(self, admin_chat_id: int, admin_message_id: int) -> int | None:
        row = self._conn.execute(
            "SELECT user_chat_id FROM support_messages WHERE admin_chat_id = ? AND admin_message_id = ?",
            (admin_chat_id, admin_message_id),
        ).fetchone()
        return row["user_chat_id"] if row else None

    def close(self) -> None:
        self._conn.close()


def _row_to_user(row: sqlite3.Row) -> UserSettings:
    return UserSettings(
        chat_id=row["chat_id"],
        bankroll=row["bankroll"],
        min_profit_pct=row["min_profit_pct"],
        watched_games=row["watched_games"].split(","),
        is_active=bool(row["is_active"]),
        menu_message_id=row["menu_message_id"],
        trial_started_at=row["trial_started_at"],
        subscription_expires_at=row["subscription_expires_at"],
        time_horizons=[int(d) for d in row["time_horizons"].split(",")],
        referred_by=row["referred_by"],
        referral_balance_rub=row["referral_balance_rub"],
        expiry_reminder_sent_for=row["expiry_reminder_sent_for"],
        allowed_bookmakers=[b for b in row["allowed_bookmakers"].split(",") if b],
        muted=bool(row["muted"]),
        last_analysis_date=row["last_analysis_date"],
        acquisition_source=row["acquisition_source"],
        language=row["language"] or "ru",
        lang_chosen=bool(row["lang_chosen"]),
        keyboard_reattached_at=row["keyboard_reattached_at"],
        vilki_until=row["vilki_until"],
    )


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value)
