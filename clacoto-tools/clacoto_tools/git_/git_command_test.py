"""Checks for git_command: the shared runner keeps git's answer and judges nothing."""
import subprocess

import pytest

from clacoto_tools.git_ import git_command as m


def test_run_keeps_the_return_code_and_both_streams(tmp_path):
    """A failing git call comes back as (code, stdout, stderr), not an exception."""
    rc, out, err = m.git_command_run(tmp_path, 'rev-parse', 'HEAD')
    assert rc != 0 and out == '' and err.strip()


def test_need_raises_with_gits_words_on_a_refusal(tmp_path):
    """A command whose answer is needed raises on a non-zero code."""
    with pytest.raises(RuntimeError, match='rev-parse'):
        m.git_command_need(tmp_path, 'rev-parse', 'no-such-ref')


def test_ask_returns_empty_on_a_refusal(tmp_path):
    """A fact question answers empty on a refusal, never raises."""
    assert m.git_command_ask(tmp_path, 'rev-parse', 'no-such-ref') == ''


def test_need_returns_stripped_stdout(tmp_path):
    """A successful answer comes back stripped of trailing whitespace."""
    _init(tmp_path)
    (tmp_path / 'a.txt').write_text('one\n')
    subprocess.run(['git', 'add', 'a.txt'], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(['git', 'commit', '-qm', 'init: one'], cwd=tmp_path, check=True, capture_output=True)
    assert m.git_command_need(tmp_path, 'rev-parse', '--abbrev-ref', 'HEAD') == 'master'


def test_run_raises_when_git_cannot_run(monkeypatch, tmp_path):
    """An OS refusal (no git, a timeout) raises in the runner itself."""
    def boom(*a, **kw):
        raise subprocess.TimeoutExpired('git', 1)
    monkeypatch.setattr(m.subprocess, 'run', boom)
    with pytest.raises(RuntimeError, match='git rev-parse'):
        m.git_command_run(tmp_path, 'rev-parse', 'HEAD')


def _init(repo):
    subprocess.run(['git', '-c', 'init.defaultBranch=master', 'init', '-q'],
                 cwd=repo, check=True, capture_output=True)
