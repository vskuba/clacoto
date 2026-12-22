"""`project_submodule_test`: the command belongs to the project, not to the checkout it was called from.

The scene is a bare origin and two checkouts of one repository, as in life: a standalone one
(where the line is edited) and the submodule `<project>/clacoto` (where the pointer is). There is
no network: we do not call fetch, the branches arrive with the clone. Exactly what broke on
05.12.2026 is checked: a PYTHONPATH at the standalone checkout must not pull `state` or `bump`
into it (`docs/tool/project_submodule.md`, §3).
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto.project.project_submodule as psm


def test_state_targets_project_from_cwd_not_module_checkout(tmp_path, monkeypatch):
    """PYTHONPATH at the standalone checkout, cwd the project: state answers about the project."""
    _, standalone, project, c1, c2 = _scene(tmp_path)
    monkeypatch.chdir(project)                    # the module meanwhile lives in the host standalone checkout
    s = psm.project_submodule_state(fetch=False)
    assert s['project'] == str(project) and s['layer'] == str(project / 'clacoto')
    assert s['gitlink'] == c1 and s['checkout'] == c1 and s['synced']
    assert s['pushed'] and s['remote'] == 'origin/master' and s['behind'] == 1


def test_bump_moves_project_submodule_not_standalone_checkout(tmp_path, monkeypatch):
    """The same case but a bump: the project submodule moves, standalone is untouched."""
    _, standalone, project, c1, c2 = _scene(tmp_path)
    monkeypatch.chdir(project)
    r = psm.project_submodule_bump(line='origin/master')
    assert r['sha'] == c2 and not r['merged']
    assert r['project'] == str(project) and r['layer'] == str(project / 'clacoto')
    assert 'a.txt' in ' '.join(r['files'])
    assert _sha(project / 'clacoto') == c2
    # the standalone checkout is neither moved nor detached — that exact guarantee:
    assert _sha(standalone) == c2
    assert _git(standalone, 'symbolic-ref', 'HEAD').strip() == 'refs/heads/master'


def test_standalone_checkout_without_project_refused(tmp_path, monkeypatch):
    """Neither cwd nor the module points at a project — a refusal in words, the checkout intact."""
    outside = tmp_path / 'outside'
    outside.mkdir()
    monkeypatch.chdir(outside)
    here = Path(psm.__file__).resolve().parents[3]     # the standalone checkout of the layer
    head = _head_ref(here)                             # both on a branch and on a detached HEAD
    for call in (lambda: psm.project_submodule_state(fetch=False),
                 lambda: psm.project_submodule_bump()):
        try:
            call()
            assert False, 'it does not pass silently'
        except ValueError as err:
            assert str(here) in str(err) and '--project' in str(err)
            assert 'standalone' in str(err)
    assert _head_ref(here) == head  # neither bump nor state touched it


def test_standalone_detached_head_is_still_refused(tmp_path, monkeypatch):
    """A standalone checkout on a detached HEAD: the project search does not ask for a branch — the same refusal."""
    _, standalone, _, _, c2 = _scene(tmp_path, standalone_detached=True)
    outside = tmp_path / 'outside'
    outside.mkdir()
    monkeypatch.chdir(outside)
    monkeypatch.setattr(psm, '__file__',
                        str(standalone / 'project_' / 'project_submodule.py'))
    for call in (lambda: psm.project_submodule_state(fetch=False),
                 lambda: psm.project_submodule_bump()):
        try:
            call()
            assert False, 'it does not pass silently'
        except ValueError as err:
            assert str(standalone) in str(err) and '--project' in str(err)
    assert _sha(standalone) == c2          # the refusal did not move the checkout
    assert _head_ref(standalone) == ''     # nor did it "fix" it with a branch


def test_bump_refuses_to_detach_checkout_on_branch(tmp_path, monkeypatch):
    """A checkout on a branch — a bump refuses before any movement; state reads it fine."""
    _, _, project, _, c2 = _scene(tmp_path, submodule_on_branch=True)
    monkeypatch.chdir(project)
    sub = project / 'clacoto'
    try:
        psm.project_submodule_bump(line='origin/master')
        assert False, 'the checkout did not step off its branch'
    except ValueError as err:
        assert str(sub) in str(err) and 'master' in str(err)
    assert _sha(sub) == c2
    assert _git(sub, 'symbolic-ref', 'HEAD').strip() == 'refs/heads/master'
    s = psm.project_submodule_state(fetch=False)   # reading is fine even from a branch
    assert s['gitlink'] == c2 and s['checkout'] == c2


def test_module_inside_submodule_finds_its_project(tmp_path, monkeypatch):
    """cwd outside the repositories, the module lies in a submodule checkout — the project is taken above it."""
    _, _, project, c1, _ = _scene(tmp_path)
    outside = tmp_path / 'outside'
    outside.mkdir()
    monkeypatch.chdir(outside)
    monkeypatch.setattr(psm, '__file__',
                        str(project / 'clacoto' / 'project_' / 'project_submodule.py'))
    s = psm.project_submodule_state(fetch=False)
    assert s['project'] == str(project) and s['gitlink'] == c1
    assert s['layer'] == str(project / 'clacoto')


def test_cli_project_flag_and_printed_target(tmp_path):
    """CLI: --project works from a directory outside projects; without it the project comes from cwd;
    a standalone checkout with no project in sight — an explicit refusal. The scene has its own
    module checkout: the contract does not depend on where the tests run (in the host submodule
    checkout a PYTHONPATH at the live layer would pull the CLI into the host project instead of the scene)."""
    _, standalone, project, c1, _ = _scene(tmp_path)
    repo = Path(psm.__file__).resolve().parents[3]
    # the scene standalone is a src-layout checkout: the package under src/clacoto plus the
    # path bootstrap, so `PYTHONPATH=<standalone>` lays the floors out exactly as in life.
    shutil.copytree(repo / 'src' / 'clacoto' / 'project',
                    standalone / 'src' / 'clacoto' / 'project')
    # project.py re-exports the resolver from config_ — a universal package now installed
    # from clacoto-tools; the scene copies it from the running interpreter's tools package.
    spec = importlib.util.find_spec('clacoto_tools.config_')
    if not spec or not spec.submodule_search_locations:
        pytest.skip('clacoto-tools is not installed in this interpreter')
    shutil.copytree(Path(next(iter(spec.submodule_search_locations))),
                    standalone / 'src' / 'clacoto' / 'config_')
    path_spec = importlib.util.find_spec('clacoto_path')
    if not path_spec or not path_spec.origin:
        pytest.skip('clacoto-tools is not installed in this interpreter')
    shutil.copy(path_spec.origin, standalone / 'clacoto_tools.path.py')
    shutil.copy(repo / 'sitecustomize.py', standalone / 'sitecustomize.py')
    outside = tmp_path / 'outside'
    outside.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env['PYTHONPATH'] = str(standalone)
    base = [sys.executable, '-m', 'clacoto.project.project_submodule', 'state', '--no-fetch']

    done = subprocess.run([*base, '--project', str(project)], cwd=str(outside),
                          env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out['project'] == str(project) and out['layer'] == str(project / 'clacoto')
    assert out['gitlink'] == c1

    done = subprocess.run(base, cwd=str(project), env=env, capture_output=True,
                          text=True)               # without --project: the project from cwd
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out['project'] == str(project) and out['gitlink'] == c1

    done = subprocess.run(base, cwd=str(outside), env=env, capture_output=True,
                          text=True)               # a standalone checkout, no project in sight — a refusal
    assert done.returncode != 0 and '--project' in done.stderr


def _git(cwd, *args):
    return subprocess.run(
        ['git', '-C', str(cwd), '-c', 'user.name=t', '-c', 'user.email=t@t',
         '-c', 'commit.gpgsign=false', *args],
        check=True, capture_output=True, text=True).stdout


def _sha(repo):
    return _git(repo, 'rev-parse', 'HEAD').strip()


def _head_ref(repo):
    """The HEAD ref of a checkout: on a detached HEAD `symbolic-ref` does not fail — it answers an empty string."""
    done = subprocess.run(['git', '-C', str(repo), 'symbolic-ref', 'HEAD'],
                          capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ''


def _write(way, text):
    way.parent.mkdir(parents=True, exist_ok=True)
    way.write_text(text, encoding='utf-8')


def _scene(tmp_path, submodule_on_branch=False, standalone_detached=False):
    """origin/master = c2; the project pointer = c1; standalone — on c2 and on the branch master.

    The submodule checkout is detached on c1 by default — the state `git submodule update` puts
    it in. With `submodule_on_branch=True` the checkout stays on the branch master — as if someone
    had entered the submodule by hand. With `standalone_detached=True` the standalone checkout is
    detached on c2 — as after `git checkout <sha>`. Returns (origin, standalone, project, c1, c2).
    """
    origin = tmp_path / 'origin.git'
    _git(tmp_path, 'init', '-q', '--bare', str(origin))
    seed = tmp_path / 'seed'
    _write(seed / 'a.txt', 'c1\n')
    _git(seed, 'init', '-q', '-b', 'master')
    _git(seed, 'add', '-A')
    _git(seed, 'commit', '-q', '-m', 'c1')
    c1 = _sha(seed)
    _git(seed, 'push', '-q', str(origin), 'master')
    _write(seed / 'a.txt', 'c1\nc2\n')
    _git(seed, 'add', '-A')
    _git(seed, 'commit', '-q', '-m', 'c2')
    c2 = _sha(seed)
    _git(seed, 'push', '-q', str(origin), 'master')

    standalone = tmp_path / 'standalone'
    _git(tmp_path, 'clone', '-q', str(origin), str(standalone))
    if standalone_detached:
        _git(standalone, 'checkout', '-q', '--detach', c2)

    project = tmp_path / 'project'
    _write(project / 'main.py', '# project\n')
    _git(project, 'init', '-q', '-b', 'master')
    sub = project / 'clacoto'
    _git(project, 'clone', '-q', str(origin), str(sub))       # a clone inside is a gitlink
    if not submodule_on_branch:
        _git(sub, 'checkout', '-q', '--detach', c1)
    _write(project / '.gitmodules',
           f'[submodule "clacoto"]\n\tpath = Clacoto\n\turl = {origin}\n')
    _git(project, 'add', '-A')
    _git(project, 'commit', '-q', '-m', 'pointer')
    return origin, standalone, project, c1, c2
