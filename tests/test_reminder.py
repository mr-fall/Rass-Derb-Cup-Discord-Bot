"""Unit tests for the interactive /reminder cog and embeds."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from rass_derb_bot.cogs.reminder import (
    BRAND_COLOR,
    DEFAULT_CLOSE_TIMESTAMP,
    build_cash_prize_embed,
    build_map_server_embed,
    build_reminder_embed,
    build_rulebook_embed,
)


class ReminderEmbedTests(unittest.TestCase):
    def test_reminder_embed_contains_countdown_and_brand_color(self) -> None:
        embed = build_reminder_embed(DEFAULT_CLOSE_TIMESTAMP)
        self.assertEqual(embed.color.value, BRAND_COLOR)
        self.assertIn(f"<t:{DEFAULT_CLOSE_TIMESTAMP}:R>", embed.description or "")
        self.assertIn("pubgm.lgame.gg", embed.description or "")
        self.assertIn("• **Grand Final:** (Offline Live)", embed.fields[0].value)
        self.assertNotIn("19 Dec", embed.fields[0].value)

    def test_cash_prize_embed_shows_all_three_prizes(self) -> None:
        embed = build_cash_prize_embed()
        desc = embed.description or ""
        self.assertIn("15,000 MAD", desc)
        self.assertIn("10,000 MAD", desc)
        self.assertIn("5,000 MAD", desc)

    def test_rulebook_and_map_server_embeds_reference_channels(self) -> None:
        rules = build_rulebook_embed()
        self.assertIn("1572216581029896222", rules.description or "")
        server_map = build_map_server_embed()
        self.assertIn("1578382409626554448", server_map.description or "")
        self.assertIn("1572221063599890572", server_map.description or "")


if __name__ == "__main__":
    unittest.main()
