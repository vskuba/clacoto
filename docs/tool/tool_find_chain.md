# Tool Find Chain — multi-step queries, relatedness and the bench

> One query with several actions is searched step by step. The agent may send the steps itself;
> the core's connector cut is the compatibility path. Relatedness between namespaces breaks near
> ties, and the bench keeps the live ranking honest.

Search: multi-step tool chain, split a request into steps, tool_find_steps, namespace affinity, tool wraps, tool chain bench, atomic actions

## 1. Purpose and commands — steps and formulations

`tool_find_steps` searches a multi-step query one step at a time. The same law applies to
`tool_find` and the project entry (`cct find`); `--flat` asks for one ranked list. The output is a
chain: a header, a caveat, and one line per step with its run command, formulation counter and
`more:` lines. `--per-step N` sets how many findings are shown per step; `--flat` asks for one ranked list.

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_steps "take a screenshot, then send it"
```

Steps are cut by `then` ("and then", "after that/which"), `otherwise`, `or else`, `if not`, a lone
`else`, "while you're at it", `;`, `->` and `→` always. `next`, `finally` and `afterwards` cut only
at a clause start, so "scroll to the next item" stays one step. The Russian fallback cuts on the Russian words for
"then", "later", "further", "after (this|that)", "otherwise" and "along the way". A comma or `and`
is soft: it cuts only when each part searches confidently alone — coverage at least
`TOOL_FIND_STEPS_STRONG` (0.75) and not below the whole's coverage. A part that starts with an
action verb needs only `TOOL_FIND_STEPS_ACTION` (0.5) coverage, also not below the whole; the
action lexicon is English-first, with `-ing` and `re-` folded by rule and `-s` never folded.

A step may list formulations separated by `|`; each is searched and candidates vote: first by how
many formulations surfaced them (`seen`), then by `votes`, the sum of `1/(rank+1)`. Documentation topics go after
functions. Each step shows up to `TOOL_FIND_STEPS_PER_STEP` (4) findings; a moved peak keeps its
own top findings under `more:` so the original top does not disappear.

## 2. Relatedness and wraps

`tool_find_affinity` scores how closely two namespaces work together, 0 to 10. It is computed,
not stored: imports between namespaces and the usage journal's sessions where tools of two areas
ran within 10 minutes are the sources. There is no hand-made table. A record's own namespace is
maximally related to itself, so a neighbouring step from the same namespace cannot knock out a
strong own finding. A step moved by relatedness prints one extra finding: the moved peak stands on
top and its own top `TOOL_FIND_STEPS_PER_STEP` stay under it.

On the project entry, a chosen shared-layer function that the project module imports is ruled by
that module: `tool_find_wraps` walks imports from the root outward and puts the wrapped address in
a `wraps:` line. Imports inside the project are not wrappers. The wrapper is not in the short list
of the step; the step is asked deeper, and from the wrapper's functions the one whose name repeats
the wrapped word is taken first (`rabbit_scan` ← `rabbitmq_fleet_scan`). If it is not visible in
the follow-up either, the choice stays as is.

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_steps "report in plain language, then to PDF, then send to WhatsApp"
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_steps "wake the phone screen | turn on the device screen; take a screenshot"
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_affinity adb_
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_affinity adb_ jira_
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_affinity --limit 20
```

`--no-journal` leaves only imports; an empty journal is not an error. Affinity tells areas apart,
not tools inside one area; an affinity tie is not a recommendation. The imports counter is
stored as a pickle beside the catalog cache, guarded by the stamp of every directory and
`.py` file under the roots, the layer-directory set and the affinity module's bytes: a new
or edited file moves a stamp and the walk runs again, so the first chain of a process does
not re-parse every file. Within one chain a wording is searched once per limit — the
soft-cut probe and the vote share one memoised probe.

## 3. Atomic actions

Splitting a request into atomic actions is the agent's work, not a core heuristic. Several quoted
positional steps, or any step carrying an `agent:` marker, are taken in the agent's order; a step
marked `agent:` or passed with `--agent` is agent work (editing code, reasoning, a decision in the
conversation). An agent-work step stays in the chain and its recipe but is not searched: no query,
no findings, no miss, no weak find, no candidate.

```bash
cct find "read the payment by uuid" "agent: edit the report generator" "render the payment PDF"
cct find --agent "edit the report generator" "read the payment by uuid" "render the payment PDF"
```

A multi-step call gets a `chain_id`. Every journal row carries it with the 1-based step index and
the step text exactly as the agent wrote it, plus `split_by` (`agent`, `connector` or `single`).
Misses are recorded per searched step with the same chain id and index. Agent-work steps never
become candidates or usage `find` events. When every searched step is solved, the chain is offered
through the recipe candidates/save path; tool steps keep `path.py:function` refs, agent-work steps stay
as `agent: true` entries. The maturity counters are exposed as `pre_split` versus `multi_action`
chains in the stats model.

## 4. Bench and measurements

`tool_find_bench` is the regression bench. The English set is the target; the Russian set is the
fallback that must stay green while the corpus is still half Russian. Expected answers are real
tools, so the bench runs against the live repository. A new docstring or synonym must keep the
lines green; a line changes only when the expected tool itself changes. A chain step is checked by
visibility: the expected name is the step peak or stands in its `more:`; the number of steps is
checked separately.

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_bench
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_bench --top 3 --set both
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_semantic_measure --project clacoto --top 3
```

The measurement is data in `src/clacoto/tool_/tool_find_bench.py`; the bench prints a total and
`tool_find_bench()` returns
`query`/`expected`/`actual`/`ok` lines and the CLI exits 1 on a failure. The project measures itself
through `tool_find_bench(flat=..., chains=..., find=FIND.search, find_steps=FIND.chain)`. The
semantic measurement runs the development rows lexical-only and with the top-up and reports step
and row visibility; the order inside the top is not measured.

The live bench rows in `tool_find_bench_test.py` are marked `clacoto_bench`; the default suite skips
them. Run them with `-m clacoto_bench`, or set `CLACOTO_TESTS_BENCH=1` for a full run:

```bash
PYTHONPATH=. python3 -m pytest -m clacoto_bench src/clacoto/tool_/tool_find_bench_test.py -q
```

### 4.1 Current live result

The live bench currently prints `TOTAL 48/50` and exits 1. The two failing rows are the Russian
fallback rows; their English counterparts pass.

| Query | Top findings (score) | Expected (score) |
|-------|----------------------|------------------|
| `хочу залогиниться` | `browser_api_page_cookie_list` 33.47, `uvicorn_panel_login` 33.47, `web_login_form` 33.47 | `browser_login_check` 23.01 (6th) |
| `какой репозиторий` | `jira_api_branches_table` 23.49, `circleci_board_targets` 22.22, `deploy_smoke_applies` 22.22 | `circleci_api_slug` 17.99 (4th) |

All expected tools still exist, so this is not a renamed tool or an outdated expectation. The
higher-scoring tools gained `Search:` lines with login or repository words; this is a ranking
change. Do not tune the ranking or the expected lines to hide it; the scores above are the record.

## 5. Known problems

1. **Relatedness does not judge neighbours inside a region.** `ssh_put` versus `ssh_x` have the same
   neighbours and the same score; cure it with step formulations and synonyms, and read the second
   finding of the step.
2. **`config`, `logging_` and `tool_` are related to almost everything.** Every second namespace
   imports them; steps rarely land there. If it starts to interfere, correct by computation (weight
   by the number of neighbours), not by an exclusion list.
3. **A chain is approximate, not binding.** Steps are cut by query words; a step tool is the
   closest match, not necessarily the best one. Read the docstring and the `more:` lines, or search
   the step on its own.
4. **A green bench can be gamed by editing its expected lines.** Those lines must name real
   tools; do not rewrite one to hide a regression.
5. **A lost step is invisible.** The agent will not see it at all; check the step count separately.

## 6. Check

```bash
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_steps_test.py src/clacoto/tool_/tool_find_affinity_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_bench_test.py src/clacoto/tool_/tool_find_grow_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_semantic_test.py src/clacoto/tool_/tool_find_bench_test.py -q
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9713243a
tool_find_affinity a6836a3a
tool_find_bench 60241d50
tool_find_steps 112d7e78
-->
