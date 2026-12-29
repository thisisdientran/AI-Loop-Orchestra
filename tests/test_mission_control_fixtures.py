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

        self.assertEqual(
            set(fixtures),
            {"planning", "delegating", "adapting", "blocked", "awaiting_approval"},
        )
        visible_sections = {
            "tasks",
            "active_work",
            "agents",
            "discoveries",
            "blockers",
            "changes",
            "review_results",
        }
        for name, fixture in fixtures.items():
            with self.subTest(name=name):
                self.assertTrue(visible_sections <= fixture.keys())
                self.assertIsInstance(fixture["phase"], str)
                self.assertIsInstance(fixture["status"], str)

        self.assertEqual(fixtures["delegating"]["active_work"]["agent_id"], "ui-specialist")
        self.assertEqual(fixtures["adapting"]["review_results"][-1]["decision"], "rejected")
        self.assertTrue(fixtures["blocked"]["blockers"])
        self.assertEqual(fixtures["awaiting_approval"]["status"], "awaiting_approval")
        self.assertIn("pr_url", fixtures["awaiting_approval"])


if __name__ == "__main__":
    unittest.main()
