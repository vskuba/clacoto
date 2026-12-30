"""Tests for telling the git root and a package root apart in a multi-plugin repository.
Search: package place tests, root folder name test, synthetic alpha beta checkout.
Documentation: deploy_place
"""
from pathlib import Path

import pytest

from clacoto.deploy_ import deploy_place as place
from clacoto.deploy_.deploy_place_test_helpers import _multi_plugin_repo


@pytest.fixture
def plugins(tmp_path):
    """A synthetic git repository with `alpha` and `beta` plugins under one marketplace."""
    return _multi_plugin_repo(tmp_path)


def test_root_package_keeps_the_plain_tag_prefix(tmp_path):
    """A package at the git root keeps the empty tag prefix."""
    root = tmp_path / 'single'
    root.mkdir()
    (root / 'pyproject.toml').write_text('[project]\nname = "single"\nversion = "1.0.0"\n', encoding='utf-8')
    got = place.deploy_place(root)
    assert got['git_root'] == root.resolve()
    assert got['package_root'] == root.resolve()
    assert got['subdir'] == ''
    assert got['name'] == 'single'
    assert got['tag_prefix'] == ''


def test_root_package_keeps_the_checkout_folder_name(tmp_path):
    """A root package uses its git checkout folder, not the pyproject project name."""
    root = tmp_path / 'checkout-folder'
    root.mkdir()
    (root / 'pyproject.toml').write_text(
        '[project]\nname = "declared-project"\nversion = "1.0.0"\n', encoding='utf-8')
    (root / '.claude-plugin').mkdir()
    (root / '.claude-plugin' / 'plugin.json').write_text(
        '{"name": "declared-plugin"}\n', encoding='utf-8')
    got = place.deploy_place(root)
    assert got['git_root'] == root.resolve()
    assert got['package_root'] == root.resolve()
    assert got['subdir'] == ''
    assert got['name'] == 'checkout-folder'
    assert got['tag_prefix'] == ''


def test_multi_plugin_repository_places_each_package(plugins):
    """Each plugin of one repository resolves to its own package root and prefix."""
    alpha = place.deploy_place(plugins / 'alpha')
    assert alpha['git_root'] == plugins.resolve()
    assert alpha['package_root'] == (plugins / 'alpha').resolve()
    assert alpha['subdir'] == 'alpha'
    assert alpha['name'] == 'alpha'
    assert alpha['tag_prefix'] == 'alpha-'
    beta = place.deploy_place(plugins / 'beta')
    assert beta['subdir'] == 'beta'
    assert beta['name'] == 'beta'
    assert beta['tag_prefix'] == 'beta-'


def test_marketplace_falls_back_to_git_root_and_keeps_package_manifest_first(plugins):
    """The package manifest wins; without it the git root manifest serves the plugin."""
    alpha = plugins / 'alpha'
    assert place.deploy_place_marketplace(alpha) == plugins / '.claude-plugin' / 'marketplace.json'
    own = alpha / '.claude-plugin' / 'marketplace.json'
    own.write_text('{"name": "own", "plugins": []}\n', encoding='utf-8')
    assert place.deploy_place_marketplace(alpha) == own


def test_changed_paths_are_relative_to_package_root(plugins):
    """Changed paths inside the package drop its subdirectory."""
    got = place.deploy_place(plugins / 'alpha')
    assert place.deploy_place_changed(got, ['alpha/hooks/hooks.json', 'README.md', 'beta/x.py']) == [
        'hooks/hooks.json', 'README.md', 'beta/x.py']
    assert place.deploy_place_git_relative(got, 'hooks/hooks.json') == 'alpha/hooks/hooks.json'
