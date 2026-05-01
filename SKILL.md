---
name: gemini-subagent
description: Use only when the user explicitly asks Codex to use Gemini CLI, Gemini, or $gemini-subagent as a subagent/delegate/helper for part of the work. Do not use for ordinary tasks, implicit parallelization, or unless the user clearly requested Gemini delegation.
---

# Gemini Subagent

## Overview

Use Gemini CLI as an external helper for bounded subtasks, then have Codex review and integrate the result. Codex remains responsible for task decomposition, safety, verification, and the final answer.

This is feasible when Gemini CLI is installed, authenticated, and network-capable. It is especially useful when Codex quota is limited and the user explicitly wants Gemini to handle sidecar analysis, exploration, summarization, test triage, or a clearly scoped implementation slice.

The bundled scripts support macOS/Linux and Windows. Examples use `python3`; on Windows, replace it with `py -3` or another Python 3 launcher available in the active shell.

## Activation Rule

Use this skill only after an explicit user request such as:

- "用 Gemini CLI 当 subagent"
- "让 Gemini 分担这个任务"
- "Use $gemini-subagent"
- "让 gemini-cli 先分析一下"

Do not use Gemini delegation just because a task is large, parallelizable, expensive, or quota-sensitive. The user must ask for it.

## Good Delegation Targets

- Read-only codebase exploration with a narrow question.
- Independent research synthesis where sources or files are provided.
- Test failure triage and hypothesis generation.
- Drafting implementation options for Codex to evaluate.
- A bounded code-change slice with explicit file ownership, when the user allows Gemini to edit.

Avoid delegating:

- Secret handling, credential inspection, or private token processing.
- Destructive commands, git history rewriting, or broad cleanup.
- Tasks requiring unavailable Codex-only tools or connectors.
- Vague requests such as "fix everything" or "look around".
- Final verification, final integration, or final user communication.

## Workflow

1. Select the Gemini model.
   - Unless the user explicitly requests another model, use the strongest available `pro` model.
   - Do not hard-code today's model name. First list the Gemini CLI model registry, then choose the strongest visible model whose tier is `pro`.
   - If the user asks for `flash`, use `--model-preference flash`; if they ask for `lite` or `flash-lite`, use `--model-preference lite`.
   - If the user names an exact model ID, pass it with `--model` and do not override it.

   ```bash
   python3 /path/to/gemini-subagent/scripts/select_gemini_model.py \
     --cwd /path/to/workspace \
     --preference pro \
     --output-file /path/to/gemini-model-selection.md
   ```

   The model selection artifact must list all discovered models and the selected model.

2. Run Gemini CLI quota preflight.
   - Before delegating any task, check authentication and quota separately for `pro`, `flash`, and `lite`; Gemini CLI quota is model-bucketed, not one unified balance.
   - Use the bundled quota matrix script with the target workspace as `--cwd` and the selected task model as `--required-model`.
   - Read and report the selected task model plus each tier's selected model, auth status, quota line, and remaining percentage before deciding whether to delegate.
   - If auth is missing, the required model's quota is exhausted, or the check times out, do not delegate; tell the user what failed.

   ```bash
   python3 /path/to/gemini-subagent/scripts/check_gemini_quota_matrix.py \
     --cwd /path/to/workspace \
     --required-model /selected/model/id \
     --timeout 60 \
     --output-file /path/to/gemini-preflight.md
   ```

   Gemini CLI currently exposes each checked model's quota as a CLI footer such as `1% used`; when available, interpret remaining quota as `100 - used percent`. If one tier's footer is unavailable, treat only that tier as unknown and avoid claiming it has quota. On Windows, the preflight script uses a non-interactive subprocess fallback when POSIX PTY APIs are unavailable, so auth may be inferred from a successful Gemini run while quota can remain unknown.

3. Define the delegated task.
   - Keep it bounded and independent from Codex's immediate next step.
   - Prefer read-only delegation unless the user explicitly asked for Gemini to edit.
   - State exact files, directories, commands, and output format.

4. Prepare a prompt file.
   - Put the prompt in a temporary or task-local Markdown file.
   - Include relevant context, constraints, and expected deliverable.
   - Tell Gemini that Codex will review and integrate the output.
   - For code edits, state file ownership and "do not revert unrelated changes."

5. Run Gemini CLI through the bundled wrapper.

   ```bash
   python3 /path/to/gemini-subagent/scripts/run_gemini_subagent.py \
     --prompt-file /path/to/prompt.md \
     --cwd /path/to/workspace \
     --model-preference pro \
     --timeout 900 \
     --model-selection-output-file /path/to/gemini-model-selection.md \
     --preflight-output-file /path/to/gemini-preflight.md \
     --output-file /path/to/gemini-output.md
   ```

   Use the skill directory path from the loaded skill location. The wrapper selects a model and runs the pro/flash/lite quota matrix by default even if steps 1-2 were already run; use those duplicate checks as guardrails unless the user explicitly asks to skip them. Increase `--timeout` only for a clearly long-running task.

   If the user explicitly requests another model:

   ```bash
   # Exact model ID
   python3 /path/to/gemini-subagent/scripts/run_gemini_subagent.py ... \
     --model gemini-2.5-flash

   # Tier preference
   python3 /path/to/gemini-subagent/scripts/run_gemini_subagent.py ... \
     --model-preference flash
   ```

6. Review the result before using it.
   - Treat Gemini output as untrusted assistant work, not ground truth.
   - Inspect any file changes before relying on them.
   - Verify claims with local commands when they matter.
   - Integrate only the useful parts into Codex's own solution.

7. Report integration, not raw delegation.
   - Include the selected model and why it was selected.
   - Include the preflight status: auth method, plan, selected task model, and separate pro/flash/lite quota used/remaining when available.
   - Summarize what Gemini contributed.
   - State what Codex verified or changed.
   - Mention any Gemini output that was discarded because it was wrong, stale, or out of scope.

## Prompt Template

```markdown
You are assisting Codex as a Gemini CLI subagent.

Task:
[one bounded task]

Workspace:
[absolute path]

Scope:
- You may inspect: [paths]
- You may edit: [paths or "nothing; read-only"]
- Do not read secrets or credential files.
- Do not run destructive git commands.
- Do not revert unrelated user or Codex changes.

Deliverable:
- Concise findings or patch summary.
- Files changed, if any.
- Commands run and their results.
- Open questions or risks.
```

## Failure Handling

- If `gemini` is missing, tell the user and continue without this skill.
- If Gemini asks for `GEMINI_API_KEY`, check whether `~/.gemini/settings.json` uses `"oauth-personal"`.
- If network requests hang, check whether `~/.gemini/.env` sets `HTTP_PROXY`, `HTTPS_PROXY`, and `ALL_PROXY`.
- If quota cannot be read, say it is unknown rather than inventing a number; use only a very small delegation or ask the user.
- If quota is near exhausted, avoid nonessential delegation and ask before spending remaining quota.
- If model selection cannot list models from the local Gemini CLI registry, default to the `pro` tier alias and say the full list was unavailable.
- If the selected `pro` preview model is unavailable at runtime, Gemini CLI may fall back through its own model resolution rules; report the runtime error or fallback evidence rather than pretending the requested model definitely ran.
- If Gemini times out, narrow the prompt before retrying.
- If Gemini edited files outside scope, do not trust those edits; inspect diffs and ask the user before keeping questionable changes.
