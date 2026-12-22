"""`clacoto_tools_member_test`: the monorepo's tools member builds and installs on its own.

Search: tools member wheel build, clacoto-tools installs without core, collections entry point.

The member `clacoto-tools/` is its own distribution: its wheel must build straight from the
member directory, import into a bare venv where the core is nowhere on the path (the member
never imports core — the arrow points the other way), and register the `clacoto.collections`
entry point the core's search reads. Hermetic and offline like `clacoto_pack_test`: a copy of
the member builds in a venv with the build tooling, the wheel lands in a plain venv without
system site-packages. The whole file is end-to-end by nature, so it carries the `e2e` mark.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

# The member under test: this repository's `clacoto-tools/`, one floor under the tests.
MEMBER_REPO = Path(__file__).resolve().parents[1] / 'clacoto-tools'
MEMBER_IGNORE = shutil.ignore_patterns(
    '.git', '.venv', 'venv', '__pycache__', '*.pyc', 'node_modules', 'build', 'dist',
    '*.egg-info', '.pytest_cache', '.idea', '.vscode', '.*-shell')

# The import check inside the bare venv: the tools package is there, the core is nowhere,
# and the search entry point is discoverable from the installed metadata alone.
MEMBER_IMPORT_CHECK = '''
import importlib.util, importlib.metadata as md
import clacoto_tools
import clacoto_tools.path
assert importlib.util.find_spec('clacoto') is None, 'core must not be installed here'
found = [one.value for one in md.entry_points(group='clacoto.collections')]
assert any(one.startswith('clacoto_tools') for one in found), found
print('member-alone-ok')
'''


def test_member_wheel_builds_and_imports_without_core(tmp_path):
    """`clacoto-tools` wheel from the member directory; imports and registers in a core-free venv."""
    if not (MEMBER_REPO / 'pyproject.toml').is_file():
        pytest.skip('not a monorepo checkout: no tools member')
    src = tmp_path / 'member'
    shutil.copytree(MEMBER_REPO, src, ignore=MEMBER_IGNORE)
    buildvenv = tmp_path / 'buildvenv'
    _run([sys.executable, '-m', 'venv', '--system-site-packages', str(buildvenv)], cwd=tmp_path)
    buildpy = buildvenv / 'bin' / 'python'
    done = subprocess.run([str(buildpy), '-c', 'import setuptools'], capture_output=True)
    if done.returncode != 0:
        pytest.skip('build tooling (setuptools) not reachable')
    dist = tmp_path / 'dist'
    _run([str(buildpy), '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '--no-index',
          str(src), '-w', str(dist)], cwd=tmp_path)
    wheel = next(iter(dist.glob('clacoto_tools-*.whl')), None)
    assert wheel is not None, 'the member wheel was not built'
    # The bare install venv: NO `--system-site-packages` — the core of this interpreter must
    # stay invisible, which is exactly the claim: the tools wheel imports alone.
    venv = tmp_path / 'venv'
    _run([sys.executable, '-m', 'venv', str(venv)], cwd=tmp_path)
    python = venv / 'bin' / 'python'
    _run([str(python), '-m', 'pip', 'install', '--no-deps', '--no-index', str(wheel)],
         cwd=tmp_path)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('PYTHONPATH', 'CLACOTO_'))}
    done = subprocess.run([str(python), '-c', MEMBER_IMPORT_CHECK], cwd=str(tmp_path),
                          env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr
    assert 'member-alone-ok' in done.stdout
    import zipfile
    with zipfile.ZipFile(wheel) as zf:
        names = set(zf.namelist())
    assert 'clacoto_tools/docs/readme.md' in names
    docs = [n for n in names if n.startswith('clacoto_tools/docs/')]
    for one in docs:
        parts = one.split('/')
        assert len(parts) in (3, 4), one
        if len(parts) == 3:
            assert parts[2] == 'readme.md', one
        else:
            assert parts[2] in ('guide', 'rule', 'tool', 'reference'), one


def _run(cmd, cwd):
    """A child command that must succeed; its output rides into the assertion failure."""
    done = subprocess.run([str(one) for one in cmd], cwd=str(cwd), capture_output=True,
                          text=True, timeout=900)
    assert done.returncode == 0, f'{cmd} failed:\n{done.stdout}\n{done.stderr}'
    return done
