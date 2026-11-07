"""Generate a small, fully synthetic set of Claude Code-style transcripts, for the README and for trying the tool.

    python examples/make_demo.py demo_transcripts
    python -m ccstats demo_transcripts

Nothing here comes from a real session: the shape matches, the numbers are random (seeded, so it is reproducible).
"""
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

out = Path(sys.argv[1] if len(sys.argv) > 1 else "demo_transcripts")
rng = random.Random(7)
# (tool, how often it is used, how often it errors)
TOOLS = [("Bash", 0.46, 0.05), ("Read", 0.2, 0.0), ("Edit", 0.14, 0.02), ("Grep", 0.08, 0.0), ("Write", 0.05, 0.02), ("Task", 0.04, 0.0), ("WebFetch", 0.03, 0.12)]
MODELS = ["model-large", "model-large", "model-medium"]
n_id = 0


def uid(prefix):
    global n_id
    n_id += 1
    return f"{prefix}_{n_id:05d}"


for proj, day0, n_sessions in (("project-a", 0, 4), ("project-b", 2, 3)):
    d = out / proj
    d.mkdir(parents=True, exist_ok=True)
    for si in range(n_sessions):
        t = datetime(2026, 10, 12, 9, tzinfo=timezone.utc) + timedelta(days=day0 + si * 1.3, minutes=rng.randint(0, 240))
        sid = f"session-{proj}-{si}"
        rows = []
        for _ in range(rng.randint(5, 14)):
            t += timedelta(seconds=rng.randint(20, 400))
            rows.append({"type": "user", "sessionId": sid, "timestamp": t.isoformat().replace("+00:00", "Z"), "message": {"role": "user", "content": "(prompt text omitted)"}})
            for _ in range(rng.randint(1, 8)):
                t += timedelta(seconds=rng.randint(2, 90))
                name, _, err = rng.choices(TOOLS, weights=[w for _, w, _ in TOOLS])[0]
                mid, tid = uid("msg"), uid("toolu")
                u = {"input_tokens": rng.randint(1, 30), "output_tokens": rng.randint(40, 2500), "cache_read_input_tokens": rng.randint(20_000, 160_000),
                     "cache_creation_input_tokens": rng.randint(0, 9_000)}
                side = name != "Task" and rng.random() < 0.18
                for blocks in ([{"type": "thinking"}], [{"type": "tool_use", "id": tid, "name": name, "input": {}}]):   # one response, two lines
                    rows.append({"type": "assistant", "sessionId": sid, "isSidechain": side, "timestamp": t.isoformat().replace("+00:00", "Z"),
                                 "message": {"role": "assistant", "id": mid, "model": rng.choice(MODELS), "content": blocks, "usage": u}})
                t += timedelta(seconds=rng.randint(1, 20))
                rows.append({"type": "user", "sessionId": sid, "timestamp": t.isoformat().replace("+00:00", "Z"),
                             "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "is_error": rng.random() < err, "content": ""}]}})
        (d / f"{sid}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
print(f"wrote {out}")
