"""Tests for `config_env`: the one env registry — names, families, the local slice, the docs page.

The registry is the single source the machine-file template, the lint rule and the docs table
answer from; these tests pin that the slice `config_local` uses is exactly the `local` entries,
that a secret keeps an empty default, and that the docs page is generated from the registry alone
(no real environment value is ever read).
"""
from pathlib import Path

from clacoto.config_ import config_env as ce
from clacoto.config_.config_env import (CONFIG_ENV_BY_NAME, CONFIG_ENV_FAMILIES,
                                        CONFIG_ENV_VARS, config_env_known,
                                        config_env_local, config_env_names,
                                        config_env_page, config_env_page_drift,
                                        config_env_table)
from clacoto.config_.config_local import CONFIG_LOCAL_KEYS


def test_every_entry_has_a_purpose_and_owner():
    """Each declared variable says what it is for and who reads it."""
    assert all(var.purpose.strip() and var.owner for var in CONFIG_ENV_VARS)


def test_known_matches_exact_names_case_insensitively():
    """An exact name is known however it is cased; an unknown name is not."""
    assert config_env_known('MYSQL_HOST')
    assert config_env_known('mysql_host')
    assert not config_env_known('NO_SUCH_VAR_XYZ')


def test_known_matches_a_family():
    """A run-time-derived name is covered by its family pattern."""
    assert config_env_known('LLM_VISION_API_URL')      # exact local key
    assert config_env_known('LLM_SOMEROLE_API_KEY')    # LLM_*_API_KEY family
    assert config_env_known('OPENAI_API_KEY')          # *_API_KEY provider family
    assert config_env_known('MYSQL_PROD_HOST')         # MYSQL_*_HOST profile family
    assert config_env_known('PROJECT_AI_NAME')         # exact legacy key


def test_names_are_the_exact_entries_only():
    """config_env_names lists exact names, not the `*` families."""
    names = config_env_names()
    assert names == tuple(CONFIG_ENV_BY_NAME)
    assert all('*' not in name for name in names)
    assert len(CONFIG_ENV_FAMILIES) == sum(1 for var in CONFIG_ENV_VARS if '*' in var.name)


def test_local_slice_is_exactly_the_machine_file_keys():
    """The entries marked local are the keys config_local writes — same names, order, defaults."""
    local = config_env_local()
    assert tuple(var.name for var in local) == tuple(key.name for key in CONFIG_LOCAL_KEYS)
    for var, key in zip(local, CONFIG_LOCAL_KEYS):
        assert var.purpose == key.comment
        assert var.secret == key.secret
        assert var.default == key.default


def test_local_secrets_keep_an_empty_default():
    """A machine-file credential's generic default is empty — the template never carries a key."""
    for var in config_env_local():
        if var.secret:
            assert var.default == '', var.name


def test_table_has_a_row_per_entry():
    """The docs table carries one row for every entry plus the header."""
    rows = config_env_table().splitlines()
    assert len(rows) == len(CONFIG_ENV_VARS) + 2
    assert rows[0].startswith('| Name |')


def test_page_is_generated_from_the_registry_alone(monkeypatch):
    """The page reads no real environment value: a poisoned env cannot leak into it."""
    monkeypatch.setenv('MYSQL_PASSWORD', 'real-secret-do-not-print')
    page = config_env_page()
    assert 'real-secret-do-not-print' not in page
    assert '| `MYSQL_PASSWORD` |' in page


def test_page_drift_flags_a_missing_or_edited_page(tmp_path):
    """A missing page and a hand-edited page are both drift; the generated page is in sync."""
    spot = tmp_path / 'env_registry.md'
    assert config_env_page_drift(str(spot))                      # missing
    spot.write_text(config_env_page(), encoding='utf-8')
    assert config_env_page_drift(str(spot)) == []                # in sync
    spot.write_text(config_env_page() + 'hand edit\n', encoding='utf-8')
    assert len(config_env_page_drift(str(spot))) == 1            # drifted


def test_committed_docs_page_matches_the_registry():
    """docs/env_registry.md in the checkout is the generated page — the drift check stays green."""
    page = Path(__file__).resolve().parents[3] / 'docs' / 'env_registry.md'
    assert config_env_page_drift(str(page)) == []


# --- the extension slice: variables declared through the `clacoto_env` entry-point group ---





def test_an_extension_declaration_makes_its_vars_known(monkeypatch):
    """Records through the group join the known set — exact and family — normalized and cased."""
    _declared(monkeypatch,
              _Point([ce.ConfigEnvVar('DEMO_HOME', 'where demo pages go', default='~/demos',
                                      owner='demo_/demo.py'),
                      ('DEMO_CACHE', 'the demo cache file'),                      # bare tuple record
                      {'name': 'demo_api_key', 'purpose': 'a demo key', 'secret': True}]),
              _Point(lambda: [ce.ConfigEnvVar('DEMO_*_PROFILE', 'a demo profile family',
                                              owner='demo_/demo.py')]))            # callable declaration

    assert config_env_known('DEMO_HOME') and config_env_known('demo_cache')
    assert config_env_known('DEMO_API_KEY') and config_env_known('DEMO_PROD_PROFILE')
    assert not config_env_known('DEMO_NOT_DECLARED')
    names = tuple(var.name for var in ce.config_env_extension_vars())
    assert names == ('DEMO_HOME', 'DEMO_CACHE', 'DEMO_API_KEY', 'DEMO_*_PROFILE')




def test_a_broken_extension_declares_nothing_and_never_raises(monkeypatch):
    """Missing metadata, a throwing entry point and records of a wrong shape are all soft."""
    _declared(monkeypatch,
              _Point(None, raises=True),
              _Point('not a record at all'),
              _Point([('lower name with spaces', 'a bad name'),
                      ce.ConfigEnvVar('DEMO_OK', 'the one good declaration')]))

    assert tuple(one.name for one in ce.config_env_extension_vars()) == ('DEMO_OK',)
    assert config_env_known('DEMO_OK') and not config_env_known('NO_SUCH_VAR_XYZ')

    monkeypatch.setattr(ce.importlib.metadata, 'entry_points', _boom)
    monkeypatch.setattr(ce, '_EXTENSION_VARS', None)
    assert ce.config_env_extension_vars() == ()


def test_declarations_are_deduplicated_and_the_page_stays_base_only(monkeypatch):
    """First declaration of a name wins; the committed table and page never carry extension vars."""
    _declared(monkeypatch,
              _Point([ce.ConfigEnvVar('DEMO_HOME', 'the first says it', owner='a/demo.py')], name='one'),
              _Point([ce.ConfigEnvVar('DEMO_HOME', 'the second repeats it', owner='b/demo.py'),
                      ce.ConfigEnvVar('MYSQL_HOST', 'a base name shadowed')], name='two'))

    declared = ce.config_env_extension_vars()
    assert [one.purpose for one in declared if one.name == 'DEMO_HOME'] == ['the first says it']
    assert all(one.name != 'MYSQL_HOST' for one in declared)     # the base table wins, no duplicate
    assert config_env_known('MYSQL_HOST')                        # still known from the base
    assert 'DEMO_HOME' not in config_env_table()                 # docs page: base registry only
    assert 'DEMO_HOME' not in config_env_names()


class _Point:
    """A fake installed entry point: `load` hands out whatever an extension declared.

    `raises=True` makes the load itself throw — the shape of a broken installed plugin.
    """

    def __init__(self, value, name='demo', raises=False):
        self._value, self.name, self._raises = value, name, raises

    def load(self):
        if self._raises:
            raise RuntimeError('the extension is broken')
        return self._value


def _declared(monkeypatch, *points):
    """Install fake `clacoto_env` entry points and drop the per-process discovery cache."""
    monkeypatch.setattr(ce.importlib.metadata, 'entry_points',
                        lambda **kw: list(points) if kw.get('group') == ce.CONFIG_ENV_EXTENSION_GROUP else [])
    monkeypatch.setattr(ce, '_EXTENSION_VARS', None)


def _boom(**kw):
    """A backend with no readable metadata at all: discovery must stay silent, not raise."""
    raise RuntimeError('the metadata backend is broken')
