"""Tests for the `commits` precheck rule — offline.

Search: commits precheck rule tests.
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
from clacoto.precheck_.precheck_rule_commits import precheck_rule_commits
import types

def test_commits_check_is_registered_and_ordered():
    """`commits` is a check of the set: in the order and in the registry, not a stray name."""
    assert 'commits' in DEPLOY_PRECHECK_ORDER
    assert dict(PRECHECK_RULES)['commits'] is precheck_rule_commits
def test_commits_no_upstream_is_a_note(tmp_path, monkeypatch):
    """No origin/<branch> ref — a skip note, not a finding; a detached HEAD likewise."""
    _words_absent(tmp_path, monkeypatch)
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    _commit(repo, 'init')

    [note] = precheck_rule_commits(repo, going=None)
    assert note['check'] == 'commits' and note['level'] == ''
    assert 'no upstream origin/main' in note['what']

    _git(repo, 'checkout', '-q', '--detach')
    [note] = precheck_rule_commits(repo, going=None)
    assert note['level'] == '' and 'detached HEAD' in note['what']
def test_commits_clean_ahead_passes(tmp_path, monkeypatch):
    """A noreply identity, an English short subject, a blank line before the body — no findings."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    _commit(repo, 'deploy_: add the commits check', body='Why: the gate must see the author.')

    assert precheck_rule_commits(repo, going=[]) == []
def test_commits_only_ahead_of_upstream_is_judged(tmp_path, monkeypatch):
    """The pushed commit may carry any identity: only origin/<branch>..HEAD deploys."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path, first_author='old@example.com')
    _commit(repo, 'deploy_: clean subject')

    assert precheck_rule_commits(repo, going=None) == []
def test_commits_public_via_gh_stops_non_noreply(tmp_path, monkeypatch):
    """gh says PUBLIC on a github.com remote — a real-domain author stops, committer too."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    _git(repo, 'remote', 'set-url', 'origin', 'https://github.com/o/r.git')
    _commit(repo, 'deploy_: subject', author='dev@example.com', committer='ci@example.com')
    monkeypatch.setattr(precheck_base, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(precheck_base, 'precheck_base_gh_visibility', lambda base: 'PUBLIC')

    found = precheck_rule_commits(repo, going=None)
    assert len(found) == 2 and all(one['level'] == DEPLOY_PRECHECK_STOP for one in found)
    assert 'author e-mail `dev@example.com`' in found[0]['what']
    assert 'committer e-mail `ci@example.com`' in found[1]['what']
    assert all('noreply' in one['what'] for one in found)
def test_commits_private_visibility_keeps_real_domain(tmp_path, monkeypatch):
    """gh says PRIVATE — a real-domain address is legal; the noreply rule stays off."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    _git(repo, 'remote', 'set-url', 'origin', 'https://github.com/o/r.git')
    _commit(repo, 'deploy_: subject', author='dev@example.com')
    monkeypatch.setattr(precheck_base, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(precheck_base, 'precheck_base_gh_visibility', lambda base: 'PRIVATE')

    assert precheck_rule_commits(repo, going=None) == []
def test_commits_public_marker_without_gh(tmp_path, monkeypatch):
    """No gh answer — the denylist file's presence is the public marker the private check lives by."""
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    words = tmp_path / 'words.txt'
    words.write_text('SomeBrand\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(words))
    repo = _commits_repo(tmp_path)                     # a local-path remote: no github.com
    _commit(repo, 'deploy_: subject', author='dev@example.com',
            committer='t@users.noreply.github.com')
    monkeypatch.setattr(precheck_base, 'shutil', types.SimpleNamespace(which=lambda name: None))

    found = precheck_rule_commits(repo, going=None)
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_STOP
    assert 'not a GitHub noreply' in found[0]['what']

    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(tmp_path / 'gone.txt'))
    assert precheck_rule_commits(repo, going=None) == []   # no marker — not public
def test_commits_denylisted_address_stops_on_any_repo(tmp_path, monkeypatch):
    """A denylist word or regex in the address stops even on a private repository."""
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    words = tmp_path / 'words.txt'
    words.write_text('secretcorp\n/@corp\\.example/\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(words))
    repo = _commits_repo(tmp_path)
    _git(repo, 'remote', 'set-url', 'origin', 'https://github.com/o/r.git')
    _commit(repo, 'deploy_: subject', author='boss@secretcorp.com',
            committer='t@users.noreply.github.com')
    _commit(repo, 'deploy_: another', author='dev@corp.example',
            committer='t@users.noreply.github.com')
    monkeypatch.setattr(precheck_base, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(precheck_base, 'precheck_base_gh_visibility', lambda base: 'PRIVATE')

    found = precheck_rule_commits(repo, going=None)
    assert len(found) == 2 and all(one['level'] == DEPLOY_PRECHECK_STOP for one in found)
    assert any('private word `secretcorp`' in one['what'] for one in found)
    assert any('private pattern' in one['what'] for one in found)
def test_commits_shape_is_look_not_stop(tmp_path, monkeypatch):
    """Cyrillic subject, over 72 chars, no blank line before the body — three looks, zero stops."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    # A Cyrillic subject spelled by escapes ("pravka modulya"): the test file itself stays clean.
    _commit(repo, '\u041f\u0440\u0430\u0432\u043a\u0430 \u043c\u043e\u0434\u0443\u043b\u044f')
    _commit(repo, 'deploy_: ' + 'long ' * 20)
    _commit(repo, 'deploy_: subject', body='glued', blank=False)

    found = precheck_rule_commits(repo, going=None)
    assert len(found) == 3 and all(one['level'] == DEPLOY_PRECHECK_LOOK for one in found)
    assert deploy_precheck_stopped(found) == 0
    assert any('Cyrillic' in one['what'] for one in found)
    assert any('over 72' in one['what'] for one in found)
    assert any('no blank line' in one['what'] for one in found)
def test_commits_required_trailer(tmp_path, monkeypatch):
    """A configured trailer missing — stop; present in the body — quiet; unset — no check."""
    _words_absent(tmp_path, monkeypatch)
    repo = _commits_repo(tmp_path)
    _commit(repo, 'deploy_: subject', body='Co-Authored-By: Bot <bot@users.noreply.github.com>')
    _commit(repo, 'deploy_: another')

    monkeypatch.setenv('CLACOTO_COMMIT_TRAILER', 'Co-Authored-By:')
    found = precheck_rule_commits(repo, going=None)
    assert len(found) == 1 and found[0]['level'] == DEPLOY_PRECHECK_STOP
    assert 'required trailer `Co-Authored-By:` missing' in found[0]['what']

    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER')
    assert precheck_rule_commits(repo, going=None) == []
def test_commits_visibility_asked_once_per_run(tmp_path, monkeypatch):
    """Three commits ahead — one gh call: the visibility answer is cached for the run."""
    _words_absent(tmp_path, monkeypatch)
    monkeypatch.delenv('CLACOTO_COMMIT_TRAILER', raising=False)
    repo = _commits_repo(tmp_path)
    _git(repo, 'remote', 'set-url', 'origin', 'https://github.com/o/r.git')
    for i in range(3):
        _commit(repo, f'deploy_: subject {i}')
    asked = []
    monkeypatch.setattr(precheck_base, 'shutil', types.SimpleNamespace(which=lambda name: '/usr/bin/gh'))
    monkeypatch.setattr(precheck_base, 'precheck_base_gh_visibility', lambda base: asked.append(base) or 'PUBLIC')

    precheck_rule_commits(repo, going=None)
    assert len(asked) == 1
def test_gh_visibility_parses_and_falls_back(monkeypatch):
    """PUBLIC json — the answer; a failed call or broken json — None, the marker takes over."""
    def stub(stdout, code):
        return types.SimpleNamespace(
            run=lambda *a, **kw: types.SimpleNamespace(stdout=stdout, stderr='', returncode=code),
            TimeoutExpired=subprocess.TimeoutExpired)

    monkeypatch.setattr(precheck_base, 'subprocess', stub('{"visibility": "PUBLIC"}', 0))
    assert precheck_base.precheck_base_gh_visibility(Path('.')) == 'PUBLIC'

    monkeypatch.setattr(precheck_base, 'subprocess', stub('', 1))
    assert precheck_base.precheck_base_gh_visibility(Path('.')) is None

    monkeypatch.setattr(precheck_base, 'subprocess', stub('not json', 0))
    assert precheck_base.precheck_base_gh_visibility(Path('.')) is None
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
def _words_absent(tmp_path, monkeypatch):
    """Point the denylist at a missing file: the machine's own list must not leak into a test."""
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(tmp_path / 'no-words.txt'))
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
