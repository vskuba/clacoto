"""
The smoke check of the layer's live entry points: the layer is called the way the world calls it.

    python -m clacoto.deploy_.deploy_smoke            # the checkout is the current directory
    python -m clacoto.deploy_.deploy_smoke /path/to/checkout

## ⚠⚠ Why this check exists when a suite exists

The suite imports modules one by one — it proves each piece imports, not that the layer is
**called from outside**: `bin/cct` from a synthetic project, the plugin hooks with a JSON
event on stdin. Two regressions passed the full suite and were pushed precisely in the way
the layer is called, not in the modules: `bin/cct` on the old `tools/` layout asked for
`project.project_tools` (a rename away from the real package name), and a module-level
`__getattr__` shim in a table module never served the module's own global lookups (that
table graduated into an extension plugin, which ships its own smoke probe). A smoke check
runs the entry points the way outside callers run them — in a subprocess, with a clean
environment and a timeout.

## What runs, and where

Every probe is a subprocess with a timeout, from a fresh temp dir under a `/tmp`-like `TMPDIR`,
with a clean environment (`PYTHONPATH`, `PYTEST_CURRENT_TEST`, `CLACOTO_*` and the session-id
names dropped, the test model guard always set to `1` (a probe never spawns the shared
encoder), the probe mark `CLACOTO_USAGE_PROBE=1` set — a probe sets what it needs itself and is not attributed to the
human's session), inside a total budget of 120 seconds:

| Probe                | What it pins                                                          |
|----------------------|-----------------------------------------------------------------------|
| `cct_new_layout_*`   | `bin/cct find`/`list` in a synthetic project with `.clacoto/core` → the checkout |
| `cct_old_layout`     | `bin/cct list` reaches the old `tools/dev/project_` stub (the marker prints) |
| `cct_no_project`     | `bin/cct find` from a dir with no markers — straight, and via a `~/.local/bin/cct` symlink |
| `cct_pip_entry`      | `bin/cct` in a pip project execs its `.venv/bin/cct`, args and cwd through |
| `cct_pip_nested`     | a pip project under a submodule checkout — no climb to the outer one |
| `hooks_*`            | `hooks/hook.sh` for a PreToolUse Bash and Write event, JSON on stdin  |
| `imports`            | every `src/clacoto/<pkg>` imports — one subprocess, failures collected |
| `plugin_installed`   | the copy installed under the Claude home is not a stale commit of this repo (a plugin repo only) |

⚠ Interpreter: the probes run under the interpreter of the process that calls the check
(`sys.executable` — the check's own).

## How it answers

The check applies when the pushed repository IS the clacoto layer (structural signs:
`src/clacoto/cct.py` and `src/clacoto/hook_/claude_hook`) or a Claude Code plugin repo (`.claude-plugin/`
`plugin.json`). A layer root runs the probes above; a plugin root runs `plugin_installed` — the
day an add-on's command ran from a stale plugin copy went unnoticed because nothing ever compared the
installed commit with the repo's. Elsewhere the check is skipped with a note, like the other
checks skip what is missing. Each failing probe is one `stop` finding with the command and the
last lines of its stderr — the layer does not leave with a broken entry point. A probe left
without time is a `look` note: the budget is a promise to the caller, not a layer failure.

Search: smoke check entry points; live entry points before a layer push; smoke the cct and hook call sites.
Documentation: deploy_precheck
"""
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time

from pathlib import Path

from clacoto.deploy_.deploy_plugin import deploy_plugin_installed_stale

# The check name and the strictness level — the same shape the precheck findings use, so the
# report of the check and of the standalone CLI are the same text.
DEPLOY_SMOKE_CHECK = 'smoke'
DEPLOY_SMOKE_STOP = 'stop'

# The whole smoke is generous for a loaded machine, with two slow probes still fitting.
DEPLOY_SMOKE_BUDGET = 120.0
# One probe gets at most this; the remaining budget of the whole run caps it further.
DEPLOY_SMOKE_PROBE_TIMEOUT = 45.0
# The structural signs of the layer repository — no git, no manifest: the shape alone.
DEPLOY_SMOKE_MARKERS = ('src/clacoto/cct.py', 'src/clacoto/hook_/claude_hook')
# The structural sign of any Claude Code plugin repository — the smoke applies there too.
DEPLOY_SMOKE_PLUGIN_MARKER = '.claude-plugin/plugin.json'
# The env names a probe starts from a clean place: exact names, then the `CLACOTO_` prefix.
DEPLOY_SMOKE_CLEAN_DROP_EXACT = ('PYTHONPATH', 'PYTEST_CURRENT_TEST')
DEPLOY_SMOKE_CLEAN_DROP_PREFIX = 'CLACOTO_'
# The env `bin/cct` and `hooks/hook.sh` honour for the interpreter — the probe pins it.
DEPLOY_SMOKE_PYTHON_ENV = 'CLAUDE_PLUGIN_OPTION_PYTHON'
# A hook answers 0 (a pass, including "we could not manage it") or 2 (a real block); anything else broke.
DEPLOY_SMOKE_HOOK_CODES = (0, 2)
# The marker line of a Python traceback in stderr — the breakage a smoke must see.
DEPLOY_SMOKE_TRACEBACK = 'Traceback (most recent call last)'
# How many of the last stderr lines go into the finding.
DEPLOY_SMOKE_STDERR_LINES = 4


def deploy_smoke(root='.') -> list:
    """The whole smoke of the layer entry points at `root` — findings in the precheck shape.

    A layer `root` runs every probe and turns each failure into a `stop` finding (the command
    and the last stderr lines); a plugin repo runs `plugin_installed`; anything else is one note
    and nothing else.

    Search: smoke check the layer entry points; smoke a plugin repo's installed copy.
    """
    base = Path(root).resolve()
    if not deploy_smoke_applies(base):
        return [_deploy_smoke_note('not a layer or plugin checkout — skipped')]

    probes = _DEPLOY_SMOKE_PROBES if _deploy_smoke_is_layer(base) else _DEPLOY_SMOKE_PLUGIN_PROBES
    found = []
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='deploy_smoke_') as tmp:
        for probe in probes:
            left = DEPLOY_SMOKE_BUDGET - (time.monotonic() - started)
            if left <= 0:
                found.append(_deploy_smoke_note(
                    f'time budget spent — {probe.__name__.replace("_deploy_smoke_probe_", "")} not run'))
                continue
            try:
                found += probe(base, Path(tmp), min(DEPLOY_SMOKE_PROBE_TIMEOUT, left))
            except Exception as bad:                            # noqa: BLE001 — one probe is not the whole smoke
                found.append(_deploy_smoke_stop(
                    probe.__name__.replace('_deploy_smoke_probe_', ''), f'probe crashed: {bad}'))
    return found


def deploy_smoke_applies(root) -> bool:
    """Whether `root` is the clacoto layer or any Claude Code plugin repo — the check applies there.

    Search: does the smoke check apply to this repo; which repos the smoke covers.
    """
    base = Path(root)
    return _deploy_smoke_is_layer(base) or (base / DEPLOY_SMOKE_PLUGIN_MARKER).is_file()


def deploy_smoke_probe(name: str, argv, cwd, env=None, timeout=DEPLOY_SMOKE_PROBE_TIMEOUT,
                       stdin=None) -> dict:
    """One probe: run `argv` in a subprocess, return what it answered — a hang is a result, not a crash.

    Search: run one smoke probe in a subprocess, probe timeout is a result not a crash, capture probe exit code and output

    The result: `{'name', 'argv', 'rc', 'timed_out', 'out', 'err'}` — `rc` is `None` when the
    probe timed out or the command could not start at all; the reason is in `err` either way.
    """
    argv = [str(one) for one in argv]
    try:
        done = subprocess.run(argv, cwd=str(cwd), env=env, input=stdin,
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {'name': name, 'argv': argv, 'rc': None, 'timed_out': True,
                'out': '', 'err': f'timed out after {timeout:g} s'}
    except OSError as bad:
        return {'name': name, 'argv': argv, 'rc': None, 'timed_out': False,
                'out': '', 'err': f'could not run: {bad}'}
    return {'name': name, 'argv': argv, 'rc': done.returncode, 'timed_out': False,
            'out': done.stdout, 'err': done.stderr}


def deploy_smoke_env_clean(extra=None) -> dict:
    """The environment for a probe: the caller's, minus `PYTHONPATH`, `PYTEST_CURRENT_TEST`,
    `CLACOTO_*` and the session-id names, plus the probe mark, plus `extra`.

    A probe must see what an outside caller sees, not what the check happens to carry: the env
    names a probe needs (a `PYTHONPATH`, the interpreter env) it sets itself through `extra`.

    `PYTEST_CURRENT_TEST` is dropped so a probe is an outside caller, not a test process: the tool
    catalog reaches its disk cache under the suite's temporary home instead of rebuilding the layer
    inventory on every probe. The test model guard (`CLACOTO_TESTS_NO_REAL_MODEL`) is the one
    `CLACOTO_*` name always set, to `1`: a probe must never spawn the real encoder daemon or
    load a model, suite or not — an outside caller has no guard of its own, and a smoke that
    inherits none used to leave a detached `--serve` behind for hours, serving the real
    machine from a worktree that no longer existed.

    Two things keep a probe's searches out of the human's journals, and both live here — the one
    place every probe builds its env:

    * `CLACOTO_USAGE_PROBE=1` marks the run a probe, so the usage journal records it probe+synthetic
      (the decisions report drops it) and the show journal writes no record for a session-less probe;
    * every session-id name `tool_usage_session_id` reads is dropped, so the probe is not attributed
      to the human's (or the check's) session. The names come from `TOOL_USAGE_SESSION_ENV` — the same
      list the reader uses, so a new console name is dropped here too without a second copy.

    Search: clean probe environment, drop session id from smoke env, mark a smoke probe.
    """
    from clacoto_tools.tests_.tests_model_guard import CLACOTO_TESTS_NO_REAL_MODEL_ENV  # noqa: PLC0415 — the guard's one name
    from clacoto.tool_.tool_usage import TOOL_USAGE_PROBE_ENV, TOOL_USAGE_SESSION_ENV  # noqa: PLC0415 — the names' one source
    session_names = set(TOOL_USAGE_SESSION_ENV)
    env = {key: value for key, value in os.environ.items()
           if key not in DEPLOY_SMOKE_CLEAN_DROP_EXACT
           and not key.startswith(DEPLOY_SMOKE_CLEAN_DROP_PREFIX)
           and key not in session_names}
    env[TOOL_USAGE_PROBE_ENV] = '1'
    env.update(extra or {})
    env[CLACOTO_TESTS_NO_REAL_MODEL_ENV] = '1'  # last, so an `extra` cannot drop it: no probe spawns the encoder
    return env


def _main() -> int:
    """The CLI over the check: `python -m clacoto.deploy_.deploy_smoke [root]` — exit 1 on a `stop`."""
    import argparse                                             # noqa: PLC0415
    from clacoto.deploy_.deploy_report import (                 # noqa: PLC0415
        deploy_report_format, deploy_report_stopped)

    parser = argparse.ArgumentParser(
        prog='deploy_smoke', description='Smoke check of the layer entry points.')
    parser.add_argument('root', nargs='?', default='.', help='the layer checkout to smoke')
    args = parser.parse_args()

    found = deploy_smoke(args.root)
    print(deploy_report_format(found))
    return 1 if deploy_report_stopped(found) else 0


# ————— internals —————

def _deploy_smoke_stop(where: str, what: str) -> dict:
    """A finding that holds the deploy: the probe name in `where`, the command and the stderr in `what`."""
    return {'check': DEPLOY_SMOKE_CHECK, 'level': DEPLOY_SMOKE_STOP, 'where': where, 'what': what}


def _deploy_smoke_note(what: str) -> dict:
    """A message about the check itself, not a finding: `level` is empty on purpose."""
    return {'check': DEPLOY_SMOKE_CHECK, 'level': '', 'where': '', 'what': what}


def _deploy_smoke_cmd(argv) -> str:
    """The command as it would be typed: each piece quoted, spaces inside stay readable."""
    return ' '.join(shlex.quote(str(one)) for one in argv)


def _deploy_smoke_tail(text: str, count=DEPLOY_SMOKE_STDERR_LINES) -> str:
    """The last non-empty lines of a stream — the finding names the error, not its whole history."""
    lines = [line for line in (text or '').splitlines() if line.strip()]
    return ' / '.join(lines[-count:]) or '(no output)'


def _deploy_smoke_verdict(result: dict, why: str) -> dict:
    """The `stop` finding for a failed probe: the command, the reason, the last lines of stderr."""
    return _deploy_smoke_stop(result['name'],
                              f'{_deploy_smoke_cmd(result["argv"])} — {why}: '
                              f'{_deploy_smoke_tail(result["err"])}')


def _deploy_smoke_probe_cct_new_layout(base: Path, tmp: Path, timeout: float) -> list:
    """`bin/cct` in a synthetic project of the current layout: the project tool is found and listed."""
    root = tmp / 'new_layout'
    pkg = root / '.clacoto' / 'tools' / 'hello_'
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text('')
    (pkg / 'hello_world.py').write_text(
        '"""Greet the world from a project tool."""\n'
        "if __name__ == '__main__':\n"
        "    print('Hello, world!')\n")
    (root / '.clacoto' / 'core').symlink_to(base, target_is_directory=True)

    env = deploy_smoke_env_clean({DEPLOY_SMOKE_PYTHON_ENV: sys.executable})
    found = []
    for what, args in (('find', ['find', 'hello world']), ('list', ['list'])):
        result = deploy_smoke_probe(f'cct_new_layout_{what}',
                                    ['bash', base / 'bin' / 'cct', *args], root,
                                    env=env, timeout=timeout)
        if result['rc'] != 0:
            found.append(_deploy_smoke_verdict(
                result, f'exited {result["rc"]}' if result['rc'] is not None else 'did not finish'))
        elif what == 'find' and 'hello_world' not in result['out']:
            found.append(_deploy_smoke_verdict(result, 'the project tool was not listed'))
    return found


def _deploy_smoke_probe_cct_status(base: Path, tmp: Path, timeout: float) -> list:
    """`bin/cct status` in a synthetic project: the base version and API level print, read-only.

    The status command is the ecosystem's compatibility overview (`clacoto_versions`); a
    dispatch that loses it, or a report that crashes on a machine with no extensions, breaks
    the one command a human runs to see what is installed.
    """
    root = tmp / 'status_project'
    (root / '.clacoto').mkdir(parents=True)
    (root / '.clacoto' / 'core').symlink_to(base, target_is_directory=True)
    env = deploy_smoke_env_clean({DEPLOY_SMOKE_PYTHON_ENV: sys.executable})
    result = deploy_smoke_probe('cct_status', ['bash', base / 'bin' / 'cct', 'status'], root,
                                env=env, timeout=timeout)
    if result['rc'] != 0:
        return [_deploy_smoke_verdict(
            result, f'exited {result["rc"]}' if result['rc'] is not None else 'did not finish')]
    if 'API level' not in result['out']:
        return [_deploy_smoke_verdict(result, 'the base API level was not printed')]
    return []


def _deploy_smoke_probe_cct_old_layout(base: Path, tmp: Path, timeout: float) -> list:
    """`bin/cct list` in a synthetic project of the old `tools/` layout reaches its own stub.

    Pins the old-layout dispatch: the stub stands at `.clacoto/core/tools/dev/project_/`, and the
    entry must call it as `project_.project_tools` — the package rename once broke exactly this
    branch with `project.project_tools` (`No module named project`).
    """
    root = tmp / 'old_layout'
    pkg = root / '.clacoto' / 'core' / 'tools' / 'dev' / 'project_'
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text('')
    (pkg / 'project_tools.py').write_text(
        '"""The old-layout stub: prints a marker to pin the dispatch."""\n'
        'import sys\n\n'
        "if __name__ == '__main__':\n"
        "    print('OLD_LAYOUT_MARKER', *sys.argv[1:])\n")

    env = deploy_smoke_env_clean({DEPLOY_SMOKE_PYTHON_ENV: sys.executable})
    result = deploy_smoke_probe('cct_old_layout',
                                ['bash', base / 'bin' / 'cct', 'list'], root,
                                env=env, timeout=timeout)
    if result['rc'] != 0:
        return [_deploy_smoke_verdict(
            result, f'exited {result["rc"]}' if result['rc'] is not None else 'did not finish')]
    if 'OLD_LAYOUT_MARKER' not in result['out']:
        return [_deploy_smoke_verdict(result, 'the old-layout stub was not reached')]
    return []


def _deploy_smoke_probe_cct_no_project(base: Path, tmp: Path, timeout: float) -> list:
    """`bin/cct find` with no project around: the layer's own tools answer, no project needed.

    Two shapes of the same call, both from a directory without a single project marker. Launched
    from the checkout, the entry knows the layer by the folder it lives in. Launched the way a
    person does — `~/.local/bin/cct`, a symlink into the layer — the layer must be found by the
    resolved path of the entry: an entry that guesses from the folder it was launched from points
    the system python at a bare module name and answers `No module named project_`.
    """
    root = tmp / 'no_project'
    root.mkdir()
    link = tmp / 'global_bin' / 'cct'                       # the machine-wide link's shape
    link.parent.mkdir()
    link.symlink_to(base / 'bin' / 'cct')
    env = deploy_smoke_env_clean({DEPLOY_SMOKE_PYTHON_ENV: sys.executable})
    found = []
    for name, entry in (('cct_no_project', base / 'bin' / 'cct'), ('cct_no_project_link', link)):
        result = deploy_smoke_probe(name, ['bash', entry, 'find', 'query a database'], root,
                                    env=env, timeout=timeout)
        if result['rc'] != 0:
            found.append(_deploy_smoke_verdict(
                result, f'exited {result["rc"]}' if result['rc'] is not None else 'did not finish'))
        elif not result['out'].strip():
            found.append(_deploy_smoke_verdict(result, 'no find result on stdout'))
    return found


def _deploy_smoke_probe_cct_pip_entry(base: Path, tmp: Path, timeout: float) -> list:
    """`bin/cct` in a synthetic pip project (`.clacoto/`, no `core`): execs the project's `.venv/bin/cct`.

    Pins the pip-layout dispatch: the entry hands the call to the project's own console
    script with the args and cwd passed through — it resolves the project itself. The day
    an entry starts running its own layer against such a root, the project loses its tools.
    """
    root = tmp / 'pip_entry'
    pkg = root / '.clacoto' / 'tools' / 'hello_'
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text('')
    (pkg / 'hello_world.py').write_text(
        '"""Greet the world from a project tool."""\n'
        "if __name__ == '__main__':\n"
        "    print('Hello, world!')\n")
    entry = root / '.venv' / 'bin' / 'cct'
    entry.parent.mkdir(parents=True)
    entry.write_text('#!/bin/sh\necho PIP_ENTRY_MARKER "$PWD" "$@"\n', encoding='utf-8')
    entry.chmod(0o755)

    env = deploy_smoke_env_clean({DEPLOY_SMOKE_PYTHON_ENV: sys.executable})
    result = deploy_smoke_probe('cct_pip_entry',
                                ['bash', base / 'bin' / 'cct', 'find', 'hello world'], root,
                                env=env, timeout=timeout)
    if result['rc'] != 0:
        return [_deploy_smoke_verdict(
            result, f'exited {result["rc"]}' if result['rc'] is not None else 'did not finish')]
    if 'PIP_ENTRY_MARKER' not in result['out']:
        return [_deploy_smoke_verdict(result, 'the project .venv/bin/cct was not execed')]
    if 'find hello world' not in result['out'] or str(root) not in result['out']:
        return [_deploy_smoke_verdict(result, 'the args or the cwd were not passed through')]
    return []


def _deploy_smoke_probe_cct_pip_nested(base: Path, tmp: Path, timeout: float) -> list:
    """A pip project under a directory whose parent is a submodule project: the entry stays inside.

    The real shape of a git worktree of a pip-migrated project that lives under a checkout
    still carrying the `.clacoto/core` submodule: the nearest `.clacoto/` is the root —
    the walk must not climb to the outer project, the inner `.venv/bin/cct` answers.
    """
    outer = tmp / 'pip_nested' / 'main'
    (outer / '.clacoto').mkdir(parents=True)
    (outer / '.clacoto' / 'core').symlink_to(base, target_is_directory=True)
    inner = outer / 'worktrees' / 'one'
    (inner / '.clacoto' / 'tools').mkdir(parents=True)
    entry = inner / '.venv' / 'bin' / 'cct'
    entry.parent.mkdir(parents=True)
    entry.write_text('#!/bin/sh\necho PIP_NESTED_MARKER\n', encoding='utf-8')
    entry.chmod(0o755)

    env = deploy_smoke_env_clean({DEPLOY_SMOKE_PYTHON_ENV: sys.executable})
    result = deploy_smoke_probe('cct_pip_nested',
                                ['bash', base / 'bin' / 'cct', 'list'], inner,
                                env=env, timeout=timeout)
    if result['rc'] != 0:
        return [_deploy_smoke_verdict(
            result, f'exited {result["rc"]}' if result['rc'] is not None else 'did not finish')]
    if 'PIP_NESTED_MARKER' not in result['out']:
        return [_deploy_smoke_verdict(
            result, 'the entry climbed to the outer submodule project instead of staying in the pip one')]
    return []


def _deploy_smoke_probe_hooks(base: Path, tmp: Path, timeout: float) -> list:
    """`hooks/hook.sh` for every kind of argument: JSON on stdin, a sane answer out.

    Since M3 every event of the wiring is a core-dispatcher target, and the probe walks the
    whole set: both `PreToolUse` matchers, both `PostToolUse` ones, the prompt and the turn end.
    ⚠ The payload names its event (`hook_event_name`): the dispatcher answers a target whose
    event the stdin contradicts in silence, and a silent probe proves nothing.

    The exit is 0 (a pass, including "we could not manage it") or 2 (a real block — the
    documented cancellation code); anything else means the hook chain broke. A Python traceback
    in stderr is the breakage itself, even when the code is one of the two.
    """
    events = (
        ('hooks_pre_write', 'PreToolUse:Write|Edit|MultiEdit|NotebookEdit',
         {'hook_event_name': 'PreToolUse', 'tool_name': 'Write', 'session_id': 'smoke',
          'tool_input': {'file_path': str(tmp / 'hooks_note.txt'), 'content': 'smoke'},
          'transcript_path': str(tmp / 'smoke.jsonl'), 'cwd': str(base)}),
        ('hooks_pre_bash', 'PreToolUse:Bash',
         {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'session_id': 'smoke',
          'tool_input': {'command': 'ls'},
          'transcript_path': str(tmp / 'smoke.jsonl'), 'cwd': str(base)}),
        ('hooks_post_bash', 'PostToolUse:Bash',
         {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash', 'session_id': 'smoke',
          'tool_input': {'command': 'ls'},
          'tool_response': {'stdout': '', 'stderr': '', 'interrupted': False},
          'transcript_path': str(tmp / 'smoke.jsonl'), 'cwd': str(base)}),
        ('hooks_post_write', 'PostToolUse:Write|Edit|MultiEdit',
         {'hook_event_name': 'PostToolUse', 'tool_name': 'Write', 'session_id': 'smoke',
          'tool_input': {'file_path': str(tmp / 'hooks_note.py'), 'content': 'print(1)\n'},
          'transcript_path': str(tmp / 'smoke.jsonl'), 'cwd': str(base)}),
        ('hooks_prompt_submit', 'UserPromptSubmit',
         {'hook_event_name': 'UserPromptSubmit', 'prompt': 'smoke', 'session_id': 'smoke',
          'transcript_path': str(tmp / 'smoke.jsonl'), 'cwd': str(base)}),
        ('hooks_stop', 'Stop',
         {'hook_event_name': 'Stop', 'stop_hook_active': False, 'session_id': 'smoke',
          'transcript_path': str(tmp / 'smoke.jsonl'), 'cwd': str(base)}),
    )
    env = deploy_smoke_env_clean({DEPLOY_SMOKE_PYTHON_ENV: sys.executable})
    found = []
    for name, target, event in events:
        result = deploy_smoke_probe(name, ['bash', base / 'hooks' / 'hook.sh', target], base,
                                    env=env, timeout=timeout, stdin=json.dumps(event))
        if result['rc'] not in DEPLOY_SMOKE_HOOK_CODES:
            found.append(_deploy_smoke_verdict(
                result, f'unexpected exit {result["rc"]}' if result['rc'] is not None
                else 'did not finish'))
        elif DEPLOY_SMOKE_TRACEBACK in result['err']:
            found.append(_deploy_smoke_verdict(result, 'a Python traceback in stderr'))
    return found


# The import probe runs inside one subprocess: a line of Python that imports every package and
# prints the failures as JSON — one interpreter start for the whole floor, not one per package.
_DEPLOY_SMOKE_IMPORTS_CODE = '''
import importlib
import json
import sys

bad = {}
for name in sys.argv[1:]:
    try:
        importlib.import_module(name)
    except Exception as error:                      # noqa: BLE001 — the report collects them
        bad[name] = f'{type(error).__name__}: {error}'
print(json.dumps(bad))
'''


def _deploy_smoke_probe_imports(base: Path, tmp: Path, timeout: float) -> list:
    """Every `src/clacoto/<pkg>` imports — one subprocess, the failures collected.

    A package that answers with a deliberate `ImportError` naming itself (a moved skeleton — the
    message says where it went) is its own answer, not a failure; anything else that raises is a
    stop finding listing every failed import.
    """
    pkgs = sorted(one.name for one in (base / 'src' / 'clacoto').iterdir()
                  if one.is_dir() and not one.name.startswith('_')
                  and any(one.rglob('*.py')))
    env = deploy_smoke_env_clean({'PYTHONPATH': f'{base / "src"}:{base}'})
    result = deploy_smoke_probe('imports',
                                [sys.executable, '-c', _DEPLOY_SMOKE_IMPORTS_CODE,
                                 *(f'clacoto.{one}' for one in pkgs)],
                                tmp, env=env, timeout=timeout)
    if result['rc'] != 0:
        return [_deploy_smoke_verdict(
            result, f'exited {result["rc"]}' if result['rc'] is not None else 'did not finish')]
    try:
        bad = json.loads(result['out'])
    except ValueError:
        return [_deploy_smoke_stop('imports', 'the import probe printed no report: '
                                              f'{_deploy_smoke_tail(result["out"])}')]
    bad = {name: why for name, why in bad.items()
           if not (why.startswith('ImportError:') and name.rsplit('.', 1)[-1] in why)}
    if bad:
        lines = '; '.join(f'{name}: {why}' for name, why in sorted(bad.items()))
        return [_deploy_smoke_stop('imports', f'the packages failed to import — {lines}')]
    return []


def _deploy_smoke_is_layer(base: Path) -> bool:
    """Whether the repo carries the structural signs of the clacoto layer itself."""
    return all((base / one).exists() for one in DEPLOY_SMOKE_MARKERS)


def _deploy_smoke_probe_plugin_installed(base: Path, tmp: Path, timeout: float) -> list:
    """The installed copy of this repo's plugin is not a stale commit — read-only on the Claude home.

    An in-process probe: the comparison is a handful of git calls, not a process to run. Findings
    keep their `look` level (a stale install is a warning, not a broken entry point) and take the
    smoke's check name, so the report reads the same wherever the check ran.
    """
    found = deploy_plugin_installed_stale(base)
    return [dict(one, check=DEPLOY_SMOKE_CHECK) for one in found]


# ⚠ Below the functions — they are referenced by name; the order is the run order of the probes.
_DEPLOY_SMOKE_PROBES = (_deploy_smoke_probe_cct_new_layout, _deploy_smoke_probe_cct_status,
                        _deploy_smoke_probe_cct_old_layout,
                        _deploy_smoke_probe_cct_no_project, _deploy_smoke_probe_cct_pip_entry,
                        _deploy_smoke_probe_cct_pip_nested,
                        _deploy_smoke_probe_hooks, _deploy_smoke_probe_imports)

# A plugin repo gets the machine half only: the static half belongs to `deploy_precheck`'s `plugin` check.
_DEPLOY_SMOKE_PLUGIN_PROBES = (_deploy_smoke_probe_plugin_installed,)


if __name__ == '__main__':
    sys.exit(_main())