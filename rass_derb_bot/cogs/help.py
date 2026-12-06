"""Modern Components v2 interactive Help panel."""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from rass_derb_bot.emojis import (
    E_ANNOUNCE,
    E_COIN,
    E_HOME,
    E_MANAGEMENT,
    E_MEMBERS,
    E_ONLINE,
    E_PUBGM_ESPORTS,
    E_RULES,
    E_TROPHY,
)
from rass_derb_bot.services.premium import BRAND_COLOR, GOLD_COLOR, get_guild_premium_status

MODULES: dict[str, dict[str, object]] = {
    "forms": {
        "label": "Embeds & Forms",
        "emoji": E_RULES,
        "desc": "Announcements and custom registration forms.",
        "premium": False,
        "body": (
            f"### {E_RULES} Embeds & Forms\n"
            "`/embed` — Post a custom JSON embed\n"
            "`/form-section` — Create a form section\n"
            "`/form-question` — Add a question field\n"
            "`/setup-form` — Set staff submission channel\n"
            "`/button-form` — Attach form button to an embed\n"
            "`/edit-form` — Edit an existing form"
        ),
    },
    "economy": {
        "label": "Economy",
        "emoji": E_COIN,
        "desc": "Wallet, daily rewards, transfers & rankings.",
        "premium": False,
        "body": (
            f"### {E_COIN} Economy\n"
            "`/wallet` — Check balance, level & streak\n"
            "`/daily` — Claim your daily coins\n"
            "`/transfer` — Send coins to a member\n"
            "`/top` — Server & global leaderboard"
        ),
    },
    "tournaments": {
        "label": "Tournaments",
        "emoji": E_TROPHY,
        "desc": "Team verification, CSV import & live roster.",
        "premium": True,
        "body": (
            f"### {E_TROPHY} Tournaments\n"
            "`/duo-setup` — Configure logs & role request panel\n"
            "`/duo-announce` — Post teaser announcement with status button\n"
            "`/duo-import` — Bulk import teams via CSV\n"
            "`/duo-add` — Add or update a single team\n"
            "`/duo-list` — Post live auto-updating roster\n"
            "`/re-check` — Verify a team manually\n"
            "`/duo-unclaim` — Reset a claimed team slot"
        ),
    },
    "broadcasts": {
        "label": "Broadcasts",
        "emoji": E_ANNOUNCE,
        "desc": "Role DM broadcasts and tournament reminders.",
        "premium": True,
        "body": (
            f"### {E_ANNOUNCE} Broadcasts\n"
            "`/podcast` — Send role DM broadcast with tracking\n"
            "`/podcast-stop` — Stop an active DM broadcast\n"
            "`/reminder` — Send tournament closing reminder\n"
            "`/reminder-update` — Update sent reminder DMs"
        ),
    },
    "utility": {
        "label": "Utility",
        "emoji": E_MANAGEMENT,
        "desc": "Status, latency, premium & credits.",
        "premium": False,
        "body": (
            f"### {E_MANAGEMENT} Utility\n"
            "`/help` — Command directory\n"
            "`/ping` — Bot latency\n"
            "`/premium` — Server plan status\n"
            "`/credits` — Bot information"
        ),
    },
}


def _visible_module_keys(is_premium: bool) -> list[str]:
    return [
        key
        for key, cfg in MODULES.items()
        if is_premium or not bool(cfg["premium"])
    ]


def _overview_body(guild: discord.Guild | None, is_premium: bool) -> str:
    keys = _visible_module_keys(is_premium)
    lines = ["**Modules**"]
    for key in keys:
        cfg = MODULES[key]
        lines.append(f"{cfg['emoji']} **{cfg['label']}** — {cfg['desc']}")

    if not is_premium:
        lines.append("\n*Tournament automation available via `/premium`.*")
    elif guild:
        lines.append(f"\n*All modules unlocked for **{guild.name}**.*")
    return "\n".join(lines)


class HelpCategorySelect(discord.ui.Select["HelpLayoutView"]):
    def __init__(
        self,
        is_premium: bool,
        current: str = "overview",
        member_count: int | None = None,
        online_count: int | None = None,
    ) -> None:
        self.is_premium = is_premium
        self.member_count = member_count
        self.online_count = online_count
        options = [
            discord.SelectOption(
                label="Overview",
                value="overview",
                description="All available modules",
                emoji=discord.PartialEmoji.from_str(E_HOME),
                default=(current == "overview"),
            )
        ]
        for key in _visible_module_keys(is_premium):
            cfg = MODULES[key]
            options.append(
                discord.SelectOption(
                    label=str(cfg["label"]),
                    value=key,
                    description=str(cfg["desc"]),
                    emoji=discord.PartialEmoji.from_str(str(cfg["emoji"])),
                    default=(current == key),
                )
            )
        super().__init__(
            placeholder="Select a module...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        selected = self.values[0]
        new_view = HelpLayoutView(
            bot_user=interaction.client.user,
            guild=interaction.guild,
            is_premium=self.is_premium,
            category=selected,
            member_count=self.member_count,
            online_count=self.online_count,
        )
        await interaction.response.edit_message(view=new_view)


class HelpLayoutView(discord.ui.LayoutView):
    def __init__(
        self,
        bot_user: discord.User | discord.ClientUser | None,
        guild: discord.Guild | None,
        is_premium: bool,
        category: str = "overview",
        member_count: int | None = None,
        online_count: int | None = None,
    ) -> None:
        super().__init__(timeout=300)
        bot_name = bot_user.name if bot_user else "RASS DERB CUP"
        accent = GOLD_COLOR if is_premium else BRAND_COLOR
        plan_tag = "Premium" if is_premium else "Free"

        header_lines = [
            f"## {E_PUBGM_ESPORTS} {bot_name}",
            f"PUBG MOBILE Esports • `{plan_tag}`",
        ]
        if member_count is not None:
            header_lines.append(f"{E_MEMBERS} Members: **{member_count:,}**")
        if online_count is not None:
            header_lines.append(f"{E_ONLINE} Online: **{online_count:,}**")

        header_text = discord.ui.TextDisplay("\n".join(header_lines))
        if bot_user and bot_user.display_avatar:
            header: discord.ui.Item = discord.ui.Section(
                header_text,
                accessory=discord.ui.Thumbnail(bot_user.display_avatar.url),
            )
        else:
            header = header_text

        if category == "overview" or category not in MODULES:
            body_str = _overview_body(guild, is_premium)
        else:
            body_str = str(MODULES[category]["body"])

        container = discord.ui.Container(
            header,
            discord.ui.Separator(),
            discord.ui.TextDisplay(body_str),
            discord.ui.Separator(),
            discord.ui.ActionRow(
                HelpCategorySelect(
                    is_premium=is_premium,
                    current=category,
                    member_count=member_count,
                    online_count=online_count,
                )
            ),
            accent_colour=accent,
        )
        self.add_item(container)


class HelpCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _get_guild_counts(self, guild: discord.Guild | None) -> tuple[int | None, int | None]:
        if guild is None:
            return None, None
        member_count: int | None = guild.member_count
        online_count: int | None = None
        try:
            fetched = await self.bot.fetch_guild(guild.id, with_counts=True)
            if fetched.approximate_member_count is not None:
                member_count = fetched.approximate_member_count
            if fetched.approximate_presence_count is not None:
                online_count = fetched.approximate_presence_count
        except Exception:
            if self.bot.intents.presences:
                online_count = sum(1 for m in guild.members if m.status != discord.Status.offline)
        return member_count, online_count

    @app_commands.command(
        name="help",
        description="Browse available bot commands and modules.",
    )
    async def help(self, interaction: discord.Interaction) -> None:
        status = await get_guild_premium_status(interaction.guild.id if interaction.guild else None)
        is_premium = bool(status["active"])
        member_count, online_count = await self._get_guild_counts(interaction.guild)
        view = HelpLayoutView(
            bot_user=self.bot.user,
            guild=interaction.guild,
            is_premium=is_premium,
            category="overview",
            member_count=member_count,
            online_count=online_count,
        )
        await interaction.response.send_message(view=view, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(HelpCog(bot))
