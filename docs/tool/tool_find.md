# Tool Find — find a tool by intent, not by memory

> The shared layer has no registry and no single entry point. Say in words what you need; the
> search walks the tool roots, ranks the candidates and shows a short card. A second variant of an
> existing tool is usually written because the first one was never found. The ranking rules are in
> [tool_find_ranking.md](tool_find_ranking.md); chains are in [tool_find_chain.md](tool_find_chain.md);
> the choices, journal and misses are in [tool_find_journal.md](tool_find_journal.md); the semantic
> top-up is in [tool_find_semantic.md](tool_find_semantic.md); learned answers are in
> [tool_outcome.md](tool_outcome.md); saved chains are in [tool_recipe.md](tool_recipe.md).

Search: find a tool by words, cct find, where are the project tools, tool catalog inventory, search roots, tool map, search cache, tool duplicate check

## 1. Purpose and commands — when to call

Before you write a function, a file or a namespace, and before you reach for `grep`.

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "capture the phone screen"
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "compare two frames" --limit 5
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "capture the phone screen" --all --sem
cct find "one-off database query"
cct find --docs "how to write a page"
```

`--docs` searches the documentation pages instead of the tools: the project's own pages, then those
of Clacoto and its installed extensions. It prints the page and its best matching section.

An extension installed both as a package and as a plugin is one search root: the copy of the plugin is read.

A normal call prints a card with the top findings, each with its confidence percent and run line.
The head line carries the verdict: a confident hit, numbered weak choices, or `not found ⚠`.
`--all` shows the full list. `--verbose` adds the raw weight. `--json` is the machine answer
(`query`, `verdict`, `confidence`, `head`, `choices`, `results`). `--tests` keeps test functions in the output;
`--probe` marks a verification search so it stays out of usage statistics.

## 2. Search roots and layers

`clacoto` does not know the project's tools: it does not see its own `.clacoto/tools/ci_/acme_ci_which.py`,
and the agent guesses module names. Search is pointed at the project roots. `--root` is repeatable;
the same roots are read from `TOOL_FIND_ROOTS` (paths through `os.pathsep`). The variable is read by
`tool_find()` itself, so hooks and calls from code see the project layer without edits. Duplicate
paths count once; a root inside a root goes out before the scan, so the tree is walked once. A root
the outer walk prunes keeps its own scan.

Neither `--root` nor the variable: the roots are taken automatically from the git toplevel's tool
directories (`.clacoto/tools/`, on un-migrated ones `.clacoto/src/`, `.clacoto/`, `project_ai/`
and `src/`; for
example `acme-service-ai/.clacoto/tools`), if they
hold namespace folders (`dashboard_/` form). No git, or no namespaces in it, is silence, not a
warning. The first printed line names the roots that were really searched, then the universal tools
layer once: `— clacoto-tools 1.0.0` from the installed distribution, or `— clacoto-tools: not
installed`. A root is a directory whose subdirectories are namespaces (the `ci_/` package with
`ci_*.py` files); `tool_catalog` builds the root inventory, with no separate scanner. `tool_find_roots`
resolves the roots, `tool_collections` lists the installed collections, `tool_find_project` is the
project-side entry, and `tool_find_docs` searches the documentation pages themselves.

```bash
PYTHONPATH=.clacoto:src:clacoto python3 -m clacoto.tool_.tool_find --root .clacoto "which CI builds the repository"
PYTHONPATH=.clacoto:src:clacoto python3 -m clacoto.tool_.tool_find --root .clacoto --map
```

Test code is excluded from the output: `*_test.py` files and `test_*` functions are checks of tools,
not tools; in their own words they insert the checks' "job" and "uuid" between working candidates.
Their finding's weight is not passed to the module. `--tests` returns the tests as they are. Every
hit says where it is from and how to call it. The run line is `python3 -m <ns>.<module>`; if the
root has a project entry point, `cct <module>`. The entry name is shared across projects; without a
search class it comes from `bin` next to the root: first the shared name `cct`, then the legacy
heuristic (the only executable script, or the one whose content calls namespaces; two dispatchers
are not told apart), then `python3 -m`. Hit scoring is the same for all roots; at equal weight a
project finding sorts above a shared one. A missing or empty root is skipped with one warning line
(`⚠ Roots skipped (missing or empty): …`), not an error.

## 3. Inventory and cache

The inventory has two halves: public module-level functions (from docstrings) and documentation
topics (the contents table of `docs/readme.md`). Both wheels ship their docs including that index,
so the topic index is present in an installed package too; the `Documentation:` page line resolves
to the existing installed file. `tool_catalog` parses syntax trees without importing, so class methods and functions without
docstrings are invisible. The module's first docstring line is the reason for the call; the
`Search:` line is the strongest indexed field. The `[CLI]` mark is set per function, not by the
presence of `__main__` in the file: the module's command reaches the function if it is called from
the `if __name__ == '__main__'` block (directly or through helpers) or is named the same as one of
the subcommands declared in `add_parser`. A module without `add_parser` gets just `[CLI]`; a file
where `__main__` occurs only in documentation text gets nothing.

The same walk collects the module's libraries: all imports, including lazy ones inside a function
(`from pypdf import PdfReader`). `find_spec` only looks for the module and does not import it. A
missing library gives the finding an honest mark (`⚠ missing pypdf`); a fallback import folded in
`try:` is removed from the count, names with a trailing underscore and everything in the very root
are local, and a failure of the check itself counts as present.

`tool_catalog` prints the inventory and checks the `Search:` lines:

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_catalog
PYTHONPATH=. python3 -m clacoto.tool_.tool_catalog --kind func --namespace tool_find
PYTHONPATH=. python3 -m clacoto.tool_.tool_catalog --cli
PYTHONPATH=. python3 -m clacoto.tool_.tool_catalog --typos
```

The inventory is cached per root under `~/.cache/clacoto/tool_catalog.<root hash>.pickle`; no more
than `TOOL_CATALOG_CACHE_ROOTS_MAX` (16) root files live in the directory, and a hit touches its file
so the trim after a write drops the least recently used. The cache holds inventory records and tree
stamps: folders `mtime_ns`, files `(mtime_ns, size)`, and the records of every file beside its mark.
Validity is `stat` only, without a walk: a changed file is caught by its stamp, a new or deleted one
under a folder by the folder timestamp. A stamp gone, moved, a different root or format version
rebuilds the inventory; a changed root walks only changed and new files, reuses the unchanged records
from the payload and drops deleted ones (files with no records keep an empty list). A folder time
alone, such as `__pycache__` appearing beside a tool, therefore costs a walk, not a parse. An old
or broken payload is a full build, never an error; the environment `missing` marks never enter the
cache. `TOOL_CATALOG_CACHE`
sets the file (the root hash is appended to the name, e.g. `path/to/file.pickle.<hash>`), an empty value or `0` turns the cache off,
`TOOL_CATALOG_CACHE_DIR` moves the directory, and `TOOL_CATALOG_CACHE_ROOTS_MAX` caps the root files.
A cache fault falls back to the walk. The write is atomic (temp file + `os.replace`); parallel
builders do not interfere. The timestamp is not content: a coarse-clock filesystem could miss a
write in the same tick; `tool_catalog_cache_test.py` tests the stamp shift. The cache does not know
about plugin-setting changes (`clacoto_path_plugin_enabled`): enabling or disabling a plugin does
not move the stamps, so the inventory updates at the first file edit; cure with
`TOOL_CATALOG_CACHE=0`. Tool collections are discovered through the `clacoto.collections`
entry-point group; `search.collections_order` sets their order.

On top of the inventory sits the prepared corpus: the vocabulary and kinship indexes the
ranker builds from the records. It is a pure function of the record contents, the root
marks, the `tests` flag and the ranking code, so it is built once per that content and
kept in-process; a copy is also stored as a pickle beside the catalog cache under the
same content fingerprint, so the first query of a fresh process loads it instead of
re-tokenising the whole inventory. A changed record changes the fingerprint and the
stored copy is refused — the same law as the catalog stamps, one level up. The memory
reads behind a query (store dirs, trusted records, the stale-tools module set) repeat
in the same way, guarded by file stamps and the identity of the scanned record lists.

## 4. Project search

A project's own module intent lives in the module docstring, which the shared layer does not index:
`db_/db_query.py:db_query` is found by its function docstring, while `report_/report_query.py`
with the module heading "One-off database query" is not.
`ToolFindProject` adds a local index and merges its rows with the shared ranking by the same
weight. The local index uses the same Cyrillic→English expansion as the shared layer:
`tool_find_project_local_find` takes query groups from `tool_find_query_groups`, the same function
the shared path uses. Local weights are the name 3.0, the summary 1.0 and the `Search:` line 1.5;
coverage counts the best kinship per group. Containment counts as kinship only when the shorter
word is a substantial part of the longer (`TOOL_FIND_PROJECT_CONTAIN`): an inflected form keeps
most of the word, while `board` in `dashboard` or `pay` in `payment` is a letter match, not a sense
match.

```python
class ClacotoFind(ToolFindProject):
    def roots(self):
        return clacoto_tool_dirs(ROOT)

    def local(self, query, limit):
        return tool_find_project_local_find(query, records=project_tools_index(ROOT), limit=limit)
```

`roots()` is the only required method; `entry()` is given by the base (`cct find`). `docs()`
(documentation directories on top of `roots()`) and `local()` are empty by default; `limit` is the
number of candidates. Do not override `search()` or `show()`: the base provides the shared layer
(`search()` calls `tool_find()` in process with the project roots), the header, one ranked list
(`tool_find_text()`), the merge through `tool_find_score` and `_tool_find_rank`, the fallback when
the shared layer did not answer, the chain, and the journal. A local row that duplicates a shared
row of the same module stays only when it weighs more than every shared row of that module; a
module the shared scan does not see always joins. The project entry is `cct find`. The project
measurement uses `tool_find_bench(flat, chains, find=FIND.search)`.

## 5. The map and the verdict

`coverage` is counted by the quality of the matches, not by their number. When the search is weak
or misses, `--map` shows namespaces with a function counter and topics in one line; test modules
and non-namespace files do not appear. An honest "not found, here is the map" is cheaper than a
confidently wrong answer.

The verdict is one law shared by the CLI, the hook, the journal and the statistics. The top hit's
confidence — its weight as a percent of the weight a perfect hit would get for the same query
(every query term in its strongest field, same boosts, full coverage, clamped 0–100) — is compared
with `search.found_min_percent` (default 80.0) and `search.weak_min_percent` (default 50.0), over
the coverage and lead rules of `tool_find_score_confidence`. Below the weak floor the verdict is
`none` (`not found ⚠ (closest: …)`, the hook prints `[NOT FOUND]` with no rows); in the weak band
(50–80 by default) it is `weak` (`[NOT SURE]` with candidate rows and numbered choices); at or
above the found floor the coverage and lead rules decide `confident` or `weak`. Details are in
[tool_find_ranking.md](tool_find_ranking.md) §2.

## 6. Known problems

1. **A function without a docstring is invisible.** The first line must name the job, not start
   with "Returns". The `Search:` line must be `Search: ...`; a typo in it hides the tool, and
   `tool_catalog --typos` catches it. `tool_` is not a branch of the project's tools; it is an
   ordinary namespace of the shared layer.
2. **Common words in `Search:` pull foreign queries.** A `code_map` line with "code into an image"
or "find errors in the logic" dragged the map onto foreign queries. Write the words of the module itself; the
   words of examples in docstrings are also corpus. `tool_find` filters itself, but neighbours
   should write examples in the words that describe the module.
3. **`--root` is a directory of namespaces, not the repository root.** Point it at `.clacoto`, not
   at the project folder (`/srv/www/acme-service-ai`); with the whole repository the service and
   foreign branches get into the inventory.
4. **Project search is not a second ranker.** An heir that overrides `search()` or `show()` loses
   the roots, the merge and the fallback. A local row without a weight weighs zero; fill `score`.
5. **A root without an inventory is not an error.** The search answers from the remaining roots.
6. **The tool removes itself from the output.** Its own examples do not become candidates.
7. **A high raw weight with low coverage is junk.** The rank is weight multiplied by coverage; read
   the confidence percent.
8. **A typo in the `Search:` line silently returns it to ordinary prose.** `Search phrase —` and
   `Search -` are not indexed; `tool_catalog --typos` exits 1 when a line will not be seen.
9. **Service folders do not get into the inventory.** The walk cuts any branch with a dot
   (`.claude/worktrees`) — `.clacoto/` is the named exception, it is walked — or each branch
   would double half the output.
10. **Only ordinary files go into the inventory.** A link to a device or a fifo inside the root
    (`zero.py -> /dev/zero`) is not read at all.
11. **The inventory is built every launch** (about 2 s for 500 records), but each root once per
    process: the header and the search count the roots in pair, not twice.

## 7. Check

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "capture the phone screen" --limit 3
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "I want to log in"
PYTHONPATH=. python3 -m clacoto.tool_.tool_catalog --typos
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_project_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_catalog_cache_test.py -q
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4ebc88fb
tool_catalog  586264af
tool_collections 178485f6
tool_find     27fb298e
tool_find_docs 5a75f4a7
tool_find_project e33949dc
tool_find_roots 4efee7fc
-->
