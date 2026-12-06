"""Premium status command and owner-only license management."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from rass_derb_bot.services.premium import (
    GOLD_COLOR,
    OFFICIAL_PREMIUM_GUILDS,
    OWNER_USER_ID,
    build_premium_upsell_embed,
    ensure_premium_tables,
    get_guild_premium_status,
    grant_guild_premium,
    list_premium_guilds,
    revoke_guild_premium,
)

if TYPE_CHECKING:
    from rass_derb_bot.bot import RassDerbBot


def _format_expiry(expires_at: str | None) -> str:
    if not expires_at:
        return "Lifetime"
    try:
        dt = datetime.fromisoformat(expires_at)
        return f"<t:{int(dt.timestamp())}:F> (<t:{int(dt.timestamp())}:R>)"
    except ValueError:
        return expires_at


class PremiumCog(commands.Cog):
    """Manage and inspect RDC Esports Premium server subscriptions."""

    def __init__(self, bot: RassDerbBot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        await ensure_premium_tables()

    @app_commands.command(
        name="premium",
        description="Check this server's Premium status and see how to unlock all Esports features.",
    )
    async def premium(self, interaction: discord.Interaction) -> None:
        """Display Premium status and available features."""
        if interaction.guild is None:
            await interaction.response.send_message(
                embed=build_premium_upsell_embed(None),
                ephemeral=True,
            )
            return

        status = await get_guild_premium_status(interaction.guild.id)
        if status["active"]:
            embed = discord.Embed(
                title="👑 RDC Esports Premium — Active",
                description=(
                    f"**Server:** {interaction.guild.name} (`{interaction.guild.id}`)\n"
                    f"**Plan:** `{status['plan']}`\n"
                    f"**Expires:** {_format_expiry(status.get('expires_at'))}"
                ),
                color=GOLD_COLOR,
            )
            embed.add_field(
                name="✅ Unlocked Features",
                value=(
                    "• Full Duo/Squad Verification (`/duo-setup`, `/duo-import`, `/duo-list`, `/re-check`, `/duo-unclaim`)\n"
                    "• Smart Mass DM Broadcasts (`/podcast`, `/podcast-stop`)\n"
                    "• Tournament Reminders (`/reminder`, `/reminder-update`)\n"
                    "• All Free Features (`/embed`, `/form-*`, `/wallet`, `/daily`, `/transfer`, `/top`)"
                ),
                inline=False,
            )
            embed.set_footer(text="Developed By MrFall • All Rights Reserved")
            await interaction.response.send_message(embed=embed)
            return

        embed = build_premium_upsell_embed(interaction.guild)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="premium-grant",
        description="[Owner Only] Grant or extend Premium access for a Discord server.",
    )
    @app_commands.describe(
        server_id="Target Discord Server (Guild) ID.",
        days="Duration in days (0 = Lifetime). Default: 30.",
        plan="Plan label (e.g. Pro Esports, Partner).",
        note="Optional admin note.",
    )
    async def premium_grant(
        self,
        interaction: discord.Interaction,
        server_id: str,
        days: app_commands.Range[int, 0, 3650] = 30,
        plan: str = "Pro Esports",
        note: str = "",
    ) -> None:
        if interaction.user.id != OWNER_USER_ID:
            await interaction.response.send_message(
                f"❌ Only the bot owner (<@{OWNER_USER_ID}>) can grant Premium access.",
                ephemeral=True,
            )
            return

        try:
            guild_id = int(server_id.strip())
        except ValueError:
            await interaction.response.send_message(
                "❌ Invalid `server_id`. Please provide a numeric Discord Server ID.",
                ephemeral=True,
            )
            return

        record = await grant_guild_premium(
            guild_id=guild_id,
            granted_by=interaction.user.id,
            days=days,
            plan=plan.strip() or "Pro Esports",
            note=note.strip(),
        )
        guild_obj = self.bot.get_guild(guild_id)
        guild_name = guild_obj.name if guild_obj else "Unknown / Not Cached"
        await interaction.response.send_message(
            f"✅ **Premium Activated!**\n"
            f"• **Server:** {guild_name} (`{guild_id}`)\n"
            f"• **Plan:** `{record['plan']}`\n"
            f"• **Expires:** {_format_expiry(record['expires_at'])}",
            ephemeral=True,
        )

    @app_commands.command(
        name="premium-revoke",
        description="[Owner Only] Revoke Premium access from a Discord server.",
    )
    @app_commands.describe(server_id="Target Discord Server (Guild) ID.")
    async def premium_revoke(
        self,
        interaction: discord.Interaction,
        server_id: str,
    ) -> None:
        if interaction.user.id != OWNER_USER_ID:
            await interaction.response.send_message(
                f"❌ Only the bot owner (<@{OWNER_USER_ID}>) can revoke Premium access.",
                ephemeral=True,
            )
            return

        try:
            guild_id = int(server_id.strip())
        except ValueError:
            await interaction.response.send_message(
                "❌ Invalid `server_id`. Please provide a numeric Discord Server ID.",
                ephemeral=True,
            )
            return

        if guild_id in OFFICIAL_PREMIUM_GUILDS:
            await interaction.response.send_message(
                "⚠️ That server is in `OFFICIAL_PREMIUM_GUILDS` and cannot be revoked via DB.",
                ephemeral=True,
            )
            return

        removed = await revoke_guild_premium(guild_id)
        if removed:
            await interaction.response.send_message(
                f"✅ Revoked Premium access for server `{guild_id}`.",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                f"ℹ️ Server `{guild_id}` did not have a custom Premium subscription.",
                ephemeral=True,
            )

    @app_commands.command(
        name="premium-list",
        description="[Owner Only] List all Premium servers.",
    )
    async def premium_list(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != OWNER_USER_ID:
            await interaction.response.send_message(
                f"❌ Only the bot owner (<@{OWNER_USER_ID}>) can view this list.",
                ephemeral=True,
            )
            return

        rows = await list_premium_guilds()
        lines = [
            f"• `{gid}` — **Official Partner (Lifetime)**"
            for gid in sorted(OFFICIAL_PREMIUM_GUILDS)
        ]
        for r in rows:
            gid = int(r["guild_id"])
            g = self.bot.get_guild(gid)
            gname = f" ({g.name})" if g else ""
            lines.append(
                f"• `{gid}`{gname} — `{r['plan']}` • {_format_expiry(r.get('expires_at'))}"
            )

        embed = discord.Embed(
            title="👑 Active Premium Servers",
            description="\n".join(lines) if lines else "No Premium servers configured.",
            color=GOLD_COLOR,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: RassDerbBot) -> None:
    await bot.add_cog(PremiumCog(bot))
