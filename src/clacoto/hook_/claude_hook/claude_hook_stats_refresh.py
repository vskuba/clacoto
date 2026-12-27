"""`UserPromptSubmit` record: keep the cached stats report fresh without holding the prompt.

The base refreshes its own report — no external timer. On every prompt this check stats the age
of `~/.cache/clacoto/report/stats.json` (one `stat` in the common case, about a millisecond);
when the model is older than an hour and no fresh refresh lock stands, it spawns a DETACHED
low-priority `python -m clacoto.tool_.tool_stats --refresh --quiet` and answers at once. The
machinery — paths, TTL, lock, spawn — lives in `clacoto.clacoto.clacoto_stats_cache` (stdlib-only
at import, so the check stays cheap); the heavy recollection runs in the spawned child, never in
the hook. A `record` in the dispatcher's table: it speaks nothing and is never skipped.

    echo '{"hook_event_name":"UserPromptSubmit","prompt":"hello","cwd":"/proj"}' \\
      | PYTHONPATH=src:. python3 src/clacoto/hook_/claude_hook/claude_hook_stats_refresh.py

Search: stats report self refresh on prompt, cheap record check detached refresh spawn
Documentation: claude_hook_side_hooks
"""

HOOK = {'event': 'UserPromptSubmit', 'matcher': '', 'kind': 'show', 'budget_ms': 100}


def claude_hook_stats_refresh(event: dict) -> dict:
    """Refresh the cached stats report when it went stale; the answer is always silent.

    The tick is one `stat` when the report is fresh, a detached spawn when it is not — it never
    waits for the recollection and never holds the prompt. Probe runs, pytest and the explicit
    off switch (`CLACOTO_STATS_REFRESH=0`) skip the spawn inside the tick.

    Search: stats refresh tick answer, silent record check on prompt

    Args:
        event: the hook input — unread: the refresh is machine-wide, not about this prompt.

    Returns:
        dict: always `{}` — a record speaks nothing.
    """
    from clacoto.clacoto import clacoto_stats_cache    # the core: at call time

    try:
        due = clacoto_stats_cache.clacoto_stats_cache_due()
        allowed = due and clacoto_stats_cache.clacoto_stats_cache_spawn_allowed()
    except Exception:                                   # noqa: BLE001 — the tick decides itself
        allowed = False
    answer = clacoto_stats_cache.clacoto_stats_cache_tick()
    if allowed:
        try:
            from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widget_stage
            clacoto_hook_widget_stage(
                'clacoto.hook_.claude_hook.claude_hook_stats_refresh',
                'stats refresh started')
        except Exception:
            pass
    return answer


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    import os                                                      # noqa: E402 — stdlib, and only for the shim
    if __package__ in (None, ''):         # started by its path: lay the floors of the checkout
        layer_root = str(Path(__file__).resolve().parents[4])
        sys.path.insert(0, layer_root)    # the layer root, when no launcher laid it
        sys.path.insert(0, layer_root + '/src')    # the core package floor
        sys.path.insert(0, layer_root + '/scripts')    # the plugin package floor
        os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)         # the base root around the installed tools
    import clacoto_tools.path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_tools.path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_stats_refresh, HOOK))
