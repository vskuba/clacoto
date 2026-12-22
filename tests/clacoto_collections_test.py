"""Tool collections: entry-point discovery, labels, qualified addresses and broken packages.

The core discovers every collection through the `clacoto.collections` entry-point group only.
These tests build a real temporary distribution (`*.dist-info`) so discovery goes through the
same metadata machinery as an installed third-party collection, without touching the machine.
"""
import importlib
import sys

import pytest

from clacoto.project import project_tools
from clacoto.tool_ import tool_collections as tc
from clacoto.tool_ import tool_find_roots as tfr


def _write_collection(site, package, dist_name, version, modules, entry_name=None):
    """Write an importable package and its dist-info entry point into `site`."""
    pkg = site / package
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text('', encoding='utf-8')
    for rel, text in modules.items():
        spot = pkg / rel
        spot.parent.mkdir(parents=True, exist_ok=True)
        spot.write_text(text, encoding='utf-8')
    info = site / f'{dist_name.replace("-", "_")}-{version}.dist-info'
    info.mkdir()
    (info / 'METADATA').write_text(
        f'Metadata-Version: 2.1\nName: {dist_name}\nVersion: {version}\n', encoding='utf-8')
    (info / 'entry_points.txt').write_text(
        f'[{tc.TOOL_COLLECTIONS_GROUP}]\n{entry_name or dist_name} = {package}\n',
        encoding='utf-8')
    return info


@pytest.fixture(autouse=True)
def _fresh_collections(monkeypatch):
    """Every test starts from a clean discovery cache and a clean root inventory."""
    tc.tool_collections_cache_clear()
    tfr.TOOL_FIND_ROOTS_SCAN.clear()
    tfr.tool_find_roots_tools_layer.cache_clear()
    yield
    tc.tool_collections_cache_clear()
    tfr.TOOL_FIND_ROOTS_SCAN.clear()
    tfr.tool_find_roots_tools_layer.cache_clear()


def _site_with(tmp_path, monkeypatch):
    site = tmp_path / 'site'
    site.mkdir()
    monkeypatch.syspath_prepend(str(site))
    importlib.invalidate_caches()
    return site


def test_fake_collection_is_found_and_ranked_above_clacoto_tools(tmp_path, monkeypatch):
    """A second collection is discovered by its entry point and searched before clacoto-tools."""
    site = _site_with(tmp_path, monkeypatch)
    _write_collection(site, 'fakecol', 'fake-collection', '2.3.4', {
        'demo_/demo_tool.py': 'def demo_tool():\n    """A fake collection tool."""\n    return 7\n'})

    rows = tc.tool_collections()
    names = [row['name'] for row in rows]
    assert 'fake-collection' in names
    fake = next(row for row in rows if row['name'] == 'fake-collection')
    assert fake['tag'] == 'fake-collection 2.3.4'
    assert fake['root'] == (site / 'fakecol').resolve()
    assert names.index('fake-collection') < names.index('clacoto-tools')

    bases, _skipped = tfr.tool_find_roots(extra=[tmp_path / 'empty-project'])
    tags = [base['tag'] for base in bases]
    assert 'fake-collection 2.3.4' in tags
    # collections are searched before the default layer root; a monorepo checkout may carry
    # the tools member tree instead of the installed collection — the layer root is the floor
    default_tag = next(base['tag'] for base in bases if base['default'])
    assert tags.index('fake-collection 2.3.4') < tags.index(default_tag)
    fake_base = next(base for base in bases if base['tag'] == 'fake-collection 2.3.4')
    assert fake_base['layer']['kind'] == 'collection'
    assert fake_base['layer']['package'] == 'fakecol'


def test_qualified_address_uses_the_named_collection(tmp_path, monkeypatch):
    """`cct <collection>:<pkg>.<mod>` resolves inside that collection and runs there."""
    site = _site_with(tmp_path, monkeypatch)
    _write_collection(site, 'fakecol', 'fake-collection', '2.3.4', {
        'demo_/demo_tool.py': 'def demo_tool():\n    """A fake collection tool."""\n    return 7\n'})
    resolved = project_tools.project_tools_resolve('fake-collection:demo_.demo_tool', root=tmp_path)
    assert resolved['module'] == 'fakecol.demo_.demo_tool'
    assert resolved['known'] is True
    assert project_tools.project_tools_resolve('fake-collection:demo_tool', root=tmp_path)['known'] is False
    assert project_tools.project_tools_resolve('missing:demo_.demo_tool', root=tmp_path)['known'] is False


def test_same_short_name_obeys_collection_order_and_setting(tmp_path, monkeypatch):
    """Two collections with one short name: the higher-priority row wins; the setting changes it."""
    site = _site_with(tmp_path, monkeypatch)
    for package, dist, version, marker in (
            ('fakecol', 'fake-collection', '2.3.4', 'fake'),
            ('othercol', 'other-collection', '4.5.6', 'other')):
        _write_collection(site, package, dist, version, {
            'demo_/demo_tool.py': f'MARK = {marker!r}\ndef demo_tool():\n    """Same name."""\n'})
    assert project_tools.project_tools_resolve('demo_tool', root=tmp_path)['module'] \
        == 'fakecol.demo_.demo_tool'

    import clacoto_tools.config_.config_setting as config_setting
    monkeypatch.setattr(config_setting, 'config_setting_get',
                        lambda key, default='': 'other-collection,fake-collection' if key == tc.TOOL_COLLECTIONS_ORDER_SETTING else default)
    tc.tool_collections_cache_clear()
    assert project_tools.project_tools_resolve('demo_tool', root=tmp_path)['module'] \
        == 'othercol.demo_.demo_tool'
    assert [row['name'] for row in tc.tool_collections()][:2] == ['other-collection', 'fake-collection']


def test_broken_collection_is_skipped_with_one_warning(tmp_path, monkeypatch, capsys):
    """A collection whose import fails is skipped with one warning; the others still search."""
    site = _site_with(tmp_path, monkeypatch)
    _write_collection(site, 'fakecol', 'fake-collection', '2.3.4', {
        'demo_/demo_tool.py': 'def demo_tool():\n    """A fake collection tool."""\n'})
    _write_collection(site, 'broken_pkg_does_not_exist', 'broken-collection', '1.0', {},
                      entry_name='broken-collection')
    # Remove the package directory so the entry point load raises ImportError.
    import shutil
    shutil.rmtree(site / 'broken_pkg_does_not_exist')

    rows = tc.tool_collections()
    assert [row['name'] for row in rows].count('broken-collection') == 0
    assert 'fake-collection' in [row['name'] for row in rows]
    assert 'clacoto-tools' in [row['name'] for row in rows]
    _ = tc.tool_collections()
    err = capsys.readouterr().err
    assert err.count('broken-collection') == 1
    bases, _skipped = tfr.tool_find_roots(extra=[tmp_path / 'empty-project'])
    assert any(base['tag'] == 'fake-collection 2.3.4' for base in bases)


def test_collection_setting_registration_declares_the_order_key():
    """The core settings file declares the key the ordering reads."""
    from clacoto.settings_.settings import settings_registration
    registration = settings_registration()
    assert registration['contract'] == 1
    row = next(one for one in registration['settings']
               if one['key'] == tc.TOOL_COLLECTIONS_ORDER_SETTING)
    assert row['default'] == ''
