"""Tests for `config_local`: the machine file outside the repo, the real environment on top.

Every test points HOME (or the explicit override) at `tmp_path` — the host's own
`~/.config/clacoto/local.env` is never read, so the suite is hermetic on any machine.
"""
import pytest

from clacoto.config_.config_local import (CONFIG_LOCAL_ENV, config_local_get,
                                          config_local_path, config_local_values)


def test_path_default_and_override(tmp_path, monkeypatch):
    assert config_local_path() == str(tmp_path / '.config' / 'clacoto' / 'local.env')
    monkeypatch.setenv(CONFIG_LOCAL_ENV, str(tmp_path / 'elsewhere.env'))
    assert config_local_path() == str(tmp_path / 'elsewhere.env')


def test_absent_file_is_empty(tmp_path):
    assert config_local_values() == {}
    assert config_local_get('ANY_KEY', 'fallback') == 'fallback'


def test_values_parsed_keys_uppercased(tmp_path):
    _write(tmp_path, '# a comment\nbrowser_tab_chrome_profile=~/.profile-x\n'
                   'export LOCAL_API_KEY="k"\n\nEMPTY=\n')
    values = config_local_values()
    assert values['BROWSER_TAB_CHROME_PROFILE'] == '~/.profile-x'
    assert values['LOCAL_API_KEY'] == 'k'
    assert values['EMPTY'] == ''


def test_real_environment_overrides_the_file(tmp_path, monkeypatch):
    _write(tmp_path, 'LOCAL_API_KEY=file-k\n')
    assert config_local_get('LOCAL_API_KEY') == 'file-k'
    monkeypatch.setenv('LOCAL_API_KEY', 'real-k')
    assert config_local_get('LOCAL_API_KEY') == 'real-k'


def test_get_is_case_insensitive_and_defaults(tmp_path):
    _write(tmp_path, 'SOME_KEY=v\n')
    assert config_local_get('some_key') == 'v'
    assert config_local_get('missing', 'd') == 'd'


def _write(tmp_path, text):
    cfg = tmp_path / '.config' / 'clacoto'
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / 'local.env').write_text(text, encoding='utf-8')


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv(CONFIG_LOCAL_ENV, raising=False)
