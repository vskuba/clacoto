"""The universal seam the core subscribes to: suite events, core caches, the test selection.

Search: tests isolation universal seam, core subscription entry point, suite event recorder discovery,
Documentation: tests_isolation
checkout entry point fallback from pyproject, core cache declarations for the test reset.

The shared test isolation (`tests_.tests_isolation`) is a **universal tool** (rule 8): it must not
import the core. Yet the things it does are core concerns — writing the suite's `tests.run` /
`tests.memory` events into the unified journal, clearing the core's process-lifetime caches
between tests, and answering the run planner (`tests_budget`) with the test selection. This
module is the seam that inverts the arrow: the universal side defines the
contract and discovers subscribers; the **core subscribes** and does the core work. The universal
plugin never names a core module — it asks the seam.

The contract is an entry-point group, `clacoto.tests_seam`. A subscriber declares, in its own
`pyproject.toml`, an entry point whose value `module:attribute` resolves to a **subscription dict**
with any of these optional keys:

* ``configure(context)`` — called once at pytest configure, BEFORE the project-env drop and before
  any fixture swaps `HOME`; the core captures what it needs from the live launch environment here
  (the journal target resolved from the launch home and its env overrides). `context` carries
  ``home`` and ``cwd`` — the launch home and directory, as strings.
* ``record(kind, payload, context)`` — called by the controller at session finish for each suite
  event (`tests.run`, `tests.memory`), and by the run planner's slots setter for the machine
  setting (`tests.slots.set`); the core writes it to the journal. Failure-soft: a subscriber that
  raises never breaks the suite report. `context` may carry ``journal`` — an explicit target
  overriding the captured one (what a test passes; a live caller leaves it empty).
* ``relay(child_home, context)`` — called by the OS sandbox wrapper (`tests_sandbox`) after the
  sandboxed child exits, BEFORE its ephemeral home is removed. A sandboxed session captures its
  journal target from its own fresh temp `HOME`, so its suite events land in a home that is about
  to be deleted; the subscriber moves them into the real machine journal (the target captured at
  configure, else the live launch environment). `context` carries ``home`` (the REAL home the
  sandbox protects) and ``cwd`` (the launch directory). Failure-soft like the other hooks.
* ``caches`` — a ``(dict_table, lru_table, singleton_table[, contextvar_table])`` tuple declaring
  the core's process-lifetime caches for the per-test reset (the same shapes
  `tests_isolation_cache_reset` walks; the fourth table — ``(module, attr)`` ContextVars reset to
  their default — is optional, a subscriber may keep answering with the old triple). The universal
  side merges its own universal caches with these.
* ``select(context)`` — called by the sandbox wrapper's run planner (`tests_budget`) before a
  bare whole-suite pytest run: the core answers with its test-selection decision — a dict
  carrying ``tests`` (the affected test files), ``full``/``mode``, ``reasons``, ``test_files``
  and ``base`` — so the wrapper runs the selection instead of the suite without ever naming a
  core module. `context` carries ``root`` (the tree under test) and ``base`` (the default-branch
  ref the change stands against). The first subscriber with a dict answer wins; a subscriber
  that raises or answers nothing is no answer, and the run stays the full suite it was asked for.

Discovery has two channels, one owner (this module owns the group name and the contract):

1. **installed** — `importlib.metadata.entry_points(group=...)`, the standard channel;
2. **checkout** — the layer is not pip-installed in a source checkout, so metadata finds nothing;
   the seam then reads the entry-point declaration straight from the layer's own `pyproject.toml`
   (located from this file's place in the tree). The subscriber module name comes from that
   declaration — never hard-coded here — so the universal side still names no core module.

An absent subscriber degrades softly: no subscription, no journal write, no core caches cleared —
the isolation itself (temporary home, clean env, model guard) keeps working regardless.

Search: tests seam discover subscribers, tests seam configure context, tests seam emit event,
tests seam relay sandbox journal, tests seam caches merge, tests seam select decision,
entry point group clacoto.tests_seam.
"""
import importlib
import importlib.metadata

# The entry-point group the core subscribes to. One owner: this module declares it; the core's
# pyproject names it; no consumer hard-codes a subscriber module.
TESTS_SEAM_GROUP = 'clacoto.tests_seam'

# The discovered subscriptions, cached per process (discovery imports the subscriber modules once).
_TESTS_SEAM_SUBSCRIPTIONS = None
# The merged core cache triple, cached per process alongside the subscriptions.
_TESTS_SEAM_CACHES = None


def tests_seam_discover() -> list:
    """Every subscription dict the core (or any subscriber) declares for the seam; failure-soft.

    Search: discover tests seam subscribers, entry point subscription dicts, checkout pyproject fallback.

    The installed channel first (`importlib.metadata`); when it finds nothing — a source checkout,
    where the layer is not pip-installed — the layer's own `pyproject.toml` entry-point declaration
    is read instead. Each entry's `module:attribute` value is loaded through the standard
    `EntryPoint.load`; a value that is callable is called to produce the dict. A broken entry is
    skipped, never raised. The result is cached per process.

    Returns:
        list[dict]: the subscription dicts, in discovery order; empty when nothing subscribes.
    """
    global _TESTS_SEAM_SUBSCRIPTIONS
    if _TESTS_SEAM_SUBSCRIPTIONS is not None:
        return _TESTS_SEAM_SUBSCRIPTIONS
    points = _tests_seam_entry_points()
    subs = []
    for point in points:
        sub = _tests_seam_load(point)
        if isinstance(sub, dict):
            subs.append(sub)
    _TESTS_SEAM_SUBSCRIPTIONS = subs
    return subs


def tests_seam_configure(context) -> None:
    """Hand the launch context to every subscriber's `configure`, before the env drop; failure-soft.

    Search: tests seam configure subscribers, capture launch context before env drop.

    Args:
        context: ``{'home': str, 'cwd': str}`` — the launch home and directory.
    """
    for sub in tests_seam_discover():
        hook = sub.get('configure')
        if callable(hook):
            try:
                hook(context)
            except Exception:                # noqa: BLE001 — a subscriber must not break configure
                pass


def tests_seam_emit(kind, payload, context) -> None:
    """Hand one `tests.*` event to every subscriber's `record`; failure-soft, never breaks the run.

    Search: tests seam emit suite event, record tests run tests memory through subscribers,
    slots set event through the seam.

    Args:
        kind: the event kind (`tests.run`, `tests.memory`, `tests.slots.set`).
        payload: the event payload dict.
        context: ``{'home': str, 'cwd': str, 'journal': str}`` — the launch home and directory;
            `journal` (optional) names the explicit target for the write.
    """
    for sub in tests_seam_discover():
        hook = sub.get('record')
        if callable(hook):
            try:
                hook(kind, payload, context)
            except Exception:                # noqa: BLE001 — the journal must not break the suite
                pass


def tests_seam_relay(child_home, context) -> None:
    """Hand a finished sandboxed run's ephemeral home to every subscriber's `relay`; failure-soft.

    Search: tests seam relay sandbox child home, persist suite events before the fresh home dies.

    The OS sandbox gives the child a fresh temp `HOME` and removes it after the run; the suite
    events the child wrote into that home's journal would die with it. The wrapper calls this
    before the removal so the core subscriber can move them into the real machine journal.

    Args:
        child_home: the sandboxed run's ephemeral home, about to be removed.
        context: ``{'home': str, 'cwd': str}`` — the REAL home the sandbox protects and the
            launch directory.
    """
    for sub in tests_seam_discover():
        hook = sub.get('relay')
        if callable(hook):
            try:
                hook(child_home, context)
            except Exception:                # noqa: BLE001 — the relay must not break the wrapper
                pass


def tests_seam_caches() -> tuple:
    """The merged core cache declarations of every subscriber: `(dict, lru, singleton, ctx)` tables.

    Search: tests seam core caches, merge subscriber cache tables for the reset.

    Each subscriber's `caches` value is a triple `(dict_table, lru_table, singleton_table)` or the
    same plus a fourth `contextvar_table` — `(module, attr)` entries of process-wide ContextVars
    (a last-search ranking, a last-cache status) the reset puts back to their default. In the shapes
    `tests_isolation_cache_reset` walks. The tables are concatenated across subscribers; a
    subscriber without `caches` contributes nothing. Cached per process.

    Returns:
        tuple: four tuples of cache declarations, the contextvars empty when nobody declares them.
    """
    global _TESTS_SEAM_CACHES
    if _TESTS_SEAM_CACHES is not None:
        return _TESTS_SEAM_CACHES
    dict_table, lru_table, singleton_table, ctx_table = [], [], [], []
    for sub in tests_seam_discover():
        caches = sub.get('caches')
        if not isinstance(caches, (tuple, list)) or not 3 <= len(caches) <= 4:
            continue
        dict_table.extend(caches[0] or ())
        lru_table.extend(caches[1] or ())
        singleton_table.extend(caches[2] or ())
        ctx_table.extend(caches[3] or () if len(caches) > 3 else ())
    _TESTS_SEAM_CACHES = (tuple(dict_table), tuple(lru_table), tuple(singleton_table),
                          tuple(ctx_table))
    return _TESTS_SEAM_CACHES


def tests_seam_select(root, base='') -> dict:
    """Ask every subscriber's `select` for the test-selection decision; the first dict wins.

    Search: tests seam select decision, which tests a change touches without naming a core module.

    The sandbox run planner (`tests_budget`) calls this before a bare whole-suite pytest command:
    the core subscriber answers with its `code_deps_tests` decision dict, so the universal wrapper
    learns WHICH tests the change touches without naming a core module (rule 8). Any failure is
    soft: no subscriber, a raising hook or a non-dict answer all mean "no answer" — the caller
    keeps the run as the full suite it was asked for.

    Args:
        root: the tree under test (a repository root or a worktree).
        base: the default-branch ref the change stands against; empty — the working tree only.

    Returns:
        dict: the decision (`{'mode', 'full', 'reasons', 'tests', 'test_files', 'base', ...}`);
        empty when nothing can answer.
    """
    context = {'root': str(root), 'base': str(base or '')}
    for sub in tests_seam_discover():
        hook = sub.get('select')
        if callable(hook):
            try:
                got = hook(context)
            except Exception:                # noqa: BLE001 — a broken selector is no answer
                continue
            if isinstance(got, dict):
                return got
    return {}


def tests_seam_lints() -> dict:
    """The repository lints of every subscriber: name to a function of the root giving findings.

    Search: tests seam repository lints, lint functions offered to the test run.

    Returns:
        dict: `{'docs': callable(root) -> list of finding lines}`; the first owner of a name wins.
    """
    found = {}
    for sub in tests_seam_discover():
        lints = sub.get('lints')
        for name, lint in (lints.items() if isinstance(lints, dict) else ()):
            if callable(lint):
                found.setdefault(name, lint)
    return found


def _tests_seam_entry_points() -> list:
    """The seam's entry points: the installed metadata channel, else the checkout pyproject declaration.

    Search: tests seam entry points two channels, metadata then pyproject fallback.
    """
    try:
        points = list(importlib.metadata.entry_points(group=TESTS_SEAM_GROUP))
    except Exception:                        # noqa: BLE001 — no metadata backend: try the checkout
        points = []
    if points:
        return points
    return _tests_seam_checkout_points()


def _tests_seam_checkout_points() -> list:
    """Entry points read from the layer's own `pyproject.toml` — the checkout channel, failure-soft.

    Search: read entry points from pyproject in a checkout, layer checkout root by the sanctioned helper.

    The checkout root comes from `config_root_layer_checkout` (the package-root resolver, never a raw
    `parents[n]` climb — the wheel bug class the layer-root guard holds against); a wheel install
    answers None and the installed channel already covered it, so this is the source-checkout path
    only. `tomllib` is stdlib from 3.11; on 3.10 it is absent and the channel degrades softly (the
    isolation still works, the core subscription is simply not discovered).
    """
    from clacoto_tools.config_.config_root import config_root_layer_checkout  # noqa: PLC0415
    root = config_root_layer_checkout(__file__)
    if root is None:
        return []
    try:
        import tomllib
    except ImportError:                      # Python 3.10: no tomllib — degrade softly
        return []
    table = {}
    # In the monorepo the tools are a package of their own inside the repository of the core.
    for manifest in (root / 'pyproject.toml', root.parent / 'pyproject.toml'):
        try:
            data = tomllib.loads(manifest.read_text(encoding='utf-8'))
            table = data.get('project', {}).get('entry-points', {}).get(TESTS_SEAM_GROUP, {})
        except Exception:                    # noqa: BLE001 — a missing or broken manifest names no subscriber
            continue
        if table:
            break
    points = []
    for name, value in table.items():
        if isinstance(value, str) and ':' in value:
            points.append(importlib.metadata.EntryPoint(name=name, value=value, group=TESTS_SEAM_GROUP))
    return points


def _tests_seam_load(point):
    """Load one entry point to its subscription dict (calling a callable value); None on any failure.

    Search: load a tests seam entry point, subscription dict or callable.
    """
    try:
        value = point.load()
    except Exception:                        # noqa: BLE001 — a broken subscriber is skipped
        return None
    if callable(value):
        try:
            value = value()
        except Exception:                    # noqa: BLE001 — a broken factory is skipped
            return None
    return value if isinstance(value, dict) else None
