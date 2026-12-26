"""Tests for the `docs` precheck rule — offline.

Search: docs precheck rule tests.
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
from clacoto.precheck_.precheck_rule_docs import precheck_rule_docs
import clacoto.docs_.docs_blocks as db
from clacoto.docs_.docs_about import DOCS_ABOUT_TOOLS_MANIFEST

def test_docs_check_is_registered_and_ordered():
    """`docs` is a check of the set: after `env` and `alias` in the order and in the registry."""
    assert DEPLOY_PRECHECK_ORDER.index('docs') == DEPLOY_PRECHECK_ORDER.index('alias') + 1
    assert DEPLOY_PRECHECK_ORDER.index('alias') == DEPLOY_PRECHECK_ORDER.index('env') + 1
    assert dict(PRECHECK_RULES)['docs'] is precheck_rule_docs
def test_docs_check_skips_without_registered_blocks(tmp_path):
    """A tree with no registered docs file — a note, not a finding and not a crash."""
    found = precheck_rule_docs(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == ''
    assert 'skipped' in found[0]['what']
def test_docs_check_passes_after_regenerate(tmp_path):
    """A regenerated tree — every block matches its renderer, the check is empty."""
    _docs_layer(tmp_path)
    db.docs_blocks_regenerate(tmp_path)
    assert precheck_rule_docs(tmp_path, []) == []
def test_docs_check_reads_the_tools_figures_from_the_committed_manifest(tmp_path, monkeypatch):
    """The precheck's drift check uses the same manifest source, with or without clacoto_tools."""
    _docs_layer(tmp_path)
    db.docs_blocks_regenerate(tmp_path)
    monkeypatch.setattr('importlib.util.find_spec', lambda name: None)
    assert precheck_rule_docs(tmp_path, []) == []
    (tmp_path / DOCS_ABOUT_TOOLS_MANIFEST).unlink()
    stops = [one for one in precheck_rule_docs(tmp_path, []) if one['level'] == 'stop']
    assert any('clacoto_tools.json' in one['what'] for one in stops)
def test_docs_check_reports_a_drifted_block(tmp_path):
    """A page added after the regenerate drifts the TOC block; the finding names the fix."""
    _docs_layer(tmp_path)
    db.docs_blocks_regenerate(tmp_path)
    (tmp_path / 'docs' / 'rule').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'docs' / 'rule' / 'extra.md').write_text('# An extra page\n', encoding='utf-8')
    found = precheck_rule_docs(tmp_path, [])
    assert [one['where'] for one in found] == ['docs/readme.md']
    assert found[0]['check'] == 'docs' and found[0]['level'] == 'stop'
    assert 'python -m clacoto.docs_.docs_blocks --docs' in found[0]['what']
def test_docs_check_reports_a_missing_marker(tmp_path):
    """A registered docs file without the block's markers stops the deploy."""
    _docs_layer(tmp_path)
    (tmp_path / 'docs').mkdir(exist_ok=True)
    (tmp_path / 'docs' / 'readme.md').write_text('# Docs\n\nNo markers.\n', encoding='utf-8')
    found = precheck_rule_docs(tmp_path, [])
    assert any(one['level'] == 'stop' and one['where'] == 'docs/readme.md' for one in found)
def test_docs_check_stops_on_a_wrong_stated_count(tmp_path):
    """A prose file stating a package count the tree disagrees with stops the docs check."""
    _docs_layer(tmp_path)
    db.docs_blocks_regenerate(tmp_path)
    (tmp_path / 'README.md').write_text('# Layer\n\nthe 999 packages flat under src/clacoto/\n', encoding='utf-8')
    found = precheck_rule_docs(tmp_path, [])
    stops = [one for one in found if one['level'] == 'stop']
    assert [one['where'] for one in stops] == ['README.md']
    assert 'the tree holds' in stops[0]['what']
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
def _docs_layer(root):
    """Mark a temp tree as the layer itself, the only tree the registered docs blocks apply to."""
    mark = root / db.DOCS_BLOCKS_LAYER_MARK
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text('', encoding='utf-8')
    manifest = root / DOCS_ABOUT_TOOLS_MANIFEST
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({
        'distribution': 'clacoto-tools', 'version': '1.0.0', 'revision': 'test',
        'namespaces': ['demo_'],
    }), encoding='utf-8')
    # the prose docs state the tree's own package count, so the docs check stays clean
    count = db.docs_about_package_count(root)
    (root / 'docs' / 'guide').mkdir(parents=True, exist_ok=True)
    (root / 'README.md').write_text(
        f'# Layer\n\n├── src/clacoto/  the single importable package: the {count} packages flat under it\n',
        encoding='utf-8')
    (root / 'docs' / 'guide' / 'clacoto.md').write_text(
        f'| site-packages/clacoto/ | the single importable package: the {count} packages flat under it |\n',
        encoding='utf-8')
