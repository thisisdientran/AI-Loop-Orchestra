from __future__ import annotations

import re
import shlex
from pathlib import Path


FORBIDDEN_GIT = {"push", "commit", "merge", "reset", "clean", "rebase", "checkout"}
FORBIDDEN = re.compile(
    r"(?:^|\s)(?:(?:terraform|pulumi|kubectl|helm)\s+(?:apply|destroy|delete)|"
    r"(?:deploy|release)\b)",
    re.IGNORECASE,
)
SECRET_PATH = re.compile(
    r"(?:^|/)(?:\.env(?:\.|$)|\.aws(?:/|$)|.*(?:secret|credential|token|private.key).*)",
    re.IGNORECASE,
)


class SafetyError(RuntimeError):
    pass


def validate_command(command: str) -> None:
    if not command.strip():
        raise SafetyError("role command is empty")
    tokens = [token.lower() for token in shlex.split(command)]
    for index, token in enumerate(tokens):
        if Path(token).name not in {"git", "git.exe"}:
            continue
        cursor = index + 1
        while cursor < len(tokens) and tokens[cursor].startswith("-"):
            # These Git global options consume the following argument unless
            # supplied in --option=value form.
            option = tokens[cursor]
            consumes_next = option in {"-c", "--config-env", "--git-dir", "--namespace", "--work-tree"}
            cursor += 2 if consumes_next and "=" not in option else 1
        if cursor < len(tokens) and tokens[cursor] in FORBIDDEN_GIT:
            raise SafetyError(f"forbidden Git operation in role command: {command}")
    if FORBIDDEN.search(command):
        raise SafetyError(f"forbidden operation in role command: {command}")


def validate_paths(paths: list[str], repo: Path) -> None:
    for raw in paths:
        path = Path(raw)
        if path.is_absolute() or ".." in path.parts:
            raise SafetyError(f"role touched a path outside the repository: {raw}")
        if SECRET_PATH.search(path.as_posix()):
            raise SafetyError(f"role touched a protected secret path: {raw}")
