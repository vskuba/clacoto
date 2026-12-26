"""Tests for `deploy_precheck`: the runner, report and scope — offline.

A live `git` is run only on a temporary repository in `tmp_path` (no network and no prod).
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
from clacoto.deploy_.deploy_precheck import (DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_STOP,
                                     deploy_precheck, deploy_precheck_format,
                                     deploy_precheck_stopped, deploy_precheck_main)
from clacoto.deploy_.deploy_report import DEPLOY_PRECHECK_ORDER
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_list import PRECHECK_RULES
from clacoto.precheck_.precheck_rule_channels import precheck_rule_channels
from clacoto.precheck_.precheck_rule_cyrillic import precheck_rule_cyrillic
from clacoto.precheck_.precheck_rule_dead import precheck_rule_dead
from clacoto.precheck_.precheck_rule_deploy_lint import precheck_rule_deploy_lint
from clacoto.precheck_.precheck_rule_docs_lint import precheck_rule_docs_lint
from clacoto.precheck_.precheck_rule_eco import precheck_rule_eco
from clacoto.precheck_.precheck_rule_lekalo14 import precheck_rule_lekalo14
from clacoto.precheck_.precheck_rule_layers import precheck_rule_layers
from clacoto.precheck_.precheck_rule_lint import precheck_rule_lint
from clacoto.precheck_.precheck_rule_surface import precheck_rule_surface

def test_stopped_counts_only_stop_findings():
    """Only `stop` entries hold the deploy; `look` and check messages are out of the count."""
    assert deploy_precheck_stopped([
        {'check': 'js', 'level': DEPLOY_PRECHECK_STOP},
        {'check': 'dead', 'level': DEPLOY_PRECHECK_LOOK},
        {'check': 'migrations', 'level': ''},          # a "directory missing" message
    ]) == 1
    assert deploy_precheck_stopped([]) == 0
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
def test_precheck_summary_names_the_base_ref_and_its_sha(tmp_path, monkeypatch, capsys):
    """The CLI summary line carries the base ref and the commit sha it was measured against."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'a.py').write_text('A = 1\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    sha = precheck_base.precheck_base_git_answer(repo, 'rev-parse', 'HEAD')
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
def test_lint_checks_are_registered_and_ordered():
    """`docs_lint` and `lekalo14` sit right after `lint`: cheap lints first."""
    assert DEPLOY_PRECHECK_ORDER.index('docs_lint') \
        == DEPLOY_PRECHECK_ORDER.index('lint') + 1
    assert DEPLOY_PRECHECK_ORDER.index('lekalo14') \
        == DEPLOY_PRECHECK_ORDER.index('docs_lint') + 1
    assert DEPLOY_PRECHECK_ORDER.index('deploy_lint') \
        == DEPLOY_PRECHECK_ORDER.index('lekalo14') + 1
    assert dict(PRECHECK_RULES)['docs_lint'] is precheck_rule_docs_lint
    assert dict(PRECHECK_RULES)['lekalo14'] is precheck_rule_lekalo14
    assert dict(PRECHECK_RULES)['deploy_lint'] is precheck_rule_deploy_lint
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
def test_conventions_are_a_named_half_of_the_order():
    """Every house-rule name is a real check of the set, and the half is non-trivial."""
    assert pc.DEPLOY_PRECHECK_CONVENTIONS
    for one in pc.DEPLOY_PRECHECK_CONVENTIONS:
        assert one in DEPLOY_PRECHECK_ORDER, one
        assert one in pc._CHECKS, one
def test_universal_checks_are_the_rest_of_the_order():
    """⚠ The split is total: a name added to the order must say on which side it stands —
    otherwise a standalone repository silently gets a house rule it never asked for."""
    named = set(pc.DEPLOY_PRECHECK_CONVENTIONS) | set(pc.DEPLOY_PRECHECK_NOTE_SECTIONS)
    universal = [one for one in DEPLOY_PRECHECK_ORDER if one not in named]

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
def test_plain_library_repo_runs_the_code_checks(tmp_path):
    """Layers, eco, channels and surface walk the top-level package instead of skipping it."""
    repo = _clacoto_tools_repo(tmp_path)
    spot = repo / 'clacoto_tools' / 'uses_core.py'
    spot.write_text('"""Uses the core: one imported name.\n\nSearch: uses core."""\n\n'
                    'from clacoto.project.project import project_root\n', encoding='utf-8')
    for check in (precheck_rule_layers, precheck_rule_eco, precheck_rule_channels, precheck_rule_surface):
        found = check(repo, None)
        assert not any(one['level'] == '' and 'skipped' in one['what'] for one in found), \
            check.__name__
def test_plain_library_repo_runs_cyrillic_lint_and_dead_checks(tmp_path):
    """Terminal and dead-code checks also walk the top-level package instead of reporting missing src."""
    repo = _clacoto_tools_repo(tmp_path)
    assert precheck_rule_cyrillic(repo, None) == []
    found = precheck_rule_lint(repo, None)
    assert not any(one['level'] == '' and 'skipped' in one['what'] for one in found)
    found = precheck_rule_dead(repo, ['clacoto_tools/tools_mod.py'])
    assert not any(one['level'] == '' and 'missing — skipped' in one['what'] for one in found)
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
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
