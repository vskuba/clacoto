"""The generic dependent-tests discovery: the profile key, the repo-root walk, the plans, failure-soft.

No extension is named: the routes are mocked, the profile files are written in `tmp_path`, and
the discovery's failure-softness (no clacoto_path, a broken registry) is checked directly. The
interpreter resolution — an extension's own `.venv` / its declared pointer, probed to carry the
extension's deps — is tested with throwaway venvs built by the module's own probe.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from clacoto.deploy_ import deploy_dependent as dd


def test_command_reads_the_key(tmp_path):
    """A declared dependent_tests comes back as written — a shell string or an argv list."""
    _profile(tmp_path, {'dependent_tests': 'pytest tests/identity'})
    assert dd.deploy_dependent_command(tmp_path) == 'pytest tests/identity'
    _profile(tmp_path, {'dependent_tests': ['pytest', 'tests/identity']})
    assert dd.deploy_dependent_command(tmp_path) == ['pytest', 'tests/identity']


def test_command_missing_file_is_empty(tmp_path):
    """No profile file — the extension declares nothing."""
    assert dd.deploy_dependent_command(tmp_path) == ''


def test_command_broken_json_is_empty(tmp_path):
    """A broken profile is empty, not a crash."""
    _profile_raw(tmp_path, '{not json')
    assert dd.deploy_dependent_command(tmp_path) == ''


def test_command_non_dict_is_empty(tmp_path):
    """A profile that is not an object declares nothing."""
    _profile_raw(tmp_path, '[1, 2, 3]')
    assert dd.deploy_dependent_command(tmp_path) == ''


def test_command_absent_key_is_empty(tmp_path):
    """A profile without the dependent_tests key declares nothing."""
    _profile(tmp_path, {'test': 'true'})
    assert dd.deploy_dependent_command(tmp_path) == ''


def test_repo_root_walks_up_to_the_profile(tmp_path):
    """A tool root a couple of floors below the repo root resolves to the root holding the profile."""
    _profile(tmp_path, {'dependent_tests': 'true'})
    tool = tmp_path / 'src' / 'clacoto_demo'
    tool.mkdir(parents=True)
    assert dd._dependent_repo_root(tool) == tmp_path


def test_repo_root_none_without_profile(tmp_path):
    """No profile anywhere up the chain — None."""
    tool = tmp_path / 'src' / 'clacoto_demo'
    tool.mkdir(parents=True)
    assert dd._dependent_repo_root(tool) is None


def test_plans_only_for_declaring_roots(tmp_path, monkeypatch):
    """Only roots with a non-empty dependent_tests become plans; each carries its interpreter."""
    declaring = tmp_path / 'declaring'
    silent = tmp_path / 'silent'
    declaring.mkdir()
    silent.mkdir()
    _profile(declaring, {'dependent_tests': 'pytest tests/identity'})
    _profile(silent, {'test': 'true'})
    monkeypatch.setattr(dd, 'deploy_dependent_roots', lambda: [declaring, silent])
    monkeypatch.setattr(dd, 'deploy_dependent_python', lambda root: '/ext/python')
    plans = dd.deploy_dependent_plans()
    assert plans == [{'root': declaring, 'command': 'pytest tests/identity',
                      'python': '/ext/python'}]


# ————— the interpreter resolution: the extension's own deps, never the base's by default —————

def test_needed_names_are_the_packages_and_third_party_imports(tmp_path):
    """The probe asks for the shipped packages plus what they import at module level.

    The extension's own floors answer for their names (a `clacoto` under src is the base
    under test, not a dependency); stdlib and relative imports drop out; an import inside a
    function body is lazy and does not count.
    """
    pkg = tmp_path / 'src' / 'demo_ext'
    (pkg / 'sub').mkdir(parents=True)
    (pkg / '__init__.py').write_text('import os\nimport jsonish\nfrom .sub import thing\n',
                                     encoding='utf-8')
    (pkg / 'sub.py').write_text('def later():\n    import deferred_only\n', encoding='utf-8')
    (tmp_path / 'src' / 'clacoto').mkdir()
    (tmp_path / 'src' / 'clacoto' / '__init__.py').write_text('', encoding='utf-8')
    # `clacoto` under src is the base-under-test floor — the command supplies it via PYTHONPATH.
    assert dd._dependent_needed_names(tmp_path) == ['clacoto', 'demo_ext', 'jsonish']


def test_probe_rejects_an_interpreter_without_the_deps(tmp_path):
    """An interpreter that cannot import a declared name fails the probe with that name in the reason."""
    ext = tmp_path / 'ext'
    (ext / 'src' / 'demo_ext').mkdir(parents=True)
    (ext / 'src' / 'demo_ext' / '__init__.py').write_text('import nope_module_xyz\n',
                                                          encoding='utf-8')
    ok, why = dd.deploy_dependent_probe(sys.executable, ext)
    assert not ok and 'nope_module_xyz' in why


def test_probe_accepts_a_carrying_interpreter(tmp_path):
    """With every needed name findable (the package through its src floor), the probe passes."""
    ext = tmp_path / 'ext'
    (ext / 'src' / 'demo_ext').mkdir(parents=True)
    (ext / 'src' / 'demo_ext' / '__init__.py').write_text('import os\n', encoding='utf-8')
    assert dd.deploy_dependent_probe(sys.executable, ext) == (True, '')


def test_probe_empty_root_passes(tmp_path):
    """A root shipping no packages has nothing to carry — any executable interpreter answers."""
    assert dd.deploy_dependent_probe(sys.executable, tmp_path) == (True, '')


def test_probe_unexecutable_is_false(tmp_path):
    """An empty or non-executable path never runs a probe."""
    assert dd.deploy_dependent_probe('', tmp_path)[0] is False
    dead = tmp_path / 'not-python'
    dead.write_text('x', encoding='utf-8')
    assert dd.deploy_dependent_probe(dead, tmp_path)[0] is False


def test_python_prefers_the_extension_own_venv(tmp_path, monkeypatch):
    """`{python}` comes from the extension's `.venv`, not from the base checkout.

    The venv here is a symlink to this test's interpreter: it carries whatever this process
    carries, which is exactly how "an interpreter of the extension" is meant — the base's
    `project_setup_python` must never be the fallback.
    """
    ext = tmp_path / 'ext'
    (ext / '.venv' / 'bin').mkdir(parents=True)
    (ext / '.venv' / 'bin' / 'python').symlink_to(sys.executable)
    monkeypatch.setattr(dd, 'deploy_dependent_probe', lambda py, root: (True, ''))
    # the candidate keeps its venv-home spelling — resolving symlinks would hide site-packages
    assert dd.deploy_dependent_python(ext) == str(ext / '.venv' / 'bin' / 'python')


def test_python_profile_key_names_an_env_var_or_a_path(tmp_path, monkeypatch):
    """`dependent_python` reads as an environment variable name, or as a path when it looks like one."""
    ext = tmp_path / 'ext'
    ext.mkdir()
    other = tmp_path / 'other-python'
    other.symlink_to(sys.executable)
    monkeypatch.setattr(dd, 'deploy_dependent_probe', lambda py, root: (True, ''))
    monkeypatch.setenv('DEMO_EXT_PYTHON', str(other))
    _profile(ext, {'dependent_python': 'DEMO_EXT_PYTHON'})
    assert dd.deploy_dependent_python(ext) == str(other)
    _profile(ext, {'dependent_python': str(other)})
    assert dd.deploy_dependent_python(ext) == str(other)


def test_python_land_token_is_left_for_the_integration(tmp_path, monkeypatch):
    """`dependent_python: "{land_python}"` asks the base integration to build the land venv."""
    ext = tmp_path / 'ext'
    ext.mkdir()
    _profile(ext, {'dependent_python': '{land_python}'})
    monkeypatch.setattr(dd, 'deploy_dependent_probe',
                        lambda py, root: pytest.fail('the token must not be probed as a path'))
    assert dd.deploy_dependent_python(ext) == '{land_python}'


def test_python_none_when_no_candidate_carries_the_deps(tmp_path, monkeypatch):
    """No venv, no pointer — the extension provides nothing and resolves to '' (a skip upstream)."""
    ext = tmp_path / 'ext'
    ext.mkdir()
    monkeypatch.setattr(dd, 'deploy_dependent_probe', lambda py, root: (False, 'missing'))
    assert dd.deploy_dependent_python(ext) == ''


def test_python_walks_to_the_checkout_behind_a_worktree_copy(tmp_path, monkeypatch):
    """An installed copy that is a linked git worktree falls back to the MAIN checkout's .venv."""
    main = tmp_path / 'main'
    (main / '.venv' / 'bin').mkdir(parents=True)
    (main / '.venv' / 'bin' / 'python').symlink_to(sys.executable)
    copy = tmp_path / 'installed'
    copy.mkdir()
    (copy / '.git').write_text(f'gitdir: {main / ".git" / "worktrees" / "copy"}\n',
                               encoding='utf-8')
    seen = []

    def probe(py, root):
        seen.append(py)
        return (True, '')
    monkeypatch.setattr(dd, 'deploy_dependent_probe', probe)
    expected = str(main / '.venv' / 'bin' / 'python')
    assert dd.deploy_dependent_python(copy) == expected
    assert seen == [expected]


def test_roots_dedup_across_routes(monkeypatch):
    """A root found by both routes appears once; plugin mode keeps its order first."""
    a, b = Path('/ext/a'), Path('/ext/b')
    monkeypatch.setattr(dd, '_dependent_plugin_roots', lambda: [a, b])
    monkeypatch.setattr(dd, '_dependent_entry_roots', lambda: [b, a])
    assert dd.deploy_dependent_roots() == [a, b]


def test_plugin_route_failure_soft_without_clacoto_path(monkeypatch):
    """No clacoto_path module (a wheel) — the plugin route degrades to nothing, never a crash."""
    monkeypatch.setitem(sys.modules, 'clacoto_path', None)
    assert dd._dependent_plugin_roots() == []


def test_entry_route_failure_soft(monkeypatch):
    """A broken extension discovery degrades to nothing."""
    import clacoto.clacoto.clacoto_extensions as ext

    def boom():
        raise RuntimeError('no metadata')
    monkeypatch.setattr(ext, 'clacoto_extensions', boom)
    assert dd._dependent_entry_roots() == []


def _profile(root, data):
    """Write a profile object under the root's .clacoto/dsh.json."""
    _profile_raw(root, json.dumps(data))


def _profile_raw(root, text):
    """Write raw profile text, creating the .clacoto floor."""
    (root / '.clacoto').mkdir(parents=True, exist_ok=True)
    (root / dd.DEPLOY_DEPENDENT_PROFILE).write_text(text, encoding='utf-8')
