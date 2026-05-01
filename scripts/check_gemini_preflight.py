#!/usr/bin/env python3
"""Check Gemini CLI auth and quota status via its interactive startup screen."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import time

if os.name != "nt":
    import fcntl
    import pty
    import select
    import signal
    import struct
    import termios


ANSI_RE = re.compile(
    r"""
    \x1B
    (?:
      \[[0-?]*[ -/]*[@-~]
      |\][^\x07]*(?:\x07|\x1B\\)
      |[PX^_].*?\x1B\\
      |[@-Z\\-_]
    )
    """,
    re.VERBOSE | re.DOTALL,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Start Gemini CLI briefly and capture auth, plan, and quota status."
    )
    parser.add_argument("--cwd", default=os.getcwd(), help="Working directory for Gemini CLI.")
    parser.add_argument("--model", help="Optional model to request during preflight.")
    parser.add_argument("--timeout", type=int, default=60, help="Timeout in seconds.")
    parser.add_argument("--output-file", help="Optional Markdown file for captured status.")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of text.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cwd = pathlib.Path(args.cwd).expanduser().resolve()
    if not cwd.is_dir():
        print(f"Working directory not found: {cwd}", file=sys.stderr)
        return 2

    result = run_probe(cwd, args.timeout, args.model)
    status = parse_status(result["clean_output"])
    payload = {**result, **status, "cwd": str(cwd), "requested_model": args.model}
    infer_noninteractive_status(payload)
    exit_code = classify(payload)
    payload["exit_code"] = exit_code

    if args.output_file:
        write_markdown(args.output_file, payload)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(render_text(payload))

    return exit_code


def run_probe(cwd: pathlib.Path, timeout: int, model: str | None) -> dict[str, object]:
    if os.name == "nt":
        return run_windows_probe(cwd, timeout, model)
    return run_posix_interactive_probe(cwd, timeout, model)


def run_posix_interactive_probe(
    cwd: pathlib.Path, timeout: int, model: str | None
) -> dict[str, object]:
    master_fd, slave_fd = pty.openpty()
    set_pty_size(slave_fd, rows=40, cols=120)
    env = os.environ.copy()
    env.setdefault("TERM", "xterm-256color")
    env.setdefault("COLORTERM", "truecolor")

    try:
        command = ["gemini", "--skip-trust"]
        if model:
            command.extend(["--model", model])
        proc = subprocess.Popen(
            command,
            cwd=str(cwd),
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            env=env,
            start_new_session=True,
            close_fds=True,
        )
    except FileNotFoundError:
        os.close(master_fd)
        os.close(slave_fd)
        return {
            "ok": False,
            "timed_out": False,
            "raw_output": "",
            "clean_output": "gemini executable not found in PATH.",
        }
    finally:
        try:
            os.close(slave_fd)
        except OSError:
            pass

    chunks: list[bytes] = []
    deadline = time.monotonic() + timeout
    quit_sent = False
    quit_sent_at: float | None = None
    auth_seen_at: float | None = None
    probe_complete = False
    forced_terminated_after_capture = False

    try:
        while time.monotonic() < deadline:
            readable, _, _ = select.select([master_fd], [], [], 0.25)
            if readable:
                try:
                    data = os.read(master_fd, 8192)
                except OSError:
                    break
                if not data:
                    break
                chunks.append(data)

            clean = strip_ansi(b"".join(chunks).decode("utf-8", errors="replace"))
            if "Signed in with" in clean and auth_seen_at is None:
                auth_seen_at = time.monotonic()
            waited_after_auth = (
                auth_seen_at is not None and time.monotonic() - auth_seen_at > 8
            )
            ready = (
                "Type your message" in clean
                or "Signed in with" in clean and "quota" in clean
                or "Signed in with" in clean and waited_after_auth
                or "GEMINI_API_KEY" in clean
                or "Manual authorization is required" in clean
            )
            if ready and not quit_sent:
                try:
                    os.write(master_fd, b"/quit\r\r")
                    quit_sent = True
                    quit_sent_at = time.monotonic()
                except OSError:
                    break

            if quit_sent and proc.poll() is not None:
                probe_complete = True
                break

            if quit_sent_at is not None and time.monotonic() - quit_sent_at > 5:
                forced_terminated_after_capture = True
                probe_complete = True
                terminate_process(proc)
                break

        timed_out = not probe_complete and proc.poll() is None
        if proc.poll() is None:
            terminate_process(proc)
    finally:
        try:
            os.close(master_fd)
        except OSError:
            pass

    raw = b"".join(chunks).decode("utf-8", errors="replace")
    return {
        "ok": not timed_out,
        "probe_mode": "posix-pty",
        "timed_out": timed_out,
        "forced_terminated_after_capture": forced_terminated_after_capture,
        "raw_output": raw,
        "clean_output": strip_ansi(raw),
    }


def run_windows_probe(cwd: pathlib.Path, timeout: int, model: str | None) -> dict[str, object]:
    command = ["gemini", "--skip-trust"]
    if model:
        command.extend(["--model", model])
    command.extend(["-p", "Reply with exactly: GEMINI_PREFLIGHT_OK"])

    try:
        result = subprocess.run(
            command,
            cwd=str(cwd),
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return {
            "ok": False,
            "probe_mode": "windows-subprocess",
            "timed_out": False,
            "raw_output": "",
            "clean_output": "gemini executable not found in PATH.",
            "noninteractive_exit_code": 127,
        }
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        raw = f"{stdout}\n{stderr}"
        return {
            "ok": False,
            "probe_mode": "windows-subprocess",
            "timed_out": True,
            "raw_output": raw,
            "clean_output": strip_ansi(raw),
            "noninteractive_exit_code": 124,
        }

    raw = f"{result.stdout}\n{result.stderr}"
    return {
        "ok": result.returncode == 0,
        "probe_mode": "windows-subprocess",
        "timed_out": False,
        "raw_output": raw,
        "clean_output": strip_ansi(raw),
        "noninteractive_exit_code": result.returncode,
    }


def set_pty_size(fd: int, rows: int, cols: int) -> None:
    if os.name == "nt":
        return
    try:
        size = struct.pack("HHHH", rows, cols, 0, 0)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, size)
    except OSError:
        pass


def terminate_process(proc: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        return

    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=3)
    except Exception:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            pass


def strip_ansi(text: str) -> str:
    text = ANSI_RE.sub("", text)
    text = text.replace("\r", "\n")
    return "\n".join(line.rstrip() for line in text.splitlines() if line.strip())


def parse_status(clean: str) -> dict[str, object]:
    auth_line = find_last_line(clean, "Signed in with")
    plan_line = find_last_line(clean, "Plan:")
    quota_line = ""
    for line in clean.splitlines():
        if re.search(r"\bquota\b", line, re.IGNORECASE) or re.search(r"\b\d+%\s+used\b", line):
            quota_line = line.strip()

    quota_percent = None
    match = re.search(r"\b(\d+(?:\.\d+)?)%\s+used\b", quota_line)
    if match:
        quota_percent = float(match.group(1))
    quota_remaining_percent = None
    if quota_percent is not None:
        quota_remaining_percent = max(0.0, 100.0 - quota_percent)

    auth_type = None
    if auth_line:
        auth_line = auth_line[auth_line.find("Signed in with") :].strip()
        auth_type = auth_line.split("Signed in with", 1)[1].split("/auth", 1)[0].strip()
    if plan_line:
        plan_line = plan_line[plan_line.find("Plan:") :].strip()

    return {
        "authenticated": bool(auth_line),
        "auth_line": auth_line,
        "auth_type": auth_type,
        "plan_line": plan_line,
        "quota_line": quota_line,
        "quota_used_percent": quota_percent,
        "quota_remaining_percent": quota_remaining_percent,
    }


def infer_noninteractive_status(payload: dict[str, object]) -> None:
    if payload.get("authenticated"):
        return
    if payload.get("noninteractive_exit_code") == 0:
        payload["authenticated"] = True
        payload["auth_line"] = "inferred from successful non-interactive Gemini CLI run"
        payload["auth_type"] = "unknown"


def find_last_line(text: str, needle: str) -> str:
    found = ""
    for line in text.splitlines():
        if needle in line:
            found = line.strip()
    return found


def classify(payload: dict[str, object]) -> int:
    clean = str(payload.get("clean_output", ""))
    if payload.get("timed_out"):
        return 124
    if "gemini executable not found" in clean:
        return 127
    if "GEMINI_API_KEY" in clean or "Manual authorization is required" in clean:
        return 41
    if not payload.get("authenticated"):
        return 42
    return 0


def render_text(payload: dict[str, object]) -> str:
    lines = [
        "Gemini CLI preflight",
        f"- Probe mode: {payload.get('probe_mode') or 'unknown'}",
        f"- Requested model: {payload.get('requested_model') or 'default'}",
        f"- Authenticated: {payload.get('authenticated')}",
        f"- Auth: {payload.get('auth_line') or 'unknown'}",
        f"- Plan: {payload.get('plan_line') or 'unknown'}",
        f"- Quota: {payload.get('quota_line') or 'unknown'}",
        f"- Quota remaining: {payload.get('quota_remaining_percent')}",
        f"- Timed out: {payload.get('timed_out')}",
        f"- Non-interactive exit code: {payload.get('noninteractive_exit_code')}",
        f"- Forced terminated after capture: {payload.get('forced_terminated_after_capture')}",
    ]
    return "\n".join(lines)


def write_markdown(output_file: str, payload: dict[str, object]) -> None:
    output_path = pathlib.Path(output_file).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = [
        "# Gemini CLI Preflight",
        "",
        f"- Probe mode: `{payload.get('probe_mode') or 'unknown'}`",
        f"- Authenticated: `{payload.get('authenticated')}`",
        f"- Requested model: `{payload.get('requested_model') or 'default'}`",
        f"- Auth: `{payload.get('auth_line') or 'unknown'}`",
        f"- Plan: `{payload.get('plan_line') or 'unknown'}`",
        f"- Quota: `{payload.get('quota_line') or 'unknown'}`",
        f"- Quota used percent: `{payload.get('quota_used_percent')}`",
        f"- Quota remaining percent: `{payload.get('quota_remaining_percent')}`",
        f"- Timed out: `{payload.get('timed_out')}`",
        f"- Non-interactive exit code: `{payload.get('noninteractive_exit_code')}`",
        f"- Forced terminated after capture: `{payload.get('forced_terminated_after_capture')}`",
        f"- Exit code: `{payload.get('exit_code')}`",
        "",
        "## Captured Output",
        "",
        "```text",
        str(payload.get("clean_output", "")).rstrip(),
        "```",
        "",
    ]
    output_path.write_text("\n".join(content), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
