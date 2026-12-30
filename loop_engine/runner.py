from __future__ import annotations

import subprocess
import time
import shlex
from pathlib import Path

from .safety import SafetyError, validate_command
from .token_usage import usage_record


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
        self.last_usage: dict = {}

    def run(self, role: str, command: str, prompt: str = "", *, model_route: dict | None = None) -> tuple[bool, str, float]:
        validate_command(command)
        if "{model}" in command:
            command = command.replace("{model}", (model_route or {}).get("model", "provider-default"))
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
            duration = time.monotonic() - started
            final_output = f"{output}\n{role} timed out"
            self.last_usage = usage_record(role, prompt, final_output, duration, False, model_route=model_route)
            return False, final_output, duration
        output = _text(result.stdout)
        stderr = _text(result.stderr)
        if stderr:
            output += "\n[stderr]\n" + stderr
        duration = time.monotonic() - started
        output = output.strip()
        ok = result.returncode == 0
        self.last_usage = usage_record(role, prompt, output, duration, ok, model_route=model_route)
        return ok, output, duration


def run_check(repo: Path, command: str, deadline: float) -> tuple[bool, str, float]:
    return CommandRunner(repo, deadline).run("tester", command)
