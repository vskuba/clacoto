"""The core's subscription to the universal test-isolation seam: journal, caches, selection.

Search: core subscription to the tests seam, suite event journal recorder, core cache table for tests,
tests.run tests.memory written by the core, clacoto.tests_seam entry point.
Documentation: clacoto_tests_seam

The shared test isolation (`tests_.tests_isolation`) is a universal tool and must not import the core
(rule 8). It emits its suite events and resets the process-lifetime caches through the universal seam
(`tests_.tests_seam`), which discovers subscribers by the `clacoto.tests_seam` entry-point group. This
module is the **core's subscription**: declared in the layer's `pyproject.toml`, it does the two core
jobs the universal plugin asks for, so the arrow points core → universal, never the reverse.

What it subscribes:

* **configure** — at pytest configure, before the project-env drop and before any fixture swaps
  `HOME`, capture the journal target from the live launch environment (the `CLACOTO_JOURNAL_FILE` /
  `CLACOTO_JOURNAL_DIR` overrides, else the launch home's default layout). The drop removes those
  overrides and the fixtures move `HOME`, so the target must be fixed here — the same capture the
  universal plugin used to do itself, now owned by the core that owns the journal. The checkout
  trees (the layer root, the launch directory) are declared **static** for the catalog memo here:
  a worker walks the committed inventory once, not once per test, while a test's own tmp tree
  stays undeclared and keeps being walked fresh.
* **record** — write one suite event (`tests.run`, `tests.memory`) to the unified journal, attributed
  to the repo's MAIN checkout (the envelope cwd the stats resolver buckets by). Honors the journal's
  off switch; failure-soft, never breaks the suite report.
* **relay** — the OS sandbox hands its child a fresh temp `HOME`, so a sandboxed session's `record`
  lands in a journal that dies with that home. The wrapper calls this before the removal: the suite
  events are read from the child home's journal and appended to the REAL target (the one captured at
  configure, else the live launch environment), preserving the event time, session, project, the
  MAIN-checkout cwd and the synthetic verdict — a card/probe run stays synthetic, a person's run
  stays live. An env override (`CLACOTO_JOURNAL_FILE`/`DIR`) already pointed the child at a surviving
  target: nothing to relay.
* **caches** — the core's process-lifetime caches keyed by paths or names, in the shapes the universal
  reset walks. Declaring them here keeps the knowledge of core caches in the core; the universal
  plugin merges them with its own universal caches and clears only already-imported modules. The
  split is part of the declaration: an ordinary entry is cleared whole after every test, an entry
  scoped `'basetemp'` loses only the keys under the run's temp tree — the self-verifying caches
  (the catalog memo of the checkout) keep the entries of the static trees between tests.
* **select** — answer the sandbox run planner (`tests_budget`) with the `code_deps_tests` test
  selection for the tree under test, so a bare whole-suite pytest command can run the selection
  instead of the suite while the universal side still names no core module (rule 8).
* **lints** — the repository lints a test run can carry (`tests_lint`): `docs` is `docs_lint`,
  `python` is `code_python`.
  `lekalo14` is not one of them: it is a check of its own and runs before the tests (`deploy_lekalo14`).

Stdlib-only at import: the journal and the root resolver are imported lazily inside the hooks, so
discovering the subscription costs about a millisecond, not a journal stack.

Search: core tests seam configure capture journal target, core tests seam record suite event,
core tests seam relay sandbox events to the real journal, core tests seam caches declaration,
subscription dict for the universal seam.
"""
import os
from pathlib import Path

# The journal target captured at configure (before the env drop and the per-test HOME swaps).
_CLACOTO_TESTS_SEAM_JOURNAL = None

# The launch-default journal as a string, remembered only when configure's target came from the
# default layout (no env override). Mid-test writes into THIS path are the D1 violation — a test
# appending to the real machine journal through a target captured at launch (settings card 3);
# the check `_clacoto_tests_seam_writable` skips them. A target named by the call (context
# `journal`), a target an env override moved, or a target a test patched elsewhere stays writable.
_CLACOTO_TESTS_SEAM_LAUNCH_JOURNAL = ''


def clacoto_tests_seam_subscription() -> dict:
    """The subscription dict the universal seam loads: configure, record, relay, select, caches, lints.

    Search: core tests seam subscription dict, configure record relay select caches keys.
    """
    return {
        'configure': clacoto_tests_seam_configure,
        'record': clacoto_tests_seam_record,
        'relay': clacoto_tests_seam_relay,
        'select': clacoto_tests_seam_select,
        'caches': clacoto_tests_seam_caches(),
        'lints': {'docs': clacoto_tests_seam_docs, 'python': clacoto_tests_seam_python},
    }


def clacoto_tests_seam_docs(root) -> list:
    """The `docs` lint of the test run: every stop of `docs_lint` over a repository, one line each.

    Search: core tests seam docs lint function, docs lint inside the test run.
    """
    from clacoto.docs_.docs_lint import DOCS_LINT_STOP, docs_lint  # noqa: PLC0415
    return [f"{one['file']}:{one['line']}: {one['kind']}: {one['what']}"
            for one in docs_lint(root) if one['level'] == DOCS_LINT_STOP]


def clacoto_tests_seam_python(root) -> list:
    """The `python` lint of the test run: every finding of `code_python` over a repository.

    Search: core tests seam python lint function, python lint inside the test run.
    """
    from clacoto.code_.code_python import code_python  # noqa: PLC0415
    return code_python(root)


def clacoto_tests_seam_configure(context) -> None:
    """Capture the journal target from the live launch environment, before the drop; failure-soft.

    Search: core tests seam configure, capture journal target before env drop,
    declare the checkout trees static for the catalog memo.

    Args:
        context: ``{'home': str, 'cwd': str}`` — the launch home and directory.
    """
    global _CLACOTO_TESTS_SEAM_JOURNAL, _CLACOTO_TESTS_SEAM_LAUNCH_JOURNAL
    home = (context or {}).get('home') or os.environ.get('HOME') or str(Path.home())
    try:
        _CLACOTO_TESTS_SEAM_JOURNAL = _clacoto_tests_seam_target(home)
        _CLACOTO_TESTS_SEAM_LAUNCH_JOURNAL = ('' if _clacoto_tests_seam_env_override()
                                              else str(_CLACOTO_TESTS_SEAM_JOURNAL))
    except Exception:                        # noqa: BLE001 — a capture must not break configure
        _CLACOTO_TESTS_SEAM_JOURNAL = None
        _CLACOTO_TESTS_SEAM_LAUNCH_JOURNAL = ''
    try:
        _clacoto_tests_seam_static_trees(context)
    except Exception:                        # noqa: BLE001 — the memo is speed, never law
        pass


def clacoto_tests_seam_record(kind, payload, context) -> None:
    """Write one `tests.*` event to the journal target, attributed to the MAIN checkout.

    Search: core tests seam record, write tests run tests memory to the journal, slots set event.

    The controller calls this for the suite events (the universal side filters out xdist workers and
    synthetic temp-home children); the budget setter calls it for the machine setting
    (`tests.slots.set`) — the universal `tests_` names no core module, the write is this side's.
    The envelope cwd is the repo's MAIN root — the subject the stats resolver counts a linked
    worktree under — never the executing worktree or a temp dir. The journal's off switch is
    honored; any failure is swallowed so the caller is never broken by the journal.

    Args:
        kind: the event kind (`tests.run`, `tests.memory`, `tests.slots.set`).
        payload: the event payload dict; `repo` doubles as the project attribution.
        context: ``{'home': str, 'cwd': str, 'journal': str}`` — the launch home and directory;
            `journal` (when set) is the explicit target, overriding the captured one.
    """
    if payload is None:
        return
    from clacoto.clacoto.clacoto_journal import (CLACOTO_JOURNAL_OFF_ENV,  # noqa: PLC0415
                                                 clacoto_journal_append)
    if os.environ.get(CLACOTO_JOURNAL_OFF_ENV) == '1':
        return
    journal = str((context or {}).get('journal') or '')
    explicit = journal != ''
    if not journal:
        journal = _CLACOTO_TESTS_SEAM_JOURNAL
        if journal is None:              # configure not run: best-effort from the launch home
            home = (context or {}).get('home') or os.environ.get('HOME') or str(Path.home())
            journal = _clacoto_tests_seam_target(home)
    if not _clacoto_tests_seam_writable(journal, explicit):
        return                           # the D1 law: a test never touches the real journal
    cwd = (context or {}).get('cwd') or os.getcwd()
    main = _clacoto_tests_seam_main_root(cwd)
    if kind == 'tests.home_write':
        from clacoto.event_.event_core import event_core_note      # noqa: PLC0415 — API client
        event_core_note(kind, payload, project=payload.get('repo', ''), cwd=str(main))
        return
    before = os.getcwd()
    try:
        if main.is_dir():
            os.chdir(main)
        clacoto_journal_append(kind, payload, project=payload.get('repo', ''), path=str(journal))
    finally:
        os.chdir(before)


# The suite event kinds the seam records — the only ones the relay moves out of a sandbox home.
_CLACOTO_TESTS_SEAM_KINDS = ('tests.run', 'tests.memory', 'tests.home_write')


def clacoto_tests_seam_relay(child_home, context) -> None:
    """Move a sandboxed run's suite events from its ephemeral home into the real journal.

    Search: core tests seam relay, sandbox suite events to the real journal, preserve envelope.

    The sandboxed child captured its journal target from its own fresh temp `HOME` (the wrapper
    swaps it before pytest starts), so its `tests.run` / `tests.memory` lines sit in a home the
    wrapper removes right after this call. They are re-appended to the REAL target — the one
    captured at configure (before the project-env drop), else resolved from the live launch
    environment — through the one journal API, preserving the event's time, session, project and
    MAIN-checkout cwd. The synthetic verdict is preserved too: an event the child marked synthetic
    stays synthetic even if the launching environment looks live (the explicit synthetic env is
    held for the append); a live child event is re-judged against the launch environment, so a
    card session's run lands marked, never as a person's live work. When an env override already
    pointed the child at a surviving target, the child journal holds nothing — nothing is moved.

    Args:
        child_home: the sandboxed run's ephemeral home, about to be removed.
        context: ``{'home': str, 'cwd': str}`` — the REAL home and the launch directory.
    """
    from clacoto.clacoto.clacoto_journal import (CLACOTO_JOURNAL_OFF_ENV,  # noqa: PLC0415
                                                 clacoto_journal_append, clacoto_journal_load)
    from clacoto_tools.config_.config_env import TOOL_USAGE_SYNTHETIC_ENV  # noqa: PLC0415
    if os.environ.get(CLACOTO_JOURNAL_OFF_ENV) == '1':
        return
    journal = _CLACOTO_TESTS_SEAM_JOURNAL
    if journal is None:                      # no configure (the wrapper CLI): the live environment
        home = (context or {}).get('home') or os.environ.get('HOME') or str(Path.home())
        journal = _clacoto_tests_seam_target(home)
    if not _clacoto_tests_seam_writable(journal, False):
        return                               # the D1 law: a relay inside a test never moves events
                                             # into the real journal (the sandboxed child stays
                                             # in its own home; the wrapper relays after the run)
    child_journal = _clacoto_tests_seam_target(child_home)
    if child_journal == journal:
        return                               # the child wrote to the surviving target itself
    before = os.getcwd()
    try:
        for event in clacoto_journal_load(path=str(child_journal)):
            kind = event.get('kind')
            payload = event.get('payload')
            if kind not in _CLACOTO_TESTS_SEAM_KINDS \
                    or not isinstance(payload, dict) or payload.get('truncated'):
                continue
            cwd = str(event.get('cwd') or '')
            if kind == 'tests.home_write':
                from clacoto.event_.event_core import event_core_note    # noqa: PLC0415
                event_core_note(kind, payload, project=str(event.get('project') or ''),
                                cwd=cwd, t=float(event.get('t') or 0) or None)
                continue
            synthetic = bool(event.get('synthetic'))
            held = os.environ.get(TOOL_USAGE_SYNTHETIC_ENV)
            try:
                if cwd and Path(cwd).is_dir():
                    os.chdir(cwd)            # the envelope's MAIN-checkout attribution stands
                if synthetic:
                    os.environ[TOOL_USAGE_SYNTHETIC_ENV] = '1'
                clacoto_journal_append(kind, payload, session=str(event.get('session') or ''),
                                       project=str(event.get('project') or ''),
                                       ts=float(event.get('t') or 0) or None, path=str(journal))
            finally:
                if synthetic:
                    if held is None:
                        os.environ.pop(TOOL_USAGE_SYNTHETIC_ENV, None)
                    else:
                        os.environ[TOOL_USAGE_SYNTHETIC_ENV] = held
                os.chdir(before)
    except Exception:                        # noqa: BLE001 — the relay must not break the wrapper
        pass


def clacoto_tests_seam_caches() -> tuple:
    """The core's process-lifetime caches for the per-test reset: `(dict, lru, singleton, ctx)` tables.

    Search: core cache table for the test reset, path keyed core caches declaration.

    Only already-imported modules are touched by the reset — these declarations never drag code into
    the process. A cache keyed by a path is a leak when the path is a `tmp_path` that is gone; the
    universal reset clears these after every test so the next test recomputes against its own cwd.

    Returns:
        tuple: `(dict_table, lru_table, singleton_table, contextvar_table)` in the shapes
        `tests_isolation_cache_reset` walks — `(module, attr)`, `(module, (attrs...))`,
        `(module, attr)`, `(module, attr[, value])` respectively; a dict entry may add a purge
        scope as its third element (`(module, attr, 'basetemp')` — a self-verifying cache keyed by
        tree paths: entries under the run's temp tree are purged, the rest survives); a contextvar
        entry names the reset value third, its declared default.
    """
    return (_CLACOTO_TESTS_SEAM_DICT_CACHES,
            _CLACOTO_TESTS_SEAM_LRU_CACHES,
            _CLACOTO_TESTS_SEAM_SINGLETON_CACHES,
            _CLACOTO_TESTS_SEAM_CONTEXTVAR_CACHES)


def clacoto_tests_seam_select(context) -> dict:
    """Answer the sandbox run planner with the `code_deps_tests` decision for the tree.

    Search: core tests seam select, code_deps_tests decision for the sandbox run plan.

    The universal wrapper (`tests_budget`) may not name a core module (rule 8), so it asks the
    seam which tests a change touches; this is the core's half of that answer: the selector runs
    over `context['root']` against `context['base']` and returns its decision dict as it stands
    (`mode`, `full`, `reasons`, `tests`, `test_files`, `base`). The import is lazy by design —
    discovering the subscription must stay cheap, the walk of the tree is paid only when a
    whole-suite run is actually about to start. An error propagates to the seam, which treats it
    as no answer; the run then stays the full suite it was asked for.

    Args:
        context: ``{'root': str, 'base': str}`` — the tree under test and the ref it stands on.

    Returns:
        dict: the selector's decision dict.
    """
    from clacoto.clacoto.code_.code_deps_tests import code_deps_tests_select  # noqa: PLC0415
    ctx = context or {}
    return code_deps_tests_select(ctx.get('root') or '.', base=ctx.get('base') or '')


def _clacoto_tests_seam_env_override() -> bool:
    """Whether an env override moved the journal target away from the default layout.

    Search: core tests seam env override, CLACOTO_JOURNAL_FILE present check.
    """
    from clacoto.clacoto.clacoto_journal import (CLACOTO_JOURNAL_DIR_ENV,  # noqa: PLC0415
                                                 CLACOTO_JOURNAL_FILE_ENV)
    return bool(os.environ.get(CLACOTO_JOURNAL_FILE_ENV)
                or os.environ.get(CLACOTO_JOURNAL_DIR_ENV))


def _clacoto_tests_seam_writable(journal, explicit: bool) -> bool:
    """Whether a seam event may land in this journal target right now — the D1 law.

    Search: seam write guard pytest phase, tests never write the real journal, setting event
    from a test stays out of the launch journal

    A test must never append to the real machine journal: the journal's own guard answers None
    during a test, but a seam write carries an EXPLICIT path (the target captured at launch), so
    it slips past that guard mid-test — the settings-card bug the tripwire now catches per test.
    The rule: outside a test phase write freely; inside one, a target the CALLER named for THIS
    call (a context `journal` — a scratch file) and any target that is not the captured launch
    default (an env override, a test-patched attribute pointing at a tmp file) stay writable;
    only the launch-default write is dropped.
    """
    if not os.environ.get('PYTEST_CURRENT_TEST'):
        return True                          # outside a test phase: the suite's own events stand
    if explicit:
        return True                          # the call named its own target
    return not _CLACOTO_TESTS_SEAM_LAUNCH_JOURNAL \
        or str(journal) != _CLACOTO_TESTS_SEAM_LAUNCH_JOURNAL


def _clacoto_tests_seam_target(home) -> Path:
    """The live journal segment for the launch home: the env overrides, else the default layout.

    Search: core tests seam journal target, suite run journal path from home.
    """
    from clacoto.clacoto.clacoto_journal import (CLACOTO_JOURNAL_DIR_ENV,  # noqa: PLC0415
                                                 CLACOTO_JOURNAL_FILE_ENV)
    override = os.environ.get(CLACOTO_JOURNAL_FILE_ENV)
    if override:
        return Path(override)
    folder = os.environ.get(CLACOTO_JOURNAL_DIR_ENV)
    base = Path(folder) if folder else Path(home) / '.cache' / 'clacoto' / 'journal'
    return base / 'events.jsonl'


def _clacoto_tests_seam_static_trees(context) -> None:
    """Declare the committed checkout trees static: their catalog memo lives for the worker.

    Search: core tests seam static trees, declare checkout root for the catalog memo,
    warm the layer inventory across tests

    The layer's checkout (the root `tool_catalog` itself inventories) and the launch directory
    of the suite are the trees a run does not edit between tests — the AST walk of each is
    seconds, and repeating it after every per-test cache reset is the suite's center of gravity
    (recon 19.12, §3). Once declared, the memo answers a repeat by `stat` marks only; an edit
    between tests still rebuilds, so the declaredness is a permission, not a stale answer.
    A test's own tmp tree is never declared here — its inventories stay a fresh walk every call,
    and the scoped reset purges anything a test declared itself under the run's basetemp.
    """
    from clacoto.tool_.tool_catalog import (  # noqa: PLC0415
        TOOL_CATALOG_ROOT, tool_catalog_static_add)
    tool_catalog_static_add(TOOL_CATALOG_ROOT)
    launch = (context or {}).get('cwd') or ''
    if launch:
        path = Path(launch)
        try:
            if path.is_dir() and path.resolve() != TOOL_CATALOG_ROOT:
                tool_catalog_static_add(path)     # a plugin suite: its own checkout is static too
        except OSError:
            pass


def _clacoto_tests_seam_main_root(cwd) -> Path:
    """The package root in the git MAIN checkout of the launch directory — the stats subject.

    Search: core tests seam main root, suite run worktree to main repo, plugin package main root.
    """
    try:
        from clacoto_tools.config_.config_root import config_root_package_main  # noqa: PLC0415
        return config_root_package_main(cwd, keep_clacoto_tools=False)
    except ImportError:
        # Older installed universal layer without the package resolver: keep the
        # pre-existing git-top/main-root answer for a single package.
        try:
            from clacoto_tools.config_.config_root import (  # noqa: PLC0415
                config_root_git, config_root_main_root)
            top = config_root_git(cwd, 'rev-parse', '--show-toplevel')
            return config_root_main_root(Path(top) if top else Path(cwd))
        except Exception:                    # noqa: BLE001 — a repo fact must not break the report
            return Path(cwd)
    except Exception:                        # noqa: BLE001 — a repo fact must not break the report
        return Path(cwd)


# The core's process-lifetime caches, keyed by paths or names: a test's `tmp_path` root must not live
# past the test. Declared here in the core (the owner of these modules); the universal reset merges
# them with its own universal caches and touches only already-imported modules — it never imports.
# A dict entry may carry a third element — the purge scope: `'basetemp'` marks a cache keyed by
# absolute tree paths, whose entries OUTSIDE the run's temp tree are self-verifying (the inventory
# memo re-checks its tree by `stat` marks on every hit) and survive the reset, while the entries
# under the basetemp — a test's own tree — go out. An entry without a scope is cleared whole.
_CLACOTO_TESTS_SEAM_DICT_CACHES = (
    ('clacoto.tool_.tool_find', '_ROOTS_SCAN'),
    ('clacoto.tool_.tool_find', '_PREPARED_CACHE'),
    ('clacoto.tool_.tool_find_semantic', '_SEMANTIC_INDEXES'),
    ('clacoto.tool_.recipe.tool_recipe_live', '_LIVE_FILE_NAMES'),
    ('clacoto.tool_.tool_stats_base', '_tool_stats_cwd_project_cache'),
    ('clacoto.tool_.tool_stats_base', '_tool_stats_session_cache'),
    ('clacoto.tool_.tool_find_memory', '_FP_MEMO'),
    ('clacoto.tool_.outcome.outcome_base', '_STORE_DIRS_CACHE'),
    ('clacoto.tool_.outcome.outcome_base', '_TRUSTED_LOAD_CACHE'),
    ('clacoto.tool_.outcome.outcome_base', '_CATALOG_MODULES_CACHE'),
    ('clacoto.tool_.recipe.tool_recipe_store', '_VIEW_MODMAP_CACHE'),
    ('clacoto.tool_.recipe.tool_recipe_candidates', '_CANDIDATE_RESOLVER_CACHE'),
    ('clacoto.tool_.tool_usage_decisions', '_DOC_DECL_CACHE'),
    ('clacoto.clacoto.clacoto_retro', '_CLACOTO_RETRO_CHANNELS_CACHE'),
    ('clacoto.tool_.tool_usage_session', '_TOOL_USAGE_SESSION_COUNTS_CACHE'),
    ('clacoto.tool_.tool_catalog', '_CATALOG_MEMO', 'basetemp'),
    ('clacoto.tool_.tool_find_roots', 'TOOL_FIND_ROOTS_SCAN'),
)
_CLACOTO_TESTS_SEAM_LRU_CACHES = (
    ('clacoto.tool_.tool_find', ('_stem', '_synonym_groups', '_ru_en_map', '_bin_runner',
                                 '_bin_runner_cached', '_expand_cached', '_kinship')),
    ('clacoto.tool_.tool_catalog', ('_module_name_helper',)),
    ('clacoto.tool_.tool_find_affinity', ('_imports', '_wraps')),
    ('clacoto.project.project_tools', ('_project_tools_scan',)),
    ('clacoto.tool_.tool_find_memory', ('tool_find_memory_code_version',)),
    ('clacoto.tool_.tool_collections', ('_tool_collections_discovered',)),
    ('clacoto.tool_.tool_find_roots', ('tool_find_roots_tools_layer',)),
)
# Process-wide ContextVars: the worker thread runs the whole suite in ONE context, so a value a
# test set is the NEXT test's starting value. The search-memory pair is exactly this hazard: the
# land failure of 20.12 saw an M4 test's merged ranking — its `learned:` row and its weight — ride
# into a later test's faked CLI card, because `tool_find_memory_rows` reads the var and the faked
# search never overwrites it. An entry names the value the reset puts back — each var's declared
# default; every test then stands in its own search context.
_CLACOTO_TESTS_SEAM_CONTEXTVAR_CACHES = (
    ('clacoto.tool_.tool_find_memory', '_LAST_RANK'),
    ('clacoto.tool_.tool_find_memory', '_CACHE_STATUS', 'miss'),
)
# Singletons cached by assignment (a path or None): reset to None so the next test recomputes
# against its own cwd instead of inheriting a dead tmp_path root.
_CLACOTO_TESTS_SEAM_SINGLETON_CACHES = (
    ('clacoto.tool_.recipe.tool_recipe_store', '_ROOT_CACHE'),
)
