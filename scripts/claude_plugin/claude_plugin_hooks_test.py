"""`claude_plugin_hooks_test`: hooks.json lives from the shared table, the launcher stays silent where needed.

Three things this file holds onto: the `hooks/hooks.json` file in the repository must
stay regenerated from `PROJECT_SETUP_HOOKS` byte for byte (otherwise the "plugin" and
"submodule" installs will diverge in their sets of checkpoints); the launcher groups — the same files
as the table; and the hook route — silence in a foreign project and with a hook already written into
settings.json, one run per group and the pass of a real block.

The home directory is replaced, `subprocess.run` is replaced: the tests install no venvs, do not
run gits and do not touch the real `~/.claude`.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from claude_plugin import claude_plugin_hook, claude_plugin_hooks, claude_plugin_launcher
from clacoto.project_.project_setup import PROJECT_SETUP_HOOKS

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    """Replaced home and no machine variables: the layout is the same everywhere."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.delenv('CLAUDE_PLUGIN_DATA', raising=False)
    monkeypatch.delenv('CLACOTO_PYTHON', raising=False)
    monkeypatch.delenv('PROJECT_AI_PYTHON', raising=False)
    monkeypatch.delenv('CLACOTO_PLUGIN_EVERYWHERE', raising=False)
    monkeypatch.delenv('CLACOTO_PLUGIN_PYTHON', raising=False)
    monkeypatch.delenv('CLAUDE_PLUGIN_OPTION_EVERYWHERE', raising=False)
    monkeypatch.delenv('CLAUDE_PLUGIN_OPTION_PYTHON', raising=False)
    monkeypatch.delenv('CLAUDE_PLUGIN_OPTION_DESIGN_REVIEW', raising=False)


def _project(tmp_path, name='acme'):
    """A Clacoto project: a directory with `.clacoto/` (git is not needed for recognition — the cwd itself)."""
    root = tmp_path / name
    (root / '.clacoto').mkdir(parents=True)
    return root


def _payload(root, tool='Write'):
    """The hook input with the project cwd — the JSON that Claude Code writes to stdin."""
    return json.dumps({'cwd': str(root), 'tool_name': tool,
                       'tool_input': {'file_path': str(root / 'a.py')}}).encode()


def _spawner(monkeypatch, code=0):
    """Replacement of the child-process launch: the list of calls and a preset code."""
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=code, stdout='', stderr='')

    monkeypatch.setattr(claude_plugin_hook, 'subprocess',
                        SimpleNamespace(run=fake, DEVNULL=None, PIPE=None, STDOUT=None))
    return calls


# ------------------------------------------------------------------ the table — one source

def test_hooks_json_is_the_table():
    """The committed hooks.json — regenerated from the table byte for byte."""
    committed = (REPO / claude_plugin_hooks.CLAUDE_PLUGIN_HOOKS_FILE).read_text(encoding='utf-8')
    assert committed == claude_plugin_hooks.claude_plugin_hooks_text()


def test_launcher_groups_match_the_table():
    """The launcher groups — the same checks as the groups of the setup table."""
    derived: dict = {}
    for spec in PROJECT_SETUP_HOOKS:
        if spec['group']:
            files = derived.setdefault(spec['group'], [])
            if spec['file'] not in files:
                files.append(spec['file'])
    assert derived == {k: list(v) for k, v
                       in claude_plugin_launcher.CLAUDE_PLUGIN_LAUNCHER_GROUPS.items()}


# ------------------------------------------------------------------ the hook route

def test_hook_silent_in_foreign_project(tmp_path, monkeypatch):
    """A project without the layer marks — silently 0, the child process is never called."""
    calls = _spawner(monkeypatch, code=2)
    assert claude_plugin_hook.claude_plugin_hook_main('pre-write', stdin=_payload(tmp_path)) == 0
    assert calls == []


def test_hook_everywhere_by_env(tmp_path, monkeypatch):
    """`CLACOTO_PLUGIN_EVERYWHERE=1`: the checkpoint works without the layer too, with the python from CLACOTO_PLUGIN_PYTHON."""
    calls = _spawner(monkeypatch)
    monkeypatch.setenv('CLACOTO_PLUGIN_EVERYWHERE', '1')
    monkeypatch.setenv('CLACOTO_PLUGIN_PYTHON', sys.executable)
    foreign = tmp_path / 'foreign'
    foreign.mkdir()
    claude_plugin_hook.claude_plugin_hook_main('pre-write', _payload(foreign))
    assert any(str(c[0]) == sys.executable and c[-1] == 'pre-write' for c in calls)


def test_hook_everywhere_by_option(tmp_path, monkeypatch):
    """The userConfig `everywhere` answer (`CLAUDE_PLUGIN_OPTION_EVERYWHERE=true`) — the same, everywhere."""
    calls = _spawner(monkeypatch)
    monkeypatch.setenv('CLAUDE_PLUGIN_OPTION_EVERYWHERE', 'true')
    monkeypatch.setenv('CLAUDE_PLUGIN_OPTION_PYTHON', sys.executable)
    foreign = tmp_path / 'foreign-option'
    foreign.mkdir()
    claude_plugin_hook.claude_plugin_hook_main('pre-write', _payload(foreign))
    assert any(str(c[0]) == sys.executable and c[-1] == 'pre-write' for c in calls)


def test_hook_silent_when_registered_in_settings(tmp_path, monkeypatch):
    """The same hook is already in the project settings.local.json — the plugin stays silent (no dedup)."""
    root = _project(tmp_path)
    (root / '.claude').mkdir()
    (root / '.claude' / 'settings.local.json').write_text(json.dumps(
        {'hooks': {'PreToolUse': [{'matcher': 'Write|Edit|MultiEdit|NotebookEdit',
                                   'hooks': [{'type': 'command',
                                              'command': f'/proj/.venv/bin/python '
                                                         f'/proj/clacoto/claude_/hook/'
                                                         f'claude_hook_dispatch.py pre-write'}]}]}}),
        encoding='utf-8')
    calls = _spawner(monkeypatch, code=2)
    assert claude_plugin_hook.claude_plugin_hook_main('pre-write', stdin=_payload(root)) == 0
    assert calls == []


def test_hook_silent_on_legacy_direct_call(tmp_path, monkeypatch):
    """The former entry — a direct call of the checkpoint file instead of the dispatcher — is also recognized."""
    root = _project(tmp_path)
    (root / '.claude').mkdir()
    (root / '.claude' / 'settings.json').write_text(json.dumps(
        {'hooks': {'PreToolUse': [{'hooks': [{'type': 'command',
                                              'command': 'python3 /x/claude_/hook/'
                                                         'claude_hook_gate_find_first.py'}]}]}}),
        encoding='utf-8')
    calls = _spawner(monkeypatch, code=2)
    assert claude_plugin_hook.claude_plugin_hook_main('pre-write', stdin=_payload(root)) == 0
    assert calls == []


def test_hook_calls_dispatch_once_and_passes_block(tmp_path, monkeypatch):
    """A fresh project of the layer: a group — one dispatcher run, its 2 passes as a block."""
    root = _project(tmp_path)
    monkeypatch.setenv('CLACOTO_PYTHON', sys.executable)   # the group needs a python with dependencies
    calls = _spawner(monkeypatch, code=2)
    assert claude_plugin_hook.claude_plugin_hook_main('pre-bash', stdin=_payload(root, 'Bash')) == 2
    assert len(calls) == 1 and calls[0][1].endswith('claude_hook_dispatch.py') and calls[0][2:] == ['pre-bash']


def test_hook_standalone_error_is_not_a_block(tmp_path, monkeypatch):
    """The hook fell not on a block (code 1) — a pass with a line, not a refusal of the tool."""
    root = _project(tmp_path)
    _spawner(monkeypatch, code=1)
    assert claude_plugin_hook.claude_plugin_hook_main(
        'claude_/hook/claude_hook_session_goal.py', stdin=_payload(root)) == 0


def test_hook_broken_input_is_silent(tmp_path, monkeypatch):
    """Unparseable stdin — 0: the session is not broken by the plugin hook."""
    calls = _spawner(monkeypatch)
    assert claude_plugin_hook.claude_plugin_hook_main('pre-write', stdin=b'{deficit') == 0
    assert calls == []


# ------------------------------------------------------------------ the hooks of one plugin

def _files(root):
    """The `hooks/hooks.json` entries of the root — events into sets of concrete files (the groups are expanded)."""
    data = json.loads((root / 'hooks' / 'hooks.json').read_text(encoding='utf-8'))
    groups = claude_plugin_launcher.CLAUDE_PLUGIN_LAUNCHER_GROUPS
    out = {}
    for event, rows in (data.get('hooks') or {}).items():
        for row in rows:
            for hook in row.get('hooks') or []:
                arg = (hook.get('args') or [''])[0] or hook.get('command', '')
                files = groups.get(arg) or ([arg] if '/' in arg else [])
                out.setdefault(event, set()).update(files)
    return out


def test_plugin_hooks_targets_exist():
    """The hooks.json targets exist: every plugin hook leads to a real layer file."""
    rows = _files(REPO)
    assert rows, 'hooks.json is empty — the hooks have nowhere to call'
    for event, files in rows.items():
        for one in files:
            assert (REPO / one).is_file(), f'{REPO.name}/{event}: no {one}'


# ------------------------------------------------------------------ the launcher

def test_data_dir_from_env_and_glob(tmp_path, monkeypatch):
    """The data directory: the variable is more precise, without it — a search by the directory name in home."""
    env_dir = tmp_path / 'data-env'
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(env_dir))
    assert claude_plugin_launcher.claude_plugin_launcher_data_dir() == env_dir
    monkeypatch.delenv('CLAUDE_PLUGIN_DATA')
    canon = Path.home() / '.claude' / 'plugins' / 'data' / 'clacoto-clacoto'
    canon.mkdir(parents=True)
    assert claude_plugin_launcher.claude_plugin_launcher_data_dir() == canon


def test_python_order(monkeypatch, tmp_path):
    """The interpreter: env → the project .venv → the plugin venv; empty — '' or this process."""
    monkeypatch.setenv('CLACOTO_PYTHON', sys.executable)
    assert claude_plugin_launcher.claude_plugin_launcher_python(tmp_path) == sys.executable
    monkeypatch.delenv('CLACOTO_PYTHON')
    assert claude_plugin_launcher.claude_plugin_launcher_python(tmp_path) == ''
    assert claude_plugin_launcher.claude_plugin_launcher_python(tmp_path, need_deps=False) == \
        sys.executable


def test_python_order_option_wins(monkeypatch, tmp_path):
    """The userConfig `python` answer beats the deprecated envs — the first executable value."""
    monkeypatch.setenv('CLAUDE_PLUGIN_OPTION_PYTHON', sys.executable)
    monkeypatch.setenv('CLACOTO_PLUGIN_PYTHON', '/no/such/python')
    monkeypatch.setenv('CLACOTO_PYTHON', '/no/such/python-either')
    assert claude_plugin_launcher.claude_plugin_launcher_python(tmp_path) == sys.executable


def test_plugin_enabled_reads_enabled_plugins(tmp_path):
    """enabledPlugins: clacoto@… true — enabled; false and foreign plugins — no."""
    settings = Path.home() / '.claude'
    settings.mkdir(parents=True)
    (settings / 'settings.json').write_text(json.dumps(
        {'enabledPlugins': {'other@m': True, 'clacoto@clacoto': False}}), encoding='utf-8')
    assert not claude_plugin_launcher.claude_plugin_launcher_plugin_enabled(tmp_path)
    (settings / 'settings.json').write_text(json.dumps(
        {'enabledPlugins': {'clacoto@clacoto@x': True}}), encoding='utf-8')
    assert claude_plugin_launcher.claude_plugin_launcher_plugin_enabled(tmp_path)
