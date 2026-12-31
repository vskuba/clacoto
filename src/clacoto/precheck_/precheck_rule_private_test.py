"""Tests for the `private` precheck rule — offline.

Search: private precheck rule tests.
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
from clacoto.precheck_.precheck_rules import PRECHECK_RULES
from clacoto.precheck_.precheck_base_test import _git
from clacoto.precheck_.precheck_rule_private import precheck_rule_private
from clacoto.precheck_.precheck_rule_commits import precheck_rule_commits
import types

def test_private_check_is_registered_and_ordered():
    """`private` is a check of the set: in the order and in the registry, not a stray name."""
    assert 'private' in DEPLOY_PRECHECK_ORDER
    assert dict(PRECHECK_RULES)['private'] is precheck_rule_private
def test_private_check_words_scan_every_tracked_file_not_only_departing(tmp_path, monkeypatch):
    """A denylist word in an untouched tracked file still stops; an untracked one is not tracked."""
    words = tmp_path / 'listed.txt'
    words.write_text('AcmeCorp\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(words))
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'docs').mkdir()
    (repo / 'docs' / 'notes.md').write_text('vendor AcmeCorp\n', encoding='utf-8')
    (repo / 'loose.md').write_text('vendor AcmeCorp\n', encoding='utf-8')
    _git(repo, 'add', 'docs/notes.md')

    found = precheck_rule_private(repo, [])

    assert [one['where'] for one in found] == ['docs/notes.md:1']
    assert found[0]['level'] == DEPLOY_PRECHECK_STOP
    assert 'private word `AcmeCorp`' in found[0]['what']
def test_private_check_words_stop_and_missing_file_note(tmp_path, monkeypatch):
    """A denylist hit stops the deploy; no file — the honest note, and the shapes run anyway."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    spot = tmp_path / 'listed.txt'
    spot.write_text('AcmeCorp\n', encoding='utf-8')
    (tmp_path / 'a.md').write_text('vendor at AcmeCorp on 80.90.110.23\n', encoding='utf-8')

    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(spot))
    found = precheck_rule_private(tmp_path, ['a.md'])
    assert len(found) == 2 and all(one['level'] == DEPLOY_PRECHECK_STOP for one in found)

    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(tmp_path / 'gone.txt'))
    found = precheck_rule_private(tmp_path, ['a.md'])
    assert any(one['what'] == 'skipped: private repository — denylist words do not apply'
               and not one['level'] for one in found)
    assert any('public IPv4' in one['what'] for one in found)
def test_private_check_skips_words_on_a_private_repository(tmp_path, monkeypatch):
    """A private repo exists to hold the names: no word stops, one note, shapes still run."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    spot = tmp_path / 'listed.txt'
    spot.write_text('AcmeCorp\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(spot))
    repo = _private_visibility_repo(tmp_path)
    _git(repo, 'add', 'a.md')
    monkeypatch.setattr(precheck_base, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(precheck_base, 'precheck_base_gh_visibility', lambda base: 'PRIVATE')

    found = precheck_rule_private(repo, ['a.md'])

    assert not any('private word' in one['what'] for one in found)
    assert any(one['what'] == 'skipped: private repository — denylist words do not apply'
               and not one['level'] for one in found)
    assert any('public IPv4' in one['what'] and one['level'] == DEPLOY_PRECHECK_STOP
               for one in found)
def test_private_check_words_stop_on_a_public_repository(tmp_path, monkeypatch):
    """A public repo keeps the denylist check: the word still stops the deploy."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    spot = tmp_path / 'listed.txt'
    spot.write_text('AcmeCorp\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(spot))
    repo = _private_visibility_repo(tmp_path)
    monkeypatch.setattr(precheck_base, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(precheck_base, 'precheck_base_gh_visibility', lambda base: 'PUBLIC')

    found = precheck_rule_private(repo, ['a.md'])

    assert any('private word `AcmeCorp`' in one['what'] and one['level'] == DEPLOY_PRECHECK_STOP
               for one in found)
def test_private_check_gh_unavailable_uses_file_presence_marker(tmp_path, monkeypatch):
    """No gh answer — the denylist file's presence still marks a public repo; absence is private."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    spot = tmp_path / 'listed.txt'
    spot.write_text('AcmeCorp\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(spot))
    repo = _private_visibility_repo(tmp_path)
    asked = []
    monkeypatch.setattr(precheck_base, 'shutil', types.SimpleNamespace(which=lambda name: None))
    monkeypatch.setattr(precheck_base, 'precheck_base_gh_visibility', lambda base: asked.append(base) or 'PUBLIC')

    found = precheck_rule_private(repo, ['a.md'])
    assert any('private word `AcmeCorp`' in one['what'] for one in found)
    assert asked == []

    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(tmp_path / 'gone.txt'))
    found = precheck_rule_private(repo, ['a.md'])
    assert any(one['what'] == 'skipped: private repository — denylist words do not apply'
               and not one['level'] for one in found)
    assert not any('private word' in one['what'] for one in found)
    assert asked == []

    # gh present but unable to answer — the visibility is unknown, never guessed public.
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(spot))
    monkeypatch.setattr(precheck_base, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    asked = []
    monkeypatch.setattr(precheck_base, 'precheck_base_gh_visibility', lambda base: asked.append(base) or None)
    found = precheck_rule_private(repo, ['a.md'])
    assert asked == [repo, repo, repo]  # the first ask plus two retries
    assert any(one['level'] == DEPLOY_PRECHECK_STOP
               and one['what'] == 'the visibility of the repository is unknown: '
                                   'GitHub did not answer' for one in found)
    assert not any('private word' in one['what'] for one in found)

    # Under the test command the same silence is a note, not a stop.
    monkeypatch.setenv('CLACOTO_TESTS_TRIGGER', 'deploy_tests')
    asked = []
    monkeypatch.setattr(precheck_base, 'precheck_base_gh_visibility', lambda base: asked.append(base) or None)
    precheck_base.PRECHECK_VISIBILITY_CACHE.clear()
    found = precheck_rule_private(repo, ['a.md'])
    assert any(one['level'] == '' and one['what'] == 'not checked: GitHub did not answer'
               for one in found)
    assert not any(one['level'] == DEPLOY_PRECHECK_STOP for one in found)
def test_a_redirected_origin_is_still_asked_by_its_github_name(tmp_path, monkeypatch):
    """A joint check points the URL at a local folder: the repository stays the GitHub one."""
    repo, url = tmp_path / 'repo', 'https://github.com/someone/closed'
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    subprocess.run(['git', '-C', str(repo), 'remote', 'add', 'origin', url], check=True)
    monkeypatch.setenv('GIT_CONFIG_COUNT', '1')
    monkeypatch.setenv('GIT_CONFIG_KEY_0', f'url.{tmp_path.as_uri()}.insteadOf')
    monkeypatch.setenv('GIT_CONFIG_VALUE_0', url)
    got = subprocess.run(['git', '-C', str(repo), 'remote', 'get-url', 'origin'],
                         check=True, capture_output=True, text=True).stdout
    assert 'github.com' not in got
    monkeypatch.setattr(precheck_base.shutil, 'which', lambda name: '/bin/true')
    real, asked = subprocess.run, []

    def run(argv, **kw):
        if argv[0] != 'gh':
            return real(argv, **kw)
        asked.append(argv)
        return subprocess.CompletedProcess(argv, 0, '{"visibility": "PRIVATE"}', '')

    monkeypatch.setattr(precheck_base.subprocess, 'run', run)
    precheck_base.PRECHECK_VISIBILITY_CACHE.clear()
    assert precheck_base.precheck_base_visibility(repo, {'present': True}) == 'private'
    assert asked and url in asked[0]


def test_private_and_commits_share_one_gh_visibility_call(tmp_path, monkeypatch):
    """`private` and `commits` in one run ask gh once: the visibility answer is cached."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    words = tmp_path / 'words.txt'
    words.write_text('AcmeCorp\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(words))
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    _git(repo, 'remote', 'set-url', 'origin', 'https://github.com/o/r.git')
    _commit(repo, 'deploy_: subject')
    asked = []
    monkeypatch.setattr(precheck_base, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(precheck_base, 'precheck_base_gh_visibility', lambda base: asked.append(base) or 'PUBLIC')

    precheck_rule_private(repo, [])
    precheck_rule_commits(repo, going=None)

    assert len(asked) == 1
def _private_visibility_repo(tmp_path):
    """A github.com-remote repo with one departing file; gh is mocked, never called for real."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    _git(repo, 'remote', 'add', 'origin', 'https://github.com/o/r.git')
    (repo / 'a.md').write_text('vendor AcmeCorp on 80.90.110.23\n', encoding='utf-8')
    return repo
def _commits_repo(tmp_path, first_author='t@users.noreply.github.com'):
    """A repo with a bare origin and one pushed commit on main; the ahead set starts empty."""
    bare = tmp_path / 'origin.git'
    _git(tmp_path, 'init', '-q', '--bare', str(bare))
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    _git(repo, 'remote', 'add', 'origin', str(bare))
    _commit(repo, 'init', author=first_author)
    _git(repo, 'push', '-q', 'origin', 'main')
    return repo
def _commit(repo, subject, body='', author='t@users.noreply.github.com', committer=None,
            blank=True):
    """One commit with a chosen identity (env GIT_AUTHOR_*/GIT_COMMITTER_*), offline."""
    spot = repo / 'f.txt'
    spot.write_text(spot.read_text(encoding='utf-8') + subject + '\n'
                    if spot.exists() else subject + '\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    message = subject + (('\n\n' if blank else '\n') + body if body else '')
    env = dict(os.environ, GIT_AUTHOR_NAME='T', GIT_AUTHOR_EMAIL=author,
               GIT_COMMITTER_NAME='T', GIT_COMMITTER_EMAIL=committer or author)
    _git(repo, 'commit', '-qm', message, env=env)
