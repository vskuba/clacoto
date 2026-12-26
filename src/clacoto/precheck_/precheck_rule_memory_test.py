"""Tests for the `memory` precheck rule — offline.

Search: memory precheck rule tests.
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
from clacoto.precheck_.precheck_rule_memory import precheck_rule_memory
from clacoto.precheck_ import precheck_rule_memory as rule_mod
from clacoto.precheck_.precheck_rule_memory import _memory_limit_mib

def test_memory_look_when_the_peak_eats_the_cap(tmp_path, monkeypatch):
    """Below 85 % of the configured cap the line is clean; above it — one `look`, never a stop.

    Search: suite memory precheck look, headroom 85 percent of cap, memory max parse.
    """
    main = tmp_path / 'repo'
    monkeypatch.setattr(rule_mod, 'config_root_main_root', lambda path: main)
    monkeypatch.setattr(rule_mod, 'deploy_integrate_profile',
                        lambda root: {'test': 'systemd-run -p MemoryMax=3G python -m pytest'})
    events = [{'kind': 'tests.memory', 't': 1.0, 'cwd': str(main),
               'payload': {'repo': 'repo', 'suite': 'full', 'total_mib': 2700.0}}]
    monkeypatch.setattr(rule_mod, 'clacoto_journal_events', lambda kind: events)
    events[0]['payload']['total_mib'] = 2700.0             # 88 % of 3072 MiB — the wall is close
    found = precheck_rule_memory(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_LOOK and '88%' in found[0]['what']

    events[0]['payload']['total_mib'] = 2000.0             # 65 % — headroom enough, the line is clean
    assert precheck_rule_memory(tmp_path, []) == []

    monkeypatch.setattr(rule_mod, 'deploy_integrate_profile', lambda root: {'test': 'python -m pytest'})
    assert precheck_rule_memory(tmp_path, []) == []            # 65 % of the shared 3072 MiB cap
    monkeypatch.setenv('CLACOTO_TESTS_MEMORY_LIMIT_MB', '1024')
    events[0]['payload']['total_mib'] = 900.0
    found = precheck_rule_memory(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_LOOK
    assert '1024 MiB cap' in found[0]['what']
def test_memory_note_when_the_journal_has_nothing_to_say(tmp_path, monkeypatch):
    """A partial run is not the suite; a foreign repo is not this repo; an era that summed
    nothing says so; the last full record of this repo wins over older noise.

    Search: no full-suite memory record note, partial run skipped, legacy peak fallback.
    """
    main = tmp_path / 'repo'
    monkeypatch.setattr(rule_mod, 'config_root_main_root', lambda path: main)
    monkeypatch.setattr(rule_mod, 'deploy_integrate_profile',
                        lambda root: {'test': 'systemd-run -p MemoryMax=3G python -m pytest'})
    monkeypatch.setattr(rule_mod, 'clacoto_journal_events', lambda kind: [
        {'kind': 'tests.memory', 't': 1.0, 'payload': {'repo': 'repo', 'suite': 'partial',
                                                       'total_mib': 3000.0}}])
    found = precheck_rule_memory(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == '' and 'no full-suite memory record' in found[0]['what']

    monkeypatch.setattr(rule_mod, 'clacoto_journal_events', lambda kind: [
        {'kind': 'tests.memory', 't': 1.0, 'payload': {'repo': 'repo', 'suite': 'full',
                                                       'total_mib': 2700.0}},
        {'kind': 'tests.memory', 't': 2.0, 'payload': {'repo': 'other', 'suite': 'full',
                                                       'total_mib': 3000.0}},
        {'kind': 'tests.memory', 't': 3.0, 'payload': {'repo': 'repo', 'suite': 'partial',
                                                       'total_mib': 3000.0}}])
    found = precheck_rule_memory(tmp_path, [])                     # the foreign repo and the partial skip out
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_LOOK

    monkeypatch.setattr(rule_mod, 'clacoto_journal_events', lambda kind: [
        {'kind': 'tests.memory', 't': 1.0, 'payload': {'repo': 'repo', 'peak': 2700.0}}])
    found = precheck_rule_memory(tmp_path, [])                     # older era: one worker's peak, with a note
    assert len(found) == 2 and found[0]['level'] == '' and found[1]['level'] == DEPLOY_PRECHECK_LOOK
def test_memory_cap_reads_the_repository_need_when_the_command_has_none(tmp_path, monkeypatch):
    """A repo's [tool.clacoto.tests] memory_mib sets the headroom when neither env nor setting beats it."""
    main = tmp_path / 'repo'
    main.mkdir()
    (main / 'pyproject.toml').write_text('[tool.clacoto.tests]\nmemory_mib = 4096\n',
                                         encoding='utf-8')
    monkeypatch.setattr(rule_mod, 'config_root_main_root', lambda path: main)
    monkeypatch.setattr(rule_mod, 'deploy_integrate_profile', lambda root: {'test': 'python -m pytest'})
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    monkeypatch.delenv('CLACOTO_TESTS_MEMORY_LIMIT_MB', raising=False)
    monkeypatch.setattr(rule_mod, 'clacoto_journal_events', lambda kind: [
        {'kind': 'tests.memory', 't': 1.0, 'payload': {'repo': 'repo', 'suite': 'full',
                                                       'total_mib': 3000.0}}])

    assert precheck_rule_memory(main, []) == []                 # 73% of the repo's 4096 MiB
    monkeypatch.setenv('CLACOTO_TESTS_MEMORY_LIMIT_MB', '3072')
    found = precheck_rule_memory(main, [])
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_LOOK
    assert '3072 MiB cap' in found[0]['what']
def test_memory_limit_parsed_from_the_test_command():
    """`MemoryMax` in systemd's own spellings — bare bytes and K/M/G suffixes — all land in MiB."""
    assert _memory_limit_mib('-p MemoryMax=3G') == 3072.0
    assert _memory_limit_mib('MemoryMax=512M') == 512.0
    assert _memory_limit_mib('MemoryMax=1048576') == 1.0
    assert _memory_limit_mib('MemoryMax=2048K') == 2.0
    assert _memory_limit_mib('python -m pytest') == 0.0
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
