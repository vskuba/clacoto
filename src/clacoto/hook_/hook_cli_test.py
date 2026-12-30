"""Tests for the `clacoto-hook` console script and its project detection.

Search: clacoto-hook tests, hook_cli tests, clacoto_hook_project tests
"""
import io
import json
import os
import subprocess
import sys

import pytest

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


def _stdin(payload) -> io.TextIOWrapper:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return io.TextIOWrapper(io.BytesIO(raw))


def _discovered(records, errors=()):
    return {'records': records, 'errors': list(errors)}
