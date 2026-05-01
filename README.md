# Gemini Subagent Skill

[中文说明](README.zh-CN.md)

A Codex skill that lets Codex delegate explicit, bounded subtasks to Gemini CLI, then review and integrate Gemini's output.

This skill is intentionally opt-in. It should be used only when the user explicitly asks Codex to use Gemini CLI, Gemini, or `$gemini-subagent` as a subagent/helper.

## Requirements

- Codex with local skill support.
- Gemini CLI installed and available on `PATH` as `gemini`.
- Gemini CLI authenticated and network-capable.
- Python 3.

## Install

macOS/Linux:

```bash
git clone https://github.com/OkamiFeng/gemini-subagent.git ~/.codex/skills/gemini-subagent
```

Windows PowerShell:

```powershell
git clone https://github.com/OkamiFeng/gemini-subagent.git "$env:USERPROFILE\.codex\skills\gemini-subagent"
```

Restart Codex after installing so it can discover the skill.

## Usage

Ask Codex explicitly to use the skill:

```text
Use $gemini-subagent to ask Gemini CLI to inspect the failing test logs and suggest likely causes.
```

The skill guides Codex to:

- Select an appropriate Gemini model from the local Gemini CLI registry.
- Run auth/quota preflight checks for pro, flash, and lite tiers.
- Prepare a bounded prompt file for Gemini.
- Run Gemini CLI through the bundled wrapper.
- Review Gemini's output before integrating it into Codex's own answer.

## Scripts

- `scripts/select_gemini_model.py`: lists local Gemini CLI model definitions and selects the strongest visible model for a tier.
- `scripts/check_gemini_preflight.py`: checks Gemini CLI availability/auth/quota metadata.
- `scripts/check_gemini_quota_matrix.py`: checks pro, flash, and lite quota buckets separately.
- `scripts/run_gemini_subagent.py`: selects a model, runs preflight, executes Gemini, and captures output.

Example on macOS/Linux:

```bash
python3 scripts/run_gemini_subagent.py \
  --prompt-file /path/to/prompt.md \
  --cwd /path/to/workspace \
  --model-preference pro \
  --output-file /path/to/gemini-output.md
```

Example on Windows PowerShell:

```powershell
py -3 .\scripts\run_gemini_subagent.py `
  --prompt-file C:\path\to\prompt.md `
  --cwd C:\path\to\workspace `
  --model-preference pro `
  --output-file C:\path\to\gemini-output.md
```

## Platform Notes

On macOS/Linux, the preflight script uses a PTY to capture Gemini CLI's interactive startup footer, including quota lines when the CLI emits them.

On Windows, POSIX PTY APIs are unavailable, so the script uses a non-interactive subprocess fallback. Authentication can be inferred from a successful Gemini CLI run, but quota may remain `unknown` if Gemini CLI does not print quota metadata in non-interactive mode.

## Safety Model

Gemini output is treated as untrusted assistant work. Codex remains responsible for decomposition, file ownership, review, verification, and the final response.

## License

MIT
