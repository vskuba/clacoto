"""The cached stats report's self-refresh: stable paths, the age check, the lock and the detached spawn.

Search: stats report cache paths, stats refresh due check, stats refresh lock file,
detached low priority stats refresh spawn, cheap UserPromptSubmit refresh tick.
Documentation: clacoto_report

The base keeps ONE machine-wide report current without an external timer: `tool_.tool_stats`
writes `~/.cache/clacoto/report/stats.html` + `stats.json` (the model), and a `record` check of
the hook dispatcher (`claude_hook_stats_refresh`, the `UserPromptSubmit` row) calls
`clacoto_stats_cache_tick` on every prompt. The tick is two `stat` calls in the common case (the model
is younger than an hour): it answers at once and never holds the prompt. When the model is older
than `CLACOTO_STATS_CACHE_TTL_S` and no fresh lock stands, it spawns a DETACHED low-priority
`python -m clacoto.tool_.tool_stats --refresh --quiet` (nice, a new session, stdin from /dev/null,
stdout/stderr into a small `refresh.log`) and returns immediately; the child recollects, rewrites
the stable outputs and releases the lock. A lock older than `CLACOTO_STATS_LOCK_STALE_S` is a
crashed refresher's — the next tick may take it over.

This module is stdlib-only at import on purpose: the tick runs on every prompt, so importing it
must cost about a millisecond, not the whole `tool_stats` collection chain. The common case (a
fresh model) is two `stat` calls and an immediate answer — no registry import, no spawn. Only the rare
stale branch reads the env registry (for the probe mark) and spawns. The heavy work lives in the
spawned child. `tool_.tool_stats` reads the paths and the TTL from here — one owner.

Guards (the spawn never happens under them): `CLACOTO_STATS_REFRESH=0` — the explicit off switch;
`CLACOTO_USAGE_PROBE=1` — a probe/smoke/deploy check, not a person's prompt; `PYTEST_CURRENT_TEST`
— a test run (a test that wants the spawn calls `clacoto_stats_cache_spawn` directly).

Privacy: the lock carries a pid and a timestamp, the log carries the child's own output — no
prompt text, no command bodies.
"""
import os
import sys
import time

from clacoto.clacoto.clacoto_background import (clacoto_background_lock_acquire,
                                                clacoto_background_lock_own,
                                               clacoto_background_lock_fresh,
                                               clacoto_background_lock_release,
                                               clacoto_background_spawn)

# The stable machine-wide report folder: stats.html, stats.json, about.html, the lock and the log.
CLACOTO_STATS_CACHE_DIR = '~/.cache/clacoto/report'
# Explicit override of that folder: a preview/test dashboard process uses its own state dir.
CLACOTO_STATS_CACHE_DIR_ENV = 'CLACOTO_STATS_CACHE_DIR'
# The model's freshness window: older than this, `cct stats` recomputes and the tick may spawn.
CLACOTO_STATS_CACHE_TTL_S = 3600
# The mark a release writes into its environment: a model older than it belongs to the last release.
CLACOTO_STATS_RELEASE_FILE = '.clacoto-release.json'
# A lock older than this is a crashed refresher's — the next tick takes it over.
CLACOTO_STATS_LOCK_STALE_S = 900
# The explicit off switch of the self-refresh (the spawn; the age check stays readable).
CLACOTO_STATS_REFRESH_ENV = 'CLACOTO_STATS_REFRESH'
# The spawned refresher's niceness: it recomputes in the background, a person's work comes first.
CLACOTO_STATS_REFRESH_NICE = 10
# The page re-reads itself on this period (the layout's meta refresh), seconds.
CLACOTO_STATS_PAGE_REFRESH_S = 900


def clacoto_stats_cache_dir() -> str:
    """The stable report folder, `~` expanded at call time (a test's temporary home is honored).

    Search: stats report cache directory, stable report folder path, cache directory override

    `CLACOTO_STATS_CACHE_DIR` overrides the default folder, so a preview or test server can
    keep its report cache away from the live machine-wide one.

    Returns:
        str: the absolute folder path; it may not exist yet — the writer creates it.
    """
    override = str(os.environ.get(CLACOTO_STATS_CACHE_DIR_ENV, '') or '').strip()
    if override:
        return os.path.abspath(os.path.expandvars(os.path.expanduser(override)))
    return os.path.abspath(os.path.expanduser(CLACOTO_STATS_CACHE_DIR))


def clacoto_report_dir(*parts: str) -> str:
    """A path inside the machine-wide report folder, `~` expanded at call time.

    Search: report directory path inside the cache, a path under the clacoto report folder

    The owner of `~/.cache/clacoto/report` hands out its paths through this — a consumer asks for
    the folder or a file inside it and never spells the cache root out. `clacoto_stats_cache_dir()`
    is the folder itself; `clacoto_report_dir('stats.json')` is a file inside it.

    Args:
        *parts: folder or file names joined under the report folder; empty — the folder itself.

    Returns:
        str: the absolute path; it may not exist yet — the writer creates it.
    """
    return os.path.join(clacoto_stats_cache_dir(), *parts)


def clacoto_stats_cache_paths() -> tuple:
    """The three stable paths: `(stats.html, stats.json, stats.lock)` inside the cache folder.

    Search: stats html json lock paths, stable report file paths

    Returns:
        tuple[str, str, str]: the HTML page, the model JSON, the refresh lock — absolute paths.
    """
    folder = clacoto_stats_cache_dir()
    return (os.path.join(folder, 'stats.html'), os.path.join(folder, 'stats.json'),
            os.path.join(folder, 'stats.lock'))


def clacoto_stats_cache_fresh(now: float = 0.0) -> bool:
    """Whether the cached model is younger than the TTL and than the release that reads it.

    Search: is the stats cache fresh, stats json age check, model of the previous release is stale

    A model collected before the running environment was released misses what the new release
    adds, so the first reader after a release collects it again. Two `stat` calls, no read.

    Args:
        now: "now" in epoch seconds; 0 — `time.time()` (tests substitute their own).

    Returns:
        bool: True — a fresh model stands; False — missing, older than the TTL or than the release.
    """
    now = float(now or time.time())
    try:
        st = os.stat(clacoto_stats_cache_paths()[1])
    except OSError:
        return False
    return st.st_mtime >= clacoto_stats_cache_released_t() and now - st.st_mtime <= CLACOTO_STATS_CACHE_TTL_S


def clacoto_stats_cache_released_t() -> float:
    """When the running environment was released: what was computed before that is stale.

    Search: release time of the running environment, computed before the release is stale

    Returns:
        float: epoch seconds; 0 — not a released environment, the age of a result decides alone.
    """
    try:
        return os.stat(os.path.join(sys.prefix, CLACOTO_STATS_RELEASE_FILE)).st_mtime
    except OSError:
        return 0.0


def clacoto_stats_cache_lock_fresh(now: float = 0.0) -> bool:
    """Whether a refresh lock stands and is younger than the stale window — one `stat`.

    Search: is the stats refresh lock fresh, stats lock age check

    Args:
        now: "now" in epoch seconds; 0 — `time.time()`.

    Returns:
        bool: True — a refresher is at work (or was, within the stale window); False — no lock
        or a stale one (past the window, or its process is gone: takeable at once).
    """
    now = float(now or time.time())
    return clacoto_background_lock_fresh(clacoto_stats_cache_paths()[2],
                                         CLACOTO_STATS_LOCK_STALE_S, now, check_pid=True)


def clacoto_stats_cache_due(now: float = 0.0) -> bool:
    """Whether a background refresh is wanted: the model is stale and no fresh lock stands.

    Search: stats refresh due check, should the stats report refresh

    The common case is two `stat` calls (a fresh model — not due); a stale model adds the lock's `stat`.
    A missing model is due — the first prompt builds the report.

    Args:
        now: "now" in epoch seconds; 0 — `time.time()`.

    Returns:
        bool: True — spawn a refresher; False — leave the report alone.
    """
    now = float(now or time.time())
    if clacoto_stats_cache_fresh(now):
        return False
    return not clacoto_stats_cache_lock_fresh(now)


def clacoto_stats_cache_lock_acquire(now: float = 0.0) -> bool:
    """Take the refresh lock atomically (`O_CREAT|O_EXCL`); a fresh lock held by another — False.

    Search: acquire the stats refresh lock, atomic lock creation

    A stale lock (older than the stale window, or of a process that is gone) is unlinked and
    retaken. The lock carries this process's pid and the timestamp; the spawn rewrote it with
    the child's pid, so the child owns it and releases it at the end.

    Args:
        now: "now" in epoch seconds; 0 — `time.time()`.

    Returns:
        bool: True — the lock is ours; False — another refresher holds it (or the folder is
        unwritable — the refresh simply does not happen, never an exception).
    """
    return clacoto_background_lock_acquire(clacoto_stats_cache_paths()[2],
                                           CLACOTO_STATS_LOCK_STALE_S, now, check_pid=True)


def clacoto_stats_cache_lock_own() -> bool:
    """Whether the refresh lock was handed over to this process by the spawn.

    Search: does this refresher own the stats lock, stats lock handed over by the spawn

    Returns:
        bool: True — the lock carries this process's pid, so there is nobody to wait for.
    """
    return clacoto_background_lock_own(clacoto_stats_cache_paths()[2])


def clacoto_stats_cache_lock_release() -> None:
    """Release the refresh lock when this process owns it (or it went stale); failure-soft.

    Search: release the stats refresh lock, remove the stats lock file

    The pid in the lock names the owner: the spawned child (the spawn wrote its pid) or the
    manual `--refresh` that took the lock. A foreign fresh lock is left alone — its owner is
    still at work. A stale lock is dropped anyway: its owner is gone.
    """
    clacoto_background_lock_release(clacoto_stats_cache_paths()[2],
                                    CLACOTO_STATS_LOCK_STALE_S, check_pid=True)


def clacoto_stats_cache_spawn() -> bool:
    """Spawn the detached low-priority refresher; the lock must be taken first (or is taken here).

    Search: spawn the detached stats refresh, background stats recompute process

    The child is `python -m clacoto.tool_.tool_stats --refresh --quiet`: a new session
    (`start_new_session` — it outlives the hook), niceness +10, stdin from /dev/null, stdout and
    stderr appended to the small `refresh.log` beside the report. The layer's own places go on
    the child's `PYTHONPATH` (the package dir and the checkout root), so the spawn works from a
    checkout and from an installed wheel alike. The plugin's released environment, when there is one, runs its own code instead:
    an open session keeps an older plugin copy, and its report would replace the new one. The lock is rewritten with the child's pid — the
    child owns it and releases it when the refresh lands. A spawn failure releases the lock.

    Returns:
        bool: True — a refresher was spawned; False — a fresh lock stands or the spawn failed.
    """
    if not clacoto_stats_cache_lock_acquire():
        return False
    here = os.path.realpath(__file__)
    package_dir = os.path.dirname(os.path.dirname(os.path.dirname(here)))   # the dir holding `clacoto`
    root = os.path.dirname(package_dir)                 # the checkout root (hooks floor, docs)
    env = dict(os.environ)
    old = [p for p in env.get('PYTHONPATH', '').split(os.pathsep) if p]
    live = _clacoto_stats_cache_live_python(env)
    python = live or sys.executable
    if live or clacoto_stats_cache_released_t():
        # the released environment holds its own code: a session with an older plugin copy adds nothing of it
        env['PYTHONPATH'] = os.pathsep.join(
            p for p in old if os.path.commonpath([os.path.realpath(p), root]) != root)
        env.pop('CLACOTO_PATH_ROOT', None)
    else:
        env['PYTHONPATH'] = os.pathsep.join([package_dir, root] + old)
    env.pop('PYTEST_CURRENT_TEST', None)
    folder = clacoto_stats_cache_dir()
    return clacoto_background_spawn(
        [python, '-m', 'clacoto.tool_.tool_stats', '--refresh', '--quiet'],
        clacoto_stats_cache_paths()[2], os.path.join(folder, 'refresh.log'),
        env=env, cwd=os.getcwd(), preexec_fn=_clacoto_stats_cache_nice)


def clacoto_stats_cache_spawn_allowed() -> bool:
    """Whether an automatic refresh may spawn a detached refresher right now.

    Search: stats refresh spawn guards, may the background refresher spawn, pytest probe off switch

    The one owner of the three spawn guards, shared by the prompt tick and the recipe-save
    courtesy refresh: the explicit off switch `CLACOTO_STATS_REFRESH=0`, a pytest run
    (`PYTEST_CURRENT_TEST` — a test must never leave a detached child behind: it outlives the
    run and stays charged to the suite's memory cgroup), and the probe mark
    (`CLACOTO_USAGE_PROBE=1` — a smoke/deploy/verification run, not a person's prompt). A direct
    `clacoto_stats_cache_spawn` call (the spawn's own tests) is not weighed here — the guards
    belong to the automatic callers, not to the mechanism.

    Returns:
        bool: True — a person's prompt may spawn; False — a guard holds the spawn.
    """
    if os.environ.get(CLACOTO_STATS_REFRESH_ENV) == '0':
        return False
    if 'PYTEST_CURRENT_TEST' in os.environ:
        return False
    from clacoto_tools.config_.config_env import TOOL_USAGE_PROBE_ENV   # the rare stale branch only
    return os.environ.get(TOOL_USAGE_PROBE_ENV) != '1'


def clacoto_stats_cache_tick() -> dict:
    """The cheap `record` check of one prompt: refresh when due, answer at once, never hold the turn.

    Search: stats refresh tick on prompt, cheap record check self refresh

    The common case is two `stat` calls (a fresh model — not due) and an immediate `{}`: no registry
    import, no spawn, about a millisecond end to end. Only when the model is stale does the tick
    weigh the spawn guards (`clacoto_stats_cache_spawn_allowed`) and then spawn. Whatever happens,
    the answer is `{}`: a record speaks nothing, and a stumble here must never break the prompt.

    Returns:
        dict: always `{}` — the dispatcher merges nothing from this check.
    """
    try:
        if not clacoto_stats_cache_due():
            return {}                                       # the common case: one stat, no spawn
        if not clacoto_stats_cache_spawn_allowed():
            return {}
        clacoto_stats_cache_spawn()
    except Exception:                                       # noqa: BLE001 — the prompt goes on
        pass
    return {}


def _clacoto_stats_cache_live_python(env: dict) -> str:
    """The python of the released environment, or ''. A hook is told its folder; a command in a terminal is not
    and looks in the usual place: a project's own environment knows no add-ons, and its report loses their pages."""
    home = os.path.join(os.path.expanduser('~'), '.claude', 'plugins', 'data', 'clacoto-clacoto')
    for folder in (env.get('CLAUDE_PLUGIN_DATA', ''), home):
        python = os.path.join(folder, 'venvs', 'current', 'bin', 'python')
        if os.path.isabs(python) and os.path.exists(python):
            return python
    return ''


def _clacoto_stats_cache_nice() -> None:
    """The child's preexec: lower its priority — the background refresh yields to the person's work.

    A hook is one process of one thread, so `preexec_fn` is safe here (the subprocess docs'
    threading warning does not apply to the dispatcher).
    """
    os.nice(CLACOTO_STATS_REFRESH_NICE)
