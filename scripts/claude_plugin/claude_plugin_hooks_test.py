"""`claude_plugin_hooks_test`: hooks.json lives from the shared table, the launcher stays silent where needed.

Two things this file holds onto: the `hooks/hooks.json` file in the repository must
stay regenerated from `PROJECT_SETUP_HOOKS` byte for byte (otherwise the "plugin" and
"submodule" installs will diverge in their sets of checkpoints), and every argument of the
table leads somewhere — an event target of the core dispatcher, a file of the layer, or
`session`. The route those arguments travel — in `claude_plugin_hook_test`. The third
keeper: the generator also serves an extension's own table, without touching the base's file.

The home directory is replaced, `subprocess.run` is replaced: the tests install no venvs, do not
run gits and do not touch the real `~/.claude`.
"""
import json
import subprocess
import sys
from pathlib import Path
import pytest

from claude_plugin import claude_plugin_hooks, claude_plugin_launcher
from clacoto.clacoto.clacoto_git_test_helpers import _commit, _git, _real_repo

REPO = Path(__file__).resolve().parents[2]


# ------------------------------------------------------------------ the table — one source

def test_hooks_json_is_the_table():
    """The committed hooks.json — regenerated from the table byte for byte."""
    committed = (REPO / claude_plugin_hooks.CLAUDE_PLUGIN_HOOKS_FILE).read_text(encoding='utf-8')
    assert committed == claude_plugin_hooks.claude_plugin_hooks_text()


def test_retired_groups_are_no_targets_and_no_registration(tmp_path):
    """The retired group names are not targets and are never counted as a registration.

    Search: launcher retired group argument, stale settings group entry
    """
    for name in claude_plugin_launcher.CLAUDE_PLUGIN_LAUNCHER_RETIRED_GROUPS:
        assert not claude_plugin_launcher.claude_plugin_launcher_hook_target(name)
        assert not claude_plugin_launcher.claude_plugin_launcher_registered(tmp_path, name)


def test_plugin_hooks_targets_exist():
    """One launch per event: every event of the table has one line, and the line names its event."""
    from clacoto.clacoto.clacoto_hook import CLACOTO_HOOK_EVENTS

    rows = _files(REPO)
    assert set(rows) == {event for event, _ in CLACOTO_HOOK_EVENTS} | {'SessionStart'}
    for event, args in rows.items():
        assert list(args) == [f'every:{event}'], event


def test_extension_table_generates_its_own_hooks_json(tmp_path):
    """The same generator serves an extension: its table, its command, its own file.

    Search: extension hooks.json generated from own table, generator command template write root
    """
    events = {('PreToolUse', 'Read|Grep|Glob|Bash'): ('alive', 'delegate'),
              ('Stop', ''): ('waiter',),
              ('PostToolUse', 'Bash'): ('nudge',)}
    timeouts = {('Stop', ''): 15}

    got = claude_plugin_hooks.claude_plugin_hooks_build_from(
        events, '${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh', timeouts)

    assert got['hooks']['PreToolUse'] == [{'matcher': 'Read|Grep|Glob|Bash', 'hooks': [
        {'type': 'command', 'command': '${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh',
         'args': ['PreToolUse:Read|Grep|Glob|Bash']}]}]
    assert got['hooks']['Stop'] == [{'hooks': [
        {'type': 'command', 'command': '${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh',
         'args': ['Stop'], 'timeout': 15}]}]
    # the empty command keeps the base's launcher form; the text round-trips the same JSON
    assert all(one['command'] == claude_plugin_hooks.CLAUDE_PLUGIN_HOOKS_COMMAND
               for rows in claude_plugin_hooks.claude_plugin_hooks_build_from(events)['hooks'].values()
               for row in rows for one in row['hooks'])
    assert json.loads(claude_plugin_hooks.claude_plugin_hooks_text_from(
        events, '${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh', timeouts)) == got

    file = claude_plugin_hooks.claude_plugin_hooks_write_from(
        events, '${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh', tmp_path / 'ext', timeouts)
    assert file == tmp_path / 'ext' / 'hooks' / 'hooks.json'
    assert json.loads(file.read_text(encoding='utf-8')) == got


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


def test_data_dir_skips_matching_regular_file(tmp_path, monkeypatch):
    """A matching regular file is skipped so the search returns a real data directory."""
    monkeypatch.delenv('CLAUDE_PLUGIN_DATA', raising=False)
    root = Path.home() / '.claude' / 'plugins' / 'data'
    root.mkdir(parents=True)
    (root / 'clacoto-a').write_text('not a directory', encoding='utf-8')
    canon = root / 'clacoto-clacoto'
    canon.mkdir()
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


def test_launcher_bases_and_project_follow_project_ownership_on_real_checkouts(tmp_path):
    """Nested pyproject does not steal the launcher's project; worktree and plugins answer their own root."""
    repo = _real_repo(tmp_path, 'repo')
    (repo / '.clacoto').mkdir()
    (repo / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (repo / 'backend' / 'src').mkdir(parents=True)
    (repo / 'backend' / 'pyproject.toml').write_text('[project]\nname = "backend"\n', encoding='utf-8')
    venv_python = _fake_venv(repo / '.venv')
    _commit(repo)

    backend = repo / 'backend'
    assert claude_plugin_launcher._launcher_bases(backend) == [backend, repo.resolve()]
    assert claude_plugin_launcher.claude_plugin_launcher_project(str(backend)) == repo.resolve()
    assert claude_plugin_launcher.claude_plugin_launcher_python(backend) == str(venv_python)

    worktree = tmp_path / 'worktree'
    _git(repo, 'worktree', 'add', '-q', '--detach', str(worktree))
    (worktree / 'backend' / 'src').mkdir(parents=True)
    assert claude_plugin_launcher._launcher_bases(worktree / 'backend') == \
        [worktree / 'backend', worktree.resolve()]
    assert claude_plugin_launcher.claude_plugin_launcher_project(str(worktree / 'backend')) == \
        worktree.resolve()

    plugins = _real_repo(tmp_path, 'plugins')
    alpha = plugins / 'alpha'
    (alpha / 'src').mkdir(parents=True)
    (alpha / '.clacoto').mkdir()
    (alpha / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (alpha / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    beta = plugins / 'beta'
    (beta / 'src').mkdir(parents=True)
    (beta / '.claude-plugin').mkdir()
    (beta / '.claude-plugin' / 'plugin.json').write_text(
        '{"name": "beta", "version": "0.1.0"}\n', encoding='utf-8')
    _commit(plugins)

    assert claude_plugin_launcher._launcher_bases(alpha / 'src') ==         [alpha / 'src', alpha.resolve()]
    assert claude_plugin_launcher.claude_plugin_launcher_project(str(alpha / 'src')) ==         alpha.resolve()
    assert claude_plugin_launcher.claude_plugin_launcher_project(str(beta / 'src')) ==         beta.resolve()


def test_whole_event_takes_the_plugin_environment_before_the_project_venv(monkeypatch, tmp_path):
    """A whole event runs on `<data>/venvs/current` (the add-ons live there); a row keeps the project's `.venv`."""
    project = tmp_path / 'project'
    project_venv = _fake_venv(project / '.venv')
    data = tmp_path / 'data'
    plugin_venv = _fake_venv(data / 'venvs' / 'current')
    for name in claude_plugin_launcher.CLAUDE_PLUGIN_LAUNCHER_PYTHON_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(data))
    assert claude_plugin_launcher.claude_plugin_launcher_python(
        project, whole_event=True) == str(plugin_venv)
    assert claude_plugin_launcher.claude_plugin_launcher_python(
        project) == str(project_venv)
    assert claude_plugin_launcher.claude_plugin_launcher_plugin_python() == str(plugin_venv)


def test_whole_event_without_the_plugin_environment_falls_back_to_the_project_venv(
        monkeypatch, tmp_path):
    """Only when the plugin environment is absent does the whole event take today's choice."""
    project = tmp_path / 'project'
    project_venv = _fake_venv(project / '.venv')
    data = tmp_path / 'data'
    data.mkdir()
    for name in claude_plugin_launcher.CLAUDE_PLUGIN_LAUNCHER_PYTHON_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(data))
    assert claude_plugin_launcher.claude_plugin_launcher_python(
        project, whole_event=True) == str(project_venv)
    assert claude_plugin_launcher.claude_plugin_launcher_plugin_python() == ''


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








def _fake_venv(path: Path) -> Path:
    """An executable `python` under `path/bin`, standing for a venv."""
    (path / 'bin').mkdir(parents=True)
    one = path / 'bin' / 'python'
    one.write_text('#!/bin/sh\n', encoding='utf-8')
    one.chmod(0o755)
    return one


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


# ------------------------------------------------------------------ the hooks of one plugin

def _files(root):
    """The `hooks/hooks.json` entries of the root — events to the arguments they call."""
    data = json.loads((root / 'hooks' / 'hooks.json').read_text(encoding='utf-8'))
    out = {}
    for event, rows in (data.get('hooks') or {}).items():
        for row in rows:
            for hook in row.get('hooks') or []:
                arg = (hook.get('args') or [''])[0] or hook.get('command', '')
                out.setdefault(event, set()).add(arg)
    return out
