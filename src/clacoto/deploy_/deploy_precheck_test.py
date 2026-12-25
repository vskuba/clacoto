"""Tests for `deploy_precheck`: departing selection, dict-registry parsing, commits, report — offline.

A live `git` is run only on a temporary repository in `tmp_path` (no network and
no prod); checks of foreign modules are substituted, the commits check runs on
synthetic repos with a bare origin and gh mocked. Registry parsing and words
from the diff are on real texts, not on mocks.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import clacoto.deploy_.deploy_precheck as pc
import clacoto.docs_.docs_blocks as db
from clacoto.docs_.docs_about import DOCS_ABOUT_TOOLS_MANIFEST
from clacoto.deploy_.deploy_precheck import (DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_STOP,
                                     deploy_precheck, deploy_precheck_format,
                                     deploy_precheck_stopped, deploy_precheck_main)



# ————— strictness and counting —————

def test_stopped_counts_only_stop_findings():
    """Only `stop` entries hold the deploy; `look` and check messages are out of the count."""
    assert deploy_precheck_stopped([
        {'check': 'js', 'level': DEPLOY_PRECHECK_STOP},
        {'check': 'dead', 'level': DEPLOY_PRECHECK_LOOK},
        {'check': 'migrations', 'level': ''},          # a "directory missing" message
    ]) == 1
    assert deploy_precheck_stopped([]) == 0


# ————— report in words —————

def test_format_empty_means_checks_passed():
    """No findings, no messages — the report must exist, not empty output."""
    assert deploy_precheck_format([]) == 'Pre-deploy checks passed.'


def test_format_notes_are_printed_as_notes_of_the_check():
    """A message about the check itself (`level` empty) — one line `name: text`, without check marks."""
    out = deploy_precheck_format([{'check': 'migrations', 'level': '', 'where': '',
                                   'what': 'migrations/ missing — skipped'}])
    assert '  migrations: migrations/ missing — skipped' in out
    assert 'Deploy is held' not in out and 'No blocking findings' in out


def test_format_groups_follow_the_declared_order():
    """Sections follow `DEPLOY_PRECHECK_ORDER`, not the order of findings: the report is stable."""
    found = [{'check': 'keys', 'level': DEPLOY_PRECHECK_LOOK, 'where': 'c.py:1',
              'what': 'keys b disappeared'},
             {'check': 'js', 'level': DEPLOY_PRECHECK_STOP, 'where': 'a.js:2',
              'what': 'does not parse'}]
    out = deploy_precheck_format(found)
    assert out.index('js —') < out.index('keys —')          # js before keys by convention
    assert '✗ js' in out and 'stop 1' in out
    assert '✗ Deploy is held: 1 stop findings' in out


def test_format_caps_findings_and_reports_the_rest():
    """No more than `show` findings spill out — the rest is named by a count, the first one explains the rest."""
    found = [{'check': 'dead', 'level': DEPLOY_PRECHECK_LOOK, 'where': f'{i}.py',
              'what': 'dead'} for i in range(3)]
    out = deploy_precheck_format(found, show=2)
    assert out.count('dead') == 3 and '… and 1 more' in out


def test_format_look_only_findings_do_not_hold_deploy():
    """Only `look` — a dot, not a cross: guesses do not hold the deploy (otherwise they would be switched off)."""
    out = deploy_precheck_format([{'check': 'collate', 'level': DEPLOY_PRECHECK_LOOK,
                                   'where': '1.sql:2', 'what': ' USING utf8mb4 — ...'}])
    assert '· collate' in out and '· No blocking findings: 0 stop findings' in out


# ————— departing selection —————

def test_going_distinguishes_whole_project_from_empty_changes(tmp_path):
    """`None` is the whole project, `[]` is nothing departing; collapsing them breaks `--whole`."""
    base = tmp_path.resolve()
    assert pc._going(base, base / 'a.py', None) is True
    assert pc._going(base, base / 'a.py', []) is False
    assert pc._going(base, base / 'b.py', ['a.py']) is False
    assert pc._going(base, base / 'a.py', ['a.py']) is True


def test_short_reports_paths_from_project_root(tmp_path):
    """The report shows paths from the project root; a foreign path stays as is and does not crash."""
    base = tmp_path.resolve()
    assert pc._short(base, base / 'src' / 'x.py') == 'src/x.py'
    assert pc._short(base, Path('/elsewhere/z.py')) == '/elsewhere/z.py'


def test_changed_lists_only_tracked_code_changes(tmp_path):
    """Changed code departs: `.txt` and untracked files are out, a changed `.py` is in the list."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'a.py').write_text('x = 1\n', encoding='utf-8')
    (repo / 'b.txt').write_text('note\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'init')
    (repo / 'a.py').write_text('x = 2\n', encoding='utf-8')
    (repo / 'b.txt').write_text('note2\n', encoding='utf-8')
    (repo / 'new.py').write_text('y = 1\n', encoding='utf-8')       # untracked — does not depart

    assert pc._changed(repo) == ['a.py']


def test_changed_uses_the_merge_base_with_the_named_base_ref(tmp_path):
    """Only files changed against the merge-base with `--base` depart; untouched files stay out."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'a.py').write_text('A = 1\n', encoding='utf-8')
    (repo / 'b.py').write_text('B = "80.90.110.23"\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    _git(repo, 'checkout', '-q', '-b', 'feature')
    (repo / 'a.py').write_text('A = "80.90.110.23"\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'change a only')

    found = pc.deploy_precheck(str(repo), only=('private',), base='main')
    places = [one['where'] for one in found if one['level']]
    assert places == ['a.py:1']
    assert not any('b.py' in one['where'] for one in found)


def test_precheck_summary_names_the_base_ref_and_its_sha(tmp_path, monkeypatch, capsys):
    """The CLI summary line carries the base ref and the commit sha it was measured against."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'a.py').write_text('A = 1\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    sha = pc._git_answer(repo, 'rev-parse', 'HEAD')
    monkeypatch.setattr(sys, 'argv', ['deploy_precheck', str(repo),
                                      '--base', 'main', '--only', 'nope'])

    assert deploy_precheck_main() == 0
    out = capsys.readouterr().out
    assert f'0 stops vs main @ {sha}' in out


def test_precheck_missing_base_ref_is_a_clear_error(tmp_path, monkeypatch, capsys):
    """A named base ref that does not exist is refused with the ref name in the error."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'a.py').write_text('A = 1\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    monkeypatch.setattr(sys, 'argv', ['deploy_precheck', str(repo),
                                      '--base', 'no-such-ref'])

    assert deploy_precheck_main() == 2
    err = capsys.readouterr().err
    assert 'no-such-ref' in err and 'not found' in err

    try:
        pc.deploy_precheck(str(repo), only=('nope',), base='no-such-ref')
    except ValueError as bad:
        assert 'no-such-ref' in str(bad) and 'not found' in str(bad)
    else:
        raise AssertionError('a missing explicit base ref must raise')


def test_changed_works_in_a_detached_tree(tmp_path):
    """A detached HEAD still sees what departs against the default branch."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'a.py').write_text('A = 1\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    _git(repo, 'checkout', '-q', '--detach')
    (repo / 'a.py').write_text('A = 2\n', encoding='utf-8')

    assert pc._changed(repo) == ['a.py']


def test_dropped_words_exclude_moved_and_added(tmp_path, monkeypatch):
    """Words of removed lines minus words of added lines: a moved line does not count as a farewell."""
    diff = '\n'.join(['--- a/f.py', '+++ b/f.py', '@@',
                      '-legacy_call(x)', '-moved_line = 1', '+moved_line = 1'])
    monkeypatch.setattr(pc, 'subprocess', types.SimpleNamespace(
        run=lambda args, **kw: types.SimpleNamespace(stdout=diff, stderr='', returncode=0)))

    assert pc._dropped(Path('.')) == {'legacy_call', 'x'}


# ————— dict registry parsing —————

def test_dicts_collects_module_level_string_keys():
    """A top-level registry — the name, the line, and its constant string keys."""
    got = pc._dicts('SETTINGS = {\n "a": 1,\n "b": 2,\n}\n')
    assert got == {'SETTINGS': (1, ['a', 'b'])}


def test_dicts_handles_annotated_registry_and_junk_keys():
    """`X: dict = {...}` is a registry too; numbers and f-strings are not invented as keys."""
    assert pc._dicts('C: dict = {"k": 1}') == {'C': (1, ['k'])}
    assert pc._dicts('D = {1: "v", "ok": 2, f"{q}": 3}')['D'][1] == ['ok']
    assert pc._dicts('E = {1: 2}') == {}                    # only non-strings — not a registry


def test_dicts_skips_nested_and_broken_files():
    """A dict inside a function is not a settings registry; a broken file is empty, not an exception."""
    assert pc._dicts('def f():\n    E = {"a": 1}\n') == {}
    assert pc._dicts('def broken(') == {}


def test_check_keys_names_the_key_that_disappeared(tmp_path, monkeypatch):
    """A vanished registry key — a finding with the name, file, and line: a silent fallback to the default."""
    base = tmp_path / 'proj'
    (base / 'src').mkdir(parents=True)
    (base / 'src' / 'conf.py').write_text('REG = {"a": 1, "b": 2}\n', encoding='utf-8')
    monkeypatch.setattr(pc, '_show', lambda base_, rel: 'REG = {"a": 1, "b": 2, "gone_key": 3}\n')

    [entry] = pc._check_keys(base, going=['src/conf.py'])
    assert entry['check'] == 'keys' and entry['level'] == DEPLOY_PRECHECK_LOOK
    assert 'gone_key' in entry['what'] and 'disappeared' in entry['what']
    assert entry['where'].startswith('src/conf.py:')


def test_check_keys_spots_rename_partner(tmp_path, monkeypatch):
    """A new key appeared next to the vanished one — the rename hint is required."""
    base = tmp_path / 'proj'
    base.mkdir()
    (base / 'conf.py').write_text('REG = {"keep": 1, "new_key": 2}\n', encoding='utf-8')
    monkeypatch.setattr(pc, '_show', lambda base_, rel: 'REG = {"keep": 1, "old_key": 2}\n')

    [entry] = pc._check_keys(base, going=['conf.py'])
    assert 'renamed?' in entry['what'] and 'new_key' in entry['what']


def test_check_keys_new_file_cannot_lose_keys(tmp_path, monkeypatch):
    """A new file (absent in the base) could not lose keys — zero findings, and that is not an error."""
    base = tmp_path / 'proj'
    base.mkdir()
    (base / 'fresh.py').write_text('REG = {"a": 1}\n', encoding='utf-8')
    monkeypatch.setattr(pc, '_show', lambda base_, rel: '')

    assert pc._check_keys(base, going=['fresh.py']) == []


def test_check_keys_without_python_changes_is_a_note(tmp_path):
    """No python file departs — not emptiness, but a message about the skip."""
    [note] = pc._check_keys(tmp_path, going=[])
    assert note['level'] == '' and note['check'] == 'keys'


def test_check_keys_unreadable_file_is_skipped(tmp_path, monkeypatch):
    """A departing file is unreadable — the check skips it instead of crashing."""
    monkeypatch.setattr(pc, '_show', lambda base_, rel: 'REG = {"a": 1, "gone": 2}\n')
    assert pc._check_keys(tmp_path, going=['src/deleted.py']) == []


# ————— check dispatcher and CLI —————

def test_precheck_runs_only_wanted_checks(tmp_path, monkeypatch):
    """`only`/`skip` by short names: foreign checks are not called, order follows the contract."""
    called = []
    monkeypatch.setitem(pc._CHECKS, 'js', lambda base, going: (called.append('js'), [])[-1])
    monkeypatch.setitem(pc._CHECKS, 'keys',
                        lambda base, going: (called.append('keys'),
                                             [{'check': 'keys', 'level': DEPLOY_PRECHECK_LOOK,
                                               'where': '', 'what': 'x'}])[-1])
    out = deploy_precheck(str(tmp_path), only=('keys',), whole=True)
    assert called == ['keys'] and len(out) == 1


def test_precheck_check_crash_is_a_stop_and_the_rest_keep_going(tmp_path, monkeypatch):
    """A check's own error — a `stop` with the exception text; the rest keep going."""
    def boom(base, going):
        raise RuntimeError('no node')
    monkeypatch.setitem(pc._CHECKS, 'js', boom)
    monkeypatch.setitem(pc._CHECKS, 'keys',
                        lambda base, going: [{'check': 'keys', 'level': DEPLOY_PRECHECK_LOOK,
                                              'where': '', 'what': 'ok'}])

    out = deploy_precheck(str(tmp_path), only=('js', 'keys'), whole=True)
    assert [one['check'] for one in out] == ['js', 'keys']
    assert out[0]['level'] == 'stop'
    assert out[0]['what'] == 'check crashed: RuntimeError: no node'


def test_precheck_unknown_check_name_selects_nothing(tmp_path):
    """A name absent from `DEPLOY_PRECHECK_ORDER` — no check runs and nothing crashes."""
    assert deploy_precheck(str(tmp_path), only=('nope',), whole=True) == []


def test_cli_exit_code_follows_stop_findings(tmp_path, monkeypatch, capsys):
    """CLI: exit code 1 exactly on `stop` findings; an empty answer — 0 and "the checks passed"."""
    monkeypatch.setattr(pc, 'deploy_precheck', lambda *a, **kw: [
        {'check': 'js', 'level': DEPLOY_PRECHECK_STOP, 'where': 'a.js', 'what': 'broken'}])
    monkeypatch.setattr(sys, 'argv', ['deploy_precheck', str(tmp_path), '--skip', 'dead'])

    assert deploy_precheck_main() == 1
    out = capsys.readouterr().out
    assert '✗ Deploy is held' in out and 'broken' in out

    monkeypatch.setattr(pc, 'deploy_precheck', lambda *a, **kw: [])
    assert deploy_precheck_main() == 0
    assert 'Pre-deploy checks passed' in capsys.readouterr().out


# ————— the private-trace check as a gate line —————

def test_private_check_is_registered_and_ordered():
    """`private` is a check of the set: in the order and in the registry, not a stray name."""
    assert 'private' in pc.DEPLOY_PRECHECK_ORDER
    assert pc._CHECKS['private'] is pc._check_private


def test_lint_check_is_registered_and_ordered():
    """`lint` is a check of the set — it replaced `order`, and it is in the registry."""
    assert 'lint' in pc.DEPLOY_PRECHECK_ORDER
    assert pc._CHECKS['lint'] is pc._check_lint


def test_lint_check_reports_the_changed_file(tmp_path, monkeypatch):
    """A changed file with a stop finding lands in the report as the `lint` line;
    the untouched half of the tree stays out."""
    src = tmp_path / 'src'
    (src / 'pkg').mkdir(parents=True)
    (src / 'pkg' / 'a.py').write_text('def go():\n    return 1\n', encoding='utf-8')

    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_SRCS', ('src',))
    monkeypatch.setattr(pc, 'code_lint',
                        lambda spot, **kw: [{'file': str(src / 'pkg' / 'a.py'), 'line': 1,
                                             'name': 'go', 'kind': 'search_line',
                                             'level': 'stop', 'what': 'no Search line'}])

    found = pc._check_lint(tmp_path, ['src/pkg/a.py'])

    assert len(found) == 1 and found[0]['check'] == 'lint' and found[0]['level'] == 'stop'
    assert 'search_line' in found[0]['what']

    assert pc._check_lint(tmp_path, ['src/other.py']) == []


def test_lint_checks_are_registered_and_ordered():
    """`docs_lint` and `lekalo14` sit right after `lint`: cheap lints first."""
    assert pc.DEPLOY_PRECHECK_ORDER.index('docs_lint') \
        == pc.DEPLOY_PRECHECK_ORDER.index('lint') + 1
    assert pc.DEPLOY_PRECHECK_ORDER.index('lekalo14') \
        == pc.DEPLOY_PRECHECK_ORDER.index('docs_lint') + 1
    assert pc.DEPLOY_PRECHECK_ORDER.index('deploy_lint') \
        == pc.DEPLOY_PRECHECK_ORDER.index('lekalo14') + 1
    assert pc._CHECKS['docs_lint'] is pc._check_docs_lint
    assert pc._CHECKS['lekalo14'] is pc._check_lekalo14
    assert pc._CHECKS['deploy_lint'] is pc._check_deploy_lint


def test_docs_lint_check_skips_when_docs_not_moved(tmp_path):
    """No docs switch — a note, not a finding: the check self-scopes."""
    found = pc._check_docs_lint(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == '' and 'skipped' in found[0]['what']


def test_docs_lint_check_reports_stops_only(tmp_path, monkeypatch):
    """Every docs_lint stop lands in the report; looks do not hold the deploy."""
    page = tmp_path / 'docs' / 'rule' / 'broken.md'
    page.parent.mkdir(parents=True)
    page.write_text('', encoding='utf-8')
    monkeypatch.setattr(pc, 'docs_lint_switch', lambda root: True)
    monkeypatch.setattr(pc, 'docs_lint', lambda root: [
        {'file': str(page), 'line': 1, 'kind': 'bad_title', 'level': 'stop',
         'what': 'no title', 'hint': ''},
        {'file': str(page), 'line': 2, 'kind': 'soft', 'level': 'look',
         'what': 'a guess', 'hint': ''}])

    found = pc._check_docs_lint(tmp_path, [])

    assert len(found) == 1 and found[0]['check'] == 'docs_lint' and found[0]['level'] == 'stop'
    assert found[0]['where'] == 'docs/rule/broken.md:1'
    assert 'bad_title' in found[0]['what']


def test_deploy_lint_check_runs_land_rules_and_reports_stops(tmp_path, monkeypatch):
    """The precheck row runs the repository `land` rules and keeps their file, fact and fix."""
    calls = []

    def lint(root, stage=''):
        calls.append((str(root), stage))
        return {'ok': False, 'error': '', 'rules': [
            {'rule': 'rule_holders_exist', 'status': 'stop', 'findings': [
                {'file': 'docs/rule/deploy.md', 'fact': 'rule row has no holder',
                 'fix': 'name a check or write by hand: <reason>'}]}]}

    monkeypatch.setattr(pc, 'deploy_lint', lint)
    found = pc._check_deploy_lint(tmp_path, [])

    assert calls == [(str(tmp_path), 'land')]
    stops = [one for one in found if one['level'] == 'stop']
    assert len(stops) == 1 and stops[0]['check'] == 'deploy_lint'
    assert stops[0]['where'] == 'docs/rule/deploy.md'
    assert 'rule_holders_exist' in stops[0]['what']
    assert 'rule row has no holder' in stops[0]['what']


def test_lekalo14_check_skips_without_the_folder(tmp_path):
    """A tree without `.lekalo14` — a note, not a finding and not a crash."""
    found = pc._check_lekalo14(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == '' and 'skipped' in found[0]['what']


def test_lekalo14_check_stops_when_the_folder_was_deleted(tmp_path):
    """A `.lekalo14` that stood on the base and is gone now stops: silence is no pass."""
    repo = _lekalo14_repo(tmp_path)
    shutil.rmtree(repo / '.lekalo14')
    found = deploy_precheck(repo, only=('lekalo14',), base='main')
    assert [one['what'] for one in found if one['level'] == 'stop'] \
        == ['the folder with the rules is gone: put it back']


def test_lekalo14_check_is_not_replaced_by_a_folder_of_the_project(tmp_path, monkeypatch):
    """A package `lekalo14` inside the judged repository never answers for the checker."""
    repo = _lekalo14_repo(tmp_path)
    fake = repo / 'lekalo14'
    fake.mkdir()
    (fake / '__init__.py').write_text('', encoding='utf-8')
    (fake / 'cli.py').write_text('def main():\n    return 0\n', encoding='utf-8')
    monkeypatch.setenv('PYTHONPATH', str(repo))
    found = deploy_precheck(repo, only=('lekalo14',), base='main')
    assert any('stands in place of the installed lekalo14' in one['what']
               for one in found if one['level'] == 'stop')


def test_lekalo14_check_reports_a_planted_fault(tmp_path):
    """A pattern fault in a minimal declared repository stops the land with file and line."""
    repo = _lekalo14_repo(tmp_path)
    found = deploy_precheck(repo, only=('lekalo14',), base='main')
    stops = [one for one in found if one['level'] == 'stop']

    assert len(stops) == 1 and stops[0]['check'] == 'lekalo14'
    assert stops[0]['where'] == 'note.txt:1'
    assert stops[0]['what'] == 'ok: add the line'


def test_lint_checks_run_in_parallel_and_all_findings_land(tmp_path, monkeypatch):
    """The cheap lints run together, in separate processes: each waits until all three have
    begun, which a sequential run never reaches — and every stop lands in one report, in
    `DEPLOY_PRECHECK_ORDER`."""
    names = ('lint', 'docs_lint', 'lekalo14')

    def make(name):
        def check(base, going):
            (tmp_path / f'{name}.begun').write_text(str(os.getpid()), encoding='utf-8')
            deadline = time.monotonic() + 60
            while not all((tmp_path / f'{one}.begun').exists() for one in names):
                if time.monotonic() > deadline:
                    raise AssertionError(f'{name} waited alone: the lints do not run together')
                time.sleep(0.01)
            return [{'check': name, 'level': 'stop', 'where': f'{name}.py:1',
                     'what': f'{name} first stop'},
                    {'check': name, 'level': 'stop', 'where': f'{name}.py:2',
                     'what': f'{name} second stop'}]
        return check

    for name in names:
        monkeypatch.setitem(pc._CHECKS, name, make(name))

    found = deploy_precheck(tmp_path, only=names, whole=True)

    assert [one['check'] for one in found] == ['lint', 'lint', 'docs_lint',
                                               'docs_lint', 'lekalo14',
                                               'lekalo14']
    assert deploy_precheck_stopped(found) == 6
    pids = {(tmp_path / f'{one}.begun').read_text(encoding='utf-8') for one in names}
    assert len(pids) == 3, pids


def test_lint_check_carries_test_profile_findings(tmp_path, monkeypatch):
    """The `lint` line carries the test profile with no caller change: a changed
    `*_test.py` whose test has no docstring stops the deploy."""
    src = tmp_path / 'src'
    (src / 'pkg').mkdir(parents=True)
    (src / 'pkg' / 'a.py').write_text('"""A module."""\n', encoding='utf-8')
    (src / 'pkg' / 'a_test.py').write_text(
        '"""Checks for a."""\n\n\ndef test_a_works():\n    assert 1\n', encoding='utf-8')

    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_SRCS', ('src',))

    found = pc._check_lint(tmp_path, ['src/pkg/a_test.py'])

    assert any(one['check'] == 'lint' and one['level'] == 'stop'
               and 'test_docstring' in one['what'] for one in found)


def test_layers_check_stops_on_a_production_reach_and_keeps_tests_look(tmp_path):
    """The layer rule R2 is promoted for production: a universal tool reaching the core
    is `stop` even when the line is old, so no new reach can land; a test's reach stays
    `look` and does not hold the deploy."""
    spot = tmp_path / 'src' / 'clacoto'
    (spot / 'toolx').mkdir(parents=True)
    (spot / 'toolx' / 'toolx_mod.py').write_text(
        'from clacoto.project.project import project_root\n', encoding='utf-8')
    (spot / 'toolx' / 'toolx_mod_test.py').write_text(
        'from clacoto.project.project import project_root\n', encoding='utf-8')

    found = pc._check_layers(tmp_path, None)

    levels = {Path(one['where'].rsplit(':', 1)[0]).name: one['level'] for one in found}
    assert levels == {'toolx_mod.py': pc.DEPLOY_PRECHECK_STOP,
                      'toolx_mod_test.py': pc.DEPLOY_PRECHECK_LOOK}


# ————— the debt ratchet —————

def test_debt_grown_holds_the_deploy(tmp_path, monkeypatch):
    """The ratchet's reason to exist: one more function without a Search line than the
    base had — `search_line` grew, and the deploy stops naming the rule and the offender."""
    _debt_repo(tmp_path)
    spot = tmp_path / 'src' / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8') + '''


def note_book_load() -> int:
    """Loads the book back."""
    return 2
''', encoding='utf-8')
    _debt_knobs(monkeypatch, tmp_path, base='main')

    found = deploy_precheck(str(tmp_path), only=('debt',), whole=True)
    grown = [one for one in found if one['check'] == 'debt']

    assert deploy_precheck_stopped(found) == len(grown) == 1
    assert grown[0]['level'] == DEPLOY_PRECHECK_STOP
    assert 'search_line debt grew 1 → 2' in grown[0]['what']
    assert 'note_book_load' in grown[0]['what']


def test_debt_paid_down_passes(tmp_path, monkeypatch):
    """The ratchet is one-way: the change removes the offending function, the count
    shrinks — no finding; paying debt down is never held."""
    _debt_repo(tmp_path, two_debts=True)
    spot = tmp_path / 'src' / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8').replace('''


def note_book_load() -> int:
    """Loads the book back."""
    return 2''', ''), encoding='utf-8')
    _debt_knobs(monkeypatch, tmp_path, base='main')

    found = deploy_precheck(str(tmp_path), only=('debt',), whole=True)

    assert deploy_precheck_stopped(found) == 0
    assert [one for one in found if one['check'] == 'debt' and one['level']] == []


def test_debt_moves_with_its_file(tmp_path, monkeypatch):
    """A file that came into the code dir brings its old debt: the move is no growth, a new fault is."""
    _debt_repo(tmp_path)
    _git(tmp_path, 'mv', 'src', 'attic')
    _git(tmp_path, 'commit', '-q', '-m', 'the former place')
    (tmp_path / 'src').mkdir()
    _git(tmp_path, 'branch', 'before')
    _git(tmp_path, 'mv', 'attic/note_book.py', 'src/note_book.py')
    _git(tmp_path, 'commit', '-q', '-m', 'move')
    _debt_knobs(monkeypatch, tmp_path, base='before')

    def grown():
        return [one['what'] for one in deploy_precheck(str(tmp_path), only=('debt',), whole=True)
                if one['check'] == 'debt' and one['level']]

    assert grown() == []
    book = tmp_path / 'src' / 'note_book.py'
    book.write_text(book.read_text(encoding='utf-8')
                    + '\n\ndef note_book_load() -> int:\n    """Loads the book back."""\n    return 2\n',
                    encoding='utf-8')
    assert grown() == ['search_line debt grew 1 → 2: new src/note_book.py::note_book_load']


def test_debt_without_a_visible_base_is_silent(tmp_path, monkeypatch):
    """No base ref (fresh clone, renamed branch) — a note, not a finding: the ratchet
    must never hold a deploy it cannot honestly measure."""
    _debt_repo(tmp_path)
    _debt_knobs(monkeypatch, tmp_path, base='no-such-base')

    found = deploy_precheck(str(tmp_path), only=('debt',), whole=True)

    assert deploy_precheck_stopped(found) == 0
    assert [one for one in found if one['check'] == 'debt'][0]['level'] == ''
    assert 'silent' in found[0]['what']


# ————— the docs blocks check —————

def test_docs_check_is_registered_and_ordered():
    """`docs` is a check of the set: after `env` and `alias` in the order and in the registry."""
    assert pc.DEPLOY_PRECHECK_ORDER.index('docs') == pc.DEPLOY_PRECHECK_ORDER.index('alias') + 1
    assert pc.DEPLOY_PRECHECK_ORDER.index('alias') == pc.DEPLOY_PRECHECK_ORDER.index('env') + 1
    assert pc._CHECKS['docs'] is pc._check_docs


def test_docs_check_skips_without_registered_blocks(tmp_path):
    """A tree with no registered docs file — a note, not a finding and not a crash."""
    found = pc._check_docs(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == ''
    assert 'skipped' in found[0]['what']


def test_docs_check_passes_after_regenerate(tmp_path):
    """A regenerated tree — every block matches its renderer, the check is empty."""
    _docs_layer(tmp_path)
    db.docs_blocks_regenerate(tmp_path)
    assert pc._check_docs(tmp_path, []) == []


def test_docs_check_reads_the_tools_figures_from_the_committed_manifest(tmp_path, monkeypatch):
    """The precheck's drift check uses the same manifest source, with or without clacoto_tools."""
    _docs_layer(tmp_path)
    db.docs_blocks_regenerate(tmp_path)
    monkeypatch.setattr('importlib.util.find_spec', lambda name: None)
    assert pc._check_docs(tmp_path, []) == []
    (tmp_path / DOCS_ABOUT_TOOLS_MANIFEST).unlink()
    stops = [one for one in pc._check_docs(tmp_path, []) if one['level'] == 'stop']
    assert any('clacoto_tools.json' in one['what'] for one in stops)


def test_docs_check_reports_a_drifted_block(tmp_path):
    """A page added after the regenerate drifts the TOC block; the finding names the fix."""
    _docs_layer(tmp_path)
    db.docs_blocks_regenerate(tmp_path)
    (tmp_path / 'docs' / 'rule').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'docs' / 'rule' / 'extra.md').write_text('# An extra page\n', encoding='utf-8')
    found = pc._check_docs(tmp_path, [])
    assert [one['where'] for one in found] == ['docs/readme.md']
    assert found[0]['check'] == 'docs' and found[0]['level'] == 'stop'
    assert 'python -m clacoto.docs_.docs_blocks --docs' in found[0]['what']


def test_docs_check_reports_a_missing_marker(tmp_path):
    """A registered docs file without the block's markers stops the deploy."""
    _docs_layer(tmp_path)
    (tmp_path / 'docs').mkdir(exist_ok=True)
    (tmp_path / 'docs' / 'readme.md').write_text('# Docs\n\nNo markers.\n', encoding='utf-8')
    found = pc._check_docs(tmp_path, [])
    assert any(one['level'] == 'stop' and one['where'] == 'docs/readme.md' for one in found)


def test_docs_check_stops_on_a_wrong_stated_count(tmp_path):
    """A prose file stating a package count the tree disagrees with stops the docs check."""
    _docs_layer(tmp_path)
    db.docs_blocks_regenerate(tmp_path)
    (tmp_path / 'README.md').write_text('# Layer\n\nthe 999 packages flat under src/clacoto/\n', encoding='utf-8')
    found = pc._check_docs(tmp_path, [])
    stops = [one for one in found if one['level'] == 'stop']
    assert [one['where'] for one in stops] == ['README.md']
    assert 'the tree holds' in stops[0]['what']


# ————— the isolation adoption check —————

def test_isolation_check_is_registered_and_ordered():
    """`isolation` is a check of the set: after `docs` in the order and in the registry."""
    assert pc.DEPLOY_PRECHECK_ORDER.index('isolation') == pc.DEPLOY_PRECHECK_ORDER.index('docs') + 1
    assert pc._CHECKS['isolation'] is pc._check_isolation


def test_isolation_check_flags_a_conditional_conftest(tmp_path):
    """A declaration inside `except` — the base-less machine skips it, so the deploy is held."""
    (tmp_path / 'conftest.py').write_text(
        'try:\n'
        '    import clacoto\n'
        'except ImportError:\n'
        "    pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n", encoding='utf-8')
    found = pc._check_isolation(tmp_path, [])
    assert [one['level'] for one in found] == [DEPLOY_PRECHECK_STOP]
    assert found[0]['where'].startswith('conftest.py:')


def test_isolation_check_passes_on_the_layer_conftest():
    """The layer's own root conftest adopts the isolation unconditionally — the check is empty."""
    assert pc._check_isolation(Path(pc.__file__).resolve().parents[3], []) == []


def test_api_check_is_registered_and_ordered():
    """`api` is a check of the set: after `isolation` in the order and in the registry."""
    assert pc.DEPLOY_PRECHECK_ORDER.index('api') == pc.DEPLOY_PRECHECK_ORDER.index('isolation') + 1
    assert pc._CHECKS['api'] is pc._check_api


def test_api_check_stops_names_change_without_a_level_bump(tmp_path, monkeypatch):
    """Editing the frozen names list without bumping the level holds the deploy."""
    repo = _api_repo(tmp_path)
    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_BASE', 'main')
    _api_write(repo, 1, ('mod_a:NAME_A', 'mod_c:NAME_C'))      # names changed, level still 1
    found = pc._check_api(repo, [])
    assert [one['level'] for one in found] == [DEPLOY_PRECHECK_STOP]
    assert 'move together' in found[0]['what']


def test_api_check_passes_when_names_and_level_move_together(tmp_path, monkeypatch):
    """A names change WITH a level bump is legal — the contract moved openly."""
    repo = _api_repo(tmp_path)
    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_BASE', 'main')
    _api_write(repo, 2, ('mod_a:NAME_A', 'mod_c:NAME_C'))
    assert pc._check_api(repo, []) == []


def test_api_check_passes_on_a_level_bump_alone(tmp_path, monkeypatch):
    """A behaviour seam changed: the level rises, the names list stays — legal."""
    repo = _api_repo(tmp_path)
    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_BASE', 'main')
    _api_write(repo, 2, ('mod_a:NAME_A', 'mod_b:NAME_B'))
    assert pc._check_api(repo, []) == []


def test_api_check_stops_a_level_that_went_down(tmp_path, monkeypatch):
    """The level only moves up; a decrease is a stop even with the names unchanged."""
    repo = _api_repo(tmp_path, level=2)
    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_BASE', 'main')
    _api_write(repo, 1, ('mod_a:NAME_A', 'mod_b:NAME_B'))
    found = pc._check_api(repo, [])
    assert [one['level'] for one in found] == [DEPLOY_PRECHECK_STOP]
    assert 'went down' in found[0]['what']


def test_api_check_without_the_module_is_a_note(tmp_path, monkeypatch):
    """A repo without clacoto_api.py skips the check with a note, never a stop."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'f.txt').write_text('x\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_BASE', 'main')
    found = pc._check_api(repo, [])
    assert [one['level'] for one in found] == ['']


def test_api_check_without_a_base_copy_is_a_note(tmp_path, monkeypatch):
    """A new module the base branch never had is not compared — a note, not a stop."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'f.txt').write_text('x\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    _api_write(repo, 1, ('mod_a:NAME_A',))                   # present in the tree, absent in base
    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_BASE', 'main')
    found = pc._check_api(repo, [])
    assert [one['level'] for one in found] == ['']


def test_api_decl_parses_the_two_declarations():
    """`_api_decl` reads the level and names from the module text; a missing one is None."""
    text = 'CLACOTO_API_LEVEL = 3\nCLACOTO_API_NAMES = ("a:X", "b:Y")\n'
    assert pc._api_decl(text) == {'level': 3, 'names': ('a:X', 'b:Y')}
    assert pc._api_decl('CLACOTO_API_LEVEL = 3\n') is None
    assert pc._api_decl('def broken(:\n') is None


def test_cyrillic_check_a_moved_line_keeps_its_debt_advisory(tmp_path, monkeypatch):
    """A Cyrillic key on a line that only moved — the two functions swapped, the key line
    carried over untouched — keeps its old debt at `look`, the move-aware reading the
    `lint` check gives its own findings."""
    src = tmp_path / 'src'
    src.mkdir()
    (src / 'notes.py').write_text(_notes_module('keep'), encoding='utf-8')

    _git(tmp_path, 'init', '-q')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    (src / 'notes.py').write_text(_notes_module('load'), encoding='utf-8')

    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_SRCS', ('src',))

    found = pc._check_cyrillic(tmp_path, ['src/notes.py'])

    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_LOOK
    assert 'текст' in found[0]['what']  # cyrillic-key: the detector's test word


def test_cyrillic_check_a_new_file_owes_the_whole(tmp_path, monkeypatch):
    """A file git has never seen owes every line: its Cyrillic key stops the deploy."""
    src = tmp_path / 'src'
    src.mkdir()
    (src / 'fresh.py').write_text(_notes_module('keep'), encoding='utf-8')

    _git(tmp_path, 'init', '-q')

    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_SRCS', ('src',))

    found = pc._check_cyrillic(tmp_path, ['src/fresh.py'])

    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_STOP
    assert 'текст' in found[0]['what']  # cyrillic-key: the detector's test word


def test_private_check_words_scan_every_tracked_file_not_only_departing(tmp_path, monkeypatch):
    """A denylist word in an untouched tracked file still stops; an untracked one is not tracked."""
    words = tmp_path / 'listed.txt'
    words.write_text('AcmeCorp\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(words))
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'docs').mkdir()
    (repo / 'docs' / 'notes.md').write_text('vendor AcmeCorp\n', encoding='utf-8')
    (repo / 'loose.md').write_text('vendor AcmeCorp\n', encoding='utf-8')
    _git(repo, 'add', 'docs/notes.md')

    found = pc._check_private(repo, [])

    assert [one['where'] for one in found] == ['docs/notes.md:1']
    assert found[0]['level'] == DEPLOY_PRECHECK_STOP
    assert 'private word `AcmeCorp`' in found[0]['what']


def test_private_check_words_stop_and_missing_file_note(tmp_path, monkeypatch):
    """A denylist hit stops the deploy; no file — the honest note, and the shapes run anyway."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    spot = tmp_path / 'listed.txt'
    spot.write_text('AcmeCorp\n', encoding='utf-8')
    (tmp_path / 'a.md').write_text('vendor at AcmeCorp on 80.90.110.23\n', encoding='utf-8')

    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(spot))
    found = pc._check_private(tmp_path, ['a.md'])
    assert len(found) == 2 and all(one['level'] == DEPLOY_PRECHECK_STOP for one in found)

    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(tmp_path / 'gone.txt'))
    found = pc._check_private(tmp_path, ['a.md'])
    assert any(one['what'] == 'skipped: private repository — denylist words do not apply'
               and not one['level'] for one in found)
    assert any('public IPv4' in one['what'] for one in found)


def test_private_check_skips_words_on_a_private_repository(tmp_path, monkeypatch):
    """A private repo exists to hold the names: no word stops, one note, shapes still run."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    spot = tmp_path / 'listed.txt'
    spot.write_text('AcmeCorp\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(spot))
    repo = _private_visibility_repo(tmp_path)
    _git(repo, 'add', 'a.md')
    monkeypatch.setattr(pc, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(pc, '_gh_visibility', lambda base: 'PRIVATE')

    found = pc._check_private(repo, ['a.md'])

    assert not any('private word' in one['what'] for one in found)
    assert any(one['what'] == 'skipped: private repository — denylist words do not apply'
               and not one['level'] for one in found)
    assert any('public IPv4' in one['what'] and one['level'] == DEPLOY_PRECHECK_STOP
               for one in found)


def test_private_check_words_stop_on_a_public_repository(tmp_path, monkeypatch):
    """A public repo keeps the denylist gate: the word still stops the deploy."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    spot = tmp_path / 'listed.txt'
    spot.write_text('AcmeCorp\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(spot))
    repo = _private_visibility_repo(tmp_path)
    monkeypatch.setattr(pc, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(pc, '_gh_visibility', lambda base: 'PUBLIC')

    found = pc._check_private(repo, ['a.md'])

    assert any('private word `AcmeCorp`' in one['what'] and one['level'] == DEPLOY_PRECHECK_STOP
               for one in found)


def test_private_check_gh_unavailable_uses_file_presence_marker(tmp_path, monkeypatch):
    """No gh answer — the denylist file's presence still marks a public repo; absence is private."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    spot = tmp_path / 'listed.txt'
    spot.write_text('AcmeCorp\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(spot))
    repo = _private_visibility_repo(tmp_path)
    asked = []
    monkeypatch.setattr(pc, 'shutil', types.SimpleNamespace(which=lambda name: None))
    monkeypatch.setattr(pc, '_gh_visibility', lambda base: asked.append(base) or 'PUBLIC')

    found = pc._check_private(repo, ['a.md'])
    assert any('private word `AcmeCorp`' in one['what'] for one in found)
    assert asked == []

    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(tmp_path / 'gone.txt'))
    found = pc._check_private(repo, ['a.md'])
    assert any(one['what'] == 'skipped: private repository — denylist words do not apply'
               and not one['level'] for one in found)
    assert not any('private word' in one['what'] for one in found)
    assert asked == []

    # gh present but unable to answer — the visibility is unknown, never guessed public.
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(spot))
    monkeypatch.setattr(pc, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    asked = []
    monkeypatch.setattr(pc, '_gh_visibility', lambda base: asked.append(base) or None)
    found = pc._check_private(repo, ['a.md'])
    assert asked == [repo, repo, repo]  # the first ask plus two retries
    assert any(one['level'] == pc.DEPLOY_PRECHECK_STOP
               and one['what'] == 'the visibility of the repository is unknown: '
                                   'GitHub did not answer' for one in found)
    assert not any('private word' in one['what'] for one in found)

    # Under the test command the same silence is a note, not a stop.
    monkeypatch.setenv('CLACOTO_TESTS_TRIGGER', 'deploy_tests')
    asked = []
    monkeypatch.setattr(pc, '_gh_visibility', lambda base: asked.append(base) or None)
    pc._VISIBILITY_CACHE.clear()
    found = pc._check_private(repo, ['a.md'])
    assert any(one['level'] == '' and one['what'] == 'not checked: GitHub did not answer'
               for one in found)
    assert not any(one['level'] == pc.DEPLOY_PRECHECK_STOP for one in found)


def test_private_and_commits_share_one_gh_visibility_call(tmp_path, monkeypatch):
    """`private` and `commits` in one run ask gh once: the visibility answer is cached."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    words = tmp_path / 'words.txt'
    words.write_text('AcmeCorp\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(words))
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    _git(repo, 'remote', 'set-url', 'origin', 'https://github.com/o/r.git')
    _commit(repo, 'deploy_: subject')
    asked = []
    monkeypatch.setattr(pc, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(pc, '_gh_visibility', lambda base: asked.append(base) or 'PUBLIC')

    pc._check_private(repo, [])
    pc._check_commits(repo, going=None)

    assert len(asked) == 1


# ————— the commits check: synthetic repos, gh mocked —————

def test_commits_check_is_registered_and_ordered():
    """`commits` is a check of the set: in the order and in the registry, not a stray name."""
    assert 'commits' in pc.DEPLOY_PRECHECK_ORDER
    assert pc._CHECKS['commits'] is pc._check_commits


def test_commits_no_upstream_is_a_note(tmp_path, monkeypatch):
    """No origin/<branch> ref — a skip note, not a finding; a detached HEAD likewise."""
    _words_absent(tmp_path, monkeypatch)
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    _commit(repo, 'init')

    [note] = pc._check_commits(repo, going=None)
    assert note['check'] == 'commits' and note['level'] == ''
    assert 'no upstream origin/main' in note['what']

    _git(repo, 'checkout', '-q', '--detach')
    [note] = pc._check_commits(repo, going=None)
    assert note['level'] == '' and 'detached HEAD' in note['what']


def test_commits_clean_ahead_passes(tmp_path, monkeypatch):
    """A noreply identity, an English short subject, a blank line before the body — no findings."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    _commit(repo, 'deploy_: add the commits check', body='Why: the gate must see the author.')

    assert pc._check_commits(repo, going=[]) == []


def test_commits_only_ahead_of_upstream_is_judged(tmp_path, monkeypatch):
    """The pushed commit may carry any identity: only origin/<branch>..HEAD deploys."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path, first_author='old@example.com')
    _commit(repo, 'deploy_: clean subject')

    assert pc._check_commits(repo, going=None) == []


def test_commits_public_via_gh_stops_non_noreply(tmp_path, monkeypatch):
    """gh says PUBLIC on a github.com remote — a real-domain author stops, committer too."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    _git(repo, 'remote', 'set-url', 'origin', 'https://github.com/o/r.git')
    _commit(repo, 'deploy_: subject', author='dev@example.com', committer='ci@example.com')
    monkeypatch.setattr(pc, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(pc, '_gh_visibility', lambda base: 'PUBLIC')

    found = pc._check_commits(repo, going=None)
    assert len(found) == 2 and all(one['level'] == DEPLOY_PRECHECK_STOP for one in found)
    assert 'author e-mail `dev@example.com`' in found[0]['what']
    assert 'committer e-mail `ci@example.com`' in found[1]['what']
    assert all('noreply' in one['what'] for one in found)


def test_commits_private_visibility_keeps_real_domain(tmp_path, monkeypatch):
    """gh says PRIVATE — a real-domain address is legal; the noreply rule stays off."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    _git(repo, 'remote', 'set-url', 'origin', 'https://github.com/o/r.git')
    _commit(repo, 'deploy_: subject', author='dev@example.com')
    monkeypatch.setattr(pc, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(pc, '_gh_visibility', lambda base: 'PRIVATE')

    assert pc._check_commits(repo, going=None) == []


def test_commits_public_marker_without_gh(tmp_path, monkeypatch):
    """No gh answer — the denylist file's presence is the public marker the private check lives by."""
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    words = tmp_path / 'words.txt'
    words.write_text('SomeBrand\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(words))
    repo = _commits_repo(tmp_path)                     # a local-path remote: no github.com
    _commit(repo, 'deploy_: subject', author='dev@example.com',
            committer='t@users.noreply.github.com')
    monkeypatch.setattr(pc, 'shutil', types.SimpleNamespace(which=lambda name: None))

    found = pc._check_commits(repo, going=None)
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_STOP
    assert 'not a GitHub noreply' in found[0]['what']

    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(tmp_path / 'gone.txt'))
    assert pc._check_commits(repo, going=None) == []   # no marker — not public


def test_commits_denylisted_address_stops_on_any_repo(tmp_path, monkeypatch):
    """A denylist word or regex in the address stops even on a private repository."""
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    words = tmp_path / 'words.txt'
    words.write_text('secretcorp\n/@corp\\.example/\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(words))
    repo = _commits_repo(tmp_path)
    _git(repo, 'remote', 'set-url', 'origin', 'https://github.com/o/r.git')
    _commit(repo, 'deploy_: subject', author='boss@secretcorp.com',
            committer='t@users.noreply.github.com')
    _commit(repo, 'deploy_: another', author='dev@corp.example',
            committer='t@users.noreply.github.com')
    monkeypatch.setattr(pc, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(pc, '_gh_visibility', lambda base: 'PRIVATE')

    found = pc._check_commits(repo, going=None)
    assert len(found) == 2 and all(one['level'] == DEPLOY_PRECHECK_STOP for one in found)
    assert any('private word `secretcorp`' in one['what'] for one in found)
    assert any('private pattern' in one['what'] for one in found)


def test_commits_shape_is_look_not_stop(tmp_path, monkeypatch):
    """Cyrillic subject, over 72 chars, no blank line before the body — three looks, zero stops."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    # A Cyrillic subject spelled by escapes ("pravka modulya"): the test file itself stays clean.
    _commit(repo, '\u041f\u0440\u0430\u0432\u043a\u0430 \u043c\u043e\u0434\u0443\u043b\u044f')
    _commit(repo, 'deploy_: ' + 'long ' * 20)
    _commit(repo, 'deploy_: subject', body='glued', blank=False)

    found = pc._check_commits(repo, going=None)
    assert len(found) == 3 and all(one['level'] == DEPLOY_PRECHECK_LOOK for one in found)
    assert deploy_precheck_stopped(found) == 0
    assert any('Cyrillic' in one['what'] for one in found)
    assert any('over 72' in one['what'] for one in found)
    assert any('no blank line' in one['what'] for one in found)


def test_commits_required_trailer(tmp_path, monkeypatch):
    """A configured trailer missing — stop; present in the body — quiet; unset — no check."""
    _words_absent(tmp_path, monkeypatch)
    repo = _commits_repo(tmp_path)
    _commit(repo, 'deploy_: subject', body='Co-Authored-By: Bot <bot@users.noreply.github.com>')
    _commit(repo, 'deploy_: another')

    monkeypatch.setenv('CLACOTO_COMMIT_TRAILER', 'Co-Authored-By:')
    found = pc._check_commits(repo, going=None)
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_STOP
    assert 'required trailer `Co-Authored-By:` missing' in found[0]['what']

    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER')
    assert pc._check_commits(repo, going=None) == []


def test_commits_visibility_asked_once_per_run(tmp_path, monkeypatch):
    """Three commits ahead — one gh call: the visibility answer is cached for the run."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    _git(repo, 'remote', 'set-url', 'origin', 'https://github.com/o/r.git')
    for i in range(3):
        _commit(repo, f'deploy_: subject {i}')
    asked = []
    monkeypatch.setattr(pc, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(pc, '_gh_visibility', lambda base: asked.append(base) or 'PUBLIC')

    pc._check_commits(repo, going=None)
    assert len(asked) == 1


def test_gh_visibility_parses_and_falls_back(monkeypatch):
    """PUBLIC json — the answer; a failed call or broken json — None, the marker takes over."""
    def stub(stdout, code):
        return types.SimpleNamespace(
            run=lambda *a, **kw: types.SimpleNamespace(stdout=stdout, stderr='', returncode=code),
            TimeoutExpired=subprocess.TimeoutExpired)

    monkeypatch.setattr(pc, 'subprocess', stub('{"visibility": "PUBLIC"}', 0))
    assert pc._gh_visibility(Path('.')) == 'PUBLIC'

    monkeypatch.setattr(pc, 'subprocess', stub('', 1))
    assert pc._gh_visibility(Path('.')) is None

    monkeypatch.setattr(pc, 'subprocess', stub('not json', 0))
    assert pc._gh_visibility(Path('.')) is None


# ————— plugin check —————

def test_check_plugin_delegates_to_the_manifest_check(tmp_path):
    """`_check_plugin` runs the plugin manifest check: a broken manifest surfaces as a stop."""
    (tmp_path / '.claude-plugin').mkdir(parents=True)
    (tmp_path / '.claude-plugin' / 'plugin.json').write_text('{oops', encoding='utf-8')
    found = pc._check_plugin(tmp_path, [])
    assert any(one['check'] == 'plugin' and one['level'] == DEPLOY_PRECHECK_STOP for one in found)


def test_check_plugin_on_a_plain_repo_is_a_note(tmp_path):
    """A repo without any plugin manifest: the check says so with a note, nothing else."""
    found = pc._check_plugin(tmp_path, [])
    assert len(found) == 1 and not found[0]['level'] and 'plugin.json' in found[0]['what']


def test_memory_look_when_the_peak_eats_the_cap(tmp_path, monkeypatch):
    """Below 85 % of the configured cap the line is clean; above it — one `look`, never a stop.

    Search: suite memory precheck look, headroom 85 percent of cap, memory max parse.
    """
    main = tmp_path / 'repo'
    monkeypatch.setattr(pc, 'config_root_main_root', lambda path: main)
    monkeypatch.setattr(pc, 'deploy_integrate_profile',
                        lambda root: {'test': 'systemd-run -p MemoryMax=3G python -m pytest'})
    events = [{'kind': 'tests.memory', 't': 1.0, 'cwd': str(main),
               'payload': {'repo': 'repo', 'suite': 'full', 'total_mib': 2700.0}}]
    monkeypatch.setattr(pc, 'clacoto_journal_events', lambda kind: events)
    events[0]['payload']['total_mib'] = 2700.0             # 88 % of 3072 MiB — the wall is close
    found = pc._check_memory(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_LOOK and '88%' in found[0]['what']

    events[0]['payload']['total_mib'] = 2000.0             # 65 % — headroom enough, the line is clean
    assert pc._check_memory(tmp_path, []) == []

    monkeypatch.setattr(pc, 'deploy_integrate_profile', lambda root: {'test': 'python -m pytest'})
    assert pc._check_memory(tmp_path, []) == []            # 65 % of the shared 3072 MiB cap
    monkeypatch.setenv('CLACOTO_TESTS_MEMORY_LIMIT_MB', '1024')
    events[0]['payload']['total_mib'] = 900.0
    found = pc._check_memory(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_LOOK
    assert '1024 MiB cap' in found[0]['what']


def test_memory_note_when_the_journal_has_nothing_to_say(tmp_path, monkeypatch):
    """A partial run is not the suite; a foreign repo is not this repo; an era that summed
    nothing says so; the last full record of this repo wins over older noise.

    Search: no full-suite memory record note, partial run skipped, legacy peak fallback.
    """
    main = tmp_path / 'repo'
    monkeypatch.setattr(pc, 'config_root_main_root', lambda path: main)
    monkeypatch.setattr(pc, 'deploy_integrate_profile',
                        lambda root: {'test': 'systemd-run -p MemoryMax=3G python -m pytest'})
    monkeypatch.setattr(pc, 'clacoto_journal_events', lambda kind: [
        {'kind': 'tests.memory', 't': 1.0, 'payload': {'repo': 'repo', 'suite': 'partial',
                                                       'total_mib': 3000.0}}])
    found = pc._check_memory(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == '' and 'no full-suite memory record' in found[0]['what']

    monkeypatch.setattr(pc, 'clacoto_journal_events', lambda kind: [
        {'kind': 'tests.memory', 't': 1.0, 'payload': {'repo': 'repo', 'suite': 'full',
                                                       'total_mib': 2700.0}},
        {'kind': 'tests.memory', 't': 2.0, 'payload': {'repo': 'other', 'suite': 'full',
                                                       'total_mib': 3000.0}},
        {'kind': 'tests.memory', 't': 3.0, 'payload': {'repo': 'repo', 'suite': 'partial',
                                                       'total_mib': 3000.0}}])
    found = pc._check_memory(tmp_path, [])                     # the foreign repo and the partial skip out
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_LOOK

    monkeypatch.setattr(pc, 'clacoto_journal_events', lambda kind: [
        {'kind': 'tests.memory', 't': 1.0, 'payload': {'repo': 'repo', 'peak': 2700.0}}])
    found = pc._check_memory(tmp_path, [])                     # older era: one worker's peak, with a note
    assert len(found) == 2 and found[0]['level'] == '' and found[1]['level'] == DEPLOY_PRECHECK_LOOK


def test_memory_cap_reads_the_repository_need_when_the_command_has_none(tmp_path, monkeypatch):
    """A repo's [tool.clacoto.tests] memory_mib sets the headroom when neither env nor setting beats it."""
    main = tmp_path / 'repo'
    main.mkdir()
    (main / 'pyproject.toml').write_text('[tool.clacoto.tests]\nmemory_mib = 4096\n',
                                         encoding='utf-8')
    monkeypatch.setattr(pc, 'config_root_main_root', lambda path: main)
    monkeypatch.setattr(pc, 'deploy_integrate_profile', lambda root: {'test': 'python -m pytest'})
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    monkeypatch.delenv('CLACOTO_TESTS_MEMORY_LIMIT_MB', raising=False)
    monkeypatch.setattr(pc, 'clacoto_journal_events', lambda kind: [
        {'kind': 'tests.memory', 't': 1.0, 'payload': {'repo': 'repo', 'suite': 'full',
                                                       'total_mib': 3000.0}}])

    assert pc._check_memory(main, []) == []                 # 73% of the repo's 4096 MiB
    monkeypatch.setenv('CLACOTO_TESTS_MEMORY_LIMIT_MB', '3072')
    found = pc._check_memory(main, [])
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_LOOK
    assert '3072 MiB cap' in found[0]['what']


def test_memory_limit_parsed_from_the_test_command():
    """`MemoryMax` in systemd's own spellings — bare bytes and K/M/G suffixes — all land in MiB."""
    assert pc._memory_limit_mib('-p MemoryMax=3G') == 3072.0
    assert pc._memory_limit_mib('MemoryMax=512M') == 512.0
    assert pc._memory_limit_mib('MemoryMax=1048576') == 1.0
    assert pc._memory_limit_mib('MemoryMax=2048K') == 2.0
    assert pc._memory_limit_mib('python -m pytest') == 0.0


# ————— the rule-9 channel check as a gate line —————

def test_channels_check_is_registered_after_eco():
    """`channels` is a check of the set: in the order after `eco`, in the registry, one line."""
    assert pc.DEPLOY_PRECHECK_ORDER.index('channels') == pc.DEPLOY_PRECHECK_ORDER.index('eco') + 1
    assert pc._CHECKS['channels'] is pc._check_channels


def test_channels_check_skips_without_code_dirs(tmp_path):
    """A tree with no code floor — a note, not a finding and not a crash."""
    found = pc._check_channels(tmp_path, None)
    assert len(found) == 1 and found[0]['level'] == ''
    assert 'skipped' in found[0]['what']


def test_channels_check_reports_the_departing_files(tmp_path, monkeypatch):
    """Guard findings land as `channels` rows; untouched files stay out of a departing run."""
    (src := tmp_path / 'src').mkdir()
    (src / 'a.py').write_text('X = 1\n', encoding='utf-8')
    (src / 'b.py').write_text('Y = 2\n', encoding='utf-8')
    monkeypatch.setattr(pc, 'code_channel_findings', lambda root, base='': [
        {'file': str(src / 'a.py'), 'line': 1, 'kind': 'port', 'name': '9411', 'level': 'stop',
         'what': 'hard-coded port of another owner `clacoto-x` (rule 9)'},
        {'file': str(src / 'b.py'), 'line': 1, 'kind': 'env', 'name': 'CLACOTO_Z', 'level': 'look',
         'what': 'env read no registry declares (rule 9)'}])
    found = pc._check_channels(tmp_path, ['src/a.py'])
    assert len(found) == 1 and found[0]['check'] == 'channels'
    assert found[0]['level'] == 'stop' and 'port `9411`' in found[0]['what']
    assert found[0]['where'] == 'src/a.py:1'


# ————— the frozen-surface check as a gate line —————

def test_surface_check_is_registered_after_channels():
    """`surface` is a check of the set: in the order after `channels`, in the registry, one line."""
    assert pc.DEPLOY_PRECHECK_ORDER.index('surface') == pc.DEPLOY_PRECHECK_ORDER.index('channels') + 1
    assert pc._CHECKS['surface'] is pc._check_surface


def test_surface_check_skips_the_base_itself(tmp_path):
    """The base repo is the surface — there the check is a note, core reading core is legal."""
    core = tmp_path / 'src' / 'clacoto' / 'clacoto'
    core.mkdir(parents=True)
    (core / 'clacoto_api.py').write_text('X = 1\n', encoding='utf-8')
    found = pc._check_surface(tmp_path, None)
    assert len(found) == 1 and found[0]['level'] == ''
    assert 'skipped' in found[0]['what']


def test_surface_check_skips_without_code_dirs(tmp_path):
    """A tree with no code floor — a note, not a finding and not a crash."""
    found = pc._check_surface(tmp_path, None)
    assert len(found) == 1 and found[0]['level'] == ''
    assert 'skipped' in found[0]['what']


def test_surface_check_reports_the_departing_files(tmp_path, monkeypatch):
    """Guard findings land as `surface` rows; untouched files stay out of a departing run."""
    (src := tmp_path / 'src').mkdir()
    (src / 'a.py').write_text('from clacoto.clacoto.clacoto_hook import clacoto_hook_run\n',
                              encoding='utf-8')
    (src / 'b.py').write_text('import clacoto.ghost\n', encoding='utf-8')
    monkeypatch.setattr(pc, 'code_surface_findings', lambda root, base='': [
        {'file': str(src / 'a.py'), 'line': 1, 'name': 'clacoto.clacoto.clacoto_hook:clacoto_hook_run',
         'kind': 'unfrozen', 'level': 'stop',
         'what': 'core name `clacoto.clacoto.clacoto_hook:clacoto_hook_run` is not in '
                 'CLACOTO_API_NAMES — freeze it with a level bump'},
        {'file': str(src / 'b.py'), 'line': 1, 'name': 'clacoto.ghost', 'kind': 'phantom',
         'level': 'look', 'what': 'module `clacoto.ghost` is not in the base clacoto tree'}])
    found = pc._check_surface(tmp_path, ['src/a.py'])
    assert len(found) == 1 and found[0]['check'] == 'surface'
    assert found[0]['level'] == 'stop' and 'clacoto_hook_run' in found[0]['what']
    assert found[0]['where'] == 'src/a.py:1'


# ————— the scope of the set: universal half vs the layer's conventions —————

def test_conventions_are_a_named_half_of_the_order():
    """Every house-rule name is a real check of the set, and the half is non-trivial."""
    assert pc.DEPLOY_PRECHECK_CONVENTIONS
    for one in pc.DEPLOY_PRECHECK_CONVENTIONS:
        assert one in pc.DEPLOY_PRECHECK_ORDER, one
        assert one in pc._CHECKS, one


def test_universal_checks_are_the_rest_of_the_order():
    """⚠ The split is total: a name added to the order must say on which side it stands —
    otherwise a standalone repository silently gets a house rule it never asked for."""
    named = set(pc.DEPLOY_PRECHECK_CONVENTIONS) | set(pc.DEPLOY_PRECHECK_NOTE_SECTIONS)
    universal = [one for one in pc.DEPLOY_PRECHECK_ORDER if one not in named]

    assert universal == ['docs_lint', 'lekalo14', 'deploy_lint', 'lock', 'js',
                         'migrations', 'collate',
                         'pages', 'dead', 'keys', 'smoke', 'conflict', 'private', 'commits',
                         'test_removed', 'plugin']
    assert 'isolation' not in universal and 'private' in universal


def test_a_standalone_repo_never_runs_a_convention_check(tmp_path, monkeypatch):
    """⚠ The reported hold, at its root: a repository that does not belong to the ecosystem
    is not even ASKED the house rules — no isolation finding, no lint, no registry."""
    repo = _scope_repo(tmp_path)
    called = _spy_conventions(monkeypatch)

    found = deploy_precheck(repo, whole=True)

    assert not (set(called) & set(pc.DEPLOY_PRECHECK_CONVENTIONS)), called
    assert deploy_precheck_stopped(found) == 0


def test_a_standalone_repo_reports_the_skip_in_one_line(tmp_path, monkeypatch):
    """The missing sections are a decision the reader is told about, not a broken set."""
    repo = _scope_repo(tmp_path)
    _spy_conventions(monkeypatch)

    found = deploy_precheck(repo, whole=True)
    notes = [one for one in found if one['check'] == 'conventions']
    text = deploy_precheck_format(found)

    assert len(notes) == 1 and notes[0]['level'] == ''
    assert 'not a Clacoto project — conventions skipped' in notes[0]['what']
    assert '  conventions: not a Clacoto project' in text
    assert 'Deploy is held' not in text


def test_a_standalone_repo_is_still_held_by_a_secret(tmp_path, monkeypatch):
    """The universal half holds: a routable address leaving the machine stops the deploy
    whoever the repository belongs to."""
    repo = _scope_repo(tmp_path)
    (repo / 'src' / 'notes.py').write_text(
        '"""The ping helper: reaches the box."""\n\nBOX = "80.90.110.23"\n', encoding='utf-8')
    _spy_conventions(monkeypatch)

    found = deploy_precheck(repo, whole=True)

    assert deploy_precheck_stopped(found) == 1
    assert [one['check'] for one in found if one['level'] == DEPLOY_PRECHECK_STOP] == ['private']


def test_a_standalone_repo_is_still_held_by_a_conflict_marker(tmp_path, monkeypatch):
    """A half-merged file is not a Clacoto rule: `conflict` stays on the standalone repo too."""
    repo = _scope_repo(tmp_path)
    (repo / 'src' / 'notes.py').write_text('<<<<<<< HEAD\na = 1\n=======\nb = 1\n'
                                           '>>>>>>> feature\n', encoding='utf-8')
    _git(repo, 'init', '-q', '-b', 'main')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'markers went in')
    _spy_conventions(monkeypatch)

    found = deploy_precheck(repo, whole=True)

    assert [one['check'] for one in found if one['level'] == DEPLOY_PRECHECK_STOP] == ['conflict']


def test_a_clacoto_repo_without_isolation_is_still_held(tmp_path, monkeypatch):
    """⚠ The other side of the same coin: the ecosystem's own repository owes the base
    isolation exactly as before — the predicate changes who is asked, not what is asked."""
    repo = _scope_repo(tmp_path, depends_on_layer=True)
    called = _spy_conventions(monkeypatch)

    found = deploy_precheck(repo, only=('isolation', 'private', 'conflict'), whole=True)

    assert 'isolation' in called
    assert [one['check'] for one in found if one['level'] == DEPLOY_PRECHECK_STOP] == ['isolation']


def test_the_override_false_silences_the_conventions(tmp_path, monkeypatch):
    """A repository may state the answer itself: `clacoto_conventions: false` outranks the
    dependency naming the layer."""
    repo = _scope_repo(tmp_path, depends_on_layer=True)
    _profile(repo, {'clacoto_conventions': False})
    called = _spy_conventions(monkeypatch)

    found = deploy_precheck(repo, whole=True)

    assert not called
    assert deploy_precheck_stopped(found) == 0


def test_the_override_true_asks_a_standalone_repo(tmp_path, monkeypatch):
    """And the other way round: `true` puts the house rules back where the signs saw none."""
    repo = _scope_repo(tmp_path)
    _profile(repo, {'clacoto_conventions': True})
    called = _spy_conventions(monkeypatch)

    found = deploy_precheck(repo, only=('isolation', 'private', 'conflict'), whole=True)

    assert 'isolation' in called
    assert [one['check'] for one in found if one['level'] == DEPLOY_PRECHECK_STOP] == ['isolation']


def test_an_explicit_only_outranks_the_predicate(tmp_path, monkeypatch):
    """`--only isolation` on a standalone repository is an order, not a question: the check
    runs, and the note about the skipped half is not printed for it."""
    repo = _scope_repo(tmp_path)
    called = _spy_conventions(monkeypatch)

    found = deploy_precheck(repo, only=('isolation',), whole=True)

    assert called == ['isolation']
    assert not [one for one in found if one['check'] == 'conventions']


def test_skip_silences_the_note_too(tmp_path, monkeypatch):
    """`--skip conventions` is how a profile command asks for the bare report."""
    repo = _scope_repo(tmp_path)
    _spy_conventions(monkeypatch)

    found = deploy_precheck(repo, skip=('conventions',), whole=True)

    assert not [one for one in found if one['check'] == 'conventions']


def test_the_conventions_note_never_holds_a_deploy(tmp_path, monkeypatch):
    """The line is a note (`level` empty): a repository is never stopped by the reason it was
    spared."""
    repo = _scope_repo(tmp_path)
    _spy_conventions(monkeypatch)

    assert all(one['level'] != DEPLOY_PRECHECK_STOP
               for one in deploy_precheck(repo, whole=True) if one['check'] == 'conventions')


def test_conflict_check_is_registered_after_smoke():
    """`conflict` is a check of the set: after `smoke` in the order and in the registry."""
    assert pc.DEPLOY_PRECHECK_ORDER.index('conflict') == pc.DEPLOY_PRECHECK_ORDER.index('smoke') + 1
    assert pc.DEPLOY_PRECHECK_ORDER.index('private') == pc.DEPLOY_PRECHECK_ORDER.index('conflict') + 1
    assert pc._CHECKS['conflict'] is pc._check_conflict


def test_conflict_check_reads_every_departing_text(tmp_path, monkeypatch):
    """⚠ Not the code filter: a marker in a `.html` deploys as broken as one in a `.py`, and
    the `going` list built for the code checks does not carry it."""
    repo = _scope_repo(tmp_path)
    seen = []

    def fake(base, files=None):
        seen.append(files)
        return []

    monkeypatch.setattr(pc, 'deploy_conflict_findings', fake)
    monkeypatch.setattr(pc, '_changed', lambda base, suffixes=('.py',): ['tpl/page.html'])

    pc._check_conflict(repo, ['notes.py'])

    assert seen == [['tpl/page.html']]


# ————— the alias wall: a passed date holds the deploy —————

def test_alias_wall_holds_the_deploy_on_a_fake_clock(monkeypatch):
    """`alias` is clean today, and one day past the earliest row date it stops with a wall.

    The registry is fully dated (wave 3 of the temporary-code sweep), so this proves the other
    half of that work: a passed `remove_after` is not a note, it is a stop — "remove it or push
    the date". The clock is faked rather than a row edited, because the rows must not move for a
    test; the check under test reads the date, it does not write one.
    """
    import datetime
    from clacoto.clacoto import clacoto_alias as ca

    root = Path(__file__).resolve().parents[3]
    assert [one for one in pc._check_alias(root, lambda *a: None)
            if one['level'] == DEPLOY_PRECHECK_STOP] == []           # today: nothing is due

    class _ClockDate:
        @classmethod
        def today(cls):
            return datetime.date(2027, 1, 16)

    monkeypatch.setattr(ca, 'datetime', types.SimpleNamespace(date=_ClockDate))
    past = [one for one in pc._check_alias(root, lambda *a: None)
            if one['level'] == DEPLOY_PRECHECK_STOP]
    assert past, 'a row past its remove_after did not hold the deploy'
    assert all(one['check'] == 'alias' for one in past)
    assert all('past its remove_after' in one['what'] for one in past)
    assert '2027-01-15' in past[0]['what']


# ————— fakes —————

def test_isolation_check_accepts_the_clacoto_tools_entry_point(tmp_path):
    """A repo with tests and no conftest adopts through its pyproject pytest11 entry point."""
    repo = _clacoto_tools_repo(tmp_path)
    assert pc._check_isolation(repo, []) == []


def test_plain_library_repo_code_dir_is_the_pyproject_package(tmp_path):
    """The clacoto-tools shape has no src/ or .clacoto/: the top-level package is its code dir."""
    repo = _clacoto_tools_repo(tmp_path)
    assert pc.project_code_packages(repo) == ['clacoto_tools']


def test_plain_library_repo_runs_the_code_checks(tmp_path):
    """Layers, eco, channels and surface walk the top-level package instead of skipping it."""
    repo = _clacoto_tools_repo(tmp_path)
    spot = repo / 'clacoto_tools' / 'uses_core.py'
    spot.write_text('"""Uses the core: one imported name.\n\nSearch: uses core."""\n\n'
                    'from clacoto.project.project import project_root\n', encoding='utf-8')
    for check in (pc._check_layers, pc._check_eco, pc._check_channels, pc._check_surface):
        found = check(repo, None)
        assert not any(one['level'] == '' and 'skipped' in one['what'] for one in found), \
            check.__name__


def test_plain_library_repo_runs_cyrillic_lint_and_dead_checks(tmp_path):
    """Terminal and dead-code checks also walk the top-level package instead of reporting missing src."""
    repo = _clacoto_tools_repo(tmp_path)
    assert pc._check_cyrillic(repo, None) == []
    found = pc._check_lint(repo, None)
    assert not any(one['level'] == '' and 'skipped' in one['what'] for one in found)
    found = pc._check_dead(repo, ['clacoto_tools/tools_mod.py'])
    assert not any(one['level'] == '' and 'missing — skipped' in one['what'] for one in found)


# ————— the env page against the registry of the checked tree —————

def test_env_page_is_held_to_the_registry_of_the_checked_tree(tmp_path, monkeypatch):
    """A branch that changes the registry and its page together passes under older running code."""
    _env_tree(tmp_path, 'branch page\n')
    monkeypatch.setattr(pc, 'config_env_page_drift', lambda path: [{'where': path, 'what': 'old code'}])
    monkeypatch.setattr(pc, 'deploy_regen_output', lambda repo, module: (0, 'branch page\n', ''))
    assert pc._check_env(tmp_path, []) == []
    monkeypatch.setattr(pc, 'deploy_regen_output', lambda repo, module: (0, 'other page\n', ''))
    assert [one['level'] for one in pc._check_env(tmp_path, [])] == [DEPLOY_PRECHECK_STOP]


def test_env_generator_failure_stops(tmp_path, monkeypatch):
    """A registry that cannot render its page is a stop with the reason, never a silent pass."""
    _env_tree(tmp_path, 'branch page\n')
    monkeypatch.setattr(pc, 'deploy_regen_output', lambda repo, module: (1, '', 'boom'))
    found = pc._check_env(tmp_path, [])
    assert found[0]['level'] == DEPLOY_PRECHECK_STOP and 'boom' in found[0]['what']


def test_lock_check_uses_the_selected_base_ref(tmp_path):
    """The lock check follows `--base` even when origin/master points at HEAD."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "x"\nversion = "0.1.0"\ndependencies = ["old>=1"]\n', encoding='utf-8')
    (repo / 'uv.lock').write_text('version = 1\n', encoding='utf-8')
    (repo / 'requirements-pinned.txt').write_text('old==1\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    _git(repo, 'checkout', '-q', '-b', 'feature')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "x"\nversion = "0.1.0"\ndependencies = ["new>=2"]\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'bump dep')
    _git(repo, 'update-ref', 'refs/remotes/origin/master', 'HEAD')
    found = deploy_precheck(repo, only=('lock',), base='main')
    assert any(one['level'] == DEPLOY_PRECHECK_STOP
               and 'uv.lock was not regenerated' in one['what'] for one in found)


def _lekalo14_repo(tmp_path):
    """A repository on `main` whose one text file lacks the line its pattern demands."""
    repo = tmp_path / 'repo'
    folder = repo / '.lekalo14'
    folder.mkdir(parents=True)
    (folder / 'project.yaml').write_text('format: 1\n', encoding='utf-8')
    (folder / 'patterns.yaml').write_text(
        'other:\n  description: Every text file\n  files: "**/*.txt"\n'
        '  text:\n    contain: "ok"\n', encoding='utf-8')
    (repo / 'note.txt').write_text('bad\n', encoding='utf-8')
    _git(repo, 'init', '-q')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base with a pattern fault')
    return repo


def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr


def _api_repo(tmp_path, level=1, names=('mod_a:NAME_A', 'mod_b:NAME_B')):
    """A git repo on `main` with clacoto_api.py committed at the given level and names."""
    repo = tmp_path / 'repo'
    (repo / 'src' / 'clacoto' / 'clacoto').mkdir(parents=True)
    _git(repo, 'init', '-q')
    _api_write(repo, level, names)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    return repo


def _api_write(repo, level, names):
    """Write the clacoto_api.py declarations into the repo's working tree."""
    spot = repo / 'src' / 'clacoto' / 'clacoto' / 'clacoto_api.py'
    spot.parent.mkdir(parents=True, exist_ok=True)
    tuples = ', '.join(repr(one) for one in names)
    spot.write_text(f'"""API."""\nCLACOTO_API_LEVEL = {level}\n'
                    f'CLACOTO_API_NAMES = ({tuples},)\n', encoding='utf-8')


# ————— the plain library repo shaped like clacoto-tools —————

def _clacoto_tools_repo(root: Path) -> Path:
    """A plain library repo shaped like clacoto-tools: package at root, pyproject, no conftest."""
    repo = root / 'clacoto-tools'
    package = repo / 'clacoto_tools'
    (package / 'tests_').mkdir(parents=True)
    (repo / 'docs').mkdir()
    (repo / 'README.md').write_text('# Clacoto tools\n', encoding='utf-8')
    (repo / 'LICENSE').write_text('MIT\n', encoding='utf-8')
    (package / '__init__.py').write_text('"""The clacoto tools package."""\n', encoding='utf-8')
    (package / 'tests_' / '__init__.py').write_text('"""The tools tests."""\n', encoding='utf-8')
    (package / 'tests_' / 'tests_isolation.py').write_text(
        '"""The isolation plugin shim.\n\nSearch: isolation plugin shim.\n"""\n',
        encoding='utf-8')
    (package / 'tools_mod.py').write_text(
        '"""The tools module: one step.\n\nSearch: tools module, run one step.\n"""\n\n\n'
        'def tools_mod_run() -> int:\n'
        '    """Runs one step.\n\n    Search: run one step.\n    """\n    return 1\n',
        encoding='utf-8')
    (package / 'tools_mod_test.py').write_text(
        '"""The tests for the tools module."""\n\n\n'
        'def test_tools_run_returns_one():\n'
        '    """The step returns one."""\n    assert 1\n', encoding='utf-8')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "clacoto-tools"\n'
        '[project.entry-points.pytest11]\n'
        '"clacoto_tools.tests_.tests_isolation" = "clacoto_tools.tests_.tests_isolation"\n'
        '[tool.setuptools.packages.find]\nwhere = ["."]\ninclude = ["clacoto_tools*"]\n',
        encoding='utf-8')
    return repo


def _notes_module(lead: str) -> str:
    """The notes module with `lead` first: the same two functions, the order swapped —
    the key line rides along untouched."""
    blocks = {
        'keep': '''def notes_keep() -> dict:
    """Keeps the notes."""
    return {'текст': ''}''',  # cyrillic-key: the detector's test word in the fixture
        'load': '''def notes_load() -> dict:
    """Loads the notes."""
    return {}''',
    }
    other = 'load' if lead == 'keep' else 'keep'

    return ('"""Notes: keeps them.\n\nSearch: notes keep.\n"""\n\n\n'
            f'{blocks[lead]}\n\n\n{blocks[other]}\n')


def _private_visibility_repo(tmp_path):
    """A github.com-remote repo with one departing file; gh is mocked, never called for real."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    _git(repo, 'remote', 'add', 'origin', 'https://github.com/o/r.git')
    (repo / 'a.md').write_text('vendor AcmeCorp on 80.90.110.23\n', encoding='utf-8')
    return repo


def _words_absent(tmp_path, monkeypatch):
    """Point the denylist at a missing file: the machine's own list must not leak into a test."""
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(tmp_path / 'no-words.txt'))


def _commits_repo(tmp_path, first_author='t@users.noreply.github.com'):
    """A repo with a bare origin and one pushed commit on main; the ahead set starts empty."""
    bare = tmp_path / 'origin.git'
    _git(tmp_path, 'init', '-q', '--bare', str(bare))
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    _git(repo, 'remote', 'add', 'origin', str(bare))
    _commit(repo, 'init', author=first_author)
    _git(repo, 'push', '-q', 'origin', 'main')
    return repo


def _commit(repo, subject, body='', author='t@users.noreply.github.com', committer=None,
            blank=True):
    """One commit with a chosen identity (env GIT_AUTHOR_*/GIT_COMMITTER_*), offline."""
    spot = repo / 'f.txt'
    spot.write_text(spot.read_text(encoding='utf-8') + subject + '\n'
                    if spot.exists() else subject + '\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    message = subject + (('\n\n' if blank else '\n') + body if body else '')
    env = dict(os.environ, GIT_AUTHOR_NAME='T', GIT_AUTHOR_EMAIL=author,
               GIT_COMMITTER_NAME='T', GIT_COMMITTER_EMAIL=committer or author)
    _git(repo, 'commit', '-qm', message, env=env)


def _docs_layer(root):
    """Mark a temp tree as the layer itself, the only tree the registered docs blocks apply to."""
    mark = root / db.DOCS_BLOCKS_LAYER_MARK
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text('', encoding='utf-8')
    manifest = root / DOCS_ABOUT_TOOLS_MANIFEST
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({
        'distribution': 'clacoto-tools', 'version': '1.0.0', 'revision': 'test',
        'namespaces': ['demo_'],
    }), encoding='utf-8')
    # the prose docs state the tree's own package count, so the docs check stays clean
    count = db.docs_about_package_count(root)
    (root / 'docs' / 'guide').mkdir(parents=True, exist_ok=True)
    (root / 'README.md').write_text(
        f'# Layer\n\n├── src/clacoto/  the single importable package: the {count} packages flat under it\n',
        encoding='utf-8')
    (root / 'docs' / 'guide' / 'clacoto.md').write_text(
        f'| site-packages/clacoto/ | the single importable package: the {count} packages flat under it |\n',
        encoding='utf-8')


def _debt_repo(tmp_path, *, two_debts=False):
    """A git repo whose module carries one `search_line` debt in the base (two with the flag)."""
    (tmp_path / 'src').mkdir()
    code = ('"""A notebook of notes: keeps them and reads them back.\n\n'
            'Search: notebook save, notes read back.\n"""\n\n\n'
            'def note_book_save(note: str) -> None:\n'
            '    """Saves the note."""\n    return None')
    if two_debts:
        code += '\n\n\ndef note_book_load() -> int:\n    """Loads the book back."""\n    return 2'
    (tmp_path / 'src' / 'note_book.py').write_text(code + '\n', encoding='utf-8')
    _git(tmp_path, 'init', '-q')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')


def _debt_knobs(monkeypatch, tmp_path, *, base: str) -> None:
    """Point the ratchet at the local branch and keep its cache inside the test tree."""
    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_BASE', base)
    monkeypatch.setattr(pc, 'DEPLOY_PRECHECK_SRCS', ('src',))
    monkeypatch.setattr(pc, '_debt_cache_file', lambda tree, moved=None: tmp_path / 'cache' / f'{tree}.json')


def _scope_repo(tmp_path, *, depends_on_layer: bool = False):
    """A repository for the scope tests: a standalone one, or one naming the layer.

    Both carry the shape that got a standalone project held: a `conftest.py` without the
    isolation plugin and a test file — which is precisely what `isolation` stops on. The
    dependency line is the only difference between the two, so a finding that moves between
    them can only come from the predicate.
    """
    repo = tmp_path / f'{"attached" if depends_on_layer else "standalone"}-repo'
    (repo / 'src').mkdir(parents=True, exist_ok=True)
    (repo / 'src' / 'notes.py').write_text('"""The notes: kept."""\n\nVALUE = 1\n',
                                           encoding='utf-8')
    (repo / 'src' / 'notes_test.py').write_text('def test_value():\n    assert 1\n',
                                                encoding='utf-8')
    (repo / 'conftest.py').write_text('# no plugin adopted here\n', encoding='utf-8')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "notes-app"\ndependencies = ['
        + ('"clacoto>=0.1.0"' if depends_on_layer else '"fastapi>=0.110"')
        + ']\n', encoding='utf-8')
    return repo


def _profile(repo, body: dict) -> None:
    """The machine-local check profile of a test repository: `<root>/.clacoto/dsh.json`."""
    (repo / '.clacoto').mkdir(exist_ok=True)
    (repo / '.clacoto' / 'dsh.json').write_text(json.dumps(body), encoding='utf-8')


def _spy_conventions(monkeypatch) -> list:
    """Names of the house-rule checks that actually ran: the wrapper calls the real check."""
    called = []
    for name in pc.DEPLOY_PRECHECK_CONVENTIONS:
        real = pc._CHECKS[name]
        monkeypatch.setitem(pc._CHECKS, name, _spy_check(name, real, called))
    return called


def _spy_check(name: str, real, called: list):
    """One wrapped check: it records its own name, then answers as the real one does."""
    def run(base, going):
        called.append(name)
        return real(base, going)

    return run


def _env_tree(root, page):
    """A tree carrying its own registry module and the generated page with the given text."""
    module = root / 'clacoto-tools' / 'clacoto_tools' / 'config_' / 'config_env.py'
    module.parent.mkdir(parents=True)
    module.write_text('', encoding='utf-8')
    spot = root / 'clacoto-tools' / 'docs' / 'reference' / 'env_registry.md'
    spot.parent.mkdir(parents=True)
    spot.write_text(page, encoding='utf-8')
