# Function lazy importer — heavy imports at call time, cached module attributes

> Declare optional heavy names in a table and get a module-level `__getattr__` plus an `ensure` helper that imports only when used.

Search: lazy import heavy library, cached module attribute, deferred optional import, module getattr lazy names, avoid top-level heavy import

## 1. What it is for

`function_lazy_importer(module_globals, table)` returns `__getattr__` and an `ensure` helper.
`__getattr__` follows PEP 562: the first attribute access imports the name and caches it in the
module globals. `ensure` populates the globals before a function uses them. A table value is
`(module_path, attribute)`, or `(module_path, None)` to return the module itself.

The helper is stdlib-only at import, so it does not carry the weight it defers.

## 2. How to call

```python
from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

__getattr__, _lazy = function_lazy_importer(globals(), {
    'GoogleTranslator': ('deep_translator', 'GoogleTranslator'),
    'pymysql': ('pymysql', None),
})

def translate_text(text):
    _lazy('GoogleTranslator')
    return GoogleTranslator(source='auto', target='en').translate(text)
```

Assign the returned `__getattr__` at module level. Call `_lazy(name)` before using the name as a
module global in a function.

## 3. Worked example

A test can still replace a lazy name with a stub:

```python
import my_module

def test_translate(monkeypatch):
    monkeypatch.setattr(my_module, 'GoogleTranslator', FakeTranslator)
    assert my_module.translate_text('hello')
```

Reading the attribute for the patch imports and caches the real name. The patch replaces the
cached global, and `ensure` does not overwrite a name that is already present.

## 4. Known problems

- The attribute is imported on first access. A module that never touches the name never pays
  for the import, but a test that patches it does pay once.
- The table is the single list of lazy names. A name used without `_lazy` and not present in the
  globals raises `NameError`.
- A failed import is not cached as a valid value. The next access tries again.
- The helper must stay stdlib-only. Do not import the heavy library in the module that calls it.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          3dfb98e1
function_lazy_importer d3a9f6c0  unverified
-->
