# Tool Cost — how long the agent would have taken to make a tool itself

> The question "was there sense in keeping a common layer?" becomes measurable if you can estimate
> the reverse run: the same launch **without** the ready tools. Each called tool
> the agent would have had to compose for the task anew — not "a scribble in one step" (a working
> one does not come out that way), but nor a full common tool (a one-off under an article of the task is fit and
> unfit for the next ones, while the common layer is polished further anyway). Therefore a tool's
> price is **the complexity of that part of it the task actually executed**, multiplied
> by a coefficient from measurements. It is counted by `src/clacoto/tool_/tool_cost.py` over Claude Code transcripts.

Search: tool cost, how long without tools, agent time estimate, cost of building a tool from scratch

## 1. Purpose and commands

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_cost /path/to/transcripts --repo .          # a report over a folder of transcripts
PYTHONPATH=. python3 -m clacoto.tool_.tool_cost run.jsonl --calibration cal.json --json       # with a coefficient, by machine
PYTHONPATH=. python3 -m clacoto.tool_.tool_cost fit calibration.json                          # a fit of k over measurements
```

Without a `--calibration` (or without a `k` in it) the coefficient is not invented: the report prints
"the coefficient is not calibrated" and limits itself to the complexity over tools.

## 2. The formula

```
points(tool)      = lines + 2·branches + 8·integrations + 2·pitfalls
minutes(tool)     = k · points
without tools     = measurement − time_for_tool_steps + Σ creation_minutes
```

The weights — the `TOOL_COST_W_*` constants in the module, changed only there:

<!-- pattern_lint: allow cyrillic — Russian fix-words in commit messages are the data the check reads -->

| Multiplier | What is counted | Why so |
|---|---|---|
| `lines` | logical lines of executed code (empty and comment lines do not count) | the volume one has to write |
| `2·branches` | the cyclomatics of executed functions: `if`/`for`/`while`/`except`/a ternary/comprehension 1 each, `and`/`or` (of members − 1) each, plus 1 per function | the debugging is concentrated in branches |
| `8·integrations` | how many heterogeneous external worlds the code touches (ssh, a database, http, a browser, pdf, a picture, git, docker…) — by import roots and `git …` constants | a foreign world costs more than a hundred lines of your own |
| `2·pitfalls` | executed lines whose last commit is a fix (`fix`, «исправ…», «почин…», «не падает», «регресс»… — Russian fix-words in commit messages) | this knowledge was bought by the former errors, and a new author will buy it anew |

The coefficient `k` (minutes per point) — from a calibration: step-by-step runs **without** tools
give pairs (a complexity, minutes), over them `tool_cost_fit` counts the least squares through
zero: `k = Σ c·m / Σ c²` (with a zero complexity and a zero time — we go through zero
deliberately: a zero of complexity costs a zero of minutes). `fit` prints `rms` and the residual line by line.

## 3. Where the "executed part" comes from

1. **Coverage** — more precise than statics. If `.coverage*` or a `coverage json` export lie
   near the run (a `COVERAGE_PROCESS_START` in the stand gives birth to them; `--coverage DIR…`
   names the folders explicitly), a tool's file
   is taken from it: `file → executed lines`. The sqlite format (a `.coverage`,
   a `context` table, a `line_bits` column: `CTR_` + zlib-compressed intervals `1,3-7`)
   is unfolded in place.
2. **Statics** — coverage is more important, but more often there is none: a transitive call graph **inside
   the repository** from the called entry function (named in a `from … import …`, else `main`,
   else the module's functions). The head lines of each reached file count as executed
   (an import executes the module); optional imports (`try: … except ImportError`) do not go into the graph —
   where the library does not stand, the code did not execute. The `source` field:
   `coverage`, `static`, or `mixed`.

Statics overstate: they do not know which branches did not go in this run. For an honest figure —
the coverage from the stand; for an order of magnitude a `static` is fine, if you read it as an upper
estimate.

## 4. The transcript's parse

A tool-step — a `tool_use` named `Bash` in whose command you can see:
`bin/project_ai <module|find>` (the `cct …` layout too),
a `python3 -m ns_.mod` or a `from ns_.mod import …` inside a `python -c`. With a `--repo` foreign
imports are cut: a tool is only a module whose file lies in the repository. A step's time —
between the timestamp of the `tool_use` line and its `tool_result`; in log versions where an `assistant`
has no timestamp, the beginning serves as the last timestamp before it. A run's measurement — the
largest `duration_ms` among the `result` lines — otherwise the gap of the first-last timestamps. Steps given
by one message (several tools in one `tool_use` block) divide their time
among the tools evenly.

## 5. Calibration

A `calibration.json` — either `{"k": 0.4, "rms": 1.2}`, or lines
`[{"tool": …, "complexity": …, "minutes": …}, …]` — they are fit in place. The lines
are born by a twin run: the same task, tools forbidden, the agent writes a one-off
— minutes from the `duration_ms` measurement, the complexity by the same `tool_cost` over the created one-off
file. Several pairs — more precise; a `fit` without `--` options prints the residuals: if some line
explodes, that is not "the tool is expensive", but the run went astray — look at its transcript.

## 6. Known problems

- **Statics counts the whole reachable code, not the executed** — without coverage the `points` is an upper
  estimate; in the report it is visible by `source: static`, and do not trade with it as a fact.
- **A `cct find` is the `tool_.tool_find` tool**, not "the dispatcher's sha": the price
  of creation is counted over the executor-module, otherwise everything found would hang forever at the entrance.
- **A step's sharing** (`&&` with two tools in one command): the step's time is divided
  evenly, the tools' `seconds` add up — a step must not be counted twice.
- **The blame is a line's last commit, not the whole history**: a line touched by a fix, then
  rewritten by an edit, is taken off the accounting; `-w` ignores a whitespace edit, `-l` — a full
  sha (with `-t` the blame shows the commit's seconds instead of a sha — the pitfall is verified);
  `--no-blame` skips the trap counting altogether — a fast pass without git.
- **A file's head imports execute always**, therefore they are in the complexity of any
  reached file; for optional ones — the `try` lines stay, but the foreign module itself does not.
- A fit **through zero**: the points enter `k = Σ c·m / Σ c²` weighted by `c²`, so a row of zero
  complexity with a positive minutes moves `k` not at all — it only lifts the `rms`; that is an
  honest price of a linear model without an intercept, not a bug.

## 7. Check

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_cost --help
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_cost_test.py -q
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          48a11454
tool_cost     eae4bab0
-->
