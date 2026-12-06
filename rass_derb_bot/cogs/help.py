"""Interactive Esports Help Panel with Free/Premium tiers and clean command presentation."""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from rass_derb_bot.services.premium import (
    BRAND_COLOR,
    GOLD_COLOR,
    OWNER_USER_ID,
    build_premium_upsell_embed,
    get_guild_premium_status,
)

DEFAULT_HELP_BANNER = (
    "https://cdn.discordapp.com/attachments/1570837395190976583/"
    "1572417416254722139/image.png?ex=6afef416&is=6afda296&"
    "hm=7eb08b1e535da10bc9fab2e3219d576fe0d8564970a7d13e12f8eba337a6b987&animated=true"
)

CATEGORY_DETAILS: dict[str, dict[str, object]] = {
    "free_forms": {
        "title": "🔓 Free Tier » Embeds & Registration Forms",
        "description": "Everything your staff needs to publish announcements and collect player forms.",
        "color": BRAND_COLOR,
        "fields": [
            (
                "📢 Custom Announcements",
                "• `/embed` — Post validated custom JSON embeds & banners in any channel.",
            ),
            (
                "📝 Modular Registration Forms",
                "• `/form-section` — Create a form section with title & color.\n"
                "• `/form-question` — Add up to 5 modal fields per section.\n"
                "• `/setup-form` — Route submissions to a private staff channel.\n"
                "• `/button-form` — Attach an interactive registration button to an embed.\n"
                "• `/edit-form` — Edit form questions or embed styling anytime.",
            ),
        ],
    },
    "economy": {
        "title": "💰 Community Economy » Coins, Streaks & Levels",
        "description": (
            "Anti-exploit economy built to keep your server active! "
            "Members earn **Coins & XP** by chatting (60s cooldown, 300/day cap) and claiming daily streaks."
        ),
        "color": GOLD_COLOR,
        "fields": [
            (
                "🪙 Player Commands",
                "• `/wallet` — View Coins balance, Level, XP bar, Rank & Daily Streak.\n"
                "• `/daily` — Claim daily Coins + 7-day Streak Bonus *(7-day account age required)*.\n"
                "• `/transfer` — Send Coins to friends *(5% anti-inflation tax)*.\n"
                "• `/top` — View Server or Global richest & highest-level leaderboard.",
            ),
            (
                "🛡️ Anti-Abuse Rules",
                "• **60s chat cooldown** + minimum **10 characters** (ignores spam & commands).\n"
                "• **300 Coins/day** chat cap so bots/alt accounts cannot farm endlessly.\n"
                "• **5% transfer tax** & **7-day account age** gate on `/daily` & `/transfer`.",
            ),
        ],
    },
    "premium_tournaments": {
        "title": "👑 Premium » Automated Tournament & Duo Suite",
        "description": (
            "Built for **PUBG MOBILE Esports** organizers — verify 100+ teams automatically "
            "without spreadsheets or manual role-checking."
        ),
        "color": GOLD_COLOR,
        "fields": [
            (
                "🏆 Roster & Role Automation",
                "• `/duo-setup` — Set `#rdc-logs` & post the **Request Role** button.\n"
                "• `/duo-import` — Bulk import registered teams from CSV/TSV.\n"
                "• `/duo-add` — Add or update a single team manually.\n"
                "• `/duo-list` — Post a live auto-updating Registered Teams tracker.\n"
                "• `/re-check` & `/duo-unclaim` — Instant staff verification & slot reset.",
            ),
            (
                "💳 How to Unlock",
                f"Run `/premium` or contact **MrFall** (<@{OWNER_USER_ID}>) to activate for your server.",
            ),
        ],
    },
    "premium_broadcasts": {
        "title": "👑 Premium » Smart Mass Broadcasts & Reminders",
        "description": "Reach every player in DMs with live delivery tracking and skip-already-sent protection.",
        "color": GOLD_COLOR,
        "fields": [
            (
                "📣 Broadcast & Reminder Tools",
                "• `/podcast` — Send JSON DM broadcasts to a role with live ✅/❌ reaction tracking.\n"
                "• `/podcast-stop` — Safely stop an active DM broadcast.\n"
                "• `/reminder` — Send interactive tournament reminders (skip-already-sent supported).\n"
                "• `/reminder-update` — Update previously sent reminder DMs.",
            ),
            (
                "💳 How to Unlock",
                f"Run `/premium` or contact **MrFall** (<@{OWNER_USER_ID}>) to activate for your server.",
            ),
        ],
    },
    "information": {
        "title": "ℹ️ Bot Information, Premium & Credits",
        "description": "Core utility, licensing, and developer details.",
        "color": BRAND_COLOR,
        "fields": [
            (
                "📌 Utility Commands",
                "• `/help` — Open this interactive Esports Help Panel.\n"
                "• `/ping` — Check bot gateway latency and status.\n"
                "• `/premium` — Check server Premium status & unlock instructions.\n"
                "• `/credits` — View developer credits & copyright (**Developed By MrFall**).",
            ),
        ],
    },
}


class HelpCategorySelect(discord.ui.Select):
    def __init__(self, is_premium: bool) -> None:
        self.is_premium = is_premium
        options = [
            discord.SelectOption(
                label="Home Overview",
                value="home",
                description="Server status, quick start & category map.",
                emoji="🏠",
            ),
            discord.SelectOption(
                label="Free • Embeds & Forms",
                value="free_forms",
                description="Custom JSON embeds and tournament registration forms.",
                emoji="🔓",
            ),
            discord.SelectOption(
                label="Economy • Coins & Activity",
                value="economy",
                description="/wallet, /daily, /transfer, /top & anti-spam rules.",
                emoji="💰",
            ),
            discord.SelectOption(
                label="Premium • Tournaments",
                value="premium_tournaments",
                description="Duo/Squad verification, CSV import & live roster.",
                emoji="🏆",
            ),
            discord.SelectOption(
                label="Premium • Broadcasts",
                value="premium_broadcasts",
                description="/podcast & /reminder smart DM systems.",
                emoji="📢",
            ),
            discord.SelectOption(
                label="Info & Credits",
                value="information",
                description="/ping, /premium, /credits & support.",
                emoji="ℹ️",
            ),
        ]
        super().__init__(
            placeholder="📋 Select a category to explore commands...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        selected = self.values[0]
        bot_user = interaction.client.user

        if selected == "home":
            embed = build_home_embed(bot_user, interaction.guild, self.is_premium)
        else:
            embed = build_category_embed(selected, bot_user)
        await interaction.response.edit_message(embed=embed, view=self.view)


class HelpView(discord.ui.View):
    def __init__(self, is_premium: bool) -> None:
        super().__init__(timeout=300)
        self.is_premium = is_premium
        self.add_item(HelpCategorySelect(is_premium))

    @discord.ui.button(label="Premium Access", style=discord.ButtonStyle.primary, emoji="👑", row=1)
    async def premium_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        embed = build_premium_upsell_embed(interaction.guild)
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Developed By MrFall", style=discord.ButtonStyle.secondary, emoji="🛡️", row=1)
    async def credits_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        embed = discord.Embed(
            title="🛡️ Rass Derb Cup Bot — Credits",
            description=(
                "**Developed By MrFall**\n"
                "Built specifically for **PUBG MOBILE Esports MEA** communities & tournament staffs.\n\n"
                "© 2026 **MrFall**. All Rights Reserved."
            ),
            color=BRAND_COLOR,
        )
        if interaction.client.user and interaction.client.user.display_avatar:
            embed.set_thumbnail(url=interaction.client.user.display_avatar.url)
        embed.set_footer(text="Developed By MrFall • All Rights Reserved")
        await interaction.response.edit_message(embed=embed, view=self)


def build_home_embed(
    bot_user: discord.User | discord.ClientUser | None,
    guild: discord.Guild | None = None,
    is_premium: bool = False,
) -> discord.Embed:
    bot_name = bot_user.name if bot_user else "RASS DERB CUP"
    tier_badge = "👑 **Premium Active**" if is_premium else "🔓 **Free Tier**"
    server_line = f"**Server:** {guild.name} • {tier_badge}" if guild else tier_badge

    embed = discord.Embed(
        title=f"⚡ {bot_name} • Esports Command Center",
        description=(
            "The all-in-one **PUBG MOBILE Esports** bot designed for MEA communities & staffs.\n"
            f"{server_line}"
        ),
        color=GOLD_COLOR if is_premium else BRAND_COLOR,
    )
    if bot_user and bot_user.display_avatar:
        embed.set_author(name=f"{bot_name} • Developed By MrFall", icon_url=bot_user.display_avatar.url)
        embed.set_thumbnail(url=bot_user.display_avatar.url)

    embed.add_field(
        name="🚀 3-Step Quick Start for Staffs",
        value=(
            "1️⃣ **Announce:** Use `/embed` to post tournament rules & banners.\n"
            "2️⃣ **Engage:** Members earn Coins & XP automatically via `/daily` & `/wallet`.\n"
            "3️⃣ **Automate (👑):** Unlock `/duo-setup` & `/podcast` with `/premium`."
        ),
        inline=False,
    )
    embed.add_field(
        name="📂 Command Categories (Select Below)",
        value=(
            "🔓 **Free • Embeds & Forms** — `/embed`, `/form-*`, `/button-form`\n"
            "💰 **Economy & Activity** — `/wallet`, `/daily`, `/transfer`, `/top`\n"
            "🏆 **Premium • Tournaments** — `/duo-setup`, `/duo-import`, `/duo-list`, `/re-check`\n"
            "📢 **Premium • Broadcasts** — `/podcast`, `/reminder`, `/reminder-update`\n"
            "ℹ️ **Info & Credits** — `/ping`, `/premium`, `/credits`"
        ),
        inline=False,
    )
    embed.set_image(url=DEFAULT_HELP_BANNER)
    if bot_user and bot_user.display_avatar:
        embed.set_footer(
            text="Developed By MrFall • Esports PUBG MOBILE MEA",
            icon_url=bot_user.display_avatar.url,
        )
    else:
        embed.set_footer(text="Developed By MrFall • Esports PUBG MOBILE MEA")
    return embed


def build_category_embed(
    category_key: str,
    bot_user: discord.User | discord.ClientUser | None,
) -> discord.Embed:
    cfg = CATEGORY_DETAILS.get(category_key, CATEGORY_DETAILS["information"])
    embed = discord.Embed(
        title=str(cfg["title"]),
        description=str(cfg["description"]),
        color=int(cfg["color"]),  # type: ignore[arg-type]
    )
    if bot_user and bot_user.display_avatar:
        embed.set_thumbnail(url=bot_user.display_avatar.url)

    for name, value in cfg["fields"]:  # type: ignore[attr-defined]
        embed.add_field(name=name, value=value, inline=False)

    embed.set_image(url=DEFAULT_HELP_BANNER)
    embed.set_footer(text="Developed By MrFall • Use the menu below to switch categories")
    return embed


class HelpCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="help",
        description="View the interactive Esports Help Panel for all Free & Premium commands.",
    )
    async def help(self, interaction: discord.Interaction) -> None:
        status = await get_guild_premium_status(interaction.guild.id if interaction.guild else None)
        is_premium = bool(status["active"])
        embed = build_home_embed(self.bot.user, interaction.guild, is_premium)
        view = HelpView(is_premium)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(HelpCog(bot))
