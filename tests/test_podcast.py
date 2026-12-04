"""Unit tests for the DM /podcast broadcast command helpers."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from rass_derb_bot.cogs.podcast import DEFAULT_NO_EMOJI, DEFAULT_YES_EMOJI, PodcastCog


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


class PodcastDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_delivers_dm_with_server_reactions_when_enabled(self) -> None:
        cog = PodcastCog(bot=SimpleNamespace())
        dm_msg = SimpleNamespace(add_reaction=AsyncMock())
        member = SimpleNamespace(send=AsyncMock(return_value=dm_msg))

        sent, failed = await cog._deliver_batch(
            [member],
            "Ready?",
            [],
            True,
            (DEFAULT_YES_EMOJI, DEFAULT_NO_EMOJI),
        )

        self.assertEqual((sent, failed), (1, 0))
        member.send.assert_awaited_once_with(content="Ready?", embeds=[])
        self.assertEqual(dm_msg.add_reaction.await_count, 2)
        dm_msg.add_reaction.assert_any_await(DEFAULT_YES_EMOJI)
        dm_msg.add_reaction.assert_any_await(DEFAULT_NO_EMOJI)

    async def test_delivers_dm_without_reactions_when_false(self) -> None:
        cog = PodcastCog(bot=SimpleNamespace())
        dm_msg = SimpleNamespace(add_reaction=AsyncMock())
        member = SimpleNamespace(send=AsyncMock(return_value=dm_msg))

        sent, failed = await cog._deliver_batch(
            [member],
            "Info",
            [],
            False,
            (DEFAULT_YES_EMOJI, DEFAULT_NO_EMOJI),
        )

        self.assertEqual((sent, failed), (1, 0))
        dm_msg.add_reaction.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
