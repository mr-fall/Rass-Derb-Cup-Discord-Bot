"""Duo Role Request verification system, dynamic /duo-list, and staff logs."""

from __future__ import annotations

import csv
import io
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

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
        leader_display = f"<@{leader_id}> (`{leader_id}`)" if leader_id else "`Aucun`"
        status_icon = "<:Checkmark:1363627300339450011>" if leader_id else "<a:Loading:1363940655528935504>"
        lines.append(f"`{idx:02d}.` {status_icon} **{team['team_name']}** — {leader_display}")

    # Chunk lines cleanly under Discord's 4096-char description limit
    chunks: list[list[str]] = []
    current_chunk: list[str] = []
    current_len = 0
    for line in lines:
        if current_len + len(line) + 1 > 3400 and current_chunk:
            chunks.append(current_chunk)
            current_chunk = []
            current_len = 0
        current_chunk.append(line)
        current_len += len(line) + 1
    if current_chunk:
        chunks.append(current_chunk)

    embeds: list[discord.Embed] = []
    for page_idx, chunk in enumerate(chunks, start=1):
        title = (
            "<:PUBGMEsports:1363928965940514987> REGISTERED DUOS LIST — RASS DERB CUP 🇲🇦"
            if page_idx == 1
            else f"<:PUBGMEsports:1363928965940514987> REGISTERED DUOS LIST (Page {page_idx}/{len(chunks)})"
        )
        header = (
            f"<:Events:1363933627485786353> **Verified Leaders:** `{claimed_count} / {total_count}`\n\n"
            if page_idx == 1
            else ""
        )
        embed = discord.Embed(
            title=title,
            description=header + "\n".join(chunk),
            color=BRAND_COLOR,
            timestamp=datetime.now(timezone.utc),
        )
        if page_idx == 1:
            embed.set_thumbnail(url=TARBOUCH_THUMBNAIL)
        if page_idx == len(chunks):
            embed.set_image(url=MAIN_BANNER)
            embed.set_footer(text="PUBG MOBILE FLASH — Rass Derb Cup • Auto-updates live")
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
            """
        )
        await self.db.commit()
        try:
            await self.db.execute(
                "ALTER TABLE rdc_duo_list_messages ADD COLUMN page_index INTEGER NOT NULL DEFAULT 0"
            )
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
        description="Post the live auto-updating Registered Duos List embed.",
    )
    @app_commands.describe(channel="Channel to post the Duo List (defaults to current channel).")
    async def duo_list(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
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

        target = channel or interaction.channel
        if not isinstance(target, discord.TextChannel):
            await interaction.response.send_message("Choose a valid text channel.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        teams = await self._list_teams(interaction.guild.id)
        embeds = build_duo_list_embeds(teams)

        assert self.db is not None
        first_msg: discord.Message | None = None
        for page_index, embed in enumerate(embeds):
            try:
                msg = await target.send(embed=embed)
            except discord.Forbidden:
                await interaction.followup.send(
                    f"❌ Missing permission to post in {target.mention}.",
                    ephemeral=True,
                )
                return
            if first_msg is None:
                first_msg = msg
            await self.db.execute(
                """
                INSERT OR REPLACE INTO rdc_duo_list_messages (message_id, guild_id, channel_id, page_index)
                VALUES (?, ?, ?, ?)
                """,
                (msg.id, interaction.guild.id, target.id, page_index),
            )
        await self.db.commit()

        jump = first_msg.jump_url if first_msg else target.mention
        await interaction.followup.send(
            f"✅ Posted live `/duo-list` ({len(embeds)} page(s), {len(teams)} teams) in {target.mention}: {jump}\n"
            "*(It will auto-update automatically whenever a Team Leader is verified!)*",
            ephemeral=True,
        )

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

        # Look up team by normalized team name OR matching both IDs
        norm_name = normalize_team(submitted_team)
        async with self.db.execute(
            """
            SELECT * FROM rdc_registered_teams
            WHERE guild_id = ? AND team_name_norm = ?
            """,
            (guild.id, norm_name),
        ) as cursor:
            team_row = await cursor.fetchone()

        verified = False
        failure_reason = ""
        official_team_name = submitted_team

        if team_row is None:
            failure_reason = "Team Name not found in registered database."
        else:
            official_team_name = str(team_row["team_name"])
            expected_ids = {normalize_id(team_row["p1_id"]), normalize_id(team_row["p2_id"])}
            submitted_ids = {submitted_p1, submitted_p2}
            if submitted_ids != expected_ids:
                failure_reason = "Player 1 / Player 2 IDs do not match the registered roster."
            elif (
                team_row["leader_user_id"] is not None
                and int(team_row["leader_user_id"]) != member.id
            ):
                failure_reason = f"Already claimed by <@{team_row['leader_user_id']}>."
            else:
                verified = True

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
            )

        # 5. Ephemeral response to requester (short & using server emojis)
        if verified:
            await interaction.followup.send(
                f"<:Checkmark:1363627300339450011> **Done!** Khaditi role <@&{role_id}> w tbadl pseudo l **`{official_team_name}`**.",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                "<a:Loading:1363940655528935504> **Check Soon...** Your request has been sent to staff for verification.",
                ephemeral=True,
            )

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

        status_line = (
            "<:Checkmark:1363627300339450011> Verified"
            if verified
            else "<:Crossmark:1363627408804286605> Not Verified"
        )
        embed = discord.Embed(
            color=VIVID_GREEN if verified else VIVID_RED,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_author(name=member.display_name, icon_url=member.display_avatar.url)
        embed.add_field(
            name="<:PUBGMEsports:1363928965940514987> Team Name",
            value=f"**{official_team}**\n-# {status_line}",
            inline=True,
        )
        embed.add_field(
            name="<:Pubgm_mention:1366459209100558456> Leader",
            value=f"{member.mention}\n-# `{member.id}`",
            inline=True,
        )
        embed.add_field(name="\u200b", value="\u200b", inline=True)
        embed.add_field(
            name="<:Battle_Royale:1366930329687953451> PUBG ID P1",
            value=f"`{p1}`",
            inline=True,
        )
        embed.add_field(
            name="<:Battle_Royale:1366930329687953451> PUBG ID P2",
            value=f"`{p2}`",
            inline=True,
        )
        embed.set_image(url=LOGS_BANNER)
        embed.set_footer(text="Rass Derb Cup • RASS DERB Logs")
        try:
            await channel.send(embed=embed)
        except discord.HTTPException as exc:
            logger.warning("Failed to send Duo Role log: %s", exc)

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
                continue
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
                await msg.edit(embed=embeds[page_idx])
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
    await bot.add_cog(cog)
