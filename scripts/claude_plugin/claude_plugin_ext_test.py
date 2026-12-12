"""Поиск точек расширения: имена на `sys.path`, битые модули, слияние ответов.

    python3 scripts/claude_plugin/claude_plugin_ext_test.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import clacoto_path  # noqa: F401,E402  — сам раскладывает этажи по пути

from claude_plugin import claude_plugin_ext


def _floor(tmp_path, monkeypatch, **modules) -> str:
    # Этаж с модулями расширения: {имя без префикса: тело}. Имя модуля помечается
    # каталогом теста: `importlib` кэширует в `sys.modules`, а tmp-этаж у каждого
    # теста свой — без метки второй тест получил бы модуль первого.
    floor = tmp_path / 'floor'
    floor.mkdir(exist_ok=True)
    tag = re.sub(r'\W', '', tmp_path.name)

    for name, body in modules.items():
        (floor / f'claude_session_ext_{tag}_{name}.py').write_text(body, encoding='utf-8')

    monkeypatch.syspath_prepend(str(floor))

    return str(floor)


class TestDiscovery:

    def test_module_on_path_found(self, tmp_path, monkeypatch):
        _floor(tmp_path, monkeypatch, alpha='FLAG = 1\n')
        found = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        assert any(getattr(module, 'FLAG', None) == 1 for module in found)

    def test_foreign_prefix_ignored(self, tmp_path, monkeypatch):
        floor = tmp_path / 'floor'
        floor.mkdir()
        (floor / 'claude_hook_ext_alpha.py').write_text('FLAG = 1\n', encoding='utf-8')
        monkeypatch.syspath_prepend(str(floor))
        assert not any(getattr(module, 'FLAG', None) == 1
                       for module in claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION))

    def test_broken_module_skipped(self, tmp_path, monkeypatch):
        _floor(tmp_path, monkeypatch, broken='raise RuntimeError("битый")\n',
               whole='FLAG = "живой"\n')
        found = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        assert [m.FLAG for m in found if hasattr(m, 'FLAG')] == ['живой']

    def test_absent_family_empty(self):
        # Ни одно расширение не кладёт модуля с таким префиксом — пусто, без броска.
        assert claude_plugin_ext.claude_plugin_ext_modules('claude_session_ext_нет_такой_семьи_') == []

    def test_test_module_not_an_extension(self, tmp_path, monkeypatch):
        # Суффикс `_test` — pytest-файл, хоть и попадает под префикс: импорт тестового
        # модуля как расширения — это фикстуры и двойной импорт в каждом хуке и панели.
        _floor(tmp_path, monkeypatch, flag='FLAG = 1\n', trap_test='FLAG = 2\n')
        found = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        assert [m.FLAG for m in found if hasattr(m, 'FLAG')] == [1]


class TestCalls:

    def test_results_in_name_order(self, tmp_path, monkeypatch):
        _floor(tmp_path, monkeypatch, b='def f(): return "B"\n', a='def f(): return "A"\n')
        assert claude_plugin_ext.claude_plugin_ext_call(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'f') == ['A', 'B']

    def test_missing_and_broken_functions_skipped(self, tmp_path, monkeypatch):
        _floor(tmp_path, monkeypatch, a='def f(): return 1\n', b='x = 1\n',
               c='def f():\n    raise ValueError("бросок")\n', d='def f(): return 2\n')
        assert claude_plugin_ext.claude_plugin_ext_call(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'f') == [1, 2]

    def test_first_and_any(self, tmp_path, monkeypatch):
        _floor(tmp_path, monkeypatch, a='def f(): return ""\n', b='def f(): return "сигнал"\n',
               c='def g(): return False\n')
        assert claude_plugin_ext.claude_plugin_ext_first(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'f') == 'сигнал'
        assert claude_plugin_ext.claude_plugin_ext_first(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'f', default='нет') == 'сигнал'
        assert not claude_plugin_ext.claude_plugin_ext_any(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'g')

    def test_merge_later_wins(self, tmp_path, monkeypatch):
        _floor(tmp_path, monkeypatch, a='def f(): return {"x": 1, "y": 1}\n',
               b='def f(): return {"y": 2}\n')
        assert claude_plugin_ext.claude_plugin_ext_merge(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'f',
                                          default={'x': 0, 'z': 9}) == {'x': 1, 'y': 2, 'z': 9}


if __name__ == '__main__':
    import pytest

    sys.exit(pytest.main([__file__, '-q']))
