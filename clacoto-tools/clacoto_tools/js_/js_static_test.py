"""Tests of `js_static`: resolving `/static/…` for node through the serving directories — offline.

The arguments, environment and loader shape are checked on a replaced `subprocess.run`
(the temp directory — in tmp_path). Path resolution is checked with the real node on
modules from tmp_path — no network, no foreign directories; without the binary the
tests are skipped.
"""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

import clacoto_tools.js_.js_static as js
from clacoto_tools.js_.js_static import JS_STATIC_PREFIX, JS_STATIC_TIMEOUT, js_static_run

NO_NODE = not shutil.which('node')


@pytest.fixture
def temp_in_tmp(monkeypatch, tmp_path):
    """The loader's directory lives in tmp_path, not in the system /tmp."""
    real_td = tempfile.TemporaryDirectory
    monkeypatch.setattr(js.tempfile, 'TemporaryDirectory',
                        lambda *a, **kw: real_td(*a, dir=str(tmp_path), **kw))


# ————— the node call shape and the environment (replaced run) —————

def test_no_node_raises_file_not_found_without_run(monkeypatch):
    """No binary — a separate FileNotFoundError, not a quiet skip and not a run."""
    spy = _RunSpy(monkeypatch, which=None)
    with pytest.raises(FileNotFoundError, match='node not found'):
        js_static_run('console.log(1);', roots=['/whatever'])
    assert spy.calls == []


def test_command_shape_and_roots_env(temp_in_tmp, monkeypatch, tmp_path):
    """node is called as ESM with --import of the registrar; the directories — JSON in search order."""
    spy = _RunSpy(monkeypatch)
    own = tmp_path / 'public'
    done = js_static_run("console.log('hi');", roots=[own, None, '', Path('/shared')])

    argv = spy.calls[0]['argv']
    assert argv[:3] == ['node', '--input-type=module', argv[2]]
    assert argv[2].startswith('--import=') and argv[2].endswith('register.mjs')
    assert argv[3:5] == ['-e', "console.log('hi');"]
    assert done.stdout == 'ok\n'                    # the result as is, without raising

    env = spy.calls[0]['kw']['env']
    assert json.loads(env['JS_STATIC_ROOTS']) == [str(own), '/shared']  # empty ones — off the map
    assert env['JS_STATIC_PREFIX'] == JS_STATIC_PREFIX


def test_custom_prefix_and_timeout_forwarded(temp_in_tmp, monkeypatch):
    spy = _RunSpy(monkeypatch)
    js_static_run('x', roots=[], prefix='/assets/')
    assert spy.calls[0]['kw']['env']['JS_STATIC_PREFIX'] == '/assets/'
    assert spy.calls[0]['kw']['timeout'] == JS_STATIC_TIMEOUT

    js_static_run('x', roots=[], timeout=1.5)
    assert spy.calls[1]['kw']['timeout'] == 1.5


def test_loader_and_register_are_written_per_contract(temp_in_tmp, monkeypatch):
    """The loader's body and the registrar on disk during the run: the hook goes through register."""
    spy = _RunSpy(monkeypatch)
    js_static_run('x', roots=['/r'])
    call = spy.calls[0]
    assert 'export function resolve' in call['loader']
    assert 'JS_STATIC_ROOTS' in call['loader'] and 'existsSync' in call['loader']
    assert "from 'node:module'" in call['register'] and 'register(' in call['register']


# ————— path resolution with the real node (files only in tmp_path) —————

@pytest.fixture
def roots(tmp_path):
    """Two serving roots, as in life: the project's own, then the shared submodule."""
    own, shared = tmp_path / 'own', tmp_path / 'shared'
    (own / 'js').mkdir(parents=True)
    (shared / 'js').mkdir(parents=True)
    (own / 'js' / 'mod.js').write_text("export const OWN = 1;\nimport 'node:util';\n")
    (shared / 'js' / 'mod.js').write_text('export const OWN = 2;\n')
    (shared / 'js' / 'only_shared.js').write_text("export const S = 'shared';\n")
    return own, shared


@pytest.mark.skipif(NO_NODE, reason='node is the module\'s system dependency')
def test_static_paths_resolve_own_then_shared(temp_in_tmp, roots):
    own, shared = roots
    done = js_static_run(
        "const m = await import('/static/js/mod.js');"
        "const s = await import('/static/js/only_shared.js');"
        'console.log(m.OWN, s.S);', roots=[own, shared])
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == '1 shared'        # the own root overrides the shared one


@pytest.mark.skipif(NO_NODE, reason='node is needed')
def test_missing_static_file_reports_not_found_without_raise(temp_in_tmp, roots):
    """A failure is not raised: a nonzero code and ERR_MODULE_NOT_FOUND in stderr — the caller decides."""
    own, shared = roots
    done = js_static_run("await import('/static/js/nope.js');", roots=[own, shared])
    assert done.returncode != 0
    assert 'ERR_MODULE_NOT_FOUND' in done.stderr


@pytest.mark.skipif(NO_NODE, reason='node is needed')
def test_non_static_spec_passes_through_the_hook(temp_in_tmp):
    """A specifier without the prefix goes to next(): node's own modules live on as before."""
    done = js_static_run("const p = await import('node:path');"
                         "console.log(typeof p.sep);", roots=[])
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'string'


@pytest.mark.skipif(NO_NODE, reason='node is needed')
def test_custom_prefix_maps_own_layout(temp_in_tmp, tmp_path):
    """A foreign serving prefix — the same map: `/assets/…` is searched in the roots."""
    pub = tmp_path / 'pub'
    pub.mkdir()
    (pub / 'app.js').write_text("export const A = 'asset';\n")
    done = js_static_run("const m = await import('/assets/app.js');console.log(m.A);",
                         roots=[pub], prefix='/assets/')
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'asset'


class _RunSpy:
    """node — a spy: remembers argv/kw and lets you look into the loader files before exit."""

    def __init__(self, monkeypatch, which='/usr/bin/node'):
        self.calls = []
        monkeypatch.setattr(js.shutil, 'which', lambda name: which)
        monkeypatch.setattr(js.subprocess, 'run', self._run)

    def _run(self, argv, **kw):
        call = {'argv': argv, 'kw': kw}
        register = Path(next(a for a in argv if a.startswith('--import='))[len('--import='):])
        call['register'] = register.read_text(encoding='utf-8')
        loader = re.search(r'register\((".*?")', call['register']).group(1)
        call['loader'] = Path(json.loads(loader)).read_text(encoding='utf-8')
        self.calls.append(call)
        return subprocess.CompletedProcess(argv, 0, stdout='ok\n', stderr='')
