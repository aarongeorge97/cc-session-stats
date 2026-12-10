"""Read Claude Code transcripts (JSONL) into small, content-free events.

Privacy by construction: the parser keeps only structure (who spoke, which tool, how many
tokens, when). Message text, commands, file paths and tool output are never copied into an
event, so nothing downstream can leak them.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

SUBAGENT_TOOLS = {"Task", "Agent"}


@dataclass
class Event:
    session: str
    ts: float | None
    role: str                         # 'user' | 'assistant'
    sidechain: bool = False           # produced inside a subagent
    model: str | None = None
    msg_id: str | None = None         # API message id: shared by every line of one response
    usage: dict = field(default_factory=dict)
    tools: list = field(default_factory=list)       # [(tool_use_id, tool_name)]
    results: list = field(default_factory=list)     # [(tool_use_id, is_error)]
    is_prompt: bool = False           # a human-typed turn (not a tool result)


@dataclass
class ParseStats:
    files: int = 0
    lines: int = 0
    bad_lines: int = 0
    events: int = 0


def _ts(value) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def parse_line(d: dict) -> Event | None:
    if d.get("type") not in ("user", "assistant"):
        return None                                   # titles, snapshots, queue ops, ... carry no usage
    m = d.get("message")
    if not isinstance(m, dict):
        return None
    role = m.get("role") or d["type"]
    content = m.get("content")
    ev = Event(session=str(d.get("sessionId") or "unknown"), ts=_ts(d.get("timestamp")), role=role,
               sidechain=bool(d.get("isSidechain")), model=m.get("model"), msg_id=m.get("id") or d.get("requestId"),
               usage=m.get("usage") if isinstance(m.get("usage"), dict) else {})
    blocks = content if isinstance(content, list) else []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "tool_use":
            ev.tools.append((str(b.get("id")), str(b.get("name") or "unknown")))
        elif b.get("type") == "tool_result":
            ev.results.append((str(b.get("tool_use_id")), bool(b.get("is_error"))))
    if role == "user" and not ev.results:
        has_text = isinstance(content, str) and content.strip() or any(isinstance(b, dict) and b.get("type") == "text" for b in blocks)
        ev.is_prompt = bool(has_text) and not d.get("isMeta")
    return ev


def iter_events(paths: list[Path], stats: ParseStats | None = None) -> Iterator[Event]:
    stats = stats if stats is not None else ParseStats()
    for p in paths:
        stats.files += 1
        try:
            fh = open(p, encoding="utf-8", errors="replace")  # noqa: SIM115 - closed by the `with fh` below
        except OSError:
            continue
        with fh:
            for line in fh:
                if not line.strip():
                    continue
                stats.lines += 1
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    stats.bad_lines += 1
                    continue
                if not isinstance(d, dict):
                    stats.bad_lines += 1
                    continue
                ev = parse_line(d)
                if ev is not None:
                    stats.events += 1
                    yield ev


def find_transcripts(root: Path) -> list[Path]:
    root = Path(root).expanduser()
    if root.is_file():
        return [root]
    return sorted(root.rglob("*.jsonl")) if root.exists() else []
