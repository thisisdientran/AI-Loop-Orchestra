import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from loop_engine.planner_chat import build_prompt, run_chat


class FakeRunner:
    last_usage = {"total_tokens": 12, "usage_source": "reported"}
    last_error_kind = ""

    def __init__(self, *args, **kwargs):
        self.args = args

    def run(self, role, command, prompt, **kwargs):
        self.command = command
        self.prompt = prompt
        return True, "Use a short first-run checklist.", 0.1


class PlannerChatTests(unittest.TestCase):
    def test_prompt_is_conversation_only_and_compacts_history(self):
        messages = [{"role": "user", "content": str(index)} for index in range(20)]
        prompt = build_prompt(messages)
        self.assertIn("conversation only", prompt)
        self.assertIn("do not implement", prompt)
        self.assertNotIn("\nUSER: 0\n", prompt)
        self.assertIn("USER: 19", prompt)

    def test_run_chat_uses_read_only_codex_and_returns_usage(self):
        with tempfile.TemporaryDirectory() as directory, patch(
            "loop_engine.planner_chat.find_codex", return_value="/usr/local/bin/codex"
        ), patch("loop_engine.planner_chat.CommandRunner", FakeRunner):
            result = run_chat({
                "messages": [{"role": "user", "content": "Help me clarify this goal."}],
                "workspace": directory,
            })
        self.assertTrue(result["ok"])
        self.assertEqual(result["message"], "Use a short first-run checklist.")
        self.assertEqual(result["usage"]["total_tokens"], 12)

    def test_run_chat_requires_user_turn(self):
        with self.assertRaisesRegex(ValueError, "end with"):
            run_chat({"messages": [{"role": "assistant", "content": "Hi"}]})


if __name__ == "__main__":
    unittest.main()
