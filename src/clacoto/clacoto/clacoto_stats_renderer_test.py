"""Checks for `clacoto_stats_renderer`: the base discovers the installed page renderer through
the `clacoto.stats_renderer` entry-point group (and the plugin sidecar), never naming one. Broken,
mismatched or stumbling registrations degrade to "not present"; the console-script protocol is
the out-of-venv fallback; with no renderer the page helpers answer ''.

Search: clacoto_stats_renderer tests, fake renderer entry point, renderer console protocol round
trip, plugin sidecar renderer discovery, no renderer degrade.
"""
import importlib.metadata
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import clacoto.clacoto.clacoto_stats_renderer as cr


def test_discovery_normalizes_a_registration(monkeypatch):
    """A dict registration from the group becomes the fixed schema with callables kept."""
    _points(monkeypatch, [_Point('any', _registration())])
    found = cr.clacoto_stats_renderer()
    assert found['contract'] == cr.CLACOTO_STATS_RENDERER_CONTRACT
    assert found['name'] == 'any'
    assert callable(found['page']) and callable(found['legacy'])
    assert found['cli'] == 'any-renderer'


def test_callable_registration_is_the_page_writer(monkeypatch):
    """A bare callable registration reads as the page writer itself."""
    write = lambda model, path='': 'X'
    _points(monkeypatch, [_Point('bare', write)])
    found = cr.clacoto_stats_renderer()
    assert found['page'] is write and found['legacy'] is None and found['cli'] == ''
    assert cr.clacoto_stats_renderer_page({}) == 'X'


def test_broken_entry_point_is_absent_not_a_crash(monkeypatch):
    """An entry point whose load throws is skipped; the next usable one wins."""
    _points(monkeypatch, [_Point('broken', None, boom=True), _Point('ok', _registration())])
    assert cr.clacoto_stats_renderer()['name'] == 'ok'


def test_contract_mismatch_is_absent(monkeypatch):
    """A registration of another contract version is not this reader's renderer."""
    _points(monkeypatch, [_Point('new', {'contract': 99, 'page': lambda m, p='': 'X'})])
    assert cr.clacoto_stats_renderer() is None
    assert cr.clacoto_stats_renderer_page({}) == ''


def test_garbage_registration_is_absent(monkeypatch, ):
    """A string (or an empty dict) is not a renderer."""
    _points(monkeypatch, [_Point('junk', 'not a registration'), _Point('empty', {})])
    assert cr.clacoto_stats_renderer() is None


def test_page_stumble_falls_back_to_the_console(monkeypatch, tmp_path):
    """A page callable that throws does not lose the page: the declared CLI renders instead."""
    exe = _fake_cli(tmp_path, 'FALLBACK')
    monkeypatch.setattr(cr.shutil, 'which', lambda name: exe if name == 'any-renderer' else None)
    boom = lambda model, path='': (_ for _ in ()).throw(RuntimeError('page died'))
    _points(monkeypatch, [_Point('any', {'contract': 1, 'page': boom, 'cli': 'any-renderer'})])
    out = tmp_path / 'via-cli.html'
    assert cr.clacoto_stats_renderer_page({'version': 6}, str(out)) == str(out)
    assert 'FALLBACK' in out.read_text(encoding='utf-8')


def test_no_renderer_answers_empty(monkeypatch):
    """With no entry point and no plugin sidecar, the page and legacy seams answer ''."""
    _points(monkeypatch, [])
    monkeypatch.setattr(cr, '_plugin_sidecars', lambda: [])
    assert cr.clacoto_stats_renderer() is None
    assert cr.clacoto_stats_renderer_page({}) == ''
    assert cr.clacoto_stats_renderer_legacy({}) == ''


def test_console_protocol_round_trip(monkeypatch, tmp_path):
    """The declared CLI protocol: temp model JSON in, `HTML: <path>` out; an explicit path wins."""
    exe = _fake_cli(tmp_path, 'MODEL:')
    monkeypatch.setattr(cr.shutil, 'which', lambda name: exe if name == 'fake-ext' else None)
    _points(monkeypatch, [_Point('fake', {'contract': 1, 'cli': 'fake-ext'})])
    out = cr.clacoto_stats_renderer_page({'version': 6, 'meta': {'project': 'demo'}})
    assert out.startswith(str(tmp_path)) and os.path.isfile(out)
    # The renderer saw the model.
    assert 'demo' in Path(out).read_text(encoding='utf-8')
    explicit = tmp_path / 'explicit.html'
    assert cr.clacoto_stats_renderer_page({'version': 6}, str(explicit)) == str(explicit)
    assert explicit.is_file()


def test_console_script_missing_answers_empty(monkeypatch):
    """A registration naming a CLI that is not on PATH degrades to ''."""
    monkeypatch.setattr(cr.shutil, 'which', lambda name: None)
    _points(monkeypatch, [_Point('ghost', {'contract': 1, 'cli': 'ghost-renderer'})])
    assert cr.clacoto_stats_renderer_page({}) == ''


def test_console_script_failure_answers_empty(monkeypatch, tmp_path):
    """A renderer CLI that exits nonzero is absent, not an exception."""
    exe = tmp_path / 'failing-cli'
    exe.write_text('#!/bin/sh\nexit 3\n', encoding='utf-8')
    exe.chmod(0o755)
    monkeypatch.setattr(cr.shutil, 'which', lambda name: str(exe))
    _points(monkeypatch, [_Point('fail', {'contract': 1, 'cli': 'fail-renderer'})])
    assert cr.clacoto_stats_renderer_page({}) == ''


def test_legacy_render_and_degrade(monkeypatch):
    """The legacy seam renders through the registration; a throwing one is absent, not a crash."""
    _points(monkeypatch, [_Point('any', _registration())])
    assert cr.clacoto_stats_renderer_legacy({'days': 7}) == '<html>legacy</html>'
    boom = lambda data: (_ for _ in ()).throw(RuntimeError('legacy died'))
    _points(monkeypatch, [_Point('any', {'contract': 1, 'page': None, 'legacy': boom})])
    assert cr.clacoto_stats_renderer_legacy({}) == ''


def test_entry_points_failure_is_empty_not_a_crash(monkeypatch):
    """A metadata backend that throws on discovery degrades to "no renderers"."""
    def _boom(group=None):
        raise RuntimeError('no metadata')
    monkeypatch.setattr(importlib.metadata, 'entry_points', _boom)
    monkeypatch.setattr(cr, '_plugin_sidecars', lambda: [])
    assert cr.clacoto_stats_renderer() is None


# --- the plugin-mode sidecar: a fake installed Claude Code plugin tree -------------------------

def test_sidecar_renderer_is_discovered(monkeypatch, tmp_path):
    """An enabled installed plugin's sidecar registers the renderer (no pip entry points)."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch)
    found = cr.clacoto_stats_renderer()
    assert found is not None and callable(found['page'])
    assert cr.clacoto_stats_renderer_page({'version': 6}).endswith('SIDE')


def test_sidecar_callable_attr_is_the_page_writer(monkeypatch, tmp_path):
    """The sidecar `page` may name a plain page-writer callable, not a registration dict."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, module_src=(
        "def renderer(model, path=''):\n"
        "    return 'CALLABLE'\n"))
    assert cr.clacoto_stats_renderer_page({}) == 'CALLABLE'


def test_sidecar_disabled_plugin_contributes_nothing(monkeypatch, tmp_path):
    """A plugin turned off in the settings contributes no renderer (the floors' enabled decision)."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, enabled=False)
    assert cr.clacoto_stats_renderer() is None


def test_sidecar_without_dependency_contributes_nothing(monkeypatch, tmp_path):
    """A plugin not depending on clacoto is not part of the ecosystem."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, depends=False)
    assert cr.clacoto_stats_renderer() is None


def test_sidecar_escapes_path_is_ignored(monkeypatch, tmp_path):
    """A sidecar path leaving the plugin root is refused; only its cli (absent) would remain."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, path='../outside')
    assert cr.clacoto_stats_renderer() is None


def test_sidecar_slow_import_times_out(monkeypatch, tmp_path):
    """An import that never returns degrades to "no renderer" within the time box."""
    _points(monkeypatch, [])
    monkeypatch.setattr(cr, 'CLACOTO_STATS_RENDERER_IMPORT_TIMEOUT_S', 0.05)
    _fake_plugin(tmp_path, monkeypatch,
                 module_src='import time\ntime.sleep(30)\ndef renderer(model, path=""):\n    return "X"\n')
    assert cr.clacoto_stats_renderer() is None


def test_sidecar_broken_module_is_absent(monkeypatch, tmp_path):
    """A module that throws on import contributes no renderer."""
    _points(monkeypatch, [])
    _fake_plugin(tmp_path, monkeypatch, module_src='raise RuntimeError("broken on import")\n')
    assert cr.clacoto_stats_renderer() is None


def test_main_prints_the_discovery(monkeypatch, capsys):
    """The discovery CLI names the group and what was found, exit 0 either way."""
    _points(monkeypatch, [_Point('any', _registration())])
    assert cr._main([]) == 0
    out = capsys.readouterr().out
    assert 'clacoto.stats_renderer' in out and 'any' in out


# --- helpers ------------------------------------------------------------------------------------

class _Point:
    """A fake entry point: a name, the object its `load()` returns, optional stumble."""

    def __init__(self, name, value, boom=False):
        self.name, self.value, self.boom = name, value, boom

    def load(self):
        if self.boom:
            raise RuntimeError('broken extension')
        return self.value


def _points(monkeypatch, points):
    monkeypatch.setattr(importlib.metadata, 'entry_points',
                        lambda group=None: points if group == cr.CLACOTO_STATS_RENDERER_GROUP else [])


def _registration(**kw):
    return {'contract': 1,
            'page': kw.get('page', lambda model, path='': 'PAGE'),
            'legacy': kw.get('legacy', lambda data: '<html>legacy</html>'),
            'cli': kw.get('cli', 'any-renderer')}


def _fake_cli(tmp_path, marker):
    """An executable speaking the declared CLI protocol, for the console-fallback tests."""
    exe = tmp_path / 'fake-renderer-cli'
    script = f'''#!{sys.executable}
import argparse, json, os, sys, tempfile
ap = argparse.ArgumentParser()
ap.add_argument('--model', required=True); ap.add_argument('--html', default='')
ap.add_argument('--quiet', action='store_true')
a = ap.parse_args()
model = json.load(open(a.model, encoding='utf-8'))
path = a.html
if not path:
    fd, path = tempfile.mkstemp(suffix='.html', dir={str(tmp_path)!r})
    with os.fdopen(fd, 'w', encoding='utf-8') as fh:
        fh.write({marker!r} + json.dumps(model))
else:
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write({marker!r} + json.dumps(model))
if not a.quiet:
    print('HTML: ' + path)
'''  # `--quiet` is never passed by the caller; the fake honors the protocol anyway.
    exe.write_text(script, encoding='utf-8')
    exe.chmod(0o755)
    return str(exe)


def _fake_plugin(tmp_path, monkeypatch, *, enabled=True, depends=True, path='scripts',
                 module_src=None, name='fake-ext'):
    """Build an installed-plugin tree (registry + settings + manifest + renderer sidecar) under a temp HOME.

    The real `clacoto_path` helpers read it: the enabled decision, the registry, the manifest
    dependency. `sys.path`/`sys.modules` are snapshotted so the sidecar import leaves no residue.
    """
    home = tmp_path / 'home'
    install = tmp_path / 'install'
    (install / '.claude-plugin').mkdir(parents=True)
    (install / '.clacoto').mkdir()
    (install / 'scripts').mkdir()
    mod_name = 'fake_renderer_' + uuid.uuid4().hex[:8]
    src = module_src if module_src is not None else (
        "renderer = {'contract': 1,\n"
        "            'page': lambda model, path='': 'SIDE',\n"
        "            'legacy': None, 'cli': ''}\n")
    (install / 'scripts' / (mod_name + '.py')).write_text(src, encoding='utf-8')
    (install / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': name, 'dependencies': ['clacoto@clacoto'] if depends else []}),
        encoding='utf-8')
    (install / '.clacoto' / 'stats_renderer.json').write_text(
        json.dumps({'contract': 1, 'path': path, 'module': mod_name, 'page': 'renderer'}),
        encoding='utf-8')
    claude = home / '.claude'
    (claude / 'plugins').mkdir(parents=True)
    (claude / 'settings.json').write_text(
        json.dumps({'enabledPlugins': {f'{name}@mp': enabled}}), encoding='utf-8')
    (claude / 'plugins' / 'installed_plugins.json').write_text(
        json.dumps({'plugins': {f'{name}@mp': [{'installPath': str(install)}]}}), encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, 'path', list(sys.path))
    monkeypatch.setattr(sys, 'modules', dict(sys.modules))
