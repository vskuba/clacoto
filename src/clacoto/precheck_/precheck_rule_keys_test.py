"""Tests for the `keys` precheck rule — offline.

Search: keys precheck rule tests.
Documentation: deploy_precheck
"""

import json
import os
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import clacoto.deploy_.deploy_precheck as pc
from clacoto.deploy_.deploy_precheck import (DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_STOP,
                                     deploy_precheck, deploy_precheck_format,
                                     deploy_precheck_stopped, deploy_precheck_main)
from clacoto.deploy_.deploy_report import DEPLOY_PRECHECK_ORDER
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_list import PRECHECK_RULES
from clacoto.precheck_.precheck_rule_keys import precheck_rule_keys
from clacoto.precheck_.precheck_rule_keys import _dicts

def test_dicts_collects_module_level_string_keys():
    """A top-level registry — the name, the line, and its constant string keys."""
    got = _dicts('SETTINGS = {\n "a": 1,\n "b": 2,\n}\n')
    assert got == {'SETTINGS': (1, ['a', 'b'])}
def test_dicts_handles_annotated_registry_and_junk_keys():
    """`X: dict = {...}` is a registry too; numbers and f-strings are not invented as keys."""
    assert _dicts('C: dict = {"k": 1}') == {'C': (1, ['k'])}
    assert _dicts('D = {1: "v", "ok": 2, f"{q}": 3}')['D'][1] == ['ok']
    assert _dicts('E = {1: 2}') == {}                    # only non-strings — not a registry
def test_dicts_skips_nested_and_broken_files():
    """A dict inside a function is not a settings registry; a broken file is empty, not an exception."""
    assert _dicts('def f():\n    E = {"a": 1}\n') == {}
    assert _dicts('def broken(') == {}
def test_check_keys_names_the_key_that_disappeared(tmp_path, monkeypatch):
    """A vanished registry key — a finding with the name, file, and line: a silent fallback to the default."""
    base = tmp_path / 'proj'
    (base / 'src').mkdir(parents=True)
    (base / 'src' / 'conf.py').write_text('REG = {"a": 1, "b": 2}\n', encoding='utf-8')
    monkeypatch.setattr(precheck_base, 'precheck_base_show', lambda base_, rel: 'REG = {"a": 1, "b": 2, "gone_key": 3}\n')

    [entry] = precheck_rule_keys(base, going=['src/conf.py'])
    assert entry['check'] == 'keys' and entry['level'] == DEPLOY_PRECHECK_LOOK
    assert 'gone_key' in entry['what'] and 'disappeared' in entry['what']
    assert entry['where'].startswith('src/conf.py:')
def test_check_keys_spots_rename_partner(tmp_path, monkeypatch):
    """A new key appeared next to the vanished one — the rename hint is required."""
    base = tmp_path / 'proj'
    base.mkdir()
    (base / 'conf.py').write_text('REG = {"keep": 1, "new_key": 2}\n', encoding='utf-8')
    monkeypatch.setattr(precheck_base, 'precheck_base_show', lambda base_, rel: 'REG = {"keep": 1, "old_key": 2}\n')

    [entry] = precheck_rule_keys(base, going=['conf.py'])
    assert 'renamed?' in entry['what'] and 'new_key' in entry['what']
def test_check_keys_new_file_cannot_lose_keys(tmp_path, monkeypatch):
    """A new file (absent in the base) could not lose keys — zero findings, and that is not an error."""
    base = tmp_path / 'proj'
    base.mkdir()
    (base / 'fresh.py').write_text('REG = {"a": 1}\n', encoding='utf-8')
    monkeypatch.setattr(precheck_base, 'precheck_base_show', lambda base_, rel: '')

    assert precheck_rule_keys(base, going=['fresh.py']) == []
def test_check_keys_without_python_changes_is_a_note(tmp_path):
    """No python file departs — not emptiness, but a message about the skip."""
    [note] = precheck_rule_keys(tmp_path, going=[])
    assert note['level'] == '' and note['check'] == 'keys'
def test_check_keys_unreadable_file_is_skipped(tmp_path, monkeypatch):
    """A departing file is unreadable — the check skips it instead of crashing."""
    monkeypatch.setattr(precheck_base, 'precheck_base_show', lambda base_, rel: 'REG = {"a": 1, "gone": 2}\n')
    assert precheck_rule_keys(tmp_path, going=['src/deleted.py']) == []
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
