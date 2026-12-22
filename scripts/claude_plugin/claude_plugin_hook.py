"""
The entry point of every plugin hook: read stdin, decide "whether to call", call in one run.

The command for each event is written by `claude_plugin_hooks` into `hooks/hooks.json`; it is executed
by `hooks/hook.sh`, which reaches this file. Then — a single pass:

    stdin read             → whatever is decided, the pipe is not dropped
    not a Clacoto project  → silently 0 (the checkpoints must not make noise in foreign projects)
    the same hook in settings → silently 0 (the plugin is not deduplicated with settings.json)
    a retired group name   → silently 0 (the group route is gone; a stale settings entry runs nothing)
    event target           → `clacoto.clacoto.clacoto_hook <Event[:matcher]>`, the core dispatcher
    hook file              → the file itself, any interpreter (the hook is stdlib)
    `session`              → `claude_plugin_session` (SessionStart)

Return codes: a real block 2 passes as is; any own breakage
(failed to parse the input, python did not come up, the hook fell not on a block) — 0 and one line in
stderr. A plugin hook has no right to break the session: this is a foreign machine, where nobody waits for
a refusal from an unknown plugin.

The hook receiver will not see its own stdin — we read it whole and pass it to the second
process as is; the JSON parsing in the hook itself is unchanged by it.

Search: plugin hook entry point, whether to call the checkpoint, the plugin runs the core dispatcher
"""
import json
import os
import subprocess
import sys
from pathlib import Path

from claude_plugin.claude_plugin_launcher import (CLAUDE_PLUGIN_LAUNCHER_RETIRED_GROUPS,
                                                  CLAUDE_PLUGIN_ROOT,
                                                  claude_plugin_launcher_everywhere,
                                                  claude_plugin_launcher_hook_target,
                                                  claude_plugin_launcher_project,
                                                  claude_plugin_launcher_python,
                                                  claude_plugin_launcher_registered)
from claude_plugin.claude_plugin_venv import (claude_plugin_venv_degrade_say,
                                              claude_plugin_venv_ensure,
                                              claude_plugin_venv_python_is_plugin)

# What to run the hooks with: userConfig `python` (env `CLAUDE_PLUGIN_OPTION_PYTHON`); without it
# `claude_plugin_launcher_python` chooses, and it takes the project's .venv first — a foreign .venv
# without the layer's dependencies would silently turn the checkpoints off. The former env — deprecated support.
CLAUDE_PLUGIN_HOOK_PYTHON_OPTION_ENV = 'CLAUDE_PLUGIN_OPTION_PYTHON'
CLAUDE_PLUGIN_HOOK_PYTHON_ENV = 'CLACOTO_PLUGIN_PYTHON'


def claude_plugin_hook_main(arg: str, stdin=None) -> int:
    """One call of a plugin hook: parse the input, call what is needed, return the code.

    Search: plugin hook main, route one hook call, plugin hook return code 2 or 0

    Args:
        arg: the launcher argument — a core dispatcher event target, a hook path, or `session`.
        stdin: the stream with the hook's JSON input; empty — `sys.stdin.buffer`.

    Returns:
        int: 2 — a real cancellation, 0 — a pass (including "we could not manage it ourselves").
    """
    payload = stdin if isinstance(stdin, (bytes, bytearray)) else \
        (stdin or sys.stdin.buffer).read()
    try:
        return _route(arg, payload)
    except Exception as bad:                            # noqa: BLE001 — the session is not broken
        print(f'clacoto plugin hook skipped due to its own breakage: {bad}', file=sys.stderr)
        return 0


def _option_env(*names: str) -> str:
    """The first non-empty value from the listed envs; the order is from new to old."""
    for name in names:
        value = os.environ.get(name, '').strip()
        if value:
            try:
                from clacoto.clacoto.clacoto_alias import clacoto_alias_env_warn
            except ImportError:
                pass
            else:
                clacoto_alias_env_warn(name)   # the old name supplied the value
            return value
    return ''


# ------------------------------------------------------------------ internals

def _route(arg: str, payload: bytes) -> int:
    """Routing without exceptions on the caller side — everything is caught by `claude_plugin_hook_main`."""
    if arg == 'session':
        from claude_plugin.claude_plugin_session import claude_plugin_session_run
        return claude_plugin_session_run(payload)

    if arg in CLAUDE_PLUGIN_LAUNCHER_RETIRED_GROUPS:
        # The group route is retired: its dispatcher file is gone, so running a stale
        # settings.json entry of it would answer with the interpreter's own error code.
        return 0

    data = json.loads(payload.decode('utf-8', errors='replace') or '{}')
    cwd = str(data.get('cwd') or '') or None
    root = claude_plugin_launcher_project(cwd)
    if root is None:                                  # a foreign project — the checkpoints stay silent
        if not claude_plugin_launcher_everywhere():
            return 0                                  # …unless the owner asked for everywhere
        root = Path(cwd or Path.cwd())
    if claude_plugin_launcher_registered(root, arg):  # the hook is already called from settings.json
        return 0

    # An event target — the core dispatcher's turn: its table, not this file, knows the checks.
    event = arg if claude_plugin_launcher_hook_target(arg) else ''
    target = str(CLAUDE_PLUGIN_ROOT / arg)
    # A checkpoint without dependencies has nothing to do: the layer import and dotenv are the launch condition.
    own = _option_env(CLAUDE_PLUGIN_HOOK_PYTHON_OPTION_ENV, CLAUDE_PLUGIN_HOOK_PYTHON_ENV)
    py = own if own and os.access(own, os.X_OK) else \
        claude_plugin_launcher_python(root, need_deps=bool(event))
    if not py:                                          # no venv — the checkpoint has no way to work
        return 0
    # The plugin venv must match this plugin version before any hook uses it; hooks never crash on
    # a behind venv — one clear line with the fix hint, and the call is skipped.
    venv = claude_plugin_venv_ensure()
    if venv.get('action') == 'newer' or (
            not venv.get('ok') and venv.get('action') not in ('current', 'absent')):
        if venv.get('line'):
            print(venv['line'], file=sys.stderr)
    if not venv.get('ok') and venv.get('action') not in ('current', 'absent'):
        if claude_plugin_venv_python_is_plugin(py):
            return 0
    argv = ([py, '-m', 'clacoto.clacoto.clacoto_hook', event] if event else [py, target])
    env = {**os.environ, 'CLACOTO_PATH_ROOT': str(CLAUDE_PLUGIN_ROOT)}
    done = subprocess.run(argv, input=payload, env=env, stderr=subprocess.PIPE)
    code = done.returncode
    err = getattr(done, 'stderr', '') or ''
    if isinstance(err, bytes):
        err = err.decode('utf-8', errors='replace')
    if code == 0:
        if err:                                       # keep the child's diagnostics (timing, warnings)
            sys.stderr.write(err if err.endswith('\n') else err + '\n')
        return 0
    if code == 2:
        if err:
            sys.stderr.write(err if err.endswith('\n') else err + '\n')
        return 2                                      # a real block — pass as is
    if code:
        if ('ModuleNotFoundError' in err or 'ImportError' in err) and (
                'clacoto_tools' in err or 'clacoto.text_' in err):
            line = claude_plugin_venv_degrade_say(detail='the interpreter cannot import clacoto_tools')
            if line:
                print(line, file=sys.stderr)
        else:
            if err:
                sys.stderr.write(err if err.endswith('\n') else err + '\n')
            print(f'clacoto hook finished with an error (code {code}), the call skipped',
                  file=sys.stderr)
    return 0

if __name__ == '__main__':
    sys.exit(claude_plugin_hook_main(sys.argv[1] if len(sys.argv) > 1 else ''))
