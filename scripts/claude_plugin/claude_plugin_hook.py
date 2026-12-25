"""
The entry point of every plugin hook: read stdin, decide "whether to call", call in one run.

The command for each event is written by `claude_plugin_hooks` into `hooks/hooks.json`; it is executed
by `hooks/hook.sh`, which reaches this file. Then — a single pass:

    stdin read             → whatever is decided, the pipe is not dropped
    not a Clacoto project  → silently 0 (the checkpoints must not make noise in foreign projects)
    the same hook in settings → silently 0 (the plugin is not deduplicated with settings.json)
    a retired group name   → silently 0 (the group route is gone; a stale settings entry runs nothing)
    `every:<Event>`        → the checks of the core and of every add-on (`clacoto_hook_event`),
                             in this very process when it already runs the right interpreter;
                             at SessionStart the hint of `claude_plugin_session` comes first
    event target           → `clacoto.clacoto.clacoto_hook <Event[:matcher]>`, one row of the core
    hook file              → the file itself, any interpreter (the hook is stdlib)
    `session`              → `claude_plugin_session` (SessionStart)

Return codes: a real block 2 passes as is; any own breakage
(failed to parse the input, python did not come up, the hook fell not on a block) — 0 and one line in
stderr. A plugin hook has no right to break the session: this is a foreign machine, where nobody waits for
a refusal from an unknown plugin.

The hook receiver will not see its own stdin — we read it whole and pass it to the second
process as is; the JSON parsing in the hook itself is unchanged by it.

Search: plugin hook entry point, whether to call the checkpoint, the plugin runs the core dispatcher
Documentation: claude_plugin_runtime
"""
import json
import os
import subprocess
import sys
from pathlib import Path

from claude_plugin.claude_plugin_launcher import (CLAUDE_PLUGIN_LAUNCHER_EVERY,
                                                  CLAUDE_PLUGIN_LAUNCHER_RETIRED_GROUPS,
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
    if arg.startswith(CLAUDE_PLUGIN_LAUNCHER_EVERY):
        return _route_every(arg, payload, data)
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
    py = _python_of(root, need_deps=bool(event))
    if not py or not _venv_answers(py):
        return 0
    argv = ([py, '-m', 'clacoto.clacoto.clacoto_hook', event] if event else [py, target])
    return _child_run(argv, payload)[0]


def _route_every(arg: str, payload: bytes, data: dict) -> int:
    """A whole event: one answer out of the session hint, the checks of the core and of the add-ons."""
    event = arg[len(CLAUDE_PLUGIN_LAUNCHER_EVERY):]
    cwd = str(data.get('cwd') or '') or None
    said = ''
    if event == 'SessionStart':
        from claude_plugin.claude_plugin_session import claude_plugin_session_say
        try:
            said = claude_plugin_session_say(cwd, data)
        except Exception:                               # noqa: BLE001 — the checks still run
            said = ''
    root = claude_plugin_launcher_project(cwd)
    if root is None and claude_plugin_launcher_everywhere():
        root = Path(cwd or Path.cwd())
    py = _python_of(root, need_deps=True, whole_event=True) if root is not None else ''
    answer = _every_answer(py, event, payload, data, root) if py else {}
    if said:
        specific = answer.setdefault('hookSpecificOutput', {'hookEventName': event})
        specific['additionalContext'] = '\n'.join(
            one for one in (said, specific.get('additionalContext')) if one)
    if answer:
        print(json.dumps(answer, ensure_ascii=False))
    return 0


def _every_answer(py: str, event: str, payload: bytes, data: dict, root) -> dict:
    """The answer object of all checks: from this process, or from one child of another interpreter."""
    if Path(py).parent.parent.resolve() == Path(sys.prefix).resolve():
        try:
            from clacoto.clacoto.clacoto_hook_event import clacoto_hook_event_run
        except ImportError as bad:
            line = claude_plugin_venv_degrade_say(detail=f'the interpreter cannot import the core: {bad}')
            if line:
                print(line, file=sys.stderr)
            return {}
        return clacoto_hook_event_run(event, data, str(root))
    code, out = _child_run([py, '-m', 'clacoto.clacoto.clacoto_hook',
                            CLAUDE_PLUGIN_LAUNCHER_EVERY + event, f'--project={root}'],
                           payload, stdout=subprocess.PIPE)
    try:
        answer = json.loads(out or b'{}') if code == 0 else {}
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def _python_of(root, need_deps: bool, whole_event: bool = False) -> str:
    """The interpreter of the checks; '' — there is no venv, the checkpoint has no way to work."""
    # A checkpoint without dependencies has nothing to do: the layer import and dotenv are the launch condition.
    # Explicit overrides (userConfig python, env) always win; a whole event then takes the
    # plugin environment, where the add-ons live, before the project's `.venv`.
    own = _option_env(CLAUDE_PLUGIN_HOOK_PYTHON_OPTION_ENV, CLAUDE_PLUGIN_HOOK_PYTHON_ENV)
    return own if own and os.access(own, os.X_OK) else \
        claude_plugin_launcher_python(root, need_deps=need_deps, whole_event=whole_event)


def _venv_answers(py: str) -> bool:
    """Whether the checks may run by `py`: False only for a broken venv of the plugin itself.

    A whole event does not ask: comparing the venv with the plugin reads every tool file, that is the
    business of the session start, and an interpreter without the core says so at the import.
    """
    # The plugin venv answer never costs the hook a wait: a working venv is used at once (a
    # different stamp just says the update command once), a broken one says the fix hint.
    venv = claude_plugin_venv_ensure()
    if venv.get('line'):
        print(venv['line'], file=sys.stderr)
    if not venv.get('ok') and venv.get('action') not in ('current', 'absent'):
        return not claude_plugin_venv_python_is_plugin(py)
    return True


def _child_run(argv: list, payload: bytes, stdout=None) -> tuple:
    """Run the checks in a child: `(2 for a real block, else 0; its stdout)`."""
    env = {**os.environ, 'CLACOTO_PATH_ROOT': str(CLAUDE_PLUGIN_ROOT)}
    done = subprocess.run(argv, input=payload, env=env, stdout=stdout, stderr=subprocess.PIPE)
    code, out = done.returncode, getattr(done, 'stdout', None)
    err = getattr(done, 'stderr', '') or ''
    if isinstance(err, bytes):
        err = err.decode('utf-8', errors='replace')
    if code not in (0, 2) and ('ModuleNotFoundError' in err or 'ImportError' in err) and (
            'clacoto_tools' in err or 'clacoto.text_' in err):
        line = claude_plugin_venv_degrade_say(detail='the interpreter cannot import clacoto_tools')
        if line:
            print(line, file=sys.stderr)
        return 0, out
    if err:                                           # keep the child's diagnostics (timing, warnings)
        sys.stderr.write(err if err.endswith('\n') else err + '\n')
    if code == 2:
        return 2, out                                 # a real block — pass as is
    if code:
        print(f'clacoto hook finished with an error (code {code}), the call skipped',
              file=sys.stderr)
    return 0, out


if __name__ == '__main__':
    sys.exit(claude_plugin_hook_main(sys.argv[1] if len(sys.argv) > 1 else ''))
