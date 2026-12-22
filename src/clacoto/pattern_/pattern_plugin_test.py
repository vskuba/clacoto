"""Tests for pattern_plugin: one breaking and one passing repository for each rule."""
import json
from pathlib import Path

from clacoto.pattern_.pattern_lint_test import _write_sample
from clacoto.pattern_.pattern_plugin import (pattern_plugin_base, pattern_plugin_fields,
                                             pattern_plugin_layout, pattern_plugin_match,
                                             pattern_plugin_name_pair,
                                             pattern_plugin_package_folder,
                                             pattern_plugin_version_pair)


def test_plugin_package_folder_wrong(tmp_path):
    """A package under src/ is not the root package folder."""
    manifest = _manifest(tmp_path)
    _write_sample(tmp_path, 'src/sample_plugin/__init__.py', '')
    found = pattern_plugin_package_folder(manifest)
    assert len(found) == 1
    assert 'sample_plugin/__init__.py' in found[0]['expected']


def test_plugin_package_folder_right(tmp_path):
    """A root snake_case package folder passes."""
    manifest = _manifest(tmp_path)
    _write_sample(tmp_path, 'sample_plugin/__init__.py', '')
    assert pattern_plugin_package_folder(manifest) == []


def test_plugin_name_pair_wrong(tmp_path):
    """The manifest name must equal the pyproject name."""
    manifest = _manifest(tmp_path, name='other-plugin')
    found = pattern_plugin_name_pair(manifest)
    assert len(found) == 1
    assert 'sample-plugin' in found[0]['expected']
    assert 'other-plugin' in found[0]['found']


def test_plugin_name_pair_right(tmp_path):
    """Equal names pass."""
    manifest = _manifest(tmp_path)
    assert pattern_plugin_name_pair(manifest) == []


def test_plugin_version_pair_wrong(tmp_path):
    """The manifest version must equal the pyproject version."""
    manifest = _manifest(tmp_path, version='0.2.0')
    found = pattern_plugin_version_pair(manifest)
    assert len(found) == 1
    assert '0.1.0' in found[0]['expected']
    assert '0.2.0' in found[0]['found']


def test_plugin_version_pair_right(tmp_path):
    """Equal versions pass."""
    manifest = _manifest(tmp_path)
    assert pattern_plugin_version_pair(manifest) == []


def test_plugin_layout_wrong(tmp_path):
    """A skill without SKILL.md and a hook target that is missing both stop."""
    manifest = _manifest(tmp_path)
    _write_sample(tmp_path, 'skills/sample/README.md', 'not a skill page\n')
    _write_sample(tmp_path, 'hooks/hooks.json',
           '{"hooks": {"Stop": [{"command": "${CLAUDE_PLUGIN_ROOT}/hooks/missing.sh"}]}}\n')
    found = pattern_plugin_layout(manifest)
    assert len(found) == 2
    assert any('skills/sample/SKILL.md' in one['expected'] for one in found)
    assert any('hooks/missing.sh' in one['found'] for one in found)


def test_plugin_layout_right(tmp_path):
    """A skill with SKILL.md and a hook target that exists pass."""
    manifest = _manifest(tmp_path)
    _write_sample(tmp_path, 'skills/sample/SKILL.md', '---\nname: sample\ndescription: A skill.\n---\n')
    _write_sample(tmp_path, 'hooks/hook.sh', '#!/bin/sh\n')
    _write_sample(tmp_path, 'hooks/hooks.json',
           '{"hooks": {"Stop": [{"command": "${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh"}]}}\n')
    assert pattern_plugin_layout(manifest) == []


def test_plugin_base_wrong(tmp_path):
    """An add-on without the base dependency and the two bounds stops."""
    manifest = _manifest(tmp_path, dependencies=None, clacoto=None)
    found = pattern_plugin_base(manifest)
    assert len(found) == 1
    assert 'clacoto@clacoto' in found[0]['expected']


def test_plugin_base_right(tmp_path):
    """An add-on with both bounds and the base without them both pass."""
    addon = _manifest(tmp_path)
    assert pattern_plugin_base(addon) == []
    base = _manifest(tmp_path, name='clacoto', dependencies=None, clacoto=None)
    assert pattern_plugin_base(base) == []


def test_plugin_fields_wrong(tmp_path):
    """A manifest missing its shared fields stops."""
    manifest = _manifest(tmp_path, description=None, keywords=None)
    found = pattern_plugin_fields(manifest)
    assert len(found) == 1
    assert 'description' in found[0]['found']
    assert 'keywords' in found[0]['found']


def test_plugin_fields_right(tmp_path):
    """The shared fields pass."""
    manifest = _manifest(tmp_path)
    assert pattern_plugin_fields(manifest) == []


def test_pattern_plugin_match(tmp_path):
    """Only .claude-plugin/plugin.json matches the plugin kind."""
    manifest = _manifest(tmp_path)
    assert pattern_plugin_match(manifest) is True
    assert pattern_plugin_match(_write_sample(tmp_path, 'other/plugin.json', '{}')) is False


def _manifest(root, **overrides):
    data = {
        'name': 'sample-plugin',
        'version': '0.1.0',
        'description': 'A sample plugin.',
        'author': {'name': 'Sample Author'},
        'repository': 'https://example.com/sample-plugin',
        'keywords': ['sample', 'plugin'],
        'dependencies': ['clacoto@clacoto'],
        'clacoto': {'min_api_level': 1, 'min_base_version': '0.1.0'},
    }
    data.update(overrides)
    for key in [key for key, value in data.items() if value is None]:
        data.pop(key)
    _write_sample(root, 'pyproject.toml',
           '[project]\nname = "sample-plugin"\nversion = "0.1.0"\n')
    return _write_sample(root, '.claude-plugin/plugin.json',
                  json.dumps(data, indent=2) + '\n')
