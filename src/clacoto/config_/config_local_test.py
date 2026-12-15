"""Tests for `config_local`: the project machine file, its key registry, the real environment on top.

Every test pins `CLACOTO_PROJECT_ROOT` at `tmp_path` (or names the file outright), so a
stray `.clacoto/.env` of the host is never read — the suite stays hermetic on any machine.
The two borrowed-cwd tests drop the pin on purpose: they prove the place rule itself.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from clacoto.config_.config_local import (CONFIG_LOCAL_DIR, CONFIG_LOCAL_ENV,
                                          CONFIG_LOCAL_FILE, CONFIG_LOCAL_IP,
                                          CONFIG_LOCAL_KEYS, CONFIG_LOCAL_LOOPBACK,
                                          config_local_default, config_local_ensure,
                                          config_local_get, config_local_mode_ok,
                                          config_local_path, config_local_root,
                                          config_local_template, config_local_values)

_NAMES = tuple(key.name for key in CONFIG_LOCAL_KEYS)


def test_path_by_project_root(tmp_path, monkeypatch):
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(tmp_path))
    assert config_local_path() == str(tmp_path / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE)


def test_path_override_wins(tmp_path, monkeypatch):
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(tmp_path))
    monkeypatch.setenv(CONFIG_LOCAL_ENV, str(tmp_path / 'elsewhere.env'))
    assert config_local_path() == str(tmp_path / 'elsewhere.env')


def test_root_never_follows_a_borrowed_cwd(tmp_path, monkeypatch):
    """Launched inside someone else's project, the loader keeps its own checkout: a real
    project's machine settings must not reach a process that only borrowed the layer."""
    import clacoto.config_.config_local as local
    from clacoto.project.project import project_layer_checkout
    consumer = tmp_path / 'consumer'
    (consumer / '.clacoto').mkdir(parents=True)
    (consumer / '.git').mkdir()
    (consumer / '.clacoto' / '.env').write_text('CLACOTO_NAME=intruder\n', encoding='utf-8')
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)   # no explicit claim: by place
    monkeypatch.chdir(consumer)
    assert config_local_root() == project_layer_checkout(local.__file__)
    assert config_local_values().get('CLACOTO_NAME') != 'intruder'


def test_import_merge_never_inherits_a_foreign_project(tmp_path):
    """The `config_` merge runs at import, before any fixture pins a root: standing in a
    foreign project with its own machine file, the process takes neither its name nor its key."""
    consumer = tmp_path / 'consumer'
    (consumer / '.clacoto').mkdir(parents=True)
    (consumer / '.clacoto' / '.env').write_text('CLACOTO_NAME=intruder\nLLM_API_KEY=foreign-k\n',
                                                encoding='utf-8')
    src = Path(__file__).resolve().parents[2]                   # the layer's src floor
    script = ('import os\n'
              'import clacoto.config_.config_\n'
              'print(os.environ.get("CLACOTO_NAME", "")); print(os.environ.get("LLM_API_KEY", ""))')
    got = subprocess.run([sys.executable, '-c', script], cwd=consumer, capture_output=True,
                         text=True, timeout=120,
                         env={'PYTHONPATH': f'{src}:{src.parent}', 'PATH': '/usr/bin:/bin',
                              'HOME': str(tmp_path / 'home')})
    assert got.returncode == 0, got.stderr
    assert 'intruder' not in got.stdout and 'foreign-k' not in got.stdout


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


def test_get_falls_back_to_the_registry(tmp_path, monkeypatch):
    """With nothing set anywhere a reader still gets the generic default the template names."""
    monkeypatch.delenv('LLM_LARGE_API_URL', raising=False)
    assert config_local_get('LLM_LARGE_API_URL') == config_local_default('LLM_LARGE_API_URL')
    assert config_local_get('LLM_LOCAL_BIN', 'own') == 'own'      # an explicit default wins


def test_ensure_creates_every_key_with_defaults(tmp_path):
    created, added = config_local_ensure(tmp_path)
    assert created and added == _NAMES
    spot = tmp_path / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE
    assert spot.read_text(encoding='utf-8') == config_local_template(str(tmp_path))
    assert not os.stat(spot).st_mode & 0o077                      # 0600: no group, no others
    values = config_local_values(str(spot))
    assert set(values) == set(_NAMES)
    assert values['CLACOTO_NAME'] == tmp_path.name                # the project names itself
    assert values['LLM_LARGE_API_URL'] == 'http://127.0.0.1:8000/v1'
    assert values['LLM_API_KEY'] == ''                            # a secret stays empty
    assert created is True
    again = config_local_ensure(tmp_path)                         # nothing missing — hands off
    assert again == (False, ())


def test_ensure_appends_only_missing_keys(tmp_path):
    """A re-run never edits a value: the person's line stays, absent keys arrive with comments."""
    spot = tmp_path / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE
    spot.parent.mkdir(parents=True)
    spot.write_text('# mine\nLLM_MODEL=my-model\nCLACOTO_NAME=keepme\n', encoding='utf-8')
    created, added = config_local_ensure(tmp_path)
    assert not created
    assert 'LLM_MODEL' not in added and 'CLACOTO_NAME' not in added
    assert 'LLM_LARGE_API_URL' in added and set(added) == set(_NAMES) - {'LLM_MODEL', 'CLACOTO_NAME'}
    text = spot.read_text(encoding='utf-8')
    assert 'LLM_MODEL=my-model' in text and 'CLACOTO_NAME=keepme' in text   # values untouched
    assert text.startswith('# mine\n')                            # the head line stays the head
    assert f'LLM_LARGE_API_URL={config_local_default("LLM_LARGE_API_URL")}' in text
    assert not os.stat(spot).st_mode & 0o077
    assert config_local_ensure(tmp_path) == (False, ())


def test_template_carries_no_real_address():
    """The file text ships in a public repository: only this-machine addresses may show up."""
    text = config_local_template('/some/project') + config_local_template('/other/place') + ''.join(
        f'{key.default}\n{key.comment}\n' for key in CONFIG_LOCAL_KEYS if not callable(key.default))
    for address in CONFIG_LOCAL_IP.findall(text):
        assert address in CONFIG_LOCAL_LOOPBACK, address
    assert '93.175' not in text and '192.168' not in text


def test_registry_covers_every_key_the_code_reads():
    """The registry is the single source: an `LLM_*` name spelled in the code is either
    a registry key or a per-role derivation of one (the role word stands where `<SIZE>` does)."""
    box = Path(__file__).resolve().parents[1]                     # src/clacoto
    role = re.compile(r'\ALLM_[A-Z][A-Z0-9]*_(?:API_URL|API_KEY|MODEL|TIMEOUT)\Z')
    unknown = set()
    for spot in box.rglob('*.py'):
        if '_test' in spot.name or spot.name == 'config_local.py':
            continue
        found = re.findall(r"['\"](LLM_[A-Z][A-Z0-9_]*)['\"]",
                           spot.read_text(encoding='utf-8', errors='replace'))
        unknown |= {name for name in found
                    if name not in _NAMES and not role.match(name)}
    assert not unknown, sorted(unknown)
    for shared in ('CLACOTO_NAME', 'BROWSER_TAB_CHROME_PROFILE', 'CLAUDE_SESSION_WRAPPER'):
        assert shared in _NAMES                                  # the non-LLM keys readers use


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


@pytest.fixture(autouse=True)
def _project_root(tmp_path, monkeypatch):
    """The host's own machine file must never join the run: the root is always the tmp project."""
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(tmp_path))
    monkeypatch.delenv(CONFIG_LOCAL_ENV, raising=False)
    for key in CONFIG_LOCAL_KEYS:
        monkeypatch.delenv(key.name, raising=False)
