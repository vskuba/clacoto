"""Tests for the `api` precheck rule — offline.

Search: api precheck rule tests.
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
from clacoto.precheck_.precheck_rule_api import precheck_rule_api
from clacoto.precheck_.precheck_rule_api import _api_decl

def test_api_check_is_registered_and_ordered():
    """`api` is a check of the set: after `isolation` in the order and in the registry."""
    assert DEPLOY_PRECHECK_ORDER.index('api') == DEPLOY_PRECHECK_ORDER.index('isolation') + 1
    assert dict(PRECHECK_RULES)['api'] is precheck_rule_api
def test_api_check_stops_names_change_without_a_level_bump(tmp_path, monkeypatch):
    """Editing the frozen names list without bumping the level holds the deploy."""
    repo = _api_repo(tmp_path)
    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_BASE', 'main')
    _api_write(repo, 1, ('mod_a:NAME_A', 'mod_c:NAME_C'))      # names changed, level still 1
    found = precheck_rule_api(repo, [])
    assert [one['level'] for one in found] == [DEPLOY_PRECHECK_STOP]
    assert 'move together' in found[0]['what']
def test_api_check_passes_when_names_and_level_move_together(tmp_path, monkeypatch):
    """A names change WITH a level bump is legal — the contract moved openly."""
    repo = _api_repo(tmp_path)
    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_BASE', 'main')
    _api_write(repo, 2, ('mod_a:NAME_A', 'mod_c:NAME_C'))
    assert precheck_rule_api(repo, []) == []
def test_api_check_passes_on_a_level_bump_alone(tmp_path, monkeypatch):
    """A behaviour seam changed: the level rises, the names list stays — legal."""
    repo = _api_repo(tmp_path)
    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_BASE', 'main')
    _api_write(repo, 2, ('mod_a:NAME_A', 'mod_b:NAME_B'))
    assert precheck_rule_api(repo, []) == []
def test_api_check_stops_a_level_that_went_down(tmp_path, monkeypatch):
    """The level only moves up; a decrease is a stop even with the names unchanged."""
    repo = _api_repo(tmp_path, level=2)
    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_BASE', 'main')
    _api_write(repo, 1, ('mod_a:NAME_A', 'mod_b:NAME_B'))
    found = precheck_rule_api(repo, [])
    assert [one['level'] for one in found] == [DEPLOY_PRECHECK_STOP]
    assert 'went down' in found[0]['what']
def test_api_check_without_the_module_is_a_note(tmp_path, monkeypatch):
    """A repo without clacoto_api.py skips the check with a note, never a stop."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'f.txt').write_text('x\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_BASE', 'main')
    found = precheck_rule_api(repo, [])
    assert [one['level'] for one in found] == ['']
def test_api_check_without_a_base_copy_is_a_note(tmp_path, monkeypatch):
    """A new module the base branch never had is not compared — a note, not a stop."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'f.txt').write_text('x\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    _api_write(repo, 1, ('mod_a:NAME_A',))                   # present in the tree, absent in base
    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_BASE', 'main')
    found = precheck_rule_api(repo, [])
    assert [one['level'] for one in found] == ['']
def test_api_decl_parses_the_two_declarations():
    """`_api_decl` reads the level and names from the module text; a missing one is None."""
    text = 'CLACOTO_API_LEVEL = 3\nCLACOTO_API_NAMES = ("a:X", "b:Y")\n'
    assert _api_decl(text) == {'level': 3, 'names': ('a:X', 'b:Y')}
    assert _api_decl('CLACOTO_API_LEVEL = 3\n') is None
    assert _api_decl('def broken(:\n') is None
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
def _api_repo(tmp_path, level=1, names=('mod_a:NAME_A', 'mod_b:NAME_B')):
    """A git repo on `main` with clacoto_api.py committed at the given level and names."""
    repo = tmp_path / 'repo'
    (repo / 'src' / 'clacoto' / 'clacoto').mkdir(parents=True)
    _git(repo, 'init', '-q')
    _api_write(repo, level, names)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    return repo
def _api_write(repo, level, names):
    """Write the clacoto_api.py declarations into the repo's working tree."""
    spot = repo / 'src' / 'clacoto' / 'clacoto' / 'clacoto_api.py'
    spot.parent.mkdir(parents=True, exist_ok=True)
    tuples = ', '.join(repr(one) for one in names)
    spot.write_text(f'"""API."""\nCLACOTO_API_LEVEL = {level}\n'
                    f'CLACOTO_API_NAMES = ({tuples},)\n', encoding='utf-8')
