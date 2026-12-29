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

## 4. A missing library names the line that installs it

`clacoto-tools` splits its optional dependencies into topics (`[http]`, `[mysql]`, `[browser]`,
…), so "install the package" is not an answer a person can act on. When a lazy name cannot be
imported, the helper raises `ModuleNotFoundError` — the type a caller already catches — with the
extra that carries it:

```
qdrant_client is not installed — it is optional in clacoto-tools:
pip install "clacoto-tools[ai]"
```

`function_lazy_importer_extras(module_path)` answers the extra names for a module, reading the
requirements of the distribution that is actually installed: a library of the unconditional floor
answers `('base',)`, one named by four or more topics answers the whole-bag line, and a library no
extra declares — `osmium`, `fastembed`, `x402` — is named as the person's own dependency. An
interpreter with no readable metadata for the package (a bare checkout on `PYTHONPATH`) answers an
empty tuple rather than inventing an install line.

## 5. Known problems

- The attribute is imported on first access. A module that never touches the name never pays
  for the import, but a test that patches it does pay once.
- The table is the single list of lazy names. A name used without `_lazy` and not present in the
  globals raises `NameError`.
- A failed import is not cached as a valid value. The next access tries again.
- The helper must stay stdlib-only at import. Do not import the heavy library in the module that
  calls it; reading the install answer needs `importlib.metadata`, which is stdlib too.
- The install hint describes THIS interpreter's install. A stale copy of the distribution (built
  while the manifest spelled its extras differently) answers from its own metadata, not from the
  checkout the code is being read from.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4fa17cbc
function_lazy_importer ab1dc91d
-->
