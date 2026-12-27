"""Read the stream-json output of `claude -p` into a transcript of tool calls."""

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

SERVER_NAME = "circulation-desk"
_TOOL_PREFIX = f"mcp__{SERVER_NAME}__"


@dataclass
class ToolCall:
    """One tool call. `seen_before` is the text of every result of a call that did not fail
    and had already arrived when the call was made, which is all the agent could have
    learned from."""

    name: str
    input: dict[str, Any]
    seen_before: str = ""
    result: str = ""
    is_error: bool = False
    id: str = ""


@dataclass
class Transcript:
    """What one attempt did. `error` is set when the attempt could not be judged."""

    model: str = ""
    claude_version: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    answer: str = ""
    error: str | None = None


def _result_text(content: Any) -> str:
    """A tool result's content is a string or a list of content blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
    return ""


def parse_stream(lines: Iterable[str]) -> Transcript:
    """Build a Transcript from the lines of a stream. Problems go to `error`, never raise."""
    transcript = Transcript()
    results_seen: list[str] = []
    calls_by_id: dict[str, ToolCall] = {}
    connected = False
    got_result = False

    def fail(message: str) -> None:
        if transcript.error is None:
            transcript.error = message

    for line in lines:
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            event = None
        if not isinstance(event, dict):
            fail(f"unreadable stream: {line.strip()[:200]}")
            break

        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            transcript.model = event.get("model") or ""
            transcript.claude_version = event.get("claude_code_version") or ""
            for server in event.get("mcp_servers") or []:
                if server.get("name") == SERVER_NAME:
                    connected = server.get("status") == "connected"
                    if not connected:
                        fail(f"MCP server {SERVER_NAME} did not connect: {server.get('status')}")
        elif kind == "assistant":
            for block in event.get("message", {}).get("content") or []:
                if block.get("type") == "tool_use":
                    call = ToolCall(
                        name=block.get("name", "").removeprefix(_TOOL_PREFIX),
                        input=block.get("input") or {},
                        seen_before="\n".join(results_seen),
                        id=block.get("id", ""),
                    )
                    transcript.calls.append(call)
                    calls_by_id[call.id] = call
        elif kind == "user":
            content = event.get("message", {}).get("content")
            for block in content if isinstance(content, list) else []:
                if block.get("type") != "tool_result":
                    continue
                text = _result_text(block.get("content"))
                is_error = bool(block.get("is_error"))
                if not is_error:
                    results_seen.append(text)  # a failed call taught the agent no data
                call = calls_by_id.get(block.get("tool_use_id", ""))
                if call:
                    call.result = text
                    call.is_error = is_error
        elif kind == "result":
            got_result = True
            transcript.answer = event.get("result") or ""
            if event.get("is_error"):
                fail(f"agent ended with an error: {transcript.answer or event.get('subtype')}")

    if not connected:
        fail(f"MCP server {SERVER_NAME} did not connect")
    if not got_result:
        fail("stream ended without a result")
    return transcript
