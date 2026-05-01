#!/usr/bin/env python3
"""Check Gemini CLI quota separately for pro, flash, and flash-lite tiers."""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
from typing import Any


DEFAULT_PREFERENCES = ["pro", "flash", "lite"]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Select Gemini models and check per-tier quota via Gemini CLI."
    )
    parser.add_argument("--cwd", default=".", help="Workspace for Gemini CLI.")
    parser.add_argument("--timeout", type=int, default=60, help="Timeout per model check.")
    parser.add_argument(
        "--preferences",
        default=",".join(DEFAULT_PREFERENCES),
        help="Comma-separated preferences to check, default: pro,flash,lite.",
    )
    parser.add_argument(
        "--required-model",
        help="Model that must authenticate successfully for delegation to continue.",
    )
    parser.add_argument("--output-file", help="Optional Markdown file for the quota matrix.")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of text.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cwd = pathlib.Path(args.cwd).expanduser().resolve()
    if not cwd.is_dir():
        print(f"Working directory not found: {cwd}", file=sys.stderr)
        return 2

    preferences = [item.strip() for item in args.preferences.split(",") if item.strip()]
    rows = [check_preference(cwd, preference, args.timeout) for preference in preferences]
    if args.required_model and not any(
        row.get("selected_model") == args.required_model for row in rows
    ):
        rows.append(check_model(cwd, args.required_model, args.timeout, "required"))
    payload = {
        "cwd": str(cwd),
        "required_model": args.required_model,
        "rows": rows,
    }
    exit_code = classify(payload)
    payload["exit_code"] = exit_code

    if args.output_file:
        write_markdown(args.output_file, payload)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(render_text(payload))

    return exit_code


def check_preference(cwd: pathlib.Path, preference: str, timeout: int) -> dict[str, Any]:
    selected = run_json(
        [
            sys.executable,
            str(script_path("select_gemini_model.py")),
            "--cwd",
            str(cwd),
            "--preference",
            preference,
            "--json",
        ]
    )
    model = selected.get("selected_model") or preference
    preflight = run_json(
        [
            sys.executable,
            str(script_path("check_gemini_preflight.py")),
            "--cwd",
            str(cwd),
            "--model",
            str(model),
            "--timeout",
            str(timeout),
            "--json",
        ]
    )
    return {
        "preference": preference,
        "selected_model": model,
        "selection_reason": selected.get("reason", ""),
        "model_count": len(selected.get("models", [])),
        "preflight_exit_code": preflight.get("exit_code"),
        "authenticated": preflight.get("authenticated"),
        "auth_line": preflight.get("auth_line"),
        "plan_line": preflight.get("plan_line"),
        "quota_line": preflight.get("quota_line"),
        "quota_used_percent": preflight.get("quota_used_percent"),
        "quota_remaining_percent": preflight.get("quota_remaining_percent"),
        "timed_out": preflight.get("timed_out"),
    }


def check_model(
    cwd: pathlib.Path, model: str, timeout: int, preference: str
) -> dict[str, Any]:
    preflight = run_json(
        [
            sys.executable,
            str(script_path("check_gemini_preflight.py")),
            "--cwd",
            str(cwd),
            "--model",
            model,
            "--timeout",
            str(timeout),
            "--json",
        ]
    )
    return {
        "preference": preference,
        "selected_model": model,
        "selection_reason": "explicit required model supplied",
        "model_count": None,
        "preflight_exit_code": preflight.get("exit_code"),
        "authenticated": preflight.get("authenticated"),
        "auth_line": preflight.get("auth_line"),
        "plan_line": preflight.get("plan_line"),
        "quota_line": preflight.get("quota_line"),
        "quota_used_percent": preflight.get("quota_used_percent"),
        "quota_remaining_percent": preflight.get("quota_remaining_percent"),
        "timed_out": preflight.get("timed_out"),
    }


def run_json(command: list[str]) -> dict[str, Any]:
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode != 0 and not result.stdout:
        return {"exit_code": result.returncode, "error": result.stderr.strip()}
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        payload = {"error": result.stdout.strip() or result.stderr.strip()}
    payload.setdefault("exit_code", result.returncode)
    return payload


def script_path(name: str) -> pathlib.Path:
    return pathlib.Path(__file__).with_name(name)


def classify(payload: dict[str, Any]) -> int:
    rows = payload["rows"]
    required = payload.get("required_model")
    if required:
        for row in rows:
            if row.get("selected_model") == required:
                return int(row.get("preflight_exit_code") or 0)
        return 43
    if any(row.get("authenticated") for row in rows):
        return 0
    return 42


def render_text(payload: dict[str, Any]) -> str:
    lines = [
        "Gemini quota matrix",
        f"- Required model: {payload.get('required_model') or 'none'}",
    ]
    for row in payload["rows"]:
        remaining = row.get("quota_remaining_percent")
        remaining_text = "unknown" if remaining is None else f"{remaining}%"
        lines.extend(
            [
                f"- {row['preference']}:",
                f"  model: {row.get('selected_model')}",
                f"  authenticated: {row.get('authenticated')}",
                f"  quota: {row.get('quota_line') or 'unknown'}",
                f"  remaining: {remaining_text}",
            ]
        )
    return "\n".join(lines)


def write_markdown(output_file: str, payload: dict[str, Any]) -> None:
    output_path = pathlib.Path(output_file).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Gemini Quota Matrix",
        "",
        f"- Required model: `{payload.get('required_model') or 'none'}`",
        f"- Exit code: `{payload.get('exit_code')}`",
        "",
        "| Preference | Selected model | Authenticated | Quota used | Quota remaining | Quota line |",
        "|---|---|---|---|---|---|",
    ]
    for row in payload["rows"]:
        used = row.get("quota_used_percent")
        remaining = row.get("quota_remaining_percent")
        lines.append(
            f"| `{row.get('preference')}` | `{row.get('selected_model')}` | "
            f"`{row.get('authenticated')}` | `{used}` | `{remaining}` | "
            f"`{row.get('quota_line') or 'unknown'}` |"
        )
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
