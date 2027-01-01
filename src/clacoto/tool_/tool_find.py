"""
Find a tool by intent: "I want to log in" → what does the logging-in here.

Search: find a tool by intent, search the layer functions, cct find.
Documentation: tool_find

The shared layer holds more than four hundred functions and keeps no central registry; a
second variant of an existing function is usually written not from laziness but because
the first one was not found. There is one entry point: say in words what you need and get
a short list of candidates with path and first docstring line.

Search is **lexical**, without embeddings: the inventory is built by walking the tree in a
couple of seconds (`tool_catalog`), a repeat of the same tree comes from the disk cache
with file stamps checked in fractions of a second (stale answers are never served), and
query words are matched against inventory words by a shared fragment — so "login" finds
"auto-relogin", and "frame" finds "frames". Plain lexis is helped by refinements: Russian
ending stripping ("вкладку" and "вкладки" are one word), an English suffix stripper
(snapshots, capturing, captured normalise to a common root), the synonym table
`tool_find_synonyms.txt` ("hung" ↔ "unresponsive", "chrome" ↔ `browser`) and the docstring
line "Search: …" (or the Russian legacy "Ищут словами: …") — the task phrased in living
words; it is indexed under the highest weight. A Cyrillic query is scored on both its own
words and their English translations through `tool_find_ru_en.txt`, so a Russian or an
English catalog answers alike; the terminal gets one hint line. The `ё` key is not a search condition: in corpus and query
it folds to `е` — "отчёт" and "отчета" are one word even without endings. When the query
is weakly covered and the refinements did not help, a map is printed instead of invented
output — namespaces and documentation topics that show where to look next.

A multi-step query ("…, then …") is answered by the CLI as a chain of steps, like
`tool_find_steps`: each step is searched by its own query, not by one bag of words;
`--flat` gives one ranked list, as before chains. `tool_find()` from code stays a list:
the chain is a property of the entry point, not of the ranker.

Functions from test files — `*_test.py` and `test_*.py` — and names starting with `test_*`
are not in the output: a test's title describes a check, not a tool. Its weight is not passed
to the functions of the module it checks; `--tests` keeps the tests in the output as they are.

Search spans several layers: besides `clacoto` itself — project roots (`--root DIR`
repeatable or `TOOL_FIND_ROOTS` via `os.pathsep`). A root is a directory whose
subdirectories are namespaces (like `clacoto` itself: `ci_/` with `ci_*.py` files); the
inventory of each root is built by the same `tool_catalog`, there is no separate scanner.
With neither `--root` nor the variable, the root is found by itself: `.clacoto/` (or
`src/` for un-migrated projects) of the git toplevel above the current directory, if it
holds directories like `dashboard_/`; a normal call from a project sees its own tools
without leading arguments. The first printed line lists the roots actually searched
(`Search roots: [acme-service-ai/.clacoto], [clacoto]`): blindness to the project layer
is visible at once. Findings are marked with the root label (`[acme-service-ai/.clacoto]`)
and the run line (`python3 -m <ns>.<module>`, or `<bin> <module>` when an entry point sits
next to the root). A missing or empty **given** root is not an error: it is skipped with
one warning line; auto-search stays silent when git or namespaces are absent.
"""
import hashlib
import math
import os
import pickle
import re
import sys

from functools import lru_cache
from pathlib import Path

# The file is also run by path (`python3 clacoto/tool_/tool_find.py`). Then the first on
# the path is the file's own directory, and `import tool_` finds the sibling module, not the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto.project.project import (CLACOTO_DIR, CLACOTO_ENTRY, CLACOTO_LEGACY_ENTRY,
                               PROJECT_LEGACY_ENTRY, project_entry_shown)
from clacoto.tool_.tool_catalog import (tool_catalog, tool_catalog_cli_mark, tool_catalog_namespace)
from clacoto.tool_.tool_find_journal import tool_find_journal_chain, tool_find_journal_flat
from clacoto.tool_.tool_find_semantic import (tool_find_semantic_block_text, tool_find_semantic_hint,
                                      tool_find_semantic_hits)
from clacoto.tool_.tool_find_verdict import (tool_find_verdict_choices, tool_find_verdict_head,
                                             tool_find_verdict_json, tool_find_verdict_tail)
from clacoto.clacoto.clacoto_alias import clacoto_alias_rows, clacoto_alias_warn
from clacoto.tool_.tool_find_score import (TOOL_FIND_CONFIDENT_COVERAGE, TOOL_FIND_CONFIDENT_MARGIN,
                                   TOOL_FIND_CONFIDENT_MIN_COVERAGE, TOOL_FIND_CONFIDENT_SOLO_MARGIN,
                                   TOOL_FIND_CYRILLIC, TOOL_FIND_EN_ENDINGS,
                                   TOOL_FIND_EN_MIN_ROOT, TOOL_FIND_ENDINGS, TOOL_FIND_MIN_ROOT,
                                   TOOL_FIND_RU_EN_FILE, TOOL_FIND_SELF, TOOL_FIND_SPLIT, TOOL_FIND_STOP,
                                   TOOL_FIND_WEAK, _is_test, _ru_en_map, _stem,
                                   _tokens, tool_find_score_confidence as tool_find_confidence,
                                   tool_find_score_floor_verdict as tool_find_floor_verdict,
                                   tool_find_score_is_self as tool_find_is_self,
                                   tool_find_score_percent as tool_find_percent,
                                   tool_find_score_perfect_weight as tool_find_perfect_weight,
                                   tool_find_score_query_groups as tool_find_query_groups,
                                   tool_find_score_translate_ru as tool_find_translate_ru)
# The search roots law lives in its own leaf (it needs the catalog, not the hub). The hub
# re-exports every name, so `_roots`/`_scan`/`_tag`/`_ROOTS_SCAN` keep answering from here.
from clacoto.tool_.tool_find_roots import (TOOL_FIND_ROOTS_ENV, TOOL_FIND_ROOTS_SCAN as _ROOTS_SCAN,
                                   _roots_scoped, tool_find_roots as _roots,
                                   tool_find_roots_auto as _auto_roots,
                                   tool_find_roots_declaration_only as _declaration_only_root,
                                   tool_find_roots_extensions as _extension_roots,
                                   tool_find_roots_git_toplevel as _git_toplevel,
                                   tool_find_roots_has_namespaces as _has_namespaces,
                                   tool_find_roots_layer_text as _layer_text,
                                   tool_find_roots_scan as _scan, tool_find_roots_tag as _tag)

TOOL_FIND_LIMIT = 12
TOOL_FIND_CARD_TOP = 3          # how many findings the short card shows (a normal call)
# The past project entry — an address marker: its presence in a folder means "a project
# lives here", but the call is already `cct` from the plugin (`project_entry_shown`).
TOOL_FIND_ENTRY = 'cct'        # the entry name is shared: the plugin puts it on PATH
TOOL_FIND_MIN_STEM = 5          # the shared piece from which words count as kin
TOOL_FIND_PREFIX = 0.85         # a shared start: "picture" and "picture-DAT" are one word
TOOL_FIND_FRAGMENT = 0.45       # a piece in the middle: "login" inside "relogin" — maybe chance
TOOL_FIND_SEMANTIC_HITS = TOOL_FIND_CARD_TOP   # enough findings for the "by meaning" top-up to be an add-on,
                                               # not the only window: fewer — the lexis answered thinly
TOOL_FIND_SYNONYM = 0.9         # a match by a synonym-group word — a bit cheaper than exact
TOOL_FIND_SYNONYMS_FILE = Path(__file__).resolve().parent / 'tool_find_synonyms.txt'
# Where the accepted rows land: an installed layer (pip, a plugin cache) is read-only, so the
# write cannot go into the shipped file. On read the cache merges with the shipped table — the
# same law as the merge of same-named packages: the shipped file is not edited, the additions
# are laid beside it. `tool_find_grow --apply` writes here; a checkout keeps working as before.
TOOL_FIND_SYNONYMS_CACHE = Path.home() / '.cache' / 'clacoto' / 'tool_find_synonyms.txt'
TOOL_FIND_PROJECT = 1.15        # a small bonus for a project-root finding in the flat ranking: the project's own
                                # tool is the most specific answer to the project's query — the same idea as
                                # TOOL_FIND_STEPS_PROJECT in the chain walk, multiplicative so the printed weight
                                # stays the ordering key
TOOL_FIND_DEPRECATED = 0.5      # a registered deprecated alias ranks below its live twin: the same multiplicative
                                # penalty idea, so the weight stays the ordering key and the live name wins a tie

# Packages folded onto the floors of the new layout: a project's `scripts/deploy.py` is not a floor.
_WHERE_FLOORS = {'hooks': ('claude_hook',), 'scripts': ('claude_plugin',)}

TOOL_FIND_WEIGHT = {'name': 5.0, 'summary': 3.0, 'where': 3.0, 'text': 1.0, 'search': 8.0}

# the layout floors inside paths in the prose (the same cut as `_where_text` for the path field)
TOOL_FIND_FLOOR = re.compile(r'(?<![\w.-])(?:clacoto-tools/clacoto_tools|src/clacoto|tools/[a-z0-9_]+|plugins/[^/]+/(?:harness|hooks|scripts)|hooks|scripts|harness|plugin)/')

# The ceiling of the rarity multiplier (see `_idf`): a rare word is a mark, a common one
# is background; above the ceiling the contribution stops growing, so a single typo in
# the inventory cannot outweigh a name.
TOOL_FIND_RARE = 1.5


@_roots_scoped
def tool_find(query: str, limit: int = TOOL_FIND_LIMIT, root=None,
              roots=None, tests: bool = False) -> list[dict]:
    """Find a tool by intent told in words.

    Search: find a tool by intent in words, search the layer by what I want to do, which tool does this task

    Args:
        query: what needs to be done — "take a phone screenshot", "log in to the panel".
            A Cyrillic query is scored on both its own words and their English translations
            through `tool_find_ru_en.txt`, so a Russian or an English catalog answers alike.
        limit: how many candidates to return.
        root: the clacoto root; empty — the one where this file lives.
        roots: extra project roots (directories whose subdirectories are namespaces);
            also read from `TOOL_FIND_ROOTS`, the parameter complements them, it does
            not replace them. With neither — auto-search: `.clacoto/` (or `src/` for
            un-migrated projects) of the git toplevel above cwd, if it holds directories
            like `dashboard_/`.
        tests: whether to keep functions from test files (`*_test.py`, `test_*.py`) and
            names starting with `test_*` in the output; by default no — their weight is
            passed instead to the functions of the module they check.

    Returns:
        list[dict]: inventory records (see `tool_catalog`) with added `score`,
        `coverage`, `weight` = `score × coverage` — the ordering key — and `confidence`,
        its percent of a perfect hit that the CLI prints by default (`--verbose` adds the
        raw weight). Empty — nothing was found. With several roots a record gets `root`
        (the root label) and functions of a foreign root get `run` (a run line); with a
        single shared layer there are no such records — the output is exactly as without
        this feature.

    ⚠ `coverage` matters more than `score` and is counted **by quality**, not by the number
    of words: an exact match or the same wordform after stripping the ending gives 1.0, a
    shared start — `TOOL_FIND_PREFIX`, a piece in the middle of a word — only
    `TOOL_FIND_FRAGMENT`. A synonym word from the table counts toward coverage with the
    multiplier `TOOL_FIND_SYNONYM` — the weak-coverage warning stays honest even with the
    refinement. So a query that matched by a single fragment honestly falls below
    `TOOL_FIND_WEAK`, and the CLI prints a map instead of invented output. The confident verdict
    additionally needs the top's confidence percent at or above `search.found_min_percent`
    (default 80.0, the one setting the hook, journal, statistics and outcome memory read); below
    it the weak band (default 50.0–80.0, `search.weak_min_percent`) offers the numbered choices
    to the agent, and below the weak floor the answer is `not found`.

    ⚠ The match is lexical with a refinement: endings are stripped, words of a group from
    `tool_find_synonyms.txt` are called to help when exact kinship did not come out. A
    synonym that is not in the table ("log in" and "signed-in client") will be met by the
    map only.

    ⚠ The contribution of a match is weighted by the rarity of the query word in the
    inventory (`_idf`): a common word is background, a rare one is a mark; the multiplier
    is one for everyone who matched this word.

    ⚠ Scoring is shared across all roots: at equal weight a project-root finding goes above
    a shared-layer finding — in roots order (project roots first, the layer last). A record
    of a project root has the `project` mark and gets a small score bonus (`TOOL_FIND_PROJECT`)
    in both the flat ranking and the step-chain walk (`tool_find_steps`): the project's own
    tool is the most specific answer — otherwise the connectedness of a neighbouring step, or
    a long shared-layer docstring, would take the find away from a project tool.
    """
    bases, skipped = _roots(roots, root)
    _warn_roots(skipped)

    # The result cache (search memory M3): a hit reuses the ranking, verdict included; a miss ranks
    # fresh and stores. A probe/bench and the off switch bypass it (read AND write), and no project
    # `.clacoto/` means no cache — the answer is exactly the lexical ranking either way.
    #
    # Search memory M4: the trusted learned records join this corpus as virtual entries — the SAME
    # scorer, the SAME verdict rules, no second similarity engine (design §1 P1). The merged ranking
    # (tools + memory rows) rides in a ContextVar for the memory read side; the RETURNED list is the
    # tools alone, so every caller — the chain walk, the journal, the hook — sees exactly what
    # it saw before memory existed. M5: the same store read yields the Avoid penalty for this intent
    # (`tool_find_memory_corpus`), a small bounded demotion of the tool a learned Avoid names.
    from clacoto.tool_.tool_find_memory import (tool_find_memory_cache_lookup, tool_find_memory_cache_store,
                                                tool_find_memory_corpus, tool_find_memory_rank)
    cached = tool_find_memory_cache_lookup(query, bases, limit, tests)
    if cached is not None:
        tool_find_memory_rank(cached)
        return [record for record in cached if record.get('kind') != 'memory']
    extra, penalties = tool_find_memory_corpus(query, bases)
    merged = _tool_find_rank(query, bases, limit, tests, extra=extra, penalties=penalties)
    tool_find_memory_rank(merged)
    found = [record for record in merged if record.get('kind') != 'memory']
    verdict, _weight = tool_find_confidence(found, words=len(tool_find_query_groups(query)))
    tool_find_memory_cache_store(query, bases, limit, tests, merged, verdict)
    return found


@_roots_scoped
def tool_find_score(query: str, records, limit: int = 0, root=None,
                    roots=None, tests: bool = False) -> list[dict]:
    """Score the caller's records by the **same** lexical scorer that ranks the root inventories.

    Search: score records with the shared lexical scorer, rank a record list like tool_find

    The scorer is one; only its corpus is wider here: beside the inventories of `roots`
    the vocabulary and the rarity counts see `records` too, so their weights land on the
    same scale as the ranked output of `tool_find` over the same roots — one number, one
    ranking, no second ranker next to the shared one. The caller marks its records itself
    (`project`, `local`); the scorer keeps the marks and adds `score`, `coverage`, `weight`
    exactly as `tool_find` does.

    Args:
        query: what needs to be done, in plain words — the same query the inventories are
            ranked by: the records must be comparable with them, not with themselves.
        records: the records to score; fields — the same inventory shape (`name`,
            `summary`, `where`, `search`).
        limit: how many ranked records to return; 0 — everything, the caller's records
            among them wherever their weight puts them.
        root: the clacoto root; empty — the one where this file lives.
        roots: extra roots, as in `tool_find`.
        tests: whether to keep test files in the corpus, as in `tool_find`.

    Returns:
        list[dict]: the ranked inventory records with the scored `records` merged in by
        weight — never force-placed: a record that weighs less ranks lower.
    """
    bases, skipped = _roots(roots, root)
    _warn_roots(skipped)
    rows = [record for record in (records or []) if isinstance(record, dict)]
    return _tool_find_rank(query, bases,
                           limit or sum(len(base['records']) for base in bases) + len(rows),
                           tests, extra=rows)


def tool_find_weak(found: list[dict], words: int = 0) -> bool:
    """Whether the output is not a confident answer — the one verdict, not a second threshold.

    Search: is the search output weak, below the found confidence floor, call the find result weak

    This is `tool_find_score_confidence` with the top-hit confidence floor from the settings
    (`search.found_min_percent`, default 80.0): anything but `confident` — a weak band `?`, a
    miss (no findings, or below the weak floor) — is `True`. Findings with no normalized
    confidence stay `weak` (never a confident ✓ without a number).
    """
    verdict, _weight = tool_find_confidence(found, words=words)
    return verdict != 'confident'


def tool_find_semantic_needed(found: list[dict], forced: bool = False) -> bool:
    """Call the semantic top-up for this output: the lexis answered weakly or it was asked for.

    Search: should the semantic top up run, lexicon answered weakly or asked, is semantic search needed

    Laziness saves two seconds: the index and the ONNX encoder come up per process, and
    calling them on a confident lexical answer means paying for an add-on that adds nothing.
    The top-up is needed when the lexis answered thinly: fewer findings than the card fills
    (`TOOL_FIND_SEMANTIC_HITS`), or the answer is weak (`tool_find_weak`). The `--sem` flag
    (like `--all`) calls the top-up always — the human asked for the full output.
    """
    return bool(forced) or len(found) < TOOL_FIND_SEMANTIC_HITS or tool_find_weak(found)


@_roots_scoped
def tool_find_map(root=None, roots=None, warn: bool = True) -> dict:
    """The library map — where to go when word search did not help.

    Search: library map when word search did not help, where to go after a weak find, the namespace map of the layer

    Args:
        root: the clacoto root; empty — the one where this file lives.
        roots: extra project roots; also read from `TOOL_FIND_ROOTS`.
        warn: whether to print the line about skipped roots (muted when the warning was
            already shown by a preceding call of the same run).

    Returns:
        dict: `roots` — a list of `{tag, namespaces}` per found root, where
        `namespaces` is `(namespace, how many functions, how many from the CLI)` in
        decreasing size; `namespaces` — the same for the first root (compatibility);
        `topics` — a list of `(topic, what it is about)` from the docs index.
    """
    bases, skipped = _roots(roots, root)
    if warn:
        _warn_roots(skipped)

    charts = [{'tag': base['tag'], 'namespaces': _namespaces(base['records'])}
              for base in bases]
    topics = [(r['name'], r['summary']) for base in bases for r in base['records']
              if r['kind'] == 'topic']

    return {'roots': charts,
            'namespaces': charts[0]['namespaces'] if charts else [],
            'topics': topics}


def tool_find_main(argv: list[str] | None = None) -> None:
    """CLI: `cct find "intent"` in a project (or `python3 -m tool_.tool_find` in a
    layer checkout) `[--limit N] [--root DIR] [--map] [--tests] [--flat] [--all] [--sem] [--probe]
    [--note]`.

    A multi-step query ("…, then …", "…; …") is answered as a chain of steps, like
    `tool_find_steps`: each step is searched by its own query, the words of neighbouring
    steps do not drown it. `--flat` gives one ranked list, as before chains. The flat list
    shows a short card — the top `TOOL_FIND_CARD_TOP` findings by line plus a counter of
    the rest; `--all` — the old full list. After the output of each step (and of the flat
    output) a "by meaning:" block is appended — up to three embedding findings the words
    did not show, and in project search — up to three of its own and two layer ones
    (`tool_find_semantic_block`; disabled by `TOOL_FIND_SEMANTIC=0`). The block is called
    lazily (`tool_find_semantic_needed`): on confident lexis — one line "by meaning —
    `--sem`" instead of the block, and `--sem` (like `--all`) always calls the top-up.
    No external reranker is called: a weak or ambiguous result lists its top choices and
    the agent chooses in its turn (`tool_find_choices`). Every shown search is
    written to the journal `~/.cache/claude_recipe_show/recipes.jsonl`
    (`tool_/tool_find_journal.py`) — the hook `claude_hook_recipe_show` reads new entries
    from there and shows them to the human; the write is silent on failure and under
    `TOOL_USAGE_OFF=1`.

    Search: cct find CLI, search tools by intent from the command line, the find entry point.
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='Find a tool by intent told in words: the shared Clacoto layer '
                    'and the project tool roots.')
    ap.add_argument('query', nargs='*', help='what to do, in ordinary words')
    ap.add_argument('--limit', type=int, default=TOOL_FIND_LIMIT,
                    help='how many candidates to show (in the flat list)')
    ap.add_argument('--root', action='append', default=[], metavar='DIR',
                    help='a project directory whose subdirectories are namespaces '
                         '(`.clacoto`); repeatable; more roots are read from TOOL_FIND_ROOTS')
    ap.add_argument('--map', action='store_true',
                    help='do not search, but show the namespace map per root and the topics')
    ap.add_argument('--tests', action='store_true',
                    help='keep functions from `*_test.py` and `test_*` in the output; '
                         'by default they are not there, and the weight of their finding '
                         'goes to the functions of the module')
    ap.add_argument('--flat', action='store_true',
                    help='answer one ranked list, do not cut the query into steps')
    ap.add_argument('--all', action='store_true',
                    help='show the full list of findings, not the short card '
                         'of the top ones (by default — the card)')
    ap.add_argument('--json', action='store_true',
                    help='print the machine answer: query, verdict, confidence and candidates as JSON')
    ap.add_argument('--verbose', action='store_true',
                    help='show the raw weight beside the confidence percent of each candidate')
    ap.add_argument('--sem', action='store_true',
                    help='call the semantic top-up even when the lexis answered '
                         'confidently (by default the top-up is called only on weak output)')
    ap.add_argument('--docs', action='store_true',
                    help='search the documentation pages instead of tools: `--docs [guide|rule|tool|reference] "question"`')
    ap.add_argument('--probe', action='store_true',
                    help='a verification probe, not a person\'s search: the journal marks it '
                         'synthetic at the source (`origin: probe`); `CLACOTO_USAGE_PROBE=1` '
                         'in the environment does the same')
    ap.add_argument('--note', action='store_true',
                    help='confirm/correct the outcome draft of a query: '
                         '`--note "<query>" "<Field>: ..."` (a bare text is Outcome:, "skip" dismisses); '
                         'writes the trusted search-memory record (docs/guide/search_memory.md)')
    from clacoto.tool_.tool_find_steps import (tool_find_steps_cli_prepare,
                                             tool_find_steps_cli_items,
                                             tool_find_steps_agent)
    raw = list(argv) if argv is not None else sys.argv[1:]
    ns = ap.parse_intermixed_args(tool_find_steps_cli_prepare(raw))

    if ns.note:
        # The confirmation route: no search — the query names the intent, the rest is the note.
        from clacoto.tool_.outcome.outcome_draft import outcome_draft_note
        query = ns.query[0] if ns.query else ''
        ok, text = outcome_draft_note(query, '\n'.join(ns.query[1:]))
        print(text)
        sys.exit(0 if ok else 1)

    from clacoto.tool_.tool_find_memory import tool_find_memory_forget_gone_scope
    forget_gone = not bool(ns.root)
    if ns.probe:
        # The verification probe: every journal write of the run is marked synthetic at the
        # source — the query checks a tool, it is not a person's intent (no text guessing).
        from clacoto.tool_.tool_usage import tool_usage_scope_probe
        with tool_usage_scope_probe(), tool_find_memory_forget_gone_scope(forget_gone):
            _tool_find_search(ns)
        return
    with tool_find_memory_forget_gone_scope(forget_gone):
        _tool_find_search(ns)


def tool_find_text(found: list[dict], verbose: bool = False) -> str:
    """The output as one ranked list — the same text the CLI prints it with.

    Search: find output as one ranked list, the text the find cli prints, render search results as text

    Args:
        found: findings of `tool_find()`; an empty list — an empty string.

    Returns:
        str: a block without a leading empty line: the match, the run line when needed,
        and the inventory. Text, not printing, because the project search
        (`tool_find_project`) puts its own findings on top of the delegated output and
        hands the whole output over — it repeats the printing half of the shared layer
        rather than rewriting it.

    ⚠ Functions and topics are deliberately in one list: a split breaks the order, and a
    topic that covered the query 95% ends up below functions with 33%.
    """
    lines = []

    for item in found:
        lines.append(f"  {_head(item)}{tool_find_verdict_tail(item, verbose=verbose)}")
        if item.get('run'):
            lines.append(f"      run: {item['run']}")
        if item['summary']:
            lines.append(f"      {item['summary']}")
        if item.get('documentation'):
            from clacoto.tool_.tool_catalog import tool_catalog_doc_line
            doc_line = tool_catalog_doc_line(item['documentation'])
            if doc_line:
                lines.append(f'      {doc_line}')
        if item.get('deprecated'):
            removal = f", removal {item['remove_after']}" if item.get('remove_after') else ''
            lines.append(f"      deprecated alias — use {item['deprecated']}{removal}")
            clacoto_alias_warn(item['name'], item['deprecated'])

    return '\n'.join(lines)


def tool_find_card(found: list[dict], top: int = TOOL_FIND_CARD_TOP,
                   verbose: bool = False) -> str:
    """A short card of the output: the top `top` findings by line, the rest — one line.

    Search: short card of the find output, top findings by line rest one line, compact search result card

    A full list of twelve blocks is read by a human (and an agent along with them) as an
    inventory, not as an answer: the top three findings are set apart from the rest by
    the weight of the orders, and the bottom ones only smear the eye. The card keeps the
    top — one line per finding, where the reason calls the first docstring line — and an
    honest counter of the rest: "N more — `--all`". Whoever wants the full list calls
    `--all`.

    Args:
        found: findings of `tool_find()`.
        top: how many findings to show as lines; the rest — as a counter.

    Returns:
        str: the card as a block without a leading empty line.
    """
    lines = []

    for item in found[:top]:
        line = f"  {_head(item)}{tool_find_verdict_tail(item, verbose=verbose)}"
        if item.get('run'):                      # a foreign root without a run line — not a hint
            line += f"  ({item['run']})"
        line += f" — {item['summary']}" if item['summary'] else ''
        if item.get('documentation'):
            from clacoto.tool_.tool_catalog import tool_catalog_doc_line
            doc_line = tool_catalog_doc_line(item['documentation'])
            if doc_line:
                line += f'  {doc_line}'
        if item.get('deprecated'):
            line += f"  [deprecated -> {item['deprecated']}]"
            clacoto_alias_warn(item['name'], item['deprecated'])
        lines.append(line)

    rest = len(found) - len(lines)
    if rest > 0:
        lines.append(f'  {rest} more — `--all`')

    return '\n'.join(lines)


def tool_find_map_text(chart: dict) -> str:
    """The map as the same text the CLI prints: namespace per root and the topics.

    Search: library map as printable text, namespace per root and topics, render the layer map
    """
    parts = chart.get('roots') or [{'tag': '', 'namespaces': chart.get('namespaces', [])}]
    multi = len(parts) > 1

    lines = []

    for part in parts:
        title = '📦 NAMESPACE (functions / of them the CLI runs)'
        lines.append(f'{title} — [{part["tag"]}]' if multi else title)
        for space, total, cli in part['namespaces']:
            lines.append(f'  {space:<22} {total:>3} / {cli}')
        if multi:
            lines.append('')

    if not multi:
        lines.append('')  # an empty line before the topics — once the prefix '\n' carried it

    lines.append('📄 TOPICS')
    for name, about in chart['topics']:
        lines.append(f'  {name:<22} {about[:96]}')

    return '\n'.join(lines)


def tool_find_synonym_lines() -> list:
    """The synonym table as it is read: the shipped file plus the learned cache, in that order.

    Search: synonym table as read shipped plus learned, the synonym rows of the search, read the synonym cache

    Missing files are simply not there — an empty machine reads as an empty refinement.
    """
    lines = []
    for where in (TOOL_FIND_SYNONYMS_FILE, TOOL_FIND_SYNONYMS_CACHE):
        try:
            lines += Path(where).read_text(encoding='utf-8').splitlines()
        except OSError:
            continue

    return lines


def tool_find_shared_concepts(query_a: str, query_b: str) -> int:
    """How many word-concepts two phrasings share — the same groups, the same stems, no new law.

    Search: shared concepts of two queries, paraphrase reaches a record, overlap of two wordings

    Two wordings of one intent ("send the callback again" and its Russian paraphrase) share every
    concept; unrelated queries share none. The count is the overlap of the *groups* (so a Cyrillic
    word and its English translation count once), which is exactly what coverage counts — no new
    similarity notion, just the scorer's own groups read off two queries. The memory read side uses
    it to name the stored query a "learned (similar: …)" block was reached by; the bench uses it to
    assert a paraphrase still hits a learned record.
    """
    groups_b = tool_find_query_groups(query_b)
    hits = 0
    for group in tool_find_query_groups(query_a):
        for other in groups_b:
            if any(_kinship(want, word) >= 1.0 for want in group for word in other):
                hits += 1
                break
    return hits


def tool_find_cyrillic_lines(paths) -> list[str]:
    """Cyrillic in docstrings, comments, strings and identifiers of the given `.py` files — for the guard.

    Returns one line per hit `path:line: text` (stripped, truncated to 120 characters).
    An identifier counts too: a Cyrillic name smells no less than a Cyrillic comment,
    and case does not matter — the regex covers the whole Cyrillic block, uppercase included.
    Non-`.py` files are skipped; a file that cannot be read or tokenized is skipped
    silently — an unreadable file carries no prose to judge.

    Search: find Cyrillic in code, the Cyrillic guard lines, Cyrillic in docstrings comments identifiers.
    """
    import tokenize

    hits: list[str] = []
    for path in paths:
        path = Path(path)
        if path.suffix != '.py':
            continue
        try:
            with open(path, 'rb') as handle:
                tokens = list(tokenize.tokenize(handle.readline))
        except (OSError, tokenize.TokenError, SyntaxError, ValueError):
            continue

        seen: set[int] = set()
        for token in tokens:
            if token.type not in (tokenize.STRING, tokenize.COMMENT, tokenize.NAME):
                continue
            if token.start[0] in seen or not TOOL_FIND_CYRILLIC.search(token.string):
                continue
            seen.add(token.start[0])
            text = token.string.strip().replace('\n', ' ')[:120]
            hits.append(f'{path}:{token.start[0]}: {text}')

    return hits


# The prepared corpus (vocabulary, kinship indexes, record copies) is a pure
# function of the record contents, the root marks and the ranking code — so it
# is built once per that content, not once per query. In-process it rides the
# dict below (at most a few corpora); on disk it is a pickle beside the
# catalog cache, keyed by the same content fingerprint, so the first query
# of a fresh process does not re-tokenise the whole inventory either.
# A changed record changes the fingerprint and the copy is refused — the
# same law as the catalog's file stamps, one level up.
TOOL_FIND_PREPARED_MAX = 4          # corpora kept in the process
TOOL_FIND_PREPARED_DISK_MAX = 16    # prepared pickles kept beside the catalog cache
_PREPARED_CACHE: dict[str, dict] = {}
_PREPARED_CODE_VERSION = ''


def _prepared_code_version() -> str:
    """A hash of the search's own files: an edit of any of them retires every stored corpus."""
    global _PREPARED_CODE_VERSION
    if not _PREPARED_CODE_VERSION:
        digest = hashlib.sha256()
        for path in sorted(one for one in Path(__file__).parent.glob('tool_find*.py')
                           if not one.name.endswith('_test.py')):
            try:
                digest.update(path.read_bytes())
            except OSError:
                digest.update(str(path).encode())
        _PREPARED_CODE_VERSION = digest.hexdigest()
    return _PREPARED_CODE_VERSION


def _prepared_bases_key(bases: list) -> str:
    """The digest of the bases part of a corpus fingerprint: retired names, roots, records.

    Every field counts: the corpus keeps whole records on disk, and the answer prints them. The
    fields are not sorted — a scan writes them in one order, and another order only builds the
    corpus once more.
    """
    digest = hashlib.sha256()
    digest.update(repr([sorted(one.items()) for one in _tool_find_deprecated_index()]).encode())
    for base in bases or ():
        digest.update(repr((str(base.get('base', '')), bool(base.get('default')),
                            base.get('tag', ''), repr(base.get('layer')),
                            _bin_runner(base['base']) if base.get('base') else '')).encode())
        digest.update(b'\x1e')
        for record in base.get('records') or ():
            digest.update(repr(record).encode())
            digest.update(b'\x1f')
    return digest.hexdigest()


def _prepared_key(bases: list, tests: bool, extra=()) -> str:
    """The fingerprint of all a corpus is made of: roots, run lines, records, retired names, code."""
    digest = hashlib.sha256()
    digest.update(_prepared_code_version().encode())
    digest.update(b'tests=1' if tests else b'tests=0')
    digest.update(_prepared_bases_key(bases).encode())
    digest.update(b'extra')
    for record in extra or ():
        digest.update(repr(sorted(record.items())).encode())
        digest.update(b'\x1f')
    return digest.hexdigest()


def _prepared_disk_path(key: str) -> Path | None:
    """The prepared pickle beside the catalog cache; None — no disk copy this run.

    `TOOL_CATALOG_CACHE` as a file path puts it next to that file, as a
    directory it puts it in that directory; under pytest without an explicit
    path there is no home write (the same rule as the catalog cache).
    """
    raw = os.environ.get('TOOL_CATALOG_CACHE')
    if raw is not None:
        raw = raw.strip()
        if raw in ('', '0'):
            return None
        if raw:
            return Path(raw).parent / f'tool_find_prepared.{key[:16]}.pickle'
    directory = str(os.environ.get('TOOL_CATALOG_CACHE_DIR') or '').strip()
    if directory:
        return Path(directory) / f'tool_find_prepared.{key[:16]}.pickle'
    if 'PYTEST_CURRENT_TEST' in os.environ:
        return None
    return Path.home() / '.cache' / 'clacoto' / f'tool_find_prepared.{key[:16]}.pickle'


def _prepared_disk_load(path: Path, key: str) -> dict | None:
    """The stored corpus, or None when the file is absent, broken or for another fingerprint."""
    try:
        with open(path, 'rb') as handle:
            data = pickle.load(handle)
    except (OSError, ValueError, EOFError, AttributeError, ImportError, IndexError,
            pickle.UnpicklingError, MemoryError, TypeError):
        return None
    if not isinstance(data, dict) or data.get('key') != key or not isinstance(data.get('prepared'), dict):
        return None
    return data['prepared']


def _prepared_disk_store(path: Path, key: str, prepared: dict) -> None:
    """Write the corpus atomically, beside the catalog cache; a failure is swallowed."""
    tmp = path.with_name(f'{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'wb') as handle:
            pickle.dump({'key': key, 'prepared': prepared}, handle)
        os.replace(tmp, path)
    except (OSError, TypeError, pickle.PicklingError):
        try:
            os.unlink(tmp)
        except OSError:
            pass
    try:
        slots = sorted((f.stat().st_mtime_ns, f) for f in path.parent.iterdir()
                       if f.is_file() and f.name.startswith('tool_find_prepared.')
                       and f.name.endswith('.pickle'))
    except OSError:
        return
    for _, stale in slots[:-TOOL_FIND_PREPARED_DISK_MAX]:
        try:
            stale.unlink()
        except OSError:
            pass


def _tool_find_prepare_cached(bases: list, tests: bool, extra=()) -> dict:
    """The corpus for these roots, built once per content: in-process, then on disk, then fresh."""
    key = _prepared_key(bases, tests, extra)
    cached = _PREPARED_CACHE.get(key)
    if cached is not None:
        return cached
    path = _prepared_disk_path(key)
    if path is not None:
        prepared = _prepared_disk_load(path, key)
        if prepared is not None:
            _PREPARED_CACHE[key] = prepared
            while len(_PREPARED_CACHE) > TOOL_FIND_PREPARED_MAX:
                _PREPARED_CACHE.pop(next(iter(_PREPARED_CACHE)))
            return prepared
    prepared = _tool_find_prepare(bases, tests, extra)
    _PREPARED_CACHE[key] = prepared
    while len(_PREPARED_CACHE) > TOOL_FIND_PREPARED_MAX:
        _PREPARED_CACHE.pop(next(iter(_PREPARED_CACHE)))
    if path is not None:
        _prepared_disk_store(path, key, prepared)
    return prepared


def _tool_find_prepare(bases: list, tests: bool, extra=()) -> dict:
    """Build the shared corpus once for several queries over the same roots."""
    records: list[dict] = []
    rank_of: list[int] = []
    # The run line belongs to the printed hit, not to the corpus: building it for every
    # inventory record resolved a module name (and, in a wheel, re-attempted the absent
    # `clacoto_tools.path` import) and climbed the root's parents per record — tens of thousands
    # of times per search. The runner is a property of the root's place: resolve it once
    # per root here; the line itself is built after ranking, for the returned records only.
    # The layer's run line is shown also for the shared root when a project entry sits
    # nearby: in the submodule layout the find can be run, and an honest command beats the
    # agent's guesses about `python -m`.
    run_of: list[tuple] = []
    for base in bases:
        show = not base['default'] or len(bases) > 1
        runner = _bin_runner(base['base']) if show else ''
        run_of.append((base['base'], runner, show and (not base['default'] or bool(runner))))
    for rank, base in enumerate(bases):
        for record in base['records']:
            if tool_find_is_self(record['where']):
                continue
            record = dict(record)  # the root inventory is cached — the edits go only into a copy
            record['project'] = not base['default']  # the mark of its own root: the chain walk gives such finds a bonus
            if not base['default'] or len(bases) > 1:
                record['root'] = base['tag']
            if base.get('layer'):  # shared-layer rows say which distribution carries them
                record['layer'] = base['layer']
            records.append(record)
            rank_of.append(rank)

    for record in extra:
        # the caller's candidates go into the same corpus: the vocabulary, the rarity counts
        # and the ranking are shared — their weight is the same scale, not a local index's own
        records.append(dict(record))
        rank_of.append(len(bases))  # at an equal weight a root function goes first: a module row is a pointer, not an instrument

    vocab: dict[str, dict[int, float]] = {}

    for index, record in enumerate(records):
        if not tests and _is_test(record):
            # test files are not words: moving tests into a root (or out of it) must not
            # move the word frequencies — and the weights — in every inventory, like the path floors
            continue
        for field, weight in TOOL_FIND_WEIGHT.items():
            if field == 'where' and record.get('docs_page'):
                continue                            # the page path is not a word of the prose
            text = str(record.get(field, ''))
            if field == 'where':
                text = _where_text(text)
            elif field != 'name':
                # in the prose the path floors are not words: `tools/<topic>/pkg/` reads as
                # `pkg/`, otherwise a layout move shifts the word frequencies in every inventory
                text = TOOL_FIND_FLOOR.sub('', text)
            for token in set(_tokens(text)):
                owners = vocab.setdefault(token, {})
                if owners.get(index, 0.0) < weight:
                    owners[index] = weight

    stems = {token: _stem(token) for token in vocab}
    prefix_index: dict[str, list[str]] = {}
    stem_index: dict[str, list[str]] = {}
    gram_index: dict[str, list[str]] = {}
    for token, stem in stems.items():
        if stem:
            stem_index.setdefault(stem, []).append(token)
        if len(token) >= TOOL_FIND_MIN_STEM:
            prefix_index.setdefault(token[:TOOL_FIND_MIN_STEM], []).append(token)
            for offset in range(len(token) - TOOL_FIND_MIN_STEM + 1):
                gram_index.setdefault(token[offset:offset + TOOL_FIND_MIN_STEM], []).append(token)
        if len(stem) >= TOOL_FIND_MIN_STEM:
            prefix_index.setdefault(stem[:TOOL_FIND_MIN_STEM], []).append(token)
            for offset in range(len(stem) - TOOL_FIND_MIN_STEM + 1):
                gram_index.setdefault(stem[offset:offset + TOOL_FIND_MIN_STEM], []).append(token)
    total = len(records) if tests else sum(1 for one in records if not _is_test(one))
    dep_funcs, dep_mods = _tool_find_deprecated_index()
    tie = [TOOL_FIND_FLOOR.sub('', record['where']) for record in records]
    return {'records': records, 'rank_of': rank_of, 'run_of': run_of, 'vocab': vocab,
            'stems': stems, 'prefix_index': prefix_index, 'stem_index': stem_index,
            'gram_index': gram_index, 'total': total, 'tie': tie,
            'dep_funcs': dep_funcs, 'dep_mods': dep_mods}


def _tool_find_rank(query: str, bases: list, limit: int, tests: bool, extra=(), penalties=None,
                    prepared=None) -> list[dict]:
    """The shared scorer: the inventories of `bases` plus the caller's `extra`, one corpus, one ranking.

    `penalties` (search memory M5) — the Avoid map `{tool key form: multiplier}` for this query's
    intent: a learned Avoid demotes the tool it names by a small bounded factor. Empty/None — no
    penalty, the ranking is exactly the lexical one. The factor only lowers the weight, never zeroes
    it, so the tool stays in the corpus (demoted, not hidden). `prepared` — a corpus from
    `_tool_find_prepare` reused by several queries.
    """
    wanted = _tokens(query + ' ' + tool_find_translate_ru(query)) or _tokens(query)
    if not wanted:
        return []
    groups = tool_find_query_groups(query) or [tuple([w]) for w in wanted]
    if prepared is None:
        prepared = _tool_find_prepare_cached(bases, tests, extra)
    records = prepared['records']
    rank_of = prepared['rank_of']
    run_of = prepared['run_of']
    vocab = prepared['vocab']
    stems = prepared['stems']
    prefix_index = prepared['prefix_index']
    stem_index = prepared['stem_index']
    gram_index = prepared['gram_index']
    total = prepared['total']
    tie = prepared['tie']
    dep_funcs = prepared['dep_funcs']
    dep_mods = prepared['dep_mods']

    score: dict[int, float] = {}
    covered: dict[int, dict] = {}
    rarities: list[float] = []

    def candidates(word: str) -> set[str]:
        found = set()
        if word in vocab:
            found.add(word)
        stem = _stem(word)
        if stem:
            found.update(stem_index.get(stem, ()))
        if len(word) >= TOOL_FIND_MIN_STEM:
            found.update(prefix_index.get(word[:TOOL_FIND_MIN_STEM], ()))
            for offset in range(len(word) - TOOL_FIND_MIN_STEM + 1):
                found.update(gram_index.get(word[offset:offset + TOOL_FIND_MIN_STEM], ()))
        if len(stem) >= TOOL_FIND_MIN_STEM:
            found.update(prefix_index.get(stem[:TOOL_FIND_MIN_STEM], ()))
            for offset in range(len(stem) - TOOL_FIND_MIN_STEM + 1):
                found.update(gram_index.get(stem[offset:offset + TOOL_FIND_MIN_STEM], ()))
        return found

    for group in groups:
        group_best: dict[int, float] = {}
        for want in group:
            variants = _expand(want)
            # The rarity is counted once per query word — over the total frequency of all its
            # matches (forms and synonyms). The multiplier is the same for everyone who matched
            # this word: it decides how much the word itself weighs in the query, not which of
            # its forms landed somewhere; otherwise the pair "publish/publication", meeting in
            # two neighbouring descriptions, drops the right answer below an exact match.
            tokens = candidates(want)
            for word in variants:
                tokens.update(candidates(word))
            hits: list[tuple[dict[int, float], float]] = []
            df_sum = 0
            for token in sorted(tokens):     # a set's order differs per process and shifts the float sums
                owners = vocab.get(token)
                if not owners:
                    continue
                kin = _kinship(want, token, stems[token])
                if not kin:
                    for word in variants:
                        kin = _kinship(word, token, stems[token]) * TOOL_FIND_SYNONYM
                        if kin:
                            break
                if not kin:
                    continue
                df_sum += len(owners)
                hits.append((owners, kin))
            rarity = _idf(df_sum, total)
            rarities.append(rarity)
            for owners, kin in hits:
                for index, weight in owners.items():
                    score[index] = score.get(index, 0.0) + weight * rarity * kin
                    if kin > group_best.get(index, 0.0):
                        group_best[index] = kin
        for index, kin in group_best.items():
            best = covered.setdefault(index, {})
            if best.get(group, 0.0) < kin:
                best[group] = kin

    if not tests:
        _drop_tests(records, score, covered)

    unique = len(groups)
    coverage = {i: sum(best.values()) / unique for i, best in covered.items()}

    # The weight is multiplied by the coverage, not added to it. Otherwise one word that
    # landed in the function name (weight 5) outweighs three words that landed in the topic
    # description — and the best answer sinks down, which is what happened on "one-off database query".
    # the third key — the path without floors: at equal weights the order is by words,
    # not by "who lives on which floor" (otherwise a package move reshuffles the tail of the output)
    deprecated = {i: _tool_find_deprecated(records[i], dep_funcs, dep_mods) for i in score}
    avoid = _tool_find_avoid_boost(records, score, penalties) if penalties else {}
    boost = {i: (TOOL_FIND_PROJECT if records[i].get('project') else 1.0)
             * (TOOL_FIND_DEPRECATED if deprecated[i][0] else 1.0)
             * avoid.get(i, 1.0) for i in score}
    perfect_base = tool_find_perfect_weight(rarities, max(TOOL_FIND_WEIGHT.values()))
    # The last keys, the line and the name, leave no two records equal: one query has one answer.
    ranked = sorted(score, key=lambda i: (-round(score[i] * coverage[i] * boost[i], 9), rank_of[i], tie[i],
                                          records[i].get('line') or 0, records[i].get('name') or ''))

    # The tool limit trims tools, not the learned rows (search memory M4): a memory entry that
    # ranked below the cut still has a voice — the read side shows it as a candidate row or
    # reaches the record by another wording. A weak match cut here would be invisible memory.
    ranked = ranked[:limit] + [i for i in ranked[limit:] if records[i].get('kind') == 'memory']

    out = []
    for index in ranked:
        record = dict(records[index])
        rank = rank_of[index]
        if rank < len(bases) and record['kind'] == 'func':
            # the run line of a returned hit only — the corpus above stays without it
            base_path, runner, eligible = run_of[rank]
            if eligible:
                record['run'] = _run(base_path, record['where'], runner=runner,
                                  package=record.get('package', ''))
        record['score'] = round(score[index], 2)
        record['coverage'] = round(coverage[index], 2)
        # `weight` is the very ordering key; the same number is printed that the sort is by:
        # "67% third after 64%" reads by the agent as a broken output. `confidence` is that
        # weight as a percent of the perfect hit for this query — the hook and the floors use it.
        weight = score[index] * coverage[index] * boost[index]
        record['weight'] = round(weight, 2)
        record['perfect_weight'] = round(perfect_base * boost[index], 2)
        record['confidence'] = tool_find_percent(weight, perfect_base * boost[index])
        new_name, remove_after = deprecated[index]
        if new_name:
            record['deprecated'] = new_name
            record['remove_after'] = remove_after
        out.append(record)

    return out


def _tool_find_avoid_boost(records, score, penalties) -> dict:
    """The M5 Avoid multiplier per ranked record: demote the tool a learned Avoid names, never hide it.

    Search: avoid penalty boost per record, demote the wrongly offered tool, bounded ranking multiplier

    A record whose journal key (module address, function name or module stem) the penalty map names
    gets the map's factor; every other record keeps 1.0. Learned rows are not tools the Avoid demotes.
    The factor is bounded below 1 and above 0 (`TOOL_FIND_AVOID_PENALTY`): the weight drops, the record
    stays in the corpus and can still be found — the penalty demotes, it never removes.
    """
    from clacoto.tool_.tool_usage import tool_usage_key, tool_usage_name_key
    out = {}
    for i in score:
        record = records[i]
        if record.get('kind') == 'memory':
            continue
        module = tool_usage_name_key(tool_usage_key(record))
        stem = module.rsplit('.', 1)[-1]
        mult = penalties.get(module) or penalties.get(str(record.get('name') or '')) or penalties.get(stem)
        if mult:
            out[i] = mult
    return out


@_roots_scoped
def _tool_find_search(ns) -> None:
    """The search body of `tool_find_main`, the flag namespace already parsed — the probe
    scope, when the run is one, is set by `tool_find_main` around this call."""
    if getattr(ns, 'docs', False):
        from clacoto.docs_.docs_page import DOCS_PAGE_FOLDERS
        from clacoto.tool_.tool_find_docs import tool_find_docs_main
        parts = list(ns.query)
        folder = ''
        if parts and parts[0] in DOCS_PAGE_FOLDERS:
            folder = parts.pop(0)
        query = ' '.join(parts).strip()
        if not query:
            print('usage: cct find --docs [guide|rule|tool|reference] "<question>"',
                  file=sys.stderr)
            raise SystemExit(2)
        tool_find_docs_main(query, folder=folder, limit=ns.limit, verbose=ns.verbose,
                            as_json=ns.json)
        return
    if ns.map or not ns.query:
        print(tool_find_map_text(tool_find_map(roots=ns.root)))
        return

    from clacoto.tool_.tool_find_steps import (tool_find_steps_agent,
                                               tool_find_steps_cli_explicit,
                                               tool_find_steps_cli_items)
    items = tool_find_steps_cli_items(ns.query)
    explicit = tool_find_steps_cli_explicit(items)
    query = (' '.join(tool_find_steps_agent(one)[1] for one in items) if explicit
             else ' '.join(ns.query))
    bases = _roots(ns.root)[0]
    if ns.json:
        found = tool_find(query, limit=ns.limit, roots=ns.root, tests=ns.tests)
        verdict, _confidence = tool_find_confidence(
            found, words=len(tool_find_query_groups(query)))
        print(tool_find_verdict_json(query, found, verdict))
        return
    print(_roots_line(bases))  # what is really searched — the blindness is seen at once
    if TOOL_FIND_CYRILLIC.search(query):
        # Cyrillic is allowed as input — but the hint teaches to ask in English
        print(f'translated query: {tool_find_translate_ru(query)}; '
              'for best results ask in English')

    if not ns.flat:
        chain = _steps_answer(query, ns.root, ns.tests, sem=ns.all or ns.sem,
                              items=items if explicit else None)
        if chain is not None:
            print()
            print(chain)
            _print_docs_hint(query)
            return

    # The learned memory — FIRST, above the recipes and the ranking (search memory M3): a trusted
    # record for this intent prints its Outcome block marked "✓ learned"; a draft only — one grey
    # "last time (unconfirmed)" line. The ranking below is still computed fresh; nothing auto-runs.
    from clacoto.tool_.tool_find_memory import (tool_find_memory_cache_status, tool_find_memory_lines,
                                               tool_find_memory_read, tool_find_memory_rows)
    found = tool_find(query, limit=ns.limit, roots=ns.root, tests=ns.tests)
    cache_flag = tool_find_memory_cache_status()
    verdict, confidence = tool_find_confidence(found, words=len(tool_find_query_groups(query)))
    memory = tool_find_memory_read(query, bases)
    memory_lines = tool_find_memory_lines(memory, found, verdict, bases)
    if memory_lines:
        print()
        print('\n'.join(memory_lines))
    # The learned rows of the OTHER records (search memory M4): the ranking below is printed as
    # the merged list — a learned `learned: <Outcome>` row sits among the tools by its weight, never
    # above a tool the verdict calls confident. Everything else — the journal, the semantic top-up,
    # the weak check — still speaks about the real tools alone.
    shown = tool_find_memory_rows(memory, found, verdict)

    _log(query, found, verdict, confidence)

    print()
    print(tool_find_verdict_head(query, found, verdict))
    for line in tool_find_verdict_choices(query, found, verdict):
        print(line)

    if shown:
        print()
        # A card instead of a list: the top three finds are separated from the rest by the
        # weight of the orders, the lower ones are noise. `--all` (or `--limit` under three) — the old list.
        print(tool_find_text(shown, verbose=ns.verbose) if ns.all
              else tool_find_card(shown, top=min(ns.limit, TOOL_FIND_CARD_TOP),
                                  verbose=ns.verbose))

    # The recipes — AFTER the tools: a saved chain is an addition to the ranked answer,
    # never the first thing that hides it. The top find goes into the search journal as a
    # "saved recipe" — computed once per query.
    from clacoto.tool_.recipe.tool_recipe_block import tool_recipe_block_show
    block, saved = tool_recipe_block_show(query, roots=ns.root)
    if block:
        print()
        print(block)

    # The semantic top-up — after the lexical output, not re-ranking it: the "by meaning:"
    # block appends the embedding finds that the query words did not show. It is printed even
    # for an empty list — then the step chain did not work, but the meaning of the query found something.
    #
    # It is called lazily: the encoder and the index cost the process ~2 s, and with a confident
    # lexis there is nothing to pay them for — instead of a block, one line pointing at the flag
    # (`--sem`, like `--all`, calls the top-up always).
    sem_hits = []
    if tool_find_semantic_needed(found, forced=ns.all or ns.sem):
        sem_hits = tool_find_semantic_hits(query, shown=[hit.get('name', '') for hit in found],
                                           roots=ns.root)
        block = tool_find_semantic_block_text(sem_hits)
        if block:
            print()
            print(block)
    else:
        hint = tool_find_semantic_hint()
        if hint:
            print(hint)

    weak = verdict != 'confident'
    tool_find_journal_flat(query, found, saved_recipe=saved, weak=weak,
                           cache=cache_flag, memory=memory['memory'])

    if weak:
        print()
        print(tool_find_map_text(tool_find_map(roots=ns.root, warn=False)))
    _print_docs_hint(query)


def _print_docs_hint(query: str, project_base=None) -> None:
    """Print the closing docs line when pages answer the query strongly; never break the search."""
    from clacoto.tool_.tool_find_docs import tool_find_docs_hint
    hint = tool_find_docs_hint(query, project_base=project_base)
    if hint:
        print()
        print(hint)



def _offered_choices(query: str, found: list[dict], verdict: str = '') -> list:
    """Up to three tools the human hint showed for a search, in the order shown, each once.

    The show journal carries the same `shown` plan; writing the compact `[tool, percent]` pairs on
    the usage find row lets the decisions report answer "what was offered and did it run" without
    joining two journals. A row without confidence carries `None` in the second place. A search that
    found nothing offers nothing: its nearest tools are `_closest_choices`.
    """
    try:
        from clacoto.tool_.tool_find_choices import tool_find_choices_limits, tool_find_choices_plan
        margin, count = tool_find_choices_limits()
        plan = tool_find_choices_plan(str(query or ''), found, verdict=verdict or None,
                                      k=count, margin=margin)
    except Exception:                                  # noqa: BLE001 — a log field must never stall a search
        return []
    return _choice_pairs(plan.get('shown') or [])


def _closest_choices(found: list[dict], verdict: str = '') -> list:
    """The nearest tools of a search that found nothing, as `[tool, percent]`; [] for any other verdict.

    They were not offered to the agent, so they have a field of their own beside `offered`.
    """
    if verdict != 'none':
        return []
    from clacoto.tool_.tool_find_choices import tool_find_choices_plan
    rows = [row for row in found or [] if isinstance(row, dict)]
    try:
        return _choice_pairs(tool_find_choices_plan('', rows, verdict='weak', k=len(rows) or 1)['choices'])
    except Exception:                                  # noqa: BLE001 — a log field must never stall a search
        return []


def _choice_pairs(choices: list) -> list:
    """Up to three choices as `[tool, percent]`, each tool once, in the order given."""
    out, seen = [], set()
    for one in choices:
        tool = str(one.get('tool') or one.get('name') or '')
        if not tool or tool in seen:
            continue
        seen.add(tool)
        try:
            percent = round(float(one.get('confidence')), 1)
        except (TypeError, ValueError):
            percent = None
        out.append([tool, percent])
        if len(out) >= 3:
            break
    return out

def _log(query: str, found: list[dict], verdict: str = '', confidence=None,
         chain: dict | None = None, step: dict | None = None) -> None:
    """A direct search — into the `tool_usage` statistics journal (project `tool_find`); the write never raises."""
    from clacoto.tool_.tool_usage import TOOL_USAGE_HITS, tool_usage_key, tool_usage_log
    keys = list(dict.fromkeys(k for k in (tool_usage_key(f) for f in found) if k))[:TOOL_USAGE_HITS]
    best = max((f.get('coverage', 0.0) for f in found), default=0.0)
    top = float((found[0] if found else {}).get('weight') or 0.0)
    if verdict not in ('confident', 'weak', 'none') or confidence is None:
        computed_verdict, computed_confidence = tool_find_confidence(
            found, words=len(tool_find_query_groups(query)))
        if verdict not in ('confident', 'weak', 'none'):
            verdict = computed_verdict
        if confidence is None:
            confidence = computed_confidence
    try:
        confidence = None if confidence is None else round(float(confidence), 1)
    except (TypeError, ValueError):
        confidence = None
    extra = {}
    if chain:
        extra = {'chain_id': str(chain.get('chain_id') or ''),
                 'step_index': int((step or {}).get('index') or 0),
                 'step': str((step or {}).get('text') or query),
                 'split_by': str(chain.get('split_by') or '')}
    tool_usage_log('find', 'tool_find', query=query, hits=keys, n=len(found),
                   best=round(best, 2), weak=verdict != 'confident', verdict=verdict,
                   confidence=confidence, top_weight=round(top, 2), repo=Path.cwd().name,
                   offered=_offered_choices(query, found, verdict),
                   closest=_closest_choices(found, verdict), **extra)


def _steps_answer(query: str, roots, tests: bool, sem: bool = False, items=None) -> str | None:
    """A chain output for a multi-step query; None if the step is one — then the flat list.

    The same law as the project entry (`tool_find_project`) — so that an agent calling
    just `tool_find` does not get a bag of words where one step drowns another. The
    journal — one event per step: the chain was not searched as one query, and one entry
    would look like an unsuccessful search. The chain is also written to the shows journal
    (`tool_find_journal_chain`) as one query: the hook shows the human the whole chain at
    once, nobody read it step by step. `sem` — an explicit call of the semantic top-up on
    every step (`--sem`, like `--all`).

    ⚠ Import inside the function: `tool_find_steps` imports `tool_find` at the top level,
    a counter import at the top level would be a cycle.
    """
    from clacoto.tool_.tool_find_steps import (tool_find_steps, tool_find_steps_from_items,
                                             tool_find_steps_split, tool_find_steps_text)

    def search(text: str, limit: int) -> list[dict]:
        return tool_find(text, limit=limit, roots=roots, tests=tests)

    if items is not None:
        result = tool_find_steps_from_items(items, roots=roots, search=search)
        if not result.get('steps'):
            return None
    else:
        if len(tool_find_steps_split(query, search=search)) < 2:
            return None
        result = tool_find_steps(query, roots=roots, search=search)
    for step in result['steps']:
        if step.get('agent'):
            continue
        verdict, confidence = tool_find_confidence(
            step['found'], words=len(tool_find_query_groups(step['text'])))
        _log(step['text'], step['found'], verdict, confidence, chain=result, step=step)
    answer = tool_find_steps_text(result, roots=roots, sem=sem) + '\n\n' + (
        'One ranked list — `--flat`; there the words of neighbouring steps '
        'mix the ranking.')
    tool_find_journal_chain(query, result)  # the printing enriched `result` with the recipe
    return answer


def _head(item: dict) -> str:
    """The finding header in one word: kind, path, `[CLI]`, root and ⚠ dependencies."""
    if item['kind'] == 'memory':
        # a learned row (search memory M4): the line says WHAT was learned, not where it lives —
        # the record is advice from the project's memory, never a file to open or a tool to run
        return f"learned: {(item.get('memory') or {}).get('outcome') or ''}"
    if item['kind'] == 'func':
        head = f"🔧 {item['where']}:{item['name']}"
        head += tool_catalog_cli_mark(item)
        if item.get('missing'):
            # the module calls a library this environment lacks: the code is there,
            # it works after `pip install` — honest to say it at once, not in a traceback
            head += f"  ⚠ missing {', '.join(item['missing'])}"
    else:
        head = f"📄 {item['where']}"

    return head + f"  [{item['root']}]" if 'root' in item else head


def _roots_line(bases: list[dict]) -> str:
    """The output header: which roots really went through the search, in ranking order.

    Once per run the line names the universal tools too — the installed `clacoto-tools`
    version, or `clacoto-tools: not installed` — so the reader sees what really answered
    without opening the status report.
    """
    line = 'Search roots: ' + ', '.join(f"[{base['tag']}]" for base in bases)
    for base in bases:
        layer = base.get('layer') or {}
        if layer and layer.get('kind') != 'clacoto':
            text = _layer_text(layer)
            if text and text not in line:
                return line + ' — ' + text
            return line
    return line


def _run(base: Path, where: str, runner: str = '', package: str = '') -> str:
    """How to launch the found module: `<bin> <module>` or `python3 -m <ns>.<module>`.

    `runner` is the project entry (the first word of the search class's `entry()`); without
    it we look ourselves: there is a project above the root — `cct` from the plugin, there is
    not — `python3 -m`.
    """
    from clacoto.tool_.tool_catalog import tool_catalog_module_name
    module = tool_catalog_module_name(where, package) if where.endswith('.py') else where
    runner = runner or _bin_runner(base)
    return f'{runner} {module}' if runner else f'python3 -m {module}'


@lru_cache(maxsize=64)
def _bin_runner(base: Path) -> str:
    """What to call the project tools with: `cct` from the plugin — if going up from the tool
    root meets a project (a `.clacoto/` folder of the layout or the old entry as the mark
    of the transition). Outside a project — an empty string: the caller stays on `python3 -m`.

    The entry inside the project is retired: `cct` puts the plugin on PATH and finds the
    project from this spot itself, so the run line is the same in all projects and does not
    depend on whether the tools lie in `tools/`, in the old folders, or the layer is inside
    the project itself.

    The answer is a property of the root's place, not of the record: the ranking resolves it
    once per root (`run_of`), and the call itself is memoized per given root (like `_ROOTS_SCAN`,
    the tree does not change within one run) — the `Path.resolve` climb is not repeated per call.
    Without the memo a wheel install — whose root `site-packages/clacoto` has no `.git` above it —
    climbed the whole venv path to the filesystem root on every record, hundreds of thousands of
    times per search.
    """
    return _bin_runner_cached(Path(base).resolve())


@lru_cache(maxsize=64)
def _bin_runner_cached(base: Path) -> str:
    """The climb itself, once per resolved root: project markers up the parents, `.git` stops it."""
    for d in [base] + list(base.parents):
        if (d / CLACOTO_DIR).is_dir() or _bin_executable(d / CLACOTO_ENTRY) \
                or _bin_executable(d / CLACOTO_LEGACY_ENTRY) \
                or _bin_executable(d / PROJECT_LEGACY_ENTRY):
            return project_entry_shown()
        if (d / '.git').exists() or d.parent == d:
            return ''                                    # the layer repository: we are not a project
    return ''


def _bin_executable(path: Path) -> bool:
    """The file exists and it is runnable (the `x` bit or a shebang) — a candidate for the run line."""
    try:
        return path.is_file() and (os.access(path, os.X_OK) or path.open('rb').read(2) == b'#!')
    except OSError:
        return False


def _namespaces(records: list[dict]) -> list[tuple]:
    """The namespaces of the inventory: `(name, functions, of them with a CLI)` in decreasing size."""
    counts: dict[str, list] = {}
    for record in records:
        if record['kind'] != 'func' or _is_test(record):
            continue
        where = str(record.get('where') or '')
        space = tool_catalog_namespace(where)  # the package, not the floor
        # A namespace is a directory of tools: a bare root file, a test module or a
        # file sitting directly on a layout floor is not one, and only adds map noise.
        if '/' not in where or not space or space.endswith('.py'):
            continue
        parent = where.rsplit('/', 1)[0].rsplit('/', 1)[-1]
        if space == parent and space in ('hooks', 'scripts', 'harness', 'plugin', 'tools', 'src'):
            continue
        row = counts.setdefault(space, [0, 0])
        row[0] += 1
        row[1] += 1 if record['cli'] else 0

    return sorted(((space, row[0], row[1]) for space, row in counts.items()),
                  key=lambda item: (-item[1], item[0]))


def _warn_roots(skipped: list[str]) -> None:
    """One line about the skipped roots: a missing root is not a launch error."""
    if skipped:
        print(f'⚠ Roots skipped (missing or empty): {", ".join(skipped)}', file=sys.stderr)


def _where_text(where: str) -> str:
    """Search the path by package and file, the archive floors are not words.

    `src/clacoto/`, the monorepo member floor `clacoto-tools/clacoto_tools/`, the former
    `tools/<topic>/`, the `hooks/` and `scripts/` floors (plus the
    old `harness/`, `plugin/`) and the plugin floor are service floors of the layout: the words
    `tools`, `web`, `harness` are in every second path, they blur the word frequency (`_idf`) —
    a rare query word that caught this common one by substring loses weight.
    We cut the floors, the path keeps its old shape: `<package>/<file>`.
    """
    parts = str(where).split('/')
    if parts[:2] == ['src', 'clacoto'] and len(parts) > 2:
        parts = parts[2:]                           # src/clacoto/<package>/<file> → package and file
        if parts[0] == 'hook_' and len(parts) > 2:
            parts = parts[1:]                       # the hooks beside their registration: `hook_/claude_hook/…`
    elif parts[:2] == ['clacoto-tools', 'clacoto_tools'] and len(parts) > 2:
        parts = parts[2:]              # the monorepo member floor: same shape as src/clacoto folds
    elif parts and parts[0] == 'tools' and len(parts) > 2:
        parts = parts[2:]                           # tools/<topic>/<package>/<file> → package and file
    elif parts and parts[0] == 'plugins' and parts[2:3] == ['harness'] and len(parts) > 3:
        parts = parts[3:]                    # plugins/<plugin>/harness/<package>/… → package and file
    elif parts and parts[0] == 'plugins' and len(parts) > 4 and parts[2] in ('hooks', 'scripts'):
        parts = parts[3:]              # plugins/<plugin>/<floor>/… → package and file
    elif parts and parts[0] in ('hooks', 'scripts') and tuple(parts[1:2]) == _WHERE_FLOORS.get(parts[0]):
        parts = parts[1:]                  # the floor of the new layout, folded behind its package
    elif parts and parts[0] in ('harness', 'plugin') and len(parts) > 1:
        parts = parts[1:]                 # harness/<package>/… → without the floor; the old `plugin/` — for the old paths
    return '/'.join(parts)


@lru_cache(maxsize=None)
def _synonym_groups() -> tuple[tuple[str, ...], ...]:
    """Synonym groups of `tool_find_synonym_lines()`; no files — an empty refinement.

    Each line is a group of words via `;`; the words are broken down by the same `_tokens`,
    so spaces and case in the table do not matter. Empty lines and lines with `#` are
    skipped.
    """
    groups = []
    for line in tool_find_synonym_lines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        words = []
        for member in line.split(';'):
            words += [w for w in _tokens(member) if w not in words]
        if len(words) > 1:
            groups.append(tuple(words))

    return tuple(groups)


def _expand(word: str, groups=None) -> tuple[str, ...]:
    """Other words of the group of the given word: its own form, a translation, a subject nickname.

    A word belongs to a group if it equals it or equals it after stripping the ending —
    so "зависшую" drags "отвечает" along, and `chrome` drags `browser`. The cache is
    keyed by the groups tuple itself: a swapped synonym table (`tool_find_grow` measures
    a proposal through a temporary copy) gives a new tuple and the old entries do not
    answer for it.
    """
    return _expand_cached(word, _synonym_groups() if groups is None else groups)


@lru_cache(maxsize=4096)
def _expand_cached(word: str, groups) -> tuple[str, ...]:
    """The `_expand` lookup itself, once per word and per synonym table."""
    stem = _stem(word)
    out = []
    for group in groups:
        if any(other == word or _stem(other) == stem for other in group):
            out += [other for other in group
                    if other != word and other not in out and _stem(other) != stem]

    return tuple(out)


def _drop_tests(records: list[dict], score: dict[int, float],
                covered: dict[int, dict]) -> None:
    """Remove tests from the output — without a trace in the weight of the checked module.

    A test answers the question "is it checked", not "what does it do with"; its title
    ("only the hung one closes") describes the check in the same language a human uses to
    describe the task — and climbs into the output ahead of the function itself.

    ⚠ The test's weight is not passed to the module's functions — on purpose. Until
    2026-12-06 the module got half the weight of its best test; the chain measurement (§6.1)
    showed that this only spoils things: the check words ("the order of the snapshot is the
    order on the page", "capture" in a test name, "ssh" in the `mysql_remote` test) lifted
    the wrong module, and with the mixed-in correct ones there were 8 of 19, without it
    9 of 19. The module is found by the words of its docstring; if it is not found — the
    docstring is edited, not the tests.
    """
    for index in [i for i in score if _is_test(records[i])]:
        del score[index]
        covered.pop(index, None)


def _tool_find_deprecated_index() -> tuple:
    """The deprecated-alias lookup for one query: function olds and module-address olds, each → (new, remove_after).

    Built once per query from the registry (the rows are derived live), so the per-record mark
    is a dict lookup, not a registry rebuild. Only function and module kinds annotate a finding:
    an env or layout alias is not a catalog record.
    """
    funcs: dict = {}
    mods: dict = {}
    for row in clacoto_alias_rows():
        if row.kind == 'function':
            funcs[row.old] = (row.new, row.remove_after)
        elif row.kind == 'module':
            mods[row.old] = (row.new, row.remove_after)
    return funcs, mods


def _tool_find_deprecated(record: dict, funcs: dict, mods: dict) -> tuple:
    """(new name, remove_after) when the record is a registered deprecated alias, else ('', '').

    A function record answers by its name; a module shim answers by its dotted address
    (`ai_/ai_thread.py` → `ai_.ai_thread`).
    """
    hit = funcs.get(record.get('name', ''))
    if hit:
        return hit
    where = record.get('where', '')
    if where.endswith('.py'):
        return mods.get(where[:-3].replace('/', '.'), ('', ''))
    return ('', '')


def _idf(df: int, total: int) -> float:
    """The rarity of a query word: 1 at df ≈ √N, a rare one — up to `TOOL_FIND_RARE`,
    a parasite word that is in almost every inventory — close to zero.

    `df` is the total frequency of the word: how many inventory records mentioned it in any
    of their forms or a synonym. The multiplier is laid on all matches of one query word at
    once: it measures the rarity of the word, not the luck of the form. Without this "picture"
    from fifty inventories and "grid" from three counted the same: on "pdf with one picture,
    pages as a grid" the verbose neighbour gathered weight with a common word and overtook a
    rare hit on the most correct answer.
    """
    if total <= 3:
        return 1.0
    return min(TOOL_FIND_RARE, math.log(1 + total / (1 + df)) / math.log(1 + total ** 0.5))


@lru_cache(maxsize=16384)
def _kinship(want: str, token: str, stem_token: str = '') -> float:
    """The kinship of two words: the same wordform, one start, or only a shared piece.

    Telling the last two apart is a must. A shared start is almost always the same word in
    another form ("picture" and "picture-DAT"). A piece in the middle is often a meaningless
    coincidence: "login" sits inside "relogin" on purpose, but inside "cataloging" already by
    chance, and such a finding should carry a low price.

    The comparison runs twice: on the words as they stand, and on the endings stripped.
    Equal roots — the same word in another case or person, price 1.0; the start and the piece
    are measured both ways — "close" and "closes" meet through the common root "clos".
    """
    if want == token:
        return 1.0

    stem_want = _stem(want)
    if stem_want and stem_want == (stem_token or _stem(token)):
        return 1.0

    best = 0.0
    for left, right in ((want, token), (stem_want, stem_token or _stem(token))):
        if len(left) < TOOL_FIND_MIN_STEM or len(right) < TOOL_FIND_MIN_STEM:
            continue

        limit = min(len(left), len(right))
        same = 0
        while same < limit and left[same] == right[same]:
            same += 1

        if same >= TOOL_FIND_MIN_STEM:
            best = max(best, TOOL_FIND_PREFIX)
        elif left in right or right in left:
            best = max(best, TOOL_FIND_FRAGMENT)

    return best


if __name__ == '__main__':
    tool_find_main()
