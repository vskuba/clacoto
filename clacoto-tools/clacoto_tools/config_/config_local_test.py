"""Tests for `config_local`: the project machine file, its key registry, the real environment on top.

Every test pins `CLACOTO_PROJECT_ROOT` at `tmp_path` (or names the file outright), so a
stray `.clacoto/.env` of the host is never read — the suite stays hermetic on any machine.
The borrowed-cwd and place-rule tests drop the pin on purpose: they prove the place rule
itself in a subprocess with a clean environment.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from clacoto_tools.config_.config_local import (CONFIG_LOCAL_DIR, CONFIG_LOCAL_ENV,
                                          CONFIG_LOCAL_FILE,
                                          CONFIG_LOCAL_KEYS,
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
    import clacoto_tools.config_.config_local as local
    from clacoto_tools.config_.config_root import config_root_layer_checkout
    consumer = tmp_path / 'consumer'
    (consumer / '.clacoto').mkdir(parents=True)
    (consumer / '.git').mkdir()
    (consumer / '.clacoto' / '.env').write_text('CLACOTO_NAME=intruder\n', encoding='utf-8')
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)   # no explicit claim: by place
    monkeypatch.chdir(consumer)
    assert config_local_root() == config_root_layer_checkout(local.__file__)
    assert config_local_values().get('CLACOTO_NAME') != 'intruder'


def test_root_skips_a_venv_beside_a_layer_checkout(tmp_path, monkeypatch):
    """A venv inside a layer checkout that has its own `.clacoto/` is not a consumer's venv: a worktree
    borrowing that venv keeps its own checkout as the project."""
    import clacoto_tools.config_.config_local as local
    from clacoto_tools.config_.config_root import config_root_layer_checkout
    layer = tmp_path / 'layer'
    (layer / '.clacoto').mkdir(parents=True)
    (layer / 'src' / 'clacoto').mkdir(parents=True)
    monkeypatch.setattr(sys, 'prefix', str(layer / '.venv'))
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    assert config_local_root() == config_root_layer_checkout(local.__file__)


def test_import_merge_never_inherits_a_foreign_project(tmp_path):
    """The `config_` merge runs at import, before any fixture pins a root: standing in a
    foreign project with its own machine file, the process takes neither its name nor its key."""
    consumer = tmp_path / 'consumer'
    (consumer / '.clacoto').mkdir(parents=True)
    (consumer / '.clacoto' / '.env').write_text('CLACOTO_NAME=intruder\nLLM_API_KEY=foreign-k\n',
                                                encoding='utf-8')
    src = Path(__file__).resolve().parents[2]                   # the layer checkout root
    script = ('import os\n'
              'import clacoto_tools.config_.config_\n'
              'print(os.environ.get("CLACOTO_NAME", "")); print(os.environ.get("LLM_API_KEY", ""))')
    got = subprocess.run([sys.executable, '-c', script], cwd=consumer, capture_output=True,
                         text=True, timeout=120,
                         env={'PYTHONPATH': str(src), 'PATH': '/usr/bin:/bin',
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


def test_ensured_file_reads_without_dotenv(tmp_path, monkeypatch):
    """python-dotenv is not a core dependency: a consumer venv without it must still
    import the loader and read the file `config_local_ensure` writes (the task-board crash)."""
    import importlib
    import clacoto_tools.config_.config_local as local
    created, _ = config_local_ensure(tmp_path)
    assert created
    spot = tmp_path / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE
    monkeypatch.setitem(sys.modules, 'dotenv', None)      # `import dotenv` now raises
    with pytest.raises(ImportError):
        import dotenv                                     # noqa: F401 — the block is real
    reloaded = importlib.reload(local)                    # the import must not need dotenv
    try:
        values = reloaded.config_local_values(str(spot))
        assert set(values) == set(_NAMES)
        assert values['CLACOTO_NAME'] == tmp_path.name
        assert values['LLM_LARGE_API_URL'] == 'http://127.0.0.1:8000/v1'
        assert values['LLM_API_KEY'] == ''
        assert reloaded.config_local_ensure(tmp_path) == (False, ())   # ensure reads too
    finally:
        importlib.reload(local)                           # restore for the rest of the suite


def test_parser_matches_dotenv_when_present(tmp_path):
    """The stdlib reader answers exactly what `dotenv_values` answers — checked against
    the dependency where it is installed; in a venv without it the test skips."""
    dotenv = pytest.importorskip('dotenv')
    from clacoto_tools.config_.config_local import _env_file_values
    spot = tmp_path / 'env'
    samples = (
        config_local_template(str(tmp_path)),
        '# comment\n\nKEY=value\n',
        'export KEY="quoted value"\n',
        "KEY='single'\n",
        'KEY=plain # inline comment\n',
        'KEY=#notcomment\n',
        'KEY= # comment\n',
        'EMPTY=\nBARE\n',
        'KEY="unclosed\nNEXT=ok\n',
        'KEY="multi\nline"\nNEXT=ok\n',
    )
    for text in samples:
        spot.write_text(text, encoding='utf-8')
        assert _env_file_values(spot) == dict(dotenv.dotenv_values(str(spot))), text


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


def test_file_value_equal_to_generic_default_reads_as_unset(tmp_path, monkeypatch):
    """A file line naming only the generic default does not shadow an explicit reader default."""
    monkeypatch.delenv('LLM_LARGE_API_URL', raising=False)
    _write(tmp_path, 'LLM_LARGE_API_URL=http://127.0.0.1:8000/v1\n')

    assert config_local_get('LLM_LARGE_API_URL', 'own') == 'own'
    monkeypatch.setenv('LLM_LARGE_API_URL', 'http://127.0.0.1:8000/v1')
    assert config_local_get('LLM_LARGE_API_URL', 'own') == 'http://127.0.0.1:8000/v1'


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
    for address in re.findall(r'\b\d{1,3}(?:\.\d{1,3}){3}\b', text):
        # the addresses the template may name: this machine (127…) or any machine (0…).
        assert address.split('.')[0] in ('127', '0'), address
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
    for shared in ('CLACOTO_NAME', 'BROWSER_TAB_CHROME_PROFILE'):
        assert shared in _NAMES                                  # the non-LLM keys readers use


def test_mode_flags_group_or_other_access(tmp_path):
    spot = tmp_path / 'env'
    spot.write_text('', encoding='utf-8')
    os.chmod(spot, 0o644)
    assert not config_local_mode_ok(str(spot))
    os.chmod(spot, 0o600)
    assert config_local_mode_ok(str(spot))
    assert config_local_mode_ok(str(tmp_path / 'absent'))


def test_editable_consumer_venv_reads_the_consumer_file(tmp_path):
    """An editable install (the layer from its checkout, the interpreter from the consumer's
    venv): the machine file is the consumer's — the venv's place says whose project runs,
    even from a working directory that stands in no project at all."""
    proj = tmp_path / 'proj'
    (proj / '.clacoto').mkdir(parents=True)
    (proj / '.clacoto' / '.env').write_text('CLACOTO_NAME=editable-probe\n', encoding='utf-8')
    venv = proj / '.venv'
    venv.mkdir()
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()                                        # a neutral cwd: the venv carries the answer
    src = Path(__file__).resolve().parents[2]                # the layer checkout root — the editable source
    script = ('import sys\n'
              f'sys.prefix = {str(venv)!r}\n'                # the interpreter runs inside the consumer's venv
              'import clacoto_tools.config_.config_local as local\n'
              'print(local.config_local_path())\n'
              'print(local.config_local_get("CLACOTO_NAME"))\n')
    got = subprocess.run([sys.executable, '-c', script], cwd=elsewhere, capture_output=True,
                         text=True, timeout=120,
                         env={'PYTHONPATH': str(src), 'PATH': '/usr/bin:/bin',
                              'HOME': str(tmp_path / 'home')})
    assert got.returncode == 0, got.stderr
    path, name = got.stdout.split()
    assert path == str(proj / '.clacoto' / '.env')
    assert name == 'editable-probe'


def test_layer_own_venv_reads_its_own_file(tmp_path):
    """The layer's own dev venv (inside a Clacoto checkout): the machine file stays the
    layer's own — a working directory borrowed from a foreign project does not redirect it."""
    layer = tmp_path / 'layer-checkout'
    (layer / '.clacoto').mkdir(parents=True)
    (layer / '.clacoto' / '.env').write_text('CLACOTO_NAME=layer-own-probe\n', encoding='utf-8')
    (layer / '.venv').mkdir()
    foreign = tmp_path / 'foreign'                           # the borrowed working directory
    (foreign / '.clacoto').mkdir(parents=True)
    (foreign / '.clacoto' / '.env').write_text('CLACOTO_NAME=foreign-probe\n', encoding='utf-8')
    src = Path(__file__).resolve().parents[2]                # the tools checkout root
    ignore = shutil.ignore_patterns('__pycache__')
    (layer / 'clacoto_tools').mkdir(parents=True)
    shutil.copytree(src / 'clacoto_tools' / 'config_', layer / 'clacoto_tools' / 'config_', ignore=ignore)
    shutil.copy2(src / 'clacoto_tools' / '__init__.py', layer / 'clacoto_tools' / '__init__.py')
    (layer / 'pyproject.toml').write_text('[project]\nname = "clacoto-tools"\n', encoding='utf-8')
    script = ('import sys\n'
              f'sys.prefix = {str(layer / ".venv")!r}\n'     # the interpreter runs inside the layer's own venv
              'import clacoto_tools.config_.config_local as local\n'
              'print(local.config_local_path())\n'
              'print(local.config_local_get("CLACOTO_NAME"))\n')
    got = subprocess.run([sys.executable, '-c', script], cwd=foreign, capture_output=True,
                         text=True, timeout=120,
                         env={'PYTHONPATH': str(layer), 'PATH': '/usr/bin:/bin',
                              'HOME': str(tmp_path / 'home')})
    assert got.returncode == 0, got.stderr
    path, name = got.stdout.split()
    assert path == str(layer / '.clacoto' / '.env')
    assert name == 'layer-own-probe'


def test_pinned_wheel_consumer_reads_the_consumer_file(tmp_path):
    """A pinned wheel (the layer inside `site-packages`): its place says nothing about the
    project, the consumer is found by cwd — the machine file is the consumer's."""
    venv = tmp_path / 'venv'
    sp = venv / 'lib' / 'python3.12' / 'site-packages'
    layer = sp / 'clacoto_tools'
    ignore = shutil.ignore_patterns('__pycache__')
    src = Path(__file__).resolve().parents[2]
    layer.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src / 'clacoto_tools' / 'config_', layer / 'config_', ignore=ignore)
    shutil.copy2(src / 'clacoto_tools' / '__init__.py', layer / '__init__.py')
    proj = tmp_path / 'proj'
    (proj / '.clacoto').mkdir(parents=True)
    (proj / '.clacoto' / '.env').write_text('CLACOTO_NAME=wheel-probe\n', encoding='utf-8')
    deep = proj / 'sub' / 'deep'
    deep.mkdir(parents=True)
    script = ('import sys, site\n'
              f'sys.prefix = {str(venv)!r}\n'
              f'site.getsitepackages = lambda: [{str(sp)!r}]\n'
              'import clacoto_tools.config_.config_local as local\n'
              'print(local.config_local_path())\n'
              'print(local.config_local_get("CLACOTO_NAME"))\n')
    got = subprocess.run([sys.executable, '-c', script], cwd=deep, capture_output=True,
                         text=True, timeout=120,
                         env={'PYTHONPATH': str(sp), 'PATH': '/usr/bin:/bin',
                              'HOME': str(tmp_path / 'home')})
    assert got.returncode == 0, got.stderr
    path, name = got.stdout.split()
    assert path == str(proj / '.clacoto' / '.env')
    assert name == 'wheel-probe'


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
