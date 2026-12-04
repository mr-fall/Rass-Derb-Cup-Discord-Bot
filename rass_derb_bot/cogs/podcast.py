"""DM Podcast (Broadcast) command with JSON embeds and server-emoji reactions."""

from __future__ import annotations

import asyncio
import logging
from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands

from rass_derb_bot.cogs.embed import is_staff
from rass_derb_bot.services.embed_payload import EmbedPayloadError, parse_embed_payload

logger = logging.getLogger(__name__)

# Esports PUBG MOBILE MEA custom server emojis (Checkmark / Crossmark)
DEFAULT_YES_EMOJI = "<:Checkmark:1363627300339450011>"
DEFAULT_NO_EMOJI = "<:Crossmark:1363627408804286605>"


class PodcastCog(commands.Cog):
    """Send DM broadcasts (Podcasts) to everyone, online members, a role, or a user."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._active_tasks: dict[int, asyncio.Task[None]] = {}

    @app_commands.command(
        name="podcast",
        description="Send a DM broadcast (JSON message/embed) to Everyone, Here, a Role, or a User.",
    )
    @app_commands.describe(
        mention="Who should receive the DM: Everyone, Here (Online), Role, or User.",
        payload="JSON with content, embeds, or top-level embed fields (same format as /embed).",
        reactions="True = add server Checkmark/Crossmark reactions in DM; False = no reactions.",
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

        # Ensure member cache is populated when Members intent is enabled
        if mention != "User" and not guild.chunked:
            try:
                await guild.chunk(cache=True)
            except Exception as exc:
                logger.warning("Could not chunk guild %s: %s", guild.id, exc)

        targets = self._resolve_targets(guild, mention, role, user)
        if not targets:
            await interaction.followup.send(
                "❌ No eligible recipients found (make sure **Server Members Intent** is enabled in the Discord Developer Portal).",
                ephemeral=True,
            )
            return

        emoji_pair = (
            (yes_emoji.strip() if yes_emoji else DEFAULT_YES_EMOJI),
            (no_emoji.strip() if no_emoji else DEFAULT_NO_EMOJI),
        )

        # Single user or small batch can run immediately; large batches run in background
        if len(targets) == 1:
            sent, failed = await self._deliver_batch(
                targets, message_content, embeds, reactions, emoji_pair
            )
            await interaction.followup.send(
                f"✅ Podcast DM finished: **{sent}** sent, **{failed}** failed (DMs closed).",
                ephemeral=True,
            )
            return

        log_channel = (
            interaction.channel
            if isinstance(interaction.channel, discord.TextChannel)
            else None
        )
        task = asyncio.create_task(
            self._run_broadcast_job(
                guild=guild,
                requester=interaction.user,
                targets=targets,
                content=message_content,
                embeds=embeds,
                add_reactions=reactions,
                emoji_pair=emoji_pair,
                log_channel=log_channel,
            )
        )
        self._active_tasks[guild.id] = task

        await interaction.followup.send(
            f"📣 **Podcast DM Started!**\n"
            f"• **Target:** `{mention}` ({len(targets)} member(s))\n"
            f"• **Reactions:** `{'Vrai (Enabled)' if reactions else 'Faux (Disabled)'}` "
            f"({emoji_pair[0]} / {emoji_pair[1]})\n"
            f"• Sending safely in the background (~1.2s delay per DM to respect Discord rate limits). "
            f"Use `/podcast-stop` to cancel.",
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
        # Everyone
        return [m for m in guild.members if not m.bot]

    async def _deliver_batch(
        self,
        targets: list[discord.Member],
        content: str | None,
        embeds: list[discord.Embed],
        add_reactions: bool,
        emoji_pair: tuple[str, str],
    ) -> tuple[int, int]:
        sent = 0
        failed = 0
        for index, member in enumerate(targets):
            try:
                dm_msg = await member.send(content=content, embeds=embeds)
                if add_reactions:
                    for emoji in emoji_pair:
                        try:
                            await dm_msg.add_reaction(emoji)
                        except discord.HTTPException as exc:
                            logger.debug("Could not add reaction %s in DM: %s", emoji, exc)
                sent += 1
            except (discord.Forbidden, discord.HTTPException):
                failed += 1
            if index + 1 < len(targets):
                await asyncio.sleep(1.2)
        return sent, failed

    async def _run_broadcast_job(
        self,
        *,
        guild: discord.Guild,
        requester: discord.Member,
        targets: list[discord.Member],
        content: str | None,
        embeds: list[discord.Embed],
        add_reactions: bool,
        emoji_pair: tuple[str, str],
        log_channel: discord.TextChannel | None,
    ) -> None:
        sent = 0
        failed = 0
        cancelled = False
        try:
            sent, failed = await self._deliver_batch(
                targets, content, embeds, add_reactions, emoji_pair
            )
        except asyncio.CancelledError:
            cancelled = True
        finally:
            self._active_tasks.pop(guild.id, None)
            if log_channel is not None:
                status = "🛑 Cancelled" if cancelled else "✅ Completed"
                summary = discord.Embed(
                    title=f"📣 Podcast DM {status}",
                    description=(
                        f"**Requested by:** {requester.mention}\n"
                        f"**Delivered:** `{sent}`\n"
                        f"**Failed / DMs Closed:** `{failed}`\n"
                        f"**Total Targeted:** `{len(targets)}`"
                    ),
                    color=discord.Color.orange() if cancelled else discord.Color.green(),
                )
                try:
                    await log_channel.send(embed=summary)
                except discord.HTTPException:
                    pass


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(PodcastCog(bot))
