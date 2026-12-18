"""Tests for `deploy_plugin`: the manifest half (parse, name agreement, hook wiring, orphans,
skill frontmatter, version bump) and the machine half (the installed copy is not a stale commit).

The fixtures are synthetic plugin repos built on `tmp_path` — a few plain files, no git except
where the staleness compare needs real commits. Each test breaks exactly one rule and checks the
finding that comes back: a `stop` for what breaks the plugin, a `look` for the guesses, a note
for what the check could not compare.
"""
import json
import subprocess

from pathlib import Path

from clacoto.deploy_.deploy_plugin import (deploy_plugin_installed_stale, deploy_plugin_manifest_check)

MARKETPLACE_JSON = {'name': 'demo', 'plugins': [{'name': 'demo', 'source': './'}]}
HOOKS_JSON = {'hooks': {'PreToolUse': [{'matcher': '*', 'hooks': [
    {'type': 'command', 'command': '${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh', 'args': ['pre-write']},
    {'type': 'command', 'command': 'bash ${CLAUDE_PLUGIN_ROOT}/scripts/wire.py', 'args': ['hooks/gate.py']}]}]}}
SKILL_MD = '---\nname: demo\ndescription: A demo skill.\n---\n\n# Demo\n'


def test_manifest_clean_repo_has_no_findings(tmp_path):
    """A well-formed plugin repo: no stop and no look — the notes are optional or absent."""
    _plugin_repo(tmp_path)
    found = deploy_plugin_manifest_check(tmp_path)
    assert not [f for f in found if f['level']]


def test_version_agreement_between_pyproject_and_manifest_is_clean(tmp_path):
    """One semver per repo: equal declarations in pyproject and plugin.json raise nothing."""
    _plugin_repo(tmp_path, version='0.1.0')
    _write(tmp_path / 'pyproject.toml', '[project]\nname = "demo"\nversion = "0.1.0"\n')
    found = deploy_plugin_manifest_check(tmp_path)
    assert not [f for f in found if 'differs from pyproject' in f['what']]


def test_version_difference_between_pyproject_and_manifest_is_a_stop(tmp_path):
    """A manifest version that differs from pyproject is a stop naming both numbers."""
    _plugin_repo(tmp_path, version='0.1.0')
    _write(tmp_path / 'pyproject.toml', '[project]\nname = "demo"\nversion = "0.2.0"\n')
    found = deploy_plugin_manifest_check(tmp_path)
    stops = [f for f in found if f['level'] == 'stop' and 'differs from pyproject' in f['what']]
    assert len(stops) == 1
    assert '0.1.0' in stops[0]['what'] and '0.2.0' in stops[0]['what']


def test_version_agreement_skipped_when_only_one_place_declares(tmp_path):
    """A manifest without a version (or a repo without pyproject) is not compared."""
    _plugin_repo(tmp_path)                                  # no manifest version
    _write(tmp_path / 'pyproject.toml', '[project]\nname = "demo"\nversion = "0.2.0"\n')
    assert not [f for f in deploy_plugin_manifest_check(tmp_path)
                if 'differs from pyproject' in f['what']]
    _plugin_repo(tmp_path, version='0.1.0')                 # manifest version, no pyproject
    (tmp_path / 'pyproject.toml').unlink()
    assert not [f for f in deploy_plugin_manifest_check(tmp_path)
                if 'differs from pyproject' in f['what']]


def test_missing_plugin_json_is_a_note(tmp_path):
    """No `.claude-plugin/plugin.json` at all: one note, the check does not apply."""
    found = deploy_plugin_manifest_check(tmp_path)
    assert len(found) == 1 and found[0]['level'] == '' and 'plugin.json' in found[0]['what']


def test_broken_plugin_json_is_a_stop(tmp_path):
    """A plugin.json that does not parse: a stop naming the file."""
    (tmp_path / '.claude-plugin').mkdir(parents=True)
    (tmp_path / '.claude-plugin' / 'plugin.json').write_text('{oops', encoding='utf-8')
    found = deploy_plugin_manifest_check(tmp_path)
    assert any(f['level'] == 'stop' and 'plugin.json' in f['where'] for f in found)


def test_name_mismatch_with_marketplace_is_a_stop(tmp_path):
    """The marketplace serves a different name than the plugin declares: a stop."""
    _plugin_repo(tmp_path)
    _write(tmp_path / '.claude-plugin' / 'marketplace.json',
           json.dumps({'name': 'demo', 'plugins': [{'name': 'other', 'source': './'}]}))
    found = deploy_plugin_manifest_check(tmp_path)
    assert any(f['level'] == 'stop' and 'marketplace.json' in f['where'] for f in found)


def test_root_source_marketplace_takes_the_plugin_name(tmp_path):
    """A marketplace whose only root-served entry carries the plugin name under it: no findings."""
    _plugin_repo(tmp_path)
    _write(tmp_path / '.claude-plugin' / 'marketplace.json',
           json.dumps({'name': 'demo-market', 'plugins': [{'name': 'demo', 'source': './'}]}))
    found = deploy_plugin_manifest_check(tmp_path)
    assert not [f for f in found if f['level']]


def test_hook_entry_pointing_at_a_missing_file_is_a_stop(tmp_path):
    """A command and an arg that name files under the plugin root: each missing one is a stop."""
    _plugin_repo(tmp_path)
    _write(tmp_path / 'hooks' / 'hooks.json', json.dumps({'hooks': {'PreToolUse': [{'hooks': [
        {'type': 'command', 'command': '${CLAUDE_PLUGIN_ROOT}/hooks/gone.sh'},
        {'type': 'command', 'command': 'bash ${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh',
         'args': ['hooks/missing_gate.py']}]}]}}))
    found = deploy_plugin_manifest_check(tmp_path)
    stops = [f for f in found if f['level'] == 'stop']
    assert any('hooks/gone.sh' in f['what'] for f in stops)
    assert any('hooks/missing_gate.py' in f['what'] for f in stops)


def test_orphan_hook_file_is_a_look_and_wiring_clears_it(tmp_path):
    """An entry-looking hook file nothing names: a look; named by a script under scripts/: none."""
    _plugin_repo(tmp_path)
    _write(tmp_path / 'hooks' / 'extra_hook.py',
           '#!/usr/bin/env python3\nif __name__ == "__main__":\n    pass\n')
    assert any(f['level'] == 'look' and 'extra_hook.py' in f['where']
               for f in deploy_plugin_manifest_check(tmp_path))
    _write(tmp_path / 'scripts' / 'wire.py', '# references extra_hook.py in a dispatch table\n')
    assert not [f for f in deploy_plugin_manifest_check(tmp_path) if f['level']]


def test_skill_without_description_is_a_stop(tmp_path):
    """A SKILL.md whose frontmatter lacks `description`: a stop, the menu shows it blank."""
    _plugin_repo(tmp_path)
    _write(tmp_path / 'skills' / 'demo' / 'SKILL.md', '---\nname: demo\n---\n\n# Demo\n')
    found = deploy_plugin_manifest_check(tmp_path)
    assert any(f['level'] == 'stop' and 'SKILL.md' in f['where'] for f in found)


def test_skill_without_frontmatter_block_is_a_stop(tmp_path):
    """A SKILL.md with no `---` block at all: a stop, name and description are unreadable."""
    _plugin_repo(tmp_path)
    _write(tmp_path / 'skills' / 'demo' / 'SKILL.md', '# Demo\n\nNo frontmatter here.\n')
    found = deploy_plugin_manifest_check(tmp_path)
    assert any(f['level'] == 'stop' and 'frontmatter' in f['what'] for f in found)


def test_version_not_bumped_while_plugin_dirs_changed_is_a_look(tmp_path):
    """A versioned plugin whose hooks changed with the same upstream version: a look."""
    _plugin_repo(tmp_path, version='1.0.0')
    found = deploy_plugin_manifest_check(tmp_path, changed=['hooks/hook.sh'], upstream_version='1.0.0')
    assert any(f['level'] == 'look' and 'version' in f['what'] for f in found)


def test_version_bumped_with_changed_plugin_dirs_is_clean(tmp_path):
    """The same change with the version bumped ahead of upstream: no findings."""
    _plugin_repo(tmp_path, version='1.1.0')
    found = deploy_plugin_manifest_check(tmp_path, changed=['hooks/hook.sh'], upstream_version='1.0.0')
    assert not [f for f in found if f['level']]


def test_unversioned_plugin_skips_the_bump_even_when_changed(tmp_path):
    """No `version` field: the bump check stays out, whatever changed."""
    _plugin_repo(tmp_path)
    found = deploy_plugin_manifest_check(tmp_path, changed=['scripts/wire.py'], upstream_version=None)
    assert not [f for f in found if f['level']]


def test_installed_stale_commit_is_a_look(tmp_path):
    """The registry names a commit behind HEAD: a look saying the install is stale."""
    repo = _git_repo(tmp_path / 'repo')
    old = _git(repo, 'rev-parse', 'HEAD').strip()
    _write(repo / '.claude-plugin' / 'plugin.json', json.dumps({'name': 'demo', 'version': '2'}))
    _git(repo, 'add', '-A')
    _git(repo, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'bump')
    home = tmp_path / 'home'
    _write(home / 'plugins' / 'installed_plugins.json', json.dumps(
        {'version': 2, 'plugins': {'demo@demo': [
            {'scope': 'user', 'installPath': str(repo), 'gitCommitSha': old}]}}))
    found = deploy_plugin_installed_stale(repo, claude_home=home)
    assert any(f['level'] == 'look' and 'demo@demo' in f['where'] for f in found)


def test_installed_fresh_commit_is_clean(tmp_path):
    """The registry names HEAD itself: no findings at all."""
    repo = _git_repo(tmp_path / 'repo')
    head = _git(repo, 'rev-parse', 'HEAD').strip()
    home = tmp_path / 'home'
    _write(home / 'plugins' / 'installed_plugins.json', json.dumps(
        {'version': 2, 'plugins': {'demo@demo': [
            {'scope': 'user', 'installPath': str(repo), 'gitCommitSha': head}]}}))
    assert deploy_plugin_installed_stale(repo, claude_home=home) == []


def test_installed_stale_uses_git_commit_sha_not_the_semver_version(tmp_path):
    """A version-named install: the registry `version` is a semver, the commit is gitCommitSha —
    the staleness check compares gitCommitSha to HEAD and names that commit, never the version
    field as a sha (the bug: reading the semver version as the commit)."""
    repo = _git_repo(tmp_path / 'repo')
    old = _git(repo, 'rev-parse', 'HEAD').strip()
    _write(repo / '.claude-plugin' / 'plugin.json', json.dumps({'name': 'demo', 'version': '0.1.1'}))
    _git(repo, 'add', '-A')
    _git(repo, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'bump')
    home = tmp_path / 'home'
    _write(home / 'plugins' / 'installed_plugins.json', json.dumps(
        {'plugins': {'demo@demo': [{'scope': 'user', 'installPath': str(repo),
                                    'version': '0.1.1', 'gitCommitSha': old}]}}))
    found = deploy_plugin_installed_stale(repo, claude_home=home)
    assert any(f['level'] == 'look' and old[:12] in f['what'] for f in found)
    assert not any('0.1.1' in f['what'] for f in found)     # the semver is never the commit


def test_installed_unknown_commit_is_a_note(tmp_path):
    """The registry names a commit the repo has never seen: a note, not a guess."""
    repo = _git_repo(tmp_path / 'repo')
    home = tmp_path / 'home'
    _write(home / 'plugins' / 'installed_plugins.json', json.dumps(
        {'version': 2, 'plugins': {'demo@demo': [
            {'scope': 'user', 'gitCommitSha': '0' * 40}]}}))
    found = deploy_plugin_installed_stale(repo, claude_home=home)
    assert any(f['level'] == '' and 'not in this repo history' in f['what'] for f in found)


def test_missing_registry_is_a_note(tmp_path):
    """No `installed_plugins.json` under the home: one note, the check skips itself."""
    repo = _git_repo(tmp_path / 'repo')
    found = deploy_plugin_installed_stale(repo, claude_home=tmp_path / 'empty-home')
    assert len(found) == 1 and found[0]['level'] == '' and 'installed_plugins.json' in found[0]['what']


def test_other_plugin_installed_is_a_note(tmp_path):
    """The registry holds a different plugin key: a note that this one is not installed."""
    repo = _git_repo(tmp_path / 'repo')
    home = tmp_path / 'home'
    _write(home / 'plugins' / 'installed_plugins.json', json.dumps(
        {'version': 2, 'plugins': {'other@other': [{'gitCommitSha': 'a' * 40}]}}))
    found = deploy_plugin_installed_stale(repo, claude_home=home)
    assert any(f['level'] == '' and 'demo@demo' in f['where'] for f in found)


def _plugin_repo(root, version=None):
    """A clean synthetic plugin repo: manifests agree, hooks wired, one skill with frontmatter."""
    manifest = {'name': 'demo'}
    if version:
        manifest['version'] = version
    _write(root / '.claude-plugin' / 'plugin.json', json.dumps(manifest))
    _write(root / '.claude-plugin' / 'marketplace.json', json.dumps(MARKETPLACE_JSON))
    _write(root / 'hooks' / 'hooks.json', json.dumps(HOOKS_JSON))
    _write(root / 'hooks' / 'hook.sh', '#!/bin/sh\ncat >/dev/null\n')
    _write(root / 'hooks' / 'gate.py', '"""The gate the args name."""\n')
    _write(root / 'scripts' / 'wire.py', '"""The script the command runs."""\n')
    _write(root / 'skills' / 'demo' / 'SKILL.md', SKILL_MD)
    return root


def _git_repo(root):
    """A git repo with one commit holding a clean plugin manifest, upstream left unpushed."""
    _plugin_repo(root)
    _git(root, 'init', '-q')
    _git(root, '-c', 'user.email=t@t', '-c', 'user.name=t', 'add', '-A')
    _git(root, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'plugin')
    return root


def _git(cwd, *args):
    """One git call in `cwd`, its output raised on failure — tests fail loudly on a bad fixture."""
    done = subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def _write(path, text):
    """Write one file, creating its directories on the way."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')