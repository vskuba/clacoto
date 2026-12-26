"""Tests for the `cyrillic` precheck rule — offline.

Search: cyrillic precheck rule tests.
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
from clacoto.precheck_.precheck_rule_cyrillic import precheck_rule_cyrillic
from clacoto.precheck_ import precheck_rule_cyrillic as rule_mod

def test_cyrillic_check_a_moved_line_keeps_its_debt_advisory(tmp_path, monkeypatch):
    """A Cyrillic key on a line that only moved — the two functions swapped, the key line
    carried over untouched — keeps its old debt at `look`, the move-aware reading the
    `lint` check gives its own findings."""
    src = tmp_path / 'src'
    src.mkdir()
    (src / 'notes.py').write_text(_notes_module('keep'), encoding='utf-8')

    _git(tmp_path, 'init', '-q')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    (src / 'notes.py').write_text(_notes_module('load'), encoding='utf-8')

    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_SRCS', ('src',))

    found = precheck_rule_cyrillic(tmp_path, ['src/notes.py'])

    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_LOOK
    assert 'текст' in found[0]['what']  # cyrillic-key: the detector's test word
def test_cyrillic_check_a_new_file_owes_the_whole(tmp_path, monkeypatch):
    """A file git has never seen owes every line: its Cyrillic key stops the deploy."""
    src = tmp_path / 'src'
    src.mkdir()
    (src / 'fresh.py').write_text(_notes_module('keep'), encoding='utf-8')

    _git(tmp_path, 'init', '-q')

    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_SRCS', ('src',))

    found = precheck_rule_cyrillic(tmp_path, ['src/fresh.py'])

    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_STOP
    assert 'текст' in found[0]['what']  # cyrillic-key: the detector's test word
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
def _notes_module(lead: str) -> str:
    """The notes module with `lead` first: the same two functions, the order swapped —
    the key line rides along untouched."""
    blocks = {
        'keep': '''def notes_keep() -> dict:
    """Keeps the notes."""
    return {'текст': ''}''',  # cyrillic-key: the detector's test word in the fixture
        'load': '''def notes_load() -> dict:
    """Loads the notes."""
    return {}''',
    }
    other = 'load' if lead == 'keep' else 'keep'

    return ('"""Notes: keeps them.\n\nSearch: notes keep.\n"""\n\n\n'
            f'{blocks[lead]}\n\n\n{blocks[other]}\n')
