"""Discovery of the extension points: names on `sys.path`, broken modules, merging of answers.

    python3 scripts/claude_plugin/claude_plugin_ext_test.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import clacoto_tools.path  # noqa: F401,E402  — it lays the floors on the path itself

from clacoto.claude_ import claude_plugin_ext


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
        _floor(tmp_path, monkeypatch, broken='raise RuntimeError("broken")\n',
               whole='FLAG = "alive"\n')
        found = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        assert [m.FLAG for m in found if hasattr(m, 'FLAG')] == ['alive']

    def test_absent_family_empty(self):
        # No extension puts a module with such a prefix — empty, without a throw.
        assert claude_plugin_ext.claude_plugin_ext_modules('claude_session_ext_no_such_family_') == []

    def test_test_module_not_an_extension(self, tmp_path, monkeypatch):
        # The `_test` suffix — a pytest file, even though it falls under the prefix: importing a test
        # module as an extension — that is fixtures and a double import in every hook and panel.
        _floor(tmp_path, monkeypatch, flag='FLAG = 1\n', trap_test='FLAG = 2\n')
        found = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        assert [m.FLAG for m in found if hasattr(m, 'FLAG')] == [1]


class TestCalls:

    def test_results_in_name_order(self, tmp_path, monkeypatch):
        _floor(tmp_path, monkeypatch, b='def f(): return "B"\n', a='def f(): return "A"\n')
        assert claude_plugin_ext.claude_plugin_ext_call(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'f') == ['A', 'B']

    def test_missing_and_broken_functions_skipped(self, tmp_path, monkeypatch):
        _floor(tmp_path, monkeypatch, a='def f(): return 1\n', b='x = 1\n',
               c='def f():\n    raise ValueError("throw")\n', d='def f(): return 2\n')
        assert claude_plugin_ext.claude_plugin_ext_call(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'f') == [1, 2]

    def test_first_and_any(self, tmp_path, monkeypatch):
        _floor(tmp_path, monkeypatch, a='def f(): return ""\n', b='def f(): return "signal"\n',
               c='def g(): return False\n')
        assert claude_plugin_ext.claude_plugin_ext_first(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'f') == 'signal'
        assert claude_plugin_ext.claude_plugin_ext_first(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'f', default='none') == 'signal'
        assert not claude_plugin_ext.claude_plugin_ext_any(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'g')

    def test_merge_later_wins(self, tmp_path, monkeypatch):
        _floor(tmp_path, monkeypatch, a='def f(): return {"x": 1, "y": 1}\n',
               b='def f(): return {"y": 2}\n')
        assert claude_plugin_ext.claude_plugin_ext_merge(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION, 'f',
                                          default={'x': 0, 'z': 9}) == {'x': 1, 'y': 2, 'z': 9}


class TestWalkCost:
    """The walk is cheap and memoized: the panel calls the points dozens of times per table build,
    and a big floor (like `/tmp`) must not be listed whole on every call."""

    def test_directory_floor_is_not_walked_by_pkgutil(self, tmp_path, monkeypatch):
        """A directory floor is scanned by prefix directly: the generic `pkgutil.iter_modules`
        (a stat per entry, an open per subdirectory) is left only for floors that are not directories."""
        _floor(tmp_path, monkeypatch, alpha='FLAG = 1\n')
        seen = []

        def spy(path):
            seen.extend(path)
            return iter(())

        monkeypatch.setattr(claude_plugin_ext.pkgutil, 'iter_modules', spy)
        found = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        assert any(getattr(module, 'FLAG', None) == 1 for module in found)
        assert not any(os.path.isdir(entry or os.getcwd()) for entry in seen), \
            'a directory floor must not go through the generic walk'

    def test_package_extension_found(self, tmp_path, monkeypatch):
        """An extension may be a package (`claude_session_ext_<name>/__init__.py`), not only a file."""
        floor = tmp_path / 'floor'
        package = floor / 'claude_session_ext_pack'
        package.mkdir(parents=True)
        (package / '__init__.py').write_text('FLAG = "pack"\n', encoding='utf-8')
        monkeypatch.syspath_prepend(str(floor))
        found = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        assert any(getattr(module, 'FLAG', None) == 'pack' for module in found)

    def test_result_memoized_while_path_stays(self, tmp_path, monkeypatch):
        """Within the TTL and an unchanged `sys.path` the floors are walked once, not per call."""
        _floor(tmp_path, monkeypatch, alpha='FLAG = 1\n')
        # A machine plugin floor may carry an extension that mutates `sys.path` on import
        # (a harness lays its own floor there): the insert would invalidate the memo between
        # the two calls and the measurement would count a second walk. Measure on a path of
        # this test's own floor alone — the memo mechanics, not the machine's plugins.
        monkeypatch.setattr(sys, 'path', [str(tmp_path / 'floor')])
        walks = []
        real_names = claude_plugin_ext._claude_plugin_ext_floor_names
        monkeypatch.setattr(claude_plugin_ext, '_claude_plugin_ext_floor_names',
                            lambda entry, prefix: walks.append(entry) or real_names(entry, prefix))
        first = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        second = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        assert first == second and len(walks) == len(sys.path), 'the second call is answered from the memo'

    def test_new_floor_invalidates_the_memo(self, tmp_path, monkeypatch):
        """A launcher adds a floor mid-run: the path snapshot changes and the next call walks again."""
        _floor(tmp_path, monkeypatch, alpha='FLAG = 1\n')
        claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        other = tmp_path / 'other'
        other.mkdir()
        (other / 'claude_session_ext_beta.py').write_text('FLAG = 2\n', encoding='utf-8')
        monkeypatch.syspath_prepend(str(other))
        found = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        assert {getattr(module, 'FLAG', None) for module in found} >= {1, 2}

    def test_expired_memo_walks_again(self, tmp_path, monkeypatch):
        """Past the TTL the floors are walked again: a module appearing on a floor already on the
        path is picked up without a path change."""
        floor = tmp_path / 'floor'
        floor.mkdir()
        monkeypatch.syspath_prepend(str(floor))
        monkeypatch.setattr(claude_plugin_ext, 'CLAUDE_PLUGIN_EXT_TTL', 0.0)
        before = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        assert not any(getattr(module, 'FLAG', None) == 3 for module in before)
        (floor / 'claude_session_ext_late.py').write_text('FLAG = 3\n', encoding='utf-8')
        found = claude_plugin_ext.claude_plugin_ext_modules(claude_plugin_ext.CLAUDE_PLUGIN_EXT_SESSION)
        assert any(getattr(module, 'FLAG', None) == 3 for module in found)


def _floor(tmp_path, monkeypatch, **modules) -> str:
    # A floor with extension modules: {name without prefix: body}. The module name is marked
    # with the test directory: `importlib` caches into `sys.modules`, and the tmp floor is
    # its own for each test — without the mark the second test would get the first test's module.
    floor = tmp_path / 'floor'
    floor.mkdir(exist_ok=True)
    tag = re.sub(r'\W', '', tmp_path.name)

    for name, body in modules.items():
        (floor / f'claude_session_ext_{tag}_{name}.py').write_text(body, encoding='utf-8')

    monkeypatch.syspath_prepend(str(floor))

    return str(floor)


if __name__ == '__main__':
    import pytest

    sys.exit(pytest.main([__file__, '-q']))
