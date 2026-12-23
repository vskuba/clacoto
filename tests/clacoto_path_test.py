"""`clacoto_path_test`: base startup floors, the tools path helper and the one-release aliases.

Search: base startup floors, sitecustomize layers, conftest path, tools path helper,
compatibility alias finder, old moved import warning.

The core is a regular `src/clacoto` package; the universal tools are the separate installed
`clacoto_tools` package. The base adds its own `src`, `hooks`, `scripts` floors explicitly,
while `clacoto_tools.path` expands a root (never the package floors). Old `clacoto.<moved>`
imports keep working through the core meta-path alias with a deprecation warning.
"""
import importlib
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('PYTHONPATH', 'CLACOTO_', 'PROJECT_AI_'))}
    env.update(extra)
    return env


def test_base_startup_adds_src_hooks_scripts_not_the_package_dir(tmp_path):
    """`PYTHONPATH=base` loads sitecustomize: the explicit floors import, no package dir enters."""
    env = _clean_env(PYTHONPATH=str(REPO), CLACOTO_PATH_ROOT=str(REPO))
    probe = (
        'import json, os, sys\n'
        'from pathlib import Path\n'
        'import clacoto\n'
        'import clacoto_tools.path\n'
        'import claude_hook\n'
        'import claude_plugin\n'
        'base = Path(os.environ["CLACOTO_PATH_ROOT"])\n'
        'print(json.dumps({"core": clacoto.__file__, "hook": claude_hook.__file__, '
        '"plugin": claude_plugin.__file__, "root_ok": os.path.realpath(os.environ["CLACOTO_PATH_ROOT"]) == os.path.realpath(str(base)), '
        '"src": str(base / "src") in sys.path, "hooks": str(base / "hooks") in sys.path, '
        '"scripts": str(base / "scripts") in sys.path, '
        '"package_dir": str(base / "src" / "clacoto") in sys.path}))\n'
    )
    done = subprocess.run([sys.executable, '-c', probe], cwd=str(tmp_path), env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    import json
    got = json.loads(done.stdout)
    assert Path(got['core']).is_relative_to(REPO / 'src' / 'clacoto')
    assert got['src'] and got['hooks'] and got['scripts']
    assert not got['package_dir']


def test_tools_path_expand_only_adds_the_root(tmp_path, monkeypatch):
    """`clacoto_path_expand` adds the layer root and not the `src`/`hooks`/`scripts` floors."""
    import clacoto_tools.path as tools_path
    root = tmp_path / 'layer'
    (root / 'src' / 'pkg').mkdir(parents=True)
    (root / 'hooks' / 'hookpkg').mkdir(parents=True)
    (root / 'src' / 'pkg' / '__init__.py').write_text('MARK = 1\n', encoding='utf-8')
    (root / 'hooks' / 'hookpkg' / '__init__.py').write_text('MARK = 2\n', encoding='utf-8')
    before = list(sys.path)
    try:
        added = tools_path.clacoto_path_expand(str(root))
        assert str(root) in sys.path
        assert str(root / 'src') not in sys.path
        assert str(root / 'hooks') not in sys.path
        assert str(root) in added
    finally:
        sys.path[:] = before


def test_old_moved_import_warns_and_resolves_to_tools():
    """One minor release keeps the old `clacoto.<moved>` address, with the new name in the warning."""
    probe = (
        'import json, warnings\n'
        'with warnings.catch_warnings(record=True) as caught:\n'
        '    warnings.simplefilter("always")\n'
        '    import clacoto.mysql_.mysql_query as old\n'
        'print(json.dumps({"file": old.__file__, "warnings": [str(one.message) for one in caught]}))\n'
    )
    done = subprocess.run([sys.executable, '-c', probe], cwd=str(REPO),
                          env=_clean_env(PYTHONPATH=str(REPO), CLACOTO_PATH_ROOT=str(REPO)),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    import json
    got = json.loads(done.stdout)
    assert got['file'].endswith('mysql_query.py')
    assert any('clacoto_tools.mysql_.mysql_query' in one for one in got['warnings']), got


def test_old_top_level_path_import_warns():
    """The old top-level `clacoto_path` name is a deprecated alias of `clacoto_tools.path`."""
    probe = (
        'import json, warnings\n'
        'with warnings.catch_warnings(record=True) as caught:\n'
        '    warnings.simplefilter("always")\n'
        '    import clacoto_path as old\n'
        'import clacoto_tools.path as new\n'
        'print(json.dumps({"same": old is new, "warnings": [str(one.message) for one in caught]}))\n'
    )
    done = subprocess.run([sys.executable, '-c', probe], cwd=str(REPO),
                          env=_clean_env(PYTHONPATH=str(REPO), CLACOTO_PATH_ROOT=str(REPO)),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    import json
    got = json.loads(done.stdout)
    assert got['same'] is True
    assert any('clacoto_tools.path' in one for one in got['warnings']), got


def _has_python_files(folder: Path) -> bool:
    """Whether a folder holds a real package: a `.py` file directly inside it.

    Search: package folder with python files, pycache only folder is not a package.

    A leftover folder holding only `__pycache__` (a stale import of a moved package)
    is no module: the bytecode lives one floor down and the package itself is gone.
    """
    return folder.is_dir() and any(one.is_file() and one.suffix == '.py'
                                   for one in folder.glob('*.py'))


def test_core_package_has_no_universal_modules():
    """The base checkout does not ship the moved universal packages under its own package."""
    assert not _has_python_files(REPO / 'src' / 'clacoto' / 'mysql_')
    assert not _has_python_files(REPO / 'src' / 'clacoto' / 'config_')
    assert (REPO / 'src' / 'clacoto' / '__init__.py').is_file()
