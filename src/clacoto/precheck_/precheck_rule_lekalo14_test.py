"""Tests for the `lekalo14` precheck rule — offline.

Search: lekalo14 precheck rule tests.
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
from clacoto.precheck_.precheck_rule_lekalo14 import precheck_rule_lekalo14
import shutil

def test_lekalo14_check_skips_without_the_folder(tmp_path):
    """A tree without `.lekalo14` — a note, not a finding and not a crash."""
    found = precheck_rule_lekalo14(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == '' and 'skipped' in found[0]['what']
def test_lekalo14_check_stops_when_the_folder_was_deleted(tmp_path):
    """A `.lekalo14` that stood on the base and is gone now stops: silence is no pass."""
    repo = _lekalo14_repo(tmp_path)
    shutil.rmtree(repo / '.lekalo14')
    found = deploy_precheck(repo, only=('lekalo14',), base='main')
    assert [one['what'] for one in found if one['level'] == 'stop'] \
        == ['the folder with the rules is gone: put it back']
def test_lekalo14_check_is_not_replaced_by_a_folder_of_the_project(tmp_path, monkeypatch):
    """A package `lekalo14` inside the judged repository never answers for the checker."""
    repo = _lekalo14_repo(tmp_path)
    fake = repo / 'lekalo14'
    fake.mkdir()
    (fake / '__init__.py').write_text('', encoding='utf-8')
    (fake / 'cli.py').write_text('def main():\n    return 0\n', encoding='utf-8')
    monkeypatch.setenv('PYTHONPATH', str(repo))
    found = deploy_precheck(repo, only=('lekalo14',), base='main')
    assert any('stands in place of the installed lekalo14' in one['what']
               for one in found if one['level'] == 'stop')
def test_lekalo14_check_reports_a_planted_fault(tmp_path):
    """A pattern fault in a minimal declared repository stops the land with file and line."""
    repo = _lekalo14_repo(tmp_path)
    found = deploy_precheck(repo, only=('lekalo14',), base='main')
    stops = [one for one in found if one['level'] == 'stop']

    assert len(stops) == 1 and stops[0]['check'] == 'lekalo14'
    assert stops[0]['where'] == 'note.txt:1'
    assert stops[0]['what'] == 'ok: add the line'
def _lekalo14_repo(tmp_path):
    """A repository on `main` whose one text file lacks the line its pattern demands."""
    repo = tmp_path / 'repo'
    folder = repo / '.lekalo14'
    folder.mkdir(parents=True)
    (folder / 'project.yaml').write_text('format: 1\n', encoding='utf-8')
    (folder / 'patterns.yaml').write_text(
        'other:\n  description: Every text file\n  files: "**/*.txt"\n'
        '  text:\n    contain: "ok"\n', encoding='utf-8')
    (repo / 'note.txt').write_text('bad\n', encoding='utf-8')
    _git(repo, 'init', '-q')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base with a pattern fault')
    return repo
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
