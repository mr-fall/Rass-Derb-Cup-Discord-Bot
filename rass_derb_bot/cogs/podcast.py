"""DM Podcast (Broadcast) command with JSON embeds and live reaction tracking."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Literal

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from rass_derb_bot.cogs.embed import is_staff
from rass_derb_bot.services.embed_payload import EmbedPayloadError, parse_embed_payload
from rass_derb_bot.services.premium import ensure_premium

logger = logging.getLogger(__name__)

# Esports PUBG MOBILE MEA custom server emojis (Checkmark / Crossmark)
DEFAULT_YES_EMOJI = "<:Checkmark:1363627300339450011>"
DEFAULT_NO_EMOJI = "<:Crossmark:1363627408804286605>"

CUSTOM_EMOJI_RE = re.compile(r"^<a?:([a-zA-Z0-9_]+):(\d+)>$")


def emoji_matches(raw_emoji: discord.PartialEmoji, configured: str) -> bool:
    """Match a gateway PartialEmoji against either a custom '<:name:id>' or Unicode emoji."""
    configured = configured.strip()
    match = CUSTOM_EMOJI_RE.match(configured)
    if match:
        emoji_id = int(match.group(2))
        return raw_emoji.id == emoji_id
    return str(raw_emoji) == configured


def build_tracker_embed(
    *,
    mention_label: str,
    requester_mention: str,
    status: str,
    total_targets: int,
    sent_count: int,
    failed_count: int,
    add_reactions: bool,
    yes_emoji: str,
    no_emoji: str,
    yes_count: int,
    no_count: int,
) -> discord.Embed:
    """Build the live tracker embed posted in the command channel."""
    color = (
        discord.Color.green()
        if status == "Completed"
        else discord.Color.orange()
        if status == "Cancelled"
        else discord.Color.from_rgb(0, 174, 255)
    )
    status_badge = (
        "✅ Completed"
        if status == "Completed"
        else "🛑 Cancelled"
        if status == "Cancelled"
        else "⏳ Sending..."
    )

    embed = discord.Embed(
        title="📣 Podcast DM — Live Tracker",
        description=(
            f"**Target:** {mention_label}\n"
            f"**Requested by:** {requester_mention}\n"
            f"**Status:** {status_badge}"
        ),
        color=color,
    )
    embed.add_field(
        name="📬 Delivery Progress",
        value=(
            f"• **Sent:** `{sent_count} / {total_targets}`\n"
            f"• **Failed / Closed DMs:** `{failed_count}`"
        ),
        inline=True,
    )

    if add_reactions:
        pending = max(0, sent_count - (yes_count + no_count))
        embed.add_field(
            name="📊 Live Reactions",
            value=(
                f"• {yes_emoji} **Yes:** `{yes_count}`\n"
                f"• {no_emoji} **No:** `{no_count}`\n"
                f"• ⏳ **Pending:** `{pending}`"
            ),
            inline=True,
        )

    embed.set_footer(text="Rass Derb Cup • Live DM Podcast Tracker")
    return embed


class PodcastCog(commands.Cog):
    """Send DM broadcasts (Podcasts) and track DM reactions live in the channel."""

    def __init__(self, bot: commands.Bot, db_path: str | Path = "rass_derb.db") -> None:
        self.bot = bot
        self.db_path = Path(db_path)
        self.db: aiosqlite.Connection | None = None
        self._active_tasks: dict[int, asyncio.Task[None]] = {}
        self._edit_locks: dict[int, asyncio.Lock] = {}

    async def cog_load(self) -> None:
        self.db = await aiosqlite.connect(self.db_path)
        self.db.row_factory = aiosqlite.Row
        await self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS podcast_campaigns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                tracker_message_id INTEGER NOT NULL,
                requester_id INTEGER NOT NULL,
                mention_label TEXT NOT NULL,
                add_reactions INTEGER NOT NULL DEFAULT 1,
                yes_emoji TEXT NOT NULL,
                no_emoji TEXT NOT NULL,
                total_targets INTEGER NOT NULL DEFAULT 0,
                sent_count INTEGER NOT NULL DEFAULT 0,
                failed_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'Sending',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS podcast_dm_messages (
                message_id INTEGER PRIMARY KEY,
                campaign_id INTEGER NOT NULL REFERENCES podcast_campaigns(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS podcast_reactions (
                campaign_id INTEGER NOT NULL REFERENCES podcast_campaigns(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL,
                choice TEXT NOT NULL,
                PRIMARY KEY (campaign_id, user_id, choice)
            );
            """
        )
        await self.db.commit()

    async def cog_unload(self) -> None:
        for task in self._active_tasks.values():
            if not task.done():
                task.cancel()
        if self.db is not None:
            await self.db.close()
            self.db = None

    @app_commands.command(
        name="podcast",
        description="Send a DM broadcast (JSON message/embed) with live reaction tracking.",
    )
    @app_commands.describe(
        mention="Who should receive the DM: Everyone, Here (Online), Role, or User.",
        payload="JSON with content, embeds, or top-level embed fields (same format as /embed).",
        reactions="True = add server Checkmark/Crossmark reactions & track live; False = no reactions.",
        role="Target role (required when mention is Role).",
        user="Target member (required when mention is User).",
        yes_emoji="Optional custom server emoji for Yes/True (defaults to server Checkmark).",
        no_emoji="Optional custom server emoji for No/False (defaults to server Crossmark).",
    )
    async def podcast(
        self,
        interaction: discord.Interaction,
        mention: Literal["Everyone", "Here", "Role", "User"],
        payload: app_commands.Range[str, 1, 4000],
        reactions: bool = True,
        role: discord.Role | None = None,
        user: discord.Member | None = None,
        yes_emoji: str | None = None,
        no_emoji: str | None = None,
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "This command can only be used in a server.",
                ephemeral=True,
            )
            return

        if not is_staff(interaction.user):
            await interaction.response.send_message(
                "❌ You need staff permissions (Administrator or Manage Channels/Messages/Server) to use `/podcast`.",
                ephemeral=True,
            )
            return
        if not await ensure_premium(interaction, "Smart Mass DM Broadcast (/podcast)"):
            return

        if mention == "Role" and role is None:
            await interaction.response.send_message(
                "❌ Please select a `role` when `mention` is set to **Role**.",
                ephemeral=True,
            )
            return

        if mention == "User" and user is None:
            await interaction.response.send_message(
                "❌ Please select a `user` when `mention` is set to **User**.",
                ephemeral=True,
            )
            return

        try:
            message_content, embeds = parse_embed_payload(payload)
        except EmbedPayloadError as error:
            await interaction.response.send_message(
                f"❌ Invalid JSON payload: {error}",
                ephemeral=True,
            )
            return

        guild = interaction.guild
        existing_task = self._active_tasks.get(guild.id)
        if existing_task is not None and not existing_task.done():
            await interaction.response.send_message(
                "⏳ A `/podcast` broadcast is already running in this server. Wait for it to finish or run `/podcast-stop`.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        if mention != "User" and self.bot.intents.members and not guild.chunked:
            try:
                await guild.chunk(cache=True)
            except Exception as exc:
                logger.warning("Could not chunk guild %s: %s", guild.id, exc)

        targets = self._resolve_targets(guild, mention, role, user)
        if not targets:
            if mention != "User" and not self.bot.intents.members:
                await interaction.followup.send(
                    "❌ Bulk `/podcast` (`Role` / `Everyone` / `Here`) requires **Server Members Intent** "
                    "to be approved in Discord Developer Portal and `ENABLE_MEMBERS_INTENT=true` set in Environment.\n"
                    "*(You can still test `/podcast` with `mention: User` right now!)*",
                    ephemeral=True,
                )
            else:
                await interaction.followup.send(
                    "❌ No eligible recipients found.",
                    ephemeral=True,
                )
            return

        yes_str = yes_emoji.strip() if yes_emoji else DEFAULT_YES_EMOJI
        no_str = no_emoji.strip() if no_emoji else DEFAULT_NO_EMOJI
        mention_label = (
            role.mention
            if mention == "Role" and role is not None
            else user.mention
            if mention == "User" and user is not None
            else f"`{mention}`"
        )

        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.followup.send(
                "❌ Run `/podcast` inside a text channel so I can post the live tracker.",
                ephemeral=True,
            )
            return

        initial_embed = build_tracker_embed(
            mention_label=mention_label,
            requester_mention=interaction.user.mention,
            status="Sending",
            total_targets=len(targets),
            sent_count=0,
            failed_count=0,
            add_reactions=reactions,
            yes_emoji=yes_str,
            no_emoji=no_str,
            yes_count=0,
            no_count=0,
        )
        tracker_msg = await channel.send(embed=initial_embed)

        campaign_id = await self._create_campaign(
            guild_id=guild.id,
            channel_id=channel.id,
            tracker_message_id=tracker_msg.id,
            requester_id=interaction.user.id,
            mention_label=mention_label,
            add_reactions=reactions,
            yes_emoji=yes_str,
            no_emoji=no_str,
            total_targets=len(targets),
        )

        task = asyncio.create_task(
            self._run_broadcast_job(
                campaign_id=campaign_id,
                guild=guild,
                targets=targets,
                content=message_content,
                embeds=embeds,
                add_reactions=reactions,
                yes_emoji=yes_str,
                no_emoji=no_str,
            )
        )
        self._active_tasks[guild.id] = task

        await interaction.followup.send(
            f"📣 **Podcast DM Started!** Tracking live in {tracker_msg.jump_url} "
            f"(`{len(targets)}` member(s), reactions `{'Vrai' if reactions else 'Faux'}`).",
            ephemeral=True,
        )

    @app_commands.command(
        name="podcast-stop",
        description="Stop an active DM Podcast broadcast in this server.",
    )
    async def podcast_stop(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "This command can only be used in a server.",
                ephemeral=True,
            )
            return
        if not is_staff(interaction.user):
            await interaction.response.send_message(
                "❌ You need staff permissions to stop a broadcast.",
                ephemeral=True,
            )
            return
        if not await ensure_premium(interaction, "Smart Mass DM Broadcast (/podcast-stop)"):
            return

        task = self._active_tasks.get(interaction.guild.id)
        if task is None or task.done():
            await interaction.response.send_message(
                "ℹ️ No active `/podcast` broadcast is currently running.",
                ephemeral=True,
            )
            return

        task.cancel()
        await interaction.response.send_message(
            "🛑 Stopped the active `/podcast` broadcast.",
            ephemeral=True,
        )

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        await self._handle_reaction_event(payload, added=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        await self._handle_reaction_event(payload, added=False)

    async def _handle_reaction_event(
        self, payload: discord.RawReactionActionEvent, *, added: bool
    ) -> None:
        if self.db is None or self.bot.user is None:
            return
        if payload.user_id == self.bot.user.id:
            return
        if payload.guild_id is not None:
            return  # Only track DM reactions

        async with self.db.execute(
            """
            SELECT c.id, c.add_reactions, c.yes_emoji, c.no_emoji
            FROM podcast_dm_messages m
            JOIN podcast_campaigns c ON c.id = m.campaign_id
            WHERE m.message_id = ?
            """,
            (payload.message_id,),
        ) as cursor:
            row = await cursor.fetchone()

        if row is None or not row["add_reactions"]:
            return

        choice: str | None = None
        if emoji_matches(payload.emoji, row["yes_emoji"]):
            choice = "yes"
        elif emoji_matches(payload.emoji, row["no_emoji"]):
            choice = "no"

        if choice is None:
            return

        campaign_id = int(row["id"])
        if added:
            await self.db.execute(
                """
                INSERT OR IGNORE INTO podcast_reactions (campaign_id, user_id, choice)
                VALUES (?, ?, ?)
                """,
                (campaign_id, payload.user_id, choice),
            )
        else:
            await self.db.execute(
                """
                DELETE FROM podcast_reactions
                WHERE campaign_id = ? AND user_id = ? AND choice = ?
                """,
                (campaign_id, payload.user_id, choice),
            )
        await self.db.commit()
        await self._refresh_tracker_message(campaign_id)

    def _resolve_targets(
        self,
        guild: discord.Guild,
        mention: Literal["Everyone", "Here", "Role", "User"],
        role: discord.Role | None,
        user: discord.Member | None,
    ) -> list[discord.Member]:
        if mention == "User" and user is not None:
            return [] if user.bot else [user]
        if mention == "Role" and role is not None:
            return [m for m in role.members if not m.bot]
        if mention == "Here":
            return [
                m
                for m in guild.members
                if not m.bot and m.status != discord.Status.offline
            ]
        return [m for m in guild.members if not m.bot]

    async def _create_campaign(
        self,
        *,
        guild_id: int,
        channel_id: int,
        tracker_message_id: int,
        requester_id: int,
        mention_label: str,
        add_reactions: bool,
        yes_emoji: str,
        no_emoji: str,
        total_targets: int,
    ) -> int:
        assert self.db is not None
        cursor = await self.db.execute(
            """
            INSERT INTO podcast_campaigns (
                guild_id, channel_id, tracker_message_id, requester_id,
                mention_label, add_reactions, yes_emoji, no_emoji, total_targets
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                guild_id,
                channel_id,
                tracker_message_id,
                requester_id,
                mention_label,
                1 if add_reactions else 0,
                yes_emoji,
                no_emoji,
                total_targets,
            ),
        )
        await self.db.commit()
        assert cursor.lastrowid is not None
        return int(cursor.lastrowid)

    async def _run_broadcast_job(
        self,
        *,
        campaign_id: int,
        guild: discord.Guild,
        targets: list[discord.Member],
        content: str | None,
        embeds: list[discord.Embed],
        add_reactions: bool,
        yes_emoji: str,
        no_emoji: str,
    ) -> None:
        sent = 0
        failed = 0
        status = "Completed"
        try:
            for index, member in enumerate(targets):
                try:
                    dm_msg = await member.send(content=content, embeds=embeds)
                    if self.db is not None:
                        await self.db.execute(
                            """
                            INSERT OR REPLACE INTO podcast_dm_messages (message_id, campaign_id, user_id)
                            VALUES (?, ?, ?)
                            """,
                            (dm_msg.id, campaign_id, member.id),
                        )
                    if add_reactions:
                        for emoji in (yes_emoji, no_emoji):
                            try:
                                await dm_msg.add_reaction(emoji)
                            except discord.HTTPException as exc:
                                logger.debug("Could not add reaction %s in DM: %s", emoji, exc)
                    sent += 1
                except (discord.Forbidden, discord.HTTPException):
                    failed += 1

                if self.db is not None:
                    await self.db.execute(
                        "UPDATE podcast_campaigns SET sent_count = ?, failed_count = ? WHERE id = ?",
                        (sent, failed, campaign_id),
                    )
                    await self.db.commit()

                # Refresh tracker every 5 DMs during bulk send
                if (index + 1) % 5 == 0 and index + 1 < len(targets):
                    await self._refresh_tracker_message(campaign_id)

                if index + 1 < len(targets):
                    await asyncio.sleep(1.2)
        except asyncio.CancelledError:
            status = "Cancelled"
        finally:
            self._active_tasks.pop(guild.id, None)
            if self.db is not None:
                await self.db.execute(
                    "UPDATE podcast_campaigns SET sent_count = ?, failed_count = ?, status = ? WHERE id = ?",
                    (sent, failed, status, campaign_id),
                )
                await self.db.commit()
            await self._refresh_tracker_message(campaign_id)

    async def _refresh_tracker_message(self, campaign_id: int) -> None:
        if self.db is None:
            return
        lock = self._edit_locks.setdefault(campaign_id, asyncio.Lock())
        async with lock:
            async with self.db.execute(
                "SELECT * FROM podcast_campaigns WHERE id = ?", (campaign_id,)
            ) as cursor:
                camp = await cursor.fetchone()
            if camp is None:
                return

            async with self.db.execute(
                """
                SELECT choice, COUNT(DISTINCT user_id) AS cnt
                FROM podcast_reactions
                WHERE campaign_id = ?
                GROUP BY choice
                """,
                (campaign_id,),
            ) as cursor:
                counts = {r["choice"]: int(r["cnt"]) for r in await cursor.fetchall()}

            channel = self.bot.get_channel(int(camp["channel_id"]))
            if channel is None:
                try:
                    channel = await self.bot.fetch_channel(int(camp["channel_id"]))
                except discord.HTTPException:
                    channel = None
            if channel is None or not hasattr(channel, "fetch_message"):
                return

            embed = build_tracker_embed(
                mention_label=camp["mention_label"],
                requester_mention=f"<@{camp['requester_id']}>",
                status=camp["status"],
                total_targets=int(camp["total_targets"]),
                sent_count=int(camp["sent_count"]),
                failed_count=int(camp["failed_count"]),
                add_reactions=bool(camp["add_reactions"]),
                yes_emoji=camp["yes_emoji"],
                no_emoji=camp["no_emoji"],
                yes_count=counts.get("yes", 0),
                no_count=counts.get("no", 0),
            )
            try:
                msg = await channel.fetch_message(int(camp["tracker_message_id"]))
                await msg.edit(embed=embed)
            except discord.HTTPException:
                pass


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(PodcastCog(bot))
