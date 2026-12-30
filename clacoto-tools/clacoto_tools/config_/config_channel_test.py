"""The channel registry tests: derivation, repo files, the sibling discovery, the zones.

Search: config_channel tests, channel derivation tests, env.json channels key tests.

Hermetic: the tmp trees carry their own `.git` markers so the declaration walk stops at the
repository boundary, and the machine's plugin registry is pointed into `tmp_path` through
`CLAUDE_CONFIG_DIR` — no test reads the real `~/.claude`.
"""
import json
import subprocess
from pathlib import Path

from clacoto_tools.config_ import config_channel
from clacoto_tools.config_.config_channel import (CONFIG_CHANNEL_PATH, CONFIG_CHANNEL_PORT,
                                            CONFIG_ZONE_CORE, CONFIG_ZONE_PLUGIN,
                                            CONFIG_ZONE_TOOL, ConfigChannel)
from clacoto_tools.config_.config_env import ConfigEnvVar
from clacoto_tools.git_.git_test_helpers import _commit, _git, _real_repo


def test_derive_port_from_a_port_named_record(tmp_path):
    """An env row named `*_PORT` with a digits default declares the port channel."""
    var = ConfigEnvVar('CLACOTO_FOO_PORT', 'the foo server port', default='8123',
                       owner='foo/foo_server.py')
    one = config_channel._config_channel_derive(var, CONFIG_ZONE_PLUGIN, 'clacoto-foo',
                                                str(tmp_path))
    assert (one.kind, one.name, one.repo) == (CONFIG_CHANNEL_PORT, '8123', 'clacoto-foo')


def test_derive_path_from_a_home_default(tmp_path):
    """A `~/…` default declares a path channel; a relative or short one does not."""
    home = ConfigEnvVar('FOO_STATE_DIR', 'the foo state folder', default='~/.local/state/foo',
                        owner='foo/foo_.py')
    one = config_channel._config_channel_derive(home, CONFIG_ZONE_CORE, '<base>', '<base>')
    assert (one.kind, one.name) == (CONFIG_CHANNEL_PATH, '~/.local/state/foo')

    plain = ConfigEnvVar('FOO_MODE', 'a switch', default='on', owner='foo/foo_.py')
    assert config_channel._config_channel_derive(plain, CONFIG_ZONE_CORE, '<base>') is None
    tiny = ConfigEnvVar('FOO_DIR', 'too short', default='/tmp', owner='foo/foo_.py')
    assert config_channel._config_channel_derive(tiny, CONFIG_ZONE_CORE, '<base>') is None


def test_port_name_must_be_a_port_name(tmp_path):
    """A digits default under a name not ending in PORT is not a port (it could be a budget)."""
    var = ConfigEnvVar('FOO_BUDGET_S', 'a timeout', default='8123', owner='foo/foo_.py')
    assert config_channel._config_channel_derive(var, CONFIG_ZONE_CORE, '<base>') is None


def test_repo_file_plain_list_declares_variables_only(tmp_path):
    """The existing shape — a json list of records — keeps reading as before."""
    _chan_boundary(tmp_path)
    _chan_write(tmp_path / '.clacoto' / 'env.json', json.dumps(
        [{'name': 'CLACOTO_FOO_PORT', 'purpose': 'the port', 'default': '8123',
          'owner': 'foo/foo_.py'}]))
    _chan_reset()
    rows = config_channel.config_channel_repo(tmp_path)
    assert [(one.kind, one.name) for one in rows] == [(CONFIG_CHANNEL_PORT, '8123')]
    assert rows[0].zone == CONFIG_ZONE_PLUGIN


def test_repo_file_channels_key_adds_explicit_rows(tmp_path):
    """The object shape carries `vars` and the explicit `channels` rows of the same repo."""
    _chan_boundary(tmp_path)
    _chan_write(tmp_path / '.clacoto' / 'env.json', json.dumps({
        'vars': [{'name': 'FOO_X', 'purpose': 'a switch', 'owner': 'foo/foo_.py'}],
        'channels': [
            {'kind': 'path', 'name': '~/.local/state/foo/token', 'purpose': 'the token',
             'owner': 'foo/foo_guard.py'},
            {'kind': 'env', 'name': 'NO_ENV_KIND_HERE'},         # env is not a channel row
            {'kind': 'path', 'name': 'just words'},              # not a path shape
        ]}))
    _chan_reset()
    rows = config_channel.config_channel_repo(tmp_path, repo_name='clacoto-foo')
    assert [(one.kind, one.name, one.repo) for one in rows] == \
        [(CONFIG_CHANNEL_PATH, '~/.local/state/foo/token', 'clacoto-foo')]


def test_broken_declaration_declares_nothing(tmp_path):
    """Failure-soft: a malformed file, a wrong top type — the repo simply declares nothing."""
    _chan_boundary(tmp_path)
    _chan_write(tmp_path / '.clacoto' / 'env.json', '{ not json')
    _chan_reset()
    assert config_channel.config_channel_repo(tmp_path) == ()


def test_base_ledger_holds_the_layer_state_paths():
    """The base ledger states the core folders: the journal and the report are core channels."""
    rows = config_channel.config_channel_base()
    journal = [one for one in rows if one.owner == 'clacoto/clacoto_journal.py'
               and one.kind == CONFIG_CHANNEL_PATH]
    assert journal and journal[0].zone == CONFIG_ZONE_CORE
    usage = [one for one in rows if one.owner == 'tool_/tool_usage.py']
    assert usage and usage[0].kind == CONFIG_CHANNEL_PATH


def test_base_zone_empty_for_derived_rows_the_guard_decides():
    """Derived base rows carry no zone: config_ must not import the core list (rule 2)."""
    rows = config_channel.config_channel_base()
    derived = [one for one in rows if one.source == '<base>' and one.name
               not in {c.name for c in config_channel.CONFIG_CHANNELS}]
    assert derived                                        # at least one env default derives
    assert all(one.zone == '' for one in derived)


def test_siblings_read_the_machine_plugin_registry(tmp_path, monkeypatch):
    """An installed plugin's declaration file joins under its registry key, not its sha folder."""
    claude = tmp_path / 'claude-home'
    registry = claude / 'plugins' / 'installed_plugins.json'
    _chan_write(registry, json.dumps({'plugins': {'clacoto-bar@clacoto-bar': [
        {'installPath': str(tmp_path / 'inst' / 'sha123')}]}}))
    _chan_write(tmp_path / 'inst' / 'sha123' / '.clacoto' / 'env.json', json.dumps(
        [{'name': 'CLACOTO_BAR_PORT', 'purpose': 'the bar port', 'default': '9211',
          'owner': 'bar/server.py'}]))
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(claude))
    _chan_reset()
    rows = config_channel.config_channel_records(tmp_path / 'self')
    bar = [one for one in rows if one.kind == CONFIG_CHANNEL_PORT and one.name == '9211']
    assert bar and bar[0].repo == 'clacoto-bar' and bar[0].zone == CONFIG_ZONE_PLUGIN


def test_siblings_skip_the_scanned_tree_by_name(tmp_path, monkeypatch):
    """The scanned repo's own install copy is skipped: the owner is at home in its ledger."""
    claude = tmp_path / 'claude-home'
    _chan_write(claude / 'plugins' / 'installed_plugins.json', json.dumps(
        {'plugins': {'clacoto-self@clacoto-self': [
            {'installPath': str(tmp_path / 'inst' / 'sha1')}]}}))
    _chan_write(tmp_path / 'inst' / 'sha1' / '.clacoto' / 'env.json', json.dumps(
        [{'name': 'CLACOTO_SELF_PORT', 'purpose': 'the port', 'default': '9311',
          'owner': 'self/server.py'}]))
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(claude))
    _chan_write(tmp_path / 'checkout' / '.claude-plugin' / 'plugin.json',
           json.dumps({'name': 'clacoto-self'}))
    _chan_reset()
    rows = config_channel.config_channel_records(tmp_path / 'checkout')
    port_rows = [one for one in rows if one.kind == CONFIG_CHANNEL_PORT and one.name == '9311']
    assert port_rows == []                 # the only declaration is its own install copy


def test_foreign_names_list_installed_plugins(tmp_path, monkeypatch):
    """The state-folder shape rule reads the installed names; the tree itself is not foreign."""
    claude = tmp_path / 'claude-home'
    _chan_write(claude / 'plugins' / 'installed_plugins.json', json.dumps(
        {'plugins': {'clacoto-bar@clacoto-bar': [{'installPath': str(tmp_path / 'b')}],
                     'clacoto-self@clacoto-self': [{'installPath': str(tmp_path / 's')}]}}))
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(claude))
    _chan_reset()
    names = config_channel.config_channel_foreign_names(tmp_path / 's')
    assert 'clacoto-bar' in names and 'clacoto-self' not in names


def test_normalize_rejects_bad_shapes():
    """A channel row must carry a kind of the ledger and a value of that kind's shape."""
    assert config_channel._config_channel_normalize({'kind': 'path', 'name': 'x'},
                                                    'r', 's') is None
    assert config_channel._config_channel_normalize({'kind': 'port', 'name': 'not-digits'},
                                                    'r', 's') is None
    ok = config_channel._config_channel_normalize(
        {'kind': 'port', 'name': '8123', 'owner': 'x/server.py'}, 'clacoto-x', 's')
    assert ok == ConfigChannel(CONFIG_CHANNEL_PORT, '8123', '', 'x/server.py',
                               CONFIG_ZONE_PLUGIN, 'clacoto-x', 's')
    assert ok.zone == CONFIG_ZONE_PLUGIN


def test_zone_of_an_owner_is_data_not_import():
    """The registry classifies only the shape it owns; the guard maps owners via CODE_DEPS_CORE.

    `config_/` is a universal tool — importing `code_deps` (core) here would be the very reach
    rule 2 forbids, so the registry keeps zone empty for derived base rows and offers only the
    owner head to the guard.
    """
    assert config_channel.config_channel_owner_head('browser/browser_tab.py') == 'browser'
    assert config_channel.config_channel_owner_head('clacoto/clacoto_journal.py') == 'clacoto'
    assert config_channel.config_channel_owner_head('') == ''


def test_records_deduplicate_first_owner_wins(tmp_path):
    """One value, one owner: a second declaration of the same channel never splits ownership."""
    _chan_boundary(tmp_path)
    _chan_write(tmp_path / '.clacoto' / 'env.json', json.dumps(
        [{'name': 'CLACOTO_DUP_PORT', 'purpose': 'mine', 'default': '9411',
          'owner': 'me/server.py'}]))
    _chan_reset()
    rows = config_channel.config_channel_records(tmp_path)
    dup = [one for one in rows if one.kind == CONFIG_CHANNEL_PORT and one.name == '9411']
    assert len(dup) == 1 and dup[0].zone == CONFIG_ZONE_PLUGIN


def test_format_groups_rows_by_repo():
    """The report groups by declaring repo and counts rows; an empty ledger says so in words."""
    rows = [ConfigChannel(CONFIG_CHANNEL_PATH, '~/.cache/x', 'p', 'x/x.py', CONFIG_ZONE_CORE),
            ConfigChannel(CONFIG_CHANNEL_PORT, '9411', 'q', 'y/y.py', CONFIG_ZONE_PLUGIN,
                          'clacoto-y')]
    text = config_channel.config_channel_format(rows)
    assert '2 declared channel(s)' in text
    assert 'the base ledger (1)' in text and 'clacoto-y (1)' in text
    assert '~/.cache/x [core]' in text and '9411 [plugin]' in text
    assert config_channel.config_channel_format([]) == 'No channels declared.'


def test_the_walk_up_stops_at_the_plugin_package_boundary(tmp_path):
    """A parent repository declaration is not read for a plugin package below it."""
    repo = tmp_path / 'repo'
    _chan_boundary(repo)
    _chan_write(repo / '.clacoto' / 'env.json', json.dumps({
        'vars': [{'name': 'CLACOTO_FOO_PORT', 'purpose': 'the port', 'default': '8123',
                  'owner': 'foo/foo_.py'}]}))
    plugin = repo / 'alpha'
    (plugin / 'src').mkdir(parents=True)
    (plugin / '.clacoto').mkdir()
    (plugin / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    _chan_reset()

    assert config_channel.config_channel_repo(plugin / 'src') == ()


def test_ordinary_project_worktree_and_plugins_use_project_ownership(tmp_path):
    """Nested pyproject is not a boundary; .clacoto and plugin manifests are; worktrees keep both."""
    repo = _real_repo(tmp_path, 'repo')
    (repo / '.clacoto').mkdir()
    (repo / '.clacoto' / 'env.json').write_text(json.dumps(
        [{'name': 'CLACOTO_OUTER_PORT', 'purpose': 'the port', 'default': '8123',
          'owner': 'foo/foo_.py'}]), encoding='utf-8')
    (repo / 'backend').mkdir()
    (repo / 'backend' / 'pyproject.toml').write_text('[project]\nname = "backend"\n', encoding='utf-8')
    _commit(repo)

    assert [one.name for one in config_channel.config_channel_repo(repo / 'backend')] == ['8123']
    worktree = tmp_path / 'worktree'
    _git(repo, 'worktree', 'add', '-q', '--detach', str(worktree))
    _chan_reset()
    assert [one.name for one in config_channel.config_channel_repo(worktree / 'backend')] == ['8123']

    plugins = _real_repo(tmp_path, 'plugins')
    (plugins / '.clacoto').mkdir()
    (plugins / '.clacoto' / 'env.json').write_text(json.dumps(
        [{'name': 'CLACOTO_ROOT_PORT', 'purpose': 'the root port', 'default': '8201',
          'owner': 'foo/foo_.py'}]), encoding='utf-8')
    alpha = plugins / 'alpha'
    (alpha / 'src').mkdir(parents=True)
    (alpha / '.clacoto').mkdir()
    (alpha / '.clacoto' / 'env.json').write_text(json.dumps(
        [{'name': 'CLACOTO_ALPHA_PORT', 'purpose': 'the alpha port', 'default': '8301',
          'owner': 'alpha/alpha_.py'}]), encoding='utf-8')
    (alpha / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    beta = plugins / 'beta'
    (beta / 'src').mkdir(parents=True)
    (beta / '.claude-plugin').mkdir()
    (beta / '.claude-plugin' / 'plugin.json').write_text(
        '{"name": "beta", "version": "0.1.0"}\n', encoding='utf-8')
    (beta / 'pyproject.toml').write_text('[project]\nname = "beta"\n', encoding='utf-8')
    _commit(plugins)

    _chan_reset()
    assert [one.name for one in config_channel.config_channel_repo(alpha / 'src')] == ['8301']
    assert config_channel.config_channel_repo(beta / 'src') == ()








def _chan_reset():
    """Fresh caches: the discovery reads the real registry when a test does not aim it."""
    config_channel.config_channel_reset()


def _chan_write(spot: Path, text: str) -> None:
    spot.parent.mkdir(parents=True, exist_ok=True)
    spot.write_text(text, encoding='utf-8')


def _chan_boundary(root: Path) -> None:
    _chan_write(root / '.git', '')                      # the boundary marker of the declaration walk
