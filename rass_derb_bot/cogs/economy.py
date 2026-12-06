"""Pro-style anti-exploit Credits/Coins economy cog."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from rass_derb_bot.services.economy import (
    CHAT_DAILY_CAP,
    CHAT_MIN_LENGTH,
    MIN_ACCOUNT_AGE_DAYS,
    TRANSFER_MIN,
    admin_adjust_coins,
    award_chat_activity,
    claim_daily,
    ensure_economy_tables,
    get_leaderboard,
    get_user_profile,
    transfer_coins,
    xp_for_next_level,
)
from rass_derb_bot.services.premium import BRAND_COLOR, GOLD_COLOR, OWNER_USER_ID

if TYPE_CHECKING:
    from rass_derb_bot.bot import RassDerbBot

COMMAND_PREFIXES = ("/", "!", ".", "?", "-")


def _is_account_old_enough(user: discord.abc.User) -> bool:
    """Prevent fresh alt accounts (< 7 days old) from farming daily/transfers."""
    created = user.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created) >= timedelta(days=MIN_ACCOUNT_AGE_DAYS)


def _progress_bar(current: int, total: int, length: int = 10) -> str:
    ratio = min(1.0, max(0.0, current / max(1, total)))
    filled = round(ratio * length)
    return "🟦" * filled + "⬜" * (length - filled)


class EconomyCog(commands.Cog):
    """Community Coins, Daily Streaks, Activity XP, and Anti-Inflation Transfers."""

    def __init__(self, bot: RassDerbBot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        await ensure_economy_tables()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return
        content = message.content.strip()
        if not content or content.startswith(COMMAND_PREFIXES):
            return
        compact = "".join(content.split())
        if len(compact) < CHAT_MIN_LENGTH:
            return

        await award_chat_activity(message.author.id, message.guild.id)

    @app_commands.command(
        name="wallet",
        description="Check your Coins balance, level, XP progress, and daily streak.",
    )
    @app_commands.describe(member="Optional member whose wallet you want to inspect.")
    async def wallet(
        self,
        interaction: discord.Interaction,
        member: discord.Member | None = None,
    ) -> None:
        target = member or interaction.user
        if target.bot:
            await interaction.response.send_message(
                "🤖 Bots do not have coin wallets.",
                ephemeral=True,
            )
            return

        profile = await get_user_profile(target.id)
        level = int(profile["level"])
        xp = int(profile["xp"])
        needed = xp_for_next_level(level)
        bar = _progress_bar(xp, needed)

        embed = discord.Embed(
            title=f"💰 {target.display_name}'s Wallet",
            color=GOLD_COLOR,
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="🪙 Balance", value=f"**{int(profile['balance']):,}** Coins", inline=True)
        embed.add_field(name="🏆 Global Rank", value=f"**#{profile['rank']}**", inline=True)
        embed.add_field(name="🔥 Daily Streak", value=f"**{int(profile['daily_streak'])}** day(s)", inline=True)
        embed.add_field(
            name=f"⭐ Level {level}",
            value=f"{bar} `{xp}/{needed} XP`",
            inline=False,
        )
        embed.add_field(
            name="📊 Lifetime Stats",
            value=(
                f"Earned: **{int(profile['total_earned']):,}** • "
                f"Spent: **{int(profile['total_spent']):,}** • "
                f"Chat Cap: **{int(profile['chat_earned_today'])}/{CHAT_DAILY_CAP}** today"
            ),
            inline=False,
        )
        embed.set_footer(text="Developed By MrFall • Stay active to earn Coins & XP")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="daily",
        description="Claim your daily Coins reward and build your 7-day streak.",
    )
    async def daily(self, interaction: discord.Interaction) -> None:
        if not _is_account_old_enough(interaction.user):
            await interaction.response.send_message(
                f"🛡️ Anti-Abuse Protection: Your Discord account must be at least **{MIN_ACCOUNT_AGE_DAYS} days old** to claim `/daily`.",
                ephemeral=True,
            )
            return

        result = await claim_daily(
            interaction.user.id,
            interaction.guild.id if interaction.guild else None,
        )
        if not result["ok"]:
            ts = result["next_claim_ts"]
            await interaction.response.send_message(
                f"⏳ You already claimed your daily Coins! Come back <t:{ts}:R>.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="🎁 Daily Reward Claimed!",
            description=(
                f"You received **+{result['total_reward']:,} Coins**!\n"
                f"• Base Reward: `{result['base']:,}`\n"
                f"• Streak Bonus: `+{result['streak_bonus']:,}` (🔥 **Day {result['streak']}/7**)\n\n"
                f"🪙 **New Balance:** `{result['balance']:,}` Coins"
            ),
            color=GOLD_COLOR,
        )
        embed.set_footer(text="Developed By MrFall • Claim every 24h to keep your streak!")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="transfer",
        description="Send Coins to another member (5% anti-inflation tax applies).",
    )
    @app_commands.describe(
        recipient="The member to receive the Coins.",
        amount="Amount of Coins to send (minimum 50).",
    )
    async def transfer(
        self,
        interaction: discord.Interaction,
        recipient: discord.Member,
        amount: app_commands.Range[int, TRANSFER_MIN, 1_000_000],
    ) -> None:
        if recipient.bot:
            await interaction.response.send_message("❌ You cannot transfer Coins to a bot.", ephemeral=True)
            return
        if not _is_account_old_enough(interaction.user):
            await interaction.response.send_message(
                f"🛡️ Anti-Abuse Protection: Your Discord account must be at least **{MIN_ACCOUNT_AGE_DAYS} days old** to transfer Coins.",
                ephemeral=True,
            )
            return

        result = await transfer_coins(
            sender_id=interaction.user.id,
            receiver_id=recipient.id,
            amount=amount,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        if not result["ok"]:
            await interaction.response.send_message(f"❌ {result['error']}", ephemeral=True)
            return

        embed = discord.Embed(
            title="💸 Coin Transfer Successful",
            description=(
                f"{interaction.user.mention} sent **{result['received']:,} Coins** to {recipient.mention}!\n"
                f"• Gross Sent: `{result['sent']:,}`\n"
                f"• Tax (5%): `{result['tax']:,}`\n"
                f"• Your Remaining Balance: `{result['sender_balance']:,}` Coins"
            ),
            color=BRAND_COLOR,
        )
        embed.set_footer(text="Developed By MrFall • Anti-Inflation Economy")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="top",
        description="View the richest and most active members leaderboard.",
    )
    @app_commands.describe(scope="Show leaderboard for this server or globally across all servers.")
    @app_commands.choices(
        scope=[
            app_commands.Choice(name="This Server", value="server"),
            app_commands.Choice(name="Global (All Servers)", value="global"),
        ]
    )
    async def top(
        self,
        interaction: discord.Interaction,
        scope: str = "server",
    ) -> None:
        member_ids: set[int] | None = None
        title = "🏆 Global Coins Leaderboard"
        if scope == "server" and interaction.guild is not None:
            member_ids = {m.id for m in interaction.guild.members if not m.bot}
            if len(member_ids) <= 1:
                member_ids = None
                title = f"🏆 Coins Leaderboard — {interaction.guild.name}"
            else:
                title = f"🏆 {interaction.guild.name} — Top Coins"

        rows = await get_leaderboard(limit=10, member_ids=member_ids)
        if not rows:
            await interaction.response.send_message(
                "No Coin balances recorded yet! Chat or run `/daily` to get started.",
                ephemeral=True,
            )
            return

        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        lines = []
        for idx, row in enumerate(rows, start=1):
            badge = medals.get(idx, f"`#{idx}`")
            lines.append(
                f"{badge} <@{row['user_id']}> — **{int(row['balance']):,}** 🪙 • Lv.{int(row['level'])}"
            )

        embed = discord.Embed(
            title=title,
            description="\n".join(lines),
            color=GOLD_COLOR,
        )
        embed.set_footer(text="Developed By MrFall • Use /wallet & /daily")
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="coins-admin",
        description="[Owner Only] Add or remove Coins for a user (tournament prizes/adjustments).",
    )
    @app_commands.describe(
        user="Target user.",
        amount="Positive to add, negative to remove.",
    )
    async def coins_admin(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        amount: int,
    ) -> None:
        if interaction.user.id != OWNER_USER_ID:
            await interaction.response.send_message(
                f"❌ Only the bot owner (<@{OWNER_USER_ID}>) can adjust Coins.",
                ephemeral=True,
            )
            return

        new_bal = await admin_adjust_coins(
            target_id=user.id,
            delta=amount,
            guild_id=interaction.guild.id if interaction.guild else None,
        )
        await interaction.response.send_message(
            f"✅ Updated {user.mention}'s balance by `{amount:+,}` Coins. New balance: **{new_bal:,}** 🪙",
            ephemeral=True,
        )


async def setup(bot: RassDerbBot) -> None:
    await bot.add_cog(EconomyCog(bot))
