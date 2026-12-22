# Tool Find — find a tool by intent, not by memory

> The shared layer has more than four hundred functions; there is no registry and no single
> entry point. A second variant of an existing function is usually written not from laziness
> but from the fact that the first one was **never found**. There is one entry point: say in
> words what you need. The inventory is built by walking the tree — seconds; a repeat of the
> same tree comes from a disk cache with file-stamp checks, one file per root
> (`~/.cache/clacoto/tool_catalog.<root hash>.pickle`): editing any file rebuilds the walk of
> its own root, and the cache never serves stale answers.

## 1. When to call

Before you write a function, a file, or a namespace — and before you reach for `grep`.

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "capture the phone screen"
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "compare two frames" --limit 5
PYTHONPATH=. python3 -m clacoto.tool_.tool_find --map          # the map: namespaces and topics
PYTHONPATH=.clacoto:src:clacoto python3 -m clacoto.tool_.tool_find --root .clacoto "which CI builds the repository"  # with your own, §2
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "capture the phone screen" --all   # the whole list, not a card
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "capture the phone screen" --sem   # call the semantic top-up explicitly, §6.3
cct find "one-off database query"  # the same in a project, with its own modules: §6
```

A normal call answers with a short card: the top three findings by line (the reason for the
call is the first line of the docstring; on the line too — `[CLI]`, the root, and ⚠ dependencies)
and an honest counter of the rest — "N more — `--all`". Each candidate shows its confidence
percent (`(NN%)`); the raw weight is diagnostic and appears only under `--verbose`. The head line
speaks the hook's verdict — `✓`, the numbered weak choices with the instruction, or
`not found ⚠ (closest: …)` — from the same one confidence law. The tail only smears the eye;
`--all` returns the old full list. `cct find` has the same flags, plus `--json` for the machine
answer (`verdict` and `confidence` at the top, the candidate records below).

From code — one function:

```python
from tool_.tool_find import tool_find

for hit in tool_find('one-off database query'):
    print(hit['where'], hit['name'], hit['confidence'])
```

## 2. Search layers: shared layer and project roots

`clacoto` does not know the project's tools: it does not see its own `.clacoto/tools/ci_/acme_ci_which.py`,
and the agent guesses module names. Search is pointed at the project roots:

```bash
# from the project root: its own directory (`.clacoto/tools/`) and the shared one (`clacoto`) — in one query
PYTHONPATH=.clacoto:src:clacoto python3 -m clacoto.tool_.tool_find --root .clacoto "which CI builds the repository"
PYTHONPATH=.clacoto:src:clacoto python3 -m clacoto.tool_.tool_find --root .clacoto --map   # namespaces per root
```

`--root` is repeatable; the same roots are read from the `TOOL_FIND_ROOTS` variable (paths
through `os.pathsep`). The variable is read by `tool_find()` itself, so hooks and calls from
code see the project layer without any edits. Duplicate paths count once; so does a root inside
a root: if the outer walk indexes the inner tree anyway (`src` of a checkout given beside the
checkout itself), the inner root goes out before the scan — the tree is walked once, the
findings stay the same. A root the outer walk prunes (the project `.clacoto/tools` inside the
project root) is not covered and keeps its own scan.

Neither `--root` nor the variable — the roots are taken automatically: tool directories
(`.clacoto/tools/`, on un-migrated ones still `.clacoto/`, `project_ai/` and `src/`) of the
git toplevel from the current directory, if they contain directories of the `dashboard_/` form.
A normal call from a project (`PYTHONPATH=.clacoto/core python3 -m clacoto.tool_.tool_find "…"`) sees
its own tools without leading arguments. The first printed line is the list of roots that were
really searched (`Search roots: [acme-service-ai/.clacoto/tools], [clacoto]`): blindness to the
project layer is visible at once, not an hour later over a silently rebuilt bicycle. No git, or
no namespaces in it — silence, not a warning: cwd can be anything. Behind the list rides the
universal tools layer, named once for the whole search: `— clacoto-tools 1.0.0` from the
installed `clacoto-tools` distribution (its directory joins the list as a root of its own);
when that distribution is missing the line says `— clacoto-tools: not installed`.

A root is a directory whose subdirectories are namespaces (like `clacoto` itself: the `ci_/`
package with `ci_*.py` files). The root inventory is built by the same `tool_catalog` — there
is no separate scanner for a project and there never will be. Test code is excluded from the
output: `*_test.py` files and `test_*` functions are checks of tools, not tools; in their own
words they only insert the checks' "job" and "uuid" between working candidates. The weight of
their finding is **not passed to the module**: until 2026-12-06 the module got half the weight
of its best test, and the chain measurement (§6.1, 19 queries) showed the harm — 8 correct with
the mixing versus 9 without it («снимок страницы» was drawn to `browser_probe_page` by the test
words «порядок снимка»). The module is found by the words of its own docstring. `--tests` returns
the tests into the output as they are.

Every hit's output says where it is from and how to call it:

```
🔧 ci_/acme_ci_which.py:acme_ci_which  [acme-service-ai/.clacoto/tools]  (100%)
    run: cct ci_.acme_ci_which
```

The run line is `python3 -m <ns>.<module>`; if the root has a project entry point — `cct <module>`:
the entry name is shared across all projects (§6). Without a search class the entry point is
given by `bin` next to the root: first the shared name `cct`, then the old heuristic — the only
executable script or the one whose content calls namespaces; two dispatchers are not told apart
by the layer — then `python3 -m`. For a shared root (`clacoto` submodule) the run line is shown
when `cct` lies next to it: a layer finding in a project can be run right by this line. Hit
scoring is the same for all roots; at equal weight a finding of the project root goes above a
finding of the shared layer, so its own tools do not drown among the four hundred shared ones.
A missing and empty root is skipped with one warning line (`⚠ Roots skipped (missing or empty): …`)
— not an error.

## 3. What goes into the inventory

Two halves, because one is searched for and another is called.

| Half | From | Answers |
|------|------|---------|
| functions | docstrings of module-level public functions | "what does it do" |
| topics | the "Contents" table of `docs/readme.md` | "how it is built and what tripped people up" |

Documentation topics are read from a checkout carrying `docs/readme.md`; installed wheels ship
code only, so their topic index is absent (the same is true of the base and tools distributions).

The inventory is built by `tool_catalog` — by parsing the syntax tree, **without importing**:
heavy dependencies are not loaded, the code of files is not executed. The price of the approach —
only module-level functions are visible; class methods do not get into the inventory.

Hence a direct consequence: **the quality of search equals the quality of the first lines of
docstrings**. The first line answers "why to call", not for beauty — it is the corpus itself
(`rule/code_docstring.md`, §1.1). A function without a docstring is invisible to search, whatever it is.

The `[CLI]` mark is set per function, not by the presence of `__main__` in the file: the module's
command reaches the function if it is called from the `if __name__ == '__main__'` block (directly
or through helpers) or is named the same as one of the subcommands declared in `add_parser`. In
the output the mark expands to the command name, so it does not read as an invitation to guess:

```
🔧 clacoto_tools/jira_/jira_api.py:jira_api_issue_text  [CLI: issue-text]
🔧 clacoto_tools/jira_/jira_api.py:jira_api_request  [CLI: branches, comment, issue, issue-text, myself, prod-pushed +1]
```

In the first line the function is the command itself; in the second — a helper that any command
of the module calls: the enumeration means "runs by the module CLI", not "call by this name". A
module without `add_parser` gets just `[CLI]`. A file where `__main__` occurs only in documentation
text gets nothing: the old mark was a substring check in the source and put a cross on every
function of such a file.

The same walk collects the module's libraries too — all `import`s of the file, including lazy
ones hidden in the function body (`from pypdf import PdfReader` inside a function — the same
module dependency). The check is not expensive: `find_spec` only looks for the module, does not
import it — the whole import tree costs a few milliseconds. If something from the list is missing
in the environment, the finding gets an honest mark:

```
🔧 clacoto_tools/pdf_/pdf_.py:pdf_pages  [CLI: pages]  ⚠ missing pypdf  (100%)
```

The code is there; it will work after `pip install` — better to learn it before the call, than
in a traceback. We do not scare for nothing: a fallback import folded in `try:` is removed from
the count (without it the module lives); names with a trailing underscore, and everything that
lies in the very root, are its own, local. A failure of the check itself counts as "library present".

## 3.1. Inventory cache: where it lives and when it gets re-read

The first call walks the tree and reads syntax trees — seconds. A repeat of the same tree comes
from the pickle cache — tens of milliseconds — **one file per root**:
`~/.cache/clacoto/tool_catalog.<root hash>.pickle`. A search over several roots (the project
tools and the layer) no longer thrashes a single shared slot: each root keeps its own inventory,
so both hit from the second call. No more than `TOOL_CATALOG_CACHE_ROOTS_MAX` (16) root files
live in the directory — a hit touches its file, and the trim after a write drops the least
recently used. The cache holds the inventory records and tree stamps: folders — `mtime_ns`,
files — `(mtime_ns, size)`.

**Validity is `stat` only, without a walk.** Before answering, the stamps of the recorded folders
and files are checked; a changed file is caught by its stamp, a new or deleted one under a folder —
by the timestamp of the folder itself (a directory changes `mtime` on any addition or deletion
inside). A stamp is gone, moved, a different root or format version — the inventory is rebuilt
and the cache is rewritten. Doubt is itself a reason to rebuild: the cache does not serve stale
records.

**Turn off and move:**

- `TOOL_CATALOG_CACHE=/path/to/file.pickle` — a ready path to the cache file (the root hash is
  appended to the name all the same, so several roots do not push each other out);
- `TOOL_CATALOG_CACHE=` (empty) or `TOOL_CATALOG_CACHE=0` — the cache is off entirely, every call
  walks the tree;
- `TOOL_CATALOG_CACHE_DIR=/directory` — the directory for the default name (tests).

The cache is only an acceleration: its absence, a write failure, or a broken file do not change
the answer — the walk is as with the cache off. The write is atomic (temp file + `os.replace`);
parallel builders do not interfere with each other.

⚠ The timestamp is not content: a file system with coarse clocks (network disks, old ext) could
miss a write in the same tick as the cache build. On ordinary local file systems `mtime_ns` is
not afraid of this; for the "edit visible at once" guarantee there are tests with an explicit
stamp shift (`tool_catalog_cache_test.py`).

⚠ The cache does not know about plugin-setting changes (`clacoto_path_plugin_enabled`): enabling
or disabling a plugin by itself does not move the stamps — the inventory updates at the first
file edit in the tree. Cured by the switch: `TOOL_CATALOG_CACHE=0`.

## 4. How words are matched

The match is lexical, but not literal: the words of the query and the words of the inventory are
counted as kin. English words are first lowercased and reduced to a stem: one longest ending from
`TOOL_FIND_EN_ENDINGS` (`ing`, `ed`, `es`, `s`) is cut, but only one after which at least
`TOOL_FIND_EN_MIN_ROOT` (3) letters remain — `captures`, `capturing`, `captured` all compare with
`capture`. The stem is cut by an endings list, not a stemmer: the inventory is a dictionary of
terms, not live speech; what the list did not cut is compared by the old ways — the miss is only
in the undiscovered kinship, not in the invented one. Four degrees of kinship, and telling them
apart is required:

| Kinship | Example | Cost |
|---------|---------|------|
| same word | `capture` ↔ `capture` | 1.0 |
| same stem | `screenshots` ↔ `screenshot` | 1.0 |
| shared prefix | `capture` ↔ `capturing` | `TOOL_FIND_PREFIX` |
| mid-word fragment | `view` inside `preview` | `TOOL_FIND_FRAGMENT` |

The last degree is deliberately cheap: a fragment in the middle of a word often matches by
chance, and an output assembled only from such findings must admit that it is weak.

A Russian query is allowed as input and does not fall out of the ranking: every Cyrillic word is
translated by the dictionary `tool_find_ru_en.txt` (`russian -> english words`, one line per
word), the CLI answers with one hint line — `translated query: one-off database query; for best
results ask in English` — and scoring uses groups of the original word and its translation, so
coverage counts concepts, not words. Unmatched words are kept as they are, so a half-Russian
query still works. For the fallback path Russian words are stemmed by the same endings-list idea
with a longer minimum root, `TOOL_FIND_MIN_ROOT` (4): «разовый» and «разового» are one word.

What endings do not bind, the synonym table `tool_find_synonyms.txt` binds (a line `a; b; c` —
a group, `#` — a comment): "stuck" finds "not responding", `chrome` — `browser`. A match by
synonym is counted with a discount `TOOL_FIND_SYNONYM` and only when the direct kinship did not
fire — one's own, direct, is always dearer than another's. A row of words that neither form nor
synonym helps, the docstring adds by the line "Search: phrases, comma-separated" — it is indexed
under the weight `TOOL_FIND_WEIGHT['search']`, the biggest in the inventory. The legacy Russian
marker «Ищут словами: …» is still indexed too.

The rank is **weight multiplied by coverage**, not a sum. Otherwise one word that hit the function
name outweighs three words that hit the topic description: on the query "one-off database query"
it happened just so — the topic `guide/project_runtime.md` with 95% coverage was pushed under the
functions with 33%. The ordering key is `weight`; the candidate line prints `confidence`, the
weight as a percent of a perfect hit for the same query, so "67% third after 64%" still reads as
a broken sort. The raw weight is printed only under `--verbose`.

Each match's contribution is also weighted by the rarity of the query word in the inventory
(`_idf`: ≈1 for a word living in √N records, ceiling `TOOL_FIND_RARE`): a frequent word is
background, a rare one is a sign, and a frequent word does not carry its carrier to the top by
frequency alone. The rarity is of the word, not of the form: counted once per word — by the total
frequency of all its forms and synonyms — and the same for everyone who matched that word;
otherwise a rare form ("publication") would drag down a correct answer against a frequent one
("publish") — so it was until 07.12.2026 on the ca.10 measurement. Demonstrative pronouns ("they",
"this", "that", …) are not search words: they stand in the stop list, for one such word the
inventory stays silent.

## 5. When search failed — the map

`coverage` is counted by the quality of the matches, not by their number. The head line speaks
the one verdict law — an underscored weak answer shows the numbered choices and the instruction,
a miss shows `not found ⚠ (closest: …)` — and the filtered map is printed below: a namespace with
a function counter and documentation topics in one line. Test modules and non-namespace files do
not appear in the map.

This is not a stub, but a working path. "I want to log in" does not find the panel, because the
word `login` is nowhere near it — but the map shows `uvicorn_panel`, and the second query already
hits. **An honest "not found, here is the map" is cheaper than a confidently wrong answer.**

The verdict is one law, not a constant per surface: the top hit's confidence — its weight as a
percent of the weight a perfect hit would get for the same query (every query term in its
strongest field, same boosts, full coverage; clamped 0–100) — is compared with the settings
`search.found_min_percent` (default 80.0) and `search.weak_min_percent` (default 50.0), over the
coverage/lead rules `tool_find_score_confidence`. The raw weight grows with query length, so the
floor is normalized, never absolute. Below the weak floor the search is **not found** (`none`) —
the hook prints a `[NOT FOUND]` block with no rows, never FOUND; in the weak band
(`weak ≤ confidence < found`, 50–80 by default) it is `[NOT SURE]` with candidate rows and the
numbered choices go to the agent for reranking; at or above the found floor the coverage and lead
rules decide `confident` or `weak`. The hook, the journal, the statistics and outcome memory all read
that one verdict, so the owner changes the thresholds on Settings → "Search & memory".

## 6. Project search: your own modules on top of the shared layer

The project roots (§2) give the inventory of the project's **functions**, but the intent of a
module lives in the first line of its docstring — the very one that `cct list` prints. The shared
layer does not index module docstrings, and the query "one-off database query" finds
`db_/db_query.py:db_query`, but loses the module `report_/report_query.py` with the heading "One-off
database query", which is exactly what the human asked about.

The local index scores by the same Cyrillic→English expansion as the shared layer (§4):
`tool_find_project_local_find` (the local scorer of `tool_find_project.py`; it stood in
`project_tools.py` as `project_tools_local_find` until the core floors were cut, `project` < `tool_`)
takes the query groups from `tool_find_query_groups` — the very function
the shared path uses, no second copy of the dictionary walk. Every form of a group scores with the
local weights (the name 3.0, the summary 1.0, the "Search:" line 1.5), and coverage counts the best
kinship per group — concepts, not word forms. So an English module docstring answers a Russian query,
and a Latin token inside a Russian query (a queue name) is one concept of several, not a whole
answer; an English query scores exactly as before. Containment counts as kinship only when the
shorter word is a substantial part of the longer (`TOOL_FIND_PROJECT_CONTAIN`): an inflected form
keeps most of the word, while a short token merely sitting inside a longer one (`board` in
`dashboard`, `pay` in `payment`) is a letter match, not a sense match, and earns nothing.

Separate such rankers per repository is impossible: there would be one per project, and each
would glue its answer to the shared one its own way. The mechanics is gathered in the base
`ToolFindProject` (`src/clacoto/tool_/tool_find_project.py`); one word depends on the heir — where
its tools lie (the file is fixed: `.clacoto/tools/clacoto_/clacoto_find.py`, docs/guide/project_tools.md §5):

```python
# .clacoto/tools/clacoto_/clacoto_find.py — the whole project search
class ClacotoFind(ToolFindProject):
    def roots(self): return clacoto_tool_dirs(ROOT)    # go into tool_find as roots

    def local(self, query, limit):        # what the shared layer does not see
        return tool_find_project_local_find(query, records=project_tools_index(ROOT), limit=limit)

if __name__ == '__main__':
    tool_find_project_main(ClacotoFind)  # argv parsing, output, exit code — in the base
```

`roots()` is the only required one; `entry()` is given by the base: the entry is shared by all
projects, `cct find`. `docs()` (documentation directories on top of `roots()`) and `local()` are
empty by default; `limit` — the number of candidates. Everything else the base gives, and in the
heir there should be no own copy of these lines:

| What the base does | How |
|--------------------|-----|
| shared layer | `search()` calls `tool_find()` **in process**, with the project roots as `roots` — not a subprocess, the ranking is one |
| header | `show()` prints `Search roots: …` — the same line the CLI prints, with its own roots first |
| output | one ranked list, `tool_find_text()` as usual: local rows stand by their weight among the shared rows, each with its confidence percent `(NN%)` like every other row (`--verbose` adds the raw weight) |
| merging | one scorer, not a second ranker: `tool_find_score` runs the local records through the same `_tool_find_rank` as the shared corpus (their summary and `Search:` line join the vocabulary), and the two halves are sorted by `weight`; a local row that duplicates a shared row of the same module stays only when it weighs more than every shared row of that module — a module the shared scan does not see always joins |
| fallback | the shared layer did not answer (no `clacoto`, import fell) — the answer remains the local index, with the reason, in the local score order |
| chain | multi-step query (§6.1) — `tool_find_steps` on top of its own search: steps are searched separately, its own modules take part in steps on equal with shared; a step that chose a shared-layer function the project imports is moved to the project wrapper with the `wraps:` mark |
| journal | one record per chain step (a flat query — one record); no double record: chain probes do not write to the journal |

The output where the local index adds what the shared layer does not see — the module row
is scored on the same scale and sorts by its weight, no special place at the top:

```
Search roots: [acme-service-ai/.clacoto], [clacoto] — clacoto-tools 1.0.0

  📄 report_/report_query.py            [acme-service-ai/.clacoto]  (100%)
      run: cct report_.report_query
      One-off database query.

  🔧 db_/db_query.py:db_query  [acme-service-ai/.clacoto]  (100%)
      run: cct db_.db_query
      One-off database query.
```

A project does not need to write its own search measurement (§6.1): `tool_find_bench(flat, chains,
*, find, find_steps)` takes the project's lines and its search; the expected names — the ones the
project finding bears (a function — the function name; its own local-index finding — the module
file without `.py`); without arguments the measurement stays the lines and search of `clacoto`:

```python
# clacoto_bench.py — the project search measurement, the same regression test
from clacoto_.clacoto_find import ClacotoFind
from tool_.tool_find_bench import tool_find_bench

FIND = ClacotoFind()
rows = tool_find_bench(FLAT, CHAINS, find=FIND.search)   # own lines, own search
```

⚠⚠ The base appeared **before the second heir by the Owner's decision of 2026-12-02**: this is
the base of the planned family — every project with its own tools will have its own word search,
inheriting `ToolFindProject`. The first heir is the search of `acme-service-ai` (the example
above), then the rest. The reason the abstraction outran `rule/code_structure.md` §3 (there the third
repeat) is duplicated in the module docstring — so that the "extra abstract class" edit does not
eat it before the first project moves; for the same reason `code_overengineering` shows `single_impl`.

## 6.1. Tool chain: multi-step query

A query of several actions in one bag of words is searched poorly: the words of neighbouring steps
drown the needed one. On "report in plain language, to PDF, and send to WhatsApp" `tool_find` gave
WhatsApp and PDF, and `text_humanize`, the first step, was not in the six best at all. For such a
query — `tool_find_steps`:

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_steps "report in plain language, then to PDF, then send to WhatsApp"
# a step has several formulations — via "|", steps via ";"
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_steps \
  "wake the phone screen | turn on the device screen; take a screenshot | screen capture of the device"
```

The output is an honest chain: the header, the caveat, and one line per step — with run command,
formulation counter, and "more:":

```text
Chain of 2 steps:
  ⚠ The chain is approximate, not binding: steps are cut by the query words, a step tool is the
    closest match, not necessarily the best one. Read the docstring and the "more:" lines; if not
    right — search the step on its own.
  1. "wake the phone screen | turn on the device screen" → adb_input_wake  ✓ (92%)  in 2/2 wordings
       run: cct adb_.adb_input_wake
  2. "take a screenshot | screen capture of the device" → screenshot  ✓ (96%)
       more: browser_.browser_page_capture
```

The chain is not a separate entry, but a law of the multi-step query: the same answers both
`python3 -m clacoto.tool_.tool_find` and the project entry (`cct find`, §6) — where words are searched,
there the chain; `--flat` — one ranked list, as it was before chains. The `tool_usage` journal
meanwhile writes one record per step, whichever entry searched; in the record — the session number
of the console (one of the connected ones) and the printed list of the step: the peak and "more:"
(`shown`). `tool_find_steps` keeps its own CLI: it is convenient for picking `--per-step` and
catching step formulations. Every real search also appends a record to the shows journal (§6.6) —
by it the hook shows a recipe to the human.

- **Steps** are cut by "then" ("and then", "after that/which"), "otherwise", "or else", "if not",
  a lone "else", "while you're at it", ";", "->", "→" — always; "next", "finally", "afterwards" only
  at a clause start, so "scroll to the next item" and "the whole queue finally drains" stay one
  step (15.12.2026). In the Cyrillic fallback the same roles carry «потом», «затем», «далее»,
  «после (этого|чего)», «иначе», and «заодно»/"попутно" — a second task: they cut anywhere, without
  looking at the weight of the halves. "," and "and" (also «и») are soft: they cut a step only when
  each part searches confidently alone — coverage ≥ `TOOL_FIND_STEPS_STRONG` (0.75) and not below
  the whole's coverage; otherwise "check the build process and model loading on the home GPU box by ssh" gets
  cut at "and" and the first half loses the gpu/ssh context (06.12.2026, holdout W34). A verb part
  is an exception: it starts with an action — it is not a dependent word of another phrase, and it
  is enough with `TOOL_FIND_STEPS_ACTION` (0.5) coverage (also not below the whole): "log in to the stage
  dashboard, find a transaction by uuid, take a screenshot for the report" — three steps. The action
  test is English-first: a part starting with a verb of the compact lexicon — the lexicon derived
  from data on 15.12.2026 (docstring lead words of the layer, the English query starts of the
  `tool_usage` journal, test cases), not from general grammar; `-ing` and `re-` fold by rule, `-s`
  never — "edits of settings" is a noun, not an order. A Cyrillic part reuses the ru→en dictionary
  (§6), no second Russian morphology; the hand-written infinitive rules and their stop list of
  general words are gone (15.12.2026). Words that may prepose the action ("just", «быстро») are
  stepped over. After the turn ", and then" at the edge of a step neither "and" nor the comma after
  it hangs (07.12.2026).

- **Step formulations** (`|`) are searched each; candidates — by voting: first in how many
  formulations it surfaced, then the sum of `1/(rank+1)`; documentation topics go after functions.
  A step gets candidates by building by weight, not by halves: its own weak finding is not ahead
  of a strong function of the shared layer (07.12.2026).

- **Region relatedness** (`tool_find_affinity`, 0–10): from the top-3 of each step the combination
  is taken where neighbouring steps are from more closely related namespaces. Counted every time
  from **imports** between namespaces and the **journal** `tool_usage` (runs of two regions in one
  session no further than 10 minutes from each other). There is no hand-made table and there never
  will be: for a hundred namespaces that is thousands of pairs, and it would go stale with the
  first new namespace. One record does not stand for two steps at once: its own region is maximally
  related to itself, and without this rule a neighbouring step's record from the same namespace
  would knock out the step's strong own finding. A step moved by relatedness prints one finding
  more: the moved peak stands on top, and its own top-`TOOL_FIND_STEPS_PER_STEP` stay under it —
  the step's original top becomes the first "more" and does not disappear from the output
  (07.12.2026).

On the project entry (§6) a step has another layer: if the chosen finding is a shared-layer function
that the project module imports, the step is ruled by that module — the tool the project uses: the
wrapped address goes into the `wraps:` line, and under the choice the run command is printed
(`run: cct …`). The imports scan is `tool_find_wraps`, the same walk as relatedness, only the
direction from the root outward; imports inside the project are not counted as wrappers. The wrapper
is not in the short list of the step (in its docstring there are no intent words) — the step is
asked deeper, and if the wrapper is visible there — it is taken; from the functions of its module
first the one whose name repeats the word of the wrapped (`rabbit_scan` ← `rabbitmq_fleet_scan`).
Not visible in the follow-up query either — the choice stays as is: a confident hint is more honest
than silence about it (07.12.2026).

```
  2. "deploy" → logs_rollout  ✓ (93%)  [CLI]
       run: cct logs_.logs_rollout
       wraps: clacoto_tools/circleci_/circleci_release.py:circleci_release_deploy_times
       more: clacoto_tools/circleci_/circleci_release.py:circleci_release_deploy_times
```

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_affinity adb_           # neighbours of a region
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_affinity deploy_ mysql_  # a pair with a breakdown: imports, transitions
```

The measurement — three chains, 13 steps with a known answer, on each step three formulations:

| | first correct | in the first two |
|---|---|---|
| one formulation | 9/13 | 11/13 |
| three formulations | 11/13 | **13/13** |
| three formulations + relatedness | 11/13 | 13/13 |
| the same + "screenshot", "phone" groups (§6.2) | 12/13 | 13/13 |
| the same, the chain choice agreed with the step order (05.12.2026) | 11/13 | **13/13** |

The second measurement (06.12.2026) — 19 lines: 12 single queries and 3 chains (7 steps). After
four thousand new tests the correct were 8/19. The mixing of test weights to the module was removed
(9/19), the rest — "Search:" lines in the docstrings of real tools and the ban of one record for
two steps of a chain: **19/19**. A line fixed by gluing a phrase to another function's docstring
(CDP connection at `browser_login_check`) the measurement counts as an error, not a win.

The measurement became a regression test: `src/clacoto/tool_/tool_find_bench.py` holds these 19
checks as data (`tool_find_bench()` returns `query`/`expected`/`actual`/`ok` lines, the CLI prints
the table and a total like `19/19`, exit code 1 on any failure), and
`src/clacoto/tool_/tool_find_bench_test.py` checks each line separately — a failure names the query.
The measurement goes over the live repository: the expected answers are real tools. A new docstring
or synonym line must keep all lines green; a measurement line is changed only when the expected
tool itself changes — never to make a wrong answer correct. A chain step in the measurement is
checked by visibility: the expected name — the step peak or stands in its "more"
(`TOOL_FIND_STEPS_PER_STEP` findings per step); the number of steps is checked separately — a lost
step the agent will not see at all.

⚠ **The 12/13 in the second-to-last line — an accident of an error.** The step pool is ordered
"first in how many formulations it surfaced (`seen`), then votes", and the chain enumeration counted
only votes. A step was then moved with the mark "↺ by affinity", although relatedness was not
involved: both candidates were from `adb_`. On "wake the screen" it pulled out the correct
`adb_input_wake`, and on "wake the phone | turn on the screen" — the wrong `adb_device_info`. Now
the enumeration count is `seen + votes`, and "↺" means only relatedness. Which rule is better,
"`seen` first" or "votes only" (the same 12/13, but the phone example misses), on 13 steps cannot
be decided: each loses its own step. A bigger set of steps is needed.

Hence the rule of reading the output: **look at both findings of a step**, not only the first. The
chain is still rebuilt for each query, and for frequent tasks on top of this recipes are stored
(§6.4): the relevant live recipe block is printed after the tools and does not interfere with
picking a new one.

## 6.1.1. Atomic actions: the agent splits, the core does not

Splitting a request into atomic actions is the agent's work (an LLM task), not a core heuristic —
the same division as "the agent is the reranker". The core builds no new phrase-splitting
heuristics. The connector cut in §6.1 remains only as the compatibility path for one long query;
it is not extended.

The agent writes the steps itself and sends them in one call:

```bash
cct find "read the payment by uuid" "agent: edit the report generator" "render the payment PDF"
cct find --agent "edit the report generator" "read the payment by uuid" "render the payment PDF"
```

Several quoted positional steps, or any step carrying an `agent:` marker, are taken as the
agent's explicit steps in order; a step marked `agent:` (or passed with `--agent`) is agent work
(editing code, reasoning, a decision made in the conversation). An agent-work step stays in the
chain and later in its recipe, but is not searched: no query, no findings, no miss, no weak find,
no candidate. One positional query keeps the old path — a single flat search, or the connector
split when the query is long — and the legacy word-by-word invocation of that path stays
compatible. The same explicit form is accepted by the shared `tool_find` entry.

A multi-step call gets a `chain_id`. Every journal row of the call carries it, the step index
(1-based) and the step text exactly as the agent wrote it; the journal also records `split_by`
(`agent` — pre-split, `connector` — one query cut by the old path, `single` — no chain) so the
behaviour can be counted. Misses are recorded per searched step with the same chain id and index;
weak-find clustering works on the step text, and a CREATE binds the new tool to that step text.
Agent-work steps never become candidates or usage `find` events.

When every searched step of a chain is solved — found a tool or covered by a CREATE for that step
text — the chain (steps, tools, and the agent-work steps in their places) is offered through the
existing recipe candidates/save path. This section adds only the binding between the solved chain
and a recipe candidate; tool steps keep their `path.py:name` refs, agent-work steps stay as
`agent: true` entries without a tool ref, and saving still goes through `tool_recipe_save` and its
trusted-store check. The maturity and behaviour counters are exposed as data in `tool_stats`
(`pre_split` versus `multi_action` chains); no UI is added here.

## 6.2. Synonyms from misses: `tool_find_grow`

The `tool_usage` journal marks weak searches (`weak`). `tool_find_grow` parses them into
**proposals** of lines for `tool_find_synonyms.txt`; it never edits the file itself.

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_grow --limit 10                   # weak queries of the journal
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_grow --query "rewrite bureaucratic language more plainly"
```

The move: words of the query that are not in the inventory (orphans) → the local model picks words for them
**from the inventory list** (invented ones are discarded) → the line is measured on the live output
through a temporary copy of the table → it goes into the proposal if the coverage grew by 0.1 or
the first changed.

Two lessons of the first use ("capture the phone screen" went to the background subagent task):

- **The module does not see ambiguity.** "Screenshot" of the inventory is known — it is mentioned
  by the docstring of the subagent task; there are no orphans, no proposals. A known but attached
  to the wrong tool word is fixed by hand: a group line or a "Search:" line in the docstring.
- **A line useful to one query breaks the neighbours.** `скриншот; capture; screenshot; screen`
  fixed the screenshot and dropped "wake the screen" and "difference between screenshots": "screen"
  pulled the capture where it was not needed. Without "screen" — the §6.1 measurement became 12/13
  first. Therefore the proposal is accepted by a human, and an accepted line is checked by the chain
  measurement, not one query. "The first changed" is not "became correct": look **who** stood first.

## 6.3. Semantic top-up: "by meaning:"

Lexical search compares words; a query without known inventory words — "grab a picture from the
phone" — can miss the needed tool. The semantic top-up does **not reorder** the output, it
**completes** it: under the output of each chain step (and under the flat search) a short block is
printed — up to three embedding findings the lexical output did not show, with the address and a
description line:

```text
  by meaning:
      🔧 adb_capture  [clacoto]  0.75  — Capture the current device screen — ready for vision models as RGB-JPEG.
```

The model is `bge-m3` int8 ONNX (1024 dimensions, CPU, onnxruntime + tokenizers): one vector per
first docstring line and per "Search:" phrase, cache on disk (`~/.cache/tool_find_semantic/vectors.npz`)
by text hash — only changed docstrings are re-encoded. The model is the Hugging Face snapshot
`gpahal/bge-m3-onnx-int8` (~560 MB), looked up at
`~/.cache/huggingface/hub/models--gpahal--bge-m3-onnx-int8`; the layer does not download it.
Install it once with `hf download gpahal/bge-m3-onnx-int8` (or `huggingface-cli download`), and
install `onnxruntime` and `tokenizers`; without them the top-up is skipped. The model is
multilingual (XLM-RoBERTa, over
100 languages including Russian), so a Russian query is encoded directly: the semantic path needs
no ru→en dictionary — the dictionary only feeds the lexical one. The top-up is optional: no
dependencies or model, or something fell on load — the block is skipped after the encoder's
bounded wait, with one line in stderr per process saying the answer is lexical-only, and the search
works as before. Turn off: `TOOL_FIND_SEMANTIC=0` — the top-up is
off, the search is only lexical. The top-up itself can be called manually:
`python3 -m clacoto.tool_.tool_find_semantic "grab a picture from the phone"`.

One encoder for the whole machine (owner decision 18.12): the base clacoto plugin owns the model —
`clacoto.tool_.tool_semantic_encoder` is a small service (a daemon over an owner-only unix socket
in `~/.cache/clacoto-semantic/`, spawned lazily on the first need, idle-exit after
`TOOL_SEMANTIC_SERVICE_IDLE_MIN` minutes, one instance via a lock file). Every consumer — `cct find`
in any project, the recipe search — asks it through a small client instead of loading its own copy:
the service keeps one model in memory for all processes, and a project without onnxruntime/tokenizers
still gets the semantic block. The client falls back to the in-process model where the deps happen
to be importable, and returns `None` when nothing is there — after at most
`TOOL_SEMANTIC_SERVICE_WAIT` seconds (default 2) of waiting for an absent service, with the reason
left for the top-up's note; the lexical search stands on its own either way. Service knobs:
`TOOL_SEMANTIC_SERVICE=0` (service off — everyone encodes in-process),
`TOOL_SEMANTIC_SERVICE_PY` (the interpreter it spawns from), `TOOL_SEMANTIC_SERVICE_SOCK`
(path override, tests), `TOOL_SEMANTIC_SERVICE_WAIT` (the spawn wait bound, default 2 s). Manage by
hand: `python3 -m clacoto.tool_.tool_semantic_encoder --status` (ping) / `--stop` (ask it to exit).

⚠ Lazy call. The model and index cost ~1.8 s on a warm process, and they warm up even when the
lexis already answered confidently. Therefore the top-up is called **conditionally**
(`tool_find_semantic_needed`): only when the answer is weak — no finding reached the confidence
threshold (`TOOL_FIND_WEAK`, §2) or fewer than three are shown — or when it is asked explicitly:
`--sem` (like `--all`). On confident lexis instead of the block one line is printed "by meaning —
`--sem`", and a warm `tool_find` fits in ~0.5 s instead of ~2.5 s. The threshold looks at the
coverage of the findings (`coverage`); a local project finding has no coverage — it counts as full.
The hint is not printed when the meaning is off — that is what the same `TOOL_FIND_SEMANTIC=0` is for;
and when the encoder is not reachable at all, the `--sem` promise is replaced by one honest line
naming the base plugin as the owner (the hint checks reachability cheaply — a stat and a ping at most).

Why (measurement on a blind set of queries): the visibility of the needed tool among the shown
outputs grew from 62% to 72% on clacoto and from 76% to 94% on a project (Acme). The ranks of the
lexical output do not change — the block is appended from below, so the benchmarks stay green.

⚠ A vendored copy of `clacoto` inside a project is not indexed as a separate root: it is the same
library as the shared layer, and its vectors drown the tools of the project itself — the project
has its own set of vectors, the shared layer is added by itself.

## 6.4. Recipes: saved chains for a task

A recipe is a task in human words and an ordered chain of functions for it, **which the search
itself does not derive** (the storage rule below). An example on a choice by context: "open a Jira
task, check in memory what is known about it, add a comment" — "memory" at the layer comes in five
different ones (emulator, GPU, farm, Redis, MySQL), and what is needed here is the agent memory in
Redis does not follow from the words of the task. Recipes are searched but printed **after** the
`tool_find` output — and after the flat search, the chain (§6.1), and the project entry (§6); the
lexical output and the semantic top-up (§6.3) stay above them. Only a relevant recipe (lexical
confidence at or above the found floor) with at least one live step is shown, at most two.

```text
recipes:
  ℞ jira-memory-comment  (score 0.98) — open a Jira task, check in memory what is known, add a comment
    1. open the task → clacoto_tools/jira_/<file>.py:<function>
    2. what is known about the task — agent memory in Redis → <file>.py:<function>
    3. add a comment → clacoto_tools/jira_/<file>.py:<function>
```

(Illustration of the format: function names are conditional. The base starts empty — recipes are
added along the way, when the search erred not because of the description.)

The storage is the project's **search memory**: a saved recipe IS a trusted OUTCOME record
(`docs/rule/pattern_outcome.md`, `docs/guide/search_memory.md`) in `<project root>/.clacoto/memory/<intent>.json`,
written ONLY through `outcome_store` — one store for the recipe and its forget mark, no second recipe
store. The intent id is the stable hash of the task (`outcome_intent_id`), one record per task. The
trusted record holds the **pattern only** — `Outcome` (the English phrase), `Kind` (`tool`), `Do`
(2+ `cct pkg.module name` command lines, a recipe is a chain of 2+ tools), `Look`/`Avoid`/`Guard`, and
the `queries` match keys (the task plus its other formulations). It is committable knowledge — one
project's shared memory. The recipe's legacy view (`id`, `task`, `phrases`, `steps` with the exact
`path.py:function` refs, the `why`/`why_text` storage reason, `added`, `force`) rides as machine-local
evidence in `.clacoto/memory/local/<intent>.json`, which ignores itself in git (a `.gitignore` of
`'*'`); the readers present that view, reconstructing the step refs from the `Do` lines through the
catalog when the evidence is absent (a fresh clone). The project root — the main root of the repository
of the launch directory: agent worktrees see the same ones; inside a submodule the root is taken at the
superproject (a project with the `clacoto` submodule — it is a project, not `clacoto`). The old
`.recipe/*.jsonl` files are still **migrate-read** (never rewritten); `TOOL_RECIPE_DIR` overrides the
legacy folder read directly (tests).

**Storage rule**: a recipe is needed where the search itself will not give it.

- a chain the **search finds anyway** — do not save; a saved recipe only noises next to the finding;
- the search answers **wrong because of the description** — fix the docstring or the "Search:" line,
  do not breed a recipe;
- the experience has **something non-obvious** — a hidden step the search does not surface
  (`hidden_step`), a choice of context or tool not by the name of the task (`context_choice`), an
  important order of steps (`order`), or a non-trivial split of the task into steps (`split`) — save
  the recipe and name the reason in `why`/`why_text`.

The check with the search is built into the save CLI: if all functions of the chain are already in
the top-3 of the search by its steps — the recipe is not written (bypass — `--force`). Every shown
recipe counts in the usage journal (`kind: recipe`, `project: tool_find`) — it is visible that the
block really answers.

The placement rule: a recipe lives in the project of whoever saved it — whatever functions (project
or shared) the chain is made of, it is written into the outcome store (`.clacoto/memory/`) of the
current project; a directory with no `.clacoto/` learns nothing (the save is refused). The liveness of
the step functions at output time is checked by the search roots as before (§2): the step file is
searched under each root; the step is marked dead when it is found nowhere.

The search — the union of two lists (deduplication by `id`): lexical — by the task, phrases, and
step texts (the same tokenizer, IDF, and synonyms as `tool_find`); semantic — `bge-m3` embeddings
of the task with phrases (the model and cache — as in §6.3, cache `~/.cache/tool_recipe/recipes.npz`).
Order: RRF-merge of the two lists (k=60). The top-2 go into the output (`TOOL_RECIPE_TOP`,
`TOOL_RECIPE_MAX`) with two thresholds: presence in the top-5 of any list and lexical coverage
at or above `search.found_min_percent`; a recipe whose every step is outdated is not shown. The
header is `recipes:`; there is no external reranker in the recipe path (the Claude Code agent
chooses from numbered tool choices, §6.5).

Writing — through the CLI; it prints the path of the trusted record in the memory store:

```bash
PYTHONPATH=. python3 -m clacoto.tool_.recipe.tool_recipe_save \
  --task 'open a Jira task, check in memory what is known, add a comment' \
  --phrase 'what we know about the task and the comment in Jira' \
  --step 'open the task=clacoto_tools/jira_/<file>.py:<function>' \
  --step 'what is known about the task — agent memory in Redis=<file>.py:<function>' \
  --step 'add a comment=clacoto_tools/jira_/<file>.py:<function>' \
  --why context_choice \
  --why-text 'of the five kinds of memory the one needed is the agent memory in Redis — not choosable from the words of the task'
```

⚠ Recipes age: a function is renamed, a signature is outdated — the chain breaks. Liveness is
checked at output time: a dead step is marked `⚠ step is outdated` (the step file is not there or
the file has no function with such a name; the file does not parse — the step counts as alive);
the recipe does not disappear silently — a broken link is visible and honest. The price of the
check — one AST parse of the file per shown recipe, with a cache per process; the full catalog of
the root is not built for liveness. Turn off the block entirely: `TOOL_RECIPE=0`. Any failure
inside the block (liveness, embeddings) — the block is silently skipped, one line in
stderr; the search works as before. The project has no saved recipe (no `.clacoto/memory/` record and
no legacy `.recipe/` file) — the block costs nothing: no code, no model, no walk.

## 6.5. The agent chooses: numbered choices and outcomes

There is no external reranker in search. The Claude Code agent is the reranker: the hook prints a
numbered choice list and captures the pick mechanically on the next tool call. The universal
`ai_/ai_llm_rerank.py` client stays in the tree as an optional accelerator for other callers, but
nothing in search or its journal imports it.

The choices are printed when the search result is **weak** or **ambiguous**, and never replace
the result line: a confident, unambiguous answer lists nothing. Two settings on Settings →
"Search & memory" control it:

| Setting | Default | Meaning |
|---------|---------|---------|
| `search.ambiguous_margin` | `1.5` | the lead ratio: a runner-up exists and `top_weight < margin × runner_up_weight` — ambiguous, even when the top passed the confident floor |
| `search.choices_k` | `3` | how many top candidates are listed as numbered choices |
| `search.choice_link_minutes` | `15` | after `none_fit`, how many minutes the same session stays open to link a later offered run as `used_after_pick` |
| `search.choice_link_calls` | `5` | how many observed tool calls stay inside that link window |

The weak band (`50 ≤ confidence < 80` by default) is the agent's reranking step: the human hint
shows a `[NOT SURE]` block with candidate rows (never FOUND), while the numbered choices go to the
agent in `hookSpecificOutput.additionalContext`. A result below the weak floor stays `[NOT FOUND]`
with no rows and lists no choices. The agent block is compact: one line per choice — number,
tool/function label, one-line description, and the ready run line (`cct <module>`) — followed by
one instruction:

```text
1. browser_capture_shot — take a page screenshot — run: cct browser_.browser_capture_shot
2. browser_click — click an element — run: cct browser_.browser_click
3. browser_open — open a page — run: cct browser_.browser_open
pick one of these and run it, or reply that none fits
```

The human sees the numbered lines in the `PostToolUse` hook `systemMessage` (indented under the
search line); the agent gets the same block in `hookSpecificOutput.additionalContext` with
`hookEventName: "PostToolUse"`. The hook does not pick on the agent's behalf, does not spawn a
model or a subprocess, and makes no network call: the choice happens in the agent's normal next
step.

**Capture.** The hook writes a pending choice state for the session beside the show journal
(`pending-<session>.json`, with the search id, query, cwd and choices). The next Bash call's tool
usage reader (`tool_usage_bash.py`) parses the command's runs and imports, including
`cct <module>` lines the normal run parser skips. When one names a listed choice (module,
function, or its where/label), the pending state is closed with a `find.choice` journal event:

```text
payload: search_id, query, outcome: "chosen:<tool>", tool, name, run, cwd,
         rank, picked_from_list, rank_1, run_name, run_t, via
```

The event shares the search's `search_id` with the `find.show` record, so one id threads the
whole decision. A new search closes an older pending choice as `none_fit`; the Stop hook (and
UserPromptSubmit) closes any still-open pending choice as `none_fit` when no listed tool was used
— that is the miss signal for the tool loop. The miss registry (`tool_missing`, §6.7) also gets
the searched steps of a chain that ended in `none_fit`, each with its chain id and index; a flat
search keeps its one query step. The whole glued query is never a miss step.

**Link window.** After `none_fit` the search stays open for linking in the same session, until
the next find, `search.choice_link_minutes` minutes, or `search.choice_link_calls` observed tool
calls (the linking call counts). A later `tool.run` of one of the offered candidates, or of a
tool whose module matches one, writes another `find.choice` with the same `search_id`:

```text
payload: search_id, query, outcome: "used_after_pick", tool, name, run, cwd,
         rank, picked_from_list, rank_1, run_name, run_t, via, note, overrides: "none_fit"
```

The `rank` is the 1-based position in the shown list; `picked_from_list` and `rank_1` feed the
rerank quality counters. The `note` records that this overrides the earlier `none_fit`; readers
take the effective outcome per `search_id`, so the search counts as used rather than missed.
Stop and UserPromptSubmit keep the link window; a new find clears it.

**Memory.** A `chosen` or `used_after_pick` outcome is trusted at once
(`outcome_base.py`, `OUTCOME_DRAFT_STATED_SOURCES`) and stored as an outcome record whose Do is
`cct <module>`. The next similar query reads it from memory: the learned block names that tool
and says `(from memory)` (`tool_find_memory.py`). The `none_fit` outcome is a miss signal, not a
learned answer.

**Journal compatibility.** New `find.choice` fields (`rank`, `picked_from_list`, `rank_1`,
`run_name`, `run_t`, `via`, `note`, `overrides`) are optional: old `chosen:<tool>` / `none_fit`
records without them still parse and render, and the old `find.choice` payload shape is
unchanged when no link field applies. `find.show` steps carry `choices` and `ambiguous` (and the
record `search_id`, `choices`, `ambiguous`, `verdict`); no `reranker`, `reranker_score`, or
`reranker_none` fields are written. Old journal records that still have those fields parse and
render without them — the fields are ignored. Statistics (model version 40) counts `chosen`,
`used_after_pick` and `none_fit` once per effective search id per day and project, ships the
per-search rows (with the optional rank fields) to the dashboard, and derives the picked-from-list
and rank-1 rates from the public outcome fields. `cct usage` also counts a linked
`used_after_pick` search as followed even when its run landed past the 10-minute usage window.

## 6.6. Show journal: search writes, hook shows

A recipe found by search is not always seen by the human: both `cct find` and `tool_find_steps`
work in Bash, whose stdout does not reach the terminal. Split into two points so each is
responsible for its own: **search writes the record itself, the hook shows it to the human** —
there is no parsing of someone else's output by regularities at all; the hook reads the journal.

- **Search writes** (`src/clacoto/tool_/tool_find_journal.py`): every real search — a chain of steps
  (§6.1, the project entry without `--flat`) or a flat output (`tool_find --flat`) — appends one
  JSON line to `~/.cache/claude_recipe_show/recipes.jsonl`. Fields: `t` (unix time), `session`
  (session number of the console), `cwd`, `kind` (`chain`|`flat`), `query`, `search_id`, `choices`,
  `ambiguous`, `verdict`, `steps` — `text` of the step, `lexical` with raw weight
  `lexical_score` and normalized `confidence` percent (the lexical peak), `choices` (the numbered
  choices of a weak/ambiguous step), `shown` (the human hint's candidate rows with their own
  `weight`, `confidence` and `perfect_weight`), `ambiguous`, `affinity_moved`, `weak`, `verdict`
  (`confident`|`weak`|`none` — the verdict of the top hit, `tool_find_confidence` over the same
  confidence the list shows);
  `saved_recipe` — `title` + `similarity`, or `null`. The record is assembled from what the search
  already counted: no external reranker is called, the inventory is not rebuilt.
  `TOOL_USAGE_OFF=1` — the journal does not write; a write failure is silent (the journal has no
  right to hold the search); the file — 0600. Read: `tool_find_journal_load(path=None, session='', since=0.0)`.
  A step with verdict `none` is also appended to the miss registry — `tool_missing`, §6.7.
- **Hook shows** (`hooks/claude_hook/claude_hook_recipe_show.py`, `PostToolUse` on Bash): records
  of its own session, fresher than the cursor `~/.cache/claude_recipe_show/cursor-<session>`, in
  one `systemMessage` field (up to 8 recipes, beyond — `… N more`; a block — up to 15 lines, the
  tail — "…"). One `TOOL SEARCH` block per search step, blank line between blocks; a flat search
  is one block without the step marker. `TOOL SEARCH` is dim; the label is a filled badge —
  `[FOUND]` green, `[NOT SURE]` yellow, `[NOT FOUND]` red/orange with no rows under it; the
  phrase is bold white in quotes. Every candidate row shows its own confidence percent and a
  ten-cell bar (green for FOUND, yellow for NOT SURE), the tool name in green and the description
  dim gray, aligned and shortened to the terminal width (`COLUMNS` or a tty size; otherwise
  about 100 columns) so the row never wraps. A row without a weight has no bar and no percent —
  the percent is never invented or copied from the top. A chain step carries the dim `step n/N`
  marker after the title; the 📒 line after the last step is the found saved recipe. The verdict
  reads the step's `verdict` — `confident` (`tool_find_confidence`: the weight over the floor,
  and either the query words covered — for a one-word query, whose cover promises nothing, at a
  1.1 lead — or at least half the words covered at a 1.5 lead over the runner-up), `weak`, or
  `none`; a numeric confidence below the current weak floor turns the step NOT FOUND and removes
  its rows. A weak or ambiguous search still sends the numbered choices and the instruction to
  the agent in `hookSpecificOutput.additionalContext` (§6.5), byte-identically; the human block
  never prints paths, run commands, or the instruction. `CLAUDE_RECIPE_SHOW_COLOR=0` or a
  non-empty `NO_COLOR` turns ANSI off and keeps the bracketed labels; every styled segment resets
  first and after. The show is one-shot: after the show the cursor at the time of the last shown
  record; the next call is silent; the exit code is always `0`; its own error — a silent skip.
  The color does not get into the journal. The session table that shows the recipes graduated
  with the session machinery — `docs/guide/ecosystem.md`.

⚠ Records are written only by the points that print the result to the human: the `tool_recipe_block_show`
library (it is called from the library and from the CLI) and the `--map` branch — the journal does
not write, otherwise the journal would be full of measurement runs and tests.

⚠ And the journal and the cursor are someone else's files: a broken journal line is skipped, does
not drop the reading; a cursor write failure is silent — the show will then repeat.

## 6.7. Miss registry: `tool_missing` — what was searched and not found

A search miss (a step with verdict `none`, or a closed choice with `none_fit`) drowns in the show
journal: there a line per search, and "not found" is one field inside. Without context a miss is
useless: "send a callback again" says nothing about what the human was doing.
`src/clacoto/tool_/tool_missing.py` gives each miss step a separate line in
`~/.cache/tool_usage/missing.jsonl` — the same directory as the `tool_usage` journal, the same
switch `TOOL_USAGE_OFF`; the path is changed by `TOOL_MISSING_FILE`:

| Field | What is in it |
|-------|---------------|
| `t`, `session`, `cwd` | the same as in the show-journal record |
| `project` | the project basename: git toplevel from cwd; no git — the cwd basename |
| `query`, `step` | the whole query and the text of the miss step |
| `chain_id`, `step_index` | the chain identity and the 1-based searched step index; absent on a flat miss |
| `lexical`, `lexical_score`, `confidence` | the lexical peak, its raw weight and normalized confidence percent — **if** there were (an empty output — null) |
| `context` | the last human utterance before the search, ≤400 characters, in one line |

A chain closed as `none_fit` records its weak (not confident) searched steps with the chain id and
index; its `none` steps were already recorded by the show journal, and agent-work steps are never
misses. The reader ignores old whole-query rows that glued a chain's steps into one string: the
exact old shape is a row without chain identity whose step equals its query and matches the query
or joined step texts of a multi-step chain record in the same session, when that phrase is not
itself one of the chain's steps. The registry is not rewritten.

Old registry rows with `reranker` / `reranker_score` still read; those fields are ignored and no
new row writes them.

The journal writes itself: `tool_find_journal_add` calls `tool_missing_add` only when the record
has a miss. The transcript is read by the tail (`claude_hook_transcript_rows`); without a miss it
is not opened at all; any read failure — a line without context; the search does not hold. The
summary — `tool_missing_report` and the CLI:

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_missing --days 7 [--project X] [--limit N] [--json]
PYTHONPATH=. python3 -m clacoto.tool_.tool_missing --backfill   # bring old misses from recipes.jsonl
```

Grouping by (project, step text); the table `Times | Project | Query | Sessions | Last time | Context`,
repeats in front: what is searched again and again is a candidate for a tool (`guide/retrospective.md`, §3).
`--backfill` is idempotent: the pair (session, time, step) is already in the registry — skipped;
the context is taken as the last utterance **before** the time of the record.

⚠ **The context is the last human utterance, not the intention of the query**: between it and the
step the whole agent turn could have lain, and the utterance could have aged. This is an anchor for
memory, not a quote of the task.

⚠ **The grouping is textual** (case, spaces, trailing punctuation): "find a payment" and "payment
by uuid" — different report lines, even about the same thing. Synonyms are merged by the human eye,
not by code; the number of repeats is then under-stated, not over-stated — this is an honest lower edge.

⚠ Sessions of background subagents lie outside `~/.claude/projects` — their misses get into the
registry without context: the transcript is not found, the line is written anyway.

⚠ In a long session the context of a miss can also stay empty: the transcript is read by the tail
(2 MB), and if the session survived the miss by several days, the utterance before it does not get
into the tail. We do not read deeper deliberately: the registry has no right to hold the search
(neither live, nor `--backfill`).

## 6.8. Consolidated report: `tool_stats` — all three journals at one glance

Search (§6.1–6.6), misses (§6.7), and launches live in different journals; the question "how is
the layer used in a week" requires all at once. `src/clacoto/tool_/tool_stats.py` gathers
`usage.jsonl`, `recipes.jsonl`, `missing.jsonl`, and the inventory into one report — markdown to
the terminal, standalone HTML and PDF; the hook command `/tool-stats` prints it to the human
without tokens. The device, visibility areas, and pitfalls — `tool/tool_report.md`.

## 7. Boundaries

- **Related words live in the table, not in the head.** "Log in" and "a logged-in client" —
  different words; the lexical search will not link them until the pair is written into
  `tool_find_synonyms.txt`. Not written — §5 works; found by the map — add the line.
- **Service folders do not get into the inventory.** The walk cuts any branch with a dot
  (`file_walk`): `.claude/worktrees` — the working trees of the same library; without the cut each
  branch would double half the output.
- **The inventory is built every launch** (~2 s for 500 records), but each root — once per
  process: the header and the search count the roots in pair, not twice. There is no index on disk
  deliberately: a stale one answers confidently and wrongly, and that is worse than not answering.
- **The tool removes itself from the output.** Otherwise the words of the examples from its own
  docstrings become the corpus and catch other queries — on "I want to log in" it found itself.
- **A root without an inventory — not an error.** A nonexistent and empty project root is skipped
  with one warning line; the search answers by the remaining layers (§2).
- **Only ordinary files go into the inventory.** A link to a device or a fifo inside the root
  (`zero.py -> /dev/zero`) is not read at all: otherwise the walk would read to the end of memory,
  not to the end of the file.

## Pitfalls

1. **A function without a docstring is found by nothing** — neither by this search, nor by `grep`
   by meaning. An empty docstring of a public function is caught by the auto-check from `rule/code_checks.md`.
2. **A first line of the form "Returns X"** — words by which they do not search. The function is
   formally described and practically invisible.
3. **`tool_` is not a branch of the project's tools.** `<root>/tool/**` from `rule/llm_tool.md` — the
   auto-discoverable tools that the LLM sees and that know the tables of the project. Here it is
   an ordinary namespace of the shared layer, and it knows nothing about the project.
4. **The words of examples in docstrings — also corpus.** An example query written into a function's
   docstring starts to catch that query. `tool_find` filters itself, but for neighbours the examples
   are better written in the words by which the module is described anyway.
5. **A high `score` with a low `coverage` — junk.** One word matched in the name, and the weight
   ran up by the weight of the field. Therefore the rank is `score × coverage` — `weight`, it is
   also in parentheses; one word with a fragment kinship over the whole top of the list will no
   longer climb.
6. **`--root` is a directory of namespaces, not the root of the repository.** Point at `.clacoto`,
   not at `/srv/www/acme-service-ai`: the root is the directory whose subdirectories are namespaces
   (§2); with the whole repository the service and foreign branches get into the inventory, which
   are usually searched separately. The auto-search (§2) does not break this boundary: it takes the
   existing tool directories (`.clacoto`, `src`) and only when its own roots are not named at all.
7. **Project search is not a second ranker.** An heir of `ToolFindProject` that overrides `search()`
   or `show()` loses the roots, the gluing, and the fallback: overriding is allowed for `local()`
   and `docs()` (§6). The base scores your findings itself (§6, merging); if `local()` returns
   records of your own shape, fill `score` — a row without a weight weighs zero and sinks below
   the shared answer, which is right for junk and wrong for everything else.
8. **Relatedness does not judge the neighbours of a region.** `ssh_put` versus `ssh_x`,
   `adb_screen_describe` versus `adb_input_wake` — they have the same neighbours, the score is the
   same. Both errors of the §6.1 measurement are exactly such; they are cured by the step
   formulations and synonyms, and the reader — by the second finding of the step. On the measurement
   the relatedness has not shown benefit yet (the cross-region error is already cured by voting)
   and has not worsened a step — the assessment of benefit awaits a bigger set.
9. **`config`, `logging_`, `tool_` are related to almost everything** — every second namespace
   imports them, and the relatedness with them is high by infrastructure, not by subject. Steps of
   the chain rarely land there, so there is no harm on the measurement; if it starts to interfere —
   the correction is by computation (weight by the number of neighbours), not by an exclusion list.
10. **Common words in the "Search:" line pull foreign queries.** "code into an image" and "find
    errors in the logic" in `code_map` dragged the map onto "static map osm tiles as an image" and
    onto watching errors in the logs; write the phrases in the words of the module itself, and the
    common words — only if they truly describe it (06.12.2026, holdout W28/W19).
11. **A typo in the "Search:" line silently returns it to ordinary prose:** "Search phrase —" and
    "Search -" are not indexed; the tool stops being found by its own words, although the docstring
    looks described. They are caught by `tool_catalog_search_typos`
    (`python3 -m clacoto.tool_.tool_catalog --typos [ROOT]`, exit code 1 — there are lines that the search
    will not see), and the project must run it over its own tool catalog.

## Verification

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "capture the phone screen" --limit 3
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "I want to log in"      # must admit the weakness
PYTHONPATH=. python3 -m clacoto.tool_.tool_catalog --typos               # "Search:" lines without typos
PYTHONPATH=. python -c "from tool_.tool_catalog import tool_catalog; print(len(tool_catalog()))"
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_test.py -q        # project roots: fixtures, without the network
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_project_test.py -q  # the base of project search
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_steps_test.py src/clacoto/tool_/tool_find_affinity_test.py -q  # chains
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/recipe/ -q                                 # recipes: storage, search, block, CLI
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_journal_test.py -q                # show journal: writing and reading
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_missing_test.py -q                     # miss registry: summary and backfill
PYTHONPATH=. python3 -m pytest hooks/claude_hook/claude_hook_recipe_show_test.py -q   # showing the journal to the human
```