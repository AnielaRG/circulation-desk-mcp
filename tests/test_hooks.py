"""The PreToolUse hook that keeps agents within the maintainer's rules."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude" / "hooks" / "block-actions.mjs"


def run_hook(payload: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["node", str(HOOK)], input=payload, capture_output=True, text=True, timeout=10
    )


def decide(tool: str, tool_input: dict[str, Any]) -> str | None:
    """Return the hook's decision, or None when it lets the call through."""
    result = run_hook(json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": str(ROOT)}))
    assert result.returncode == 0, result.stderr
    if not result.stdout:
        return None
    return json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"]


@pytest.mark.parametrize(
    ("command", "decision"),
    [
        ("git commit -m x", "deny"),
        ("uv run pytest && git push", "deny"),
        ("gh pr create --fill", "deny"),
        ("rm -rf src", "deny"),
        ("sed -i 's/a/b/' README.md", "deny"),
        ("echo x > README.md", "deny"),
        ("uv add rich", "ask"),
        ("uv remove httpx", "ask"),
        ("uv sync --locked", None),
        ("uv run pytest", None),
        ("uv run ruff check", None),
        ("git status", None),
    ],
)
def test_bash_commands(command: str, decision: str | None) -> None:
    assert decide("Bash", {"command": command}) == decision


@pytest.mark.parametrize(
    ("path", "decision"),
    [
        ("uv.lock", "deny"),
        (".env", "deny"),
        (".claude/settings.local.json", "deny"),
        ("pyproject.toml", "ask"),
        (".claude/agents/implementer.md", "ask"),
        ("src/circulation_desk_mcp/server.py", None),
    ],
)
def test_file_edits(path: str, decision: str | None) -> None:
    assert decide("Edit", {"file_path": str(ROOT / path)}) == decision


def test_unreadable_input_blocks_the_call() -> None:
    assert run_hook("not json").returncode == 2


def test_settings_register_both_hooks() -> None:
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    commands = {
        group.get("matcher"): group["hooks"][0]["command"]
        for group in settings["hooks"]["PreToolUse"]
    }
    assert "audit-log.mjs" in commands[None]
    assert "block-actions.mjs" in commands["Bash|Edit|Write|NotebookEdit"]
