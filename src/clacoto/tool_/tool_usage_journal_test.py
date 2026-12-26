"""Tests for the usage journal leaf: the one journal-file rule and the merged-stream read."""
import json

import pytest

from clacoto.tool_ import tool_usage_journal as journal


def test_journal_path_argument_wins_over_environment(tmp_path, monkeypatch):
    """An explicit path is taken as-is, whatever the environment says."""
    explicit = tmp_path / 'explicit.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'env.jsonl'))
    assert journal.tool_usage_journal_path(str(explicit)) == explicit
    assert journal.tool_usage_journal_path(explicit) == explicit


def test_journal_path_environment_wins_over_the_default(tmp_path, monkeypatch):
    """With no argument the `TOOL_USAGE_FILE` environment names the journal."""
    env_file = tmp_path / 'env.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(env_file))
    assert journal.tool_usage_journal_path() == env_file
    assert journal.tool_usage_journal_path('') == env_file


def test_journal_path_default_without_argument_or_environment(monkeypatch):
    """No argument and no environment — the module default `TOOL_USAGE_FILE`."""
    monkeypatch.delenv('TOOL_USAGE_FILE', raising=False)
    assert journal.tool_usage_journal_path() == journal.TOOL_USAGE_FILE
    assert journal.tool_usage_journal_path('') == journal.TOOL_USAGE_FILE


def test_journal_load_reads_the_environment_file(tmp_path, monkeypatch):
    """The load uses the same one rule: an env-named legacy file is read without an argument."""
    legacy = tmp_path / 'usage.jsonl'
    legacy.write_text(json.dumps({'t': 1_900_000_000, 'kind': 'run', 'name': 'demo_.demo_tool',
                                  'session': 's1'}) + '\n', encoding='utf-8')
    monkeypatch.setenv('TOOL_USAGE_FILE', str(legacy))
    monkeypatch.setenv('CLACOTO_JOURNAL_READ', '0')   # legacy alone: the journal half stays out
    events = journal.tool_usage_journal_load()
    assert [event['name'] for event in events] == ['demo_.demo_tool']
