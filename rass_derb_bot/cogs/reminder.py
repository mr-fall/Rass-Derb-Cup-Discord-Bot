"""Interactive tournament closing reminder with countdown and quick-info menu."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any, Literal

import discord
from discord import app_commands
from discord.ext import commands

from rass_derb_bot.cogs.embed import is_staff
from rass_derb_bot.services.premium import ensure_premium
from rass_derb_bot.ui.form_submission import FormSubmissionModal

if TYPE_CHECKING:
    from rass_derb_bot.bot import RassDerbBot

logger = logging.getLogger(__name__)

TARGET_GUILD_ID = 1337374824862842890
ANNOUNCEMENT_CHANNEL_ID = 1572218104581193768
RULES_CHANNEL_ID = 1572216581029896222
CHAT_CHANNEL_ID = 1572216868905947239
FIND_DUO_CHANNEL_ID = 1578382409626554448
SUPPORT_CHAT_CHANNEL_ID = 1573156187313279057
OPEN_TICKETS_CHANNEL_ID = 1572221063599890572
QA_LOGS_CHANNEL_ID = 1572954164353568959

# Dec 6, 2026 23:59 UTC+1 (Morocco)
DEFAULT_CLOSE_TIMESTAMP = 1796597940
BRAND_COLOR = 44799  # #00AEFF

TARBOUCH_THUMBNAIL = "https://cdn.discordapp.com/attachments/1570837395190976583/1572315153351844100/tarbouch-CX9vNw5B.png?ex=6b13acd8&is=6b125b58&hm=5a7837b05a078a6c1cea503daf7a928235597886d0d1085f58021d3bf3669139&"
MAIN_BANNER = "https://cdn.discordapp.com/attachments/1570837395190976583/1572417416254722139/image.png?ex=6b136356&is=6b1211d6&hm=04cbf9e937a7b23eff3fc3dc899380865411eee93e9a274bc40b1641d349ba13&"
PRIZE_BANNER = "https://cdn.discordapp.com/attachments/1570837395190976583/1572417914269605918/image.png?ex=6b1363cc&is=6b12124c&hm=cb21541e94a86a8ba8c7efb4ff7576d5654ab97474e3c22892f9a1e3e4888c4a&"
RULES_BANNER = "https://cdn.discordapp.com/attachments/1570837395190976583/1572315798381404303/image.png?ex=6b13ad72&is=6b125bf2&hm=1bc36891293b7c2a5e5e45aeada14493f35551609a227b6d4cba47851249cb6a&"


def build_reminder_embed(close_timestamp: int = DEFAULT_CLOSE_TIMESTAMP) -> discord.Embed:
    """Build the main tournament closing reminder embed matching #flash｜announcement."""
    embed = discord.Embed(
        title="<:PUBGMEsports:1363928965940514987> FINAL CALL — REGISTRATION CLOSES SOON! 🇲🇦",
        description=(
            "<:Battle_Royale:1366930329687953451> **تذكير مهم لجميع لاعبي المغرب (`@Morocco`)!**\n"
            "⚠️ **ما بقى والو ويتسد التسجيل!** التسجيل في بطولة **PUBG MOBILE FLASH: Rass Derb Cup** غادي يتقفل قريباً جداً!\n\n"
            f"⏳ **إغلاق التسجيل:** <t:{close_timestamp}:R>\n"
            f"📅 **الموعد الدقيق:** <t:{close_timestamp}:F>\n\n"
            "<:Checkmark:1363627300339450011> **سجّل فريقك (Duo) دابا قبل ما يفوت الأوان:**\n"
            "🔗 **رابط التسجيل:** [pubgm.lgame.gg](https://pubgm.lgame.gg/)"
        ),
        color=BRAND_COLOR,
    )
    embed.set_thumbnail(url=TARBOUCH_THUMBNAIL)
    embed.add_field(
        name="<:Events:1363933627485786353> المراحل القادمة",
        value=(
            "• **Qualifiers:** 7 – 10 Dec (Online)\n"
            "• **Play-ins:** 12 – 13 Dec (Broadcast + Wheel)\n"
            "• **Grand Final:** (Offline Live)"
        ),
        inline=True,
    )
    embed.add_field(
        name="<a:Trophy:1363929230244581416> الجائزة الكبرى",
        value=(
            "• **Total:** `30,000 MAD`\n"
            "• **Mode:** `Duos (Phone Only)`\n"
            "• **Client:** `PUBG MOBILE & FLASH`"
        ),
        inline=True,
    )
    embed.add_field(
        name="<:Pubgm_mention:1366459209100558456> اختر من القائمة أسفله لمعرفة التفاصيل",
        value="استعمل القائمة المنسدلة تحت هاد الرسالة باش تشوف **الجوائز**، **القوانين PDF**، **خريطة السيرفر**، أو **طرح سؤال** مباشرة!",
        inline=False,
    )
    embed.set_image(url=MAIN_BANNER)
    embed.set_footer(text="PUBG MOBILE FLASH — Rass Derb Cup • Esports PUBG MOBILE MEA")
    return embed


def build_cash_prize_embed() -> discord.Embed:
    """Ephemeral embed showing the Cash Prize breakdown."""
    embed = discord.Embed(
        title="<a:Trophy:1363929230244581416> 30,000 MAD CASH PRIZE POOL",
        description=(
            "توزيع الجوائز المالية الرسمية لبطولة **PUBG MOBILE FLASH: Rass Derb Cup**:\n\n"
            "🥇 **1st Place:** `15,000 MAD`\n"
            "🥈 **2nd Place:** `10,000 MAD`\n"
            "🥉 **3rd Place:** `5,000 MAD`\n\n"
            "💳 *تُدفع الجوائز عبر تحويل رقمي موثق بعد التحقق من الهوية والـ UID المسجل (Section 13).*"
        ),
        color=BRAND_COLOR,
    )
    embed.set_image(url=PRIZE_BANNER)
    embed.set_footer(text="Rass Derb Cup • Official Prize Pool")
    return embed


def build_rulebook_embed() -> discord.Embed:
    """Ephemeral embed summarizing key rules with direct link to #flash｜rules PDF."""
    embed = discord.Embed(
        title="📜 OFFICIAL TOURNAMENT RULEBOOK (PDF)",
        description=(
            "أهم القوانين قبل التسجيل في **PUBG MOBILE FLASH: Rass Derb Cup**:\n\n"
            "• **النظام:** Duo (لاعبين فقط، بدون بدلاء، فريق واحد لكل لاعب).\n"
            "• **العمر:** 16+ سنة (16–17 بموافقة ولي الأمر).\n"
            "• **الأجهزة:** الهاتف فقط (**PUBG MOBILE** أو **PUBG MOBILE FLASH** Cross-Play). المحاكي والآيباد ممنوعين.\n"
            "• **الالتزام:** الحضور الشخصي مطلوب للـ **Grand Final (Offline Live)** للفرق الـ 4 المتأهلة.\n\n"
            f"📥 **لتحميل ملف القوانين الكامل (PDF):** اضغط على الزر أسفله للانتقال مباشرة إلى <#{RULES_CHANNEL_ID}>."
        ),
        color=BRAND_COLOR,
    )
    embed.set_image(url=RULES_BANNER)
    embed.set_footer(text="Rass Derb Cup • Official Rulebook")
    return embed


def build_map_server_embed() -> discord.Embed:
    """Ephemeral embed explaining every Flash Cup room in the server."""
    embed = discord.Embed(
        title="🗺️ MAP SERVER — دليل رومات Flash Cup RDC",
        description=(
            "كل روم في قسم **Flash Cup RDC** داخل سيرفر **Esports PUBG MOBILE MEA** ودوره:\n\n"
            f"📢 **<#{ANNOUNCEMENT_CHANNEL_ID}>** (`#flash｜announcement`)\n"
            "الإعلانات الرسمية، جدول المباريات، البراكيت، وتحديثات البطولة.\n\n"
            f"📜 **<#{RULES_CHANNEL_ID}>** (`#flash｜rules`)\n"
            "ملخص القوانين وملف الـ **Rulebook PDF** الكامل للتحميل.\n\n"
            f"💬 **<#{CHAT_CHANNEL_ID}>** (`#flash｜chat`)\n"
            "الدردشة العامة للاعبين المشاركين في البطولة.\n\n"
            f"🔎 **<#{FIND_DUO_CHANNEL_ID}>** (`#flash｜find-your-duo`)\n"
            "للبحث عن شريك **Duo** جاهز عبر نموذج النسخ المثبت.\n\n"
            f"🛠️ **<#{SUPPORT_CHAT_CHANNEL_ID}>** (`#flash｜support-chat`)\n"
            "طرح الاستفسارات السريعة والمساعدة من الطاقم واللاعبين.\n\n"
            f"🎫 **<#{OPEN_TICKETS_CHANNEL_ID}>** (`#flash｜open-tickets`)\n"
            "فتح تذكرة خاصة (1-on-1) مع طاقم التحكيم والإدارة للمشاكل أو الاعتراضات."
        ),
        color=BRAND_COLOR,
    )
    embed.set_thumbnail(url=TARBOUCH_THUMBNAIL)
    embed.set_footer(text="Rass Derb Cup • Server Navigation Map")
    return embed


class _ChannelLinkView(discord.ui.View):
    """Temporary link button view attached to ephemeral info responses."""

    def __init__(self, label: str, url: str) -> None:
        super().__init__(timeout=180)
        self.add_item(
            discord.ui.Button(
                style=discord.ButtonStyle.link,
                label=label,
                url=url,
            )
        )


class ReminderMenuSelect(discord.ui.Select["TournamentReminderView"]):
    def __init__(self, bot: RassDerbBot) -> None:
        options = [
            discord.SelectOption(
                label="Cash Prize",
                value="cash_prize",
                description="View the 30,000 MAD prize pool & jump to server.",
                emoji="🏆",
            ),
            discord.SelectOption(
                label="Rulebook (PDF)",
                value="rulebook",
                description="Key rules & direct link to download the PDF.",
                emoji="📜",
            ),
            discord.SelectOption(
                label="Map Server",
                value="map_server",
                description="Guide to all Flash Cup rooms in the server.",
                emoji="🗺️",
            ),
            discord.SelectOption(
                label="Ask a Question ?",
                value="ask_question",
                description="Send a question directly to the tournament staff.",
                emoji="❓",
            ),
        ]
        super().__init__(
            custom_id="rdc:reminder:menu",
            placeholder="📌 Choose what you want to know...",
            min_values=1,
            max_values=1,
            options=options,
        )
        self.bot = bot

    async def callback(self, interaction: discord.Interaction) -> None:
        choice = self.values[0]

        if choice == "cash_prize":
            view = _ChannelLinkView(
                label="Open #flash｜announcement",
                url=f"https://discord.com/channels/{TARGET_GUILD_ID}/{ANNOUNCEMENT_CHANNEL_ID}",
            )
            await interaction.response.send_message(
                embed=build_cash_prize_embed(),
                view=view,
                ephemeral=True,
            )
            return

        if choice == "rulebook":
            view = _ChannelLinkView(
                label="Download PDF in #flash｜rules",
                url=f"https://discord.com/channels/{TARGET_GUILD_ID}/{RULES_CHANNEL_ID}",
            )
            await interaction.response.send_message(
                embed=build_rulebook_embed(),
                view=view,
                ephemeral=True,
            )
            return

        if choice == "map_server":
            view = _ChannelLinkView(
                label="Open #flash｜announcement",
                url=f"https://discord.com/channels/{TARGET_GUILD_ID}/{ANNOUNCEMENT_CHANNEL_ID}",
            )
            await interaction.response.send_message(
                embed=build_map_server_embed(),
                view=view,
                ephemeral=True,
            )
            return

        if choice == "ask_question":
            modal = await self._build_qa_modal()
            await interaction.response.send_modal(modal)

    async def _build_qa_modal(self) -> FormSubmissionModal:
        """Load the live rass-derb-qa form from DB, or fall back to standard Q&A fields."""
        section: dict[str, Any] | None = None
        questions: list[dict[str, Any]] = []

        if self.bot.forms is not None:
            section = await self.bot.forms.get_section_by_slug(
                TARGET_GUILD_ID, "rass-derb-qa"
            )
            if section is not None:
                questions = await self.bot.forms.list_questions(int(section["id"]))

        if section is None or section.get("staff_channel_id") is None or not questions:
            section = {
                "id": 2,
                "guild_id": TARGET_GUILD_ID,
                "slug": "rass-derb-qa",
                "title": "RASS Derb QA",
                "staff_channel_id": QA_LOGS_CHANNEL_ID,
                "embed_color": 3049182,
                "image_url": None,
            }
            questions = [
                {
                    "id": 1,
                    "prompt": "Topic / Subject",
                    "input_style": "short",
                    "placeholder": "e.g., Registration, Rules, Schedule",
                    "required": True,
                },
                {
                    "id": 2,
                    "prompt": "Your Question",
                    "input_style": "paragraph",
                    "placeholder": "Write your question clearly here...",
                    "required": True,
                },
            ]

        return FormSubmissionModal(self.bot, section, questions, allow_dm=True)


class TournamentReminderView(discord.ui.View):
    """Persistent timeout-free view for the closing reminder (works in DMs and channels)."""

    def __init__(self, bot: RassDerbBot) -> None:
        super().__init__(timeout=None)
        self.add_item(ReminderMenuSelect(bot))


class ReminderCog(commands.Cog):
    """Send interactive tournament reminders with live countdown and Q&A integration."""

    def __init__(self, bot: RassDerbBot) -> None:
        self.bot = bot

    @app_commands.command(
        name="reminder",
        description="Send the interactive tournament closing reminder (Test DM, Channel, or Role DM).",
    )
    @app_commands.describe(
        target="Where to send: Test DM (User), Announcement Channel, or Role DM.",
        user="Target member for Test DM (defaults to you).",
        channel="Target channel for Announcement Channel (defaults to current channel).",
        mention_role="Optional role to tag in Announcement Channel (e.g., @Morocco).",
        role="Target role for Role DM (requires Server Members Intent).",
        close_timestamp="Optional Unix timestamp for countdown (default: Dec 13, 2026 23:59 Morocco).",
        skip_already_sent="True = skip members who already received a reminder DM (default True).",
    )
    async def reminder(
        self,
        interaction: discord.Interaction,
        target: Literal["Test DM (User)", "Announcement Channel", "Role DM"],
        user: discord.Member | None = None,
        channel: discord.TextChannel | None = None,
        mention_role: discord.Role | None = None,
        role: discord.Role | None = None,
        close_timestamp: int | None = None,
        skip_already_sent: bool = True,
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "This command can only be used in a server.",
                ephemeral=True,
            )
            return

        if not is_staff(interaction.user):
            await interaction.response.send_message(
                "❌ You need staff permissions to use `/reminder`.",
                ephemeral=True,
            )
            return
        if not await ensure_premium(interaction, "Tournament Reminder (/reminder)"):
            return

        ts = close_timestamp or DEFAULT_CLOSE_TIMESTAMP
        embed = build_reminder_embed(ts)
        view = TournamentReminderView(self.bot)

        if target == "Test DM (User)":
            recipient = user or interaction.user
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                await recipient.send(embed=embed, view=view)
            except discord.Forbidden:
                await interaction.followup.send(
                    f"❌ Could not send DM to {recipient.mention} (DMs are closed).",
                    ephemeral=True,
                )
                return
            await interaction.followup.send(
                f"✅ Sent test reminder DM to {recipient.mention}!",
                ephemeral=True,
            )
            return

        if target == "Announcement Channel":
            dest = channel or interaction.channel
            if not isinstance(dest, discord.TextChannel):
                await interaction.response.send_message(
                    "❌ Please choose a valid text channel.",
                    ephemeral=True,
                )
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            content = (
                f"||{mention_role.mention}|| <:PUBGMEsports:1363928965940514987> | **REGISTRATION EXTENDED TO 13 DECEMBER!**"
                if mention_role is not None
                else None
            )
            allowed = (
                discord.AllowedMentions(roles=True)
                if mention_role is not None
                else discord.AllowedMentions.none()
            )
            try:
                msg = await dest.send(
                    content=content,
                    embed=embed,
                    view=view,
                    allowed_mentions=allowed,
                )
            except discord.Forbidden:
                await interaction.followup.send(
                    f"❌ Missing permissions to post in {dest.mention}.",
                    ephemeral=True,
                )
                return
            await interaction.followup.send(
                f"✅ Posted interactive reminder in {dest.mention}: {msg.jump_url}",
                ephemeral=True,
            )
            return

        # Role DM
        if role is None:
            await interaction.response.send_message(
                "❌ Please select a `role` for **Role DM**.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        if self.bot.intents.members and not interaction.guild.chunked:
            try:
                await interaction.guild.chunk(cache=True)
            except Exception as exc:
                logger.warning("Could not chunk guild: %s", exc)

        members = [m for m in role.members if not m.bot]
        if not members:
            await interaction.followup.send(
                "❌ No members found for this role (waiting for **Server Members Intent** approval + `ENABLE_MEMBERS_INTENT=true`).",
                ephemeral=True,
            )
            return

        tracker_msg: discord.Message | None = None
        if isinstance(interaction.channel, discord.TextChannel):
            tracker_embed = discord.Embed(
                title="📣 Reminder DM — Live Delivery Tracker",
                description=(
                    f"**Target:** {role.mention}\n"
                    f"**Requested by:** {interaction.user.mention}\n"
                    "**Status:** ⏳ Sending..."
                ),
                color=BRAND_COLOR,
            )
            tracker_embed.add_field(
                name="📬 Delivery Progress",
                value=f"• **Sent:** `0 / {len(members)}`\n• **Failed / Closed DMs:** `0`",
                inline=False,
            )
            tracker_embed.set_footer(text="Rass Derb Cup • Reminder DM Tracker")
            tracker_msg = await interaction.channel.send(embed=tracker_embed)

        asyncio.create_task(
            self._send_role_dms(
                members=members,
                embed=embed,
                view=view,
                role_mention=role.mention,
                requester_mention=interaction.user.mention,
                tracker_msg=tracker_msg,
                skip_already_sent=skip_already_sent,
            )
        )
        await interaction.followup.send(
            f"📣 Started sending interactive reminder DM to **{len(members)}** member(s) in {role.mention}!",
            ephemeral=True,
        )

    async def _send_role_dms(
        self,
        *,
        members: list[discord.Member],
        embed: discord.Embed,
        view: TournamentReminderView,
        role_mention: str,
        requester_mention: str,
        tracker_msg: discord.Message | None,
        skip_already_sent: bool = True,
    ) -> None:
        sent = 0
        failed = 0
        skipped = 0
        total = len(members)
        for index, member in enumerate(members):
            already_sent = False
            if skip_already_sent and self.bot.user is not None:
                try:
                    dm = member.dm_channel or await member.create_dm()
                    async for msg in dm.history(limit=8):
                        if (
                            msg.author.id == self.bot.user.id
                            and msg.embeds
                            and msg.embeds[0].title
                            and (
                                "FINAL CALL" in msg.embeds[0].title
                                or "REGISTRATION EXTENDED" in msg.embeds[0].title
                            )
                        ):
                            already_sent = True
                            break
                except (discord.Forbidden, discord.HTTPException):
                    pass

            if already_sent:
                skipped += 1
            else:
                try:
                    await member.send(embed=embed, view=view)
                    sent += 1
                except (discord.Forbidden, discord.HTTPException):
                    failed += 1

            if tracker_msg is not None and (index + 1) % 10 == 0 and index + 1 < total:
                await self._update_tracker(
                    tracker_msg, role_mention, requester_mention, total, sent + skipped, failed, done=False
                )

            if not already_sent and index + 1 < total:
                await asyncio.sleep(1.2)

        if tracker_msg is not None:
            await self._update_tracker(
                tracker_msg, role_mention, requester_mention, total, sent + skipped, failed, done=True
            )

    async def _update_tracker(
        self,
        tracker_msg: discord.Message,
        role_mention: str,
        requester_mention: str,
        total: int,
        sent: int,
        failed: int,
        *,
        done: bool,
    ) -> None:
        status_text = "✅ Completed" if done else "⏳ Sending..."
        color = discord.Color.green() if done else BRAND_COLOR
        progress_embed = discord.Embed(
            title="📣 Reminder DM — Live Delivery Tracker",
            description=(
                f"**Target:** {role_mention}\n"
                f"**Requested by:** {requester_mention}\n"
                f"**Status:** {status_text}"
            ),
            color=color,
        )
        progress_embed.add_field(
            name="📬 Delivery Progress",
            value=f"• **Sent:** `{sent} / {total}`\n• **Failed / Closed DMs:** `{failed}`",
            inline=False,
        )
        progress_embed.set_footer(text="Rass Derb Cup • Reminder DM Tracker")
        try:
            await tracker_msg.edit(embed=progress_embed)
        except discord.HTTPException:
            pass

    @app_commands.command(
        name="reminder-update",
        description="Update previously sent /reminder DMs & fix stuck tracker status in this channel.",
    )
    @app_commands.describe(
        role="Role whose members received the reminder DM (e.g., @Morocco).",
        close_timestamp="Optional Unix timestamp for countdown (default: Dec 6, 2026 23:59 Morocco).",
    )
    async def reminder_update(
        self,
        interaction: discord.Interaction,
        role: discord.Role,
        close_timestamp: int | None = None,
    ) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Use this inside a server.", ephemeral=True)
            return
        if not is_staff(interaction.user):
            await interaction.response.send_message(
                "❌ You need staff permissions to use `/reminder-update`.",
                ephemeral=True,
            )
            return
        if not await ensure_premium(interaction, "Tournament Reminder Update (/reminder-update)"):
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        # 1. Fix any stuck '⏳ Sending...' tracker messages in the current channel
        fixed_trackers = 0
        if isinstance(interaction.channel, discord.TextChannel) and self.bot.user is not None:
            try:
                async for msg in interaction.channel.history(limit=30):
                    if msg.author.id != self.bot.user.id or not msg.embeds:
                        continue
                    emb = msg.embeds[0]
                    if (
                        emb.title == "📣 Reminder DM — Live Delivery Tracker"
                        and emb.description
                        and "⏳ Sending..." in emb.description
                    ):
                        new_emb = discord.Embed(
                            title=emb.title,
                            description=emb.description.replace(
                                "⏳ Sending...", "✅ Completed (Updated)"
                            ),
                            color=discord.Color.green(),
                        )
                        for f in emb.fields:
                            new_emb.add_field(name=f.name, value=f.value, inline=f.inline)
                        if emb.footer and emb.footer.text:
                            new_emb.set_footer(text=emb.footer.text)
                        await msg.edit(embed=new_emb)
                        fixed_trackers += 1
            except discord.HTTPException:
                pass

        # 2. Update already-sent /reminder DMs for members of the role
        if self.bot.intents.members and not interaction.guild.chunked:
            try:
                await interaction.guild.chunk(cache=True)
            except Exception as exc:
                logger.warning("Could not chunk guild: %s", exc)

        members = [m for m in role.members if not m.bot]
        updated_embed = build_reminder_embed(close_timestamp or DEFAULT_CLOSE_TIMESTAMP)
        updated_view = TournamentReminderView(self.bot)

        status_msg: discord.Message | None = None
        if isinstance(interaction.channel, discord.TextChannel):
            init_embed = discord.Embed(
                title="🔄 Updating Sent Reminder DMs...",
                description=f"**Target:** {role.mention} (`0 / {len(members)}` checked)",
                color=BRAND_COLOR,
            )
            status_msg = await interaction.channel.send(embed=init_embed)

        asyncio.create_task(
            self._update_sent_dms(
                members=members,
                embed=updated_embed,
                view=updated_view,
                role_mention=role.mention,
                status_msg=status_msg,
            )
        )

        await interaction.followup.send(
            f"✅ Fixed **{fixed_trackers}** stuck tracker message(s) and started updating sent DMs for **{len(members)}** member(s) in {role.mention}!",
            ephemeral=True,
        )

    async def _update_sent_dms(
        self,
        *,
        members: list[discord.Member],
        embed: discord.Embed,
        view: TournamentReminderView,
        role_mention: str,
        status_msg: discord.Message | None,
    ) -> None:
        if self.bot.user is None:
            return
        checked = 0
        edited = 0
        total = len(members)
        for member in members:
            checked += 1
            try:
                dm = member.dm_channel or await member.create_dm()
                async for msg in dm.history(limit=10):
                    if (
                        msg.author.id == self.bot.user.id
                        and msg.embeds
                        and msg.embeds[0].title
                        and (
                            "FINAL CALL" in msg.embeds[0].title
                            or "REGISTRATION EXTENDED" in msg.embeds[0].title
                        )
                    ):
                        await msg.edit(embed=embed, view=view)
                        edited += 1
                        break
            except (discord.Forbidden, discord.HTTPException):
                pass

            if status_msg is not None and checked % 25 == 0 and checked < total:
                try:
                    await status_msg.edit(
                        embed=discord.Embed(
                            title="🔄 Updating Sent Reminder DMs...",
                            description=(
                                f"**Target:** {role_mention}\n"
                                f"**Checked:** `{checked} / {total}`\n"
                                f"**DMs Updated:** `{edited}`"
                            ),
                            color=BRAND_COLOR,
                        )
                    )
                except discord.HTTPException:
                    pass

            if checked < total:
                await asyncio.sleep(0.5)

        if status_msg is not None:
            try:
                await status_msg.edit(
                    embed=discord.Embed(
                        title="✅ Reminder DMs Updated",
                        description=(
                            f"**Target:** {role_mention}\n"
                            f"**Checked:** `{checked} / {total}`\n"
                            f"**DMs Updated:** `{edited}`"
                        ),
                        color=discord.Color.green(),
                    )
                )
            except discord.HTTPException:
                pass


async def setup(bot: RassDerbBot) -> None:
    bot.add_view(TournamentReminderView(bot))
    await bot.add_cog(ReminderCog(bot))
