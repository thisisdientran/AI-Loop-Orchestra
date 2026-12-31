"""Small, provider-neutral token accounting for Loop runs.

Providers do not all expose usage in the same shape.  Loop therefore preserves
reported usage when available and falls back to a clearly-labelled estimate.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from typing import Any


def estimate_tokens(value: str) -> int:
    """Conservative local estimate used only when a provider gives no count."""
    return max(0, math.ceil(len(value or "") / 4))


def _number(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _find_usage(value: Any) -> dict[str, int] | None:
    if isinstance(value, dict):
        usage = value.get("usage")
        if isinstance(usage, dict):
            input_tokens = _number(usage.get("input_tokens", usage.get("prompt_tokens")))
            output_tokens = _number(usage.get("output_tokens", usage.get("completion_tokens")))
            total = _number(usage.get("total_tokens"))
            cached = _number(usage.get("cached_tokens", usage.get("cache_read_input_tokens"))) or 0
            if input_tokens is not None or output_tokens is not None or total is not None:
                input_tokens = input_tokens or 0
                output_tokens = output_tokens or 0
                return {
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": total if total is not None else input_tokens + output_tokens,
                    "cached_input_tokens": cached,
                }
        for child in value.values():
            found = _find_usage(child)
            if found:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_usage(child)
            if found:
                return found
    return None


def parse_reported_usage(output: str) -> dict[str, int] | None:
    """Parse common JSON and Codex-style text usage without depending on a CLI."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", output or ""):
        try:
            value, _ = decoder.raw_decode(output[match.start():])
        except json.JSONDecodeError:
            continue
        found = _find_usage(value)
        if found:
            return found
    match = re.search(r"(?:tokens?\s+used|total\s+tokens?)\s*[:=]?\s*([\d,]+)", output or "", re.I)
    if match:
        total = int(match.group(1).replace(",", ""))
        return {"input_tokens": 0, "output_tokens": total, "total_tokens": total, "cached_input_tokens": 0}
    return None


def route_for(role: str, *, ui_heavy: bool = False) -> dict[str, str]:
    """Choose a quality/cost intent; command templates may consume ``{model}``."""
    normalized = role.lower().replace("_", "-")
    if normalized in {"tester", "qa"}:
        return {"tier": "local", "model": "none", "reason": "tests do not need a model"}
    if normalized in {"reviewer", "ux-designer"} or ui_heavy:
        tier, reason = "quality", "independent review benefits from a stronger model"
    elif normalized == "planner":
        tier, reason = "balanced", "planning needs reliable decomposition"
    else:
        tier, reason = "economy", "implementation uses focused task context"
    # Actual provider model names are opt-in because model identifiers differ by
    # Codex installation. Commands can consume this through the {model} token.
    model = os.getenv(f"LOOP_MODEL_{tier.upper()}", "provider-default")
    return {"tier": tier, "model": model, "reason": reason}


def usage_record(
    role: str,
    prompt: str,
    output: str,
    duration_seconds: float,
    ok: bool,
    *,
    model_route: dict[str, str] | None = None,
    prior_context_hashes: set[str] | None = None,
    telemetry_output: str | None = None,
    error_kind: str = "",
) -> dict[str, Any]:
    reported = parse_reported_usage(telemetry_output if telemetry_output is not None else output)
    prompt_tokens = estimate_tokens(prompt)
    output_tokens = estimate_tokens(output)
    if reported:
        input_tokens = reported["input_tokens"] or prompt_tokens
        completion_tokens = reported["output_tokens"] or output_tokens
        total = reported["total_tokens"] or input_tokens + completion_tokens
        source = "reported"
        cached = reported.get("cached_input_tokens", 0)
    else:
        input_tokens, completion_tokens, total = prompt_tokens, output_tokens, prompt_tokens + output_tokens
        source, cached = "estimated", 0
    context_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]
    reused = min(input_tokens, cached)
    if prior_context_hashes and context_hash in prior_context_hashes:
        reused = max(reused, input_tokens)
    return {
        "role": role,
        "model": (model_route or {}).get("model", "provider-default"),
        "route": model_route or {"tier": "balanced", "model": "provider-default"},
        "input_tokens": input_tokens,
        "output_tokens": completion_tokens,
        "total_tokens": total,
        "cached_input_tokens": cached,
        "reused_context_tokens": reused,
        "prompt_tokens_estimate": prompt_tokens,
        "output_tokens_estimate": output_tokens,
        "usage_source": source,
        "context_hash": context_hash,
        "ok": ok,
        "duration_seconds": round(duration_seconds, 3),
        "error_kind": error_kind,
    }


def quality_benchmark(records: list[dict[str, Any]], *, accepted: bool, tests_passed: int, review_passed: bool) -> dict[str, Any]:
    total = sum(int(item.get("total_tokens", 0)) for item in records)
    baseline = sum(int(item.get("input_tokens", 0)) + int(item.get("output_tokens", 0)) for item in records)
    # Baseline is deliberately a local comparison estimate, not a claim about a
    # separate CLI provider. It models sending all recorded input without reuse.
    reusable = sum(int(item.get("reused_context_tokens", 0)) for item in records)
    baseline = max(total, baseline + reusable)
    saved = max(0, baseline - total)
    quality = (int(accepted) + int(tests_passed > 0) + int(review_passed)) / 3
    return {
        "quality_score": round(quality, 3),
        "successful_work_per_1k_tokens": round((quality * 1000 / total), 3) if total else 0,
        "actual_tokens": total,
        "baseline_tokens_estimate": baseline,
        "estimated_tokens_saved": saved,
        "estimated_savings_percent": round(saved * 100 / baseline, 1) if baseline else 0,
        "comparison_method": "Loop recorded usage vs repeated-context local estimate",
    }
