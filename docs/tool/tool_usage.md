# Tool Usage — the run journal, weak searches and the decisions they feed

> Every tool run, search and recipe show lands in one append-only journal. The readers answer
> what is called, what is never called and why; weak searches become missing-tool candidates, and
> the candidates plus crashes, untouched tools and contributed signals become one ranked decisions
> report. The report page is in [tool_report.md](tool_report.md); the search-memory proposals are
> in [tool_outcome.md](tool_outcome.md).

Search: tool usage statistics, usage journal, weak searches, tool decisions, apply a search line, session tool counts, retro signals

## 1. Purpose — the journal

`tool_usage` owns the append-only JSONL `~/.cache/tool_usage/usage.jsonl` (0600; `TOOL_USAGE_FILE`
moves it, `TOOL_USAGE_OFF=1` turns it off). A record carries the module name, return code, seconds,
the search query words, the project label and the session number. A failed run (`rc` != 0) also
keeps its command arguments as one masked line, at most 300 characters, with the home folder as `~`
and secrets hidden; a successful run writes no new field. A write never throws. Every event is also dual-written to the unified event
journal (`clacoto.clacoto_journal`); the readers project the `tool.*` events back and merge the
legacy file as fallback (`CLACOTO_JOURNAL_READ=0` reads legacy only).

`tool_usage_journal` is the reader leaf: `tool_usage_journal_load` returns the merged stream,
`tool_usage_journal_name_key` normalizes names, and `tool_usage_journal_event_live` filters
synthetic and dead records. It imports only the core journal so the core can read without the
reporting hub.

`tool_usage_bash` closes the blind spot of runs made through Bash: a `PostToolUse` hook parses the
command and writes a `run` for each shared-layer module, project tool, console script or plugin
command it finds. Standard-library and third-party packages filter themselves out. The hook does
not see the return code, so such a run has no `rc`; the project's own `cct` and the search write
the exact code and are skipped by the hook to avoid double counting.

## 2. The command

```bash
cct usage --days 7 --top 20
cct usage --weak --all-projects
cct usage --decisions
cct usage --decisions --json
cct usage --decide <id> accept --note "will build next week"
cct usage --apply <id>
cct usage --pending
cct usage --probe-catalog
cct usage --signals-check
```

`--days` is the lookback (0 is all time), `--project` selects a project, `--all-projects`
aggregates the machine journal and `--roots` restricts to cwds under the given folders. `--weak`
shows every missing-tool cluster, `--jaccard` sets the grouping threshold (default 0.6).
`--decisions` prints the full create/improve/fix report, `--json` the versioned whole
report. `--decide ID ACTION` settles a decision (`accept`, `reject`, `later`, `done`) and
`--note` keeps a note with it. `--decide` first looks among the rows of the
stats page, which holds every project, then in this project's report; `--decisions --shown` lists
those rows. An answered row stays in the
report with its answer while `loop.answer_keep_days` remembers it (default 90 days, bounds
1..3650), even after the journal forgets the searches behind it, so a repeated need shows what
was decided. After that period the answer is forgotten: readers leave it out and the next write
physically drops it, so a rejected need can be proposed again on new searches. `done` and
`reject` need a `--note` saying what was done; `accept` and `later` do not. An answered row
stays visible in the dashboard for `badges.candidate_processed_days` days (create rows) or
`badges.proposal_processed_days` days (every other kind), default 7, bounds 1..90, counted
from the day of the answer, so the owner can still see what was decided; the row then leaves
the table, though the answer itself is still remembered for `loop.answer_keep_days` days. A
failed tool whose `fix` proposal was answered (`done` or `rejected`) after its latest failure
shows as processed in the dashboard's Errors tab. The badge lives for
`badges.error_processed_days` days (7 unless configured, 1..90, counting the answer date), after
which the row disappears from every interval; any failure after the answer restores the ordinary
failed row. The Errors tab number, verdict strip and table footer skip those tools, but the charts
still include all failures.
`--apply ID` applies
a memory improve-description proposal: it edits the tool's `Search:` line and runs the probe
check. `--with-synthetic` includes bench and card searches; `--weights` overrides the weight formula knobs
(`half_life`, `project_bonus`, `minutes_weight`).

## 3. Weak searches and missing tools

`tool_usage_weak` reads the journal's searches that the search itself did not trust, normalizes
the queries (case, punctuation, stop words, stemming, synonyms), groups near-duplicates by token
Jaccard, and ranks clusters by count, sessions and recency. Each cluster gets a class:

* `no_tool` — the best score stays below `TOOL_USAGE_WEAK_TOOL`; there is no tool for the intent;
* `described_with_other_words` — a decent hit exists but nobody ran it; fix its docstring or
  `Search:` line, not a new tool. In the decisions report that advice holds only when the hit is
  this project's own tool; a reword cluster with only a shared-layer or unrelated hit stays a
  create (§4).

The journal is read-only here. The summary prints the top clusters as "Missing tools —
candidates"; `--weak` prints all; `--json` prints the versioned whole decisions report of §4,
not the weak-cluster contract alone. `--all-projects` aggregates the machine journal. The
reader ignores legacy whole-query rows that glued a chain's steps into one string.

## 4. The decisions report

`tool_usage_decisions` folds the signals into one ranked list: weak-search clusters, the run
journal's crashes, the inventory's shown-but-never-run tools, signals contributed by plugins
(`usage_signals`) and the search-memory proposals of §5. Each decision has a stable id, a weight,
evidence grouped by source, the nearest existing tools, and for a new tool a suggested name and
place. Three kinds:

* `create` — no tool covers the intent; write one. A contributed intent stands alone only when
  repeated, or when it is this project's own evidence in a project-scoped report; only a
  `searched_not_found` signal or a reusable `hand_written` one can open a row, while `gate_block`
  and `suggestion` add weight to a matching row and `time_sink` adds its minutes. A create whose
  query names the nearest same-project tool, whose match clears the found threshold, and whose
  tool shares a concept token with the intent is reclassified as IMPROVE of that tool.
  Two facts settle a create without a guess: the search answers it confidently today with a tool
  about it — the row leaves the list (`counts.found`); one of the offered tools was the first the
  agent ran after the search — an IMPROVE of that tool. The proposed name keeps whole words in the
  order of the request, a word that already is a tool folder first: `git_/git_conflict_marker.py`.
* `improve_description` — a weak cluster described in other words, a tool the
  search offered first but nobody ran (lower places do not count), a converted create, or a
  search-memory proposal (an other-tool outcome or an Avoid clarification); the row carries
  `reason`: `misdescription` (it was offered and not taken) or `ranking` (another tool ran instead,
  named by `instead`); fix the `Search:` line. Whether the tool runs elsewhere does not matter. Active improve rows of one tool are one row: `members`
  lists the parts, their evidence, searches, marks, and notes join without repeats, and the
  counts and weight come from the joined evidence; the id is the tool-level id (a single create
  reclassified as improve keeps its create id). Settling a joined id or an old member id writes
  the row id and every member in one atomic state change.
* `fix` — a tool whose runs crash (exit 70, a crashing signal such as SIGKILL/SIGSEGV/SIGABRT,
  or a code its docstring declares a crash); repair the tool. A stop by SIGTERM, SIGINT, SIGHUP or
  `timeout`'s 124 is not a crash and opens no proposal.
  On the machine-wide report the inventory reads the registered projects' tool floors only —
  the home folder is never walked.

The state is machine-wide under `~/.cache/clacoto/usage/`, keyed by decision id, so a settle
survives a report refresh. An answer older than `loop.answer_keep_days` days is left out by every
reader and dropped by the next write; the `_schema` key and malformed entries stay. Its one owner
is `tool_usage_decisions_store`: the path, the format,
the schema migration and the backup live there, every answer changes one entry under an `fcntl`
side-file lock through an atomic 0600 replace, so two processes settling at once keep both
answers, a broken file is refused with an error instead of overwritten, and a failed save
answers `ok: False`. `--pending` is the cheap one-line summary for a hook (it skips the
nearest-tool lookup, the meaning match and the name suggestion). The Retro report section renders
this same engine in its full contract (`light=False`): nearest tools, suggested name and place,
the meaning match and the redundancy probe.

## 5. Memory proposals

`tool_usage_memory` turns trusted outcomes into proposals. An other-tool outcome proposes the exact
English words to add to a tool's `Search:` line; repeated own code or shell proposes a new tool;
a wrongly offered tool gets a small bounded Avoid penalty and a clarification proposal. Nothing
is auto-applied. `cct usage --apply <id>` appends the proposed words to the tool's `Search:` line
and runs the probe check; once the tool ranks confident, the record is marked redundant and
fades. The trusted pattern record is never rewritten by the apply.

Other-tool words come from `tool_usage_memory_words_search`: RU→EN, values masked to placeholders
and dropped, deduped against the tool's current phrases, at most `TOOL_USAGE_MEMORY_WORDS_MAX`
(4). The apply path is `tool_usage_memory_apply`; it appends to the `Search:` line, invalidates
search caches and runs `tool_usage_memory_tool_confident` with memory off and probe scope. Once
the tool ranks confident alone, `tool_find_memory_redundant_mark` marks the record redundant in
`local/`; the read side stops showing and indexing it, and the pattern stays. The full report
probes lazily and drops an already-redundant proposal.

A trusted record whose Do module is gone is forgotten at once by a normal search or by the
machine-wide report refresh, together with its local state and universal pool mirror; each
forgotten record leaves one info event (`Search memory: "<need>" forgotten, its tool <module> is
gone`). An explicit `--root` search, a `--probe` search and a bench forget nothing.

A trusted own-code/shell record counts as 2 occurrences (`TOOL_USAGE_MEMORY_CREATE_TRUSTED`), so
a single trusted record proposes a create; 3+ identical successful drafts
(`TOOL_USAGE_MEMORY_CREATE_DRAFTS`) do the same. The place follows `tool_usage_memory_place`: a
record tied to project addresses (a Look project file or a Do project tool) lives in
`.clacoto/tools/`, a clearly generic one in `src/clacoto/` only in maintainer mode
(`loop.universal_checkout` valid) — for a public user even a generic record collapses to
`.clacoto/tools/` — and doubt goes to the project.

Avoid names a catalog tool W (`outcome_avoid_tool`, checked by `outcome_avoid_tool_keys` on a real
module). It feeds a ranking penalty for W on that intent and a clarify proposal for W (narrow its
Search line or summary). The penalty (`TOOL_FIND_AVOID_PENALTY = 0.8`) multiplies W's weight in
`_tool_find_rank`, keeps weight > 0, is intent-scoped (L1 exact, `tool_find_memory_penalties`),
trusted-only, checked by `TOOL_FIND_MEMORY`, and read from the same store pass
(`tool_find_memory_corpus`). A redundant record still penalizes its Avoid tool. The generic
scorer `tool_find_score` carries no penalty. Redundant marks ride the result-cache `mem` digest.

The decisions report carries memory evidence (intent, source, kind, Do/Look/Avoid, repeats),
weight, nearest tools and, for create, suggested name/place. A joined improve row keeps each
memory member's `apply` command under `applies`; `--apply` resolves a member id to that member's
fields. `tool_usage_decisions_task` prints the reason-specific task (Search words and probe for
`misdescription`, `instead` and Search-word swap for `ranking`), the apply command for an other-tool improve, the clarify note
for an Avoid improve, and the Do/Look draft task for a create. A find row in the usage journal
carries `offered` (`[tool, percent]` pairs, up to three, in order, each once) and the decisions
report attaches `offered` (`{tool, name, percent}` rows) and `outcome` to every search behind a
decision. The memory bench `tool_find_memory_bench` adds two rows proving the penalty demotes but
never removes, and a redundant record stops being shown first.

## 6. Session counts and the sections table

`tool_usage_session` counts runs and shows per session. The session number is written by
`tool_usage_log` from `CLAUDE_CODE_SESSION_ID` or `DSH_SESSION_ID`; records without one count as
nobody's. Service modules of search and diagnostics do not count as runs. The positional argument
is a session id:

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_usage_session <sessionId>
```

`tool_usage_sections` is the registry that breaks the import circle between the hub and its report
halves: a tile declares `<module>_sections()` and the hub asks the table by name instead of
importing the tile. The weak table, the decisions report and the memory proposals register there.

## 7. Retro signals and the live example

`tool_retro_signal` stores parsed ```retro blocks outside any repository
(`~/.cache/clacoto/usage/retro-signals.jsonl`). Each item is a contributed decision signal:
`searched_not_found` and reusable `hand_written` can open a create row; `gate_block` and
`suggestion` only add weight to a matching row, and `time_sink` adds lost minutes. A content hash
dedupes a repeated block. A retro signal never promotes to trusted search memory by itself.

`tool_live_example` reads the public journal, outcome store and retro seams and picks one real
tool loop for the About page. It prefers a search whose choices and outcome the hook captured;
otherwise the most complete recent retro loop. Fields not journaled (prompt text, command body)
are marked `reconstructed`; every field is scrubbed before it leaves the module.

## 8. Crash versus refusal

`tool_run` runs a module as `python -m` and tells a refusal from a crash. `SystemExit` passes
through as is; an unhandled exception prints the traceback and exits `TOOL_RUN_CRASH` (70);
a missing dependency prints one line with the module and the fix command; Ctrl-C is 130. The
stats journal counts a refusal as a working answer and a crash as a defect.
A crash run (`rc` 70) also writes one `error` field into the journal — `{'type', 'text', 'where'}`
from `tool_crash`: the exception class, its message masked of secrets and cut to 300 characters,
and the last frame in the tool's own code or the layer. Every failed run (`rc` != 0) also writes
`args`: the command arguments as one line masked by `tool_crash_mask` and cut to 300 characters;
a successful run writes no new field. Only the `cct` path knows the exception and arguments, so a
Bash-hook run (no return code) and any other code write neither.

`tool_crash_cause(rc, error, crash_codes)` is the one classifier every journal reader and report
uses to say what ended a run. It returns the text, `crash` and `stopped`, and the error's `where`:
SIGTERM/SIGINT/SIGHUP say `Stopped from outside (SIGTERM)` (and their shell 143/130/129 forms),
`timeout`'s 124 says `Stopped by a time limit`, and neither is a crash; SIGKILL says
`Killed (SIGKILL), maybe out of memory`, other signals say `Crashed (SIGSEGV)` and friends; a kept
error says `Type: text` (or `Crashed, the text was not kept` without one); a declared code says
`Failed with exit code N`. `tool_usage_is_crash` delegates to it, so the buckets, the decisions
and the report agree.

## 9. Known problems

1. **A run through Bash has no return code.** The stats say "was run", not "passed"; the exact
   code comes from the project entry or the search.
2. **Arguments are masked, not a command log.** A failed run keeps one masked line cut to 300
   characters; a secret is gone and a successful run keeps no arguments, so do not expect a query
   or a run body to be recoverable.
3. **A weak cluster is a candidate, not a verdict.** Read its class and its best hit before
   writing a tool.
4. **A decision id is stable; the state is machine-local.** Another machine starts unset.
5. **A memory apply edits a docstring.** Review the diff and keep the `Search:` line unique.
6. **A missing plugin signal provider is silent.** `--signals-check` lists the sources and import
   failures.

## 10. Check

```bash
cct usage --days 7 --weak --json > /tmp/clacoto-usage.json
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_usage_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_usage_bash_test.py src/clacoto/tool_/tool_usage_synthetic_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_usage_weak_test.py src/clacoto/tool_/tool_usage_decisions_test.py src/clacoto/tool_/tool_usage_decisions_store_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_usage_memory_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_usage_session_test.py src/clacoto/tool_/tool_retro_signal_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_live_example_test.py src/clacoto/tool_/tool_run_test.py -q
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b7cd4f01
tool_crash    6b464d01  unverified
tool_live_example d611bdb1
tool_retro_signal d667f8cf
tool_run      475785b5
tool_usage    7403e300
tool_usage_bash dbba3e64
tool_usage_decisions ce51b29b
tool_usage_decisions_store b40a57cc  unverified
tool_usage_journal f86a4e27
tool_usage_memory c4fcf739
tool_usage_sections 4ab0ce24
tool_usage_session 47f46cf5
tool_usage_weak 5bd4c7d7
-->
