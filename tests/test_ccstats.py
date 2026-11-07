import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ccstats.cli import main as cli_main  # noqa: E402
from ccstats.parse import ParseStats, find_transcripts, iter_events, parse_line  # noqa: E402
from ccstats.report import to_dict, to_html, to_json, to_text  # noqa: E402
from ccstats.stats import compute  # noqa: E402

SECRET_PROMPT = "SENTINEL_PROMPT_TEXT_9f3a"
SECRET_CMD = "rm -rf /SENTINEL_COMMAND_7b2c"
SECRET_PATH = "/SENTINEL/path/to/secret_file_4d1e.py"
SECRET_OUT = "SENTINEL_TOOL_OUTPUT_e55a"


def iso(sec):
    return datetime.fromtimestamp(1_700_000_000 + sec, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def user_prompt(t, sess="s1", text=SECRET_PROMPT):
    return {"type": "user", "sessionId": sess, "timestamp": iso(t), "message": {"role": "user", "content": text}}


def assistant(t, mid, blocks, usage=None, model="model-a", sess="s1", sidechain=False):
    return {"type": "assistant", "sessionId": sess, "timestamp": iso(t), "isSidechain": sidechain,
            "message": {"role": "assistant", "id": mid, "model": model, "content": blocks, "usage": usage or {}}}


def tool_use(tid, name, **inp):
    return {"type": "tool_use", "id": tid, "name": name, "input": inp}


def tool_result(t, tid, is_error=False, sess="s1"):
    return {"type": "user", "sessionId": sess, "timestamp": iso(t),
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "is_error": is_error, "content": SECRET_OUT}]}}


def usage(i=0, o=0, cr=0, cc=0):
    return {"input_tokens": i, "output_tokens": o, "cache_read_input_tokens": cr, "cache_creation_input_tokens": cc}


def events(rows):
    d = Path(tempfile.mkdtemp())
    p = d / "t.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return list(iter_events([p]))


class Parsing(unittest.TestCase):
    def test_only_user_and_assistant_lines_become_events(self):
        self.assertIsNone(parse_line({"type": "custom-title", "customTitle": "x"}))
        self.assertIsNone(parse_line({"type": "file-history-snapshot"}))
        self.assertIsNone(parse_line({"type": "assistant"}))                      # no message
        self.assertIsNotNone(parse_line(user_prompt(0)))

    def test_prompt_versus_tool_result_versus_meta(self):
        self.assertTrue(parse_line(user_prompt(0)).is_prompt)
        self.assertTrue(parse_line({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "hi"}]}}).is_prompt)
        self.assertFalse(parse_line(tool_result(0, "t1")).is_prompt)
        self.assertFalse(parse_line({**user_prompt(0), "isMeta": True}).is_prompt)

    def test_events_hold_structure_never_content(self):
        ev = parse_line(assistant(0, "m1", [{"type": "text", "text": SECRET_PROMPT}, tool_use("t1", "Bash", command=SECRET_CMD)], usage(1, 2)))
        self.assertEqual(ev.tools, [("t1", "Bash")])
        self.assertNotIn(SECRET_CMD, repr(ev))
        self.assertNotIn(SECRET_PROMPT, repr(ev))

    def test_bad_lines_are_counted_and_skipped(self):
        p = Path(tempfile.mkdtemp()) / "t.jsonl"
        p.write_text('{not json}\n[1,2]\n\n' + json.dumps(user_prompt(0)) + "\n")
        ps = ParseStats()
        evs = list(iter_events([p], ps))
        self.assertEqual((len(evs), ps.bad_lines, ps.lines), (1, 2, 3))

    def test_missing_or_malformed_timestamps_do_not_crash(self):
        row = user_prompt(0)
        for bad in (None, "yesterday", 12345):
            row["timestamp"] = bad
            self.assertIsNone(parse_line(row).ts)

    def test_find_transcripts(self):
        d = Path(tempfile.mkdtemp())
        (d / "a" / "b").mkdir(parents=True)
        (d / "a" / "b" / "x.jsonl").write_text("{}")
        (d / "y.txt").write_text("")
        self.assertEqual([p.name for p in find_transcripts(d)], ["x.jsonl"])
        self.assertEqual(find_transcripts(d / "missing"), [])


class Counting(unittest.TestCase):
    def test_one_response_split_across_lines_is_counted_once(self):
        """Claude Code writes each content block of a response as its own line, repeating the usage."""
        u = usage(10, 500, 1000, 200)
        rows = [assistant(0, "m1", [{"type": "thinking"}], u), assistant(1, "m1", [tool_use("t1", "Bash")], u), assistant(2, "m1", [tool_use("t1", "Bash")], u)]
        st = compute(events(rows))
        self.assertEqual(st.assistant_responses, 1)
        self.assertEqual(st.tokens["output_tokens"], 500)          # not 1500
        self.assertEqual(st.tokens["cache_read_input_tokens"], 1000)
        self.assertEqual(st.tool_calls["Bash"], 1)                 # the tool_use block repeats too

    def test_distinct_responses_sum(self):
        st = compute(events([assistant(0, "m1", [], usage(1, 100)), assistant(5, "m2", [], usage(2, 200))]))
        self.assertEqual((st.assistant_responses, st.tokens["output_tokens"], st.tokens["input_tokens"]), (2, 300, 3))

    def test_streaming_usage_takes_the_largest_value_per_field(self):
        st = compute(events([assistant(0, "m1", [], usage(5, 10)), assistant(1, "m1", [], usage(5, 400))]))
        self.assertEqual(st.tokens["output_tokens"], 400)

    def test_tool_calls_errors_and_rates(self):
        rows = [assistant(0, "m1", [tool_use("a", "Bash"), tool_use("b", "Bash"), tool_use("c", "Read")], usage()),
                tool_result(1, "a", True), tool_result(2, "b", False), tool_result(3, "c", False)]
        st = compute(events(rows))
        self.assertEqual((st.tool_calls["Bash"], st.tool_errors["Bash"], st.tool_errors["Read"]), (2, 1, 0))
        self.assertEqual(st.error_rate("Bash"), 0.5)
        self.assertEqual(st.error_rate("never-used"), 0.0)

    def test_error_for_an_unknown_tool_id_is_kept_not_dropped(self):
        st = compute(events([tool_result(0, "orphan", True)]))
        self.assertEqual(st.tool_errors["unknown"], 1)

    def test_prompts_subagents_and_sidechains(self):
        rows = [user_prompt(0), user_prompt(10), assistant(11, "m1", [tool_use("t1", "Task")], usage(0, 5)),
                assistant(12, "m2", [], usage(0, 7), sidechain=True), tool_result(13, "t1")]
        st = compute(events(rows))
        self.assertEqual((st.prompts, st.subagent_calls, st.assistant_responses, st.sidechain_responses), (2, 1, 2, 1))

    def test_tokens_are_split_by_model(self):
        st = compute(events([assistant(0, "m1", [], usage(0, 10), model="a"), assistant(1, "m2", [], usage(0, 30), model="b")]))
        self.assertEqual({k: v["output_tokens"] for k, v in st.tokens_by_model.items()}, {"a": 10, "b": 30})

    def test_cache_hit_ratio(self):
        st = compute(events([assistant(0, "m1", [], usage(100, 5, 700, 200))]))
        self.assertAlmostEqual(st.cache_hit_ratio, 0.7)
        self.assertIsNone(compute(events([user_prompt(0)])).cache_hit_ratio)

    def test_sessions_are_counted_separately(self):
        st = compute(events([user_prompt(0, "s1"), user_prompt(1, "s2"), user_prompt(2, "s2")]))
        self.assertEqual(st.sessions, 2)


class Time(unittest.TestCase):
    def test_active_time_excludes_idle_gaps(self):
        # events at 0, 60, 120 (active 120s), then a 1h gap, then 3720, 3780 (active +60s)
        rows = [user_prompt(t) for t in (0, 60, 120, 3720, 3780)]
        st = compute(events(rows), idle_seconds=300)
        self.assertEqual(st.active_seconds, 180)
        self.assertEqual(st.wall_seconds, 3780)

    def test_idle_threshold_is_configurable_and_inclusive(self):
        rows = [user_prompt(0), user_prompt(300)]
        self.assertEqual(compute(events(rows), idle_seconds=300).active_seconds, 300)
        self.assertEqual(compute(events(rows), idle_seconds=299).active_seconds, 0)

    def test_since_filters_events_and_undated_events_are_excluded(self):
        base = 1_700_000_000
        rows = [user_prompt(0), user_prompt(1000), {**user_prompt(2000), "timestamp": None}]
        st = compute(events(rows), since=base + 500)
        self.assertEqual(st.prompts, 1)

    def test_prompts_per_day_buckets_by_utc_day_not_by_hour(self):
        # t=0 is 22:13 UTC; t=3000 is 23:03 UTC the same day (a different hour); t=+2 days is another day
        st = compute(events([user_prompt(0), user_prompt(3000), user_prompt(86_400 * 2)]))
        self.assertEqual(sorted(st.per_day.items()), [("2023-11-14", 2), ("2023-11-16", 1)])


class Privacy(unittest.TestCase):
    ROWS = [user_prompt(0), assistant(1, "m1", [{"type": "text", "text": SECRET_PROMPT}, tool_use("t1", "Bash", command=SECRET_CMD),
                                                tool_use("t2", "Write", file_path=SECRET_PATH)], usage(1, 2)),
            tool_result(2, "t1", True), tool_result(3, "t2")]

    def test_no_output_format_contains_message_text_commands_paths_or_tool_output(self):
        st = compute(events(self.ROWS))
        for name, out in (("text", to_text(st)), ("json", to_json(st)), ("html", to_html(st))):
            for sentinel in (SECRET_PROMPT, SECRET_CMD, SECRET_PATH, SECRET_OUT, "SENTINEL"):
                with self.subTest(fmt=name, sentinel=sentinel):
                    self.assertNotIn(sentinel, out)

    def test_html_escapes_everything_and_loads_nothing(self):
        evil = '<script>alert(1)</script>"&'
        rows = [assistant(0, "m1", [tool_use("t1", evil)], usage(0, 1)), tool_result(1, "t1", True)]
        page = to_html(compute(events(rows)))
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script", page.lower())
        self.assertNotIn("http", page.lower().replace("<!doctype html>", ""))       # no external requests

    def test_empty_input_renders(self):
        st = compute([])
        self.assertIn("sessions            0", to_text(st))
        self.assertEqual(to_dict(st)["cache_hit_ratio"], None)
        self.assertIn("<!doctype html>", to_html(st))


class Cli(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "p").mkdir()
        (self.dir / "p" / "t.jsonl").write_text("\n".join(json.dumps(r) for r in Privacy.ROWS) + "\n{broken\n")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli_main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_text_json_and_bad_line_notice(self):
        code, out, err = self.run_cli(str(self.dir))
        self.assertEqual(code, 0)
        self.assertIn("tool calls          2", out)
        self.assertIn("1 of 5 lines were not valid JSON", err)
        data = json.loads(self.run_cli(str(self.dir), "--json")[1])
        self.assertEqual(data["tool_errors"]["Bash"], {"errors": 1, "of": 1, "rate": 1.0})

    def test_html_file_is_written(self):
        out = self.dir / "r.html"
        self.run_cli(str(self.dir), "--html", str(out))
        self.assertIn("Claude Code usage", out.read_text())

    def test_no_transcripts_and_bad_date_exit_nonzero(self):
        self.assertEqual(self.run_cli(str(self.dir / "nothing"))[0], 1)
        self.assertEqual(self.run_cli(str(self.dir), "--since", "11/07/2026")[0], 2)

    def test_module_entry_point(self):
        r = subprocess.run([sys.executable, "-m", "ccstats", str(self.dir), "--json"], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout)["sessions"], 1)


if __name__ == "__main__":
    unittest.main()
