"""The generic dependent-tests discovery: the profile key, the repo-root walk, the plans, failure-soft.

No extension is named: the routes are mocked, the profile files are written in `tmp_path`, and
the discovery's failure-softness (no clacoto_path, a broken registry) is checked directly.
"""
import json
import sys
from pathlib import Path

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
    """Only roots with a non-empty dependent_tests become plans."""
    declaring = tmp_path / 'declaring'
    silent = tmp_path / 'silent'
    declaring.mkdir()
    silent.mkdir()
    _profile(declaring, {'dependent_tests': 'pytest tests/identity'})
    _profile(silent, {'test': 'true'})
    monkeypatch.setattr(dd, 'deploy_dependent_roots', lambda: [declaring, silent])
    plans = dd.deploy_dependent_plans()
    assert plans == [{'root': declaring, 'command': 'pytest tests/identity'}]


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
