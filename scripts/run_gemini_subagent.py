#!/usr/bin/env python3
"""Run Gemini CLI on a prompt file with timeout and captured output."""

from __future__ import annotations

import argparse
import os
import pathlib
import json
import shlex
import subprocess
import sys


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run gemini -p using a prompt file and capture stdout/stderr."
    )
    parser.add_argument("--prompt-file", required=True, help="File containing the Gemini prompt.")
    parser.add_argument("--cwd", default=os.getcwd(), help="Working directory for Gemini CLI.")
    parser.add_argument("--model", help="Explicit Gemini model name. Overrides automatic selection.")
    parser.add_argument(
        "--model-preference",
        default="pro",
        help="Automatic model preference when --model is omitted: pro, flash, or lite.",
    )
    parser.add_argument("--model-selection-output-file", help="Optional Markdown file for model selection.")
    parser.add_argument("--timeout", type=int, default=900, help="Timeout in seconds.")
    parser.add_argument("--output-file", help="Optional Markdown file for full run output.")
    parser.add_argument("--skip-preflight", action="store_true", help="Skip auth/quota preflight.")
    parser.add_argument("--preflight-timeout", type=int, default=60, help="Preflight timeout in seconds.")
    parser.add_argument("--preflight-output-file", help="Optional Markdown file for preflight output.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    prompt_path = pathlib.Path(args.prompt_file).expanduser().resolve()
    cwd = pathlib.Path(args.cwd).expanduser().resolve()

    if not prompt_path.is_file():
        print(f"Prompt file not found: {prompt_path}", file=sys.stderr)
        return 2
    if not cwd.is_dir():
        print(f"Working directory not found: {cwd}", file=sys.stderr)
        return 2

    selected_model = args.model or select_model(
        cwd, args.model_preference, args.model_selection_output_file
    )
    if not selected_model:
        print("Unable to select a Gemini model.", file=sys.stderr)
        return 2

    if not args.skip_preflight:
        preflight_code = run_preflight(
            cwd, args.preflight_timeout, args.preflight_output_file, selected_model
        )
        if preflight_code != 0:
            print(
                f"Gemini CLI preflight failed with exit code {preflight_code}; "
                "not running delegated task.",
                file=sys.stderr,
            )
            return preflight_code

    prompt = prompt_path.read_text(encoding="utf-8")
    command = ["gemini", "--model", selected_model]
    command.extend(["-p", prompt])

    try:
        result = subprocess.run(
            command,
            cwd=str(cwd),
            text=True,
            capture_output=True,
            timeout=args.timeout,
            check=False,
        )
    except FileNotFoundError:
        print("gemini executable not found in PATH.", file=sys.stderr)
        return 127
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        write_output(args.output_file, command, cwd, 124, stdout, stderr, timed_out=True)
        print(f"Gemini CLI timed out after {args.timeout}s.", file=sys.stderr)
        return 124

    write_output(args.output_file, command, cwd, result.returncode, result.stdout, result.stderr)
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    return result.returncode


def select_model(cwd: pathlib.Path, preference: str, output_file: str | None) -> str:
    script = pathlib.Path(__file__).with_name("select_gemini_model.py")
    command = [
        sys.executable,
        str(script),
        "--cwd",
        str(cwd),
        "--preference",
        preference,
        "--json",
    ]
    if output_file:
        command.extend(["--output-file", output_file])
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    if result.returncode != 0:
        if result.stdout:
            print(result.stdout, end="")
        return ""
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        print(result.stdout, end="")
        return ""
    print(
        "Gemini model selection\n"
        f"- Preference: {payload.get('preference')}\n"
        f"- Selected model: {payload.get('selected_model')}\n"
        f"- Reason: {payload.get('reason')}\n"
        f"- Models listed: {len(payload.get('models', []))}\n",
        end="",
    )
    return str(payload.get("selected_model") or "")


def run_preflight(
    cwd: pathlib.Path, timeout: int, output_file: str | None, model: str | None
) -> int:
    script = pathlib.Path(__file__).with_name("check_gemini_quota_matrix.py")
    command = [
        sys.executable,
        str(script),
        "--cwd",
        str(cwd),
        "--timeout",
        str(timeout),
    ]
    if output_file:
        command.extend(["--output-file", output_file])
    if model:
        command.extend(["--required-model", model])
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    return result.returncode


def write_output(
    output_file: str | None,
    command: list[str],
    cwd: pathlib.Path,
    exit_code: int,
    stdout: str,
    stderr: str,
    timed_out: bool = False,
) -> None:
    if not output_file:
        return

    output_path = pathlib.Path(output_file).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rendered_command = render_command_prefix(command)
    content = [
        "# Gemini Subagent Output",
        "",
        f"- Working directory: `{cwd}`",
        f"- Command prefix: `{rendered_command}`",
        f"- Exit code: `{exit_code}`",
        f"- Timed out: `{str(timed_out).lower()}`",
        "",
        "## stdout",
        "",
        "```text",
        stdout.rstrip(),
        "```",
        "",
        "## stderr",
        "",
        "```text",
        stderr.rstrip(),
        "```",
        "",
    ]
    output_path.write_text("\n".join(content), encoding="utf-8")


def render_command_prefix(command: list[str]) -> str:
    prefix = command[:3]
    if os.name == "nt":
        return subprocess.list2cmdline(prefix)
    return " ".join(shlex.quote(part) for part in prefix)


if __name__ == "__main__":
    raise SystemExit(main())
