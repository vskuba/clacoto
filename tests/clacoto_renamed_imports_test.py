"""`clacoto_renamed_imports_test`: production code imports only live module addresses.

A renamed path (`clacoto_tools.path.CLACOTO_PATH_RENAMED`) answers only in a checkout where the
alias finder is installed. A pip/wheel install has no finder, so an old-path import there
crashes with ModuleNotFoundError (a consumer suite: `No module named clacoto.sqllite3`
via slack_.slack_ -> browser.browser_profile). This guard scans every non-test module
under `src/clacoto/` and `hooks/` and fails listing each import of a renamed address —
with or without the `clacoto.` prefix, module-level, lazy or `import_module` alike.

Test files are out of the scan: the compat suites import the old paths on purpose (marked
COMPAT) to prove the finder still answers them. Bare data constants (a codemod rule table
naming an old address to rewrite it) are not imports and stay out too.

The scan reuses the dependency walk of `code_deps` (`_file_refs`) — no second parser of
module references lives here.
"""
from pathlib import Path

import clacoto_tools.path
from clacoto.clacoto.code_.code_deps import (CODE_DEPS_LAZY, CODE_DEPS_MODULE,
                                             CODE_DEPS_SKIP, CODE_DEPS_STRING,
                                             _file_refs, code_deps_is_test)
from clacoto_tools.file_.file_walk import file_walk
from clacoto.project.project import project_is_layer_dir

REPO = Path(__file__).resolve().parents[1]    # the repo root: this file lives in `tests/`

# The reference kinds that really import: module-level, lazy, import_module/__import__
# literals. CODE_DEPS_CONST (a bare dotted string) is data, not an import.
_IMPORT_KINDS = (CODE_DEPS_MODULE, CODE_DEPS_LAZY, CODE_DEPS_STRING)


def test_no_renamed_imports_in_production_modules():
    """No non-test module of src/clacoto or hooks imports a renamed path — a wheel would crash."""
    sites = _renamed_import_sites(REPO)
    lines = [f"{one['file']}:{one['line']}: {one['module']} "
             f"(renamed: {one['old']} -> {one['new']}; live address: {one['live']})"
             for one in sites]
    assert not sites, ('imports of renamed module paths — they only work under the alias '
                       'finder and crash a pip/wheel install:\n' + '\n'.join(lines))


def test_guard_catches_old_addresses_in_both_shapes(tmp_path):
    """The scan flags an old address with and without the prefix (lazy and dynamic too),
    and lets the live address, a data constant and a test file pass."""
    pkg = tmp_path / 'src' / 'clacoto' / 'toy'
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text('', encoding='utf-8')
    (pkg / 'old_prefixed.py').write_text('import clacoto.sqllite3.sqllite3_\n', encoding='utf-8')
    (pkg / 'old_bare.py').write_text('from sqllite3.sqllite3_ import sqllite3_copy_readonly\n',
                                     encoding='utf-8')
    (pkg / 'old_lazy.py').write_text('def f():\n    import clacoto.translator_.translator_\n',
                                     encoding='utf-8')
    (pkg / 'old_dynamic.py').write_text('import importlib\n'
                                        "importlib.import_module('clacoto.sqllite3.sqllite3_')\n",
                                        encoding='utf-8')
    (pkg / 'live.py').write_text('from clacoto_tools.sqlite3_.sqlite3_ import sqlite3_readonly_copy\n',
                                 encoding='utf-8')
    (pkg / 'data.py').write_text("RULES = {'sqllite3.sqllite3_': 'sqlite3_.sqlite3_'}\n",
                                 encoding='utf-8')
    (pkg / 'old_test.py').write_text('import clacoto.sqllite3.sqllite3_\n', encoding='utf-8')
    hook = tmp_path / 'src' / 'clacoto' / 'hook_' / 'claude_hook'
    hook.mkdir(parents=True)
    (hook / 'claude_hook_old.py').write_text('import sqllite3\n', encoding='utf-8')

    sites = _renamed_import_sites(tmp_path)
    caught = {(one['file'], one['module']) for one in sites}
    assert caught == {
        ('src/clacoto/toy/old_prefixed.py', 'clacoto.sqllite3.sqllite3_'),
        ('src/clacoto/toy/old_bare.py', 'sqllite3.sqllite3_'),
        ('src/clacoto/toy/old_lazy.py', 'clacoto.translator_.translator_'),
        ('src/clacoto/toy/old_dynamic.py', 'clacoto.sqllite3.sqllite3_'),
        ('src/clacoto/hook_/claude_hook/claude_hook_old.py', 'sqllite3'),
    }
    prefixed = next(one for one in sites if one['file'].endswith('old_prefixed.py'))
    assert prefixed['old'] == 'sqllite3.sqllite3_'          # the longest registered prefix wins
    assert prefixed['live'] == 'clacoto_tools.sqlite3_.sqlite3_'


# ── implementation details ──


def _renamed_import_sites(root: Path) -> list:
    """Every import of a renamed address in the non-test modules of src/clacoto and hooks.

    Returns [{'file', 'line', 'module', 'old', 'new', 'live'}] sorted by file and line:
    the import as written, the registered rename it names, and the live address to use.
    """
    sites = []
    for spot in (root / 'src' / 'clacoto', root / 'hooks'):
        if not spot.is_dir():
            continue
        for path in file_walk(spot, ('.py',), skip=CODE_DEPS_SKIP, prune=project_is_layer_dir):
            if code_deps_is_test(path):
                continue
            for ref in _file_refs(path):
                if ref['kind'] not in _IMPORT_KINDS:
                    continue
                old = _renamed_old_of(ref['module'])
                if not old:
                    continue
                sites.append({'file': str(path.relative_to(root)), 'line': ref['line'],
                              'module': ref['module'], 'old': old,
                              'new': clacoto_tools.path.CLACOTO_PATH_RENAMED[old],
                              'live': _live_address(ref['module'])})
    return sorted(sites, key=lambda one: (one['file'], one['line']))


def _renamed_old_of(address: str) -> str:
    """The longest registered old key an import address names — with or without the prefix.

    Both spellings are tried (`clacoto.sqllite3.sqllite3_` and `sqllite3.sqllite3_`): the
    rename table writes the bare address, while layer code imports the prefixed one. The
    longest key wins, as in `clacoto_path_fold_renamed` — a module's own move outranks the
    fold of the namespace it sits in.
    """
    forms = [address]
    if address.startswith('clacoto.'):
        forms.append(address[len('clacoto.'):])
    else:
        forms.append('clacoto.' + address)
    best = ''
    for form in forms:
        for old in clacoto_tools.path.CLACOTO_PATH_RENAMED:
            if (form == old or form.startswith(old + '.')) and len(old) > len(best):
                best = old
    return best


def _live_address(address: str) -> str:
    """The import address with its renames folded — the prefix kept as it was written."""
    prefixed = address.startswith('clacoto.')
    bare = address[len('clacoto.'):] if prefixed else address
    folded = clacoto_tools.path.clacoto_path_fold_renamed(bare)
    return 'clacoto_tools.' + folded if prefixed else folded
