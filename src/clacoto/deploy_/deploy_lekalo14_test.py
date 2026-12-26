"""Tests for `deploy_lekalo14`: every run of the check leaves one event with what it found."""
import ast
import subprocess
from pathlib import Path

from clacoto.clacoto import clacoto_journal
from clacoto.deploy_ import deploy_lekalo14

ROOT = Path(__file__).resolve().parents[3]


def test_a_clean_run_is_counted(tmp_path, monkeypatch):
    """The numbers of the report go to the event."""
    seen = _answers(tmp_path, monkeypatch, 'OK      2100 files, 24 patterns, 22 validators, 4.4 s\n'
                                           'lock    11022 rules, 0 lost, 3 added since origin/master', 0)
    assert deploy_lekalo14.deploy_lekalo14_run(tmp_path, 'land').returncode == 0
    (kind, event), = seen
    assert kind == 'lekalo14.check' and clacoto_journal.clacoto_journal_check(kind, event)[0] == 'ok'
    assert event.pop('seconds') >= 0
    assert event == {'repo': tmp_path.name, 'root': str(tmp_path), 'stage': 'land', 'ok': True, 'errors': 0, 'by_rule': {},
                     'files': 2100, 'patterns': 24, 'validators': 22, 'rules': 11022, 'lost': 0}


def test_faults_are_counted_per_rule(tmp_path, monkeypatch):
    """Two rules, three faults."""
    seen = _answers(tmp_path, monkeypatch, 'ERRORS  3 in 2 files\n\na.py:1  tool: add the page\n'
                                           'a.py:4  tool: add the test\nb.md:2  page: add the title', 1)
    deploy_lekalo14.deploy_lekalo14_run(tmp_path, 'release')
    event = seen[0][1]
    assert (event['ok'], event['errors'], event['by_rule']) == (False, 3, {'tool': 2, 'page': 1})


def test_a_line_of_a_pattern_is_recorded_whole(tmp_path, monkeypatch):
    """The line itself may hold a colon: the order after it says whether it is missing or forbidden."""
    seen = _answers(tmp_path, monkeypatch, 'a.py:1  Documentation: *: add the line\n'
                                           'b.py:1  print(*: remove the line', 1)
    deploy_lekalo14.deploy_lekalo14_run(tmp_path, 'land')
    assert seen[0][1]['by_rule'] == {'Line is missing: Documentation: *': 1, 'Line is forbidden: print(*': 1}


def test_a_failure_without_a_line_is_one_error(tmp_path, monkeypatch):
    """A run that broke before it judged anything is never written down as clean."""
    seen = _answers(tmp_path, monkeypatch, 'no answer', 1)
    deploy_lekalo14.deploy_lekalo14_run(tmp_path, 'land')
    assert (seen[0][1]['ok'], seen[0][1]['errors']) == (False, 1)


def test_a_connected_project_is_judged_once_per_state(tmp_path, monkeypatch):
    """The same files are not judged again; a changed file is, and a folder without patterns never."""
    root, plain = tmp_path / 'shop', tmp_path / 'plain'
    (root / '.lekalo14').mkdir(parents=True)
    plain.mkdir()
    (root / '.lekalo14/patterns.yaml').write_text('', encoding='utf-8')
    for args in (('init', '-q'), ('add', '-A'), ('-c', 'user.name=a', '-c', 'user.email=a@b.c', 'commit', '-qm', 'one')):
        subprocess.run(('git', *args), cwd=root, check=True)
    seen = _answers(tmp_path, monkeypatch, 'OK      1 files, 1 patterns, 0 validators, 0.1 s', 0)
    monkeypatch.setattr(deploy_lekalo14, 'clacoto_journal_events', lambda kind: [{'payload': one} for _kind, one in seen])
    judge = lambda: deploy_lekalo14.deploy_lekalo14_report([root, plain])  # noqa: E731
    assert (judge(), judge()) == ([str(root)], [])
    (root / 'new.py').write_text('x = 1', encoding='utf-8')
    assert (judge(), judge()) == ([str(root)], [])
    (root / '.lekalo14/patterns.yaml').write_text('a: 1', encoding='utf-8')
    assert (judge(), judge()) == ([str(root)], [])
    assert [(one['repo'], one['stage'], one['ok']) for _kind, one in seen] == [('shop', 'report', True)] * 3


def test_a_project_whose_check_hangs_does_not_hold_the_report(tmp_path, monkeypatch, capsys):
    """The report goes on without the numbers of that project."""
    root = tmp_path / 'shop'
    (root / '.lekalo14').mkdir(parents=True)
    (root / '.lekalo14/patterns.yaml').write_text('', encoding='utf-8')
    seen = _answers(tmp_path, monkeypatch, '', 0)
    monkeypatch.setattr(deploy_lekalo14, 'clacoto_journal_events', lambda kind: [])
    monkeypatch.setattr(deploy_lekalo14, '_state', lambda root: 'now')

    def hang(*_args, **_rest):
        raise subprocess.TimeoutExpired('lekalo14', 60)

    monkeypatch.setattr(deploy_lekalo14, 'deploy_lekalo14_run', hang)
    assert deploy_lekalo14.deploy_lekalo14_report([root]) == [] and not seen
    assert 'lekalo14 check of shop' in capsys.readouterr().err


def test_neither_hooks_nor_test_runs_start_the_check():
    """`lekalo14` is a check of its own: no hook and no part of a test run imports or starts it."""
    from clacoto.clacoto.clacoto_tests_seam import clacoto_tests_seam_subscription
    assert 'lekalo14' not in clacoto_tests_seam_subscription()['lints']
    for path in (ROOT / 'hooks').rglob('*.py'):
        words = {node.value for node in ast.walk(ast.parse(path.read_text(encoding='utf-8')))
                 if isinstance(node, ast.Constant) and isinstance(node.value, str) and '\n' not in node.value}
        assert not [one for one in words if 'lekalo14' in one], path


def _answers(tmp_path, monkeypatch, text: str, code: int) -> list:
    """Stand a command with a fixed answer in for the installed one; give the list the events go to."""
    command = tmp_path / 'lekalo14'
    command.write_text(f"#!/bin/sh\ncat <<'END'\n{text}\nEND\nexit {code}\n", encoding='utf-8')
    command.chmod(0o755)
    monkeypatch.setattr(deploy_lekalo14, 'deploy_lekalo14_command', lambda: command)
    seen = []
    monkeypatch.setattr(deploy_lekalo14, 'clacoto_journal_append',
                        lambda kind, payload, **_rest: seen.append((kind, payload)))
    return seen
