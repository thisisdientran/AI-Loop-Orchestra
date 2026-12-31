from __future__ import annotations

import subprocess
import time
import shlex
import os
import re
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
    def __init__(self, repo: Path, deadline: float, call_timeout_seconds: int | None = None):
        self.repo = repo
        self.deadline = deadline
        configured = int(os.getenv("LOOP_AGENT_TIMEOUT_SECONDS", "180"))
        self.call_timeout_seconds = max(1, call_timeout_seconds or configured)
        self.last_usage: dict = {}
        self.last_error_kind = ""

    @staticmethod
    def _error_kind(text: str, timed_out: bool = False) -> str:
        if timed_out:
            return "timeout"
        lowered = text.lower()
        if re.search(r"out of credits|insufficient credits|credit limit|quota", lowered):
            return "credits"
        if re.search(r"authentication required|auth required|invalid token|not authenticated|login required|unauthorized", lowered):
            return "authentication"
        return ""

    def run(self, role: str, command: str, prompt: str = "", *, model_route: dict | None = None) -> tuple[bool, str, float]:
        validate_command(command)
        if "{model}" in command:
            command = command.replace("{model}", (model_route or {}).get("model", "provider-default"))
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("maximum runtime reached")
        started = time.monotonic()
        timeout = max(1, min(remaining, self.call_timeout_seconds))
        try:
            result = subprocess.run(
                shlex.split(command),
                cwd=self.repo,
                input=prompt,
                text=True,
                capture_output=True,
                timeout=timeout,
                env=None,
            )
        except subprocess.TimeoutExpired as exc:
            output = _text(exc.stdout) + _text(exc.stderr)
            duration = time.monotonic() - started
            final_output = f"{output}\n{role} timed out"
            self.last_error_kind = "timeout"
            self.last_usage = usage_record(
                role, prompt, final_output, duration, False, model_route=model_route,
                telemetry_output=final_output, error_kind=self.last_error_kind,
            )
            return False, final_output, duration
        output = _text(result.stdout).strip()
        stderr = _text(result.stderr)
        duration = time.monotonic() - started
        ok = result.returncode == 0
        telemetry = output + ("\n" + stderr if stderr else "")
        self.last_error_kind = self._error_kind(telemetry)
        if self.last_error_kind in {"credits", "authentication"}:
            ok = False
        # Successful stderr is generally MCP/log noise. Do not feed it into the
        # next prompt or count it as the role's answer; retain it on failures.
        response = output if ok else (output + ("\n[stderr]\n" + stderr if stderr else "")).strip()
        if len(response) > 32000:
            response = response[-32000:]
        self.last_usage = usage_record(
            role, prompt, response, duration, ok, model_route=model_route,
            telemetry_output=telemetry, error_kind=self.last_error_kind,
        )
        return ok, response, duration


def run_check(repo: Path, command: str, deadline: float) -> tuple[bool, str, float]:
    return CommandRunner(repo, deadline).run("tester", command)
