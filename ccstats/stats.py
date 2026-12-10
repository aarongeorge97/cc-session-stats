from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .parse import SUBAGENT_TOOLS

IDLE_SECONDS = 300
TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


@dataclass
class Stats:
    sessions: int = 0
    prompts: int = 0
    assistant_responses: int = 0          # distinct API responses (not transcript lines)
    tool_calls: Counter = field(default_factory=Counter)
    tool_errors: Counter = field(default_factory=Counter)
    subagent_calls: int = 0
    sidechain_responses: int = 0
    tokens: dict = field(default_factory=lambda: dict.fromkeys(TOKEN_FIELDS, 0))
    tokens_by_model: dict = field(default_factory=dict)
    active_seconds: float = 0.0
    wall_seconds: float = 0.0
    per_day: Counter = field(default_factory=Counter)        # YYYY-MM-DD (UTC) -> prompts
    first_ts: float | None = None
    last_ts: float | None = None

    @property
    def cache_hit_ratio(self) -> float | None:
        """Share of prompt-side tokens served from cache: cache_read / (cache_read + cache_creation + fresh input)."""
        t = self.tokens
        total = t["cache_read_input_tokens"] + t["cache_creation_input_tokens"] + t["input_tokens"]
        return t["cache_read_input_tokens"] / total if total else None

    def error_rate(self, tool: str) -> float:
        n = self.tool_calls[tool]
        return self.tool_errors[tool] / n if n else 0.0


def compute(events, idle_seconds: int = IDLE_SECONDS, since: float | None = None) -> Stats:
    st = Stats()
    sessions: dict[str, list[float]] = defaultdict(list)
    usage_by_msg: dict[str, tuple[str | None, dict]] = {}     # one response = many lines with the same usage
    tool_names: dict[str, str] = {}
    seen_tool_use: set[str] = set()
    pending_results: list[tuple[str, bool]] = []
    seen_session: set[str] = set()
    side_msgs: set[str] = set()

    for ev in events:
        if since is not None and (ev.ts is None or ev.ts < since):
            continue
        seen_session.add(ev.session)
        if ev.ts is not None:
            sessions[ev.session].append(ev.ts)
        if ev.role == "user" and ev.is_prompt:
            st.prompts += 1
            if ev.ts is not None:
                st.per_day[datetime.fromtimestamp(ev.ts, timezone.utc).strftime("%Y-%m-%d")] += 1
        if ev.role == "assistant":
            key = ev.msg_id or f"{ev.session}:{ev.ts}"
            prev = usage_by_msg.get(key)
            merged = {f: max((prev[1].get(f, 0) if prev else 0), (ev.usage.get(f) or 0)) for f in TOKEN_FIELDS}
            usage_by_msg[key] = (ev.model or (prev[0] if prev else None), merged)
            if ev.sidechain:
                side_msgs.add(key)
        for tid, name in ev.tools:
            if tid not in seen_tool_use:          # a tool_use block is repeated on every line of its response
                seen_tool_use.add(tid)
                tool_names[tid] = name
                st.tool_calls[name] += 1
                if name in SUBAGENT_TOOLS:
                    st.subagent_calls += 1
        pending_results.extend(ev.results)

    for tid, is_error in pending_results:
        if is_error:
            st.tool_errors[tool_names.get(tid, "unknown")] += 1

    st.assistant_responses = len(usage_by_msg)
    st.sidechain_responses = len(side_msgs)
    for model, usage in usage_by_msg.values():
        bucket = st.tokens_by_model.setdefault(model or "unknown", dict.fromkeys(TOKEN_FIELDS, 0))
        for f in TOKEN_FIELDS:
            st.tokens[f] += usage[f]
            bucket[f] += usage[f]

    st.sessions = len(seen_session)
    for ts_list in sessions.values():
        ts_list.sort()
        st.wall_seconds += ts_list[-1] - ts_list[0]
        st.active_seconds += sum(b - a for a, b in zip(ts_list, ts_list[1:], strict=False) if b - a <= idle_seconds)
        st.first_ts = ts_list[0] if st.first_ts is None else min(st.first_ts, ts_list[0])
        st.last_ts = ts_list[-1] if st.last_ts is None else max(st.last_ts, ts_list[-1])
    return st
