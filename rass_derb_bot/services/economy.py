"""Anti-exploit Credits/Coins economy, daily streaks, activity XP, and transfers."""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import aiosqlite

MIN_ACCOUNT_AGE_DAYS = 7
DAILY_COOLDOWN_HOURS = 24
DAILY_STREAK_RESET_HOURS = 48
DAILY_BASE_MIN = 120
DAILY_BASE_MAX = 220
DAILY_STREAK_BONUS = 25
MAX_STREAK_DAYS = 7

CHAT_COOLDOWN_SECONDS = 60
CHAT_MIN_LENGTH = 10
CHAT_DAILY_CAP = 300
CHAT_REWARD_MIN = 6
CHAT_REWARD_MAX = 14
CHAT_XP_MIN = 10
CHAT_XP_MAX = 20
LEVEL_UP_BONUS = 50

TRANSFER_MIN = 50
TRANSFER_TAX_RATE = 0.05  # 5% anti-inflation tax


def _db_path() -> Path:
    return Path("rass_derb.db").resolve()


def xp_for_next_level(level: int) -> int:
    """XP required to advance from `level` to `level + 1`."""
    return max(100, level * 100)


async def ensure_economy_tables(db: aiosqlite.Connection | None = None) -> None:
    """Create economy tables if they do not exist."""
    close_after = False
    if db is None:
        db = await aiosqlite.connect(_db_path())
        close_after = True
    try:
        await db.executescript(
            """
            CREATE TABLE IF NOT EXISTS economy_users (
                user_id INTEGER PRIMARY KEY,
                balance INTEGER NOT NULL DEFAULT 0,
                total_earned INTEGER NOT NULL DEFAULT 0,
                total_spent INTEGER NOT NULL DEFAULT 0,
                daily_streak INTEGER NOT NULL DEFAULT 0,
                last_daily_at TEXT,
                chat_earned_today INTEGER NOT NULL DEFAULT 0,
                chat_earned_date TEXT,
                last_chat_reward_at TEXT,
                xp INTEGER NOT NULL DEFAULT 0,
                level INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS economy_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER,
                receiver_id INTEGER NOT NULL,
                amount INTEGER NOT NULL,
                tax INTEGER NOT NULL DEFAULT 0,
                tx_type TEXT NOT NULL,
                guild_id INTEGER,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE INDEX IF NOT EXISTS economy_users_balance_idx
                ON economy_users (balance DESC, level DESC);
            """
        )
        await db.commit()
    finally:
        if close_after:
            await db.close()


async def get_user_profile(user_id: int) -> dict[str, Any]:
    """Fetch or initialize a user's economy profile and global rank."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        await ensure_economy_tables(db)
        await db.execute(
            "INSERT OR IGNORE INTO economy_users (user_id) VALUES (?)",
            (user_id,),
        )
        await db.commit()

        async with db.execute(
            "SELECT * FROM economy_users WHERE user_id = ?",
            (user_id,),
        ) as cursor:
            row = await cursor.fetchone()
        assert row is not None
        profile = dict(row)

        async with db.execute(
            "SELECT COUNT(*) + 1 AS rank FROM economy_users WHERE balance > ?",
            (profile["balance"],),
        ) as cursor:
            rank_row = await cursor.fetchone()
        profile["rank"] = int(rank_row["rank"]) if rank_row else 1
        return profile


async def claim_daily(user_id: int, guild_id: int | None) -> dict[str, Any]:
    """Claim daily coins with 24h cooldown and 7-day streak bonus."""
    now = datetime.now(timezone.utc)
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        await ensure_economy_tables(db)
        await db.execute(
            "INSERT OR IGNORE INTO economy_users (user_id) VALUES (?)",
            (user_id,),
        )

        async with db.execute(
            "SELECT balance, total_earned, daily_streak, last_daily_at FROM economy_users WHERE user_id = ?",
            (user_id,),
        ) as cursor:
            row = await cursor.fetchone()
        assert row is not None

        last_daily_raw = row["last_daily_at"]
        streak = int(row["daily_streak"] or 0)

        if last_daily_raw:
            last_dt = datetime.fromisoformat(last_daily_raw)
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            next_claim_dt = last_dt + timedelta(hours=DAILY_COOLDOWN_HOURS)
            if now < next_claim_dt:
                return {
                    "ok": False,
                    "reason": "cooldown",
                    "next_claim_ts": int(next_claim_dt.timestamp()),
                }
            if now - last_dt <= timedelta(hours=DAILY_STREAK_RESET_HOURS):
                streak = min(MAX_STREAK_DAYS, streak + 1)
            else:
                streak = 1
        else:
            streak = 1

        base = random.randint(DAILY_BASE_MIN, DAILY_BASE_MAX)
        streak_bonus = (streak - 1) * DAILY_STREAK_BONUS
        total_reward = base + streak_bonus
        new_balance = int(row["balance"]) + total_reward

        await db.execute(
            """
            UPDATE economy_users
            SET balance = balance + ?,
                total_earned = total_earned + ?,
                daily_streak = ?,
                last_daily_at = ?
            WHERE user_id = ?
            """,
            (total_reward, total_reward, streak, now.isoformat(), user_id),
        )
        await db.execute(
            """
            INSERT INTO economy_transactions (sender_id, receiver_id, amount, tax, tx_type, guild_id)
            VALUES (NULL, ?, ?, 0, 'daily', ?)
            """,
            (user_id, total_reward, guild_id),
        )
        await db.commit()

        return {
            "ok": True,
            "base": base,
            "streak_bonus": streak_bonus,
            "total_reward": total_reward,
            "streak": streak,
            "balance": new_balance,
        }


async def award_chat_activity(user_id: int, guild_id: int) -> dict[str, Any] | None:
    """Award chat coins + XP subject to cooldown and daily cap. Returns level-up info if leveled up."""
    now = datetime.now(timezone.utc)
    today_str = now.strftime("%Y-%m-%d")

    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        await ensure_economy_tables(db)
        await db.execute(
            "INSERT OR IGNORE INTO economy_users (user_id) VALUES (?)",
            (user_id,),
        )

        async with db.execute(
            """
            SELECT balance, chat_earned_today, chat_earned_date, last_chat_reward_at, xp, level
            FROM economy_users WHERE user_id = ?
            """,
            (user_id,),
        ) as cursor:
            row = await cursor.fetchone()
        assert row is not None

        last_chat_raw = row["last_chat_reward_at"]
        if last_chat_raw:
            last_dt = datetime.fromisoformat(last_chat_raw)
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            if (now - last_dt).total_seconds() < CHAT_COOLDOWN_SECONDS:
                return None

        earned_today = int(row["chat_earned_today"] or 0)
        if row["chat_earned_date"] != today_str:
            earned_today = 0

        xp_gain = random.randint(CHAT_XP_MIN, CHAT_XP_MAX)
        coin_gain = 0
        if earned_today < CHAT_DAILY_CAP:
            coin_gain = min(
                random.randint(CHAT_REWARD_MIN, CHAT_REWARD_MAX),
                CHAT_DAILY_CAP - earned_today,
            )

        xp = int(row["xp"] or 0) + xp_gain
        level = int(row["level"] or 1)
        leveled_up = False
        while xp >= xp_for_next_level(level):
            xp -= xp_for_next_level(level)
            level += 1
            leveled_up = True

        total_coins = coin_gain + (LEVEL_UP_BONUS if leveled_up else 0)

        await db.execute(
            """
            UPDATE economy_users
            SET balance = balance + ?,
                total_earned = total_earned + ?,
                chat_earned_today = ?,
                chat_earned_date = ?,
                last_chat_reward_at = ?,
                xp = ?,
                level = ?
            WHERE user_id = ?
            """,
            (
                total_coins,
                total_coins,
                earned_today + coin_gain,
                today_str,
                now.isoformat(),
                xp,
                level,
                user_id,
            ),
        )
        if total_coins > 0:
            await db.execute(
                """
                INSERT INTO economy_transactions (sender_id, receiver_id, amount, tax, tx_type, guild_id)
                VALUES (NULL, ?, ?, 0, 'chat', ?)
                """,
                (user_id, total_coins, guild_id),
            )
        await db.commit()

        if leveled_up:
            return {"leveled_up": True, "level": level, "bonus": LEVEL_UP_BONUS}
        return None


async def transfer_coins(
    sender_id: int,
    receiver_id: int,
    amount: int,
    guild_id: int | None,
) -> dict[str, Any]:
    """Transfer coins between users with a 5% anti-inflation tax."""
    if sender_id == receiver_id:
        return {"ok": False, "error": "You cannot transfer coins to yourself."}
    if amount < TRANSFER_MIN:
        return {"ok": False, "error": f"Minimum transfer amount is **{TRANSFER_MIN:,}** coins."}

    tax = max(1, math.ceil(amount * TRANSFER_TAX_RATE))
    net_amount = amount - tax

    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        await ensure_economy_tables(db)
        await db.execute("INSERT OR IGNORE INTO economy_users (user_id) VALUES (?)", (sender_id,))
        await db.execute("INSERT OR IGNORE INTO economy_users (user_id) VALUES (?)", (receiver_id,))

        async with db.execute(
            "SELECT balance FROM economy_users WHERE user_id = ?",
            (sender_id,),
        ) as cursor:
            row = await cursor.fetchone()
        sender_bal = int(row["balance"]) if row else 0

        if sender_bal < amount:
            return {
                "ok": False,
                "error": f"Insufficient balance. You have **{sender_bal:,}** coins.",
            }

        await db.execute(
            "UPDATE economy_users SET balance = balance - ?, total_spent = total_spent + ? WHERE user_id = ?",
            (amount, amount, sender_id),
        )
        await db.execute(
            "UPDATE economy_users SET balance = balance + ?, total_earned = total_earned + ? WHERE user_id = ?",
            (net_amount, net_amount, receiver_id),
        )
        await db.execute(
            """
            INSERT INTO economy_transactions (sender_id, receiver_id, amount, tax, tx_type, guild_id)
            VALUES (?, ?, ?, ?, 'transfer', ?)
            """,
            (sender_id, receiver_id, net_amount, tax, guild_id),
        )
        await db.commit()

        return {
            "ok": True,
            "sent": amount,
            "tax": tax,
            "received": net_amount,
            "sender_balance": sender_bal - amount,
        }


async def admin_adjust_coins(
    target_id: int,
    delta: int,
    guild_id: int | None,
) -> int:
    """Add or remove coins for a user (owner-only). Returns new balance."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        await ensure_economy_tables(db)
        await db.execute("INSERT OR IGNORE INTO economy_users (user_id) VALUES (?)", (target_id,))

        async with db.execute(
            "SELECT balance FROM economy_users WHERE user_id = ?",
            (target_id,),
        ) as cursor:
            row = await cursor.fetchone()
        current = int(row["balance"]) if row else 0
        new_bal = max(0, current + delta)

        await db.execute(
            "UPDATE economy_users SET balance = ?, total_earned = total_earned + ? WHERE user_id = ?",
            (new_bal, max(0, delta), target_id),
        )
        await db.execute(
            """
            INSERT INTO economy_transactions (sender_id, receiver_id, amount, tax, tx_type, guild_id)
            VALUES (NULL, ?, ?, 0, 'admin_grant', ?)
            """,
            (target_id, delta, guild_id),
        )
        await db.commit()
        return new_bal


async def get_leaderboard(limit: int = 10, member_ids: set[int] | None = None) -> list[dict[str, Any]]:
    """Return top users by balance (filtered to guild members if `member_ids` provided)."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        await ensure_economy_tables(db)
        async with db.execute(
            "SELECT user_id, balance, level, daily_streak FROM economy_users "
            "WHERE balance > 0 ORDER BY balance DESC, level DESC LIMIT 200"
        ) as cursor:
            rows = await cursor.fetchall()

    results: list[dict[str, Any]] = []
    for r in rows:
        uid = int(r["user_id"])
        if member_ids is not None and uid not in member_ids:
            continue
        results.append(dict(r))
        if len(results) >= limit:
            break
    return results
