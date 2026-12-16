"""
Project tool search by words: the shared `tool_find` plus what only the project sees.

Owner decision of 2026-12-02: every project may have its own word search
(`cct find "<what is needed>"`); it must include the shared `tool_find`, not replace it with a
local ranker, and all such searches inherit **one** abstract base class, which lives here.

Why the base. Before it every project assembled the mechanics itself: the first kept its own
index over **module** docstrings and called the shared layer via `subprocess`
(`python3 -m tool_.tool_find`), and a second project would have added a third variant of the same
glue. Shared here: the delegation to `tool_find()` **in-process** — not via a subprocess, the
ranking stays one tool; the "Search roots:" header with the project roots; placing strong local
findings on top of the shared output; falling back to local ranking when the shared layer does not
answer; the map and the argument parsing. Two words depend on the heir — where its tools lie and
how a person calls them.

Why the output has two halves. The shared layer ranks by **function** docstrings, while the intent
of a project module lives in the **module** docstring (the first line, the same one `cct list`
shows). `tool_find` does not look there, and a search bounded by the shared layer alone loses the
module the person is asking about. So the local findings missing from the ranked list are placed on
top — see `local()`.

A multi-step query ("…, then …") the base answers with a chain, like `tool_find_steps`: the same
law for all entries. Local findings take part in the steps on equal terms with the shared ones: a
local index record the chain cannot read (`kind`/`where`/`coverage`) is patched on the fly by the
base (`_chain_hit`). A step that picked a shared-layer function the project imports is moved by the
base to its wrapper — the tool the project actually uses — with the `wraps:` mark (`_wrapped`). The
flat list stays with the `--flat` flag.

⚠⚠ The class is written ahead of the second heir: `docs/code_rules.md` §4.2 calls for an
abstraction at the third repeat, and here it is the **base of a planned family** — every project
with its own tools will have its own word search inheriting this class, and this is the owner
decision of 2026-12-02. The first heir is the search class of the author's project
(`.clacoto/clacoto_/clacoto_find.py`), the rest follow. For the same reason `code_overengineering`
shows `single_impl` on the class: in this repository the base has only a test fake so far, and it
does not see the live heirs in other repositories. Deferring the base until the second one arrives
means leaving every project at its own half of the glue.

Details and a wiring example — `docs/tool_find.md`, the "Project search" section.

Search: project tool search by words, cct find in a project, search own and layer tools.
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
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ along the path itself

# ⚠ The private `_roots`/`_roots_line` are taken deliberately: the "Search roots:" header must
# be the same text the shared layer CLI prints, not a second variant of it (the rules live there
# too: a root with zero records does not get into the header). Printing is taken from the public
# `tool_find_text`/`tool_find_map_text` — there is no second format implementation here.
from clacoto.project.project import clacoto_env_value
from clacoto.tool_.tool_find import (TOOL_FIND_CARD_TOP, TOOL_FIND_ENTRY, TOOL_FIND_LIMIT,
                             TOOL_FIND_WEAK, _roots, _roots_line, _run, tool_find,
                             tool_find_card, tool_find_map, tool_find_map_text,
                             tool_find_semantic_needed, tool_find_text, tool_find_weak)
from clacoto.tool_.tool_catalog import TOOL_CATALOG_FLOOR
from clacoto.tool_.tool_find_affinity import tool_find_wraps

# The chain is taken from `tool_find_steps` as it is: the step cut, the wording vote and
# the step format are its; there is no second implementation here. The base's task is to put
# its own search into `search` (so local-module findings take part in the steps) and to add
# to its own finding the fields the chain reads (`_chain_record`).
from clacoto.tool_.tool_find_steps import tool_find_steps, tool_find_steps_split, tool_find_steps_text
from clacoto.tool_.recipe.tool_recipe_block import tool_recipe_show

# The semantic top-up ("by meaning:") is a shared addition to the chain and flat-list output;
# its roots are its own and the shared layer (`_roots_all`), a vendored copy of the layer is not
# indexed as a separate root (the rule lives inside `tool_find_semantic`).
from clacoto.tool_.tool_find_journal import tool_find_journal_chain, tool_find_journal_flat
from clacoto.tool_.tool_find_semantic import (tool_find_semantic_block_text, tool_find_semantic_hint,
                                      tool_find_semantic_hits)
from clacoto.tool_.tool_find_rerank import tool_find_rerank_choice, tool_find_rerank_text

# How many own findings to put above the delegated output. ⚠ Few: the first ones are read
# first, and a local index that put a dozen of its own modules would drown a ready tool
# from `clacoto` — the very thing this search was started against.
TOOL_FIND_PROJECT_PREPEND = 3

# The threshold from which an own finding counts as strong: two full words in the module's
# inventory (or one in the name) — an intention, not noise. The same number `acme_find` held.
TOOL_FIND_PROJECT_STRONG = 2.0

# The coverage floor for an own finding to join the output: the local score counts a word match
# with its weight, so a module sharing one common word with a long query passes even when most of
# the query words are not in it at all. The floor sits in the measured gap of the local index rows
# (pinned modules 1.0 / 0.63 / 0.33 against the noise 0.11) — the score gate alone let the noise in.
TOOL_FIND_PROJECT_MIN_COVERAGE = 0.25

# The kinship ceiling below which a local finding rests only on containment (a fragment, not a
# word): the local scorer grades an exact word 1.0, a shared prefix 0.9, containment 0.5. Such a
# fragment-only finding is prepended only when it is at least as strong as the shared top — a
# short token merely sitting inside a longer word must not push a strong shared match down.
TOOL_FIND_PROJECT_FRAGMENT = 0.6

# The depth of the step's extra probe for the wrapper (`_wrapped`): in a short list a wrapper
# with an average docstring does not surface, and the link "the project calls through it" is not a word.
TOOL_FIND_PROJECT_WRAP_PROBE = 15

# The name field width in the own-findings block — the same table `cct list` prints.
TOOL_FIND_PROJECT_WIDTH = 20


class ToolFindProject(ABC):
    """Tool search of one project: the shared layer + its own roots + its own findings.

    The heir must name one method — `roots()`; optionally it adds `local()` (what the project knows
    that the shared layer does not index), `docs()` and `limit`. The entry name is the same for all
    projects (`cct find`), so there is nothing for `entry()` to override. Ranking, the header, the
    merge, the fallback, the map and the argument parsing live here — the heir must not have them.

    Method names without the module prefix: rule §1 of `code_rules.md` keeps top-level names, and
    here the context is already named by the class — `ClacotoFind.roots()` from a foreign module
    reads better than `ClacotoFind.clacoto_find_roots()`.

    Quick wiring — `tool_find_project_main`; the heir needs no own `argparse`.

    ⚠ The shared layer is called in-process, the root listing is cached by `tool_find` for the whole
    run. The local index (`local()`) is read on every call: a slow project index is worth sharing
    via `functools.lru_cache` at home.
    """

    # How many candidates to show — it is also the default for `--limit`.
    limit: int = TOOL_FIND_LIMIT

    # The threshold and the ceiling of the local insert: the meaning lives in the module constants.
    strong: float = TOOL_FIND_PROJECT_STRONG
    prepend: int = TOOL_FIND_PROJECT_PREPEND

    # What the last `search()` was: the query and the reason the shared layer was silent (empty —
    # the layer is alive). `show()` prints by the findings list and without this does not know by
    # which query to measure weakness or whether to explain an empty output.
    _ask: tuple = ('', None)

    # The best recipe of the last `show()` — for the shows journal: recipes are searched by `show()`
    # itself and both the printing and the journal take one answer (a second recipe search would
    # cost another trip to the reranker), and `main()` writes the journal after printing.
    # Empty — there were no recipes.
    _saved_recipe: dict | None = None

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

        Topics are read from `<directory>/docs/readme.md` by the same `tool_catalog` as the code,
        so keep the directory light: the walk looks under it too. Usually this is a repository with
        its own topic table that is in neither `.clacoto` nor `clacoto`.
        """
        return []

    def local(self, query: str, limit: int) -> list[dict]:
        """Findings missing from the shared layer; by default there are none — the search is shared only.

        The place for what `tool_find` does not index: the docstring first line of a module, the
        project module registry. A record must carry `summary` and the module path — `where`
        (relative to the root, like in the `tool_find` listing), an absolute `path` or a dot-name
        `module` (`ci_.acme_ci_which`), — plus `name` (for a module — its file without `.py`) and
        `score` of the local ranking.

        ⚠ Only findings with `score >= strong` reach the surface and no more than `prepend` of them:
        they are read first over the shared answer. A record without `score` counts as strong — the
        project picked it itself, there is nothing to rank it with.

        ⚠ A finding must rest on a **content** word of the query, not a lone generic action
        (check/query/show/…): the built-in scorer (`project_tools_local_find`) drops a hit whose
        only match is a generic verb/noun, so the block above the ranked list stays honest. An heir
        with its own `local()` keeps the same law — a generic-word match alone is not an answer.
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

    def search(self, query: str, limit=None) -> list[dict]:
        """Find with the project tool: the shared layer over its own roots, local findings first.

        Args:
            query: what to do, in ordinary words.
            limit: how many candidates; empty — the class `limit`.

        Returns:
            list[dict]: the `tool_find()` findings over `clacoto` and the project roots (the order
            is shared, the ranking is shared), and above them — no more than `prepend` local findings
            missing from them; the shared layer is touched exactly in `limit` items. When the shared
            layer did not answer (no `clacoto`, the import fell), only the local ones are returned:
            the search does not break, it tells the person in `stderr` why.
        """
        mine, shared, failed = self._halves(query, self._cap(limit))
        self._ask = (query, failed)

        self._log(query, mine + shared)

        if failed is not None:  # printing is the caller's business: `show()` says the same in the output
            print(f'⚠ shared search did not answer ({failed}) — searching only by local index',
                  file=sys.stderr)

        return mine + shared

    def chain_probe(self):
        """The step-by-step chain search without the journal: the same `_halves`, the same order law.

        Needed so the chain is searched by the project law beyond `main()` too: `cct tool_.tool_find_steps`
        calls the probes with this search — otherwise a plain shared `tool_find` would rule the
        steps, and the local index lift would not reach the step, living only in the flat list.
        """
        def probe(text: str, limit: int) -> list[dict]:
            mine, shared, _ = self._halves(text, limit)
            return self._chain_merged(mine, shared)

        return probe

    def show(self, hits: list[dict], full: bool = True) -> str:
        """The found output as text — in the same format the `tool_find` CLI prints.

        Local findings differ from `tool_find()` records by the absence of `kind`: only they are
        printed by the block "the local index adds first", the rest — the delegated list, word for
        word the shared format. The query and the reason for the shared layer silence the line takes
        from the last `search()`: `show()` sees only the list.

        Args:
            hits: what `search()` returned (or part of it — the output is built by the list).
            full: the delegated list as the full shared text; `full=False` — a short card of the top
                ones (`tool_find_card`), as the CLI prints without `--all`. The card does not touch
                the local findings: their block is one line per finding anyway.

        Returns:
            str: the header `Search roots: …` (local roots first, the shared layer last), below —
            the stored-recipes block (if any were found, `tool_recipe_show`), below — the local
            findings block, below — the ranked `tool_find` list. A weak query, like in the shared
            layer, ends with an honest warning and a map of namespaces and topics. On the way it
            remembers the top recipe in `_saved_recipe`.
        """
        query, failed = self._ask
        mine = [hit for hit in hits if 'kind' not in hit]
        shared = [hit for hit in hits if 'kind' in hit]
        blocks = [_roots_line(_roots(self._roots_all())[0])]

        # Recipes above the ranked list: roots both local and shared, so the project chain is found
        # before the shared-layer chain at an equal measure. The top finding stays in `_saved_recipe`
        # — the shows journal (`main`) takes it from there.
        recipe_block, self._saved_recipe = tool_recipe_show(query, roots=self._roots_all())
        if recipe_block:
            blocks.append(recipe_block)

        if mine or failed is not None:  # the reason must not stay silent: the list looks complete
            blocks.append(_local_block(mine, failed))
        if shared:
            blocks.append(tool_find_text(shared) if full
                          else tool_find_card(shared,
                                              top=min(self.limit, TOOL_FIND_CARD_TOP)))

        # When the shared layer did not answer, the reason is already named by the block above, and
        # coverage has nothing to measure: local findings are ranked by the local index, not `coverage`.
        if failed is None:
            best = max((hit.get('coverage', 0.0) for hit in [*shared, *mine]), default=0.0)
            if tool_find_weak([*shared, *mine]):
                chart = tool_find_map(roots=self._roots_all(), warn=False)
                blocks.append(self._weak_note(query, best) + '\n\n'
                              + tool_find_map_text(chart))

        return '\n\n'.join(blocks)

    def main(self, argv=None) -> None:
        """CLI: `<entry> "intent" [--limit N] [--map] [--flat] [--all] [--sem] [--probe]` — the base parses the words and the flags.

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
        `--all`) calls the top-up always. Below the block — the reranker line "best (reranker): …"
        (`tool_find_rerank_text` by the choice of `tool_find_rerank_choice`): which name of the ones
        already found suits the query best; an addition, it does not reorder the output, disabled by
        `TOOL_FIND_RERANK=0` or when the reranker is unavailable. Every shown search is written to the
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
        ap.add_argument('--sem', action='store_true',
                        help='call the semantic top-up even when the lexicon answered confidently '
                             '(by default it is called only on a weak output)')
        ap.add_argument('--probe', action='store_true',
                        help='a verification probe, not a person\'s search: the journal marks it '
                             'synthetic at the source (`origin: probe`); `CLACOTO_USAGE_PROBE=1` '
                             'in the environment does the same')
        ns = ap.parse_args(argv)

        if ns.probe:
            # The verification probe: every journal write of the run is marked synthetic at the
            # source — the query checks a tool, it is not a person's intent (no text guessing).
            from clacoto.tool_.tool_usage import tool_usage_scope_probe
            with tool_usage_scope_probe():
                self._search_print(ns)
            return
        self._search_print(ns)

    def _search_print(self, ns) -> None:
        """The search body of `main`, the flag namespace already parsed — the probe scope, when
        the run is one, is set by `main` around this call."""
        if ns.map:
            print(tool_find_map_text(tool_find_map(roots=self._roots_all())))
            return

        if not ns.query:
            print(f'usage: {self.entry()} "<what is needed>"   '
                  f'(topic map — {self.entry()} --map)', file=sys.stderr)
            raise SystemExit(2)

        query = ' '.join(ns.query)

        if not ns.flat:
            chain = self._chain(query)
            if chain is not None:
                print(self._chain_text(chain, query, sem=ns.all or ns.sem))
                # The journal — one event per step, like `tool_find_steps`: the chain was not
                # searched by one query, and as a whole query it would look like an unsuccessful
                # search in the journal. No double record: the chain probes `_halves` does not write.
                for step in chain['steps']:
                    self._log(step['text'], step['found'])
                tool_find_journal_chain(query, chain)  # printing completed the chain with data for the journal
                return

        found = self.search(query, limit=ns.limit)
        print(self.show(found, full=ns.all))

        # The semantic top-up — after the flat output, without reranking it: the project local
        # findings and the shared layer are already in the list, the block appends the embedding
        # findings the words did not show (roots — local and shared, `_roots_all`). The top-up
        # findings are also candidates for the reranker line under the output. It is called lazily
        # (`tool_find_semantic_needed`): on a confident lexicon the encoder does not warm up —
        # instead of the block one line referring to the flag (`--sem`, like `--all`).
        sem_hits = []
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

        # The reranker line — an addition under the output: it does not touch the lexical order, it
        # only says which name of the ones already found suits the query best; when the reranker is
        # off or silent, there is no line at all (`tool_find_rerank_text` by the choice of
        # `tool_find_rerank_choice`). The same choice goes into the search journal: the reranker is
        # called once per query, the recipe — the one `show()` printed.
        choice = tool_find_rerank_choice(query, found, sem_hits)
        rerank_line = tool_find_rerank_text(choice)
        if rerank_line:
            print(rerank_line)

        tool_find_journal_flat(query, found, rerank=choice, saved_recipe=self._saved_recipe,
                               weak=tool_find_weak(found))

    def _chain(self, query: str) -> dict | None:
        """A chain for a multi-step query: `tool_find_steps` over the project search; None if there is one step.

        The same law as the shared layer: `tool_find_steps_split` gives more than one step — the query
        is multi-step, and the answer must be a chain, not a bag of words where the words of one step
        drown another (`tool_find_steps`). One step — None: the output stays a plain ranked list,
        byte for byte as it was.

        The step-by-step search is not `search()` but `_halves` wrapped with `_chain_hit`: the chain
        calls the search several times per step (wordings, part checks on a soft cut), and `search()`
        writes a journal entry per call — the chain would record one query ten times. The chain
        journal — one event per step, as `tool_find_steps` does; it is kept by `main()`.

        ⚠ A shared layer that did not answer on any step tells the reason once in `stderr`: a chain
        where all steps are closed by the local index only would look like a successful answer
        without this line.

        ⚠ The order of the step candidates — the same as the flat output: the project records raised
        by the local index go first (on the same words they are picked by `search()`), the others by
        weight: a local module picked by one common word must not overtake, by its first voice, a
        layer function that has all the query words in its docstring.
        """
        failed: list[Exception] = []

        def probe(text: str, limit: int) -> list[dict]:
            mine, shared, error = self._halves(text, limit)
            if error is not None:
                failed.append(error)
            return self._chain_merged(mine, shared)

        if len(tool_find_steps_split(query, search=probe)) < 2:
            return None

        result = tool_find_steps(query, roots=self._roots_all(), search=probe)
        if failed:
            print(f'⚠ shared search did not answer ({failed[0]}) — the chain has only local findings',
                  file=sys.stderr)
        return self._wrapped(result, probe)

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

    def _chain_merged(self, mine: list[dict], shared: list[dict]) -> list[dict]:
        """The step candidates in the same order as the flat output: the raised ones first.

        The flat output puts the project records raised by the local index above the shared list
        (`_halves`); the chain must keep the same order — on the same words the step must pick what
        a query outside the chain picks, not see the project tool only in "more". The not-raised ones
        go in common rank by weight: for local findings the weight serves the local count, not the
        layer one, and by one common word they must not crowd out a function that has the whole
        query in its docstring.
        """
        lifted = [self._chain_hit(hit) for hit in mine if 'kind' in hit]
        rest = ([self._chain_hit(hit) for hit in mine if 'kind' not in hit]
                + [self._chain_hit(hit) for hit in shared])
        return lifted + sorted(rest, key=lambda hit: -float(hit.get('weight') or 0.0))

    def _chain_hit(self, hit: dict) -> dict:
        """A local finding — as a chain record; a shared-layer record (`kind` present) is returned as is.

        The step line and the weakness mark the chain builds from the `kind`/`where`/`coverage` fields
        local index records lack: without `kind` the step format falls, and a step closed by a strong
        local module would count as weak (`local()` lets to the surface only findings with `score >= strong`).
        The coverage — its own if the source computed it (`coverage` in the record), otherwise full: an
        invented unit glued the chain on soft separators — a whole query would look closed entirely,
        and the parts would not be "no worse than the whole".
        A copy, not an in-place edit: `show()` tells local from shared by the absence of `kind`, it
        must not be substituted in the output.
        """
        if 'kind' in hit:
            return hit

        record = {**hit, 'kind': 'module', 'where': _hit_path(hit, self._roots_all()),
                  'coverage': float(hit.get('coverage', 1.0)),
                  'weight': _score(hit, self.strong)}
        raw = hit.get('path') or hit.get('where') or ''
        if raw and record['where'].endswith('.py'):
            # the same run line the flat list prints: a step that picked the wrapper must show how
            # to call it (`_run` decides itself, `bin/…` or `python3 -m …`).
            for base in self._roots_all():
                if str(base) and Path(base).resolve() in Path(raw).resolve().parents:
                    record['run'] = _run(Path(base), record['where'], self._runner())
                    break
        return record

    def _runner(self) -> str:
        """What to call the found module with: the first word of `entry()` — the entry name or path."""
        words = (self.entry() or '').split()
        return words[0] if words else ''

    def _log(self, query: str, hits: list[dict]) -> None:
        """A search record in the statistics journal (`tool_usage`): the query and the top findings-modules.

        The journal project is `CLACOTO_NAME` (written by the `project_tools_main` dispatcher), and
        without it — the entry name: for an old `bin/<name>` the label stayed `<name>`.
        """
        from clacoto.tool_.tool_usage import (TOOL_USAGE_HITS, TOOL_USAGE_PROJECT_ENV,
                                      tool_usage_key, tool_usage_log)
        keys = list(dict.fromkeys(key for key in (tool_usage_key(hit) for hit in hits) if key))[:TOOL_USAGE_HITS]
        # Quality by the shared layer: local findings have no `coverage`; a strong local one is no longer weak.
        best = max((hit.get('coverage', 0.0) for hit in hits if 'kind' in hit), default=0.0)
        own = any('kind' not in hit for hit in hits)
        tool_usage_log('find', clacoto_env_value(TOOL_USAGE_PROJECT_ENV)
                       or os.path.basename(self.entry().split()[0]), query=query,
                       hits=keys, n=len(hits), best=round(best, 2),
                       weak=best < TOOL_FIND_WEAK and not own)

    def _halves(self, query: str, cap: int) -> tuple[list[dict], list[dict], Exception | None]:
        """The two halves of the output: local findings (local in the sense "not visible to the shared layer") and shared ones.

        A live shared layer decides what to show first: the local findings stay local only while they
        are missing from its list. When the layer did not answer, `shared` is empty, `mine` — the
        whole local answer up to `cap` (there is nothing to split it into "strong", no competitor),
        and the reason is told by the caller: `search()` — in `stderr`, `show()` — by a block above
        the output.

        ⚠ The local index is read even with a live shared layer: only that way you see which local
        modules remain invisible.

        ⚠ A fresh local finding that rests only on containment (`kin` below
        `TOOL_FIND_PROJECT_FRAGMENT`) is prepended only when it is at least as strong as the shared
        top: a weak substring match must not push a strong shared answer down. A finding with a real
        word match, and the lift of a module the shared layer already showed, are not gated.

        ⚠ An own finding joins the output only with a real score (`strong`) and a real coverage
        (`TOOL_FIND_PROJECT_MIN_COVERAGE`): the local score counts a word match with its weight, so
        a module sharing one common word with a long query passes the score gate even when most of
        the query words are not in it at all — the coverage floor keeps that noise out of the block.
        """
        roots = self._roots_all()

        try:
            shared = tool_find(query, limit=cap, roots=roots)
            failed = None
        except Exception as exc:  # the layer may be unavailable altogether: a foreign venv, a broken import
            shared, failed = [], exc

        hidden = {_shadow_key(name) for name in self.shadowed()}
        shared = [hit for hit in shared if _hit_key(hit, roots) not in hidden]

        hits = self.local(query, cap)

        if failed is not None:
            return hits[:cap], shared, failed

        mine = [hit for hit in hits
                if _score(hit, self.strong) >= self.strong
                and float(hit.get('coverage', 1.0)) >= TOOL_FIND_PROJECT_MIN_COVERAGE]
        fresh = _unseen(mine, shared, roots)
        # A strong own finding whose module the shared layer also showed goes as a duplicate —
        # but its record in the shared list may stand low: the inventory ranks functions, while the
        # module's intention lives in its docstring. We lift it to the top of the shared list,
        # otherwise the best candidate ended up 10th of 15 (found by the `tool_usage_probe` probe,
        # 2026-12-02). The top order is by the local score: an own finding or the lifted shared
        # record of its module.
        shared_top = max((float(hit.get('weight') or 0.0) for hit in shared), default=0.0)
        top = []
        for hit in mine:
            if any(hit is f for f in fresh):
                # A fragment-only finding (its best kinship is containment, not a word) is
                # prepended only when it is at least as strong as the shared top: a short token
                # merely sitting inside a longer word must not push a strong shared match down.
                # A finding with a real word match (or one the heir did not grade) keeps its place.
                if (float(hit.get('kin', 1.0)) < TOOL_FIND_PROJECT_FRAGMENT
                        and _score(hit, self.strong) < shared_top):
                    continue
                top.append(hit)
                continue
            path = _hit_key(hit, roots)
            lifted = next((h for h in shared if _hit_key(h, roots) == path
                           and not any(h is t for t in top)), None)
            if lifted is not None:
                top.append(lifted)
        top = top[:self.prepend]
        return top, [hit for hit in shared if not any(hit is t for t in top)], None

    def _roots_all(self) -> list:
        """The search roots: the project tools, then its documentation; the shared layer adds `tool_find`."""
        return [*self.roots(), *self.docs()]

    def _cap(self, limit) -> int:
        """How many candidates to search: the passed `limit` or the class `limit`."""
        return self.limit if limit is None else limit

    def _weak_note(self, query: str, best: float) -> str:
        """An honest "no fitting tool found": instead of an invented output — the miss, a hint and the map below."""
        about = f' "{query}"' if query else ''
        return (f'⚠ No fitting tool found for{about} (match quality {best:.0%}) — '
                'the words matched in pieces, not whole; the candidates above are a starting point, not an answer.\n'
                '  Take a namespace or a topic from the map below and ask again with the '
                f'words the module is described by; the full list — `{self.entry()} --map`.')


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


def _score(hit: dict, strong: float) -> float:
    """The weight of a local finding; a record without the field takes the threshold: the project picked it itself."""
    return float(hit.get('score', strong))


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


def _unseen(hits: list[dict], shared: list[dict], roots) -> list[dict]:
    """The local findings missing from the delegated output; deduplication by `path:name`.

    A shared finding is fuller — the whole listing is behind it, — so the local record goes away if
    the shared layer showed **the same module** (a finding about a module: the name matches the file
    or is empty) or **the same function** (a finding about a function). Otherwise the local index
    would repeat what the person already sees below, and call it its own.
    """
    pairs = {(_hit_key(hit, roots), hit.get('name', '')) for hit in shared}
    modules = {path for path, _ in pairs}

    out = []
    for hit in hits:
        path, name = _hit_key(hit, roots), hit.get('name', '')
        about_module = not name or name == Path(path).stem
        if (path, name) in pairs or (about_module and path in modules):
            continue
        out.append(hit)

    return out


def _local_block(hits: list[dict], failed: Exception | None) -> str:
    """The local findings block above the shared list: the same table as `cct list`.

    An empty list with a reason — a separate case: a dead shared layer and a silent local index. The
    block stays one reason line, so an empty output does not look like a successful answer.
    """
    if failed is not None:
        why = f'⚠ shared search did not answer ({failed}) — below only the local index:'
    else:
        why = '⚠ shared search does not see module docstrings — the local index adds first:'

    lines = [why]
    lines += [f"  {hit.get('name', ''):<{TOOL_FIND_PROJECT_WIDTH}} "
              f"{hit.get('summary') or '⚠ empty docstring'}" for hit in hits]

    if not hits and failed is not None:
        lines.append('  (the local index is silent too — nothing to search with)')

    return '\n'.join(lines)


if __name__ == '__main__':
    # The base alone does not run: it has no roots, they belong to the project class.
    print('ToolFindProject is a base; look for the project class (`tool_find_project_main(ClacotoFind)`); '
          'a search without a project — `python3 -m tool_.tool_find`', file=sys.stderr)
    raise SystemExit(2)
