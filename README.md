# cc-session-stats

[![ci](https://github.com/aarongeorge97/cc-session-stats/actions/workflows/ci.yml/badge.svg)](https://github.com/aarongeorge97/cc-session-stats/actions/workflows/ci.yml) [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/aarongeorge97/cc-session-stats/badge)](https://scorecard.dev/viewer/?uri=github.com/aarongeorge97/cc-session-stats) [![codeql](https://github.com/aarongeorge97/cc-session-stats/actions/workflows/codeql.yml/badge.svg)](https://github.com/aarongeorge97/cc-session-stats/actions/workflows/codeql.yml)

**How do you actually use Claude Code? Statistics from your own transcripts, computed locally, without reading a word of your messages.**

<p align="center"><img src="docs/how-it-works.svg" alt="Reads local Claude Code JSONL, keeps counts and metadata only, deduplicates streamed usage, and prints statistics. Sentinel strings must never reach output." width="100%"></p>

Claude Code keeps a JSONL transcript of every session in `~/.claude/projects`. This tool turns them into numbers: which tools run and how often they fail, how much work goes to subagents, tokens by model, how well the prompt cache is working, and how much time you were really active versus idle. Python 3.9+, standard library only.

![A self-contained HTML report: summary cards, prompts per day, and tool usage bars](docs/report.jpg)

```console
$ python examples/make_demo.py demo_transcripts      # synthetic data, so nothing private is shown here
$ python -m ccstats demo_transcripts
Claude Code usage  2026-10-12 to 2026-10-17

  sessions            7
  your prompts        66
  model responses     284  (55 inside subagents)
  tool calls          284  (13 subagent launches)
  active time         6h 31m  (gaps over the idle limit excluded; wall clock 8h 04m)

  tokens
    input tokens                         4,344
    output tokens                      354,582
    cache read input tokens         26,771,361
    cache creation input tokens      1,246,665
    cache hit ratio                     95.5%

  tools (calls / errors)
    Bash                                  133        9 (7%)
    Read                                   63             -
    Edit                                   29        1 (3%)
    Grep                                   23             -
    Write                                  14             -
    Task                                   13             -
    ... and 1 more

  output tokens by model
    model-large                              232,655
```

```bash
python -m ccstats                              # everything under ~/.claude/projects
python -m ccstats --since 2026-11-01 --json
python -m ccstats PATH --html report.html      # self-contained page: no scripts, no external requests
python -m ccstats --idle 600                   # treat gaps over 10 minutes as idle
```

## Privacy by construction

The parser keeps only structure: who spoke, which tool, how many tokens, when. **Message text, commands, file paths and tool output are never copied into an event**, so no report format can leak them. A test enforces it: it feeds in transcripts seeded with sentinel strings in a prompt, a shell command, a file path and a tool result, then asserts that none of them appears in the text, JSON or HTML output. Mutating the parser to copy a tool's input makes twelve tests fail.

The HTML report loads nothing and escapes every value (tested with a `<script>` tool name). Everything runs on your machine.

## Counting correctly

One thing that makes naive transcript statistics wrong: **Claude Code writes each content block of a model response as its own line, repeating the same usage numbers on every line.** In one real transcript I checked, 43 assistant lines were only 16 API responses; summing per line would overstate tokens by about 2.7×. This tool groups lines by API message id and counts usage once (taking the largest value seen per field, since streamed usage grows). The same goes for repeated `tool_use` blocks.

How I checked it: on a real transcript, I re-derived the response count, tool-call count, tool-error count, output tokens and cache-read tokens with a separate throwaway script and compared them with this tool's output. All five matched exactly. Then I ran it across my own 20 sessions to make sure it holds up on real, messy data (bad lines are counted and skipped, not fatal).

Other definitions, so the numbers mean something:

- **Active time** sums the gaps between consecutive events in a session, ignoring gaps over the idle limit (default 5 minutes). It is an estimate of time at the keyboard or waiting on the agent, not billable time. *Wall clock* is the sum of each session's first-to-last span, so a session you reopen a month later inflates it.
- **Cache hit ratio** is cache-read tokens divided by (cache-read + cache-creation + uncached input).
- **Subagent responses** are those flagged `isSidechain` in the transcript; **subagent launches** are `Task`/`Agent` tool calls.
- **Tool errors** are tool results flagged `is_error`, attributed to the tool that was called.
- No dollar costs: prices change and differ by plan, so I would rather give you tokens than a number that goes stale.

## Tests

```bash
python -m unittest discover -s tests -t .
```

26 tests: parsing (non-message lines, bad JSON, missing timestamps), the one-response-many-lines rule, error attribution (including results whose tool id was never seen), active-time arithmetic and the idle boundary, `--since`, UTC day bucketing, the privacy sentinels, HTML escaping, and the CLI.

Mutation check: I broke a copy eleven ways (usage counted per line, repeated tool blocks, idle boundary, min instead of max, off-by-one error rate, wrong cache denominator, `--since` ignored, dropped orphan errors, a content leak, removed HTML escaping, hour-level day buckets). One survived at first, because my day-bucket test used two timestamps in the same hour. I fixed the test, and all eleven now fail it. Verified on Python 3.9 and 3.14 locally; CI runs 3.10 and 3.13 and a synthetic end-to-end run.

## Limits

- **The transcript format is not a documented, stable API.** This reads the fields present in Claude Code transcripts as of late 2026. If they change, counts may be wrong; unknown fields are ignored, but a renamed one will not be noticed. Cross-check against a transcript if a number looks off.
- Token counts come from the transcript's own usage fields; they are not a billing record.
- It shows *what happened*, not whether it was worth it. There is no judgement about prompt quality.

## License

MIT
