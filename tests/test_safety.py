import unittest

from loop_engine.safety import SafetyError, validate_command


class SafetyTests(unittest.TestCase):
    def test_blocks_destructive_commands(self):
        with self.assertRaises(SafetyError):
            validate_command("git reset --hard HEAD")
        with self.assertRaises(SafetyError):
            validate_command("git commit -am 'role commit'")
        with self.assertRaises(SafetyError):
            validate_command("git -C . reset --hard HEAD")
        with self.assertRaises(SafetyError):
            validate_command("/usr/bin/git --git-dir /tmp/repo reset --hard HEAD")
        with self.assertRaises(SafetyError):
            validate_command("git --work-tree /tmp/repo --namespace foo clean -fd")

    def test_allows_codex_exec(self):
        validate_command("codex exec --sandbox workspace-write")
        validate_command("git status --short")


if __name__ == "__main__":
    unittest.main()
