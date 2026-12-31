"""Tests for the `clacoto-hook` console script and its project detection.

Search: clacoto-hook tests, hook_cli tests, clacoto_hook_project tests
"""
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from clacoto.clacoto.clacoto_git_test_helpers import _commit, _git, _real_repo

from clacoto.hook_.hook_cli import (clacoto_hook_everywhere, clacoto_hook_project,
                                    hook_cli_main)
from clacoto.hook_.hook_record import HookRecord


def test_project_finds_the_mark_in_cwd_and_the_git_root(tmp_path):
    """A `.clacoto/` mark makes a project; from a subdirectory the git root counts too."""
    project = tmp_path / 'project'
    (project / '.clacoto').mkdir(parents=True)
    assert clacoto_hook_project(str(project)) == project
    assert clacoto_hook_project(str(tmp_path / 'plain')) is None
    if subprocess.run(['git', '--version'], capture_output=True).returncode == 0:
        subprocess.run(['git', 'init', '-q'], cwd=project, check=True)
        deep = project / 'a' / 'b'
        deep.mkdir(parents=True)
        assert clacoto_hook_project(str(deep)) == project


def test_everywhere_reads_the_option_and_the_env(monkeypatch):
    """Truthful values of the option or the deprecated env switch the checkpoints on everywhere."""
    for name in ('CLAUDE_PLUGIN_OPTION_EVERYWHERE', 'CLACOTO_PLUGIN_EVERYWHERE'):
        monkeypatch.delenv(name, raising=False)
    assert clacoto_hook_everywhere() is False
    monkeypatch.setenv('CLACOTO_PLUGIN_EVERYWHERE', 'yes')
    assert clacoto_hook_everywhere() is True


def test_event_mode_is_silent_in_a_foreign_project(tmp_path, monkeypatch, capsys):
    """A non-Clacoto project: exit 0, no output, no run."""
    monkeypatch.setattr(sys, 'stdin', _stdin(
        {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'cwd': str(tmp_path)}))
    assert hook_cli_main(['PreToolUse']) == 0
    captured = capsys.readouterr()
    assert captured.out == '' and captured.err == ''


def test_event_mode_runs_for_this_project_and_prints_one_answer(tmp_path, monkeypatch, capsys):
    """In a Clacoto project the event runs with the project and `--host`, one JSON out, exit 0."""
    (tmp_path / '.clacoto').mkdir()
    seen = {}

    def run(event, data, project='', host=''):
        seen.update(event=event, project=project, host=host)
        return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': 'said'}}

    monkeypatch.setattr('clacoto.clacoto.clacoto_hook_event.clacoto_hook_event_run', run)
    monkeypatch.setattr(sys, 'stdin', _stdin(
        {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'cwd': str(tmp_path)}))
    assert hook_cli_main(['PreToolUse', '--host', 'dsh']) == 0
    assert seen == {'event': 'PreToolUse', 'project': str(tmp_path), 'host': 'dsh'}
    assert json.loads(capsys.readouterr().out) == \
        {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'additionalContext': 'said'}}


def test_event_mode_finds_the_project_by_workdir_not_the_header_cwd(tmp_path, monkeypatch, capsys):
    """A card host's payload `cwd` is its sandbox root, not the call's project: the event runs
    for the project `tool_input.workdir` names, or the one a `cd` in the command enters."""
    project = tmp_path / 'project'
    (project / '.clacoto').mkdir(parents=True)
    seen = {}
    monkeypatch.setattr('clacoto.clacoto.clacoto_hook_event.clacoto_hook_event_run',
                        lambda event, data, project='', host='': seen.update(project=project) or {})
    monkeypatch.setattr(sys, 'stdin', _stdin(
        {'hook_event_name': 'PostToolUse', 'tool_name': 'bash', 'cwd': str(tmp_path / 'sandbox'),
         'tool_input': {'command': 'python -m x_.x_y', 'workdir': str(project)}}))
    assert hook_cli_main(['PostToolUse', '--host', 'dsh']) == 0
    assert seen['project'] == str(project)
    monkeypatch.setattr(sys, 'stdin', _stdin(
        {'hook_event_name': 'PostToolUse', 'tool_name': 'bash', 'cwd': str(tmp_path / 'sandbox'),
         'tool_input': {'command': f'cd {project} && python -m x_.x_y'}}))
    assert hook_cli_main(['PostToolUse', '--host', 'dsh']) == 0
    assert seen['project'] == str(project)


def test_event_mode_keeps_the_project_of_the_session_when_a_command_enters_another(tmp_path, monkeypatch):
    """A session that stands in a project keeps its hooks when one command goes to another project."""
    for name in ('own', 'other'):
        (tmp_path / name / '.clacoto').mkdir(parents=True)
    seen = {}
    monkeypatch.setattr('clacoto.clacoto.clacoto_hook_event.clacoto_hook_event_run',
                        lambda event, data, project='', host='': seen.update(project=project) or {})
    monkeypatch.setattr(sys, 'stdin', _stdin(
        {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash', 'cwd': str(tmp_path / 'own'),
         'tool_input': {'command': f'cd {tmp_path / "other"} && ls'}}))
    assert hook_cli_main(['PostToolUse', '--host', 'claude']) == 0
    assert seen['project'] == str(tmp_path / 'own')


def test_event_mode_never_breaks_the_session(tmp_path, monkeypatch, capsys):
    """Bad JSON and a broken run both exit 0, the broken run with one stderr line."""
    (tmp_path / '.clacoto').mkdir()
    monkeypatch.setattr(sys, 'stdin', _stdin(b'not json'))
    assert hook_cli_main(['PreToolUse']) == 0
    assert capsys.readouterr().out == ''

    def broken(event, data, project='', host=''):
        raise RuntimeError('the run fell')

    monkeypatch.setattr('clacoto.clacoto.clacoto_hook_event.clacoto_hook_event_run', broken)
    monkeypatch.setattr(sys, 'stdin', _stdin(
        {'hook_event_name': 'PreToolUse', 'cwd': str(tmp_path)}))
    assert hook_cli_main(['PreToolUse']) == 0
    captured = capsys.readouterr()
    assert captured.out == '' and 'the run fell' in captured.err


def test_list_prints_the_registry_and_errors_exit_one(monkeypatch, capsys):
    """`--list` names package, name, events, tools, kind, hosts, budget and valve; errors exit 1."""
    records = [HookRecord(name='demo_hook', events=('PreToolUse',), kind='gate',
                          run='demo_hooks:deny', tools=('Bash',), hosts=('dsh',),
                          budget_ms=250, valve='DEMO_PASS', package='demo')]
    monkeypatch.setattr('clacoto.hook_.hook_record.hook_record_discover',
                        lambda: _discovered(records, [{'package': 'broken', 'reason': 'no import'}]))
    assert hook_cli_main(['--list']) == 1
    out = capsys.readouterr().out
    for word in ('demo', 'demo_hook', 'PreToolUse', 'gate', 'Bash', 'dsh', '250', 'DEMO_PASS',
                 'broken', 'no import'):
        assert word in out


def test_list_json_shape_and_clean_exit(monkeypatch, capsys):
    """`--list --json` prints the rows as JSON; no errors — exit 0."""
    records = [HookRecord(name='demo_hook', events=('Stop',), kind='gate',
                          run='demo_hooks:deny', package='demo')]
    monkeypatch.setattr('clacoto.hook_.hook_record.hook_record_discover',
                        lambda: _discovered(records))
    assert hook_cli_main(['--list', '--json']) == 0
    got = json.loads(capsys.readouterr().out)
    assert got['errors'] == [] and got['records'][0]['name'] == 'demo_hook'
    assert got['records'][0]['events'] == ['Stop']


def test_the_launcher_names_still_answer_the_same(tmp_path, monkeypatch):
    """`claude_plugin_launcher_project` / `_everywhere` delegate to the moved code."""
    from claude_plugin import claude_plugin_launcher
    (tmp_path / '.clacoto').mkdir()
    assert claude_plugin_launcher.claude_plugin_launcher_project(str(tmp_path)) == tmp_path
    monkeypatch.setenv('CLAUDE_PLUGIN_OPTION_EVERYWHERE', '1')
    assert claude_plugin_launcher.claude_plugin_launcher_everywhere() is True


def test_project_finds_a_plugin_package_inside_a_shared_repository(tmp_path):
    """The plugin's own package root wins over the git top of a multi-plugin repository."""
    plugins = tmp_path / 'plugins'
    plugin = plugins / 'alpha'
    (plugin / '.clacoto').mkdir(parents=True)
    (plugin / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    subprocess.run(['git', 'init', '-q'], cwd=plugins, check=True)
    deep = plugin / 'src' / 'pkg'
    deep.mkdir(parents=True)

    assert clacoto_hook_project(str(deep)) == plugin


def test_project_answers_nested_pyproject_worktree_and_plugins(tmp_path):
    """Real git: nested pyproject never wins; a worktree answers its own project; plugins answer themselves."""
    repo = _real_repo(tmp_path, 'repo')
    (repo / '.clacoto').mkdir()
    (repo / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (repo / 'backend' / 'src').mkdir(parents=True)
    (repo / 'backend' / 'pyproject.toml').write_text('[project]\nname = "backend"\n', encoding='utf-8')
    _commit(repo)

    assert clacoto_hook_project(str(repo / 'backend' / 'src')) == repo.resolve()
    worktree = tmp_path / 'worktree'
    _git(repo, 'worktree', 'add', '-q', '--detach', str(worktree))
    (worktree / 'backend' / 'src').mkdir(parents=True)
    assert clacoto_hook_project(str(worktree / 'backend' / 'src')) == worktree.resolve()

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
    (beta / 'pyproject.toml').write_text('[project]\nname = "beta"\n', encoding='utf-8')
    _commit(plugins)

    assert clacoto_hook_project(str(alpha / 'src')) == alpha.resolve()
    assert clacoto_hook_project(str(beta / 'src')) == beta.resolve()
    plugins_worktree = tmp_path / 'plugins-worktree'
    _git(plugins, 'worktree', 'add', '-q', '--detach', str(plugins_worktree))
    (plugins_worktree / 'alpha' / 'src').mkdir(parents=True)
    (plugins_worktree / 'beta' / 'src').mkdir(parents=True)
    assert clacoto_hook_project(str(plugins_worktree / 'alpha' / 'src')) == \
        (plugins_worktree / 'alpha').resolve()
    assert clacoto_hook_project(str(plugins_worktree / 'beta' / 'src')) == \
        (plugins_worktree / 'beta').resolve()








def _stdin(payload) -> io.TextIOWrapper:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return io.TextIOWrapper(io.BytesIO(raw))


def _discovered(records, errors=()):
    return {'records': records, 'errors': list(errors)}
