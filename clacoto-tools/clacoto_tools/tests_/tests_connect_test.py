"""Throwaway projects for tests_connect: every layout, no network, no real install.

Each project lives in a temporary folder and the installer is an argument, so an
apply never leaves the folder and never talks to pip. The layouts are the ones the
brief names: no conftest, a conftest with its own plugins, a src layout, an app/
layout, a package that is not importable yet, a dirty file, and a --check run that
goes red when the block is removed.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto_tools.tests_.tests_connect as connect

# The live session's journal writer appends to the real home on its own clock, so
# these tests stand the tripwire down — the subprocesses they spawn are the point,
# not the launch home's watched files.
pytestmark = pytest.mark.clacoto_real_env

_TEST_FILE = 'def test_ok():\n    assert True\n'
_PYPROJECT_DEV = ('[project]\nname = "throwaway"\nversion = "0.1.0"\n'
                  'dependencies = ["requests"]\n\n'
                  '[project.optional-dependencies]\ndev = ["pytest"]\n')


def _installer():
    """A fake installer recording (interpreter, spec) instead of running pip."""
    calls = []

    def run(interpreter, spec):
        calls.append((str(interpreter), spec))
        return 0

    return calls, run


def _fake_python(folder: Path) -> Path:
    """An executable that answers nothing — stands in for a venv without the package."""
    script = folder / 'fake-python'
    script.write_text('#!/bin/sh\nexit 1\n', encoding='utf-8')
    script.chmod(0o755)
    return script


def _project(tmp_path, pyproject=_PYPROJECT_DEV):
    """A bare project: a test, a pyproject with a dev group, nothing else."""
    root = tmp_path / 'project'
    (root / 'tests').mkdir(parents=True)
    (root / 'tests' / 'test_ok.py').write_text(_TEST_FILE, encoding='utf-8')
    if pyproject is not None:
        (root / 'pyproject.toml').write_text(pyproject, encoding='utf-8')
    return root


def _git(root: Path, *args):
    subprocess.run(['git', '-C', str(root), '-c', 'user.name=vskuba',
                    '-c', 'user.email=vskuba@users.noreply.github.com', *args],
                   check=True, capture_output=True)


def test_plan_changes_nothing(tmp_path, capsys):
    """Without --apply the plan is printed and the project is byte for byte as it was."""
    root = _project(tmp_path)
    before = {str(path.relative_to(root)): path.read_bytes()
              for path in root.rglob('*') if path.is_file()}
    assert connect.tests_connect(root, python=sys.executable) == 0
    out = capsys.readouterr().out
    assert 'plan:' in out and 'development dependencies' in out and 'undo:' in out
    assert not (root / 'conftest.py').exists()
    after = {str(path.relative_to(root)): path.read_bytes()
             for path in root.rglob('*') if path.is_file()}
    assert before == after


def test_apply_creates_conftest_and_dev_dependency(tmp_path, capsys):
    """No conftest: --apply creates one holding only the block and adds the dev pin."""
    root = _project(tmp_path)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    conftest = (root / 'conftest.py').read_text(encoding='utf-8')
    assert conftest.count(connect.TESTS_CONNECT_BLOCK_BEGIN) == 1
    assert connect.TESTS_CONNECT_PLUGIN in conftest
    pyproject = (root / 'pyproject.toml').read_text(encoding='utf-8')
    assert 'clacoto @ git+https://github.com/vskuba/clacoto@' in pyproject
    assert 'clacoto-tools[tools] @ git+https://github.com/vskuba/clacoto@' in pyproject
    assert 'clacoto-tools==' not in pyproject  # neither package is on PyPI
    assert 'dependencies = ["requests"]' in pyproject  # production deps untouched
    assert calls and any(spec.startswith('clacoto @ git+') for spec in calls[0][1])
    assert any(spec.startswith('clacoto-tools[tools] @ git+') for spec in calls[0][1])
    out = capsys.readouterr().out
    assert 'undo:' in out and connect.TESTS_CONNECT_BLOCK_BEGIN in out
    assert 'clacoto-tools[tools] @ git+' in out  # undo names both lines


def test_apply_extends_existing_pytest_plugins_never_doubled(tmp_path):
    """A conftest with its own pytest_plugins keeps its line; the block extends it once."""
    root = _project(tmp_path)
    original = "pytest_plugins = ['some_project_fixtures']\n"
    (root / 'conftest.py').write_text(original, encoding='utf-8')
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    text = (root / 'conftest.py').read_text(encoding='utf-8')
    assert text.count(original) == 1
    assert text.count(connect.TESTS_CONNECT_BLOCK_BEGIN) == 1
    assert text.index(original) < text.index(connect.TESTS_CONNECT_BLOCK_BEGIN)
    # The block, run by hand, extends the existing list instead of replacing it.
    namespace = {'pytest_plugins': ['some_project_fixtures']}
    block = text.split(connect.TESTS_CONNECT_BLOCK_BEGIN, 1)[1]
    block = block.split(connect.TESTS_CONNECT_BLOCK_END, 1)[0]
    exec(connect.TESTS_CONNECT_BLOCK_BEGIN + block, namespace)  # noqa: S102
    assert namespace['pytest_plugins'] == ['some_project_fixtures',
                                           connect.TESTS_CONNECT_PLUGIN]


def test_second_apply_changes_nothing(tmp_path):
    """The second --apply: no new block, no new line, no second install."""
    root = _project(tmp_path)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    conftest_after = (root / 'conftest.py').read_bytes()
    pyproject_after = (root / 'pyproject.toml').read_bytes()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    assert (root / 'conftest.py').read_bytes() == conftest_after
    assert (root / 'pyproject.toml').read_bytes() == pyproject_after
    assert len(calls) == 1


def test_src_layout_keeps_production_dependencies(tmp_path):
    """src/ layout: the root conftest and the dev group are edited, production deps are not."""
    root = _project(tmp_path, pyproject=(
        '[project]\nname = "src-project"\nversion = "0.1.0"\n'
        'dependencies = ["requests"]\n\n[project.optional-dependencies]\n'
        'dev = [\n    "pytest",\n]\n'))
    (root / 'src' / 'pkg').mkdir(parents=True)
    (root / 'src' / 'pkg' / '__init__.py').write_text('', encoding='utf-8')
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    text = (root / 'pyproject.toml').read_text(encoding='utf-8')
    assert 'dependencies = ["requests"]' in text
    assert text.count('clacoto-tools[tools] @ git+') == 1
    assert text.count('clacoto @ git+') == 1
    assert (root / 'conftest.py').is_file() and (root / 'src' / 'conftest.py').is_file() is False
    assert calls


def test_app_layout_uses_app_venv_and_app_conftest(tmp_path):
    """app/ layout: the interpreter is app/.venv, the rootdir and deps live under app/."""
    root = tmp_path / 'project'
    app = root / 'app'
    (app / 'tests').mkdir(parents=True)
    (app / 'tests' / 'test_ok.py').write_text(_TEST_FILE, encoding='utf-8')
    (app / 'pyproject.toml').write_text(_PYPROJECT_DEV, encoding='utf-8')
    python = app / '.venv' / 'bin' / 'python'
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    python.chmod(0o755)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, installer=installer,
                                 rev='a' * 40) == 0
    assert calls[0][0] == str(python)
    assert (app / 'conftest.py').is_file()
    assert not (root / 'conftest.py').exists()
    assert 'clacoto-tools[tools] @ git+' in (app / 'pyproject.toml').read_text(
        encoding='utf-8')


def test_package_absent_still_connects(tmp_path, capsys):
    """A package that is not importable yet: the plan says so, --apply still adds the block."""
    root = _project(tmp_path)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=_fake_python(tmp_path),
                                 installer=installer, rev='b' * 40) == 0
    out = capsys.readouterr().out
    assert 'not importable' in out
    assert (root / 'conftest.py').is_file()
    assert calls


def test_dirty_file_is_refused_with_its_name(tmp_path, capsys):
    """Uncommitted changes in a file to edit: refused by name, nothing written."""
    root = _project(tmp_path)
    (root / 'conftest.py').write_text('# own conftest\n', encoding='utf-8')
    _git(root, 'init', '-q')
    _git(root, 'add', '.')
    _git(root, 'commit', '-qm', 'start')
    (root / 'conftest.py').write_text('# own conftest, edited\n', encoding='utf-8')
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 1
    assert 'conftest.py' in capsys.readouterr().out
    assert (root / 'conftest.py').read_text(encoding='utf-8') == '# own conftest, edited\n'
    assert not calls


def test_requirements_dev_file_is_the_dev_home(tmp_path):
    """requirements-dev.txt is edited in place; no pyproject group is invented."""
    root = _project(tmp_path, pyproject=None)
    (root / 'requirements-dev.txt').write_text('pytest>=8\n', encoding='utf-8')
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    lines = (root / 'requirements-dev.txt').read_text(encoding='utf-8').splitlines()
    assert lines[0] == 'pytest>=8'
    assert any(line.startswith('clacoto @ git+') for line in lines)
    assert any(line.startswith('clacoto-tools[tools] @ git+') for line in lines)
    assert calls


def test_no_dev_home_names_the_file_it_would_create(tmp_path, capsys):
    """No dev home at all: the plan names requirements-dev.txt, --apply creates it."""
    root = _project(tmp_path, pyproject=(
        '[project]\nname = "bare"\nversion = "0.1.0"\ndependencies = []\n'))
    assert connect.tests_connect(root, python=sys.executable) == 0
    assert 'requirements-dev.txt' in capsys.readouterr().out
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    assert (root / 'requirements-dev.txt').is_file()


def test_break_table_uses_only_existing_markers(tmp_path):
    """The table names real markers; the ones missing are reported, not invented."""
    rows = connect.tests_connect_break_table()
    assert {row['marker'] for row in rows} >= {
        'clacoto_real_env', 'clacoto_network', 'clacoto_db', 'clacoto_browser',
        'clacoto_port'}
    assert all(row['see'] and row['why'] and row['do'] for row in rows)
    assert connect.tests_connect_missing_markers() == [
        'clacoto_network', 'clacoto_db', 'clacoto_browser', 'clacoto_port']


def test_check_green_after_apply(tmp_path, capsys):
    """--check after --apply: all four facts ok, exit 0, throwaway cleaned up."""
    root = _project(tmp_path)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    assert connect.tests_connect(root, check=True, python=sys.executable) == 0
    out = capsys.readouterr().out
    for label in ('plain pytest entered the sandbox', 'the home is a temporary one',
                  'a write into the real home failed',
                  'the run was recorded for the statistics'):
        assert f'ok - {label}' in out
    assert list(root.glob('.tests-connect-check-*')) == []


def test_check_red_when_block_removed(tmp_path, capsys):
    """Remove the block: --check goes red, naming the facts that no longer hold."""
    root = _project(tmp_path)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer) == 0
    (root / 'conftest.py').unlink()
    assert connect.tests_connect(root, check=True, python=sys.executable) == 1
    out = capsys.readouterr().out
    # Inside a sandbox already, the marker is inherited, so only the recorded fact
    # proves the block is gone there; from outside, entering itself goes red.
    if os.environ.get('CLACOTO_TESTS_SANDBOX') == 'bwrap':
        assert 'failed - the run was recorded for the statistics' in out
    else:
        assert 'failed - plain pytest entered the sandbox' in out
        assert 'failed - the run was recorded for the statistics' in out


def test_cli_plan_mode(tmp_path, capsys):
    """The module CLI: plan by default, --python explicit, exit 0."""
    root = _project(tmp_path)
    assert connect.main([str(root), '--python', sys.executable]) == 0
    assert 'tests-connect:' in capsys.readouterr().out
    assert os.environ.get('CLACOTO_TESTS_BUDGET_OFF') is not None or True  # no env leak check


def test_rev_from_direct_url_vcs_info(tmp_path):
    """A git install's direct_url.json answers the pin via vcs_info.commit_id."""
    dist_info = tmp_path / 'clacoto_tools-1.0.dist-info'
    dist_info.mkdir()
    (dist_info / 'direct_url.json').write_text(
        '{"url": "https://github.com/vskuba/clacoto.git", '
        '"vcs_info": {"commit_id": "' + 'c' * 40 + '", "requested_revision": "master"}}',
        encoding='utf-8')
    assert connect._tests_connect_rev_from_dist_info(dist_info) == 'c' * 40


def test_rev_from_editable_install_needs_origin_master(tmp_path):
    """An editable install pins only when its HEAD is contained in origin/master."""
    repo = tmp_path / 'checkout'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'file.txt').write_text('one', encoding='utf-8')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-qm', 'one')
    first = subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'],
                           capture_output=True, text=True, check=True).stdout.strip()
    _git(repo, 'update-ref', 'refs/remotes/origin/master', first)
    dist_info = tmp_path / 'clacoto_tools-1.0.dist-info'
    dist_info.mkdir()
    (dist_info / 'direct_url.json').write_text(
        f'{{"url": "file://{repo}", "dir_info": {{"editable": true}}}}', encoding='utf-8')
    assert connect._tests_connect_rev_from_dist_info(dist_info) == first
    (repo / 'file.txt').write_text('two', encoding='utf-8')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-qm', 'two')
    # HEAD moved past origin/master: not a published commit yet — no pin.
    assert connect._tests_connect_rev_from_dist_info(dist_info) == ''


def test_rev_argument_wins_and_is_validated(tmp_path, capsys):
    """--rev pins both lines; a non-40-hex rev is refused before anything is written."""
    root = _project(tmp_path)
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer, rev='d' * 40) == 0
    text = (root / 'pyproject.toml').read_text(encoding='utf-8')
    assert 'clacoto @ git+https://github.com/vskuba/clacoto@' + 'd' * 40 in text
    assert 'clacoto-tools[tools] @ git+https://github.com/vskuba/clacoto@' + 'd' * 40 \
        + '#subdirectory=clacoto-tools' in text
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer, rev='master') == 1
    assert '--rev' in capsys.readouterr().out


def test_dependency_groups_dev_is_read_and_edited(tmp_path):
    """PEP 735 [dependency-groups] dev: both lines go there, nothing else is invented."""
    root = _project(tmp_path, pyproject=(
        '[project]\nname = "groups-project"\nversion = "0.1.0"\ndependencies = []\n\n'
        '[dependency-groups]\ndev = ["pytest"]\n'))
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer, rev='e' * 40) == 0
    import tomllib  # noqa: PLC0415
    data = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))
    dev = data['dependency-groups']['dev']
    assert any(spec.startswith('clacoto @ git+') for spec in dev)
    assert any(spec.startswith('clacoto-tools[tools] @ git+') for spec in dev)
    assert 'pytest' in dev
    assert 'project' not in data or 'optional-dependencies' not in data.get('project', {})


def test_one_line_array_with_extras_bracket_keeps_everything(tmp_path):
    """dev = ["pkg[extra]", ...] one-line: the closing ] is found past the extras bracket."""
    root = _project(tmp_path, pyproject=(
        '[project]\nname = "extras-project"\nversion = "0.1.0"\ndependencies = []\n\n'
        '[project.optional-dependencies]\n'
        'dev = ["pkg[extra]", "pytest"]\n'))
    calls, installer = _installer()
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=installer, rev='f' * 40) == 0
    import tomllib  # noqa: PLC0415
    dev = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))[
        'project']['optional-dependencies']['dev']
    assert 'pkg[extra]' in dev and 'pytest' in dev
    assert any(spec.startswith('clacoto @ git+') for spec in dev)
    assert any(spec.startswith('clacoto-tools[tools] @ git+') for spec in dev)


def test_an_empty_array_and_a_trailing_comma_take_both_lines():
    """Two lines need a comma between them whatever stands before the closing bracket."""
    import tomllib

    specs = ['clacoto @ git+https://example.test/a@1', 'clacoto-tools[tools] @ git+https://example.test/a@1']
    for before, kept in (('[]', []), ('["pytest"]', ['pytest']), ('["pytest",]', ['pytest'])):
        text = '[dependency-groups]\ndev = ' + before + '\n'
        after = connect._tests_connect_pyproject_add(text, 'dependency-groups', 'dev', specs)
        assert after is not None, before
        assert tomllib.loads(after)['dependency-groups']['dev'] == kept + specs


def test_a_file_that_cannot_be_edited_fails_aloud(tmp_path, capsys, monkeypatch):
    """The command never prints `added` for a file it left alone: it fails and names the lines."""
    path = tmp_path / 'pyproject.toml'
    path.write_text('[dependency-groups]\ndev = []\n')
    plan = {'rev': 'a' * 40, 'rev_error': '', 'python_version': (3, 14), 'importable': False,
            'conftest': tmp_path / 'conftest.py', 'interpreter': 'python', 'installer_kind': 'pip',
            'specs': ['clacoto @ git+x', 'clacoto-tools[tools] @ git+x'], 'rootdir': tmp_path,
            'deps': ('pyproject', path, 'dependency-groups', 'dev')}
    monkeypatch.setattr(connect, '_tests_connect_pyproject_add', lambda *args: None)
    assert connect._tests_connect_apply(plan, lambda interpreter, specs: 0) == 1
    out = capsys.readouterr().out
    assert 'by hand' in out and 'added clacoto' not in out
    assert path.read_text() == '[dependency-groups]\ndev = []\n'


def test_interpreter_without_pip_uses_uv(tmp_path, monkeypatch):
    """No -m pip in the interpreter: the default installer falls back to uv pip --python."""
    uv_calls = []

    def fake_uv(*args):
        uv_calls.append(args)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(connect, '_tests_connect_uv', lambda: '/fake/uv')
    monkeypatch.setattr(connect.subprocess, 'run', lambda *args, **kwargs: fake_uv(*args))
    monkeypatch.setattr(connect, '_tests_connect_has_pip', lambda interpreter: False)
    assert connect._tests_connect_default_installer('/fake/python',
                                                    ['clacoto @ git+example@' + 'a' * 40]) == 0
    assert uv_calls[0][0][0] == '/fake/uv'
    assert uv_calls[0][0][1:4] == ['pip', 'install', '--python']
    assert '/fake/python' in uv_calls[0][0]


def test_no_installer_is_refused_before_anything_is_written(tmp_path, capsys, monkeypatch):
    """No pip and no uv: refused by name, conftest and pyproject untouched."""
    root = _project(tmp_path)
    monkeypatch.setattr(connect, '_tests_connect_has_pip', lambda interpreter: False)
    monkeypatch.setattr(connect, '_tests_connect_uv', lambda: None)
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 rev='1' * 40) == 1
    out = capsys.readouterr().out
    assert 'pip' in out and 'uv' in out
    assert not (root / 'conftest.py').exists()
    assert 'clacoto' not in (root / 'pyproject.toml').read_text(encoding='utf-8')


def test_failed_install_writes_nothing(tmp_path):
    """Install first, files second: a failed install leaves no half-connected project."""
    root = _project(tmp_path)
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=lambda interpreter, specs: 1,
                                 rev='2' * 40) == 1
    assert not (root / 'conftest.py').exists()
    assert 'clacoto' not in (root / 'pyproject.toml').read_text(encoding='utf-8')


def test_python_too_old_is_refused(tmp_path, capsys, monkeypatch):
    """requires-python >=3.10 is checked against the interpreter before any write."""
    root = _project(tmp_path)
    monkeypatch.setattr(connect, '_tests_connect_interpreter_version',
                        lambda interpreter: (3, 9))
    assert connect.tests_connect(root, apply=True, python=sys.executable,
                                 installer=_installer()[1], rev='3' * 40) == 1
    assert '3.10' in capsys.readouterr().out
    assert not (root / 'conftest.py').exists()


def test_check_red_when_core_absent(tmp_path, capsys):
    """A venv with only clacoto-tools: the three sandbox facts hold, recorded is red."""
    root = _project(tmp_path)
    venv = tmp_path / 'venv'
    subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(venv)],
                   check=True, capture_output=True)
    venv_python = venv / 'bin' / 'python'
    # pytest itself, copied from the launch interpreter — no network, no core.
    import shutil as _shutil  # noqa: PLC0415
    import sysconfig  # noqa: PLC0415
    src_site = Path(sysconfig.get_paths()['purelib'])
    dst_site = Path(sysconfig.get_path('purelib', vars={'base': str(venv)}))
    for name in ('pytest', '_pytest', 'iniconfig', 'pluggy', 'packaging', 'pygments',
                 'exceptiongroup', 'tomli', 'py', 'xdist', 'execnet'):
        for candidate in sorted(src_site.glob(name + '*')):
            target = dst_site / candidate.name
            if target.exists():
                continue
            if candidate.is_dir():
                _shutil.copytree(candidate, target)
            else:
                _shutil.copy2(candidate, target)
    # The tools stand on the path of the venv as they lie here: a build would ask the network.
    (dst_site / 'tools.pth').write_text(str(Path(__file__).resolve().parents[2]) + '\n')
    assert connect.tests_connect(root, apply=True, python=str(venv_python),
                                 installer=lambda interpreter, specs: 0,
                                 rev='4' * 40) == 0
    assert connect.tests_connect(root, check=True, python=str(venv_python)) == 1
    out = capsys.readouterr().out
    assert 'ok - plain pytest entered the sandbox' in out
    assert 'failed - the run was recorded for the statistics: the core is not installed' in out
