"""Unit tests for Premium server gating and anti-exploit Economy services."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from rass_derb_bot.services import economy, premium


class PremiumAndEconomyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._orig_cwd = os.getcwd()
        self._tmpdir = tempfile.TemporaryDirectory()
        os.chdir(self._tmpdir.name)

    async def asyncTearDown(self) -> None:
        os.chdir(self._orig_cwd)
        self._tmpdir.cleanup()

    async def test_official_guild_is_always_premium(self) -> None:
        status = await premium.get_guild_premium_status(1337374824862842890)
        self.assertTrue(status["active"])
        self.assertTrue(status["official"])

    async def test_grant_and_revoke_premium(self) -> None:
        gid = 999888777666555444
        before = await premium.get_guild_premium_status(gid)
        self.assertFalse(before["active"])

        await premium.grant_guild_premium(gid, granted_by=922592319826427955, days=30, plan="Pro Esports")
        after = await premium.get_guild_premium_status(gid)
        self.assertTrue(after["active"])
        self.assertEqual(after["plan"], "Pro Esports")

        revoked = await premium.revoke_guild_premium(gid)
        self.assertTrue(revoked)
        final = await premium.get_guild_premium_status(gid)
        self.assertFalse(final["active"])

    async def test_daily_claim_cooldown_and_transfer_tax(self) -> None:
        u1 = 1001
        u2 = 1002
        res = await economy.claim_daily(u1, guild_id=12345)
        self.assertTrue(res["ok"])
        self.assertEqual(res["streak"], 1)
        self.assertGreaterEqual(res["total_reward"], economy.DAILY_BASE_MIN)

        # Second claim immediately should hit cooldown
        res2 = await economy.claim_daily(u1, guild_id=12345)
        self.assertFalse(res2["ok"])
        self.assertEqual(res2["reason"], "cooldown")

        # Transfer 100 coins -> 5% tax = 5, receiver gets 95
        tx = await economy.transfer_coins(u1, u2, 100, guild_id=12345)
        self.assertTrue(tx["ok"])
        self.assertEqual(tx["tax"], 5)
        self.assertEqual(tx["received"], 95)

        p2 = await economy.get_user_profile(u2)
        self.assertEqual(p2["balance"], 95)

    async def test_admin_adjust_and_leaderboard(self) -> None:
        await economy.admin_adjust_coins(2001, 500, guild_id=1)
        await economy.admin_adjust_coins(2002, 900, guild_id=1)
        top = await economy.get_leaderboard(limit=5)
        self.assertEqual(top[0]["user_id"], 2002)
        self.assertEqual(top[1]["user_id"], 2001)

    async def test_help_layout_view_free_vs_premium(self) -> None:
        from rass_derb_bot.cogs.help import HelpLayoutView, _visible_module_keys

        free_keys = _visible_module_keys(False)
        self.assertNotIn("tournaments", free_keys)
        self.assertNotIn("broadcasts", free_keys)
        self.assertIn("economy", free_keys)

        prem_keys = _visible_module_keys(True)
        self.assertIn("tournaments", prem_keys)
        self.assertIn("broadcasts", prem_keys)

        v_free = HelpLayoutView(None, None, False, "overview")
        v_prem = HelpLayoutView(None, None, True, "tournaments")
        self.assertEqual(len(v_free.children), 1)
        self.assertEqual(len(v_prem.children), 1)

    async def test_duo_cross_team_diagnostics(self) -> None:
        from unittest.mock import MagicMock
        from rass_derb_bot.cogs.duo_roles import DuoRolesCog

        cog = DuoRolesCog(MagicMock(), db_path="rass_derb.db")
        await cog.cog_load()
        try:
            assert cog.db is not None
            await cog.db.execute(
                "INSERT INTO rdc_registered_teams (guild_id, team_name, team_name_norm, p1_id, p2_id) VALUES (?, ?, ?, ?, ?)",
                (1, "Team Alpha", "team alpha", "5111111111", "5222222222"),
            )
            await cog.db.execute(
                "INSERT INTO rdc_registered_teams (guild_id, team_name, team_name_norm, p1_id, p2_id) VALUES (?, ?, ?, ?, ?)",
                (1, "Team Beta", "team beta", "5333333333", "5444444444"),
            )
            await cog.db.commit()

            diag = await cog._diagnose_submission(
                guild_id=1,
                submitted_team="Team Alpha",
                leader_id=999,
                p1="5111111111",
                p2="5333333333",
                team_row={"team_name": "Team Alpha", "p1_id": "5111111111", "p2_id": "5222222222", "leader_user_id": None},
                leader_exists=True,
            )
            self.assertIn("PUBG ID P1:** Matched", diag)
            self.assertIn("PUBG ID P2:** Not Matched", diag)
            self.assertIn("Found in: **Team Beta**", diag)

            # Test all 5 Smart Auto-Refuse Rules
            # 1. Wrong Team Name but ID exists in Team Beta
            r1 = await cog._determine_auto_refuse_reason(
                guild_id=1, submitted_team="Wrong Name", member_id=501,
                p1="5333333333", p2="5444444444", team_row=None,
            )
            self.assertIn("اسم الفريق غير مطابق", r1)

            # 2. Correct Team Name (or close) but wrong P2 ID
            r2 = await cog._determine_auto_refuse_reason(
                guild_id=1, submitted_team="Team Alpha", member_id=501,
                p1="5111111111", p2="9999999999",
                team_row={"team_name": "Team Alpha", "p1_id": "5111111111", "p2_id": "5222222222", "leader_user_id": None},
            )
            self.assertIn("أحد أرقام الـ PUBG ID", r2)

            # 3. Clean team, but one ID already in another claimed team
            await cog.db.execute(
                "INSERT INTO rdc_registered_teams (guild_id, team_name, team_name_norm, p1_id, p2_id, leader_user_id) VALUES (?, ?, ?, ?, ?, ?)",
                (1, "Team Claimed", "team claimed", "5555555555", "5666666666", 777),
            )
            await cog.db.execute(
                "INSERT INTO rdc_registered_teams (guild_id, team_name, team_name_norm, p1_id, p2_id) VALUES (?, ?, ?, ?, ?)",
                (1, "Team Duplicate", "team duplicate", "5555555555", "5888888888"),
            )
            await cog.db.commit()
            r3 = await cog._determine_auto_refuse_reason(
                guild_id=1, submitted_team="Team Duplicate", member_id=502,
                p1="5555555555", p2="5888888888",
                team_row={"team_name": "Team Duplicate", "p1_id": "5555555555", "p2_id": "5888888888", "leader_user_id": None},
            )
            self.assertIn("مسجّل باسم فريق آخر", r3)

            # 4. Already claimed by another leader
            r4 = await cog._determine_auto_refuse_reason(
                guild_id=1, submitted_team="Team Claimed", member_id=503,
                p1="5555555555", p2="5666666666",
                team_row={"team_name": "Team Claimed", "p1_id": "5555555555", "p2_id": "5666666666", "leader_user_id": 777},
            )
            self.assertIn("تم تأكيد هذا الفريق مسبقاً", r4)

            # 5. Incomplete / not found on lgame.gg
            r5 = await cog._determine_auto_refuse_reason(
                guild_id=1, submitted_team="Ghost Team", member_id=504,
                p1="1010101010", p2="2020202020", team_row=None,
            )
            self.assertIn("لم يتم العثور على تسجيل مكتمل", r5)
        finally:
            await cog.cog_unload()


if __name__ == "__main__":
    unittest.main()
