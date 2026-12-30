import json
import unittest
from pathlib import Path


class MissionControlFixtureTests(unittest.TestCase):
    def test_fixtures_cover_major_mission_control_states(self):
        fixture_path = (
            Path(__file__).parents[1]
            / "app"
            / "src"
            / "lib"
            / "missionControlFixtures.json"
        )
        fixtures = json.loads(fixture_path.read_text(encoding="utf-8"))

        v3_states = {"planning", "delegating", "adapting", "blocked", "awaiting_approval"}
        self.assertTrue(v3_states <= set(fixtures))
        visible_sections = {
            "tasks",
            "active_work",
            "agents",
            "discoveries",
            "blockers",
            "changes",
            "review_results",
        }
        for name in v3_states:
            fixture = fixtures[name]
            with self.subTest(name=name):
                self.assertTrue(visible_sections <= fixture.keys())
                self.assertIsInstance(fixture["phase"], str)
                self.assertIsInstance(fixture["status"], str)

        self.assertEqual(fixtures["delegating"]["active_work"]["agent_id"], "ui-specialist")
        self.assertEqual(fixtures["adapting"]["review_results"][-1]["decision"], "rejected")
        self.assertTrue(fixtures["blocked"]["blockers"])
        self.assertEqual(fixtures["awaiting_approval"]["status"], "awaiting_approval")
        self.assertIn("pr_url", fixtures["awaiting_approval"])

        continuous = fixtures["continuous"]
        self.assertEqual(continuous["setup"]["preset"], "balanced")
        self.assertFalse(continuous["setup"]["external_sources_enabled"])
        self.assertEqual(continuous["preview_query"], "?fixture=<state>")
        self.assertEqual(continuous["review_viewports"], [320, 768, 1440])
        self.assertEqual(
            set(continuous["preview_states"]),
            {
                "setup", "empty", "observing", "deciding", "working",
                "evaluating", "paused", "completed", "cycle_limit",
                "time_limit", "blocked", "no_action", "regression",
                "cancelled", "awaiting_approval",
            },
        )
        self.assertEqual(
            set(continuous["phases"]),
            {"empty", "observing", "deciding", "working", "evaluating", "paused"},
        )
        self.assertEqual(
            set(continuous["terminal_states"]),
            {
                "completed", "cycle_limit", "time_limit", "blocked", "no_action",
                "regression", "cancelled", "awaiting_approval",
            },
        )
        self.assertEqual(
            set(continuous["controls"]),
            {"pause_requested", "stop_after_cycle", "end_now"},
        )


if __name__ == "__main__":
    unittest.main()
