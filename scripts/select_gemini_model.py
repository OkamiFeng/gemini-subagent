#!/usr/bin/env python3
"""List Gemini CLI models and select the strongest model for a requested tier."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
from typing import Any


PREFERENCE_TO_TIER = {
    "pro": "pro",
    "strongest": "pro",
    "best": "pro",
    "flash": "flash",
    "lite": "flash-lite",
    "flash-lite": "flash-lite",
    "flashlite": "flash-lite",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Select a Gemini CLI model.")
    parser.add_argument(
        "--preference",
        default="pro",
        help="Model preference: pro, flash, lite/flash-lite, or an exact model id.",
    )
    parser.add_argument("--cwd", default=".", help="Workspace for project settings lookup.")
    parser.add_argument("--output-file", help="Optional Markdown file for model list and decision.")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of text.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cwd = pathlib.Path(args.cwd).expanduser().resolve()
    models = load_models(cwd)
    selected, reason = select_model(models, args.preference)
    payload = {
        "preference": args.preference,
        "selected_model": selected,
        "reason": reason,
        "models": sorted_models_for_output(models),
    }

    if args.output_file:
        write_markdown(args.output_file, payload)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(render_text(payload))

    return 0 if selected else 2


def load_models(cwd: pathlib.Path) -> dict[str, dict[str, Any]]:
    models: dict[str, dict[str, Any]] = {}
    models.update(load_builtin_models())

    for settings_path in settings_paths(cwd):
        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        custom = settings.get("modelConfigs", {}).get("modelDefinitions", {})
        if isinstance(custom, dict):
            for model_id, definition in custom.items():
                if isinstance(definition, dict):
                    models[model_id] = definition
    return models


def load_builtin_models() -> dict[str, dict[str, Any]]:
    config_doc = find_config_doc()
    if not config_doc:
        return {}

    text = config_doc.read_text(encoding="utf-8", errors="replace")
    marker = "- **`modelConfigs.modelDefinitions`**"
    start = text.find(marker)
    if start == -1:
        return {}
    block_start = text.find("```json", start)
    block_end = text.find("```", block_start + 7)
    if block_start == -1 or block_end == -1:
        return {}
    raw = text[block_start + len("```json") : block_end].strip()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def find_config_doc() -> pathlib.Path | None:
    gemini_path = shutil.which("gemini")
    candidates: list[pathlib.Path] = []
    if gemini_path:
        resolved = pathlib.Path(gemini_path).resolve()
        for parent in [resolved.parent, *resolved.parents]:
            candidates.append(parent / "bundle/docs/reference/configuration.md")
            candidates.append(parent / "docs/reference/configuration.md")
            candidates.append(
                parent / "node_modules/@google/gemini-cli/bundle/docs/reference/configuration.md"
            )
            candidates.append(
                parent / "node_modules/@google/gemini-cli/docs/reference/configuration.md"
            )
    for npm_root in npm_global_roots():
        candidates.append(npm_root / "@google/gemini-cli/bundle/docs/reference/configuration.md")
        candidates.append(npm_root / "@google/gemini-cli/docs/reference/configuration.md")
    candidates.extend(
        [
            pathlib.Path("/opt/homebrew/lib/node_modules/@google/gemini-cli/bundle/docs/reference/configuration.md"),
            pathlib.Path("/usr/local/lib/node_modules/@google/gemini-cli/bundle/docs/reference/configuration.md"),
        ]
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def npm_global_roots() -> list[pathlib.Path]:
    roots: list[pathlib.Path] = []
    try:
        result = subprocess.run(
            ["npm", "root", "-g"],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        result = None
    if result and result.returncode == 0:
        for line in result.stdout.splitlines():
            if line.strip():
                roots.append(pathlib.Path(line.strip()).expanduser())

    appdata = os.environ.get("APPDATA")
    if appdata:
        roots.append(pathlib.Path(appdata) / "npm/node_modules")

    prefix = os.environ.get("NPM_CONFIG_PREFIX")
    if prefix:
        roots.append(pathlib.Path(prefix) / "node_modules")

    unique: list[pathlib.Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root)
        if key not in seen:
            unique.append(root)
            seen.add(key)
    return unique


def settings_paths(cwd: pathlib.Path) -> list[pathlib.Path]:
    paths = [pathlib.Path.home() / ".gemini/settings.json"]
    current = cwd
    while True:
        candidate = current / ".gemini/settings.json"
        if candidate not in paths:
            paths.append(candidate)
        if (current / ".git").exists() or current == current.parent:
            break
        current = current.parent
    return paths


def select_model(models: dict[str, dict[str, Any]], preference: str) -> tuple[str, str]:
    preference = preference.strip()
    normalized = PREFERENCE_TO_TIER.get(preference.lower())
    if not normalized:
        return preference, "explicit model id supplied"

    candidates = [
        (model_id, definition)
        for model_id, definition in models.items()
        if definition.get("tier") == normalized
        and definition.get("isVisible", False) is True
        and "customtools" not in model_id
    ]
    if candidates:
        model_id, definition = max(candidates, key=lambda item: score_model(item[0], item[1]))
        return model_id, f"strongest visible {normalized} model from Gemini CLI model registry"

    if normalized in models:
        return normalized, f"no visible concrete {normalized} model found; using tier alias"
    return normalized, f"no registry entry found; using requested tier alias"


def score_model(model_id: str, definition: dict[str, Any]) -> tuple[Any, ...]:
    version = version_tuple(model_id) or version_tuple(str(definition.get("family", "")))
    features = definition.get("features", {})
    return (
        version,
        bool(features.get("thinking")),
        bool(features.get("multimodalToolUse")),
        bool(definition.get("isPreview")),
        model_id,
    )


def version_tuple(text: str) -> tuple[int, ...]:
    match = re.search(r"gemini-(\d+(?:\.\d+)*)", text)
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def sorted_models_for_output(models: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for model_id, definition in models.items():
        rows.append(
            {
                "model_id": model_id,
                "tier": definition.get("tier", "unknown"),
                "family": definition.get("family", ""),
                "isPreview": definition.get("isPreview"),
                "isVisible": definition.get("isVisible"),
                "features": definition.get("features", {}),
            }
        )
    return sorted(rows, key=lambda row: (str(row["tier"]), str(row["model_id"])))


def render_text(payload: dict[str, Any]) -> str:
    lines = [
        "Gemini model selection",
        f"- Preference: {payload['preference']}",
        f"- Selected model: {payload['selected_model']}",
        f"- Reason: {payload['reason']}",
        "- Available models:",
    ]
    for model in payload["models"]:
        lines.append(
            f"  - {model['model_id']} "
            f"(tier={model['tier']}, visible={model['isVisible']}, preview={model['isPreview']})"
        )
    return "\n".join(lines)


def write_markdown(output_file: str, payload: dict[str, Any]) -> None:
    output_path = pathlib.Path(output_file).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Gemini Model Selection",
        "",
        f"- Preference: `{payload['preference']}`",
        f"- Selected model: `{payload['selected_model']}`",
        f"- Reason: `{payload['reason']}`",
        "",
        "## Available Models",
        "",
        "| Model | Tier | Family | Visible | Preview | Features |",
        "|---|---|---|---|---|---|",
    ]
    for model in payload["models"]:
        features = json.dumps(model["features"], ensure_ascii=False, sort_keys=True)
        lines.append(
            f"| `{model['model_id']}` | `{model['tier']}` | `{model['family']}` | "
            f"`{model['isVisible']}` | `{model['isPreview']}` | `{features}` |"
        )
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
