from __future__ import annotations

import html
import json
from datetime import datetime, timezone

from .stats import TOKEN_FIELDS, Stats


def _fmt_dur(sec: float) -> str:
    h, rem = divmod(int(sec), 3600)
    return f"{h}h {rem // 60:02d}m" if h else f"{rem // 60}m {rem % 60:02d}s"


def _day(ts: float | None) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d") if ts else "n/a"


def to_dict(st: Stats) -> dict:
    return {
        "sessions": st.sessions, "prompts": st.prompts, "assistant_responses": st.assistant_responses,
        "subagent_responses": st.sidechain_responses, "subagent_calls": st.subagent_calls,
        "tool_calls": dict(st.tool_calls.most_common()),
        "tool_errors": {t: {"errors": n, "of": st.tool_calls[t], "rate": round(st.error_rate(t), 4)} for t, n in st.tool_errors.most_common()},
        "tokens": st.tokens, "tokens_by_model": st.tokens_by_model,
        "cache_hit_ratio": None if st.cache_hit_ratio is None else round(st.cache_hit_ratio, 4),
        "active_seconds": round(st.active_seconds), "wall_seconds": round(st.wall_seconds),
        "first_day": _day(st.first_ts), "last_day": _day(st.last_ts), "prompts_per_day": dict(sorted(st.per_day.items())),
    }


def to_json(st: Stats) -> str:
    return json.dumps(to_dict(st), indent=2)


def to_text(st: Stats, top: int = 12) -> str:
    t = st.tokens
    out = [f"Claude Code usage  {_day(st.first_ts)} to {_day(st.last_ts)}", "",
           f"  sessions            {st.sessions}", f"  your prompts        {st.prompts}",
           f"  model responses     {st.assistant_responses}  ({st.sidechain_responses} inside subagents)",
           f"  tool calls          {sum(st.tool_calls.values())}  ({st.subagent_calls} subagent launches)",
           f"  active time         {_fmt_dur(st.active_seconds)}  (gaps over the idle limit excluded; wall clock {_fmt_dur(st.wall_seconds)})", ""]
    out.append("  tokens")
    for f in TOKEN_FIELDS:
        out.append(f"    {f.replace('_', ' '):28}{t[f]:>14,}")
    if st.cache_hit_ratio is not None:
        out.append(f"    {'cache hit ratio':28}{st.cache_hit_ratio:>13.1%}")
    out += ["", "  tools (calls / errors)"]
    for name, n in st.tool_calls.most_common(top):
        e = st.tool_errors[name]
        out.append(f"    {name[:32]:34}{n:>7}{(f'{e} ({e / n:.0%})' if e else '-'):>14}")
    if len(st.tool_calls) > top:
        out.append(f"    ... and {len(st.tool_calls) - top} more")
    if len(st.tokens_by_model) > 0:
        out += ["", "  output tokens by model"]
        for m, u in sorted(st.tokens_by_model.items(), key=lambda kv: -kv[1]["output_tokens"]):
            out.append(f"    {m[:34]:36}{u['output_tokens']:>12,}")
    return "\n".join(out)


def to_html(st: Stats, top: int = 15) -> str:
    """Self-contained page: no scripts, no external requests. Every value is escaped."""
    e = html.escape
    mx = max(st.tool_calls.values(), default=1)
    rows = "".join(
        f'<tr><td>{e(n)}</td><td class="n">{c}</td><td class="barcell"><div class="bar" style="width:{max(1, round(100 * c / mx))}%"></div></td>'
        f'<td class="n">{e(f"{st.tool_errors[n]} ({st.tool_errors[n] / c:.0%})") if st.tool_errors[n] else "–"}</td></tr>'
        for n, c in st.tool_calls.most_common(top))
    days = sorted(st.per_day.items())
    dmx = max((v for _, v in days), default=1)
    daybars = "".join(f'<div class="day" title="{e(d)}: {v} prompts"><div style="height:{max(2, round(100 * v / dmx))}%"></div></div>' for d, v in days)
    cache = "n/a" if st.cache_hit_ratio is None else f"{st.cache_hit_ratio:.0%}"
    cards = [("Sessions", st.sessions), ("Prompts", st.prompts), ("Responses", st.assistant_responses), ("Tool calls", sum(st.tool_calls.values())),
             ("Subagent launches", st.subagent_calls), ("Active time", _fmt_dur(st.active_seconds)), ("Cache hit", cache)]
    cards_html = "".join(f'<div class="card"><b>{e(str(v))}</b><span>{e(k)}</span></div>' for k, v in cards)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Claude Code usage</title>
<style>
:root{{--bg:#fff;--ink:#1a1a1a;--muted:#6b6b6b;--accent:#b07d2b;--hair:#e8e8e8}}
@media (prefers-color-scheme:dark){{:root{{--bg:#111;--ink:#eee;--muted:#999;--accent:#e6c98a;--hair:#2a2a2a}}}}
body{{margin:0;padding:32px 16px;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif}}
main{{max-width:860px;margin:0 auto}} h1{{font-size:20px;margin:0 0 4px}} p.sub{{color:var(--muted);margin:0 0 24px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:12px;margin-bottom:28px}}
.card{{border:1px solid var(--hair);border-radius:10px;padding:12px}} .card b{{display:block;font-size:22px}} .card span{{color:var(--muted);font-size:12px}}
table{{width:100%;border-collapse:collapse}} td{{padding:6px 8px;border-bottom:1px solid var(--hair)}} td.n{{text-align:right;font-variant-numeric:tabular-nums}}
.bar{{height:10px;background:var(--accent);border-radius:3px}} td.barcell{{width:55%}} .days{{display:flex;align-items:flex-end;gap:2px;height:80px;margin:8px 0 28px}}
.day{{flex:1;height:100%;display:flex;align-items:flex-end}} .day div{{width:100%;background:var(--accent);border-radius:2px 2px 0 0}}
h2{{font-size:14px;color:var(--muted);text-transform:uppercase;letter-spacing:.08em;margin:28px 0 8px}}
</style><body><main>
<h1>Claude Code usage</h1><p class="sub">{e(_day(st.first_ts))} to {e(_day(st.last_ts))} · computed locally, no message content included</p>
<div class="cards">{cards_html}</div>
<h2>Prompts per day (UTC)</h2><div class="days">{daybars or '<span style="color:var(--muted)">no dated prompts</span>'}</div>
<h2>Tools</h2><table><tr><td></td><td class="n">calls</td><td></td><td class="n">errors</td></tr>{rows}</table>
</main></body></html>"""
