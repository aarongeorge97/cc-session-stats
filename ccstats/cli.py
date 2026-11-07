"""
  python -m ccstats                         # ~/.claude/projects, text report
  python -m ccstats PATH --json
  python -m ccstats PATH --html report.html
  python -m ccstats --since 2026-11-01 --idle 600
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from .parse import ParseStats, find_transcripts, iter_events
from .report import to_html, to_json, to_text
from .stats import IDLE_SECONDS, compute


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ccstats", description="Usage statistics from Claude Code transcripts. Never prints message content.")
    ap.add_argument("path", nargs="?", default="~/.claude/projects", help="a transcript file or a directory of them")
    ap.add_argument("--since", help="only events on/after this UTC date, YYYY-MM-DD")
    ap.add_argument("--idle", type=int, default=IDLE_SECONDS, help="gaps longer than this many seconds do not count as active time")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--html", type=Path, help="write a self-contained HTML report to this file")
    ap.add_argument("--top", type=int, default=12, help="tools to list")
    args = ap.parse_args(argv)

    since = None
    if args.since:
        try:
            since = datetime.strptime(args.since, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            print(f"error: --since must be YYYY-MM-DD, got {args.since!r}", file=sys.stderr)
            return 2

    files = find_transcripts(Path(args.path))
    if not files:
        print(f"no transcripts found under {args.path}", file=sys.stderr)
        return 1
    ps = ParseStats()
    st = compute(iter_events(files, ps), idle_seconds=args.idle, since=since)
    if args.html:
        args.html.write_text(to_html(st), encoding="utf-8")
        print(f"wrote {args.html}", file=sys.stderr)
    print(to_json(st) if args.json else to_text(st, args.top))
    if ps.bad_lines:
        print(f"\n({ps.bad_lines} of {ps.lines} lines were not valid JSON and were skipped)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
