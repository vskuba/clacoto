"""The frozen-surface guard: an extension may import the base only through its public face.

Search: frozen surface guard, extension import check, off-surface clacoto imports,
private phantom unfrozen, API names coverage, production import stop.
Documentation: code_eco

The base's plugin-facing surface is two-tier (`docs/reference/api_names.md`): the core — the nested
`clacoto.clacoto.*` and the core-in-place packages of `code_deps.CODE_DEPS_CORE` — may be crossed
only at the frozen `module:name` pairs of `clacoto_api.CLACOTO_API_NAMES`; every other package
under `src/clacoto/` is a universal tool, and its public names are surface as they stand. This
walks a repo's Python files and flags every import of the base's namespaces that leaves
that face (`docs/reference/api_names.md`, guard iii): `private` — an underscore-prefixed name or module,
internals; `phantom` — a module the base does not have; `unfrozen` — a public core name with no
line in the frozen list, to be frozen with a level bump. A module-level import of an existing
public module passes in either tier: importing the module is reaching the face, not a name behind
it. Constants that merely look like modules — an entry-point group name, an `importorskip` probe —
are not import sites; only `import`, `from`, lazy imports and `import_module` calls are judged.

Nothing here knows an extension: the list of frozen names is read live from its declaration, the
package layout from the base tree this module ships in. The base repo itself is the surface — the
`api` check there holds names and level together; this guard runs where a repo CONSUMES the face.
In a PRODUCTION file — any file that is not a test by the naming convention (`*_test.py`,
`test_*.py`) — an off-surface import is always `stop`: shipped code crosses the base only on its
face, committed debt included, because leaving it in place keeps the next refactor of that file
inside the internals it should already have left. In a test file the stop/look split is the
`code_eco` one: a finding on a new or changed line is `stop`, one on an already-committed line is
`look` — existing test debt is a survey, adding to it is not.

    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_surface [root] [--base REF]
"""
import importlib.util
import sys
from pathlib import Path

from clacoto_tools.file_.file_walk import file_walk
from clacoto.project.project import project_is_layer_dir
from clacoto.clacoto.clacoto_api import CLACOTO_API_NAMES
from clacoto.clacoto.code_.code_deps import (CODE_DEPS_CONST, CODE_DEPS_CORE, CODE_DEPS_SKIP,
                                             CODE_DEPS_STOP, _file_refs, _level_of, _shown)

# The finding kinds, one per way an import can leave the surface.
CODE_SURFACE_PRIVATE = 'private'
CODE_SURFACE_PHANTOM = 'phantom'
CODE_SURFACE_UNFROZEN = 'unfrozen'

# The root packages of the base: the core `clacoto` and its tools dependency `clacoto_tools`.
# Anything else named `clacoto_something` is a sibling extension — not this contract.
CODE_SURFACE_ROOTS = ('clacoto', 'clacoto_tools')

# The core package directory: `clacoto.<pkg>` lives under it. Core is a regular package now;
# the universal tools are a separate regular package `clacoto_tools` with its own root and
# version. No PEP 420 namespace slices are merged into `clacoto` anymore.
CODE_SURFACE_PKG = Path(__file__).resolve().parent.parent.parent
CODE_SURFACE_PACKAGES = (CODE_SURFACE_PKG,)
try:
    _surface_tools_spec = importlib.util.find_spec('clacoto_tools')
    CODE_SURFACE_TOOLS_PKG = (Path(_surface_tools_spec.origin).resolve().parent
                              if _surface_tools_spec is not None and _surface_tools_spec.origin
                              else None)
except Exception:                            # noqa: BLE001 — absent tools leave only the core
    CODE_SURFACE_TOOLS_PKG = None
try:
    from importlib.metadata import version as _surface_version
    CODE_SURFACE_TOOLS_VERSION = _surface_version('clacoto-tools')
except Exception:                            # noqa: BLE001 — a source tree may carry no metadata
    CODE_SURFACE_TOOLS_VERSION = ''


# Layer roots: the checkout roots or site-packages directories around the package roots.
CODE_SURFACE_LAYER = tuple(dict.fromkeys(
    [path for package in CODE_SURFACE_PACKAGES
     for path in (package.parent, package.parent.parent)]
    + ([CODE_SURFACE_TOOLS_PKG.parent, CODE_SURFACE_TOOLS_PKG.parent.parent]
       if CODE_SURFACE_TOOLS_PKG is not None else [])))

# The frozen names as they are declared now — one set for lookups, never a copied list.
CODE_SURFACE_FROZEN = frozenset(CLACOTO_API_NAMES)

# The floors where the core-in-place packages stand top-level: the package slices themselves
# (`src/clacoto/project`) and, on a checkout root, its `hooks/` and `scripts/` floors. An
# installed wheel ships none of them top-level, so a top-level core import there is a phantom,
# which is the truth. The base root keeps its floors even though `clacoto_path.py` now comes
# from the tools distribution beside them.
CODE_SURFACE_FLOORS = (*CODE_SURFACE_PACKAGES, *(
    layer / name
    for layer in CODE_SURFACE_LAYER
    if (layer / 'hooks').is_dir() or (layer / 'scripts').is_dir()
    for name in ('hooks', 'scripts')))


def code_surface_findings(root='.', base='') -> list[dict]:
    """The off-surface imports of the base in one repo: what the public face does not allow.

    Search: off-surface import findings, frozen surface guard walk.

    Args:
        root: the repo whose Python files are walked — a consumer of the base, not the base.
        base: git ref the stop/look split compares against (empty — HEAD and the working tree).

    Returns:
        list[dict]: `{'file', 'line', 'name', 'kind', 'level', 'what'}` per finding, sorted by
        place. `name` is the dotted module for a module finding and `module:name` for a name one;
        `kind` is `private`, `phantom` or `unfrozen`; `level` — `stop` in a production file,
        on a new or changed line of a test file, `look` on an already-committed line of a test
        file. Imports of roots other than the base's, public names of
        a universal tool, and module-level imports of an existing public module are on the face —
        no entry. A broken file is skipped silently, as in `code_deps`.
    """
    top = Path(root)
    diffs, found, seen = {}, [], set()
    for path in file_walk(top, ('.py',), skip=CODE_DEPS_SKIP, prune=project_is_layer_dir):
        production = _is_production(path)
        for ref in _file_refs(path):
            if ref['kind'] == CODE_DEPS_CONST:
                continue        # a dotted constant is not an import site: an entry-point
                                # group name or an `importorskip` probe, judged at runtime
            for one in _surface_verdicts(ref):
                key = (str(path), ref['line'], one['name'])
                if key in seen:
                    continue
                seen.add(key)
                level = (CODE_DEPS_STOP if production
                         else _level_of(diffs, base, str(path), ref['line']))
                found.append({'file': str(path), 'line': ref['line'], 'level': level, **one})
    return sorted(found, key=lambda one: (one['file'], one['line'], one['name']))


def code_surface_format(found) -> str:
    """The surface report in words; no findings — the repo crosses the base only on its face.

    Search: surface guard report text.
    """
    if not found:
        return 'No off-surface imports of the base.'
    stop = sum(1 for one in found if one['level'] == CODE_DEPS_STOP)
    out = [f'{len(found)} off-surface import(s), of them stop {stop}.']
    for one in found[:40]:
        out.append(f"  {one['level']:5} {_shown(one['file'])}:{one['line']} "
                   f"{one['kind']}: {one['what']}")
    if len(found) > 40:
        out.append(f'  … and {len(found) - 40} more')
    return '\n'.join(out)


def _surface_verdicts(ref) -> list:
    """The off-surface findings of one import reference, empty when it stands on the face.

    Search: surface verdict per import, private phantom unfrozen flags.

    A leading underscore in any module segment, or a module the base does not have, is a
    finding on the module itself — names inside it are not judged further. A name equal to
    its module (`import a.b`) or a module inside it (`from pkg import module`, checked on the
    base's disk) is a module-level import and passes; a private name is a finding in any tier;
    a public name crossing into the core needs a line in the frozen list.
    """
    module = ref['module']
    if module.split('.')[0] not in CODE_SURFACE_ROOTS and module.split('.')[0] not in CODE_DEPS_CORE:
        return []                             # a sibling's or the repo's own namespace
    if any(one.startswith('_') for one in module.split('.')):
        return [{'name': module, 'kind': CODE_SURFACE_PRIVATE,
                 'what': f'private module `{module}` — internals are not surface'}]
    if not _module_on_base(module):
        return [{'name': module, 'kind': CODE_SURFACE_PHANTOM,
                 'what': f'module `{module}` is not in the base clacoto tree'}]

    core = _is_core_tier(module)
    out = []
    for name in ref['names']:
        if name == module or _module_on_base(f'{module}.{name}'):
            continue                                  # a module-level import — the face itself
        if name.startswith('_'):
            out.append({'name': f'{module}:{name}', 'kind': CODE_SURFACE_PRIVATE,
                        'what': f'private name `{module}:{name}` — internals are not surface'})
        elif core and f'{module}:{name}' not in CODE_SURFACE_FROZEN:
            out.append({'name': f'{module}:{name}', 'kind': CODE_SURFACE_UNFROZEN,
                        'what': f'core name `{module}:{name}` is not in CLACOTO_API_NAMES — '
                                f'freeze it with a level bump'})
    return out


def _is_production(path: Path) -> bool:
    """Whether this file ships: the naming convention says a test ends with `_test.py` or starts with `test_`.

    Search: production file test naming convention, shipped code vs tests split

    The same convention the debt survey counts by: what is not named a test ships, and a shipped
    off-surface import is a stop, not a look. `conftest.py` and the files of a `tests` folder
    are the suite's own helpers and do not ship.
    """
    name = path.name
    return not (name.endswith('_test.py') or name.startswith('test_') or name == 'conftest.py'
                or path.parent.name == 'tests')


def _is_core_tier(dotted: str) -> bool:
    """Whether this module stands on the core side, where only frozen names may be crossed.

    Search: core tier of a module, nested core and core-in-place packages.

    The nested `clacoto.clacoto.*`, the core-in-place packages named by `CODE_DEPS_CORE` —
    whether reached through the `clacoto.` package or top-level on a checkout floor — and the
    root bootstrap `clacoto_path`; the package root itself is core plumbing. Everything else
    under `clacoto.` is a universal tool.
    """
    parts = dotted.split('.')
    if parts[0] in CODE_DEPS_CORE:
        return True
    if parts[0] != 'clacoto':
        return False
    return len(parts) == 1 or parts[1] == 'clacoto' or parts[1] in CODE_DEPS_CORE


def _module_on_base(dotted: str) -> bool:
    """Whether this dotted module exists in the base tree this guard was shipped with.

    Search: base module existence on disk, clacoto tree layout check.

    `clacoto.<pkg>.<mod>` steps down the package directory — every middle segment a package,
    the last a package or a module file; `clacoto_path` is the one top-level module, looked for
    beside the package directory; a core-in-place package of `CODE_DEPS_CORE` is looked for on
    the checkout floors (`CODE_SURFACE_FLOORS`), where it stands top-level. The tree is read
    from this file's own place, so the check judges imports against the base that answers them.
    """
    parts = dotted.split('.')
    if parts[0] == 'clacoto_tools':
        return (CODE_SURFACE_TOOLS_PKG is not None
                and _steps_to(CODE_SURFACE_TOOLS_PKG, parts[1:]))
    if parts[0] != 'clacoto':
        if parts[0] not in CODE_DEPS_CORE:
            return False
        return any(_steps_to(one, parts) for one in CODE_SURFACE_FLOORS)
    return any(_steps_to(package, parts[1:]) for package in CODE_SURFACE_PACKAGES)


def _steps_to(floor: Path, parts) -> bool:
    """Whether the dotted path steps down from this floor: packages in the middle, a leaf last."""
    if not parts:                                 # `import clacoto`: the package root itself
        return floor.is_dir()
    spot = floor / parts[0]
    for index, one in enumerate(parts[1:], 1):
        if not spot.is_dir():
            return False
        spot = spot / one
    return spot.is_dir() or spot.with_suffix('.py').is_file()


def _main(argv) -> int:
    """CLI: `code_surface [root] [--base REF]`; the exit code is the stop count."""
    args = list(argv)
    base = ''
    if '--base' in args:
        index = args.index('--base')
        base = args[index + 1] if index + 1 < len(args) else ''
        del args[index:index + 2]
    root = args[0] if args else '.'
    found = code_surface_findings(root, base=base)
    print(code_surface_format(found))
    return sum(1 for one in found if one['level'] == CODE_DEPS_STOP)


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
