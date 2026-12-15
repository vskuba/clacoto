"""Tests for `config_local`: the project machine file, the real environment on top.

Every test pins `CLACOTO_PROJECT_ROOT` at `tmp_path` (or names the file outright), so a
stray `.clacoto/.env` of the host is never read — the suite stays hermetic on any machine.
"""
import os
import pytest

from clacoto.config_.config_local import (CONFIG_LOCAL_DIR, CONFIG_LOCAL_ENV,
                                          CONFIG_LOCAL_FILE, CONFIG_LOCAL_TEMPLATE,
                                          config_local_ensure, config_local_get,
                                          config_local_mode_ok, config_local_path,
                                          config_local_values)


def test_path_by_project_root(tmp_path, monkeypatch):
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(tmp_path))
    assert config_local_path() == str(tmp_path / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE)


def test_path_override_wins(tmp_path, monkeypatch):
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(tmp_path))
    monkeypatch.setenv(CONFIG_LOCAL_ENV, str(tmp_path / 'elsewhere.env'))
    assert config_local_path() == str(tmp_path / 'elsewhere.env')


def test_absent_file_is_empty(tmp_path, monkeypatch):
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(tmp_path))
    assert config_local_values() == {}
    assert config_local_get('ANY_KEY', 'fallback') == 'fallback'


def test_values_parsed_keys_uppercased(tmp_path):
    _write(tmp_path, '# a comment\nbrowser_tab_chrome_profile=~/.profile-x\n'
                     'export LLM_API_KEY="k"\n\nEMPTY=\n')
    values = config_local_values()
    assert values['BROWSER_TAB_CHROME_PROFILE'] == '~/.profile-x'
    assert values['LLM_API_KEY'] == 'k'
    assert values['EMPTY'] == ''


def test_real_environment_overrides_the_file(tmp_path, monkeypatch):
    _write(tmp_path, 'LLM_API_KEY=file-k\n')
    assert config_local_get('LLM_API_KEY') == 'file-k'
    monkeypatch.setenv('LLM_API_KEY', 'real-k')
    assert config_local_get('LLM_API_KEY') == 'real-k'


def test_get_is_case_insensitive_and_defaults(tmp_path):
    _write(tmp_path, 'SOME_KEY=v\n')
    assert config_local_get('some_key') == 'v'
    assert config_local_get('missing', 'd') == 'd'


def test_ensure_creates_closed_template(tmp_path):
    assert config_local_ensure(tmp_path) == str(tmp_path / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE)
    spot = tmp_path / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE
    assert spot.read_text(encoding='utf-8') == CONFIG_LOCAL_TEMPLATE
    assert not os.stat(spot).st_mode & 0o077          # 0600: no group, no others
    assert config_local_values(str(spot)) == {key.split('=')[0]: '' for key in
                                              _template_keys()}
    assert config_local_ensure(tmp_path) == ''        # an existing file stays as it is


def test_ensure_keeps_an_edited_file(tmp_path):
    spot = tmp_path / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE
    spot.parent.mkdir(parents=True)
    spot.write_text('LLM_MODEL=my-model\n', encoding='utf-8')
    assert config_local_ensure(tmp_path) == ''
    assert spot.read_text(encoding='utf-8') == 'LLM_MODEL=my-model\n'


def test_mode_flags_group_or_other_access(tmp_path):
    spot = tmp_path / 'env'
    spot.write_text('', encoding='utf-8')
    os.chmod(spot, 0o644)
    assert not config_local_mode_ok(str(spot))
    os.chmod(spot, 0o600)
    assert config_local_mode_ok(str(spot))
    assert config_local_mode_ok(str(tmp_path / 'absent'))


def _write(tmp_path, text):
    spot = tmp_path / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE
    spot.parent.mkdir(parents=True, exist_ok=True)
    spot.write_text(text, encoding='utf-8')


def _template_keys():
    return (line for line in CONFIG_LOCAL_TEMPLATE.splitlines() if line and not line.startswith('#'))


@pytest.fixture(autouse=True)
def _project_root(tmp_path, monkeypatch):
    """The host's own machine file must never join the run: the root is always the tmp project."""
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(tmp_path))
    monkeypatch.delenv(CONFIG_LOCAL_ENV, raising=False)
