"""`claude_plugin_session_test`: SessionStart ensures the plugin venv by requirements hash.

Три вещи, за которые здесь держатся: первая сессия заводит фоновую ставку venv (`Popen`
подменный — тест не ставит питонов и не ждёт pip); сессия с тем же хешем требований
молчит — переустановка только при смене хеша; хук никогда не ломает сессию — любой
ввод (и битый JSON, и чужой cwd) возвращает 0.

Домашний каталог и `CLAUDE_PLUGIN_DATA` подменные: тесты не трогают настоящую `~/.claude`.
"""
import json
from types import SimpleNamespace

import pytest

from claude_.plugin import claude_plugin_session


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    """Подменные home и data-каталог плагина: расклад одинаков везде."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(tmp_path / 'data'))


def _spawner(monkeypatch):
    """Подмена фонового запуска: список вызовов `(команда, kwargs)`."""
    calls = []

    def fake(cmd, **kw):
        calls.append((cmd, kw))
        return SimpleNamespace(pid=1)

    monkeypatch.setattr(claude_plugin_session, 'subprocess',
                        SimpleNamespace(Popen=fake, DEVNULL=None))
    return calls


def _settle_hash(tmp_path):
    """Записать хеш, как если бы фоновая ставка уже успела завершиться."""
    data = tmp_path / 'data'
    data.mkdir(parents=True, exist_ok=True)
    (data / claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE).write_text(
        claude_plugin_session._venv_requirements_hash(), encoding='utf-8')
    (data / 'venv-install.lock').unlink(missing_ok=True)


def test_first_session_kicks_install(tmp_path, monkeypatch):
    """Первый вызов: lock взят, фоновый скрипт ставит venv и пишет хеш требований."""
    calls = _spawner(monkeypatch)
    line = claude_plugin_session._ensure_venv()
    assert 'ставится в фоне' in line
    assert len(calls) == 1
    script = calls[0][0][-1]
    assert '-m venv' in script and 'pip install' in script
    assert claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE in script
    assert (tmp_path / 'data' / 'venv-install.lock').exists()


def test_same_hash_stays_silent(tmp_path, monkeypatch):
    """Хеш совпал — venv свежий: ни запуска, ни строки."""
    _spawner(monkeypatch)
    _settle_hash(tmp_path)
    assert claude_plugin_session._ensure_venv() == ''


def test_changed_requirements_reinstall(tmp_path, monkeypatch):
    """Хеш не совпал (требования поменялись) — фоновая переустановка."""
    calls = _spawner(monkeypatch)
    claude_plugin_session._ensure_venv()
    _settle_hash(tmp_path)
    (tmp_path / 'data' / claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE).write_text(
        'stale-hash', encoding='utf-8')
    assert 'ставится в фоне' in claude_plugin_session._ensure_venv()
    assert len(calls) == 2


def test_session_never_fails(monkeypatch):
    """Любой ввод — 0: битый JSON и чужой cwd не имеют права сломать сессию."""
    _spawner(monkeypatch)
    assert claude_plugin_session.claude_plugin_session_run(b'{deficit') == 0
    assert claude_plugin_session.claude_plugin_session_run(
        json.dumps({'cwd': '/nowhere/at/all'}).encode()) == 0