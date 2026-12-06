"""Server-level Premium subscription management and access gating."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import aiosqlite
import discord

from rass_derb_bot.emojis import (
    E_BATTLE_ROYALE,
    E_CROSS,
    E_MENTION,
    E_PUBGM_ESPORTS,
    E_TROPHY,
)

OWNER_USER_ID = 922592319826427955
OFFICIAL_PREMIUM_GUILDS: frozenset[int] = frozenset(
    {
        1337374824862842890,  # Esports PUBG MOBILE MEA
    }
)
BRAND_COLOR = 0x00AEFF
GOLD_COLOR = 0xF1C40F
LOCK_COLOR = 0xE74C3C


def _db_path() -> Path:
    return Path("rass_derb.db").resolve()


async def ensure_premium_tables(db: aiosqlite.Connection | None = None) -> None:
    """Ensure the premium_guilds table exists in SQLite."""
    close_after = False
    if db is None:
        db = await aiosqlite.connect(_db_path())
        close_after = True
    try:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS premium_guilds (
                guild_id INTEGER PRIMARY KEY,
                plan TEXT NOT NULL DEFAULT 'Pro Esports',
                granted_by INTEGER NOT NULL,
                granted_at TEXT NOT NULL,
                expires_at TEXT,
                note TEXT DEFAULT ''
            )
            """
        )
        await db.commit()
    finally:
        if close_after:
            await db.close()


async def get_guild_premium_status(guild_id: int | None) -> dict[str, Any]:
    """Return premium status details for a guild."""
    if guild_id is None:
        return {"active": False, "official": False, "plan": "Free", "expires_at": None}

    if guild_id in OFFICIAL_PREMIUM_GUILDS:
        return {
            "active": True,
            "official": True,
            "plan": "Official Partner (Lifetime)",
            "expires_at": None,
            "note": "Official Esports PUBG MOBILE MEA Server",
        }

    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        await ensure_premium_tables(db)
        async with db.execute(
            "SELECT guild_id, plan, granted_by, granted_at, expires_at, note "
            "FROM premium_guilds WHERE guild_id = ?",
            (guild_id,),
        ) as cursor:
            row = await cursor.fetchone()

    if row is None:
        return {"active": False, "official": False, "plan": "Free", "expires_at": None}

    expires_at = row["expires_at"]
    if expires_at:
        try:
            exp_dt = datetime.fromisoformat(expires_at)
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if exp_dt <= datetime.now(timezone.utc):
                return {
                    "active": False,
                    "official": False,
                    "plan": "Expired",
                    "expires_at": expires_at,
                }
        except ValueError:
            pass

    return {
        "active": True,
        "official": False,
        "plan": row["plan"],
        "expires_at": expires_at,
        "granted_at": row["granted_at"],
        "note": row["note"] or "",
    }


async def grant_guild_premium(
    guild_id: int,
    granted_by: int,
    days: int = 30,
    plan: str = "Pro Esports",
    note: str = "",
) -> dict[str, Any]:
    """Grant or extend Premium access for a guild (days <= 0 means Lifetime)."""
    now = datetime.now(timezone.utc)
    expires_at = None if days <= 0 else (now + timedelta(days=days)).isoformat()

    async with aiosqlite.connect(_db_path()) as db:
        await ensure_premium_tables(db)
        await db.execute(
            """
            INSERT INTO premium_guilds (guild_id, plan, granted_by, granted_at, expires_at, note)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                plan = excluded.plan,
                granted_by = excluded.granted_by,
                granted_at = excluded.granted_at,
                expires_at = excluded.expires_at,
                note = excluded.note
            """,
            (guild_id, plan, granted_by, now.isoformat(), expires_at, note),
        )
        await db.commit()

    return {
        "guild_id": guild_id,
        "plan": plan,
        "expires_at": expires_at,
        "note": note,
    }


async def revoke_guild_premium(guild_id: int) -> bool:
    """Revoke Premium access for a guild. Returns True if a row was removed."""
    async with aiosqlite.connect(_db_path()) as db:
        await ensure_premium_tables(db)
        cursor = await db.execute(
            "DELETE FROM premium_guilds WHERE guild_id = ?",
            (guild_id,),
        )
        await db.commit()
        return cursor.rowcount > 0


async def list_premium_guilds() -> list[dict[str, Any]]:
    """Return all custom-granted premium guilds."""
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        await ensure_premium_tables(db)
        async with db.execute(
            "SELECT guild_id, plan, granted_by, granted_at, expires_at, note "
            "FROM premium_guilds ORDER BY granted_at DESC"
        ) as cursor:
            rows = await cursor.fetchall()
    return [dict(r) for r in rows]


def build_premium_upsell_embed(
    guild: discord.Guild | None,
    feature_name: str | None = None,
) -> discord.Embed:
    """Build a polished embed explaining Premium features and how to contact MrFall."""
    guild_id_text = f"`{guild.id}`" if guild else "`Unknown`"
    if feature_name:
        title = f"{E_CROSS} Premium Required — {feature_name}"
        intro = (
            f"**{feature_name}** is locked on this server.\n"
            "Upgrade to **RDC Esports Premium** to unlock the full tournament & community suite."
        )
    else:
        title = f"{E_TROPHY} Rass Derb Cup • Esports Premium"
        intro = (
            "Unlock the complete **PUBG MOBILE Esports** management toolkit built for "
            "tournament organizers, scrim hosts, and active communities."
        )

    embed = discord.Embed(
        title=title,
        description=intro,
        color=GOLD_COLOR,
    )
    embed.add_field(
        name=f"{E_BATTLE_ROYALE} Tournament & Roster Suite",
        value=(
            "• `/duo-setup`, `/duo-import`, `/duo-add` — Bulk CSV verification & auto-roles\n"
            "• `/duo-list` — Live auto-updating team verification tracker\n"
            "• `/re-check` & `/duo-unclaim` — Instant staff verification tools"
        ),
        inline=False,
    )
    embed.add_field(
        name=f"{E_MENTION} Smart Mass Broadcasts",
        value=(
            "• `/podcast` & `/podcast-stop` — Role DM broadcasts with live reaction tracking\n"
            "• `/reminder` & `/reminder-update` — Tournament reminders with skip-already-sent"
        ),
        inline=False,
    )
    embed.add_field(
        name=f"{E_PUBGM_ESPORTS} Access",
        value=(
            f"Contact <@{OWNER_USER_ID}> to activate Premium.\n"
            f"**Server ID:** {guild_id_text}"
        ),
        inline=False,
    )
    return embed


async def ensure_premium(interaction: discord.Interaction, feature_name: str) -> bool:
    """Gate a slash command to Premium servers. Sends an ephemeral upsell if locked."""
    if interaction.guild is None:
        await interaction.response.send_message(
            "❌ This command can only be used inside a Discord server.",
            ephemeral=True,
        )
        return False

    status = await get_guild_premium_status(interaction.guild.id)
    if status["active"]:
        return True

    embed = build_premium_upsell_embed(interaction.guild, feature_name=feature_name)
    await interaction.response.send_message(embed=embed, ephemeral=True)
    return False
