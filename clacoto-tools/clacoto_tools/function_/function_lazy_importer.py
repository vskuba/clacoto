"""Heavy libraries at call time, not at module import time: cached module attributes.

Search: lazy import heavy library, cached module attribute, deferred optional stack import,
Documentation: function_lazy_importer
module getattr lazy names

Every pytest worker collects every test file, so a heavy optional stack imported at module
top lands in all workers at once — the duplicated floor the suite's memory ceiling is judged
against. A module that needs a heavy name only at run time declares it in a table and gets
two things back:

* a PEP 562 `__getattr__` — the name is imported on the first attribute access and cached in
  the module globals, so `mod.Name` and `from mod import Name` keep answering exactly as with
  a top-level import;
* an `ensure` — a function that uses the names as module globals calls it first, so the
  globals are populated before the first use.

A test's `monkeypatch.setattr(mod, 'Name', stub)` keeps working: reading the attribute for
the patch imports and caches the real name, the patch replaces the cached global, and
`ensure` never overwrites a name already present — the stub stays until the patch is undone.

Usage:

    __getattr__, _lazy = function_lazy_importer(globals(), {
        'GoogleTranslator': ('deep_translator', 'GoogleTranslator'),
    })

    def translate_text(text, target='ru'):
        _lazy('GoogleTranslator')
        ...

A table value is `(module_path, attribute)`: the attribute of the imported module, or the
module itself when the attribute is `None` (`'pymysql': ('pymysql', None)`). The helper is
stdlib-only at import — it must not carry the weight it exists to defer.
"""
import importlib


def function_lazy_importer(module_globals: dict, table: dict):
    """A module's lazy heavy names: `(module __getattr__, ensure)` for a name table.

    Search: build module getattr for lazy imports, ensure lazy globals before use,
    lazy import table factory

    Args:
        module_globals: the module's `globals()` — the cache the names land in.
        table: `name -> (module_path, attribute)`; attribute `None` binds the module itself.

    Returns:
        `(__getattr__, ensure)`: assign the first to the module's `__getattr__`; call
        `ensure(*names)` (or `ensure()` for the whole table) before a function reads the
        names as globals. A name already in the globals — a test's stub — is never replaced.
    """
    def __getattr__(name):
        if name in table:
            module_path, attribute = table[name]
            module = importlib.import_module(module_path)
            value = module if attribute is None else getattr(module, attribute)
            module_globals[name] = value
            return value
        raise AttributeError(
            f'module {module_globals.get("__name__", "?")!r} has no attribute {name!r}')

    def ensure(*names):
        for name in (names or table):
            if name not in module_globals:
                __getattr__(name)

    return __getattr__, ensure
