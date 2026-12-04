"""Unit tests for the DM /podcast broadcast command and live reaction tracking."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from rass_derb_bot.cogs.podcast import (
    DEFAULT_NO_EMOJI,
    DEFAULT_YES_EMOJI,
    PodcastCog,
    build_tracker_embed,
    emoji_matches,
)


class PodcastTargetResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cog = PodcastCog(bot=SimpleNamespace())
        self.human_online = SimpleNamespace(bot=False, status=discord.Status.online, id=1)
        self.human_offline = SimpleNamespace(bot=False, status=discord.Status.offline, id=2)
        self.bot_user = SimpleNamespace(bot=True, status=discord.Status.online, id=3)
        self.role = SimpleNamespace(members=[self.human_online, self.bot_user])
        self.guild = SimpleNamespace(
            members=[self.human_online, self.human_offline, self.bot_user]
        )

    def test_resolves_single_user_and_skips_bots(self) -> None:
        self.assertEqual(
            self.cog._resolve_targets(self.guild, "User", None, self.human_online),
            [self.human_online],
        )
        self.assertEqual(
            self.cog._resolve_targets(self.guild, "User", None, self.bot_user),
            [],
        )

    def test_resolves_role_members_without_bots(self) -> None:
        self.assertEqual(
            self.cog._resolve_targets(self.guild, "Role", self.role, None),
            [self.human_online],
        )

    def test_resolves_here_excludes_offline_and_bots(self) -> None:
        self.assertEqual(
            self.cog._resolve_targets(self.guild, "Here", None, None),
            [self.human_online],
        )

    def test_resolves_everyone_excludes_bots(self) -> None:
        self.assertEqual(
            self.cog._resolve_targets(self.guild, "Everyone", None, None),
            [self.human_online, self.human_offline],
        )

    def test_emoji_matches_custom_and_unicode(self) -> None:
        yes_partial = discord.PartialEmoji(name="Checkmark", id=1363627300339450011)
        no_partial = discord.PartialEmoji(name="Crossmark", id=1363627408804286605)
        self.assertTrue(emoji_matches(yes_partial, DEFAULT_YES_EMOJI))
        self.assertFalse(emoji_matches(no_partial, DEFAULT_YES_EMOJI))
        self.assertTrue(emoji_matches(discord.PartialEmoji(name="✅"), "✅"))

    def test_build_tracker_embed_renders_counts(self) -> None:
        embed = build_tracker_embed(
            mention_label="@Morocco",
            requester_mention="<@922592319826427955>",
            status="Completed",
            total_targets=10,
            sent_count=8,
            failed_count=2,
            add_reactions=True,
            yes_emoji=DEFAULT_YES_EMOJI,
            no_emoji=DEFAULT_NO_EMOJI,
            yes_count=5,
            no_count=1,
        )
        self.assertEqual(embed.title, "📣 Podcast DM — Live Tracker")
        self.assertEqual(len(embed.fields), 2)
        self.assertIn("5", embed.fields[1].value)
        self.assertIn("1", embed.fields[1].value)
        self.assertIn("2", embed.fields[1].value)


class PodcastReactionTrackingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_podcast.db"
        self.tracker_msg = SimpleNamespace(edit=AsyncMock())
        self.channel = SimpleNamespace(
            id=555,
            fetch_message=AsyncMock(return_value=self.tracker_msg),
        )
        self.bot = SimpleNamespace(
            user=SimpleNamespace(id=999),
            get_channel=lambda cid: self.channel if cid == 555 else None,
        )
        # Make isinstance(channel, discord.TextChannel) check pass by mocking or testing DB state
        self.cog = PodcastCog(self.bot, db_path=self.db_path)
        await self.cog.cog_load()

    async def asyncTearDown(self) -> None:
        await self.cog.cog_unload()
        self.tmpdir.cleanup()

    async def test_tracks_dm_reaction_add_and_remove_in_db(self) -> None:
        assert self.cog.db is not None
        camp_id = await self.cog._create_campaign(
            guild_id=123,
            channel_id=555,
            tracker_message_id=777,
            requester_id=111,
            mention_label="@Morocco",
            add_reactions=True,
            yes_emoji=DEFAULT_YES_EMOJI,
            no_emoji=DEFAULT_NO_EMOJI,
            total_targets=2,
        )
        await self.cog.db.execute(
            "INSERT INTO podcast_dm_messages (message_id, campaign_id, user_id) VALUES (?, ?, ?)",
            (888, camp_id, 222),
        )
        await self.cog.db.commit()

        add_event = SimpleNamespace(
            user_id=222,
            guild_id=None,
            message_id=888,
            emoji=discord.PartialEmoji(name="Checkmark", id=1363627300339450011),
        )
        await self.cog.on_raw_reaction_add(add_event)

        async with self.cog.db.execute(
            "SELECT COUNT(*) FROM podcast_reactions WHERE campaign_id = ? AND choice = 'yes'",
            (camp_id,),
        ) as cur:
            row = await cur.fetchone()
            self.assertEqual(row[0], 1)

        await self.cog.on_raw_reaction_remove(add_event)
        async with self.cog.db.execute(
            "SELECT COUNT(*) FROM podcast_reactions WHERE campaign_id = ? AND choice = 'yes'",
            (camp_id,),
        ) as cur:
            row = await cur.fetchone()
            self.assertEqual(row[0], 0)


if __name__ == "__main__":
    unittest.main()
