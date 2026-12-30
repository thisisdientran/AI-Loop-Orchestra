from __future__ import annotations

import subprocess
import time
import shlex
from pathlib import Path

from .safety import SafetyError, validate_command


def _text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


class CommandRunner:
    def __init__(self, repo: Path, deadline: float):
        self.repo = repo
        self.deadline = deadline

    def run(self, role: str, command: str, prompt: str = "") -> tuple[bool, str, float]:
        validate_command(command)
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("maximum runtime reached")
        started = time.monotonic()
        try:
            result = subprocess.run(
                shlex.split(command),
                cwd=self.repo,
                input=prompt,
                text=True,
                capture_output=True,
                timeout=max(1, remaining),
                env=None,
            )
        except subprocess.TimeoutExpired as exc:
            output = _text(exc.stdout) + _text(exc.stderr)
            return False, f"{output}\n{role} timed out", time.monotonic() - started
        output = _text(result.stdout)
        stderr = _text(result.stderr)
        if stderr:
            output += "\n[stderr]\n" + stderr
        return result.returncode == 0, output.strip(), time.monotonic() - started


def run_check(repo: Path, command: str, deadline: float) -> tuple[bool, str, float]:
    return CommandRunner(repo, deadline).run("tester", command)
