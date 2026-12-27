"""Tests for `deploy_integrate`: the loop on synthetic repos with fake check commands.

Every repository is a throwaway one in `tmp_path`; the checks are `true`/`false` from a
written `.clacoto/dsh.json`, so no real suite, systemd scope or network is touched. The
worktree base is passed explicitly, so the stable `/tmp/<user>` path of a live run is never
written by a test. Git identity comes from the environment, never from `git config`.
"""
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time

from pathlib import Path

import pytest

import clacoto.deploy_.deploy_integrate as di
import clacoto.deploy_.deploy_command as dc
from clacoto.pipeline_ import pipeline_step_bump as bump_step
from clacoto.pipeline_ import pipeline_step_land as land_step
from clacoto.pipeline_ import pipeline_step_checks as checks_step
from clacoto.pipeline_ import pipeline_step_dependent as dependent_step
from clacoto.pipeline_ import pipeline_step_counters as counters_step
from clacoto_tools.config_.config_root import config_root_git
from clacoto.deploy_ import deploy_workdirs as wd
from clacoto.deploy_.deploy_workdirs_test import _scratch_dirs
from clacoto.deploy_.deploy_command import (
    deploy_command_decoded,
    deploy_command_env_for_python,
    deploy_command_row,
    deploy_command_run,
    deploy_command_tail,
)
from clacoto.deploy_.deploy_git import (
    deploy_git_commit_env,
    deploy_git_head,
    deploy_git_source,
)
from clacoto.deploy_.deploy_meta import (
    deploy_meta_fill,
    deploy_meta_layer_src,
    deploy_meta_normalize_name,
    deploy_meta_number,
    deploy_meta_project,
    deploy_meta_pyprojects,
)
from clacoto.deploy_.deploy_remote import (
    deploy_remote_state,
    deploy_remote_url_matches,
    deploy_remote_url_normalize,
)
from clacoto.deploy_.deploy_integrate import (
    deploy_integrate,
    deploy_integrate_format,
    deploy_integrate_profile,
)
from clacoto.deploy_.deploy_ship_test_helpers import _make_repo
from clacoto.docs_.docs_about import DOCS_ABOUT_TOOLS_MANIFEST
from clacoto.docs_.docs_blocks import docs_blocks_regenerate


# ————— the loop, green paths —————

def test_branch_expands_to_commits_ahead_in_order(tmp_path):
    """A branch ref becomes its commits ahead of the default, oldest first; master stays put."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'first')
    _commit(repo, 'b.py', 'two\n', 'second')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)
    tip = config_root_git(repo, 'rev-parse', 'master')

    res = _run(repo, ['feature'], tmp_path)

    assert res['ok'], res['error']
    assert len(res['picked']) == 2
    subjects = _git(res['worktree'], 'log', '--format=%s', 'master..HEAD').splitlines()
    assert subjects == ['second', 'first']
    assert config_root_git(repo, 'rev-parse', 'master') == tip
    assert res['worktree'] == str(tmp_path / 'base' / 'demo-integrate')
    assert res['branch'] == 'demo-integrate'
    steps = {one['step']: one['result'] for one in res['steps']}
    assert steps['worktree'] == steps['pick'] == steps['test'] == 'ok'
    assert steps['identity'] == steps['land'] == 'skip'


def test_single_commit_sha_is_picked(tmp_path):
    """A bare sha ref picks exactly that commit."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'only')
    sha = config_root_git(repo, 'rev-parse', 'HEAD')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)

    res = _run(repo, [sha], tmp_path)

    assert res['ok'], res['error']
    assert res['picked'] == [sha]


def test_branch_with_nothing_ahead_is_a_note_not_a_failure(tmp_path):
    """A branch already merged into the default picks nothing and the checks still run."""
    repo = _repo(tmp_path)
    _git(repo, 'branch', 'flat')
    _profile(repo)

    res = _run(repo, ['flat'], tmp_path)

    assert res['ok'], res['error']
    assert res['picked'] == []
    pick = next(one for one in res['steps'] if one['step'] == 'pick')
    assert 'nothing ahead' in pick['detail']


def test_worktree_is_reused_and_fast_forwarded(tmp_path):
    """The second run reuses the stable path and fast-forwards the branch to the moved default."""
    repo = _repo(tmp_path)
    _git(repo, 'branch', 'flat')
    _profile(repo)
    first = _run(repo, ['flat'], tmp_path)
    assert first['ok'], first['error']
    _commit(repo, 'base.txt', 'moved\n', 'default moves')

    second = _run(repo, ['flat'], tmp_path)

    assert second['ok'], second['error']
    assert second['worktree'] == first['worktree']
    row = next(one for one in second['steps'] if one['step'] == 'worktree')
    assert 'reused' in row['detail'] and 'fast-forwarded' in row['detail']
    assert _git(second['worktree'], 'rev-parse', 'HEAD') == config_root_git(repo, 'rev-parse', 'master')


def test_leftover_picks_are_replayed_when_the_default_moved(tmp_path):
    """A failed run leaves picks on the scratch branch; the next run keeps them, replayed onto
    the moved default — not picked again, not reset away."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'picked once')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo, test='false')
    failed = _run(repo, ['feature'], tmp_path)
    assert not failed['ok']
    _profile(repo)                                    # the checks are fixed
    _commit(repo, 'base.txt', 'moved\n', 'default moves')

    res = _run(repo, ['feature'], tmp_path)

    assert res['ok'], res['error']
    assert res['picked'] == [] and len(res['kept']) == 1
    row = next(one for one in res['steps'] if one['step'] == 'worktree')
    assert 'kept 1 already-picked commit(s), replayed onto master' in row['detail']
    assert _git(res['worktree'], 'log', '--format=%s', 'master..HEAD').splitlines() == \
        ['picked once']


def test_no_smoke_skips_the_smoke_step(tmp_path):
    """`--no-smoke` leaves the other checks in place and marks smoke skipped."""
    repo = _repo(tmp_path)
    _profile(repo)

    res = _run(repo, ['HEAD'], tmp_path, no_smoke=True)

    assert res['ok'], res['error']
    smoke = next(one for one in res['steps'] if one['step'] == 'smoke')
    assert smoke['result'] == 'skip' and '--no-smoke' in smoke['detail']


# ————— the dependent step: extension tests against the integrated base —————

def test_dependent_skips_when_no_extension_declares(tmp_path, monkeypatch):
    """No discovered extension names test files in [tool.clacoto.tests] — the step skips."""
    repo = _base_repo(tmp_path)
    _profile(repo)

    res = _run(repo, ['HEAD'], tmp_path)

    assert res['ok'], res['error']
    row = next(one for one in res['steps'] if one['step'] == 'dependent')
    assert row['result'] == 'skip' and 'no extension names test files' in row['detail']


def test_dependent_runs_the_declared_files_against_the_worktree(tmp_path, monkeypatch):
    """A discovered extension's declared test files run against the integrated base worktree."""
    repo = _base_repo(tmp_path)
    _profile(repo)
    marker = repo / 'src' / 'clacoto' / 'base_marker.py'
    marker.write_text("MARK = 'one'\n", encoding='utf-8')
    _git(repo, 'add', marker.relative_to(repo).as_posix())
    _git(repo, 'commit', '-qm', 'base marker')
    ext = _dependent_extension(
        tmp_path, 'from clacoto.base_marker import MARK\n\n\ndef test_base():\n    assert MARK == \'one\'\n')

    res = _run(repo, ['HEAD'], tmp_path)

    assert res['ok'], res['error']
    row = next(one for one in res['steps'] if one['step'] == 'dependent')
    assert row['result'] == 'ok' and ext.name in row['detail']


def test_dependent_runs_all_the_declared_files(tmp_path, monkeypatch):
    """Every file the extension lists in [tool.clacoto.tests] runs in one land-owned environment."""
    repo = _base_repo(tmp_path)
    _profile(repo)
    ext = _dependent_extension(tmp_path, 'def test_one():\n    assert True\n',
                               extra='def test_two():\n    assert True\n')

    res = _run(repo, ['HEAD'], tmp_path)

    assert res['ok'], res['error']
    row = next(one for one in res['steps'] if one['step'] == 'dependent')
    assert row['result'] == 'ok' and ext.name in row['detail']


def test_dependent_uses_a_land_owned_environment_without_an_extension_venv(tmp_path, monkeypatch):
    """The base integration builds the environment; an extension needs no carrying interpreter."""
    repo = _base_repo(tmp_path)
    _profile(repo)
    ext = _dependent_extension(tmp_path, 'def test_no_venv():\n    assert True\n')

    res = _run(repo, ['HEAD'], tmp_path)

    assert res['ok'], res['error']
    row = next(one for one in res['steps'] if one['step'] == 'dependent')
    assert row['result'] == 'ok' and not (ext / '.venv').exists()


def test_dependent_fails_when_the_extension_tests_report_red(tmp_path, monkeypatch):
    """A red extension test is a real failure that stops the landing."""
    repo = _base_repo(tmp_path)
    _profile(repo)
    ext = _dependent_extension(tmp_path, 'def test_red():\n    assert False\n')

    res = _run(repo, ['HEAD'], tmp_path)

    assert not res['ok']
    row = next(one for one in res['steps'] if one['step'] == 'dependent')
    assert row['result'] == 'fail'


def test_dependent_failure_stops_the_run_and_saves_the_log(tmp_path, monkeypatch):
    """A failing dependent test stops the loop before identity/land and saves its output."""
    repo = _base_repo(tmp_path)
    _profile(repo)
    ext = _dependent_extension(
        tmp_path,
        'import sys\n\n\ndef test_red():\n    sys.stderr.write("broken-contract\\n")\n'
        '    assert False\n')

    res = _run(repo, ['HEAD'], tmp_path)

    assert not res['ok']
    row = next(one for one in res['steps'] if one['step'] == 'dependent')
    assert row['result'] == 'fail' and ext.name in row['detail']
    assert res['log'] and Path(res['log']).is_file()
    assert 'broken-contract' in Path(res['log']).read_text(encoding='utf-8')
    assert not any(one['step'] == 'identity' for one in res['steps'])


def test_dependent_skips_when_the_repo_is_not_the_base(tmp_path, monkeypatch):
    """Integrating an extension or a project never runs the extensions' dependent tests."""
    repo = _repo(tmp_path)
    _profile(repo)
    _dependent_extension(tmp_path, 'def test_x():\n    assert False\n')

    res = _run(repo, ['HEAD'], tmp_path)

    assert res['ok'], res['error']
    row = next(one for one in res['steps'] if one['step'] == 'dependent')
    assert row['result'] == 'skip' and 'not the clacoto base' in row['detail']


def test_profile_command_placeholders_are_substituted(tmp_path):
    """`{python}` becomes a working interpreter; foreign braces in a command survive."""
    repo = _repo(tmp_path)
    _profile(repo, test="{python} -c \"print('ok')\"")

    res = _run(repo, ['HEAD'], tmp_path)

    assert res['ok'], res['error']


# ————— the check environment —————

def test_checks_run_with_a_sanitized_environment(tmp_path, monkeypatch):
    """Inherited PYTHONPATH/PYTHONHOME/VIRTUAL_ENV/PYTEST_* never reach a check command."""
    repo = _repo(tmp_path)
    monkeypatch.setenv('PYTHONPATH', '/another/checkout/src')
    monkeypatch.setenv('PYTHONHOME', '/another/python')
    monkeypatch.setenv('VIRTUAL_ENV', '/another/venv')
    monkeypatch.setenv('PYTEST_ADDOPTS', '--poison')
    out = tmp_path / 'env.txt'
    _profile(repo, test=f'env > {out}')

    res = _run(repo, ['HEAD'], tmp_path)

    assert res['ok'], res['error']
    lines = out.read_text(encoding='utf-8').splitlines()
    assert 'PYTHONHOME=' not in lines
    assert not any(line.startswith('PYTEST_ADDOPTS=') for line in lines)
    assert not any('/another/' in line or '--poison' in line for line in lines)


def test_check_command_sets_the_dropped_variables_itself(tmp_path, monkeypatch):
    """An explicit assignment in the profile command survives the environment drop."""
    repo = _repo(tmp_path)
    monkeypatch.setenv('PYTHONPATH', '/another/checkout/src')
    out = tmp_path / 'env.txt'
    _profile(repo, test=f'PYTHONPATH=explicit env > {out}')

    res = _run(repo, ['HEAD'], tmp_path)

    assert res['ok'], res['error']
    assert 'PYTHONPATH=explicit' in out.read_text(encoding='utf-8').splitlines()


# ————— extension tests against the base at its current master —————

def test_extension_test_step_sees_current_base_master_and_journals_its_sha(tmp_path, monkeypatch):
    """The extension's test interpreter sees base master now; moving master moves the next run."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    base = _foreign_base(tmp_path, 'one')
    ext = _extension_with_base(tmp_path, base)
    first_sha = config_root_git(base, 'rev-parse', 'master')

    res = _run(ext, ['feature'], tmp_path)

    assert res['ok'], res['error']
    assert (tmp_path / 'ext-demo-seen.txt').read_text(encoding='utf-8') == 'one'
    row = next(one for one in res['steps'] if one['step'] == 'test')
    assert row['result'] == 'ok'
    assert f'base otherbase @ {first_sha}' in row['detail']
    assert res['base_sha'] == first_sha and res['base_branch'] == 'master'
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]
    assert events and all(one['payload']['base_sha'] == first_sha
                          and one['payload']['base_repo'] == str(base)
                          and one['payload']['base_branch'] == 'master' for one in events)

    _commit(base, 'src/clacoto/__init__.py', "MARK = 'two'\n", 'move base master')
    second_sha = config_root_git(base, 'rev-parse', 'master')
    res2 = _run(ext, ['feature'], tmp_path)

    assert res2['ok'], res2['error']
    assert (tmp_path / 'ext-demo-seen.txt').read_text(encoding='utf-8') == 'two'
    row2 = next(one for one in res2['steps'] if one['step'] == 'test')
    assert f'base otherbase @ {second_sha}' in row2['detail']
    assert res2['base_sha'] == second_sha != first_sha


def test_extension_test_step_names_the_core_root_to_the_tools_package(tmp_path, monkeypatch):
    """The tools package cannot find the core beside it: the seams of the core stay unseen."""
    base = _foreign_base(tmp_path, 'one')
    ext = _extension_with_base(tmp_path, base)
    real_run = dc._check_run
    seen_env = {}

    def spy(argv, cwd, env):
        if '-m' in argv and 'pytest' in argv or (argv and 'probe.py' in str(argv)):
            seen_env.update(env)
        return real_run(argv, cwd, env)

    monkeypatch.setattr(dc, '_check_run', spy)

    res = _run(ext, ['feature'], tmp_path)

    assert res['ok'], res['error']
    root = Path(seen_env['CLACOTO_PATH_ROOT'])
    assert (root / 'src' / 'clacoto').is_dir()
    assert str(root / 'src') in seen_env['PYTHONPATH'].split(':')
    assert seen_env['PYTHONPATH'].split(':')[0] != str(root / 'src')


def test_base_dependency_is_detected_from_pyproject_dependencies(tmp_path):
    """No `depends_on_base` key: the pyproject's clacoto dependency asks for the overlay."""
    base = _foreign_base(tmp_path, 'project')
    ext = _extension_with_base(tmp_path, base, declare=False)

    res = _run(ext, ['feature'], tmp_path)

    assert res['ok'], res['error']
    assert (tmp_path / 'ext-demo-seen.txt').read_text(encoding='utf-8') == 'project'
    assert res['base_sha'] == config_root_git(base, 'rev-parse', 'master')
    row = next(one for one in res['steps'] if one['step'] == 'test')
    assert res['base_sha'] in row['detail']


def test_depends_on_base_false_opts_out_of_the_overlay(tmp_path):
    """An explicit false keeps the profile's own interpreter: no base sha is resolved or logged."""
    base = _foreign_base(tmp_path, 'ignored')
    ext = _extension_with_base(tmp_path, base, declare=False, profile_extra={
        'depends_on_base': False, 'test': 'true'})

    res = _run(ext, ['feature'], tmp_path)

    assert res['ok'], res['error']
    assert 'base_sha' not in res
    row = next(one for one in res['steps'] if one['step'] == 'test')
    assert 'base ' not in row['detail']


# ————— conflicts and failures —————

def test_conflict_aborts_and_reports_files_and_hunks(tmp_path):
    """Two branches touching one line: the pick aborts, the report names the file and hunks."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'left')
    _commit(repo, 'file.txt', 'left\n', 'left edit')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'right')
    _commit(repo, 'file.txt', 'right\n', 'right edit')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)
    tip = config_root_git(repo, 'rev-parse', 'master')

    res = _run(repo, ['left', 'right'], tmp_path)

    assert not res['ok']
    assert 'file.txt' in res['error'] and 'hunk' in res['error']
    assert 'UNRESOLVED' in res['error'] and 'both sides' in res['error']
    assert 'ours: left' in res['error'] and 'theirs: right' in res['error']
    pick = next(one for one in res['steps'] if one['step'] == 'pick')
    assert pick['result'] == 'fail'
    assert config_root_git(res['worktree'], 'status', '--porcelain') == ''
    assert config_root_git(res['worktree'], 'rev-parse', '--verify', 'CHERRY_PICK_HEAD') == ''
    assert config_root_git(repo, 'rev-parse', 'master') == tip


# ————— mechanical conflicts, auto-resolved —————

def test_pick_auto_resolves_a_registry_tail_conflict(tmp_path):
    """Both sides appended a registry entry: the pick continues with the union, row says so."""
    repo = _repo(tmp_path)
    _commit(repo, 'reg.py', "ORDER = ('a', 'b')\n", 'registry base')
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'reg.py', "ORDER = ('a', 'b', 'd')\n", 'theirs entry')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'reg.py', "ORDER = ('a', 'b', 'c')\n", 'ours entry')
    _profile(repo)

    res = _run(repo, ['feature'], tmp_path)

    assert res['ok'], res['error']
    assert len(res['picked']) == 1
    pick = next(one for one in res['steps'] if one['step'] == 'pick')
    assert 'auto-resolved 1 hunk(s)' in pick['detail']
    text = (Path(res['worktree']) / 'reg.py').read_text(encoding='utf-8')
    assert text == "ORDER = ('a', 'b', 'c', 'd')\n"
    assert config_root_git(res['worktree'], 'status', '--porcelain') == ''
    assert config_root_git(res['worktree'], 'rev-parse', '--verify', 'CHERRY_PICK_HEAD') == ''


# ————— generated-docs conflicts, regenerated —————

def test_generated_docs_conflict_lands_with_regeneration(tmp_path):
    """The busy-period case: both sides regenerated the about-glance counts from their own
    code; the pick lands with the merged counts and the row names the regenerated files."""
    repo = _docs_repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _rendered_commit(repo, 'src/clacoto/demo/extra.py', '"""Extra module."""\n', 'feature: a module')
    _git(repo, 'checkout', '-q', 'master')
    _rendered_commit(repo, 'src/clacoto/demo/extra_test.py', '"""A test."""\n', 'master: a test')
    _profile(repo)

    res = _run(repo, ['feature'], tmp_path, land=True)

    assert res['ok'], res['error']
    pick = next(one for one in res['steps'] if one['step'] == 'pick')
    assert ('regenerated: docs/reference/clacoto_about.html, src/clacoto/docs_/about/clacoto.html'
            in pick['detail'])
    page = _git(repo, 'show', 'master:docs/reference/clacoto_about.html')
    assert '<b>3</b><span>modules</span>' in page      # both sides' files are in the merged tree
    assert '<b>1</b><span>tests</span>' in page
    assert config_root_git(res['worktree'], 'status', '--porcelain') == ''


def test_generated_and_code_conflict_together_still_stop(tmp_path):
    """A generated conflict plus a real code conflict in one pick: the run stops as before."""
    repo = _docs_repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    (repo / 'src/clacoto/demo/mod.py').write_text('"""Feature side."""\n', encoding='utf-8')
    _rendered_commit(repo, 'src/clacoto/demo/extra.py', '"""Extra module."""\n', 'feature: both')
    _git(repo, 'checkout', '-q', 'master')
    (repo / 'src/clacoto/demo/mod.py').write_text('"""Master side."""\n', encoding='utf-8')
    _rendered_commit(repo, 'src/clacoto/demo/extra_test.py', '"""A test."""\n', 'master: both')
    _profile(repo)
    tip = config_root_git(repo, 'rev-parse', 'master')

    res = _run(repo, ['feature'], tmp_path, land=True)

    assert not res['ok']
    assert 'mod.py' in res['error'] and 'UNRESOLVED' in res['error']
    assert config_root_git(repo, 'rev-parse', 'master') == tip
    assert config_root_git(res['worktree'], 'status', '--porcelain') == ''


def test_auto_resolved_pick_keeps_author_and_takes_the_profile_committer(tmp_path, monkeypatch):
    """The continued pick keeps the original author; the profile identity outranks the machine's."""
    repo = _repo(tmp_path)
    _commit(repo, 'reg.py', "ORDER = ('a', 'b')\n", 'registry base')
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'reg.py', "ORDER = ('a', 'b', 'd')\n", 'theirs entry')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'reg.py', "ORDER = ('a', 'b', 'c')\n", 'ours entry')
    _profile(repo, identity_email='author@example.com')
    monkeypatch.setenv('GIT_COMMITTER_NAME', 'Machine')
    monkeypatch.setenv('GIT_COMMITTER_EMAIL', 'machine@example.com')

    res = _run(repo, ['feature'], tmp_path)

    assert res['ok'], res['error']
    roles = _git(res['worktree'], 'log', '--format=%ae %ce', 'master..HEAD').splitlines()
    assert roles == ['author@example.com author@example.com']


def test_auto_resolved_pick_committer_defaults_to_the_current_identity(tmp_path, monkeypatch):
    """Without a profile identity the committer stays the current one; the author is kept."""
    repo = _repo(tmp_path)
    _commit(repo, 'reg.py', "ORDER = ('a', 'b')\n", 'registry base')
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'reg.py', "ORDER = ('a', 'b', 'd')\n", 'theirs entry')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'reg.py', "ORDER = ('a', 'b', 'c')\n", 'ours entry')
    _profile(repo)
    monkeypatch.setenv('GIT_COMMITTER_NAME', 'Machine')
    monkeypatch.setenv('GIT_COMMITTER_EMAIL', 'machine@example.com')

    res = _run(repo, ['feature'], tmp_path)

    assert res['ok'], res['error']
    roles = _git(res['worktree'], 'log', '--format=%ae %ce', 'master..HEAD').splitlines()
    assert roles == ['author@example.com machine@example.com']


def test_already_picked_commit_says_where_it_really_is(tmp_path):
    """A leftover pick is 'already on' the integration branch; after a landing, 'already in' master."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'leftover')
    _git(repo, 'checkout', '-q', 'master')
    check = tmp_path / 'check'
    _profile(repo, test=f'test -f {check}')
    failed = _run(repo, ['feature'], tmp_path)
    assert not failed['ok']
    leftover = failed['ahead'][0].split(' ', 1)[0]      # the pick's own sha on the branch
    check.write_text('open\n', encoding='utf-8')       # the check is fixed, master stays put

    mid = _run(repo, [leftover], tmp_path)
    assert mid['ok'], mid['error']
    pick = next(one for one in mid['steps'] if one['step'] == 'pick')
    assert 'already on demo-integrate (ahead of master)' in pick['detail']
    assert 'already in master' not in pick['detail']

    landed = _run(repo, [leftover], tmp_path, land=True)
    assert landed['ok'], landed['error']
    again = _run(repo, [leftover], tmp_path)
    assert again['ok'], again['error']
    pick = next(one for one in again['steps'] if one['step'] == 'pick')
    assert 'already in master' in pick['detail']


def test_failing_check_stops_the_run_and_saves_the_output(tmp_path):
    """A `false` test command fails the run; the full output lands in a log under the base."""
    repo = _repo(tmp_path)
    _profile(repo, test='false')

    res = _run(repo, ['HEAD'], tmp_path)

    assert not res['ok']
    assert 'test failed' in res['error'] and 'tail:' in res['error']
    assert Path(res['log']).is_file()
    assert str(tmp_path / 'base') in res['log']
    names = [one['step'] for one in res['steps']]
    assert 'test' in names and 'smoke' not in names and 'land' not in names


def test_the_journal_gets_one_event_per_step_row(tmp_path, monkeypatch):
    """`deploy.integrate`: a row of the report is an event — step, result, seconds, repo name.

    Search: deploy integrate journal events, one event per step row

    What a step said in words — the detail, the log content — never lands: the event names
    the repo and the log's path, the reader who wants the output opens the file.
    """
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    repo = _repo(tmp_path)
    _profile(repo)

    res = _run(repo, ['HEAD'], tmp_path)

    assert res['ok'], res['error']
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]

    assert [one['kind'] for one in events] == ['deploy.integrate'] * len(res['steps'])
    assert [one['payload']['step'] for one in events] == [one['step'] for one in res['steps']]
    assert all(one['payload']['repo'] == 'demo' and one['payload']['result'] in ('ok', 'skip')
               and one['payload']['seconds'] >= 0 and one['payload']['log'] == ''
               for one in events)


def test_the_journal_records_the_source_branch(tmp_path, monkeypatch):
    """The raw source branch rides every `deploy.integrate` row."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'dsh/card-7')
    _commit(repo, 'a.py', 'one\n', 'first')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)

    res = _run(repo, ['dsh/card-7'], tmp_path)

    assert res['ok'], res['error']
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]
    assert events and all(one['payload']['branch'] == 'dsh/card-7'
                          and one['payload']['branches'] == ['dsh/card-7']
                          and 'card' not in one['payload'] for one in events)


def test_a_plain_branch_journals_raw(tmp_path, monkeypatch):
    """A plain branch stores the raw branch verbatim with no derived fields."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'first')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)

    res = _run(repo, ['feature'], tmp_path)

    assert res['ok'], res['error']
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]
    assert events and all(one['payload']['branch'] == 'feature'
                          and one['payload']['branches'] == ['feature']
                          and 'card' not in one['payload'] for one in events)


def test_a_commit_only_run_journals_empty_branch_fields(tmp_path, monkeypatch):
    """A bare sha names no source branch: the fields stay present, empty, for every step row."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'only')
    sha = config_root_git(repo, 'rev-parse', 'HEAD')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)

    res = _run(repo, [sha], tmp_path)

    assert res['ok'], res['error']
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]
    assert events and all(one['payload']['branch'] == ''
                          and one['payload']['branches'] == []
                          and 'card' not in one['payload'] for one in events)


def test_a_batch_journals_every_source_branch(tmp_path, monkeypatch):
    """A batch row names all raw branches it integrated."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    repo = _repo(tmp_path)
    for branch, name in (('dsh/card-7', 'a'), ('feature', 'b')):
        _git(repo, 'checkout', '-qb', branch, 'master')
        _commit(repo, f'{name}.py', f'{name}\n', name)
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)

    res = _run(repo, ['dsh/card-7', 'feature'], tmp_path)

    assert res['ok'], res['error']
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]
    assert events and all(one['payload']['branches'] == ['dsh/card-7', 'feature']
                          and one['payload']['branch'] == 'dsh/card-7,feature'
                          and 'card' not in one['payload'] for one in events)


def test_a_failing_check_journals_the_reason_tail_not_the_whole_output(tmp_path, monkeypatch):
    """The fail row carries the machine reason code, the LAST output line and the log PATH.

    Owner 20.12 (guard-rail review bug 6): the reason used to be a path only — the page could
    not say WHY a step stopped. The enum plus one tail line enter the journal; the whole
    output of the check stays where it always was: in the log file, never in the stream."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    repo = _repo(tmp_path)
    _profile(repo, test='echo EARLIER-OUTPUT-LINE; echo CHECKOUTPUTMARKER; false')

    res = _run(repo, ['HEAD'], tmp_path)

    assert not res['ok'] and Path(res['log']).is_file()
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]
    failed = [one for one in events if one['payload']['result'] == 'fail']
    assert len(failed) == 1 and failed[0]['payload']['step'] == 'test'
    p = failed[0]['payload']
    lines = [line for line in Path(res['log']).read_text(encoding='utf-8').splitlines()
             if line.strip()]
    assert p['reason'] == 'check_failed' and p['error'] == lines[-1]
    assert p['log'] == res['log'] and p['log'] in journal.read_text(encoding='utf-8')
    # the rest of the output stays out of the journal — the tail is one line, not a report
    assert 'EARLIER-OUTPUT-LINE' not in journal.read_text(encoding='utf-8')


def test_steps_of_one_integration_share_a_run_id(tmp_path, monkeypatch):
    """Every `deploy.integrate` row of one call carries the same non-empty `run` id, and a
    second call another one (data bug 9: the stats merged back-to-back runs by a time gap)."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    repo = _repo(tmp_path)
    _profile(repo)

    _run(repo, ['HEAD'], tmp_path)
    first = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]
    ids = {str(one['payload'].get('run') or '') for one in first}
    assert ids and '' not in ids and len(ids) == 1
    journal.unlink()

    _run(repo, ['HEAD'], tmp_path)
    second = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]
    assert {str(one['payload'].get('run') or '') for one in second}.isdisjoint(ids)


def test_a_refused_step_journals_its_reason_code(tmp_path, monkeypatch):
    """The pick refusal names `ref_expand` in the journal, and the no-checks refusal `no_profile`."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    repo = _repo(tmp_path)
    _profile(repo)

    _run(repo, ['no-such-thing'], tmp_path)
    rows = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]
    failed = [one['payload'] for one in rows if one['payload']['result'] == 'fail']
    assert failed and failed[0]['reason'] == 'ref_expand'
    assert failed[0]['step'] == 'pick' and 'unknown ref' in failed[0]['error']


def test_unknown_ref_fails_clearly(tmp_path):
    """A ref the repo does not know stops the pick with its name in the report."""
    repo = _repo(tmp_path)
    _profile(repo)

    res = _run(repo, ['no-such-thing'], tmp_path)

    assert not res['ok']
    assert 'unknown ref' in res['error'] and 'no-such-thing' in res['error']


def test_no_profile_and_not_a_layer_stops_with_a_clear_report(tmp_path):
    """A repo that is neither a layer checkout nor carries a profile has nothing to verify."""
    repo = _repo(tmp_path)

    res = _run(repo, ['HEAD'], tmp_path)

    assert not res['ok']
    assert '.clacoto/dsh.json' in res['error']


def test_dirty_integration_worktree_is_never_reset(tmp_path):
    """Human edits in the integration worktree stop the run instead of being discarded."""
    repo = _repo(tmp_path)
    _profile(repo)
    first = _run(repo, ['HEAD'], tmp_path)
    assert first['ok'], first['error']
    (Path(first['worktree']) / 'stray.txt').write_text('human work\n', encoding='utf-8')

    res = _run(repo, ['HEAD'], tmp_path)

    assert not res['ok']
    assert 'dirty' in res['error']


def test_foreign_directory_at_the_stable_path_is_refused(tmp_path):
    """A same-named worktree of another repo at the stable path is not taken over."""
    one = _repo(tmp_path / 'a', name='demo')
    two = _repo(tmp_path / 'b', name='demo')
    _profile(one)
    _profile(two)
    first = _run(one, ['HEAD'], tmp_path)
    assert first['ok'], first['error']

    res = _run(two, ['HEAD'], tmp_path)

    assert not res['ok']
    assert 'not a worktree' in res['error']


# ————— identity —————

def test_identity_match_passes_and_sets_the_committer(tmp_path):
    """With identity_email set the picked commits carry it as author and committer."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'authored')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo, identity_email='author@example.com')

    res = _run(repo, ['feature'], tmp_path)

    assert res['ok'], res['error']
    emails = _git(res['worktree'], 'log', '--format=%ae %ce', 'master..HEAD').splitlines()
    assert emails == ['author@example.com author@example.com']


def test_identity_mismatch_fails_the_run(tmp_path):
    """A commit whose author e-mail differs from the profile is reported, not landed."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'authored')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo, identity_email='other@example.com')

    res = _run(repo, ['feature'], tmp_path, land=True)

    assert not res['ok']
    assert 'identity mismatch' in res['error']
    assert next(one for one in res['steps'] if one['step'] == 'identity')['result'] == 'fail'


# ————— landing —————

def test_land_fast_forwards_the_clean_main_checkout(tmp_path):
    """With --land the default branch of the main checkout fast-forwards to the result."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'to land')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)

    res = _run(repo, ['feature'], tmp_path, land=True)

    assert res['ok'], res['error']
    assert res['head'] == config_root_git(repo, 'rev-parse', 'master')
    assert _git(res['worktree'], 'rev-parse', 'HEAD') == res['head']
    assert next(one for one in res['steps'] if one['step'] == 'land')['result'] == 'ok'


def test_rerun_after_land_is_a_green_noop(tmp_path):
    """The same command after a landing picks nothing new and stays green."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'landed once')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)
    first = _run(repo, ['feature'], tmp_path, land=True)
    assert first['ok'], first['error']

    again = _run(repo, ['feature'], tmp_path, land=True)

    assert again['ok'], again['error']
    assert again['picked'] == []
    assert again['head'] == first['head']


def test_land_bumps_the_patch_and_tags_locally(tmp_path):
    """A landing that brought commits bumps the patch, commits the bump and tags it locally."""
    repo = _repo(tmp_path)
    _version_declarations(repo)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'to land')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo, identity_email='author@example.com')

    res = _run(repo, ['feature'], tmp_path, land=True)

    assert res['ok'], res['error']
    bump = next(one for one in res['steps'] if one['step'] == 'bump')
    assert bump['result'] == 'ok' and '0.1.0 -> 0.1.1' in bump['detail']
    assert res['head'] == config_root_git(repo, 'rev-parse', 'master')
    assert _git(repo, 'log', '-1', '--format=%s') == 'release: v0.1.1'
    assert _git(repo, 'log', '-1', '--format=%ae') == 'author@example.com'
    assert _git(repo, 'tag', '--list') == 'v0.1.1'
    assert _git(repo, 'status', '--porcelain') == ''        # the bump is committed, tree clean


def test_no_bump_skips_the_bump_but_tags_the_declared_version(tmp_path):
    """`--no-bump` opts out of the bump, not of the tag: the land succeeds, no
    bump commit, and the declared 0.1.0 gets its tag on the landed commit."""
    repo = _repo(tmp_path)
    _version_declarations(repo)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'to land')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)

    res = _run(repo, ['feature'], tmp_path, land=True, no_bump=True)

    assert res['ok'], res['error']
    bump = next(one for one in res['steps'] if one['step'] == 'bump')
    assert bump['result'] == 'ok' and '--no-bump' in bump['detail'] and 'v0.1.0' in bump['detail']
    assert _git(repo, 'tag', '--list') == 'v0.1.0'
    assert _git(repo, 'rev-parse', 'v0.1.0^{commit}') == res['head']
    assert _git(repo, 'log', '-1', '--format=%s') != 'release: v0.1.1'


def test_no_bump_never_moves_an_existing_tag(tmp_path):
    """A declared version that already has a tag keeps it where it stood."""
    repo = _repo(tmp_path)
    _version_declarations(repo)
    _git(repo, 'tag', '-a', 'v0.1.0', '-m', 'release v0.1.0')
    tagged = _git(repo, 'rev-parse', 'v0.1.0^{commit}')
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'to land')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)

    res = _run(repo, ['feature'], tmp_path, land=True, no_bump=True)

    assert res['ok'], res['error']
    assert _git(repo, 'rev-parse', 'v0.1.0^{commit}') == tagged
    assert _git(repo, 'rev-parse', 'v0.1.0^{commit}') != res['head']


def test_no_bump_tags_every_package_of_a_monorepo(tmp_path):
    """A hand-raised version in both packages gets both prefixed tags on the land."""
    repo = _repo(tmp_path)
    _version_declarations(repo)
    member = repo / 'clacoto-tools'
    member.mkdir(exist_ok=True)
    (member / 'pyproject.toml').write_text(
        '[project]\nname = "clacoto-tools"\nversion = "1.0.0"\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'member declaration')
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'clacoto-tools/note.txt', 'member work\n', 'member work')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)

    res = _run(repo, ['feature'], tmp_path, land=True, no_bump=True)

    assert res['ok'], res['error']
    assert sorted(_git(repo, 'tag', '--list').splitlines()) == [
        'clacoto-tools-v1.0.0', 'clacoto-v0.1.0']
    for tag in ('clacoto-v0.1.0', 'clacoto-tools-v1.0.0'):
        assert _git(repo, 'rev-parse', f'{tag}^{{commit}}') == res['head']


def test_green_rerun_does_not_bump_again(tmp_path):
    """A rerun that brings no commits does not bump — one landing, one tag."""
    repo = _repo(tmp_path)
    _version_declarations(repo)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'landed once')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)
    first = _run(repo, ['feature'], tmp_path, land=True)
    assert first['ok'], first['error']

    again = _run(repo, ['feature'], tmp_path, land=True)

    assert again['ok'], again['error']
    bump = next(one for one in again['steps'] if one['step'] == 'bump')
    assert bump['result'] == 'skip' and 'no commits' in bump['detail']
    assert _git(repo, 'tag', '--list') == 'v0.1.1'          # still exactly one tag


def test_repo_without_a_version_skips_the_bump(tmp_path):
    """A repo that declares no version lands cleanly and skips the bump with its reason."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'to land')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)

    res = _run(repo, ['feature'], tmp_path, land=True)

    assert res['ok'], res['error']
    bump = next(one for one in res['steps'] if one['step'] == 'bump')
    assert bump['result'] == 'skip' and 'no version declared' in bump['detail']
    assert _git(repo, 'tag', '--list') == ''


def test_leftover_picks_are_shown_ahead_and_landed(tmp_path):
    """A failed run leaves picks on the branch; the next run shows them ahead and lands them.

    The default branch does not move between the runs, so the scratch branch keeps the
    picks: the second run picks nothing new, yet the header and the land row must name
    every commit the landing brings, with its subject.
    """
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'leftover one')
    _commit(repo, 'b.py', 'two\n', 'leftover two')
    _git(repo, 'checkout', '-q', 'master')
    check = tmp_path / 'check'
    _profile(repo, test=f'test -f {check}')
    failed = _run(repo, ['feature'], tmp_path)
    assert not failed['ok']
    check.write_text('open\n', encoding='utf-8')        # the check is fixed, master stays put

    mid = _run(repo, ['feature'], tmp_path)
    assert mid['ok'], mid['error']
    assert mid['picked'] == []
    assert [one.split(' ', 1)[1] for one in mid['ahead']] == ['leftover one', 'leftover two']
    text = deploy_integrate_format(mid)
    assert 'ahead of master' in text
    assert 'leftover one' in text and 'leftover two' in text

    res = _run(repo, ['feature'], tmp_path, land=True)
    assert res['ok'], res['error']
    assert res['picked'] == []
    land = next(one for one in res['steps'] if one['step'] == 'land')
    assert 'leftover one' in land['detail'] and 'leftover two' in land['detail']
    assert config_root_git(repo, 'rev-parse', 'master') == res['head']
    subjects = _git(repo, 'log', '--format=%s', '-2').splitlines()
    assert subjects == ['leftover two', 'leftover one']


# ————— rerun after a failed run —————

def test_rerun_with_the_same_refs_keeps_the_picks_and_lands(tmp_path):
    """A rerun recognises its own picks by patch-id: nothing is picked again, no conflict."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'feature work')
    _git(repo, 'checkout', '-q', 'master')
    check = tmp_path / 'check'
    _profile(repo, test=f'test -f {check}')
    failed = _run(repo, ['feature'], tmp_path)
    assert not failed['ok'] and failed['picked']
    check.write_text('open\n', encoding='utf-8')       # the check is fixed, master stays put

    res = _run(repo, ['feature'], tmp_path, land=True)

    assert res['ok'], res['error']
    assert res['picked'] == [] and len(res['kept']) == 1
    worktree = next(one for one in res['steps'] if one['step'] == 'worktree')
    assert 'kept 1 already-picked commit(s) ahead of master' in worktree['detail']
    pick = next(one for one in res['steps'] if one['step'] == 'pick')
    assert 'already picked on demo-integrate (ahead of master) — skipped' in pick['detail']
    assert 'conflict' not in pick['detail'] and 'conflict' not in res['error']
    assert _git(repo, 'log', '--format=%s', '-1', 'master') == 'feature work'


def test_rerun_after_an_auto_resolved_pick_never_conflicts_with_itself(tmp_path):
    """The auto-resolved-union case: a failed run left an auto-resolved union on the branch; the rerun
    of the same refs lands the union instead of conflicting with it."""
    repo = _repo(tmp_path)
    _commit(repo, 'reg.py', "ORDER = ('a', 'b')\n", 'registry base')
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'reg.py', "ORDER = ('a', 'b', 'd')\n", 'theirs entry')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'reg.py', "ORDER = ('a', 'b', 'c')\n", 'ours entry')
    check = tmp_path / 'check'
    _profile(repo, test=f'test -f {check}')
    failed = _run(repo, ['feature'], tmp_path)
    assert not failed['ok']
    assert 'auto-resolved 1 hunk(s)' in next(one for one in failed['steps']
                                             if one['step'] == 'pick')['detail']
    check.write_text('open\n', encoding='utf-8')

    res = _run(repo, ['feature'], tmp_path, land=True)

    assert res['ok'], res['error']            # the old behaviour: a cherry-pick conflict here
    assert 'conflict' not in res['error']
    assert _git(repo, 'show', 'master:reg.py') == "ORDER = ('a', 'b', 'c', 'd')"


def test_unrelated_leftover_resets_the_branch_with_a_note(tmp_path):
    """A commit ahead that matches none of the refs is an older run's leftover: reset, named,
    and it stays alive in its own source branch."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'gone')
    _commit(repo, 'gone.py', 'old = 1\n', 'older run work')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo, test='false')
    failed = _run(repo, ['gone'], tmp_path)           # its pick stays on the scratch branch
    assert not failed['ok']
    _git(repo, 'checkout', '-qb', 'fresh')
    _commit(repo, 'fresh.py', 'new = 1\n', 'this run work')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)                                    # the checks are fixed

    res = _run(repo, ['fresh'], tmp_path, land=True)

    assert res['ok'], res['error']
    assert res['kept'] == [] and len(res['picked']) == 1
    row = next(one for one in res['steps'] if one['step'] == 'worktree')
    assert 'reset to master' in row['detail'] and 'older run work' in row['detail']
    assert 'still live in their source branches' in row['detail']
    assert 'gone.py' not in _git(repo, 'show', '--name-only', '--format=', 'master')
    assert _git(repo, 'show', 'gone:gone.py') == 'old = 1'


def test_land_refuses_a_dirty_main_checkout(tmp_path):
    """A tracked modification in the main checkout is enough to refuse the landing."""
    repo = _repo(tmp_path)
    _profile(repo)
    (repo / 'file.txt').write_text('edited\n', encoding='utf-8')
    tip = config_root_git(repo, 'rev-parse', 'master')

    res = _run(repo, ['HEAD'], tmp_path, land=True)

    assert not res['ok']
    assert 'dirty' in res['error']
    assert config_root_git(repo, 'rev-parse', 'master') == tip


def test_land_ignores_untracked_files_in_the_main_checkout(tmp_path):
    """Untracked notes (another session's files) do not block the landing and survive it."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'a.py', 'one\n', 'to land')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)
    (repo / 'stray.txt').write_text('notes\n', encoding='utf-8')
    (repo / '.claude' / 'worktrees').mkdir(parents=True)

    res = _run(repo, ['feature'], tmp_path, land=True)

    assert res['ok'], res['error']
    assert res['head'] == config_root_git(repo, 'rev-parse', 'master')
    assert (repo / 'stray.txt').read_text(encoding='utf-8') == 'notes\n'
    assert (repo / '.claude' / 'worktrees').is_dir()


def test_land_refuses_when_an_untracked_file_would_be_overwritten(tmp_path):
    """Git's own guard: an untracked file the merge would overwrite stops the landing."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'clash.txt', 'incoming\n', 'adds clash')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)
    (repo / 'clash.txt').write_text('human work\n', encoding='utf-8')
    tip = config_root_git(repo, 'rev-parse', 'master')

    res = _run(repo, ['feature'], tmp_path, land=True)

    assert not res['ok']
    assert next(one for one in res['steps'] if one['step'] == 'land')['result'] == 'fail'
    assert config_root_git(repo, 'rev-parse', 'master') == tip
    assert (repo / 'clash.txt').read_text(encoding='utf-8') == 'human work\n'


def test_land_refuses_a_checkout_on_another_branch(tmp_path):
    """The main checkout must stand on the default branch itself."""
    repo = _repo(tmp_path)
    _profile(repo)
    _git(repo, 'checkout', '-qb', 'elsewhere')

    res = _run(repo, ['HEAD'], tmp_path, land=True)

    assert not res['ok']
    assert 'elsewhere' in res['error']


def test_land_refuses_a_default_branch_that_moved(tmp_path):
    """A default tip different from the one recorded at the start refuses the landing."""
    repo = _repo(tmp_path)
    _profile(repo)
    res = _run(repo, ['HEAD'], tmp_path)
    assert res['ok'], res['error']
    stale = config_root_git(repo, 'rev-parse', 'master')
    _commit(repo, 'base.txt', 'moved\n', 'meanwhile')

    moved = {'default': 'master', 'branch': res['branch'], 'steps': [], 'head': ''}
    with pytest.raises(RuntimeError, match='moved during the run'):
        land_step._land(moved, repo, stale)
    assert config_root_git(repo, 'rev-parse', 'master') != stale


# ————— profile, report, CLI —————

def test_layer_defaults_carry_the_layer_src_and_read_the_settings():
    """The defaults work for a plugin repo and name the full-run shape: precheck/smoke carry
    `{layer_src}` (a plugin's own src has no clacoto); the test default names no literal
    worker count or memory limit — `{memory_max}` is filled from `tests.memory_limit_mb`,
    and the workers and dist mode come from `tests.workers` / `tests.dist` in the sandbox."""
    defaults = di.DEPLOY_INTEGRATE_LAYER_DEFAULTS
    for name in ('precheck', 'smoke'):
        assert '{layer_src}' in defaults[name] and '{python}' in defaults[name]
    test = defaults['test']
    assert 'MemoryMax={memory_max}' in test and 'MemorySwapMax=0' in test
    assert '-n' not in test and '--dist' not in test and '{python}' in test


def test_test_settings_are_read_through_the_registry(monkeypatch):
    """Check timeout and kept logs read `tests.*` settings (env > setting)."""
    from clacoto_tools.config_ import config_setting as cs
    monkeypatch.setenv('CLACOTO_TESTS_PROOF_TIMEOUT_S', '17')
    monkeypatch.setenv('CLACOTO_TESTS_LOG_KEEP', '2')
    rows = cs.config_setting_registry()['rows']
    assert (rows['tests.check_timeout_s'].default, rows['tests.log_keep'].default) == (3600, 5)
    assert dc._deploy_integrate_check_timeout() == 17.0
    assert di._deploy_integrate_log_keep() == 2
    monkeypatch.delenv('CLACOTO_TESTS_PROOF_TIMEOUT_S')
    monkeypatch.delenv('CLACOTO_TESTS_LOG_KEEP')
    cs.config_setting_set({'tests.check_timeout_s': 23, 'tests.log_keep': 3}, env={})
    assert dc._deploy_integrate_check_timeout() == 23.0
    assert di._deploy_integrate_log_keep() == 3


def test_profile_reads_json_and_missing_or_broken_is_empty(tmp_path):
    """The profile reader returns the dict; a missing or broken file is an empty profile."""
    repo = _repo(tmp_path)
    assert deploy_integrate_profile(repo) == {}
    _profile(repo, test='true', identity_email='author@example.com')
    assert deploy_integrate_profile(repo)['test'] == 'true'
    (repo / di.DEPLOY_INTEGRATE_PROFILE).write_text('{broken', encoding='utf-8')
    assert deploy_integrate_profile(repo) == {}


def test_format_is_a_table_and_names_the_failure(tmp_path):
    """The report carries the step table; a failed run ends with FAILED and the error."""
    repo = _repo(tmp_path)
    _profile(repo)
    good = deploy_integrate_format(_run(repo, ['HEAD'], tmp_path))
    assert 'step' in good and 'worktree' in good and 'ok: HEAD' in good
    _profile(repo, test='false')
    bad = deploy_integrate_format(_run(repo, ['HEAD'], tmp_path))
    assert 'FAILED:' in bad and 'test failed' in bad


def test_main_returns_zero_on_success_and_one_on_failure(tmp_path, capsys, monkeypatch):
    """The CLI entry prints the table and passes the verdict as the exit code.

    The selector is pinned to a FULL decision: the profile test command must run for the
    verdict to turn on it — the selection lane has its own tests below.
    """
    user = f'pytest-{tmp_path.name}'
    monkeypatch.setattr(di, 'deploy_workdirs_root', lambda worktree_root='': Path('/tmp') / user)
    monkeypatch.setattr(checks_step, '_fast_select', lambda wt, default, python: {
        'full': True, 'tests': [], 'reasons': ['the CLI verdict, not the selection']})
    repo = _repo(tmp_path)
    _profile(repo)
    try:
        assert di._main([str(repo), 'HEAD', '--no-smoke']) == 0
        assert 'ok: HEAD' in capsys.readouterr().out
        _profile(repo, test='false')
        assert di._main([str(repo), 'HEAD']) == 1
        assert 'FAILED:' in capsys.readouterr().out
    finally:
        shutil.rmtree(Path('/tmp') / user, ignore_errors=True)


def test_main_flags_default_to_fast_and_full_forces_the_suite(tmp_path, monkeypatch):
    """A single-branch land passes fast=True without flags; `--full` flips it; both is a usage error.

    Search: deploy_integrate cli full flag, default fast single branch land.
    """
    seen = {}
    shape = {'ok': True, 'repo': 'demo', 'picked': [], 'steps': [], 'ahead': [], 'error': '',
             'head': 'x' * 12, 'log': '', 'worktree': '/w', 'branch': 'b', 'default': 'master',
             'batch': False, 'skipped': [], 'culprits': [], 'runs': 1, 'bisect': []}

    def fake(repo, refs, **kwargs):
        seen.update(kwargs)
        return dict(shape)

    monkeypatch.setattr(di, 'deploy_integrate', fake)
    assert di._main([str(tmp_path), 'HEAD']) == 0 and seen['fast'] is True
    assert di._main([str(tmp_path), 'HEAD', '--fast']) == 0 and seen['fast'] is True
    assert di._main([str(tmp_path), 'HEAD', '--full']) == 0 and seen['fast'] is False


def test_main_rejects_fast_and_full_together(tmp_path, monkeypatch, capsys):
    """`--fast` with `--full` contradicts: argparse answers the usage, nothing runs."""
    monkeypatch.setattr(di, 'deploy_integrate',
                        lambda *a, **kw: pytest.fail('the run must not start'))
    with pytest.raises(SystemExit) as bad:
        di._main([str(tmp_path), 'HEAD', '--fast', '--full'])
    assert bad.value.code == 2
    assert 'contradict' in capsys.readouterr().err


# ————— --fast: the selected tests —————

def test_fast_command_appends_the_selected_paths():
    """A shell string ending in pytest gets the paths quoted; an argv list gets them plain.

    Only the applied selection reports `applied=True` — the loop marks the subprocess with
    `CLACOTO_TESTS_FAST` from it, so a `tests.run` event says honestly it was a selected run.
    """
    decision = {'full': False, 'tests': ['a_test.py', 'dir/b_test.py'], 'reasons': []}
    cmd, note, applied = checks_step._fast_test_command('python -m pytest -q', decision)
    assert cmd == 'python -m pytest -q a_test.py dir/b_test.py'
    assert note == 'fast: 2 selected test file(s)' and applied is True
    cmd, note, applied = checks_step._fast_test_command(['python', '-m', 'pytest', '-q'], decision)
    assert cmd == ['python', '-m', 'pytest', '-q', 'a_test.py', 'dir/b_test.py']
    assert note == 'fast: 2 selected test file(s)' and applied is True


def test_fast_command_full_decision_keeps_the_suite_and_says_why():
    """The selector's FULL decision runs the whole command, carries its reasons, marks not-applied."""
    decision = {'full': True, 'tests': [], 'reasons': ['conftest.py: fixtures apply to all']}
    cmd, note, applied = checks_step._fast_test_command('python -m pytest -q', decision)
    assert cmd == 'python -m pytest -q' and applied is False
    assert 'full run' in note and 'conftest.py' in note


def test_fast_command_without_pytest_falls_back_to_full():
    """A profile command that cannot take paths runs unchanged, not marked as a fast run."""
    decision = {'full': False, 'tests': ['a_test.py'], 'reasons': []}
    cmd, note, applied = checks_step._fast_test_command('make check', decision)
    assert cmd == 'make check' and applied is False
    assert 'cannot take paths' in note and 'full suite' in note


def test_fast_command_empty_selection_skips_and_missing_selector_falls_back():
    """No affected tests skip the step; a missing selector runs the full suite; neither is fast."""
    cmd, note, applied = checks_step._fast_test_command('python -m pytest -q', {'full': False, 'tests': []})
    assert cmd is None and applied is False and 'no affected tests' in note
    cmd, note, applied = checks_step._fast_test_command('python -m pytest -q', None)
    assert cmd == 'python -m pytest -q' and applied is False
    assert 'selector unavailable' in note


def test_fast_command_tools_scope_runs_the_member_suite(tmp_path):
    """A tools decision runs the member's own pytest: into the member, its floors, its paths."""
    wt = _member_wt(tmp_path)
    decision = {'full': False, 'scope': 'tools', 'reasons': [],
                'tests': ['clacoto-tools/clacoto_tools/t_/t_test.py']}

    cmd, note, applied = checks_step._fast_test_command('python -m pytest -q', decision, wt)

    assert cmd.startswith(f'cd {wt / "clacoto-tools"} &&') and 'python -m pytest' in cmd
    assert 'clacoto_tools/t_/t_test.py' in cmd and '$PWD' in cmd
    assert applied is True and 'tools test file' in note


def test_fast_command_tools_full_runs_the_whole_member_suite(tmp_path):
    """A FULL decision scoped to the tools is the member suite alone — never the core one."""
    wt = _member_wt(tmp_path)
    decision = {'full': True, 'scope': 'tools', 'tests': [],
                'reasons': ['clacoto-tools/conftest.py: conftest fixtures apply to the whole suite']}

    cmd, note, applied = checks_step._fast_test_command('python -m pytest -q', decision, wt)

    assert cmd.startswith(f'cd {wt / "clacoto-tools"} &&') and 'pytest' in cmd
    assert applied is False and 'tools suite only' in note


def test_fast_command_both_scope_chains_the_two_suites(tmp_path):
    """A root shared file: the core command runs its part, then the member suite runs its own."""
    wt = _member_wt(tmp_path)
    decision = {'full': False, 'scope': 'both', 'reasons': [],
                'tests': ['src/x_test.py', 'clacoto-tools/clacoto_tools/t_/t_test.py']}

    cmd, note, applied = checks_step._fast_test_command('python -m pytest -q', decision, wt)

    head, tail = cmd.split(' && ', 1)          # the member half carries its own `cd &&`
    assert head == 'python -m pytest -q src/x_test.py'
    assert tail.startswith(f'cd {wt / "clacoto-tools"} &&')
    assert 'clacoto_tools/t_/t_test.py' in tail
    assert applied is True


def test_fast_command_scope_without_a_member_dir_stays_core(tmp_path):
    """A split-repo worktree has one package: a scope answer is demoted to the core behaviour."""
    decision = {'full': True, 'scope': 'both', 'reasons': ['r'], 'tests': []}

    cmd, note, applied = checks_step._fast_test_command('python -m pytest -q', decision, tmp_path)

    assert cmd == 'python -m pytest -q' and applied is False and 'full run' in note


def test_fast_select_carries_the_layer_src_beside_the_worktree_floors(tmp_path, monkeypatch):
    """The selector subprocess runs on the worktree's floors with the layer's src behind them.

    A plugin repository has no `clacoto` under its own floors, and without the layer on the
    path every plugin's selection answers "selector unavailable" and the full suite runs —
    the plugin's own floors (`src`, the repo root, `scripts`, `hooks`) stand in front, so the
    dependency walk resolves the plugin's modules the way its suite imports them; in a
    monorepo worktree the workspace member's floor stands there too.
    """
    wt = tmp_path / 'wt'
    wt.mkdir()
    seen = {}

    def fake_run(argv, cwd, env):
        seen['argv'] = argv
        seen['cwd'] = cwd
        seen['env'] = env
        return 0, '{"tests": ["a_test.py"], "full": false, "reasons": []}'

    monkeypatch.setattr(dc, '_check_run', fake_run)

    got = checks_step._fast_select(wt, 'master', 'python3')

    assert got == {'tests': ['a_test.py'], 'full': False, 'reasons': []}
    assert seen['argv'] == ['python3', '-m', 'clacoto.clacoto.code_.code_deps_tests',
                            str(wt), '--base', 'master', '--json']
    assert seen['cwd'] == wt
    assert seen['env']['PYTHONPATH'].split(':') == [
        str(wt / 'src'), str(wt), str(wt / 'scripts'), str(wt / 'hooks'),
        str(wt / 'clacoto-tools'), deploy_meta_layer_src()]


def test_fast_select_a_broken_selector_reports_its_error(tmp_path, monkeypatch):
    """A selector that cannot run or answers garbage says why in the fallback note."""
    wt = tmp_path / 'wt'
    wt.mkdir()
    monkeypatch.setattr(dc, '_check_run', lambda argv, cwd, env: (1, 'boom\nsecond line'))
    got = checks_step._fast_select(wt, 'master', 'python3')
    assert got == {'unavailable': 'boom'}
    cmd, note, applied = checks_step._fast_test_command('python -m pytest -q', got)
    assert cmd == 'python -m pytest -q' and applied is False
    assert 'selector unavailable' in note and 'boom' in note
    monkeypatch.setattr(dc, '_check_run', lambda argv, cwd, env: (0, 'not json at all'))
    assert checks_step._fast_select(wt, 'master', 'python3') == {'unavailable': 'not json at all'}


def test_fast_select_reports_the_exception_line_after_a_traceback(tmp_path, monkeypatch):
    """The folded output of a crashed selector names its exception line, not the traceback header."""
    wt = tmp_path / 'wt'
    wt.mkdir()
    traceback = ('Traceback (most recent call last):\n'
                 '  File "code_deps_tests.py", line 78, in <module>\n'
                 "ModuleNotFoundError: No module named 'clacoto_tools'\n")
    monkeypatch.setattr(dc, '_check_run', lambda argv, cwd, env: (1, traceback))
    assert checks_step._fast_select(wt, 'master', 'python3') == {
        'unavailable': "ModuleNotFoundError: No module named 'clacoto_tools'"}


def test_fast_select_retries_on_the_layer_interpreter_without_tools(tmp_path, monkeypatch):
    """When the configured interpreter lacks clacoto_tools, the selector retries once on the
    interpreter running the integration, which carries the layer's tools."""
    wt = tmp_path / 'wt'
    wt.mkdir()
    seen = []

    def fake_run(argv, cwd, env):
        seen.append(argv[0])
        if len(seen) == 1:
            return 1, ("Traceback (most recent call last):\n"
                       "ModuleNotFoundError: No module named 'clacoto_tools'\n")
        return 0, '{"tests": ["a_test.py"], "full": false, "reasons": []}'

    monkeypatch.setattr(dc, '_check_run', fake_run)
    got = checks_step._fast_select(wt, 'master', 'python3')
    assert got == {'tests': ['a_test.py'], 'full': False, 'reasons': []}
    assert seen == ['python3', sys.executable]


def test_fast_runs_the_selected_paths_and_marks_the_run(tmp_path, monkeypatch):
    """The loop under --fast runs only the selected paths and marks the run."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    repo = _repo(tmp_path)
    _profile(repo)
    _commit(repo, 'selected_env_test.py',
            "def test_selected():\n    pass\n",
            'a selected test that checks the fast marker')
    _commit(repo, 'unselected_boom_test.py',
            'def test_boom():\n    assert False\n',
            'an unselected failing test')
    monkeypatch.setattr(checks_step, '_fast_select',
                        lambda wt, default, python: {'full': False, 'reasons': [],
                                                     'tests': ['selected_env_test.py']})
    real_run = dc._check_run
    seen_env = {}

    def spy(argv, cwd, env):
        if 'CLACOTO_TESTS_FAST' in env or 'CLACOTO_TESTS_FULL' in env:
            seen_env.update(env)
        return real_run(argv, cwd, env)

    monkeypatch.setattr(dc, '_check_run', spy)

    res = _run(repo, ['HEAD'], tmp_path, fast=True)

    assert res['ok'], res['error']
    step = next(one for one in res['steps'] if one['step'] == 'test')
    assert 'fast: 1 selected test file(s)' in step['detail']
    assert seen_env.get('CLACOTO_TESTS_FAST') == '1'
    assert 'CLACOTO_TESTS_FULL' not in seen_env
    assert step.get('fast') is True
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines() if one.strip()]
    test_event = next(one for one in events if one['payload']['step'] == 'test')
    assert test_event['payload']['fast'] is True


def test_fast_full_fallback_records_no_fast_run(tmp_path, monkeypatch):
    """A FULL decision runs the whole suite unmarked: no env, no step flag, `fast: false` event."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    repo = _repo(tmp_path)
    envs = tmp_path / 'env.txt'
    _profile(repo, test=f'printf "[%s]" "$CLACOTO_TESTS_FAST" > {shlex.quote(str(envs))}')
    monkeypatch.setattr(checks_step, '_fast_select',
                        lambda wt, default, python: {'full': True, 'tests': [],
                                                     'reasons': ['conftest.py changed']})

    res = _run(repo, ['HEAD'], tmp_path, fast=True)

    assert res['ok'], res['error']
    assert envs.read_text(encoding='utf-8').strip() == '[]'  # the marker never reached the suite
    step = next(one for one in res['steps'] if one['step'] == 'test')
    assert not step.get('fast')
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines() if one.strip()]
    test_event = next(one for one in events if one['payload']['step'] == 'test')
    assert test_event['payload']['fast'] is False


def test_fast_full_decision_runs_the_whole_command(tmp_path, monkeypatch):
    """A FULL decision leaves the profile command untouched and the row carries the why."""
    repo = _repo(tmp_path)
    log = tmp_path / 'args.txt'
    _profile(repo, test=f'echo full "$@" > {shlex.quote(str(log))}')
    monkeypatch.setattr(checks_step, '_fast_select',
                        lambda wt, default, python: {'full': True, 'tests': [],
                                                     'reasons': ['conftest.py changed']})

    res = _run(repo, ['HEAD'], tmp_path, fast=True)

    assert res['ok'], res['error']
    assert log.read_text(encoding='utf-8').strip() == 'full'
    step = next(one for one in res['steps'] if one['step'] == 'test')
    assert 'full run' in step['detail'] and 'conftest.py changed' in step['detail']


def test_fast_empty_selection_skips_the_test_step(tmp_path, monkeypatch):
    """No affected tests: the step is skipped, not run as the whole suite."""
    repo = _repo(tmp_path)
    _profile(repo, test='false')
    monkeypatch.setattr(checks_step, '_fast_select',
                        lambda wt, default, python: {'full': False, 'tests': [], 'reasons': []})

    res = _run(repo, ['HEAD'], tmp_path, fast=True)

    assert res['ok'], res['error']
    step = next(one for one in res['steps'] if one['step'] == 'test')
    assert step['result'] == 'skip' and 'no affected tests' in step['detail']


def test_fast_selector_works_in_a_bare_repo(tmp_path, monkeypatch):
    """The layer's selector reaches the launcher in a base-like repo at its base: the empty
    selection skips the test step instead of running the whole suite."""
    repo = _base_repo(tmp_path)
    _profile(repo, test='true')
    monkeypatch.setattr(checks_step, 'project_setup_python', lambda root: sys.executable)

    res = _run(repo, ['HEAD'], tmp_path, fast=True)

    assert res['ok'], res['error']
    step = next(one for one in res['steps'] if one['step'] == 'test')
    assert step['result'] == 'skip' and 'no affected tests' in step['detail']


def test_the_landing_leaves_the_interpreter_to_the_launcher(tmp_path, monkeypatch):
    """The python of the calling shell never reaches the suite: a landing and the one test
    command must run the same tests on the same libraries."""
    repo = _base_repo(tmp_path)
    _profile(repo, test='true')
    monkeypatch.setenv('CLAUDE_PLUGIN_OPTION_PYTHON', '/nowhere/python')
    asked, real = [], checks_step.deploy_baseland_launch
    monkeypatch.setattr(checks_step, 'deploy_baseland_launch', lambda *a, **k: (
        asked.append(k) or real(*a, **k)))

    _run(repo, ['HEAD'], tmp_path)

    assert asked and all('fallback_python' not in one for one in asked)


def test_fast_base_worktree_with_one_changed_file_selects_tests(tmp_path, monkeypatch):
    """A base-like worktree with a one-file change runs the selected test, not the full suite."""
    repo = _base_repo(tmp_path)
    (repo / 'src' / 'clacoto' / 'clacoto' / 'mod.py').write_text(
        '"""Mod."""\nX = 1\n', encoding='utf-8')
    (repo / 'src' / 'clacoto' / 'clacoto' / 'mod_test.py').write_text(
        'def test_x():\n    assert True\n', encoding='utf-8')
    (repo / 'src' / 'clacoto' / 'clacoto' / 'boom_test.py').write_text(
        'def test_boom():\n    assert False\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'a tested module')
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'src/clacoto/clacoto/mod.py', '"""Mod."""\nX = 2\n', 'one file change')
    _git(repo, 'checkout', '-q', 'master')
    _profile(repo)

    res = _run(repo, ['feature'], tmp_path, fast=True)

    assert res['ok'], res['error']
    step = next(one for one in res['steps'] if one['step'] == 'test')
    assert 'fast: 1 selected test file(s)' in step['detail']
    assert step.get('fast') is True


def test_fast_without_the_selector_falls_back_to_full(tmp_path, monkeypatch):
    """A worktree whose selector cannot run falls back to the full suite, marked full."""
    repo = _repo(tmp_path)
    _profile(repo)
    _commit(repo, 'env_check_test.py',
            "import os\n\ndef test_full_intent():\n"
            "    assert 'CLACOTO_TESTS_FAST' not in os.environ\n"
            "    assert os.environ.get('CLACOTO_TESTS_FULL') == '1'\n",
            'a test that checks the full marker')
    monkeypatch.setattr(checks_step, '_fast_select',
                        lambda wt, default, python: {'unavailable': 'broken'})

    res = _run(repo, ['HEAD'], tmp_path, fast=True)

    assert res['ok'], res['error']
    step = next(one for one in res['steps'] if one['step'] == 'test')
    assert step['result'] == 'ok' and 'selector unavailable' in step['detail']


def test_default_single_land_runs_the_fast_lane(tmp_path, monkeypatch):
    """A single-branch land is fast by default: the selection reaches the test step unasked.

    The call carries no `fast` key on purpose — the default of `deploy_integrate` is what the
    loop mechanics tests turn off in their `_run` helper.
    """
    repo = _repo(tmp_path)
    _profile(repo)
    _commit(repo, 'selected_env_test.py',
            "def test_selected():\n    pass\n",
            'a selected test that checks the fast marker')
    _commit(repo, 'unselected_boom_test.py',
            'def test_boom():\n    assert False\n',
            'an unselected failing test')
    monkeypatch.setattr(checks_step, '_fast_select',
                        lambda wt, default, python: {'full': False, 'reasons': [],
                                                     'tests': ['selected_env_test.py']})

    res = deploy_integrate(repo, ['HEAD'], worktree_root=str(tmp_path / 'base'))

    assert res['ok'], res['error']
    step = next(one for one in res['steps'] if one['step'] == 'test')
    assert step.get('fast') is True


def test_full_flag_keeps_the_suite_and_marks_the_budget_intent(tmp_path, monkeypatch):
    """`fast=False` (--full): no selector call, the command runs whole, the full intent is marked."""
    repo = _repo(tmp_path)
    log = tmp_path / 'args.txt'
    envs = tmp_path / 'env.txt'
    _profile(repo, test=f'echo plain "$@" > {shlex.quote(str(log))}; '
                        f'printf "[%s]" "$CLACOTO_TESTS_FULL" > {shlex.quote(str(envs))}')

    def refuse(*args):
        raise AssertionError('the suite-intent land must not consult the selector')

    monkeypatch.setattr(checks_step, '_fast_select', refuse)

    res = _run(repo, ['HEAD'], tmp_path, fast=False)

    assert res['ok'], res['error']
    assert log.read_text(encoding='utf-8').strip() == 'plain'
    assert envs.read_text(encoding='utf-8').strip() == '[1]'
    step = next(one for one in res['steps'] if one['step'] == 'test')
    assert 'fast:' not in step['detail']


def test_fast_selected_run_carries_no_full_intent(tmp_path, monkeypatch):
    """A selected run is not a full run: the sandbox plan must stay out — no CLACOTO_TESTS_FULL."""
    monkeypatch.delenv('CLACOTO_TESTS_FULL', raising=False)
    repo = _repo(tmp_path)
    _profile(repo)
    _commit(repo, 'selected_env_test.py',
            "def test_selected():\n    pass\n",
            'a selected test that checks the fast marker')
    _commit(repo, 'unselected_boom_test.py',
            'def test_boom():\n    assert False\n',
            'an unselected failing test')
    monkeypatch.setattr(checks_step, '_fast_select',
                        lambda wt, default, python: {'full': False, 'reasons': [],
                                                     'tests': ['selected_env_test.py']})

    res = _run(repo, ['HEAD'], tmp_path, fast=True)

    assert res['ok'], res['error']
    step = next(one for one in res['steps'] if one['step'] == 'test')
    assert 'fast: 1 selected test file(s)' in step['detail']


def test_full_fallback_marks_the_budget_intent_too(tmp_path, monkeypatch):
    """A FULL decision of the selector runs the whole command — and says so to the sandbox plan."""
    repo = _repo(tmp_path)
    envs = tmp_path / 'env.txt'
    _profile(repo, test=f'printf "[%s]" "$CLACOTO_TESTS_FULL" > {shlex.quote(str(envs))}; '
                        f'echo pytest "$@" > /dev/null')
    monkeypatch.setattr(checks_step, '_fast_select',
                        lambda wt, default, python: {'full': True, 'tests': [],
                                                     'reasons': ['conftest.py changed']})

    res = _run(repo, ['HEAD'], tmp_path, fast=True)

    assert res['ok'], res['error']
    assert envs.read_text(encoding='utf-8').strip() == '[1]'


# ————— gc: the loop's own temp outputs —————

def test_gc_keeps_the_five_newest_logs_and_touches_nothing_else(tmp_path):
    """Seven logs of this repo: the two oldest fall; other files and other repos stay."""
    repo = _repo(tmp_path)
    base = tmp_path / 'base'
    base.mkdir()
    names = [f'demo-integrate-test-2024010{i}-120000.log' for i in range(1, 8)]
    for one in names:
        (base / one).write_text('tail\n', encoding='utf-8')
    (base / 'other-integrate-test-20240101-000000.log').write_text('other repo\n',
                                                                   encoding='utf-8')
    (base / 'notes.txt').write_text('keep\n', encoding='utf-8')
    (base / 'demo-integrate-archive.log').mkdir()     # a directory is never a log

    res = di.deploy_integrate_gc(repo, worktree_root=str(base))

    assert res['ok'], res['error']
    assert [Path(one).name for one in res['dropped']] == names[:2]
    assert [Path(one).name for one in res['kept']] == names[2:]
    assert not (base / names[0]).exists() and not (base / names[1]).exists()
    assert (base / names[6]).exists() and (base / 'notes.txt').exists()
    assert (base / 'other-integrate-test-20240101-000000.log').exists()
    assert (base / 'demo-integrate-archive.log').is_dir()
    assert res['worktrees'] == []


def test_gc_prunes_a_stale_worktree_registration_but_never_a_live_one(tmp_path):
    """A worktree directory removed by hand leaves a stale registration; gc drops it — a live
    worktree is left alone, its files intact."""
    repo = _repo(tmp_path)
    _git(repo, 'branch', 'flat')
    _profile(repo)
    first = _run(repo, ['flat'], tmp_path)
    assert first['ok'], first['error']
    shutil.rmtree(first['worktree'])                  # a human cleaned the directory

    res = di.deploy_integrate_gc(repo, worktree_root=str(tmp_path / 'base'))

    assert res['ok'], res['error']
    assert res['worktrees'] == [str(tmp_path / 'base' / 'demo-integrate')]
    assert str(tmp_path / 'base' / 'demo-integrate') not in \
        [str(one['path']) for one in di.git_worktree_list(repo)]

    second = _run(repo, ['flat'], tmp_path)           # the loop raises the worktree again
    assert second['ok'], second['error']
    again = di.deploy_integrate_gc(repo, worktree_root=str(tmp_path / 'base'))
    assert again['ok'] and again['worktrees'] == []
    assert (tmp_path / 'base' / 'demo-integrate').is_dir()


def test_a_successful_land_sweeps_the_old_check_logs(tmp_path):
    """After a landing the repo keeps only its five newest check logs, and the row says so."""
    repo = _repo(tmp_path)
    _git(repo, 'branch', 'flat')
    _profile(repo)
    base = tmp_path / 'base'
    base.mkdir()
    names = [f'demo-integrate-precheck-2024010{i}-120000.log' for i in range(1, 7)]
    for one in names:
        (base / one).write_text('tail\n', encoding='utf-8')

    res = _run(repo, ['flat'], tmp_path, land=True)

    assert res['ok'], res['error']
    row = next(one for one in res['steps'] if one['step'] == 'gc')
    assert row['result'] == 'ok' and 'dropped 1' in row['detail']
    assert [one.name for one in sorted(base.glob('demo-integrate-*.log'))] == names[1:]


def test_a_failing_run_leaves_no_scratch_and_still_caps_the_logs(tmp_path):
    """The owner principle does not wait for a green verdict: a stopped run cleans its logs
    to the cap, sweeps what a killed run left, and leaves no scratch of its own."""
    repo = _repo(tmp_path)
    _git(repo, 'branch', 'flat')
    _profile(repo)
    base = tmp_path / 'base'
    base.mkdir()
    now = time.time()
    for i in range(1, 8):                               # an old pile: seven logs
        spot = base / f'demo-integrate-check-2024010{i}-120000.log'
        spot.write_text('tail\n', encoding='utf-8')
        os.utime(spot, (now - (8 - i) * 3600, now - (8 - i) * 3600))
    zombie = base / 'demo-land' / 'base-zombie01'        # a killed run's scratch
    zombie.mkdir(parents=True)
    (zombie / wd.DEPLOY_WORKDIRS_OWNER_FILE).write_text(
        json.dumps({'pid': 4294967295, 'tool': 'deploy_integrate', 'started': 0}),
        encoding='utf-8')                                # an owner pid that cannot exist
    _profile(repo, test='false')                        # the loop stops at the test step

    res = _run(repo, ['flat'], tmp_path)

    assert not res['ok']
    assert not zombie.exists()                          # swept at the run start, verdict aside
    assert len(list(base.glob('demo-integrate-*.log'))) <= 5   # the pile capped by the finally
    assert _scratch_dirs(base) == []                    # and nothing of this run stayed

    res = di.deploy_integrate_gc(repo, worktree_root=str(base))
    assert not res['workdirs']['sweep']['dropped']      # the safety net finds nothing left
    assert not res['workdirs']['retained']['dropped']


def test_main_gc_cleans_from_the_command_line(tmp_path, capsys, monkeypatch):
    """`--gc` without refs cleans instead of integrating and stays out of /tmp/<user>."""
    user = f'pytest-{tmp_path.name}'
    monkeypatch.setattr(di, 'deploy_workdirs_root', lambda worktree_root='': Path('/tmp') / user)
    repo = _repo(tmp_path)
    base = Path('/tmp') / user
    try:
        base.mkdir(parents=True, exist_ok=True)
        for i in range(1, 8):
            (base / f'demo-integrate-test-2024010{i}-120000.log').write_text('x\n',
                                                                             encoding='utf-8')
        assert di._main([str(repo), '--gc']) == 0
        assert 'dropped 2' in capsys.readouterr().out
        assert len(list(base.glob('demo-integrate-*.log'))) == 5
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_gc_reports_ten_old_plugin_copies_and_removes_none(tmp_path):
    """`--gc` only reports the old plugin copies: all ten stay, and the row names the by-hand
    command that would move them to the trash."""
    repo = _repo(tmp_path)
    home = tmp_path / 'fake-claude'
    copies = _old_plugin_copies(home, 10)
    assert len(copies) == 10

    res = di.deploy_integrate_gc(repo, worktree_root=str(tmp_path / 'base'),
                                 claude_home=str(home))

    assert res['ok'], res['error']
    assert len(res['cache']['dropped']) == 8       # the newest two are kept, the rest reported
    assert all(one.is_dir() for one in copies)     # the report alone touched nothing
    text = di._gc_format(res)
    assert 'plugin cache: 8 old versions' in text
    assert 'to move them to the trash: cct deploy_.deploy_plugin_cache --apply' in text


def test_a_land_reports_old_plugin_copies_and_removes_none(tmp_path, monkeypatch):
    """A landing ends with the same dry plugin-cache report: all ten copies stay in place."""
    repo = _repo(tmp_path)
    _git(repo, 'branch', 'flat')
    _profile(repo)
    home = tmp_path / 'fake-claude'
    copies = _old_plugin_copies(home, 10)
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(home))

    res = _run(repo, ['flat'], tmp_path, land=True)

    assert res['ok'], res['error']
    assert all(one.is_dir() for one in copies)
    row = next(one for one in res['steps'] if one['step'] == 'gc')
    assert row['result'] == 'ok'
    assert 'plugin cache: 8 old versions' in row['detail']
    assert 'cct deploy_.deploy_plugin_cache --apply' in row['detail']


# ————— batch landing: one cycle, bisect, conflict skips —————

def test_batch_lands_all_branches_with_one_check_cycle(tmp_path):
    """Three branches: one worktree cycle, the suite once, everything lands with one bump off."""
    repo = _repo(tmp_path)
    runs = tmp_path / 'runs.txt'
    _profile(repo, test=f'echo x >> {runs}')
    for name, file in (('one', 'a.py'), ('two', 'b.py'), ('three', 'c.py')):
        _git(repo, 'checkout', '-qb', name)
        _commit(repo, file, f'{name}\n', name)
        _git(repo, 'checkout', '-q', 'master')

    res = _run(repo, ['one', 'two', 'three'], tmp_path, land=True, no_bump=True)

    assert res['ok'], res['error']
    assert res['batch'] and res['runs'] == 1
    assert runs.read_text(encoding='utf-8').strip().splitlines() == ['x']     # suite once
    landed = _git(repo, 'log', '--format=%s', 'master').splitlines()
    assert landed[:3] == ['three', 'two', 'one']
    steps = {one['step']: one['result'] for one in res['steps']}
    assert steps['pick'] == steps['test'] == steps['land'] == 'ok'


def test_batch_skips_a_conflicting_branch_and_lands_the_rest(tmp_path):
    """A real code conflict costs its branch only: skipped with the report, the rest lands,
    the run is red and names the file."""
    repo = _repo(tmp_path)
    _profile(repo)
    _git(repo, 'checkout', '-qb', 'first')
    _commit(repo, 'file.txt', 'first\n', 'first edit')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'clash')
    _commit(repo, 'file.txt', 'clash\n', 'clash edit')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'second')
    _commit(repo, 'free.txt', 'second\n', 'second file')
    _git(repo, 'checkout', '-q', 'master')

    res = _run(repo, ['first', 'clash', 'second'], tmp_path, land=True, no_bump=True)

    assert not res['ok'] and res['skipped']
    assert res['skipped'][0]['ref'] == 'clash'
    assert 'file.txt' in res['error'] and 'UNRESOLVED' in res['error']
    landed = _git(repo, 'log', '--format=%s', 'master').splitlines()
    assert 'clash edit' not in landed and 'first edit' in landed and 'second file' in landed
    assert res['runs'] == 1                       # the skip is free, no bisect for it


def test_batch_bisects_a_red_branch_and_lands_the_green_set(tmp_path):
    """The combined suite is red: halving names the culprit, the green branches still land,
    every extra cycle is a row."""
    repo = _repo(tmp_path)
    _profile(repo, test='test ! -e bad.txt')
    _git(repo, 'checkout', '-qb', 'good')
    _commit(repo, 'good.txt', 'x\n', 'good')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'bad')
    _commit(repo, 'bad.txt', 'x\n', 'bad')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'late')
    _commit(repo, 'late.txt', 'x\n', 'late')
    _git(repo, 'checkout', '-q', 'master')

    res = _run(repo, ['good', 'bad', 'late'], tmp_path, land=True, no_bump=True)

    assert not res['ok'] and res['culprits'] == ['bad']
    assert res['runs'] >= 2
    rows = [one for one in res['steps'] if one['step'] == 'bisect-run']
    assert rows and any('bad' in one['detail'] and one['result'] == 'fail' for one in rows)
    landed = _git(repo, 'log', '--format=%s', 'master').splitlines()
    assert 'bad' not in landed and 'good' in landed and 'late' in landed


def test_batch_never_runs_the_fast_lane(tmp_path):
    """`--fast` with a batch: the full suite still runs — the batch IS the combined tree."""
    repo = _repo(tmp_path)
    runs = tmp_path / 'runs.txt'
    _profile(repo, test=f'echo x >> {runs}')
    (repo / 'docs').mkdir()
    (repo / 'src').mkdir()
    _git(repo, 'checkout', '-qb', 'docs')
    _commit(repo, 'docs/notes.md', '# notes\n', 'docs only')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'checkout', '-qb', 'other')
    _commit(repo, 'src/thing.py', 'x = 1\n', 'a source file')
    _git(repo, 'checkout', '-q', 'master')

    res = _run(repo, ['docs', 'other'], tmp_path, fast=True)

    assert res['ok'], res['error']
    assert runs.read_text(encoding='utf-8').strip() == 'x'        # the suite ran despite --fast


def test_fast_lane_skips_the_suite_for_a_docs_only_branch(tmp_path):
    """A single branch touching only docs and assets: `--fast` takes the lane to its end."""
    repo = _repo(tmp_path)
    runs = tmp_path / 'runs.txt'
    _profile(repo, test=f'echo x >> {runs}')
    (repo / 'docs' / 'img').mkdir(parents=True, exist_ok=True)
    _git(repo, 'checkout', '-qb', 'docs')
    _commit(repo, 'docs/notes.md', '# notes\n', 'docs only')
    _commit(repo, 'docs/img/pic.html', '<html>\n', 'an asset too')
    _git(repo, 'checkout', '-q', 'master')

    res = _run(repo, ['docs'], tmp_path, fast=True)

    assert res['ok'], res['error']
    assert not runs.exists()
    test_row = next(one for one in res['steps'] if one['step'] == 'test')
    assert test_row['result'] == 'skip' and 'docs/assets-only' in test_row['detail']


def test_a_docs_only_branch_runs_the_declared_lints_alone(tmp_path):
    """The repository switched a lint on: a docs-only landing runs `pyproject.toml`, not the suite.

    The sample repository has no documentation of its own, so the lint stops the landing: its
    name in the error is the proof that it really ran.
    """
    repo = _repo(tmp_path)
    runs = tmp_path / 'runs.txt'
    _profile(repo, test=f'echo pytest >> {runs} && echo')
    _commit(repo, 'pyproject.toml', '[tool.clacoto.tests]\nlints = ["docs"]\n',
            'switch the lint on')
    (repo / 'docs').mkdir()
    _git(repo, 'checkout', '-qb', 'docs')
    _commit(repo, 'docs/notes.md', '# notes\n', 'docs only')
    _git(repo, 'checkout', '-q', 'master')

    res = _run(repo, ['docs'], tmp_path, fast=True)

    assert not res['ok']
    assert 'FAILED pyproject.toml::docs' in res['error']      # the last line: the error keeps only the tail
    assert not runs.exists()                        # the profile command is data, never run
    cmd, _, applied = checks_step._fast_test_command('python -m pytest -q', {'tests': []}, repo)
    assert cmd == 'python -m pytest -q pyproject.toml' and applied


# ————— batch with shared counters —————

def test_batch_lands_two_branches_with_one_counters_commit(tmp_path, monkeypatch):
    """The card's shape: both branches bump the same level, each freezes its own name — the
    batch lands the union with max+1, committed once, in a single suite cycle."""
    monkeypatch.setattr(dependent_step, 'deploy_dependent_plans', lambda: [])
    repo = _counters_repo(tmp_path)
    _profile(repo)
    _counters_branch(repo, 'left', level=6, names=('a:one', 'a:two', 'a:left'))
    _counters_branch(repo, 'right', level=6, names=('a:one', 'a:two', 'a:right'))

    res = _run(repo, ['left', 'right'], tmp_path, land=True, no_bump=True)

    assert res['ok'], res['error']
    assert res['runs'] == 1
    api = _git(repo, 'show', 'master:src/clacoto/clacoto/clacoto_api.py')
    assert 'CLACOTO_API_LEVEL = 7' in api                        # max(6, 6) + 1
    assert "'a:left'," in api and "'a:right'," in api            # the union
    subjects = _git(repo, 'log', '--format=%s', 'master')
    assert subjects.count(counters_step.DEPLOY_COUNTERS_COMMIT_MARK) == 1
    counters = next(one for one in res['steps'] if one['step'] == 'counters')
    assert counters['result'] == 'ok' and 'CLACOTO_API_LEVEL' in counters['detail']


def test_counters_commit_is_kept_on_a_rerun(tmp_path, monkeypatch):
    """A red run leaves the counters commit; the rerun keeps it, repairs to the same numbers
    and does not stack a second counters commit."""
    monkeypatch.setattr(dependent_step, 'deploy_dependent_plans', lambda: [])
    repo = _counters_repo(tmp_path)
    # the branch froze a name and forgot the bump: the counters pass owns the level
    _counters_branch(repo, 'left', level=5, names=('a:one', 'a:two', 'a:left'))
    _profile(repo, test='false')
    first = _run(repo, ['left'], tmp_path)
    assert not first['ok']
    _profile(repo)

    res = _run(repo, ['left'], tmp_path)

    assert res['ok'], res['error']
    api = _git(res['worktree'], 'show', 'HEAD:src/clacoto/clacoto/clacoto_api.py')
    assert 'CLACOTO_API_LEVEL = 6' in api                        # one side, its own bump owns
    subjects = _git(res['worktree'], 'log', '--format=%s', f'{res["default"]}..HEAD')
    assert subjects.count(counters_step.DEPLOY_COUNTERS_COMMIT_MARK) <= 1


def test_batch_runs_the_declared_golden_regeneration(tmp_path, monkeypatch):
    """`regen_goldens` in the profile runs after the picks; the goldens it rewrote land
    inside the counters commit of a batch that otherwise moves no counter."""
    monkeypatch.setattr(dependent_step, 'deploy_dependent_plans', lambda: [])
    repo = _counters_repo(tmp_path)
    (repo / 'golden').mkdir()
    _commit(repo, 'golden/dashboard.html', 'old\n', 'a golden file')
    _profile(repo, regen_goldens='printf new > golden/dashboard.html')
    _git(repo, 'checkout', '-qb', 'quiet')
    _commit(repo, 'free.txt', 'x\n', 'quiet branch')
    _git(repo, 'checkout', '-q', 'master')

    res = _run(repo, ['quiet'], tmp_path, land=True, no_bump=True)

    assert res['ok'], res['error']
    page = _git(repo, 'show', 'master:golden/dashboard.html')
    assert page.strip() == 'new'
    counters = next(one for one in res['steps'] if one['step'] == 'counters')
    assert 'golden/dashboard.html' in counters['detail']


def test_landed_packages_names_the_packages_the_landing_touched(tmp_path):
    """Files under the member dir are the tools package's, the rest the core's."""
    repo = _repo(tmp_path)
    (repo / 'clacoto-tools').mkdir(exist_ok=True)
    _commit(repo, 'clacoto-tools/net.py', 'X = 1\n', 'member file')
    _commit(repo, 'note.txt', 'core file\n', 'core file')
    ahead = _git(repo, 'log', '--format=%h %s', 'HEAD~2..HEAD').splitlines()
    assert bump_step._landed_packages(repo, ahead) == ('core', 'tools')
    one = _git(repo, 'log', '--format=%h %s', 'HEAD~2..HEAD~1').splitlines()
    assert bump_step._landed_packages(repo, one) == ('tools',)


def test_landed_packages_of_a_one_package_repo_is_core(tmp_path):
    """Without the member dir the repo is one package — every landing touches the core."""
    repo = _repo(tmp_path)
    _commit(repo, 'note.txt', 'core note\n', 'core note')
    ahead = _git(repo, 'log', '--format=%h %s', 'HEAD~1..HEAD').splitlines()
    assert bump_step._landed_packages(repo, ahead) == ('core',)


def test_run_timeout_keeps_partial_output_and_kills_the_process_group(monkeypatch, tmp_path):
    """TimeoutExpired bytes are decoded and the process group is killed through the limit passed."""
    timeouts = []
    killed = []

    class FakeProc:
        pid = 424242
        returncode = None

        def communicate(self, input=None, timeout=None):
            timeouts.append(timeout)
            if len(timeouts) == 1:
                raise subprocess.TimeoutExpired(['fake'], timeout, output=b'before hang\n')
            return '', ''

        def kill(self):
            raise AssertionError('killpg succeeded, proc.kill must not run')

    proc = FakeProc()

    def fake_popen(argv, **kwargs):
        assert kwargs['start_new_session'] is True
        return proc

    monkeypatch.setattr(dc.subprocess, 'Popen', fake_popen)
    monkeypatch.setattr(dc.os, 'killpg',
                        lambda pid, sig: killed.append((pid, sig)))
    done = deploy_command_run(['fake'], cwd=tmp_path, timeout=0.4)
    assert done['timeout'] and done['rc'] is None
    assert 'before hang' in done['out'] and 'timed out after 0.4 s' in done['out']
    assert timeouts == [0.4, 5]
    assert killed == [(proc.pid, signal.SIGKILL)]


def test_shared_pure_helpers_keep_their_contract():
    """Decoded, tail, row, number and name normalization keep the shared vocabulary."""
    assert deploy_command_decoded(b'bad\xff') == 'bad\ufffd'
    assert deploy_command_decoded(None) == ''
    assert deploy_command_tail('a\n\nb\nc', 2) == 'b\nc'
    res = {'steps': []}
    row = deploy_command_row(res, 'step', time.monotonic(), 'ok', reason='')
    assert row['reason'] == '' and res['steps'] == [row]
    assert deploy_meta_number('4', 10) == 4.0
    assert deploy_meta_number('-1', 10) == 10
    assert deploy_meta_number('x', 10) == 10
    assert deploy_meta_normalize_name('My_Pkg.Name') == 'my-pkg-name'


def test_shared_url_and_python_environment_helpers(tmp_path):
    """URLs fold scheme, host, .git and trailing slash; a venv interpreter leads PATH."""
    urls = {deploy_remote_url_normalize('https://GitHub.com/Example/Repo.git')}
    assert 'https://github.com/Example/Repo' in urls
    assert deploy_remote_url_matches('git+https://github.com/Example/Repo.git', urls)
    python = tmp_path / 'env' / 'bin' / 'python'
    python.parent.mkdir(parents=True)
    python.write_text('')
    env = deploy_command_env_for_python(str(python))
    assert env['VIRTUAL_ENV'] == str(python.parent.parent)
    assert env['CLACOTO_SHIP_PYTHON'] == str(python)
    assert env['PATH'].startswith(str(python.parent) + os.pathsep)


def test_shared_git_state_and_profile_fill(tmp_path):
    """Git head/source/remote state and the profile token vocabulary read a real temp repo."""
    repo, remote = _make_repo(tmp_path, name='shared')
    head = _git(repo, 'rev-parse', 'master')
    assert deploy_git_head(repo) == head
    assert deploy_git_source(repo) == str(remote)
    name, url, sha, error = deploy_remote_state(repo, 'master')
    assert name == 'origin' and url == str(remote) and sha == head and not error
    profile = deploy_meta_project(repo)[0]
    assert profile['name'] == 'clacoto'
    assert deploy_meta_pyprojects(repo) == [repo / 'pyproject.toml']
    fill = deploy_meta_fill(repo, tmp_path)
    assert fill['repo'] == str(repo) and fill['worktree'] == str(tmp_path)
    assert fill['python'] and fill['layer_src']
    env = deploy_git_commit_env(repo, {'identity_email': 'a@example.com',
                                              'identity_name': 'A'})
    assert env['GIT_AUTHOR_EMAIL'] == env['GIT_COMMITTER_EMAIL'] == 'a@example.com'
    assert env['GIT_AUTHOR_NAME'] == env['GIT_COMMITTER_NAME'] == 'A'


def test_bump_release_events_write_one_row_per_package(monkeypatch, tmp_path):
    """A bumped release sends one `deploy.release` note per package, old -> new."""
    from clacoto.event_ import event_core
    from clacoto.deploy_ import deploy_integrate
    seen = []
    monkeypatch.setattr(event_core, 'event_core_note',
                        lambda kind, payload, **kw: seen.append((kind, payload)))
    bump_step._bump_release_events(tmp_path / 'clacoto', {
        'releases': [{'package': 'core', 'old': '1.0', 'new': '1.1'},
                     {'package': 'tools', 'old': '2.0', 'new': '2.1'}]})
    assert seen == [
        ('deploy.release', {'repo': 'clacoto', 'action': 'release', 'package': 'core',
                            'version_from': '1.0', 'version_to': '1.1', 'result': 'released'}),
        ('deploy.release', {'repo': 'clacoto', 'action': 'release', 'package': 'tools',
                            'version_from': '2.0', 'version_to': '2.1', 'result': 'released'})]



def test_bump_release_event_names_the_addon_project_not_core(monkeypatch, tmp_path):
    """A standalone add-on release uses its own project name, not the internal core label."""
    from clacoto.event_ import event_core
    repo = tmp_path / 'alpha-addon'
    repo.mkdir()
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "alpha-addon"\nversion = "0.1.124"\n')
    seen = []
    monkeypatch.setattr(event_core, 'event_core_note',
                        lambda kind, payload, **kw: seen.append((kind, payload)))
    bump_step._bump_release_events(repo, {
        'releases': [{'package': 'core', 'old': '0.1.123', 'new': '0.1.124'}]})
    assert seen == [('deploy.release', {
        'repo': 'alpha-addon', 'action': 'release', 'package': 'alpha-addon',
        'version_from': '0.1.123', 'version_to': '0.1.124', 'result': 'released'})]

def test_bump_release_events_of_a_tag_name_the_declared_version(monkeypatch, tmp_path):
    """A `--no-bump` tag only names the declared version: from and to are the same."""
    from clacoto.event_ import event_core
    from clacoto.deploy_ import deploy_integrate
    seen = []
    monkeypatch.setattr(event_core, 'event_core_note',
                        lambda kind, payload, **kw: seen.append((kind, payload)))
    bump_step._bump_release_events(tmp_path / 'clacoto', {
        'releases': [{'package': 'core', 'version': '1.2', 'tag': 'v1.2', 'tagged': True}]})
    assert seen == [('deploy.release', {'repo': 'clacoto', 'action': 'release', 'package': 'core',
                                        'version_from': '1.2', 'version_to': '1.2',
                                        'result': 'tagged'})]


def _counters_repo(tmp_path) -> Path:
    """A synthetic repo carrying the two shared-counter files at level 5, names two, version 8."""
    repo = _repo(tmp_path)
    (repo / 'src' / 'clacoto' / 'clacoto').mkdir(parents=True)
    (repo / 'src' / 'clacoto' / 'tool_').mkdir(parents=True)
    _commit(repo, 'src/clacoto/clacoto/clacoto_api.py',
            '"""Api."""\nCLACOTO_API_LEVEL = 5\n\n'
            'CLACOTO_API_NAMES = (\n    \'a:one\',\n    \'a:two\',\n)\n', 'api file')
    _commit(repo, 'src/clacoto/tool_/tool_stats.py',
            '"""Stats."""\nTOOL_STATS_MODEL_VERSION = 8  # 8: a note\n', 'stats file')
    return repo


def _counters_branch(repo, name, level, names, version=None) -> None:
    """One branch commit rewriting the counter files, then back to the default."""
    _git(repo, 'checkout', '-qb', name)
    body = ''.join(f'    {one!r},\n' for one in names)
    (repo / 'src/clacoto/clacoto/clacoto_api.py').write_text(
        f'"""Api."""\nCLACOTO_API_LEVEL = {level}\n\nCLACOTO_API_NAMES = (\n{body})\n',
        encoding='utf-8')
    if version is not None:
        (repo / 'src/clacoto/tool_/tool_stats.py').write_text(
            f'"""Stats."""\nTOOL_STATS_MODEL_VERSION = {version}  # {version}: a note\n',
            encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', f'{name} api')
    _git(repo, 'checkout', '-q', 'master')


# ————— helpers —————

_IDENTITY = {'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
             'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com'}


@pytest.fixture(autouse=True)
def _git_identity(monkeypatch):
    """Every commit and cherry-pick of a test carries the test identity from the environment."""
    for key, value in _IDENTITY.items():
        monkeypatch.setenv(key, value)


def _old_plugin_copies(home: Path, count: int) -> list:
    """`count` stale plugin-cache version directories under `home`, each touched 50 h ago."""
    now = time.time()
    copies = []
    for index in range(count):
        one = home / 'plugins' / 'cache' / 'acme' / 'widget' / f'old{index}'
        one.mkdir(parents=True)
        (one / 'plugin.json').write_text('{}', encoding='utf-8')
        stamp = now - 50 * 3600
        os.utime(one / 'plugin.json', (stamp, stamp))
        os.utime(one, (stamp, stamp))
        copies.append(one)
    return copies


_FAKE_CORE = {
    'hooks/clacoto/__init__.py': (
        "import sys as _sys\n"
        "from pathlib import Path as _Path\n"
        "_root = _Path(__file__).resolve().parents[2]\n"
        "_src = _root / 'src' / 'clacoto'\n"
        "if _src.is_dir() and str(_src) not in __path__:\n"
        "    __path__.append(str(_src))\n"
        "for _entry in _sys.path:\n"
        "    _candidate = _Path(_entry) / 'clacoto'\n"
        "    if _candidate.resolve() == _Path(__file__).resolve().parent:\n"
        "        continue\n"
        "    if (_candidate / 'clacoto' / 'code_').is_dir() and str(_candidate) not in __path__:\n"
        "        __path__.append(str(_candidate))\n"),
    'hooks/clacoto/deploy_/__init__.py': '',
    'hooks/clacoto/deploy_/deploy_precheck.py': (
        "def deploy_precheck(root='.', only=(), skip=(), whole=False, base=None):\n"
        "    return []\n"),
    'hooks/clacoto/deploy_/deploy_lint.py': (
        "def main():\n    return 0\n\n\n"
        "if __name__ == '__main__':\n    raise SystemExit(0)\n"),
    'hooks/clacoto/deploy_/deploy_smoke.py': (
        "def deploy_smoke(root='.'):\n"
        "    return []\n"),
    'clacoto-tools/clacoto_tools/__init__.py': (
        "import sys as _sys\n"
        "from pathlib import Path as _Path\n"
        "_here = _Path(__file__).resolve().parent\n"
        "for _entry in _sys.path:\n"
        "    _candidate = _Path(_entry) / 'clacoto_tools'\n"
        "    if _candidate.resolve() == _here:\n"
        "        continue\n"
        "    if (_candidate / 'file_').is_dir() and str(_candidate) not in __path__:\n"
        "        __path__.append(str(_candidate))\n"),
    'file.txt': 'base\n',
    'pyproject.toml': '[project]\nname = "demo"\n',
    'tests/test_base.py': 'def test_base():\n    assert True\n',
    't_one_test.py': 'def test_one():\n    assert True\n',
    't_two_test.py': 'def test_two():\n    assert True\n',
    'a_test.py': 'def test_a():\n    assert True\n',
    'dir/b_test.py': 'def test_b():\n    assert True\n',
}


def _fake_core(repo: Path) -> None:
    """The smallest core checkout the launcher can run its checks in."""
    for name, text in _FAKE_CORE.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')


def _repo(tmp_path, name='demo') -> Path:
    """A synthetic repo on `master` with one base commit and a runnable fake core."""
    repo = tmp_path / name
    repo.mkdir(parents=True)
    _git(repo, 'init', '-q', '-b', 'master')
    _fake_core(repo)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    return repo


def _foreign_base(tmp_path, marker='one') -> Path:
    """A separate repo on master whose src/clacoto package exposes a marker."""
    repo = tmp_path / 'otherbase'
    repo.mkdir(parents=True)
    _git(repo, 'init', '-q', '-b', 'master')
    (repo / 'src' / 'clacoto').mkdir(parents=True)
    _commit(repo, 'src/clacoto/__init__.py', f"MARK = {marker!r}\n", 'base marker')
    tools = repo / 'clacoto-tools' / 'clacoto_tools' / 'tests_'
    tools.mkdir(parents=True)
    (tools / '__init__.py').write_text('', encoding='utf-8')
    (tools / 'tests_isolation.py').write_text('', encoding='utf-8')
    (repo / 'clacoto-tools' / 'clacoto_tools' / '__init__.py').write_text('', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'tools stub')
    return repo


def _extension_with_base(tmp_path, base, name='ext-demo', declare=True, profile_extra=None) -> Path:
    """A fake extension on master with a probe importing the base and a `feature` branch."""
    repo = _repo(tmp_path, name=name)
    (repo / 'hooks' / 'clacoto' / '__init__.py').write_text(
        "import importlib.util\nfrom pathlib import Path\n\n"
        "_here = Path(__file__).resolve().parent\n"
        "for _entry in __import__('sys').path:\n"
        "    _dir = Path(_entry) / 'clacoto'\n"
        "    if _dir.resolve() == _here or not (_dir / '__init__.py').is_file():\n"
        "        continue\n"
        "    _spec = importlib.util.spec_from_file_location('_clacoto_base', _dir / '__init__.py')\n"
        "    _mod = importlib.util.module_from_spec(_spec)\n"
        "    _spec.loader.exec_module(_mod)\n"
        "    if hasattr(_mod, 'MARK'):\n"
        "        MARK = _mod.MARK\n"
        "    if str(_dir) not in __path__:\n"
        "        __path__.append(str(_dir))\n"
        "    break\n", encoding='utf-8')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "ext-demo"\ndependencies = ["clacoto>=0.1.0"]\n', encoding='utf-8')
    (repo / 'probe.py').write_text(
        'import sys\nfrom pathlib import Path\nimport clacoto\n'
        'Path(sys.argv[1]).write_text(clacoto.MARK)\n', encoding='utf-8')
    seen = tmp_path / f'{name}-seen.txt'
    tests = repo / 'tests'
    tests.mkdir(exist_ok=True)
    (tests / 'test_probe.py').write_text(
        'import subprocess\nimport sys\nfrom pathlib import Path\n\n\n'
        'def test_probe():\n'
        '    probe = Path(__file__).resolve().parents[1] / "probe.py"\n'
        f'    subprocess.run([sys.executable, str(probe), {str(seen)!r}], check=True)\n',
        encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'probe and dependency')
    extra = {'base_repo': str(base), 'test': f'{{python}} probe.py {seen}'}
    if declare:
        extra['depends_on_base'] = True
    extra.update(profile_extra or {})
    _profile(repo, **extra)
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'note.txt', 'feature change\n', 'feature change')
    _git(repo, 'checkout', '-q', 'master')
    return repo


def _dependent_extension(tmp_path, test_body, extra='', name='ext') -> Path:
    """A minimal extension repo declaring its test files in [tool.clacoto.tests]."""
    repo = tmp_path / name
    repo.mkdir(parents=True)
    _git(repo, 'init', '-q', '-b', 'master')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "ext-demo"\n\n[tool.clacoto.tests]\nfiles = ["tests/test_dep.py"]\n',
        encoding='utf-8')
    tests = repo / 'tests'
    tests.mkdir()
    text = test_body if not extra else test_body + '\n\n' + extra
    (tests / 'test_dep.py').write_text(text, encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'extension tests')
    return repo


def _base_repo(tmp_path) -> Path:
    """A synthetic repo shaped like the clacoto base: it carries the core folder src/clacoto/clacoto."""
    repo = _repo(tmp_path)
    (repo / 'src' / 'clacoto' / 'clacoto').mkdir(parents=True)
    _commit(repo, 'src/clacoto/clacoto/core.txt', 'core\n', 'core')
    return repo


def _commit(repo, file, text, message) -> None:
    """Write one file and commit it under the test identity."""
    (repo / file).write_text(text, encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


def _version_declarations(repo):
    """Commit pyproject + plugin.json declaring version 0.1.0 into the default branch."""
    (repo / 'pyproject.toml').write_text('[project]\nname = "demo"\nversion = "0.1.0"\n',
                                         encoding='utf-8')
    manifest = repo / '.claude-plugin' / 'plugin.json'
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({'name': 'demo', 'version': '0.1.0'}, indent=2) + '\n',
                        encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'version declarations')


def _docs_repo(tmp_path) -> Path:
    """A synthetic repo with a fake src/clacoto tree and the real rendered docs blocks.

    No `__init__.py` under the fake package: it is a namespace portion, so the generator
    subprocess still imports the real layer from the fallback path.
    """
    repo = _repo(tmp_path)
    mod = repo / 'src' / 'clacoto' / 'demo' / 'mod.py'
    mod.parent.mkdir(parents=True)
    mod.write_text('"""A demo module."""\n', encoding='utf-8')
    manifest = repo / DOCS_ABOUT_TOOLS_MANIFEST
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({
        'distribution': 'clacoto-tools', 'version': '1.0.0', 'revision': 'test',
        'namespaces': ['demo_'],
    }), encoding='utf-8')
    docs_blocks_regenerate(repo)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'the rendered docs')
    return repo


def _rendered_commit(repo, file, text, message) -> None:
    """Write one code file, regenerate the docs blocks from the new tree, commit it all."""
    (repo / file).write_text(text, encoding='utf-8')
    docs_blocks_regenerate(repo)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


def _profile(repo, **overrides) -> None:
    """Write the check profile and commit it: an untracked file would make the checkout dirty."""
    commands = {'precheck': 'true', 'lint': 'true', 'test': 'true', 'smoke': 'true'}
    commands.update(overrides)
    (repo / '.clacoto').mkdir(exist_ok=True)
    (repo / di.DEPLOY_INTEGRATE_PROFILE).write_text(json.dumps(commands), encoding='utf-8')
    _git(repo, 'add', di.DEPLOY_INTEGRATE_PROFILE)
    marker = repo / 'tests' / 'test_profile_check.py'
    command = commands.get('test')
    if command and command != 'true':
        marker.parent.mkdir(exist_ok=True)
        base = repo.parent / 'base' / f'{repo.name}-integrate'
        filled = str(command).replace('{python}', sys.executable)
        filled = filled.replace('{repo}', str(repo)).replace('{worktree}', str(base))
        filled = filled.replace('{base}', str(base)).replace('{memory_max}', '3072M')
        marker.write_text(
            'import subprocess\n'
            'from pathlib import Path\n\n\n'
            f'COMMAND = {filled!r}\n\n\n'
            'def test_profile_check():\n'
            '    done = subprocess.run(COMMAND, shell=True, cwd=Path(__file__).resolve().parents[1])\n'
            '    assert done.returncode == 0\n', encoding='utf-8')
        _git(repo, 'add', marker.relative_to(repo).as_posix())
    elif marker.exists():
        _git(repo, 'rm', '-q', marker.relative_to(repo).as_posix())
    staged = subprocess.run(['git', '-C', str(repo), 'diff', '--cached', '--quiet'],
                            capture_output=True, timeout=60)
    if staged.returncode != 0:
        _git(repo, 'commit', '-qm', 'check profile')


def _run(repo, refs, tmp_path, fast=False, **kwargs) -> dict:
    """The loop with the worktree base under the test's own tmp directory; the full suite by
    default — the loop mechanics do not depend on the selection, and a hermetic run without
    the selector subprocess is the honest place to judge them. The fast lane has its own
    tests; the ones that need it pass `fast=True`."""
    return deploy_integrate(repo, refs, worktree_root=str(tmp_path / 'base'), fast=fast, **kwargs)


def _git(repo, *args) -> str:
    """A git call that must succeed; the test identity rides in the environment."""
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                          env={**os.environ, **_IDENTITY}, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()



def _member_wt(tmp_path):
    """A worktree of the monorepo: the workspace member stands in it."""
    (tmp_path / 'clacoto-tools' / 'clacoto_tools').mkdir(parents=True)
    return tmp_path
