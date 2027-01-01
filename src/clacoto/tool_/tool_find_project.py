"""
Project tool search by words: the shared `tool_find` plus what only the project sees.

Owner decision of 2026-12-02: every project may have its own word search
(`cct find "<what is needed>"`); it must include the shared `tool_find`, not replace it with a
local ranker, and all such searches inherit **one** abstract base class, which lives here.

Why the base. Before it every project assembled the mechanics itself: the first kept its own
index over **module** docstrings and called the shared layer via `subprocess`
(`python3 -m tool_.tool_find`), and a second project would have added a third variant of the same
glue. Shared here: the delegation to `tool_find()` **in-process** — not via a subprocess, the
ranking stays one tool; the "Search roots:" header with the project roots; scoring the local
findings with the shared scorer and merging them into the ranked list by weight; falling back to
local ranking when the shared layer does not answer; the map and the argument parsing. Two words
depend on the heir — where its tools lie and how a person calls them.

Why the output has two halves. The shared layer ranks by **function** docstrings, while the intent
of a project module lives in the **module** docstring (the first line, the same one `cct list`
shows). `tool_find` does not look there, and a search bounded by the shared layer alone loses the
module the person is asking about. So the local findings join the ranking — scored by the same
lexical scorer over the same corpus (`tool_find_score`), printed with the same weight as every
other row, ordered by that weight — never force-prepended: an unscored row above a weighted
answer says "the project knows better" without the number to back it. A row about a module is a
pointer, not a second voice: where the module already stands in the list by its functions, the
pointer's weight rides onto the module's own best row; where none of its tools reaches the list,
the pointer is silent (`_lift`) — a row named after a file address instead of an instrument
buries the tool the person came for. See `local()`.

A multi-step query ("…, then …") the base answers with a chain, like `tool_find_steps`: the same
law for all entries. Local findings take part in the steps on equal terms with the shared ones:
`_halves` scores them before the chain sees the step, so a step line reads one ranked list. A step
that picked a shared-layer function the project imports is moved by the base to its wrapper — the
tool the project actually uses — with the `wraps:` mark (`_wrapped`). The flat list stays with the
`--flat` flag.

⚠⚠ The class is written ahead of the second heir: `docs/rule/code_structure.md` §3 calls for an
abstraction at the third repeat, and here it is the **base of a planned family** — every project
with its own tools will have its own word search inheriting this class, and this is the owner
decision of 2026-12-02. The first heir is the search class of the author's project
(`.clacoto/clacoto_/clacoto_find.py`), the rest follow. For the same reason `code_overengineering`
shows `single_impl` on the class: in this repository the base has only a test fake so far, and it
does not see the live heirs in other repositories. Deferring the base until the second one arrives
means leaving every project at its own half of the glue.

Details and a wiring example — `docs/tool/tool_find.md` §4.

Search: project tool search by words, cct find in a project, search own and layer tools.
Documentation: tool_find
"""
import os
import sys

from abc import ABC, abstractmethod
from pathlib import Path

# The file is also run by path (`python3 clacoto/tool_/tool_find_project.py`). Then the file's
# directory lies first in the paths, and `import tool_` finds a neighbouring module instead of the package.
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

# ⚠ The private `_roots`/`_roots_line` are taken deliberately: the "Search roots:" header must
# be the same text the shared layer CLI prints, not a second variant of it (the rules live there
# too: a root with zero records does not get into the header). Printing is taken from the public
# `tool_find_text`/`tool_find_map_text` — there is no second format implementation here.
from clacoto.project.project import clacoto_env_value
from clacoto.project.project_files import project_files_index
from clacoto.tool_.tool_find import (TOOL_FIND_CARD_TOP, TOOL_FIND_CYRILLIC, TOOL_FIND_ENTRY,
                             TOOL_FIND_LIMIT, _roots, _roots_line, _run, tool_find,
                             tool_find_card, tool_find_map, tool_find_map_text, tool_find_query_groups,
                             tool_find_score, tool_find_semantic_needed, tool_find_text, tool_find_weak)
from clacoto.tool_.tool_catalog import TOOL_CATALOG_FLOOR
from clacoto.tool_.tool_find_roots import _roots_scoped
from clacoto.tool_.tool_find_affinity import tool_find_wraps

# The chain is taken from `tool_find_steps` as it is: the step cut, the wording vote and
# the step format are its; there is no second implementation here. The base's task is to put
# its own search into `search` (so local-module findings take part in the steps) and to give
# its own findings the fields the chain reads — by the shared scorer (`_halves`), not a patch.
from clacoto.tool_.tool_find_steps import (tool_find_steps, tool_find_steps_agent,
                                            tool_find_steps_cli_explicit, tool_find_steps_cli_items, tool_find_steps_cli_prepare,
                                            tool_find_steps_from_items, tool_find_steps_split,
                                            tool_find_steps_text)
from clacoto.tool_.recipe.tool_recipe_block import tool_recipe_block_show

# The semantic top-up ("by meaning:") is a shared addition to the chain and flat-list output;
# its roots are its own and the shared layer (`_roots_all`), a vendored copy of the layer is not
# indexed as a separate root (the rule lives inside `tool_find_semantic`).
from clacoto.tool_.tool_find_journal import tool_find_journal_chain, tool_find_journal_flat
from clacoto.tool_.tool_find_semantic import (tool_find_semantic_block_text, tool_find_semantic_hint,
                                      tool_find_semantic_hits)
from clacoto.tool_.tool_find_verdict import (tool_find_verdict_choices, tool_find_verdict_head,
                                             tool_find_verdict_json)

# The depth of the step's extra probe for the wrapper (`_wrapped`): in a short list a wrapper
# with an average docstring does not surface, and the link "the project calls through it" is not a word.
TOOL_FIND_PROJECT_WRAP_PROBE = 15

# The local scorer's knobs (`tool_find_project_local_find`). They lived in `project.project_tools`
# until the core floors were cut (`project` < `tool_`, docs/rule/ecosystem.md §1.1): the scorer ranks
# the project inventory with the shared layer's query groups, so it stands on this floor, and the
# project package keeps the old names answering through a lazy door.
# A word in a module name weighs more than a word in the summary; shorter than three
# letters is noise, not a word. The "Search:" phrase weighs above the title — it is the
# author's intent in words — but that phrase alone is not enough: a hit turns strong
# from two matching words or a matching title on top.
TOOL_FIND_PROJECT_WEIGHT = {'name': 3.0, 'summary': 1.0, 'search': 1.5}
TOOL_FIND_PROJECT_MIN = 3
TOOL_FIND_PROJECT_STEM = 5       # shared prefix length from which words count as kin —
                                 # the same as `TOOL_FIND_MIN_STEM` in the layer: three
                                 # letters ("sear") kinship search with searching, four —
                                 # resolve with resolution
TOOL_FIND_PROJECT_CONTAIN = 0.6  # containment kinship only when the shorter word is at least
                                 # this fraction of the longer: an inflected form keeps most of
                                 # the word ("login" in "relogin", 5/7), a mere substring does not
                                 # ("board" in "dashboard", 5/9; "pay" in "payment", 3/7) — the
                                 # latter is a letter match, not a sense match

# Generic action words: a local hit resting on one of these alone carries no signal, so it
# does not join the ranked list at all. Measured, not guessed: word document
# frequency over the 539 module summaries/Search lines of the layer (476) plus a consumer
# project (63). The cut-off is a 1.0% DF share — a word in at least ~1 tool of 100 is common
# background. Above it the generic actions are check 5.2%, run 4.8%, find 4.5%, search 3.7%,
# list 3.2%, query 2.8%, read 2.8%, test 1.9%, new 1.7%, status 1.3%, take 1.3%, state 1.3%,
# open 2.2%, create 1.5%. A DF cut-off alone cannot pick the list: the subjects database
# (4.5%), frame (4.3%), page (10%), code (8.2%), brand (2.8%), prod (2.8%) outrank query/test
# yet must stay content — the live queries (`~/.cache/tool_usage/usage.jsonl`, synthetic/probe
# dropped) show a subject pins one namespace (database→db_/mysql_, brand→brand_,
# processor→provider_) while a generic action spans them or is a mere connector. So the list
# is the generic *action* verbs/nouns, not every high-DF word. The sub-threshold verbs
# (show/get/make/do/view/look/see/peek/verify/validate/verification/capture/shoot/fetch/
# receive/start/launch) are included because the ru->en map uses them as the primary translation
# of the Russian generic verbs that dominate the live journal (the "check/verify" verb 89x,
# the "look/show" verb 43x, "find" 18x, "capture/take" 35x, "read" 28x, plus "make" and "get")
# — a group is judged by its first English form, so those Russian queries check exactly like
# their English twins. The benches confirm no right tool rests on a generic word alone.
# (The measured DF-share cut-off for "common background" behind this list was 1%.)
TOOL_FIND_PROJECT_GENERIC = frozenset((
    'check', 'checks', 'verify', 'validate', 'verification', 'test',
    'show', 'view', 'look', 'see', 'peek',
    'get', 'fetch', 'receive',
    'list', 'run', 'start', 'launch',
    'find', 'search',
    'make', 'do', 'new',
    'status', 'state', 'query', 'read',
    'take', 'capture', 'shoot',
    'create', 'add', 'open',
))


class ToolFindProject(ABC):
    """Tool search of one project: the shared layer + its own roots + its own findings.

    The heir must name one method — `roots()`; optionally it adds `local()` (what the project knows
    that the shared layer does not index), `docs()` and `limit`. The entry name is the same for all
    projects (`cct find`), so there is nothing for `entry()` to override. Ranking, the header, the
    merge, the fallback, the map and the argument parsing live here — the heir must not have them.

    Method names without the module prefix: rule §2.2 of `rule/code.md` keeps top-level names, and
    here the context is already named by the class — `ClacotoFind.roots()` from a foreign module
    reads better than `ClacotoFind.clacoto_find_roots()`.

    Quick wiring — `tool_find_project_main`; the heir needs no own `argparse`.

    ⚠ The shared layer is called in-process, the root listing is cached by `tool_find` for the whole
    run. The local index (`local()`) is read on every call: a slow project index is worth sharing
    via `functools.lru_cache` at home.
    """

    # How many candidates to show — it is also the default for `--limit`.
    limit: int = TOOL_FIND_LIMIT

    # What the last `search()` was: the query and the reason the shared layer was silent (empty —
    # the layer is alive). `show()` prints by the findings list and without this does not know by
    # which query to measure weakness or whether to explain an empty output.
    _ask: tuple = ('', None)

    # The best recipe of the last `show()` — for the shows journal: recipes are searched by `show()`
    # itself and both the printing and the journal take one answer (a second recipe search would
    # is computed once), and `main()` writes the journal after printing.
    # Empty — there were no recipes.
    _saved_recipe: dict | None = None

    # The memory the last `show()` read for the query's intent — 'trusted' | 'similar' | 'draft'
    # | 'none' (search memory M3, M4): `show()` prints the learned block and remembers the flag
    # for the journal.
    _memory: str = 'none'

    @abstractmethod
    def roots(self) -> list:
        """The project tool roots — directories whose subdirectories are namespaces.

        Usually `<repository root>/.clacoto` (for the not-migrated — `src`). The paths go into
        `tool_find` as `--root`: do not put the repository root here, with it the service branches
        get into the listing.
        """

    def entry(self) -> str:
        """How a person calls this search: `cct find` — the entry name is the same in all
        projects. Needed in the hint and in `--map`; only a project left on the old `bin/<name>`
        is worth overriding it."""
        return f'{TOOL_FIND_ENTRY} find'

    def docs(self) -> list:
        """The project documentation directories beyond `roots()`; by default there are none.

        The documentation pages are read from `<directory>/docs/` by the docs search, so keep the
        directory light: the walk looks under it too. Usually this is a repository with its own
        pages that is in neither `.clacoto` nor `clacoto`.
        """
        return []

    def project_base(self):
        """The project root whose `docs/` the docs search reads; by default the attached project."""
        from clacoto_tools.config_.config_root import config_root_project_root
        root = config_root_project_root()
        if (root / 'docs').is_dir():
            return root
        try:
            roots = self.roots()
        except Exception:                       # noqa: BLE001 — a broken heir keeps the default root
            roots = []
        for item in roots:
            base = Path(item).resolve()
            for spot in (base, *base.parents):
                if (spot / 'docs').is_dir() and (
                        (spot / 'pyproject.toml').is_file() or (spot / '.git').exists()):
                    return spot
        return root

    def local(self, query: str, limit: int) -> list[dict]:
        """Findings missing from the shared layer; by default there are none — the search is shared only.

        The place for what `tool_find` does not index: the docstring first line of a module, the
        project module registry. A record must carry `summary` and the module path — `where`
        (relative to the root, like in the `tool_find` listing), an absolute `path` or a dot-name
        `module` (`ci_.acme_ci_which`), — plus `name` (for a module — its file without `.py`);
        `score` of the local ranking is welcome but not required.

        ⚠ The base does not place these findings anywhere: it scores them with the shared lexical
        scorer over the same corpus (`tool_find_score` in `_halves`) and merges them into the
        ranked list **by weight**, so a local row carries the same weight column as every other
        row and keeps the place that weight earned. The local `score` orders the candidate list
        on the way in; it is not the number the person reads.

        ⚠ A finding must rest on a **content** word of the query, not a lone generic action
        (check/query/show/…): the built-in scorer (`tool_find_project_local_find`) drops a hit whose
        only match is a generic verb/noun, so the merged list stays honest — the scorer multiplies
        by coverage, and a generic-word row sinks under the real answers anyway. An heir with its
        own `local()` keeps the same law — a generic-word match alone is not an answer.
        """
        return []

    def shadowed(self) -> list:
        """The shared-layer modules the project replaced with its own; by default there are none.

        Dot-names (`project_.project_db` or the canonical `clacoto.project.project_db`):
        their findings are removed from the output. Needed when
        the shared base exists but the project has its own tool of the same purpose and the shared
        one would not work for it (another key scheme, its own tunnel) — otherwise the search puts
        the shared one above its own, and the agent calls the one that does not work.
        """
        return []

    @_roots_scoped
    def search(self, query: str, limit=None) -> list[dict]:
        """Find with the project tool: the shared layer over its own roots, all by one weight.

        Args:
            query: what to do, in ordinary words.
            limit: how many candidates; empty — the class `limit`.

        Returns:
            list[dict]: the `tool_find()` findings over `clacoto` and the project roots with
            the local findings of `local()` merged in — scored by the same scorer, ordered by
            the same weight, never force-placed (`_merge`). When the shared layer did not
            answer (no `clacoto`, the import fell), only the local ones are returned: the
            search does not break, it tells the person in `stderr` why.
        """
        mine, shared, failed = self._halves(query, self._cap(limit))
        self._ask = (query, failed)
        found = self._merge(mine, shared)
        self._log(query, found)

        if failed is not None:  # printing is the caller's business: `show()` says the same in the output
            print(f'⚠ shared search did not answer ({failed}) — searching only by local index',
                  file=sys.stderr)

        return found

    def chain_probe(self):
        """The step-by-step chain search without the journal: the same `_halves`, the same order law.

        Needed so the chain is searched by the project law beyond `main()` too: `cct tool_.tool_find_steps`
        calls the probes with this search — otherwise a plain shared `tool_find` would rule the
        steps, and the scored local rows would not reach the step, living only in the flat list.
        """
        def probe(text: str, limit: int) -> list[dict]:
            mine, shared, _ = self._halves(text, limit)
            return self._merge(mine, shared)

        return probe

    @_roots_scoped
    def show(self, hits: list[dict], full: bool = True, verbose: bool = False) -> str:
        """The found output as text — in the same format the `tool_find` CLI prints.

        A local finding is now a record like the rest — same fields, the same confidence
        column — so the whole list prints in the one shared format, nothing in a side block;
        only the reason the shared layer was silent is added above it. The query and that
        reason the line takes from the last `search()`: `show()` sees only the list.

        Args:
            hits: what `search()` returned (or part of it — the output is built by the list).
            full: the list as the full shared text; `full=False` — a short card of the top
                ones (`tool_find_card`), as the CLI prints without `--all`.

        Returns:
            str: the header `Search roots: …` (local roots first, the shared layer last), below —
            the reason the shared layer kept silent (when there was one), the hook verdict line
            with the confidence percent and the numbered choices, the ranked list all rows by
            one weight, the relevant live recipes (at most two, `tool_recipe_block_show`) after
            the list, and on a weak query the filtered namespace map. On the way it remembers
            the top recipe in `_saved_recipe`.
        """
        query, failed = self._ask
        bases = _roots(self._roots_all())[0]
        blocks = [_roots_line(bases)]

        # The learned memory — FIRST, above the verdict and the ranking (search memory M3): a trusted
        # record for this intent prints its Outcome block marked "✓ learned"; a draft — one grey line.
        # The ranking below is still computed fresh; the flag is remembered for the shows journal.
        from clacoto.tool_.tool_find import tool_find_confidence, tool_find_query_groups
        from clacoto.tool_.tool_find_memory import (tool_find_memory_lines, tool_find_memory_read,
                                                    tool_find_memory_rows)
        read = tool_find_memory_read(query, bases)
        self._memory = read['memory']
        verdict, _weight = tool_find_confidence(hits, words=len(tool_find_query_groups(query)))
        memory_lines = tool_find_memory_lines(read, hits, verdict, bases)
        if memory_lines:
            blocks.append('\n'.join(memory_lines))
        # The learned rows of the other records (search memory M4) join the printed list by weight,
        # never above a confident real finding; the journal and the weak check keep the real list.
        shown = tool_find_memory_rows(read, hits, verdict)

        if failed is not None:  # the reason must not stay silent: the list looks complete
            blocks.append(f'⚠ shared search did not answer ({failed}) — '
                          + ('below only what the local index sees:' if hits
                             else 'the local index has nothing to search with either'))

        blocks.append(tool_find_verdict_head(query, hits, verdict))
        choices = tool_find_verdict_choices(query, hits, verdict)
        if choices:
            blocks.append('\n'.join(choices))

        if shown:
            blocks.append(tool_find_text(shown, verbose=verbose) if full
                          else tool_find_card(shown, top=min(self.limit, TOOL_FIND_CARD_TOP),
                                              verbose=verbose))

        # Recipes AFTER the tools: a saved chain is an addition to the ranked answer. Roots both
        # local and shared, so the project chain is found before the shared-layer chain at an equal
        # measure. The top finding stays in `_saved_recipe` — the shows journal takes it from there.
        recipe_block, self._saved_recipe = tool_recipe_block_show(query, roots=self._roots_all())
        if recipe_block:
            blocks.append(recipe_block)

        # When the shared layer did not answer, the reason is already named by the line above;
        # the weak map is the same filtered namespace map the shared CLI prints.
        if tool_find_weak(hits, words=len(tool_find_query_groups(query))):
            chart = tool_find_map(roots=self._roots_all(), warn=False)
            blocks.append(tool_find_map_text(chart))

        return '\n\n'.join(blocks)

    @_roots_scoped
    def main(self, argv=None) -> None:
        """CLI: `<entry> "intent" [--limit N] [--map] [--flat] [--all] [--json] [--verbose] [--sem] [--probe] [--note]` — the base parses the words and the flags.

        The project entry point: `cct find` needs only
        `tool_find_project_main(ClacotoFind)`.
        Without words the hint goes to `stderr` with code 2 — so the search does not pretend to be a
        successful list.

        A multi-step query ("…, then …", "…; …") is answered with a chain of steps, like
        `tool_find_steps`: every step is searched by its own query and the words of neighbouring
        steps do not drown it. `--flat` — one ranked list, as it was before chains; the flat list
        shows by a short card, `--all` — in full. After the output of every step (and of the flat
        one) the "by meaning:" block is appended — first up to three findings of the project tree,
        then up to two layer ones the words did not show (`tool_find_semantic_block`; disabled by
        `TOOL_FIND_SEMANTIC=0`). The block is called lazily (`tool_find_semantic_needed`): on a
        confident lexicon — instead of the block one line "by meaning — `--sem`", and `--sem` (like
        `--all`) calls the top-up always. No external reranker is called: a weak or ambiguous
        result lists its top choices and the agent chooses in its turn (`tool_find_choices`).
        Every shown search is written to the
        journal `~/.cache/claude_recipe_show/recipes.jsonl` (`tool_/tool_find_journal.py`) — the hook
        `claude_hook_recipe_show` reads it from there; the record stays silent on a failure and at
        `TOOL_USAGE_OFF=1`.
        """
        import argparse

        ap = argparse.ArgumentParser(
            prog=self.entry(),
            description='Find a project or shared-layer tool by an intent '
                        'told in words.')
        ap.add_argument('query', nargs='*', help='what to do, in ordinary words')
        ap.add_argument('--limit', type=int, default=self.limit,
                        help='how many candidates to show (in the flat list)')
        ap.add_argument('--map', action='store_true',
                        help='do not search, but show the map of namespaces and topics')
        ap.add_argument('--flat', action='store_true',
                        help='answer with one ranked list, without cutting the query into steps')
        ap.add_argument('--all', action='store_true',
                        help='show the whole findings list, not a short card '
                             'of the top ones (default — a card)')
        ap.add_argument('--json', action='store_true',
                        help='print the machine answer: query, verdict, confidence and candidates as JSON')
        ap.add_argument('--verbose', action='store_true',
                        help='show the raw weight beside the confidence percent of each candidate')
        ap.add_argument('--sem', action='store_true',
                        help='call the semantic top-up even when the lexicon answered confidently '
                             '(by default it is called only on a weak output)')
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
        raw = list(argv) if argv is not None else sys.argv[1:]
        ns = ap.parse_intermixed_args(tool_find_steps_cli_prepare(raw))

        if ns.note:
            # The confirmation route: no search — the query names the intent, the rest is the note.
            from clacoto.tool_.outcome.outcome_draft import outcome_draft_note
            query = ns.query[0] if ns.query else ''
            ok, text = outcome_draft_note(query, '\n'.join(ns.query[1:]))
            print(text)
            raise SystemExit(0 if ok else 1)

        if ns.probe:
            # The verification probe: every journal write of the run is marked synthetic at the
            # source — the query checks a tool, it is not a person's intent (no text guessing).
            from clacoto.tool_.tool_usage import tool_usage_scope_probe
            with tool_usage_scope_probe():
                self._search_print(ns)
            return
        self._search_print(ns)

    @_roots_scoped
    def chain(self, query: str) -> dict | None:
        """The full project find chain: split + steps + wrapper swap; None if there is one step.

        The public entry of the exact chain `main()` answers a multi-step query with — the
        bench measures the CLI through it (`tool_find_bench(..., find_steps=FIND.chain)`).

        The same law as the shared layer: `tool_find_steps_split` gives more than one step — the query
        is multi-step, and the answer must be a chain, not a bag of words where the words of one step
        drown another (`tool_find_steps`). One step — None: the output stays a plain ranked list,
        byte for byte as it was.

        The step-by-step search is not `search()` but `_halves` with `_merge`: the chain calls
        the search several times per step (wordings, part checks on a soft cut), and `search()`
        writes a journal entry per call — the chain would record one query ten times. The chain
        journal — one event per step, as `tool_find_steps` does; it is kept by `main()`.

        ⚠ A shared layer that did not answer on any step tells the reason once in `stderr`: a
        chain where all steps are closed by the local index only would look like a successful
        answer without this line.

        ⚠ The order of the step candidates — the same as the flat output, one `_merge` for
        both: by weight, the scored local rows where their weight puts them. A local module
        picked by one common word must not overtake, by its first voice, a layer function that
        has all the query words in its docstring — and it no longer can: the word "first" in
        the merge used to be the bug.
        """
        failed: list[Exception] = []

        def probe(text: str, limit: int) -> list[dict]:
            mine, shared, error = self._halves(text, limit)
            if error is not None:
                failed.append(error)
            return self._merge(mine, shared)

        if len(tool_find_steps_split(query, search=probe)) < 2:
            return None

        result = tool_find_steps(query, roots=self._roots_all(), search=probe)
        if failed:
            print(f'⚠ shared search did not answer ({failed[0]}) — the chain has only local findings',
                  file=sys.stderr)
        return self._wrapped(result, probe)

    @_roots_scoped
    def chain_items(self, items: list) -> dict:
        """The chain of explicit agent steps: no connector cut, agent work kept and not searched.

        The public entry for `cct find "step 1" "step 2" "agent: work"` — the same wrapper swap
        and the same output the connector chain uses, only the step list is the agent's, not a
        heuristic cut. One item keeps the connector path (`chain`).

        Search: project find explicit steps, agent pre split chain with wrapper, cct find step list
        """
        failed: list[Exception] = []

        def probe(text: str, limit: int) -> list[dict]:
            mine, shared, error = self._halves(text, limit)
            if error is not None:
                failed.append(error)
            return self._merge(mine, shared)

        result = tool_find_steps_from_items(items, roots=self._roots_all(), search=probe)
        if failed:
            print(f'⚠ shared search did not answer ({failed[0]}) — the chain has only local findings',
                  file=sys.stderr)
        return self._wrapped(result, probe)

    def _search_print(self, ns) -> None:
        """The search body of `main`, the flag namespace already parsed — the probe scope, when
        the run is one, is set by `main` around this call."""
        if getattr(ns, 'docs', False):
            from clacoto.docs_.docs_page import DOCS_PAGE_FOLDERS
            from clacoto.tool_.tool_find_docs import tool_find_docs_main
            parts = list(ns.query)
            folder = ''
            if parts and parts[0] in DOCS_PAGE_FOLDERS:
                folder = parts.pop(0)
            query = ' '.join(parts).strip()
            if not query:
                print(f'usage: {self.entry()} --docs [guide|rule|tool|reference] "<question>"',
                      file=sys.stderr)
                raise SystemExit(2)
            root = self.project_base()
            label = clacoto_env_value('CLACOTO_NAME') or Path(root).resolve().name
            tool_find_docs_main(query, folder=folder, limit=ns.limit, verbose=ns.verbose,
                                as_json=ns.json, project_base=root, project=label)
            return
        if ns.map:
            print(tool_find_map_text(tool_find_map(roots=self._roots_all())))
            return

        if not ns.query:
            print(f'usage: {self.entry()} "<what is needed>"   '
                  f'(topic map — {self.entry()} --map)', file=sys.stderr)
            raise SystemExit(2)

        items = tool_find_steps_cli_items(ns.query)
        explicit = tool_find_steps_cli_explicit(items)
        query = (' '.join(tool_find_steps_agent(one)[1] for one in items) if explicit
                 else ' '.join(ns.query))

        if ns.json:
            from clacoto.tool_.tool_find import tool_find_confidence
            found = self.search(query, limit=ns.limit)
            verdict, _confidence = tool_find_confidence(
                found, words=len(tool_find_query_groups(query)))
            print(tool_find_verdict_json(query, found, verdict))
            return

        if not ns.flat:
            chain = self.chain_items(items) if explicit else self.chain(query)
            if chain is not None:
                print(self._chain_text(chain, query, sem=ns.all or ns.sem))
                # The journal — one event per step, like `tool_find_steps`: the chain was not
                # searched by one query, and as a whole query it would look like an unsuccessful
                # search in the journal. No double record: the chain probes `_halves` does not write.
                for step in chain['steps']:
                    if not step.get('agent'):
                        self._log(step['text'], step['found'], chain=chain, step=step)
                tool_find_journal_chain(query, chain)  # printing completed the chain with data for the journal
                from clacoto.tool_.tool_find import _print_docs_hint
                _print_docs_hint(query, project_base=self.project_base())
                return

        found = self.search(query, limit=ns.limit)
        print(self.show(found, full=ns.all, verbose=ns.verbose))

        # The semantic top-up — after the flat output, without reordering it: the project local
        # findings and the shared layer are already in the list, the block appends the embedding
        # findings the words did not show (roots — local and shared, `_roots_all`). It is called lazily
        # (`tool_find_semantic_needed`): on a confident lexicon the encoder does not warm up —
        # instead of the block one line referring to the flag (`--sem`, like `--all`).
        if tool_find_semantic_needed(found, forced=ns.all or ns.sem):
            sem_hits = tool_find_semantic_hits(query, shown=[hit.get('name', '') for hit in found],
                                               roots=self._roots_all())
            block = tool_find_semantic_block_text(sem_hits)
            if block:
                print()
                print(block)
        else:
            hint = tool_find_semantic_hint()
            if hint:
                print(hint)

        from clacoto.tool_.tool_find_memory import tool_find_memory_cache_status
        tool_find_journal_flat(query, found, saved_recipe=self._saved_recipe,
                               weak=tool_find_weak(found, words=len(tool_find_query_groups(query))),
                               cache=tool_find_memory_cache_status(), memory=self._memory)
        from clacoto.tool_.tool_find import _print_docs_hint
        _print_docs_hint(query, project_base=self.project_base())

    def _wrapped(self, result: dict, probe) -> dict:
        """The step pick — the project wrapper: the tool the project actually uses.

        If the step pick is a shared-layer function the project module imports (the import scan —
        `tool_find_wraps`, the same walk as the affinity), and that module is near in the findings,
        it rules the step, and the wrapped function goes into the `wraps:` mark. If there is no
        wrapper in the findings — the step is asked deeper: the link "the project calls this layer
        call through its own function" is stronger than the word match, and if a wrapper exists, it
        rules the step, not a foreign address. In the deeper ask there is no wrapper either — we do
        not touch the pick: showing blind an address that the listing says nothing about is more
        honest than a confident hint about the wrong thing.

        The step weakness is computed before the swap and is not fixed here: the swap is a choice of
        the run wording, not of the query coverage.
        """
        wraps = tool_find_wraps(self._roots_all())
        for step in result['steps']:
            found = step['found']
            if not wraps or not found:
                continue
            deep: list | None = None  # the step wording's extra probe — one per step
            for hit in found:
                if hit['kind'] != 'func' or hit.get('project'):  # a topic or a project root's own
                    # The skip is by the **ownership** flag, not by the run line: a layer checkout
                    # with a machine-local `.clacoto/` profile above it also hands its records a
                    # `run` line (a cct entry sits nearby), and a layer record with such a line
                    # is still foreign to the project — its wrapper swap must fire all the same.
                    continue
                where = TOOL_CATALOG_FLOOR.sub('', hit['where'])  # the import knows no floors
                way = wraps.get((where, hit.get('name', ''))) or wraps.get((where, '*'))
                if not way:
                    continue
                alt = next((a for a in found if a['where'] == way and a is not hit), None)
                if alt is None:
                    if deep is None:
                        deep = probe(step['text'], TOOL_FIND_PROJECT_WRAP_PROBE)
                    # the wrapper is both the module's own finding (its `kind` is not `func`) and
                    # the layer record of the same module; among the module's functions first the
                    # one repeating a word of the wrapped name (`rabbit_scan` ← `rabbitmq_fleet_scan`) —
                    # that is how the wrapper names itself; another module neighbour is taken as a last resort
                    cands = [c for c in deep if c.get('where') == way]
                    alt = next((c for c in cands if _name_words(c, hit)), None) or \
                        (cands[0] if cands else None)
                if alt:
                    alt['wraps'] = f"{hit['where']}:{hit['name']}"
                    if alt is not found[0]:
                        step['found'] = [alt] + [x for x in found if x is not alt]
                    break
        return result

    def _chain_text(self, result: dict, query: str = '', sem: bool = False) -> str:
        """The chain output: the same `tool_find_steps_text`, plus the roots line and the `--flat` mention.

        The step format is one, shared with the layer (`tool_find_steps_text`; it also appends under
        the step the "by meaning:" block — lazily, `sem` — an explicit call — and the recipe block
        on top). Here only the roots header as in `show()` and the hint under the chain: without it
        a person who needs the plain list would not know it still exists.
        """
        return '\n\n'.join([
            _roots_line(_roots(self._roots_all())[0]),
            tool_find_steps_text(result, roots=self._roots_all(), query=query, sem=sem),
            f'As one ranked list — `{self.entry()} --flat`; there the words of neighbouring '
            'steps mix the ranking.'])

    def _merge(self, mine: list[dict], shared: list[dict]) -> list[dict]:
        """One ranked list of both halves: by weight, nothing force-placed.

        Both halves carry the weight of the same scorer — `_halves` scored the local rows over
        the same corpus (`tool_find_score`) — so the comparison is by construction, not by
        hope. At an equal weight a root function goes before a module row: a function is the
        instrument, the module row the pointer to it; inside a half the local index's own order
        survives (the sort is stable), which is all the fallback path has left. Force-placing
        a local row above a weighted answer — the word "first" in the old merge — was the bug.
        """
        return sorted([*mine, *shared],
                      key=lambda hit: (-round(float(hit.get('weight') or 0.0), 2),
                                       0 if hit.get('kind') == 'func' else 1))

    def _module_record(self, hit: dict, roots) -> dict:
        """A local finding as a shared-layer record: the fields the shared scorer and printer read.

        `kind` is set (a module — the scan does not look into module docstrings, that is why
        the record is here at all), `where` — the module path, `project` and `local` — the
        marks: the first earns the project bonus inside the scorer, the second is the mark of
        the half the shared scan cannot see (the journal and the dedup read it). A record that
        already carries `kind` (an heir's registry) is taken as it stands, marks added. A
        copy, never an in-place edit: the local index's inventory is cached and shared.
        """
        record = {**hit, 'project': True, 'local': True}
        if 'kind' not in record:
            record['kind'] = 'module'
            record['where'] = _hit_path(hit, roots)
        if 'weight' not in record:
            # every row prints with a weight (`tool_find_text` reads the key straight); on the
            # scored path the shared scorer overwrites this, on the fallback path — with no
            # corpus to score against — the local index's own score stands in as the number.
            record['weight'] = float(hit.get('score') or 0.0)
        raw = hit.get('path') or hit.get('where') or ''
        if raw and str(record.get('where', '')).endswith('.py'):
            # the same run line the flat list prints: the found wrapper must show how to call it
            # (`_run` decides itself, `bin/…` or `python3 -m …`).
            for base in roots:
                if str(base) and Path(base).resolve() in Path(raw).resolve().parents:
                    record['run'] = _run(Path(base), str(record['where']), self._runner())
                    break
        return record

    def _runner(self) -> str:
        """What to call the found module with: the first word of `entry()` — the entry name or path."""
        words = (self.entry() or '').split()
        return words[0] if words else ''

    def _log(self, query: str, hits: list[dict], chain: dict | None = None, step: dict | None = None) -> None:
        """A search record in the statistics journal (`tool_usage`): the query and the top findings-modules.

        The journal project is `CLACOTO_NAME` (written by the `project_tools_main` dispatcher), and
        without it — the entry name: for an old `bin/<name>` the label stayed `<name>`.
        """
        from clacoto.tool_.tool_find import _closest_choices, _offered_choices, tool_find_confidence
        from clacoto.tool_.tool_usage import (TOOL_USAGE_HITS, TOOL_USAGE_PROJECT_ENV,
                                      tool_usage_key, tool_usage_log)
        keys = list(dict.fromkeys(key for key in (tool_usage_key(hit) for hit in hits) if key))[:TOOL_USAGE_HITS]
        # Quality by coverage — now the field of every record, the local rows included. The
        # verdict is the shared one: the confidence floor, coverage and lead, never a second rule.
        best = max((hit.get('coverage', 0.0) for hit in hits), default=0.0)
        top = float((hits[0] if hits else {}).get('weight') or 0.0)
        verdict, _weight = tool_find_confidence(hits, words=len(tool_find_query_groups(query)))
        extra = {}
        if chain:
            extra = {'chain_id': str(chain.get('chain_id') or ''),
                     'step_index': int((step or {}).get('index') or 0),
                     'step': str((step or {}).get('text') or query),
                     'split_by': str(chain.get('split_by') or '')}
        tool_usage_log('find', clacoto_env_value(TOOL_USAGE_PROJECT_ENV)
                       or os.path.basename(self.entry().split()[0]), query=query,
                       hits=keys, n=len(hits), best=round(best, 2),
                       weak=verdict != 'confident', verdict=verdict,
                       top_weight=round(top, 2), offered=_offered_choices(query, hits, verdict),
                       closest=_closest_choices(hits, verdict), **extra)

    def _halves(self, query: str, cap: int) -> tuple[list[dict], list[dict], Exception | None]:
        """The two halves of the output: the project's own (`local()`) and the shared layer's — both scored.

        The local half goes through the shared scorer itself (`tool_find_score`): the same
        corpus that ranked `shared` — the inventories of `roots` — reads the local records
        too, so `mine` comes back with the same `score`/`coverage`/`weight` fields and
        `_merge` orders one list of comparable numbers. Nothing is force-placed here; that
        was the old law, and the probe caught it — an irrelevant module row above a weighted
        answer (the 'page screenshot' case, 2026-12-17). When the layer did not answer,
        `shared` is empty and `mine` — the local answer up to `cap` shaped like the shared
        records but keeping the local index's own order: there is no corpus to score against,
        and the reason is told by the caller: `search()` — in `stderr`, `show()` — by a line
        above the output.

        ⚠ The local index is read even with a live shared layer: only that way you see which
        local modules remain invisible to it.

        ⚠ A live layer also decides what the local index may add: its list already shows the
        functions of the module, so the local row of that module never joins as a second voice.
        Weighing less than the module's rows it is a repeat and drops; weighing more, it lifts —
        the module's best row on the list takes the pointer's weight; below the fold — the
        pointer is silent (`_lift`). Weight decides, not place: a module row that beats its
        functions still names no instrument, and a row named after an address is not an answer.
        """
        roots = self._roots_all()

        # The pointer law is judged on the whole ranking, not on the display edge: a chain
        # probe takes a handful of lines, and the module's function being beyond them does
        # not make the module invisible — it still stands in the corpus (`_lift`).
        depth = max(cap, TOOL_FIND_LIMIT)

        try:
            ranked = tool_find(query, limit=depth, roots=roots)
            failed = None
        except Exception as exc:  # the layer may be unavailable altogether: a foreign venv, a broken import
            ranked, failed = [], exc

        hidden = {_shadow_key(name) for name in self.shadowed()}
        ranked = [hit for hit in ranked if _hit_key(hit, roots) not in hidden]
        shared = ranked[:cap]

        hits = self.local(query, cap)

        if failed is not None:
            # nothing to score against: the records are shaped like the shared ones so the
            # printer reads them, and keep the local index's own order — the only ranking left
            return [self._module_record(hit, roots) for hit in hits[:cap]], shared, failed

        mine: list[dict] = []
        if hits:
            try:
                scored = tool_find_score(query, [self._module_record(hit, roots) for hit in hits],
                                         roots=roots)
                mine = [hit for hit in scored if hit.get('local')]
            except Exception:  # the scorer is the same shared machinery — if it fell, the shared list already rules
                mine = []

        return _lift(mine, ranked, cap, roots), shared, None

    def _roots_all(self) -> list:
        """The search roots: the project tools, then its documentation; the shared layer adds `tool_find`."""
        return [*self.roots(), *self.docs()]

    def _cap(self, limit) -> int:
        """How many candidates to search: the passed `limit` or the class `limit`."""
        return self.limit if limit is None else limit


def tool_find_project_main(cls: type, argv=None) -> None:
    """Wire the project entry in three lines: build the class and parse `argv`.

    Search: wire the project find entry in three lines, build the class and parse argv, project search cli bootstrap

    The project search file:

        class ClacotoFind(ToolFindProject):
            def roots(self): return [Path(__file__).resolve().parents[4] / '.clacoto']
            def local(self, query, limit): return project_find_local(query, limit=limit)

        if __name__ == '__main__':
            tool_find_project_main(ClacotoFind)

    Exactly the same `cct find` does, and the same is convenient for
    `python3 -m clacoto_.clacoto_find`: the argument parsing, the output and the exit code —
    in the base, here only the class.

    Args:
        cls: a `ToolFindProject` heir — a class, not an instance.
        argv: the arguments; empty — `sys.argv[1:]`, like `argparse`.
    """
    cls().main(argv)


def tool_find_project_local_find(query: str, root=None, records=None, limit: int = 0) -> list[dict]:
    """Our own hits over module docstrings — what the shared layer does not index.

    Search: search project tools, local index find, module docstring search, find a project tool by intent

    ⚠ The scorer used to stand in `project.project_tools` as `project_tools_local_find`; it moved
    to this floor when the core edges were cut (`project` < `tool_`, docs/rule/ecosystem.md §1.1) —
    it ranks with the shared layer's query groups, so it belongs beside them. The old names keep
    answering from the project package through a lazy door (the alias registry).

    The shared layer ranks **function** docstrings, while a module's intent lives in
    the **module** docstring (its first line, the same one `list` shows, plus the
    "Search: ..." lines under it). So that such a module does not get lost in a lucky
    answer, it is ranked here; the backend decides which hits are strong and how many
    go first. Kinship is lexical: the same word, a shared prefix, containment — only
    the main path, `tool_find`, substitutes for morphology.

    A Cyrillic query is expanded by `tool_find_query_groups` — the very function the
    shared path scores by, no second copy of the dictionary walk: each query word
    groups with its English translations from `tool_find_ru_en.txt`, every form of the
    group scores (the same weighting rule as the shared layer), and coverage counts
    the best kinship per group — concepts, not word forms. So an English module
    docstring answers a Russian query, and a Latin token inside a Russian query (a
    queue name) no longer looks like a whole answer on its own. An English query
    groups into single words and scores exactly as before.

    A hit surfaces only when a **content** word of the query matches it — not a lone generic
    action (check/query/show/…): `TOOL_FIND_PROJECT_GENERIC` is the measured generic-word list
    and `_local_group_generic` judges each concept by its first English form. A module
    matched only by a generic verb (`report_check` on "check a deploy in CircleCI") is noise and
    stays out of the block; the right tool that answers a content word still surfaces, including
    when the local index is its only route.

    Args:
        query: what needs doing, in plain words.
        root: the project root; the inventory comes from its tool directories.
        records: a ready inventory (`project_files_index`); empty — the inventory of `root`.
        limit: how many candidates to return; 0 — the shared layer's ceiling.

    Returns:
        list[dict]: inventory records with a `score` field, the best first; no matches
        — empty. Field names are the ones the backend expects: `name`, `summary`,
        `module` — by the latter the backend recognizes a module the shared layer has
        already shown.
    """
    groups = tool_find_query_groups(query)
    if records is None:
        # The project inventory, at call time: the file leaf keeps its top free of the search
        # floor and this floor reads the inventory only when asked to build it (the hub of the
        # dispatcher is never touched — `project` < `tool_`, docs/rule/ecosystem.md §1.1).
        records = project_files_index(root)
    # The generic concepts of this query: a hit resting on these alone carries no signal and
    # does not surface (the content check below). Judged once per query, not per record.
    generic = {group for group in groups if _local_group_generic(group)}

    out = []
    for record in records:
        if record['broken'] or not record['runnable']:
            continue
        haystacks = {'name': record['name'].replace('_', ' ').lower(),
                     'summary': record['summary'].lower(),
                     'search': (record.get('search') or '').lower()}
        score = 0.0
        best = {}
        content_kin = 0.0   # the best kinship a CONTENT (non-generic) concept reached
        for group in groups:
            kin_best = 0.0
            for token in group:
                for field, weight in TOOL_FIND_PROJECT_WEIGHT.items():
                    kin = max((_local_kin(token, word)
                               for word in haystacks[field].split()), default=0.0)
                    score += weight * kin
                    kin_best = max(kin_best, kin)
            if kin_best:
                best[group] = kin_best
                if group not in generic:
                    content_kin = max(content_kin, kin_best)
        # The content check: a tool enters the local block only when a CONTENT word of the query
        # matches it — not a lone generic verb/noun (check/query/show/…). `report_check` on
        # "check a deploy in CircleCI" or `dashboard_` on "query the database" matched only the
        # generic word and pushed the real answer down; with no content concept matched the hit
        # is noise and stays out. The score/coverage/kin fields keep their meaning for the rest.
        if score and content_kin:
            item = dict(record)
            item['score'] = round(score, 2)
            # Coverage — like the shared layer's: by word quality, not by their count,
            # and by concept (the group), not by word form — a translation does not
            # dilute it. Without it a module matched by one common word would look
            # fully covered, and a chain on soft separators would glue into a single step.
            item['coverage'] = round(sum(best.values()) / len(groups), 2) if groups else 0.0
            # The best kinship any concept reached: the backend tells a real word match (1.0,
            # or a shared prefix 0.9) from a hit that rests only on containment (0.5). The
            # field rides along as a diagnostic; in the merged list a fragment-only hit no
            # longer needs a special check — the shared scorer multiplies by coverage, and a
            # substring row sinks under a real answer by its weight (`_halves`).
            item['kin'] = round(max(best.values()), 2) if best else 0.0
            out.append(item)

    out.sort(key=lambda item: (-item['score'], item['module']))
    return out[:(limit or TOOL_FIND_LIMIT)]


def _name_words(hit: dict, wrapped: dict) -> bool:
    """The candidate name repeats a word of the wrapped name: the wrapper is called the way it calls."""
    mine = {*str(hit.get('name') or '').split('_')} - {''}
    theirs = {*str(wrapped.get('name') or '').split('_')} - {''}
    return bool(mine & theirs)


def _hit_key(hit: dict, roots) -> str:
    """The finding path for comparison: without the layer floors — `shadowed()` and the imports do not know them."""
    return TOOL_CATALOG_FLOOR.sub('', _hit_path(hit, roots))


def _shadow_key(name: str) -> str:
    """A `shadowed()` dot-name as a floor-less path: the canonical `clacoto.` prefix folds away."""
    if name.startswith('clacoto.'):
        name = name[len('clacoto.'):]
    return name.replace('.', '/') + '.py'


def _hit_path(hit: dict, roots) -> str:
    """The module path of the finding relative to the root: `where` of the shared layer or `path`/`module` of its own."""
    raw = str(hit.get('where') or hit.get('path') or '')
    if not raw and hit.get('module'):  # dot-name from the module index: `ci_.acme_ci_which`
        raw = str(hit['module']).replace('.', '/') + '.py'
    if not raw:
        return ''

    way = Path(raw)
    if not way.is_absolute():
        return way.as_posix()

    for base in roots:
        try:
            return way.resolve().relative_to(Path(base).resolve()).as_posix()
        except ValueError:
            continue

    return way.as_posix()


def _lift(mine: list[dict], ranked: list[dict], cap: int, roots) -> list[dict]:
    """The local rows the shared ranking cannot yet say: a quieter one drops, a louder one lifts.

    A module row is a pointer to its module, not a voice of its own: the summary and the
    `Search:` lines of a module are made of the words of the functions inside, so a module row
    nearly always outweighs each of them. Standing in the list under the file's name, it buries
    the instrument the person came for — found on the consumer bench, 2026-12-18: 'how many
    messages are in the dead letter queue' stopped at the row of `rabbit_` instead of its
    `rabbit_stats`, and a chain step steered by `release_prod` instead of the verifying call.
    So the local row joins under its own name only when its module is absent from the corpus —
    for such a module the pointer is the only voice, and that is the reason the local index
    exists. Where the corpus does hold the module, the pointer hands its weight to the module's
    best row the list already shows (the name echoing the pointer chooses, the weight breaks
    ties) — and where the module's rows sit below the fold, the pointer is silent: borrowed
    weight must not carry a tool into a contest it loses on its own words, and a chain step
    votes over the shown lines. Weighing no more than the module's own rows, the pointer only
    repeats them and stays out.
    """
    shown: dict[str, list[dict]] = {}
    seen: dict[str, list[dict]] = {}
    for rank, hit in enumerate(ranked):
        seen.setdefault(_hit_key(hit, roots), []).append(hit)
        if rank < cap:
            shown.setdefault(_hit_key(hit, roots), []).append(hit)

    out = []
    for hit in mine:
        path = _hit_key(hit, roots)
        rows = seen.get(path)
        if rows is None:
            out.append(hit)  # the scan does not know this module — its pointer is its only voice
            continue

        weight = float(hit.get('weight') or 0.0)
        if weight <= max(float(row.get('weight') or 0.0) for row in rows):
            continue  # the module says itself better — the pointer only repeats it

        rows = shown.get(path)
        if rows is None:
            continue  # the module's tools are below the fold — borrowed voice does not ride there

        echo = [row for row in rows if _name_words(row, hit)] or rows
        best = max(echo, key=lambda row: float(row.get('weight') or 0.0))
        best['weight'] = weight  # the pointer hands its voice to the tool it points at

    return out


def _local_group_generic(group: tuple) -> bool:
    """Whether a query concept is a generic action that carries no signal on its own.

    A group is judged by its first English form: an English query word is its own group, a
    Cyrillic word groups with its `tool_find_ru_en.txt` translations and the first translation
    is the primary one (the Russian verb for "check" groups as check verify validate, judged by
    `check`). So a Russian generic verb checks exactly like its English twin. A word with no
    English form (an untranslated Cyrillic token) is content — it may name a subject. The list
    is `TOOL_FIND_PROJECT_GENERIC`, measured from the corpus DF and the live queries.
    """
    representative = next((token for token in group if not TOOL_FIND_CYRILLIC.search(token)),
                          group[0])
    return representative in TOOL_FIND_PROJECT_GENERIC


def _local_kin(want: str, token: str) -> float:
    """How close a query word is to an index word: identical — 1.0, a common prefix — 0.9, containment — 0.5.

    Containment counts only when the shorter word is a substantial part of the longer
    (`TOOL_FIND_PROJECT_CONTAIN`): an inflected form keeps most of the word, while a short
    token that merely sits inside a longer one ("board" in "dashboard", "pay" in "payment")
    is a letter match, not a sense match, and earns nothing.
    """
    if want == token:
        return 1.0
    stem = min(len(want), len(token))
    common = 0
    while common < stem and want[common] == token[common]:
        common += 1
    if common >= TOOL_FIND_PROJECT_STEM:
        return 0.9
    # containment catches an inflected form, not a preposition against a word: a short word inside
    # a long one is a letter match, not a sense match, hence the length threshold and the ratio
    short, long = sorted((len(want), len(token)))
    if (short >= TOOL_FIND_PROJECT_MIN and (want in token or token in want)
            and short / long >= TOOL_FIND_PROJECT_CONTAIN):
        return 0.5
    return 0.0


if __name__ == '__main__':
    # The base alone does not run: it has no roots, they belong to the project class.
    print('ToolFindProject is a base; look for the project class (`tool_find_project_main(ClacotoFind)`); '
          'a search without a project — `python3 -m tool_.tool_find`', file=sys.stderr)
    raise SystemExit(2)
