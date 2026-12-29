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

A missing library answers with the line that installs it. `clacoto-tools` splits its optional
dependencies into topics (`[http]`, `[mysql]`, `[browser]`, …), so "pip install the package" is not
an answer anyone can act on: `function_lazy_importer_extra` reads the extras of the distribution
that is actually installed and names the one that carries the module, and the refusal the table
raises quotes it — still a `ModuleNotFoundError`, still catchable by anyone who handled it, with a
sentence a person can run.
"""
import importlib
import importlib.metadata


# An import name that differs from the distribution shipping it, past the dash-and-case spelling.
# The pair is what lets a refusal name a requirement line instead of a bare module name. Spelled as
# the code writes it (`PIL`, `bs4`); the lookup folds the case, so either half matches.
LAZY_IMPORT_DISTRIBUTIONS = {
    'bs4': 'beautifulsoup4',
    'Crypto': 'pycryptodome',
    'cv2': 'opencv-python-headless',
    'dotenv': 'python-dotenv',
    'fontTools': 'fonttools',
    'PIL': 'Pillow',
    'pythonjsonlogger': 'python-json-logger',
    'qdrant_client': 'qdrant-client',
    'pydantic_ai': 'pydantic-ai',
    'speech_recognition': 'SpeechRecognition',
    'tree_sitter': 'tree-sitter',
    'tree_sitter_language_pack': 'tree-sitter-language-pack',
    'yaml': 'PyYAML',
    'yoyo': 'yoyo-migrations',
}

# `{folded import name: distribution}` — the table above, spelled the way requirements are.
LAZY_IMPORT_ALIASES = {one.lower().replace('_', '-'): two for one, two in
                       LAZY_IMPORT_DISTRIBUTIONS.items()}

# A library named in this many topics is floor rather than a topic choice: the answer says so and
# points at the whole bag instead of pretending one topic owns it.
LAZY_IMPORT_FLOOR_WIDTH = 4

# `{module path: (extra names)}` — the answer is a fact about THIS install, so it is read once.
_LAZY_IMPORT_EXTRAS: dict = {}


def function_lazy_importer_extras(module_path: str) -> tuple:
    """The extras of `clacoto-tools` whose manifest declares a module; empty when none does.

    Search: which extra installs a module, optional dependency topic lookup, missing library hint

    Args:
        module_path: the import name a call asked for, dotted or bare (`'redis'`, `'yoyo.migrations'`).

    Returns:
        tuple: extra names in the manifest's own order (`('ai',)` for qdrant-client); `tools` —
            the bag of everything — drops out when a topic already carries the library, so the answer
            is the narrow choice. Empty when the interpreter carries no readable `clacoto-tools`
            metadata — a checkout on `PYTHONPATH` answers empty rather than inventing an install
            line — and `('base',)` for a library of the unconditional floor.
    """
    if module_path not in _LAZY_IMPORT_EXTRAS:
        _LAZY_IMPORT_EXTRAS[module_path] = _lazy_import_extras_scan(module_path)
    return _LAZY_IMPORT_EXTRAS[module_path]


def _lazy_import_extras_scan(module_path: str) -> tuple:
    """Read the requirements this install declares and collect the extras naming a module."""
    try:
        requires = importlib.metadata.distribution('clacoto-tools').requires or []
    except Exception:                        # noqa: BLE001 — no metadata here: say nothing false
        return ()
    wanted = _lazy_import_distribution(module_path)
    found, base = [], False
    for line in requires:
        name, _, marker = line.partition(';')
        if _lazy_import_distribution(name) != wanted:
            continue
        if 'extra ==' not in marker:
            base = True                       # the unconditional floor: every install carries it
            continue
        found.append(marker.split('extra ==', 1)[1].strip().strip('\"\''))
    if base and not found:
        return ('base',)
    # `tools` carries everything by definition: it answers only when no topic declares the library.
    narrow = tuple(one for one in found if one and one != 'tools')
    return narrow or tuple(one for one in found if one)


def _lazy_import_distribution(requirement: str) -> str:
    """The normalized distribution name of a requirement line or an import name."""
    for op in (' @ ', '~=', '==', '>=', '<=', '>', '<'):
        requirement = requirement.split(op)[0]
    name = requirement.split(';')[0].strip().split('.')[0].lower().replace('_', '-')
    name = LAZY_IMPORT_ALIASES.get(name, name)
    return name.lower().replace('_', '-')


def _lazy_import_refusal(fault: ModuleNotFoundError) -> str:
    """What a missing optional library answers with: the line that installs it, not just its name."""
    name = fault.name or ''
    extras = function_lazy_importer_extras(name)
    if not extras:
        return (f'{name} is not installed, and no extra of clacoto-tools declares it either: '
                f'pip install {name}')
    if extras == ('base',):
        return (f'{name} is not installed — it belongs to the base floor of clacoto-tools: '
                f'pip install "clacoto-tools"')
    if len(extras) >= LAZY_IMPORT_FLOOR_WIDTH:
        topics = ' '.join(f'[{one}]' for one in sorted(set(extras))[:3])
        return (f'{name} is not installed — it is the floor most topics of clacoto-tools carry: '
                f'pip install "clacoto-tools[tools]", or any topic of your own ({topics}, …)')
    return (f'{name} is not installed — it is optional in clacoto-tools: '
            f'pip install "clacoto-tools[{extras[0]}]"')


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
            try:
                module = importlib.import_module(module_path)
            except ModuleNotFoundError as fault:
                raise ModuleNotFoundError(_lazy_import_refusal(fault)) from fault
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
