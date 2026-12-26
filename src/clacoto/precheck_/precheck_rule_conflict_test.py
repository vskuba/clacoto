"""Tests for the `conflict` precheck rule — offline.

Search: conflict precheck rule tests.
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
from clacoto.precheck_.precheck_rule_conflict import precheck_rule_conflict
from clacoto.precheck_ import precheck_rule_conflict as rule_mod

def test_conflict_check_is_registered_after_smoke():
    """`conflict` is a check of the set: after `smoke` in the order and in the registry."""
    assert DEPLOY_PRECHECK_ORDER.index('conflict') == DEPLOY_PRECHECK_ORDER.index('smoke') + 1
    assert DEPLOY_PRECHECK_ORDER.index('private') == DEPLOY_PRECHECK_ORDER.index('conflict') + 1
    assert dict(PRECHECK_RULES)['conflict'] is precheck_rule_conflict
def test_conflict_check_reads_every_departing_text(tmp_path, monkeypatch):
    """⚠ Not the code filter: a marker in a `.html` deploys as broken as one in a `.py`, and
    the `going` list built for the code checks does not carry it."""
    repo = _scope_repo(tmp_path)
    seen = []

    def fake(base, files=None):
        seen.append(files)
        return []

    monkeypatch.setattr(rule_mod, 'deploy_conflict_findings', fake)
    monkeypatch.setattr(precheck_base, 'precheck_base_changed', lambda base, suffixes=('.py',): ['tpl/page.html'])

    precheck_rule_conflict(repo, ['notes.py'])

    assert seen == [['tpl/page.html']]
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr


def _scope_repo(tmp_path, *, depends_on_layer: bool = False):
    """A repository for the scope tests: a standalone one, or one naming the layer.

    Both carry the shape that got a standalone project held: a `conftest.py` without the
    isolation plugin and a test file — which is precisely what `isolation` stops on. The
    dependency line is the only difference between the two, so a finding that moves between
    them can only come from the predicate.
    """
    repo = tmp_path / f'{"attached" if depends_on_layer else "standalone"}-repo'
    (repo / 'src').mkdir(parents=True, exist_ok=True)
    (repo / 'src' / 'notes.py').write_text('"""The notes: kept."""\n\nVALUE = 1\n',
                                           encoding='utf-8')
    (repo / 'src' / 'notes_test.py').write_text('def test_value():\n    assert 1\n',
                                                encoding='utf-8')
    (repo / 'conftest.py').write_text('# no plugin adopted here\n', encoding='utf-8')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "notes-app"\ndependencies = ['
        + ('"clacoto>=0.1.0"' if depends_on_layer else '"fastapi>=0.110"')
        + ']\n', encoding='utf-8')
    return repo
