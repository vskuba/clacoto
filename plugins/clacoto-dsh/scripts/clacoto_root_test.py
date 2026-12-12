"""Поиск корня clacoto из `clacoto_root.sh`: установка Claude Code, кэш рядом, рабочая копия."""
import json
import os
import shutil
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).with_name('clacoto_root.sh')
CORE = Path(__file__).resolve().parents[3]          # <корень clacoto>/plugins/clacoto-dsh/scripts


def test_installed_plugins_list_format(tmp_path):
    """Карточка установки — список по областям, как пишет Claude Code."""
    core = _fake_core(tmp_path / 'installed')
    plugins = tmp_path / 'home' / '.claude' / 'plugins'
    plugins.mkdir(parents=True)
    (plugins / 'installed_plugins.json').write_text(json.dumps(
        {'version': 2, 'plugins': {'clacoto@clacoto': [{'scope': 'user', 'installPath': str(core)}]}}))
    assert _root(tmp_path / 'home', tmp_path / 'elsewhere') == str(core)


def test_cache_sibling_same_version(tmp_path):
    """Без installed_plugins.json — соседний каталог кэша той же версии."""
    core = _fake_core(tmp_path / 'cache' / 'mk' / 'clacoto' / 'abc123')
    dsh = tmp_path / 'cache' / 'mk' / 'clacoto-dsh' / 'abc123'
    dsh.mkdir(parents=True)
    (tmp_path / 'home').mkdir()
    assert _root(tmp_path / 'home', dsh) == str(core)


def test_working_copy_sibling(tmp_path):
    """Рабочая копия: clacoto двумя этажами выше плагина."""
    (tmp_path / 'home').mkdir()
    assert shutil.which('sh')
    assert _root(tmp_path / 'home', CORE / 'plugins' / 'clacoto-dsh') == str(CORE)


def _fake_core(path: Path) -> Path:
    """Каталог с приметой корня clacoto — запускателем логики на своём месте."""
    hook = path / 'harness' / 'claude_' / 'plugin' / 'claude_plugin_hook.py'
    hook.parent.mkdir(parents=True)
    hook.write_text('')
    return path


def _root(home: Path, dsh_root: Path) -> str:
    env = {k: v for k, v in os.environ.items() if k != 'CLACOTO_ROOT'}
    env.update(HOME=str(home), CLACOTO_DSH_ROOT=str(dsh_root))
    out = subprocess.run(['sh', '-c', f'. "{SCRIPT}"; clacoto_root'], env=env,
                         capture_output=True, text=True)
    return out.stdout.strip()
