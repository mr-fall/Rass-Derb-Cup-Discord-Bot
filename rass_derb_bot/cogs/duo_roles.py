"""Duo Role Request verification system, dynamic /duo-list, and staff logs."""

from __future__ import annotations

import csv
import difflib
import io
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from rass_derb_bot.emojis import (
    E_BATTLE_ROYALE,
    E_CHECK,
    E_CROSS,
    E_LOADING,
    E_MARU_LOADER,
    E_MENTION,
    E_PUBGM_ESPORTS,
    E_RED_VERIFY,
    E_RULES,
    E_SEARCH,
    E_TROPHY,
    E_VERIFY,
)
from rass_derb_bot.services.premium import ensure_premium

if TYPE_CHECKING:
    from rass_derb_bot.bot import RassDerbBot

logger = logging.getLogger(__name__)

RDC_STAFF_ROLE_ID = 1570834520746360852
RDC_PARTICIPANT_ROLE_ID = 1578815451566317698
OWNER_USER_ID = 922592319826427955
BRAND_COLOR = 44799  # #00AEFF

TARBOUCH_THUMBNAIL = "https://cdn.discordapp.com/attachments/1570837395190976583/1572315153351844100/tarbouch-CX9vNw5B.png?ex=6b13acd8&is=6b125b58&hm=5a7837b05a078a6c1cea503daf7a928235597886d0d1085f58021d3bf3669139&"
MAIN_BANNER = "https://cdn.discordapp.com/attachments/1570837395190976583/1572417416254722139/image.png?ex=6b136356&is=6b1211d6&hm=04cbf9e937a7b23eff3fc3dc899380865411eee93e9a274bc40b1641d349ba13&"
LOGS_BANNER = "https://media.discordapp.net/attachments/1572954164353568959/1578815318892093523/form-banner.png?ex=6b1591d8&is=6b144058&hm=2d39ba30488591981bf0408af90b652eef46cdd8f67adaa528ede15d77cde422&format=webp&quality=lossless"

RDC_REQUEST_CHANNEL_URL = "https://discord.com/channels/1337374824862842890/1578818582295613510"
RDC_REFUSE_NOTIFY_CHANNEL_ID = 1573156187313279057
TEASER_BLUR_PATH = Path("rass_derb_bot/assets/duo_teaser_blur.jpg")

VIVID_GREEN = 0x00FF00
VIVID_RED = 0xFF0000


def is_rdc_staff(member: discord.Member) -> bool:
    """Allow only RDC Staff role (1570834520746360852), server Administrators, or Bot Owner."""
    if member.id == OWNER_USER_ID:
        return True
    if member.guild_permissions.administrator:
        return True
    return any(role.id == RDC_STAFF_ROLE_ID for role in member.roles)


def normalize_id(raw: str) -> str:
    """Normalize a PUBG MOBILE player ID by stripping whitespace."""
    return "".join(raw.split())


def normalize_team(raw: str) -> str:
    """Normalize a team name for case-insensitive matching."""
    return " ".join(raw.strip().split()).casefold()


def parse_teams_csv(raw_text: str) -> list[tuple[str, str, str]]:
    """Parse teams from CSV/TSV/semicolon text with columns: team_name, p1_id, p2_id."""
    cleaned = raw_text.strip()
    if not cleaned:
        return []

    sample = cleaned.splitlines()[0]
    delimiter = "\t" if "\t" in sample else (";" if ";" in sample else ",")
    reader = csv.reader(io.StringIO(cleaned), delimiter=delimiter)

    teams: list[tuple[str, str, str]] = []
    for index, row in enumerate(reader):
        cells = [c.strip() for c in row]
        if len(cells) < 3:
            continue
        t_name, p1, p2 = cells[0], normalize_id(cells[1]), normalize_id(cells[2])
        if not t_name or not p1 or not p2:
            continue
        # Skip header row if detected
        if index == 0 and any(
            kw in t_name.lower() for kw in ("team", "name", "squad", "duo")
        ) and not p1.isdigit():
            continue
        teams.append((t_name, p1, p2))
    return teams


def build_duo_request_embed() -> discord.Embed:
    """Build the public Duo Role Request embed matching #flash｜announcement style."""
    embed = discord.Embed(
        title="<:PUBGMEsports:1363928965940514987> DUO ROLE REQUEST — RASS DERB CUP 🇲🇦",
        description=(
            "<:Battle_Royale:1366930329687953451> **خاص بقائد الفريق (Team Leader Only)!**\n"
            "إذا تسجلتي رسمياً مع شريكك في بطولة **PUBG MOBILE FLASH: Rass Derb Cup**، "
            "اضغط على الزر أسفله للحصول على رول المشاركين وتغيير اسمك لاسم الفريق.\n\n"
            "<:Checkmark:1363627300339450011> **المعلومات المطلوبة عند الضغط على الزر:**\n"
            "• **Team Name** (اسم الفريق كما في التسجيل)\n"
            "• **Player 1 PUBG MOBILE ID** (آيدي اللاعب الأول)\n"
            "• **Player 2 PUBG MOBILE ID** (آيدي اللاعب الثاني)\n\n"
            "⚠️ *يتم التحقق تلقائياً من قاعدة البيانات الرسمية — قائد فريق واحد فقط لكل Duo يطلب الرول.*"
        ),
        color=BRAND_COLOR,
    )
    embed.set_thumbnail(url=TARBOUCH_THUMBNAIL)
    embed.set_image(url=MAIN_BANNER)
    embed.set_footer(text="PUBG MOBILE FLASH — Rass Derb Cup • Esports PUBG MOBILE MEA")
    return embed


def build_duo_list_embeds(teams: list[dict[str, Any]]) -> list[discord.Embed]:
    """Build one or more announcement-style embeds listing all registered teams & their leaders."""
    claimed_count = sum(1 for t in teams if t.get("leader_user_id"))
    total_count = len(teams)

    if not teams:
        embed = discord.Embed(
            title="<:PUBGMEsports:1363928965940514987> REGISTERED DUOS LIST — RASS DERB CUP 🇲🇦",
            description="No registered teams have been imported into the database yet.",
            color=BRAND_COLOR,
        )
        embed.set_thumbnail(url=TARBOUCH_THUMBNAIL)
        embed.set_footer(text="PUBG MOBILE FLASH — Rass Derb Cup • Esports PUBG MOBILE MEA")
        return [embed]

    lines: list[str] = []
    for idx, team in enumerate(teams, start=1):
        leader_id = team.get("leader_user_id")
        leader_display = f"`{leader_id}`" if leader_id else "`Aucun`"
        status_icon = "<:Checkmark:1363627300339450011>" if leader_id else "<a:Loading:1363940655528935504>"
        lines.append(f"`{idx:02d}.` {status_icon} **{team['team_name']}** - {leader_display}")

    # Chunk lines to 30 teams per page for compact, clean readability
    page_size = 30
    chunks: list[list[str]] = [
        lines[i : i + page_size] for i in range(0, len(lines), page_size)
    ]

    embeds: list[discord.Embed] = []
    for page_idx, chunk in enumerate(chunks, start=1):
        embed = discord.Embed(
            title="<:PUBGMEsports:1363928965940514987> REGISTERED DUOS LIST — RASS DERB CUP 🇲🇦",
            description=(
                f"<:Events:1363933627485786353> **Verified Leaders:** `{claimed_count} / {total_count}` • "
                f"**Page {page_idx}/{len(chunks)}**\n\n"
                + "\n".join(chunk)
            ),
            color=BRAND_COLOR,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_thumbnail(url=TARBOUCH_THUMBNAIL)
        embed.set_image(url=MAIN_BANNER)
        embed.set_footer(text=f"PUBG MOBILE FLASH — Rass Derb Cup • Page {page_idx}/{len(chunks)}")
        embeds.append(embed)
    return embeds


class DuoRoleRequestModal(discord.ui.Modal, title="🎮 Request Duo Role — Rass Derb Cup"):
    """Modal for Team Leaders to submit Team Name + P1 ID + P2 ID."""

    team_name = discord.ui.TextInput(
        label="Team Name (Exact Registered Name)",
        placeholder="e.g., B2R Falcons",
        required=True,
        max_length=100,
    )
    p1_id = discord.ui.TextInput(
        label="Player 1 PUBG MOBILE ID",
        placeholder="e.g., 5123456789",
        required=True,
        max_length=32,
    )
    p2_id = discord.ui.TextInput(
        label="Player 2 PUBG MOBILE ID",
        placeholder="e.g., 5987654321",
        required=True,
        max_length=32,
    )

    def __init__(self, cog: DuoRolesCog) -> None:
        super().__init__(timeout=300)
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.process_role_request(
            interaction=interaction,
            submitted_team=self.team_name.value.strip(),
            submitted_p1=normalize_id(self.p1_id.value),
            submitted_p2=normalize_id(self.p2_id.value),
        )


class DuoRequestButtonView(discord.ui.View):
    """Persistent button view placed in #flash｜duo-role-request."""

    def __init__(self, cog: DuoRolesCog) -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(
        label="Request Duo Role (Leader Only)",
        style=discord.ButtonStyle.primary,
        emoji=discord.PartialEmoji(name="PUBGMEsports", id=1363928965940514987),
        custom_id="rdc:duo:request_role",
    )
    async def request_role_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[Any]
    ) -> None:
        await interaction.response.send_modal(DuoRoleRequestModal(self.cog))


class DuoLogEditModal(discord.ui.Modal, title="Edit & Re-Check Duo Request"):
    """Staff modal to edit Team Name, Leader ID, P1 ID, and P2 ID on a log report."""

    team_name = discord.ui.TextInput(label="Team Name", required=True, max_length=100)
    leader_id = discord.ui.TextInput(label="Leader Discord ID", required=True, max_length=32)
    p1_id = discord.ui.TextInput(label="PUBG ID P1", required=True, max_length=32)
    p2_id = discord.ui.TextInput(label="PUBG ID P2", required=True, max_length=32)

    def __init__(
        self,
        cog: DuoRolesCog,
        log_message_id: int,
        current_team: str,
        current_leader_id: int,
        current_p1: str,
        current_p2: str,
    ) -> None:
        super().__init__(timeout=300)
        self.cog = cog
        self.log_message_id = log_message_id
        self.team_name.default = current_team
        self.leader_id.default = str(current_leader_id)
        self.p1_id.default = current_p1
        self.p2_id.default = current_p2

    async def on_submit(self, interaction: discord.Interaction) -> None:
        raw_leader = normalize_id(self.leader_id.value)
        if not raw_leader.isdigit():
            await interaction.response.send_message(
                "<:Crossmark:1363627408804286605> Leader Discord ID must be numeric.",
                ephemeral=True,
            )
            return
        await self.cog.handle_log_recheck(
            interaction=interaction,
            log_message_id=self.log_message_id,
            team_name=self.team_name.value.strip(),
            leader_id=int(raw_leader),
            p1=normalize_id(self.p1_id.value),
            p2=normalize_id(self.p2_id.value),
            force_approve=False,
        )


class RdcRefuseModal(discord.ui.Modal, title="Refuse Duo Role Request"):
    """Modal prompting staff for the refusal reason (Why?)."""

    reason = discord.ui.TextInput(
        label="Why? (Reason for Refusal)",
        placeholder="e.g., PUBG ID P2 is wrong / Team name not found...",
        style=discord.TextStyle.paragraph,
        required=True,
        max_length=400,
    )

    def __init__(self, cog: DuoRolesCog, log_message_id: int) -> None:
        super().__init__()
        self.cog = cog
        self.log_message_id = log_message_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.handle_log_refuse(
            interaction=interaction,
            log_message_id=self.log_message_id,
            reason=self.reason.value.strip(),
        )


class DuoLogActionView(discord.ui.View):
    """Persistent staff action buttons attached to every #flash｜rdc-logs report."""

    def __init__(self, cog: DuoRolesCog) -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(
        label="Edit",
        style=discord.ButtonStyle.secondary,
        emoji=discord.PartialEmoji.from_str(E_RULES),
        custom_id="rdc:log:edit",
    )
    async def edit_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[Any]
    ) -> None:
        await self.cog.open_log_edit_modal(interaction)

    @discord.ui.button(
        label="Re-Check",
        style=discord.ButtonStyle.primary,
        emoji=discord.PartialEmoji.from_str(E_LOADING),
        custom_id="rdc:log:recheck",
    )
    async def recheck_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[Any]
    ) -> None:
        await self.cog.handle_log_button_recheck(interaction, force_approve=False)

    @discord.ui.button(
        label="Approve",
        style=discord.ButtonStyle.success,
        emoji=discord.PartialEmoji.from_str(E_CHECK),
        custom_id="rdc:log:approve",
    )
    async def approve_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[Any]
    ) -> None:
        await self.cog.handle_log_button_recheck(interaction, force_approve=True)

    @discord.ui.button(
        label="Refuse",
        style=discord.ButtonStyle.danger,
        emoji=discord.PartialEmoji.from_str(E_CROSS),
        custom_id="rdc:log:refuse",
    )
    async def refuse_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[Any]
    ) -> None:
        await self.cog.open_log_refuse_modal(interaction)


class DuoAnnounceView(discord.ui.View):
    """Persistent buttons under the Duo Role Request announcement."""

    def __init__(self, cog: DuoRolesCog) -> None:
        super().__init__(timeout=None)
        self.cog = cog
        self.add_item(
            discord.ui.Button(
                label="Request Your Role",
                style=discord.ButtonStyle.link,
                emoji=discord.PartialEmoji.from_str(E_RED_VERIFY),
                url=RDC_REQUEST_CHANNEL_URL,
            )
        )

    @discord.ui.button(
        label="Check My Status",
        style=discord.ButtonStyle.danger,
        emoji=discord.PartialEmoji.from_str(E_MARU_LOADER),
        custom_id="rdc:announce:check_status",
    )
    async def check_status_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[Any]
    ) -> None:
        await self.cog.handle_check_my_status(interaction)


class DuoListSearchModal(discord.ui.Modal, title="Search Registered Duo"):
    """Modal allowing anyone to search a team by Team Name or PUBG ID."""

    query = discord.ui.TextInput(
        label="Team Name or PUBG ID",
        placeholder="e.g., VORAX or 5324581172",
        required=True,
        max_length=100,
    )

    def __init__(self, cog: DuoRolesCog) -> None:
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.handle_duo_list_search(interaction, self.query.value.strip())


class DuoListPaginationView(discord.ui.View):
    """Persistent pagination + My Team + Admin-only Search Team buttons for /duo-list."""

    def __init__(self, cog: DuoRolesCog, include_search: bool = True) -> None:
        super().__init__(timeout=None)
        self.cog = cog
        self.include_search = include_search
        if not include_search:
            self.remove_item(self.search_btn)

    @discord.ui.button(
        emoji="◀️",
        style=discord.ButtonStyle.secondary,
        custom_id="rdc:duolist:prev",
    )
    async def prev_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[Any]
    ) -> None:
        await self.cog.handle_duo_list_page(interaction, delta=-1)

    @discord.ui.button(
        emoji="▶️",
        style=discord.ButtonStyle.secondary,
        custom_id="rdc:duolist:next",
    )
    async def next_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[Any]
    ) -> None:
        await self.cog.handle_duo_list_page(interaction, delta=1)

    @discord.ui.button(
        label="My Team",
        emoji=discord.PartialEmoji.from_str(E_PUBGM_ESPORTS),
        style=discord.ButtonStyle.success,
        custom_id="rdc:duolist:my_team",
    )
    async def my_team_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[Any]
    ) -> None:
        await self.cog.handle_check_my_status(interaction, include_ids=True)

    @discord.ui.button(
        label="Search Team",
        emoji=discord.PartialEmoji.from_str(E_SEARCH),
        style=discord.ButtonStyle.primary,
        custom_id="rdc:duolist:search",
    )
    async def search_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[Any]
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        if not is_rdc_staff(interaction.user):
            await interaction.response.send_message(
                f"{E_CROSS} **Admins/Staff only!** Use **My Team** to check your Duo status.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(DuoListSearchModal(self.cog))


class DuoRolesCog(commands.Cog):
    """Team Leader verification, nickname/role assignment, logs, and dynamic /duo-list."""

    def __init__(self, bot: RassDerbBot, db_path: str | Path = "rass_derb.db") -> None:
        self.bot = bot
        self.db_path = Path(db_path)
        self.db: aiosqlite.Connection | None = None

    async def cog_load(self) -> None:
        self.db = await aiosqlite.connect(self.db_path)
        self.db.row_factory = aiosqlite.Row
        await self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS rdc_settings (
                guild_id INTEGER PRIMARY KEY,
                logs_channel_id INTEGER,
                request_channel_id INTEGER,
                participant_role_id INTEGER NOT NULL DEFAULT 1578815451566317698
            );

            CREATE TABLE IF NOT EXISTS rdc_registered_teams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                team_name TEXT NOT NULL,
                team_name_norm TEXT NOT NULL,
                p1_id TEXT NOT NULL,
                p2_id TEXT NOT NULL,
                leader_user_id INTEGER,
                claimed_at TEXT,
                UNIQUE (guild_id, team_name_norm)
            );

            CREATE TABLE IF NOT EXISTS rdc_duo_list_messages (
                message_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                page_index INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS rdc_role_requests (
                log_message_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                leader_id INTEGER NOT NULL,
                team_name TEXT NOT NULL,
                p1_id TEXT NOT NULL,
                p2_id TEXT NOT NULL,
                verified INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending',
                refuse_reason TEXT DEFAULT '',
                reviewed_by INTEGER,
                updated_at TEXT
            );
            """
        )
        await self.db.commit()
        for alter_sql in (
            "ALTER TABLE rdc_duo_list_messages ADD COLUMN page_index INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE rdc_role_requests ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'",
            "ALTER TABLE rdc_role_requests ADD COLUMN refuse_reason TEXT DEFAULT ''",
            "ALTER TABLE rdc_role_requests ADD COLUMN reviewed_by INTEGER",
            "ALTER TABLE rdc_role_requests ADD COLUMN updated_at TEXT",
        ):
            try:
                await self.db.execute(alter_sql)
                await self.db.commit()
            except Exception:
                pass

    async def cog_unload(self) -> None:
        if self.db is not None:
            await self.db.close()
            self.db = None

    @app_commands.command(
        name="duo-setup",
        description="Configure the Duo Role logs channel and post the Request Role embed.",
    )
    @app_commands.describe(
        logs_channel="Private staff channel for RASS DERB logs.",
        request_channel="Channel where Team Leaders click the Request Duo Role button.",
        participant_role="Role given to verified Team Leaders (defaults to RDC Participant).",
    )
    async def duo_setup(
        self,
        interaction: discord.Interaction,
        logs_channel: discord.TextChannel,
        request_channel: discord.TextChannel,
        participant_role: discord.Role | None = None,
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Use this inside a server.", ephemeral=True)
            return
        if not is_rdc_staff(interaction.user):
            await interaction.response.send_message(
                "❌ Only RDC Staff (`1570834520746360852`) can use this command.",
                ephemeral=True,
            )
            return
        if not await ensure_premium(interaction, "Duo Verification Suite"):
            return

        role_id = participant_role.id if participant_role else RDC_PARTICIPANT_ROLE_ID
        assert self.db is not None
        await self.db.execute(
            """
            INSERT INTO rdc_settings (guild_id, logs_channel_id, request_channel_id, participant_role_id)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                logs_channel_id = excluded.logs_channel_id,
                request_channel_id = excluded.request_channel_id,
                participant_role_id = excluded.participant_role_id
            """,
            (interaction.guild.id, logs_channel.id, request_channel.id, role_id),
        )
        await self.db.commit()

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            msg = await request_channel.send(
                embed=build_duo_request_embed(),
                view=DuoRequestButtonView(self),
            )
        except discord.Forbidden:
            await interaction.followup.send(
                f"❌ Missing permission to post in {request_channel.mention}.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            f"✅ **Duo Role System Configured!**\n"
            f"• **Logs Channel:** {logs_channel.mention}\n"
            f"• **Request Button Posted:** {msg.jump_url}\n"
            f"• **Participant Role:** <@&{role_id}>",
            ephemeral=True,
        )

    @app_commands.command(
        name="duo-add",
        description="Add or update a single registered Duo in the verification database.",
    )
    @app_commands.describe(
        team_name="Official registered Team Name.",
        p1_id="Player 1 PUBG MOBILE ID.",
        p2_id="Player 2 PUBG MOBILE ID.",
    )
    async def duo_add(
        self,
        interaction: discord.Interaction,
        team_name: app_commands.Range[str, 1, 100],
        p1_id: app_commands.Range[str, 1, 32],
        p2_id: app_commands.Range[str, 1, 32],
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Use this inside a server.", ephemeral=True)
            return
        if not is_rdc_staff(interaction.user):
            await interaction.response.send_message(
                "❌ Only RDC Staff (`1570834520746360852`) can use this command.",
                ephemeral=True,
            )
            return
        if not await ensure_premium(interaction, "Duo Verification Suite"):
            return

        assert self.db is not None
        clean_team = " ".join(team_name.strip().split())
        norm = normalize_team(clean_team)
        p1 = normalize_id(p1_id)
        p2 = normalize_id(p2_id)

        await self.db.execute(
            """
            INSERT INTO rdc_registered_teams (guild_id, team_name, team_name_norm, p1_id, p2_id)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, team_name_norm) DO UPDATE SET
                team_name = excluded.team_name,
                p1_id = excluded.p1_id,
                p2_id = excluded.p2_id
            """,
            (interaction.guild.id, clean_team, norm, p1, p2),
        )
        await self.db.commit()
        await self.refresh_all_duo_lists(interaction.guild.id)

        await interaction.response.send_message(
            f"✅ Saved team **{clean_team}** (`P1: {p1}`, `P2: {p2}`) and updated `/duo-list`.",
            ephemeral=True,
        )

    @app_commands.command(
        name="duo-import",
        description="Import registered Duos from a CSV/TSV file (Team Name, P1 ID, P2 ID).",
    )
    @app_commands.describe(
        csv_file="CSV/TSV file with 3 columns: Team Name, P1 ID, P2 ID.",
        replace_existing="True = clear old teams before importing; False = add/update.",
    )
    async def duo_import(
        self,
        interaction: discord.Interaction,
        csv_file: discord.Attachment,
        replace_existing: bool = False,
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Use this inside a server.", ephemeral=True)
            return
        if not is_rdc_staff(interaction.user):
            await interaction.response.send_message(
                "❌ Only RDC Staff (`1570834520746360852`) can use this command.",
                ephemeral=True,
            )
            return
        if not await ensure_premium(interaction, "Duo Verification Suite"):
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        raw_bytes = await csv_file.read()
        try:
            raw_text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            raw_text = raw_bytes.decode("latin-1")

        parsed = parse_teams_csv(raw_text)
        if not parsed:
            await interaction.followup.send(
                "❌ No valid teams found. Ensure each row has 3 columns: `Team Name, P1 ID, P2 ID`.",
                ephemeral=True,
            )
            return

        assert self.db is not None
        if replace_existing:
            await self.db.execute(
                "DELETE FROM rdc_registered_teams WHERE guild_id = ?",
                (interaction.guild.id,),
            )

        for t_name, p1, p2 in parsed:
            await self.db.execute(
                """
                INSERT INTO rdc_registered_teams (guild_id, team_name, team_name_norm, p1_id, p2_id)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, team_name_norm) DO UPDATE SET
                    team_name = excluded.team_name,
                    p1_id = excluded.p1_id,
                    p2_id = excluded.p2_id
                """,
                (interaction.guild.id, t_name, normalize_team(t_name), p1, p2),
            )
        await self.db.commit()
        await self.refresh_all_duo_lists(interaction.guild.id)

        await interaction.followup.send(
            f"✅ Imported **{len(parsed)}** registered Duo(s) into the database and refreshed `/duo-list`!",
            ephemeral=True,
        )

    @app_commands.command(
        name="duo-list",
        description="View the Registered Duos List (check My Team or browse pages).",
    )
    @app_commands.describe(channel="Staff only: channel to post the live auto-updating Duo List.")
    async def duo_list(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Use this inside a server.", ephemeral=True)
            return
        if not await ensure_premium(interaction, "Duo Verification Suite"):
            return

        teams = await self._list_teams(interaction.guild.id)
        embeds = build_duo_list_embeds(teams)

        # Non-staff members get an ephemeral interactive Duo List (without Admin Search)
        if not is_rdc_staff(interaction.user):
            await interaction.response.send_message(
                embed=embeds[0],
                view=DuoListPaginationView(self, include_search=False),
                ephemeral=True,
            )
            return

        # Staff: if no separate channel specified, reply directly with the live /duo-list
        if channel is None:
            await interaction.response.send_message(
                embed=embeds[0],
                view=DuoListPaginationView(self, include_search=True),
            )
            msg = await interaction.original_response()
            assert self.db is not None
            await self.db.execute(
                """
                INSERT OR REPLACE INTO rdc_duo_list_messages (message_id, guild_id, channel_id, page_index)
                VALUES (?, ?, ?, ?)
                """,
                (msg.id, interaction.guild.id, msg.channel.id, 0),
            )
            await self.db.commit()
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        assert self.db is not None
        try:
            msg = await channel.send(embed=embeds[0], view=DuoListPaginationView(self, include_search=True))
        except discord.Forbidden:
            await interaction.followup.send(
                f"❌ Missing permission to post in {channel.mention}.",
                ephemeral=True,
            )
            return

        await self.db.execute(
            """
            INSERT OR REPLACE INTO rdc_duo_list_messages (message_id, guild_id, channel_id, page_index)
            VALUES (?, ?, ?, ?)
            """,
            (msg.id, interaction.guild.id, channel.id, 0),
        )
        await self.db.commit()
        try:
            await interaction.delete_original_response()
        except discord.HTTPException:
            pass

    @app_commands.command(
        name="re-check",
        description="Re-check a Team Name, Leader Discord ID, and PUBG IDs against the database.",
    )
    @app_commands.describe(
        team_name="Registered Team Name to verify.",
        leader_id="Leader's Discord ID (or @mention).",
        p1_id="Player 1 PUBG MOBILE ID.",
        p2_id="Player 2 PUBG MOBILE ID.",
    )
    async def re_check(
        self,
        interaction: discord.Interaction,
        team_name: app_commands.Range[str, 1, 100],
        leader_id: app_commands.Range[str, 1, 32],
        p1_id: app_commands.Range[str, 1, 32],
        p2_id: app_commands.Range[str, 1, 32],
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Use this inside a server.", ephemeral=True)
            return
        if not is_rdc_staff(interaction.user):
            await interaction.response.send_message(
                "❌ Only RDC Staff (`1570834520746360852`) can use this command.",
                ephemeral=True,
            )
            return
        if not await ensure_premium(interaction, "Duo Verification Suite"):
            return

        clean_leader = "".join(ch for ch in leader_id if ch.isdigit())
        if not clean_leader:
            await interaction.response.send_message(
                "<:Crossmark:1363627408804286605> Invalid Leader Discord ID.",
                ephemeral=True,
            )
            return

        leader_int = int(clean_leader)
        clean_p1 = normalize_id(p1_id)
        clean_p2 = normalize_id(p2_id)
        guild = interaction.guild
        assert self.db is not None

        await interaction.response.defer(ephemeral=True, thinking=True)

        norm_name = normalize_team(team_name)
        async with self.db.execute(
            "SELECT * FROM rdc_registered_teams WHERE guild_id = ? AND team_name_norm = ?",
            (guild.id, norm_name),
        ) as cursor:
            team_row = await cursor.fetchone()

        verified = False
        official_team = str(team_row["team_name"]) if team_row else team_name.strip()
        reason = ""
        if team_row is None:
            reason = "Team Name not found in database."
        elif {clean_p1, clean_p2} != {normalize_id(team_row["p1_id"]), normalize_id(team_row["p2_id"])}:
            reason = "PUBG IDs P1/P2 do not match registered roster."
        else:
            verified = True

        target_member = guild.get_member(leader_int)
        if target_member is None:
            try:
                target_member = await guild.fetch_member(leader_int)
            except discord.HTTPException:
                target_member = None

        role_status = "Skipped"
        nick_status = "Skipped"
        if verified and target_member is not None and team_row is not None:
            role_status, nick_status = await self._assign_role_and_nick(
                guild, target_member, official_team
            )
            await self.db.execute(
                "UPDATE rdc_registered_teams SET leader_user_id = ?, claimed_at = datetime('now') WHERE id = ?",
                (leader_int, int(team_row["id"])),
            )
            await self.db.commit()
            await self.refresh_all_duo_lists(guild.id)

        async with self.db.execute(
            "SELECT logs_channel_id FROM rdc_settings WHERE guild_id = ?", (guild.id,)
        ) as cursor:
            srow = await cursor.fetchone()
        logs_channel_id = int(srow["logs_channel_id"]) if srow and srow["logs_channel_id"] else None
        if logs_channel_id is not None and target_member is not None:
            await self._send_log(
                guild=guild,
                logs_channel_id=logs_channel_id,
                member=target_member,
                submitted_team=team_name.strip(),
                official_team=official_team,
                p1=clean_p1,
                p2=clean_p2,
                verified=verified,
                failure_reason=reason,
                role_status=role_status,
                nick_status=nick_status,
            )

        if verified:
            if target_member is None:
                await interaction.followup.send(
                    f"<:Crossmark:1363627408804286605> Team **{official_team}** matched, but member `<@{leader_int}>` was not found in this server.",
                    ephemeral=True,
                )
            else:
                await interaction.followup.send(
                    f"<:Checkmark:1363627300339450011> **Verified!** `{official_team}` assigned to <@{leader_int}> ({role_status}, {nick_status}) and `/duo-list` updated.",
                    ephemeral=True,
                )
        else:
            await interaction.followup.send(
                f"<:Crossmark:1363627408804286605> **Not Verified:** {reason}",
                ephemeral=True,
            )

    async def _assign_role_and_nick(
        self, guild: discord.Guild, member: discord.Member, official_team: str
    ) -> tuple[str, str]:
        assert self.db is not None
        async with self.db.execute(
            "SELECT participant_role_id FROM rdc_settings WHERE guild_id = ?", (guild.id,)
        ) as cursor:
            srow = await cursor.fetchone()
        role_id = int(srow["participant_role_id"]) if srow else RDC_PARTICIPANT_ROLE_ID

        role_status = "Skipped"
        role_obj = guild.get_role(role_id)
        if role_obj is not None:
            try:
                await member.add_roles(role_obj, reason="Verified by RDC Staff")
                role_status = f"Added <@&{role_id}>"
            except discord.Forbidden:
                role_status = f"Missing permission for <@&{role_id}>"
        else:
            role_status = f"Role `{role_id}` not found"

        nick_status = "Skipped"
        try:
            await member.edit(nick=official_team[:32], reason="Verified by RDC Staff")
            nick_status = f"Nick `{official_team[:32]}`"
        except discord.Forbidden:
            nick_status = "Could not change nick"
        return role_status, nick_status

    @app_commands.command(
        name="duo-unclaim",
        description="Unclaim a team: remove the Leader's role & nickname and reset to Aucun.",
    )
    @app_commands.describe(
        team_name="Registered Team Name to unclaim/reset.",
        remove_role_and_nick="True = remove RDC Participant role and reset nickname (default True).",
    )
    async def duo_unclaim(
        self,
        interaction: discord.Interaction,
        team_name: app_commands.Range[str, 1, 100],
        remove_role_and_nick: bool = True,
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Use this inside a server.", ephemeral=True)
            return
        if not is_rdc_staff(interaction.user):
            await interaction.response.send_message(
                "❌ Only RDC Staff (`1570834520746360852`) can use this command.",
                ephemeral=True,
            )
            return
        if not await ensure_premium(interaction, "Duo Verification Suite"):
            return

        assert self.db is not None
        guild = interaction.guild
        await interaction.response.defer(ephemeral=True, thinking=True)

        norm_name = normalize_team(team_name)
        async with self.db.execute(
            "SELECT * FROM rdc_registered_teams WHERE guild_id = ? AND team_name_norm = ?",
            (guild.id, norm_name),
        ) as cursor:
            team_row = await cursor.fetchone()

        if team_row is None:
            await interaction.followup.send(
                f"<:Crossmark:1363627408804286605> Team `{team_name}` not found in the database.",
                ephemeral=True,
            )
            return

        official_team = str(team_row["team_name"])
        old_leader_id = team_row["leader_user_id"]
        if old_leader_id is None:
            await interaction.followup.send(
                f"ℹ️ Team **{official_team}** is already unclaimed (`Aucun`).",
                ephemeral=True,
            )
            return

        old_leader_int = int(old_leader_id)
        role_note = "Skipped"
        nick_note = "Skipped"

        if remove_role_and_nick:
            async with self.db.execute(
                "SELECT participant_role_id FROM rdc_settings WHERE guild_id = ?", (guild.id,)
            ) as cursor:
                srow = await cursor.fetchone()
            role_id = int(srow["participant_role_id"]) if srow else RDC_PARTICIPANT_ROLE_ID

            member = guild.get_member(old_leader_int)
            if member is None:
                try:
                    member = await guild.fetch_member(old_leader_int)
                except discord.HTTPException:
                    member = None

            if member is not None:
                role_obj = guild.get_role(role_id)
                if role_obj is not None and role_obj in member.roles:
                    try:
                        await member.remove_roles(role_obj, reason="Team unclaimed by RDC Staff")
                        role_note = f"Removed <@&{role_id}>"
                    except discord.Forbidden:
                        role_note = "Missing permission to remove role"
                else:
                    role_note = "Role not present"

                try:
                    await member.edit(nick=None, reason="Team unclaimed by RDC Staff")
                    nick_note = "Reset nickname"
                except discord.Forbidden:
                    nick_note = "Could not reset nickname"
            else:
                role_note = "Member left server"
                nick_note = "Member left server"

        await self.db.execute(
            "UPDATE rdc_registered_teams SET leader_user_id = NULL, claimed_at = NULL WHERE id = ?",
            (int(team_row["id"]),),
        )
        await self.db.commit()
        await self.refresh_all_duo_lists(guild.id)

        await interaction.followup.send(
            f"<:Checkmark:1363627300339450011> **Unclaimed `{official_team}`!**\n"
            f"• **Previous Leader:** <@{old_leader_int}> (`{old_leader_int}`)\n"
            f"• **Role:** {role_note}\n"
            f"• **Nickname:** {nick_note}\n"
            "• **`/duo-list`:** Reset to `Aucun`.",
            ephemeral=True,
        )

    @duo_unclaim.autocomplete("team_name")
    async def duo_unclaim_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if self.db is None or interaction.guild_id is None:
            return []
        query = f"%{current.strip()}%"
        async with self.db.execute(
            """
            SELECT team_name, leader_user_id
            FROM rdc_registered_teams
            WHERE guild_id = ? AND team_name LIKE ?
            ORDER BY (leader_user_id IS NOT NULL) DESC, id ASC
            LIMIT 25
            """,
            (interaction.guild_id, query),
        ) as cursor:
            rows = await cursor.fetchall()
        return [
            app_commands.Choice(
                name=(
                    f"✅ {r['team_name']} ({r['leader_user_id']})"
                    if r["leader_user_id"]
                    else f"⏳ {r['team_name']} (Aucun)"
                )[:100],
                value=str(r["team_name"])[:100],
            )
            for r in rows
        ]

    async def process_role_request(
        self,
        *,
        interaction: discord.Interaction,
        submitted_team: str,
        submitted_p1: str,
        submitted_p2: str,
    ) -> None:
        """Verify submitted Team Name + P1 ID + P2 ID against DB, assign role/nick, and log."""
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Use this inside a server.", ephemeral=True)
            return

        assert self.db is not None
        guild = interaction.guild
        member = interaction.user

        await interaction.response.defer(ephemeral=True, thinking=True)

        # Look up team by normalized team name
        norm_name = normalize_team(submitted_team)
        async with self.db.execute(
            """
            SELECT * FROM rdc_registered_teams
            WHERE guild_id = ? AND team_name_norm = ?
            """,
            (guild.id, norm_name),
        ) as cursor:
            team_row = await cursor.fetchone()

        official_team_name = str(team_row["team_name"]) if team_row else submitted_team
        auto_refuse_reason = await self._determine_auto_refuse_reason(
            guild_id=guild.id,
            submitted_team=submitted_team,
            member_id=member.id,
            p1=submitted_p1,
            p2=submitted_p2,
            team_row=team_row,
        )
        verified = auto_refuse_reason == ""
        failure_reason = auto_refuse_reason

        # Fetch settings
        async with self.db.execute(
            "SELECT * FROM rdc_settings WHERE guild_id = ?", (guild.id,)
        ) as cursor:
            settings = await cursor.fetchone()

        logs_channel_id = int(settings["logs_channel_id"]) if settings and settings["logs_channel_id"] else None
        role_id = int(settings["participant_role_id"]) if settings else RDC_PARTICIPANT_ROLE_ID

        role_status = "Skipped"
        nick_status = "Skipped"

        if verified and team_row is not None:
            # 1. Assign RDC Participant role
            role_obj = guild.get_role(role_id)
            if role_obj is not None:
                try:
                    await member.add_roles(role_obj, reason="Verified RDC Team Leader")
                    role_status = f"✅ Added <@&{role_id}>"
                except discord.Forbidden:
                    role_status = f"⚠️ Missing permission to add <@&{role_id}>"
            else:
                role_status = f"⚠️ Role `{role_id}` not found"

            # 2. Update Nickname to Team Name (32-char Discord limit)
            target_nick = official_team_name[:32]
            try:
                await member.edit(nick=target_nick, reason="Verified RDC Team Leader")
                nick_status = f"✅ Changed to `{target_nick}`"
            except discord.Forbidden:
                nick_status = "⚠️ Could not change nickname (role hierarchy/owner)"

            # 3. Record leader in DB and update /duo-list
            await self.db.execute(
                """
                UPDATE rdc_registered_teams
                SET leader_user_id = ?, claimed_at = datetime('now')
                WHERE id = ?
                """,
                (member.id, int(team_row["id"])),
            )
            await self.db.commit()
            await self.refresh_all_duo_lists(guild.id)

        # 4. Send log to private RASS DERB logs channel
        if logs_channel_id is not None:
            await self._send_log(
                guild=guild,
                logs_channel_id=logs_channel_id,
                member=member,
                submitted_team=submitted_team,
                official_team=official_team_name,
                p1=submitted_p1,
                p2=submitted_p2,
                verified=verified,
                failure_reason=failure_reason,
                role_status=role_status,
                nick_status=nick_status,
                team_row=team_row,
            )

        # 5. If auto-refused, notify #flash｜support-chat and reply with exact reason
        if verified:
            await interaction.followup.send(
                f"{E_CHECK} **Done!** Khaditi role <@&{role_id}> w tbadl pseudo l **`{official_team_name}`**.",
                ephemeral=True,
            )
        else:
            await self._notify_refusal_channel(
                guild=guild,
                leader_id=member.id,
                team_name=official_team_name,
                reason=auto_refuse_reason,
            )
            await interaction.followup.send(
                f"{E_CROSS} **تم رفض الطلب:** {auto_refuse_reason}\n"
                f"تم إرسال التفاصيل في <#{RDC_REFUSE_NOTIFY_CHANNEL_ID}>.",
                ephemeral=True,
            )

    async def _determine_auto_refuse_reason(
        self,
        *,
        guild_id: int,
        submitted_team: str,
        member_id: int,
        p1: str,
        p2: str,
        team_row: Any,
    ) -> str:
        """Return empty string if verified, or the exact Arabic refusal reason for the 5 failure cases."""
        assert self.db is not None
        norm_name = normalize_team(submitted_team)

        if team_row is None:
            # Check close team name match with at least one matching ID -> wrong P1/P2 ID
            async with self.db.execute(
                "SELECT team_name_norm, p1_id, p2_id FROM rdc_registered_teams WHERE guild_id = ?",
                (guild_id,),
            ) as cursor:
                all_teams = await cursor.fetchall()

            norm_map = {str(r["team_name_norm"]): r for r in all_teams}
            close = difflib.get_close_matches(norm_name, list(norm_map.keys()), n=1, cutoff=0.75)
            if close:
                c_row = norm_map[close[0]]
                c_ids = {normalize_id(str(c_row["p1_id"])), normalize_id(str(c_row["p2_id"]))}
                if p1 in c_ids or p2 in c_ids:
                    return (
                        "أحد أرقام الـ PUBG ID (P1 أو P2) غير صحيح أو غير مطابق للمسجّل في lgame.gg. "
                        "تحقق من الـ IDs في تسجيلك وأعد إرسال الطلب."
                    )

            p1_teams = await self._find_id_teams(guild_id, p1)
            p2_teams = await self._find_id_teams(guild_id, p2)
            if p1_teams or p2_teams:
                return (
                    "اسم الفريق غير مطابق! تأكد من الاسم الدقيق (Team Name) الذي سجّلت به في موقع lgame.gg "
                    "وأعد إرسال الطلب بنفس الاسم بالضبط."
                )

            return (
                "لم يتم العثور على تسجيل مكتمل لهذا الفريق في lgame.gg. "
                "تأكد من إتمام التسجيل بلاعبَين (Duo) عبر https://pubgm.lgame.gg/ ثم أعد المحاولة."
            )

        p1_db = normalize_id(str(team_row["p1_id"]))
        p2_db = normalize_id(str(team_row["p2_id"]))
        if not p1_db or not p2_db or p1_db == p2_db:
            return (
                "لم يتم العثور على تسجيل مكتمل لهذا الفريق في lgame.gg. "
                "تأكد من إتمام التسجيل بلاعبَين (Duo) عبر https://pubgm.lgame.gg/ ثم أعد المحاولة."
            )

        if p1 == p2 or {p1, p2} != {p1_db, p2_db}:
            return (
                "أحد أرقام الـ PUBG ID (P1 أو P2) غير صحيح أو غير مطابق للمسجّل في lgame.gg. "
                "تحقق من الـ IDs في تسجيلك وأعد إرسال الطلب."
            )

        if team_row["leader_user_id"] is not None and int(team_row["leader_user_id"]) != member_id:
            return (
                "تم تأكيد هذا الفريق مسبقاً من حساب قائد آخر. "
                "يُسمح لقائد واحد فقط (Team Leader) بالحصول على الرول."
            )

        # Check if either PUBG ID is already part of ANOTHER validated/claimed Duo in Discord
        async with self.db.execute(
            """
            SELECT team_name, team_name_norm, p1_id, p2_id
            FROM rdc_registered_teams
            WHERE guild_id = ? AND leader_user_id IS NOT NULL AND team_name_norm != ?
            """,
            (guild_id, norm_name),
        ) as cursor:
            claimed_others = await cursor.fetchall()

        for other in claimed_others:
            other_ids = {normalize_id(str(other["p1_id"])), normalize_id(str(other["p2_id"]))}
            if p1 in other_ids or p2 in other_ids:
                return (
                    "الـ PUBG ID الذي أدخلته مسجّل باسم فريق آخر في قاعدة البيانات. "
                    "تأكد من كتابة اسم الفريق الصحيح المسجّل في lgame.gg أو تواصل معنا."
                )

        return ""

    async def _notify_refusal_channel(
        self,
        *,
        guild: discord.Guild,
        leader_id: int,
        team_name: str,
        reason: str,
    ) -> bool:
        """Post the refusal embed tagging the user in #flash｜support-chat."""
        refuse_embed = discord.Embed(
            title=f"{E_CROSS} Duo Role Request Refused — {team_name}",
            description=(
                f"تم رفض طلب رول المشاركين الخاص بـ <@{leader_id}> في **{guild.name}**.\n\n"
                f"**السبب (Why):**\n> {reason}\n\n"
                f"{E_MENTION} يُرجى تصحيح المعلومات وإعادة الإرسال في <#{1578818582295613510}>."
            ),
            color=VIVID_RED,
        )
        refuse_embed.set_thumbnail(url=TARBOUCH_THUMBNAIL)
        refuse_embed.set_footer(text="PUBG MOBILE FLASH — Rass Derb Cup • Esports PUBG MOBILE MEA")

        notify_channel = guild.get_channel(RDC_REFUSE_NOTIFY_CHANNEL_ID)
        if notify_channel is None:
            try:
                fetched = await self.bot.fetch_channel(RDC_REFUSE_NOTIFY_CHANNEL_ID)
                notify_channel = fetched if isinstance(fetched, discord.TextChannel) else None
            except discord.HTTPException:
                notify_channel = None
        if not isinstance(notify_channel, discord.TextChannel):
            return False
        try:
            await notify_channel.send(content=f"<@{leader_id}>", embed=refuse_embed)
            return True
        except discord.HTTPException:
            return False

    async def _find_id_teams(
        self, guild_id: int, pubg_id: str, exclude_team_norm: str | None = None
    ) -> list[str]:
        """Return all registered team names containing `pubg_id` (optionally excluding current team)."""
        if self.db is None or not pubg_id:
            return []
        async with self.db.execute(
            """
            SELECT team_name, team_name_norm, p1_id, p2_id
            FROM rdc_registered_teams
            WHERE guild_id = ?
            """,
            (guild_id,),
        ) as cursor:
            rows = await cursor.fetchall()
        matches: list[str] = []
        for r in rows:
            if exclude_team_norm and str(r["team_name_norm"]) == exclude_team_norm:
                continue
            if normalize_id(str(r["p1_id"])) == pubg_id or normalize_id(str(r["p2_id"])) == pubg_id:
                matches.append(str(r["team_name"]))
        return matches

    async def _diagnose_submission(
        self,
        *,
        guild_id: int,
        submitted_team: str,
        leader_id: int,
        p1: str,
        p2: str,
        team_row: Any,
        leader_exists: bool,
    ) -> str:
        """Build a field-by-field verification breakdown including cross-team ID conflict detection."""
        norm_name = normalize_team(submitted_team)
        team_ok = team_row is not None
        team_line = (
            f"{E_CHECK} **Team Name:** Found (`{team_row['team_name']}`)"
            if team_ok
            else f"{E_CROSS} **Team Name:** Not Found (`{submitted_team}`)"
        )

        leader_line = (
            f"{E_CHECK} **Leader:** Valid (<@{leader_id}>)"
            if leader_exists
            else f"{E_CROSS} **Leader:** Member Not Found (`{leader_id}`)"
        )
        if team_ok and team_row["leader_user_id"] is not None and int(team_row["leader_user_id"]) != leader_id:
            leader_line = f"{E_CROSS} **Leader:** Already claimed by <@{team_row['leader_user_id']}>"

        expected_ids: set[str] = set()
        if team_ok:
            expected_ids = {normalize_id(str(team_row["p1_id"])), normalize_id(str(team_row["p2_id"]))}

        p1_ok = team_ok and p1 in expected_ids
        p2_ok = team_ok and p2 in expected_ids and (p1 != p2 or len(expected_ids) == 1)

        p1_other = await self._find_id_teams(guild_id, p1, exclude_team_norm=norm_name if team_ok else None)
        p2_other = await self._find_id_teams(guild_id, p2, exclude_team_norm=norm_name if team_ok else None)

        if p1_ok:
            p1_line = f"{E_CHECK} **PUBG ID P1:** Matched"
            if p1_other:
                p1_line += f" *(Also in: **{', '.join(p1_other)}**)*"
        else:
            p1_line = f"{E_CROSS} **PUBG ID P1:** Not Matched"
            if p1_other:
                p1_line += f" *(Found in: **{', '.join(p1_other)}**)*"

        if p2_ok:
            p2_line = f"{E_CHECK} **PUBG ID P2:** Matched"
            if p2_other:
                p2_line += f" *(Also in: **{', '.join(p2_other)}**)*"
        else:
            p2_line = f"{E_CROSS} **PUBG ID P2:** Not Matched"
            if p2_other:
                p2_line += f" *(Found in: **{', '.join(p2_other)}**)*"

        return (
            "───────────────\n"
            f"{team_line}\n"
            f"{leader_line}\n"
            f"{p1_line}\n"
            f"{p2_line}"
        )

    def _build_log_embed(
        self,
        *,
        member_name: str,
        member_avatar: str | None,
        leader_id: int,
        official_team: str,
        p1: str,
        p2: str,
        verified: bool,
        diagnostics: str = "",
        status: str = "",
        refuse_reason: str = "",
        reviewed_by: int | None = None,
    ) -> discord.Embed:
        if status == "refused":
            status_line = f"{E_CROSS} Refused"
            color = VIVID_RED
        elif verified:
            status_line = f"{E_CHECK} Verified"
            color = VIVID_GREEN
        else:
            status_line = f"{E_CROSS} Not Verified"
            color = VIVID_RED

        embed = discord.Embed(
            color=color,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_author(name=member_name, icon_url=member_avatar)
        embed.add_field(
            name=f"{E_PUBGM_ESPORTS} Team Name",
            value=f"**{official_team}**\n-# {status_line}",
            inline=True,
        )
        embed.add_field(
            name=f"{E_MENTION} Leader",
            value=f"<@{leader_id}>\n-# `{leader_id}`",
            inline=True,
        )
        embed.add_field(name="\u200b", value="\u200b", inline=True)
        embed.add_field(
            name=f"{E_BATTLE_ROYALE} PUBG ID P1",
            value=f"`{p1}`",
            inline=True,
        )
        embed.add_field(
            name=f"{E_BATTLE_ROYALE} PUBG ID P2",
            value=f"`{p2}`",
            inline=True,
        )
        if diagnostics:
            embed.add_field(
                name="Verification Check",
                value=diagnostics,
                inline=False,
            )
        if status == "refused" and refuse_reason:
            reviewer_txt = f" by <@{reviewed_by}>" if reviewed_by else ""
            embed.add_field(
                name=f"{E_CROSS} Refusal Reason{reviewer_txt}",
                value=f"> {refuse_reason}",
                inline=False,
            )
        embed.set_image(url=LOGS_BANNER)
        embed.set_footer(text="Rass Derb Cup • RASS DERB Logs")
        return embed

    async def _send_log(
        self,
        *,
        guild: discord.Guild,
        logs_channel_id: int,
        member: discord.Member,
        submitted_team: str,
        official_team: str,
        p1: str,
        p2: str,
        verified: bool,
        failure_reason: str,
        role_status: str,
        nick_status: str,
        team_row: Any = None,
    ) -> None:
        channel = guild.get_channel(logs_channel_id)
        if channel is None:
            try:
                fetched = await self.bot.fetch_channel(logs_channel_id)
                channel = fetched if isinstance(fetched, discord.TextChannel) else None
            except discord.HTTPException:
                channel = None
        if not isinstance(channel, discord.TextChannel):
            return

        diagnostics = await self._diagnose_submission(
            guild_id=guild.id,
            submitted_team=submitted_team,
            leader_id=member.id,
            p1=p1,
            p2=p2,
            team_row=team_row,
            leader_exists=True,
        )
        status = "approved" if verified else ("refused" if failure_reason else "pending")
        embed = self._build_log_embed(
            member_name=member.display_name,
            member_avatar=member.display_avatar.url,
            leader_id=member.id,
            official_team=official_team,
            p1=p1,
            p2=p2,
            verified=verified,
            diagnostics=diagnostics,
            status=status,
            refuse_reason=failure_reason if not verified else "",
        )
        try:
            log_msg = await channel.send(embed=embed, view=DuoLogActionView(self))
            if self.db is not None:
                await self.db.execute(
                    """
                    INSERT OR REPLACE INTO rdc_role_requests
                        (log_message_id, guild_id, channel_id, leader_id, team_name, p1_id, p2_id, verified, status, refuse_reason, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                    """,
                    (
                        log_msg.id,
                        guild.id,
                        channel.id,
                        member.id,
                        official_team,
                        p1,
                        p2,
                        1 if verified else 0,
                        status,
                        failure_reason if not verified else "",
                    ),
                )
                await self.db.commit()
        except discord.HTTPException as exc:
            logger.warning("Failed to send Duo Role log: %s", exc)

    async def open_log_edit_modal(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        if not is_rdc_staff(interaction.user):
            await interaction.response.send_message(
                "<:Crossmark:1363627408804286605> Staff only (`1570834520746360852`).",
                ephemeral=True,
            )
            return
        if self.db is None or interaction.message is None:
            return
        async with self.db.execute(
            "SELECT * FROM rdc_role_requests WHERE log_message_id = ?",
            (interaction.message.id,),
        ) as cursor:
            req = await cursor.fetchone()
        if req is None:
            await interaction.response.send_message(
                "<:Crossmark:1363627408804286605> Request record not found for this log.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(
            DuoLogEditModal(
                cog=self,
                log_message_id=interaction.message.id,
                current_team=req["team_name"],
                current_leader_id=int(req["leader_id"]),
                current_p1=req["p1_id"],
                current_p2=req["p2_id"],
            )
        )

    async def handle_log_button_recheck(
        self, interaction: discord.Interaction, *, force_approve: bool
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        if not is_rdc_staff(interaction.user):
            await interaction.response.send_message(
                "<:Crossmark:1363627408804286605> Staff only (`1570834520746360852`).",
                ephemeral=True,
            )
            return
        if self.db is None or interaction.message is None:
            return
        async with self.db.execute(
            "SELECT * FROM rdc_role_requests WHERE log_message_id = ?",
            (interaction.message.id,),
        ) as cursor:
            req = await cursor.fetchone()
        if req is None:
            await interaction.response.send_message(
                "<:Crossmark:1363627408804286605> Request record not found for this log.",
                ephemeral=True,
            )
            return
        await self.handle_log_recheck(
            interaction=interaction,
            log_message_id=interaction.message.id,
            team_name=req["team_name"],
            leader_id=int(req["leader_id"]),
            p1=req["p1_id"],
            p2=req["p2_id"],
            force_approve=force_approve,
        )

    async def handle_log_recheck(
        self,
        *,
        interaction: discord.Interaction,
        log_message_id: int,
        team_name: str,
        leader_id: int,
        p1: str,
        p2: str,
        force_approve: bool,
    ) -> None:
        assert self.db is not None and interaction.guild is not None
        guild = interaction.guild
        await interaction.response.defer(ephemeral=True, thinking=True)

        norm_name = normalize_team(team_name)
        async with self.db.execute(
            "SELECT * FROM rdc_registered_teams WHERE guild_id = ? AND team_name_norm = ?",
            (guild.id, norm_name),
        ) as cursor:
            team_row = await cursor.fetchone()

        verified = force_approve
        official_team = str(team_row["team_name"]) if team_row else team_name
        reason = ""

        if not force_approve:
            if team_row is None:
                reason = "Team Name not found in database."
            elif {p1, p2} != {normalize_id(team_row["p1_id"]), normalize_id(team_row["p2_id"])}:
                reason = "PUBG IDs P1/P2 do not match registered roster."
            else:
                verified = True

        target_member = guild.get_member(leader_id)
        if target_member is None:
            try:
                target_member = await guild.fetch_member(leader_id)
            except discord.HTTPException:
                target_member = None

        if verified and target_member is not None:
            async with self.db.execute(
                "SELECT participant_role_id FROM rdc_settings WHERE guild_id = ?", (guild.id,)
            ) as cursor:
                srow = await cursor.fetchone()
            role_id = int(srow["participant_role_id"]) if srow else RDC_PARTICIPANT_ROLE_ID
            role_obj = guild.get_role(role_id)
            if role_obj is not None:
                try:
                    await target_member.add_roles(role_obj, reason="Verified by RDC Staff")
                except discord.Forbidden:
                    pass
            try:
                await target_member.edit(nick=official_team[:32], reason="Verified by RDC Staff")
            except discord.Forbidden:
                pass

            if team_row is not None:
                await self.db.execute(
                    "UPDATE rdc_registered_teams SET leader_user_id = ?, claimed_at = datetime('now') WHERE id = ?",
                    (leader_id, int(team_row["id"])),
                )
            else:
                await self.db.execute(
                    """
                    INSERT OR REPLACE INTO rdc_registered_teams
                        (guild_id, team_name, team_name_norm, p1_id, p2_id, leader_user_id, claimed_at)
                    VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
                    """,
                    (guild.id, official_team, normalize_team(official_team), p1, p2, leader_id),
                )

        status = "approved" if verified else "pending"
        await self.db.execute(
            """
            UPDATE rdc_role_requests
            SET leader_id = ?, team_name = ?, p1_id = ?, p2_id = ?, verified = ?, status = ?, refuse_reason = '', reviewed_by = ?, updated_at = datetime('now')
            WHERE log_message_id = ?
            """,
            (leader_id, official_team, p1, p2, 1 if verified else 0, status, interaction.user.id, log_message_id),
        )
        await self.db.commit()
        if verified:
            await self.refresh_all_duo_lists(guild.id)

        diagnostics = await self._diagnose_submission(
            guild_id=guild.id,
            submitted_team=team_name,
            leader_id=leader_id,
            p1=p1,
            p2=p2,
            team_row=team_row,
            leader_exists=(target_member is not None),
        )
        member_name = target_member.display_name if target_member else f"User {leader_id}"
        member_avatar = target_member.display_avatar.url if target_member else None
        updated_embed = self._build_log_embed(
            member_name=member_name,
            member_avatar=member_avatar,
            leader_id=leader_id,
            official_team=official_team,
            p1=p1,
            p2=p2,
            verified=verified,
            diagnostics=diagnostics,
            status=status,
        )
        if interaction.message is not None:
            try:
                await interaction.message.edit(embed=updated_embed, view=DuoLogActionView(self))
            except discord.HTTPException:
                pass

        if verified:
            await interaction.followup.send(
                f"<:Checkmark:1363627300339450011> **Verified!** Updated **{official_team}** for <@{leader_id}> and refreshed `/duo-list`.",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                f"<:Crossmark:1363627408804286605> **Still Not Verified:** {reason}",
                ephemeral=True,
            )

    async def open_log_refuse_modal(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        if not is_rdc_staff(interaction.user):
            await interaction.response.send_message(
                f"{E_CROSS} Staff only (`1570834520746360852`).",
                ephemeral=True,
            )
            return
        if self.db is None or interaction.message is None:
            return
        await interaction.response.send_modal(RdcRefuseModal(self, interaction.message.id))

    async def handle_log_refuse(
        self,
        *,
        interaction: discord.Interaction,
        log_message_id: int,
        reason: str,
    ) -> None:
        assert self.db is not None and interaction.guild is not None
        guild = interaction.guild
        await interaction.response.defer(ephemeral=True, thinking=True)

        async with self.db.execute(
            "SELECT * FROM rdc_role_requests WHERE log_message_id = ?",
            (log_message_id,),
        ) as cursor:
            req = await cursor.fetchone()

        if req is None:
            await interaction.followup.send(
                f"{E_CROSS} Request record not found for this log.",
                ephemeral=True,
            )
            return

        leader_id = int(req["leader_id"])
        team_name = str(req["team_name"])
        p1 = str(req["p1_id"])
        p2 = str(req["p2_id"])

        await self.db.execute(
            """
            UPDATE rdc_role_requests
            SET verified = 0, status = 'refused', refuse_reason = ?, reviewed_by = ?, updated_at = datetime('now')
            WHERE log_message_id = ?
            """,
            (reason, interaction.user.id, log_message_id),
        )
        await self.db.commit()

        norm_name = normalize_team(team_name)
        async with self.db.execute(
            "SELECT * FROM rdc_registered_teams WHERE guild_id = ? AND team_name_norm = ?",
            (guild.id, norm_name),
        ) as cursor:
            team_row = await cursor.fetchone()

        target_member = guild.get_member(leader_id)
        if target_member is None:
            try:
                target_member = await guild.fetch_member(leader_id)
            except discord.HTTPException:
                target_member = None

        diagnostics = await self._diagnose_submission(
            guild_id=guild.id,
            submitted_team=team_name,
            leader_id=leader_id,
            p1=p1,
            p2=p2,
            team_row=team_row,
            leader_exists=(target_member is not None),
        )
        member_name = target_member.display_name if target_member else f"User {leader_id}"
        member_avatar = target_member.display_avatar.url if target_member else None
        updated_embed = self._build_log_embed(
            member_name=member_name,
            member_avatar=member_avatar,
            leader_id=leader_id,
            official_team=team_name,
            p1=p1,
            p2=p2,
            verified=False,
            diagnostics=diagnostics,
            status="refused",
            refuse_reason=reason,
            reviewed_by=interaction.user.id,
        )
        if interaction.message is not None:
            try:
                await interaction.message.edit(embed=updated_embed, view=DuoLogActionView(self))
            except discord.HTTPException:
                pass

        room_sent = await self._notify_refusal_channel(
            guild=guild,
            leader_id=leader_id,
            team_name=team_name,
            reason=reason,
        )

        room_note = f"<#{RDC_REFUSE_NOTIFY_CHANNEL_ID}> ✅" if room_sent else f"<#{RDC_REFUSE_NOTIFY_CHANNEL_ID}> ❌"
        await interaction.followup.send(
            f"{E_CROSS} **Refused** request for <@{leader_id}> (**{team_name}**) • {room_note}",
            ephemeral=True,
        )

    async def handle_check_my_status(
        self, interaction: discord.Interaction, include_ids: bool = False
    ) -> None:
        """Ephemeral status check for players clicking 'Check My Status' or 'My Team'."""
        if interaction.guild is None or self.db is None:
            await interaction.response.send_message(
                f"{E_CROSS} Use this inside the server.",
                ephemeral=True,
            )
            return

        guild_id = interaction.guild.id
        user_id = interaction.user.id

        # 1. Check if already claimed in registered teams
        async with self.db.execute(
            "SELECT team_name, p1_id, p2_id FROM rdc_registered_teams WHERE guild_id = ? AND leader_user_id = ?",
            (guild_id, user_id),
        ) as cursor:
            claimed = await cursor.fetchone()

        if claimed is not None:
            embed = discord.Embed(
                title=f"{E_CHECK} Validated — {claimed['team_name']}",
                description=(
                    f"Your Duo is **validated** and your Participant Role is active!\n"
                    f"• **P1 ID:** `{claimed['p1_id']}`\n"
                    f"• **P2 ID:** `{claimed['p2_id']}`"
                ),
                color=VIVID_GREEN,
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        request_view = discord.ui.View(timeout=120)
        request_view.add_item(
            discord.ui.Button(
                label="Duo Role Request",
                style=discord.ButtonStyle.link,
                emoji=discord.PartialEmoji.from_str(E_RED_VERIFY),
                url=RDC_REQUEST_CHANNEL_URL,
            )
        )

        # 2. Check latest submission in rdc_role_requests
        async with self.db.execute(
            """
            SELECT team_name, p1_id, p2_id, verified, status, refuse_reason
            FROM rdc_role_requests
            WHERE guild_id = ? AND leader_id = ?
            ORDER BY log_message_id DESC
            LIMIT 1
            """,
            (guild_id, user_id),
        ) as cursor:
            req = await cursor.fetchone()

        if req is None:
            embed = discord.Embed(
                title=f"{E_MENTION} Not Registered / Not Requested Yet",
                description=(
                    "You haven't verified your Duo yet.\n"
                    f"Click **Duo Role Request** below to go to <#{1578818582295613510}> and claim your team!"
                ),
                color=BRAND_COLOR,
            )
            await interaction.response.send_message(embed=embed, view=request_view, ephemeral=True)
            return

        ids_block = f"\n• **P1 ID:** `{req['p1_id']}`\n• **P2 ID:** `{req['p2_id']}`" if include_ids else ""
        req_status = str(req["status"] or ("approved" if req["verified"] else "pending"))
        if req_status == "approved" or req["verified"]:
            embed = discord.Embed(
                title=f"{E_CHECK} Validated — {req['team_name']}",
                description=f"Your Duo Role Request has been **validated** by staff!{ids_block}",
                color=VIVID_GREEN,
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return
        if req_status == "refused":
            why = str(req["refuse_reason"] or "Incorrect or incomplete team details.")
            embed = discord.Embed(
                title=f"{E_CROSS} Refused — {req['team_name']}",
                description=(
                    f"Your request was **refused**.{ids_block}\n\n"
                    f"**Why:** {why}\n\n"
                    f"Click **Duo Role Request** below to fix your info in <#{1578818582295613510}>."
                ),
                color=VIVID_RED,
            )
            await interaction.response.send_message(embed=embed, view=request_view, ephemeral=True)
            return

        embed = discord.Embed(
            title=f"{E_LOADING} Check Soon — {req['team_name']}",
            description=(
                f"Your Duo Role Request is currently **pending staff review**.{ids_block}\n"
                "Check back soon!"
            ),
            color=BRAND_COLOR,
        )
        await interaction.response.send_message(embed=embed, view=request_view, ephemeral=True)

    @app_commands.command(
        name="duo-announce",
        description="Post the Duo Role Request teaser announcement with Check My Status button.",
    )
    @app_commands.describe(
        channel="Target channel (defaults to current channel, e.g. #flash｜management for testing).",
        mention_role="Optional role to ping (e.g. @Morocco). Leave empty for test posts.",
    )
    async def duo_announce(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
        mention_role: discord.Role | None = None,
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Use this inside a server.", ephemeral=True)
            return
        if not is_rdc_staff(interaction.user):
            await interaction.response.send_message(
                f"{E_CROSS} Only RDC Staff (`1570834520746360852`) can use this command.",
                ephemeral=True,
            )
            return
        if not await ensure_premium(interaction, "Duo Verification Suite"):
            return

        target = channel or interaction.channel
        if not isinstance(target, discord.TextChannel):
            await interaction.response.send_message("Choose a valid text channel.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        embed = discord.Embed(
            title=f"{E_PUBGM_ESPORTS} DUO ROLE REQUEST — RASS DERB CUP 🇲🇦",
            description=(
                f"{E_TROPHY} **خاص بقائد الفريق (Team Leader Only)**\n"
                "إذا كنت قد سجّلت بالفعل مع شريكك في **PUBG MOBILE FLASH: Rass Derb Cup**، "
                "يُرجى من **قائد الفريق فقط** التوجّه لتأكيد بيانات الفريق والحصول على رول المشاركين الرسمي.\n\n"
                f"{E_CHECK} توجّه الآن إلى <#{1578818582295613510}> أو اضغط على **Request Your Role** لإرسال طلب التأكيد.\n"
                f"{E_LOADING} تابع حالة طلبك فوراً عبر زر **Check My Status** بالأسفل (`Validated` / `Check Soon` / `Refused`).\n\n"
                f"{E_MENTION} **شاركنا أفكارك للبطولة:**\n"
                f"اطرح مقترحاتك في <#{1572216868905947239}> — أفضل فكرة تحصل على أعلى تفاعل (**Reactions**) "
                "سيقوم فريق الإدارة (**Staff**) بمناقشتها واعتماد تطبيقها في **RDC Cup**."
            ),
            color=VIVID_RED,
        )
        embed.set_thumbnail(url=TARBOUCH_THUMBNAIL)
        embed.set_footer(text="PUBG MOBILE FLASH — Rass Derb Cup • Esports PUBG MOBILE MEA")

        content = f"||{mention_role.mention}||" if mention_role else None
        view = DuoAnnounceView(self)

        if TEASER_BLUR_PATH.exists():
            file = discord.File(TEASER_BLUR_PATH, filename="duo_teaser_blur.jpg")
            embed.set_image(url="attachment://duo_teaser_blur.jpg")
            msg = await target.send(content=content, embed=embed, file=file, view=view)
        else:
            embed.set_image(url=MAIN_BANNER)
            msg = await target.send(content=content, embed=embed, view=view)

        await interaction.followup.send(
            f"{E_CHECK} Posted Duo Role Request announcement in {target.mention} (`{msg.id}`).",
            ephemeral=True,
        )

    async def handle_duo_list_page(self, interaction: discord.Interaction, delta: int) -> None:
        """Switch /duo-list page when a user clicks ◀️ or ▶️."""
        if interaction.guild is None or interaction.message is None or self.db is None:
            return
        teams = await self._list_teams(interaction.guild.id)
        embeds = build_duo_list_embeds(teams)
        total_pages = len(embeds)
        is_ephemeral = bool(interaction.message.flags.ephemeral)

        current_idx = 0
        if not is_ephemeral:
            async with self.db.execute(
                "SELECT page_index FROM rdc_duo_list_messages WHERE message_id = ?",
                (interaction.message.id,),
            ) as cursor:
                row = await cursor.fetchone()
            if row and row["page_index"] is not None:
                current_idx = int(row["page_index"])
        elif interaction.message.embeds:
            footer_text = interaction.message.embeds[0].footer.text or ""
            if "Page " in footer_text:
                try:
                    page_part = footer_text.split("Page ")[-1].split("/")[0].strip()
                    current_idx = max(0, int(page_part) - 1)
                except ValueError:
                    current_idx = 0

        new_idx = (current_idx + delta) % total_pages

        if not is_ephemeral:
            await self.db.execute(
                """
                INSERT OR REPLACE INTO rdc_duo_list_messages (message_id, guild_id, channel_id, page_index)
                VALUES (?, ?, ?, ?)
                """,
                (interaction.message.id, interaction.guild.id, interaction.channel_id or 0, new_idx),
            )
            await self.db.commit()

        await interaction.response.edit_message(
            embed=embeds[new_idx],
            view=DuoListPaginationView(self, include_search=not is_ephemeral),
        )

    async def handle_duo_list_search(self, interaction: discord.Interaction, query: str) -> None:
        """Search registered Duos by Team Name or PUBG ID and reply ephemerally."""
        if interaction.guild is None or self.db is None:
            await interaction.response.send_message("Use this inside a server.", ephemeral=True)
            return

        q = query.strip()
        like_pat = f"%{q}%"
        norm_like = f"%{normalize_team(q)}%"
        async with self.db.execute(
            """
            SELECT team_name, p1_id, p2_id, leader_user_id
            FROM rdc_registered_teams
            WHERE guild_id = ?
              AND (team_name_norm LIKE ? OR p1_id LIKE ? OR p2_id LIKE ?)
            ORDER BY id ASC
            LIMIT 10
            """,
            (interaction.guild.id, norm_like, like_pat, like_pat),
        ) as cursor:
            rows = await cursor.fetchall()

        if not rows:
            await interaction.response.send_message(
                f"{E_CROSS} No registered team found matching **`{q}`**.",
                ephemeral=True,
            )
            return

        lines: list[str] = []
        for r in rows:
            leader_id = r["leader_user_id"]
            if leader_id:
                status = f"{E_CHECK} **Verified** — <@{leader_id}> (`{leader_id}`)"
            else:
                status = f"{E_LOADING} **Not Verified Yet** (`Aucun`)"
            lines.append(
                f"**{r['team_name']}**\n"
                f"• Status: {status}\n"
                f"• P1: `{r['p1_id']}` • P2: `{r['p2_id']}`"
            )

        embed = discord.Embed(
            title=f"{E_SEARCH} Search Results for `{q}`",
            description="\n\n".join(lines),
            color=BRAND_COLOR,
        )
        embed.set_thumbnail(url=TARBOUCH_THUMBNAIL)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _list_teams(self, guild_id: int) -> list[dict[str, Any]]:
        assert self.db is not None
        async with self.db.execute(
            """
            SELECT * FROM rdc_registered_teams
            WHERE guild_id = ?
            ORDER BY id ASC
            """,
            (guild_id,),
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def refresh_all_duo_lists(self, guild_id: int) -> None:
        """Dynamically edit all posted /duo-list messages in this guild."""
        if self.db is None:
            return
        teams = await self._list_teams(guild_id)
        embeds = build_duo_list_embeds(teams)

        async with self.db.execute(
            "SELECT message_id, channel_id, page_index FROM rdc_duo_list_messages WHERE guild_id = ?",
            (guild_id,),
        ) as cursor:
            targets = await cursor.fetchall()

        for row in targets:
            page_idx = int(row["page_index"]) if row["page_index"] is not None else 0
            if page_idx >= len(embeds):
                page_idx = len(embeds) - 1
            channel = self.bot.get_channel(int(row["channel_id"]))
            if channel is None:
                try:
                    channel = await self.bot.fetch_channel(int(row["channel_id"]))
                except discord.HTTPException:
                    continue
            if not hasattr(channel, "fetch_message"):
                continue
            try:
                msg = await channel.fetch_message(int(row["message_id"]))
                await msg.edit(embed=embeds[page_idx], view=DuoListPaginationView(self))
            except discord.NotFound:
                await self.db.execute(
                    "DELETE FROM rdc_duo_list_messages WHERE message_id = ?",
                    (int(row["message_id"]),),
                )
                await self.db.commit()
            except discord.HTTPException:
                pass


async def setup(bot: RassDerbBot) -> None:
    cog = DuoRolesCog(bot)
    bot.add_view(DuoRequestButtonView(cog))
    bot.add_view(DuoLogActionView(cog))
    bot.add_view(DuoAnnounceView(cog))
    bot.add_view(DuoListPaginationView(cog))
    await bot.add_cog(cog)
