"""
Extension discovery: the base finds installed extensions and adds their tool roots.

Search: discover installed extensions, entry point tool roots, extension registration.

The dependency rule is base ← extensions (`docs/ecosystem.md`): an extension may read the
base, the base never reads an extension. So the base does not name, import or depend on any
extension — it **discovers** whatever is installed through the standard Python entry-point
group `clacoto.extensions` and adds the tool roots each registration declares. No registry
file, no environment variable, no hardcoded extension name lives here.

An extension ships an importable package with one entry point:

    [project.entry-points."clacoto.extensions"]
    my_extension = "my_extension.extension:extension"

resolving to a registration dict (contract 1):

    extension = {
        "contract": 1,
        "name": "my-extension",
        "min_base_version": "0.1",
        "tool_roots": ["/abs/path/to/src"],   # directories whose subdirs are namespaces
        "hooks_floor": "/abs/path/hooks",     # optional, for the name-based extension points
        "scripts_floor": "/abs/path/scripts",
        "skills": "/abs/path/skills",
        "usage_signals": "my_extension.retro:usage_signals",
    }

Discovery is failure-soft (the `claude_plugin_ext` rule): a missing, broken or throwing
entry point degrades to "not present", never crashes the base. An extension that requires a
newer base than the one installed is skipped. The registration schema is versioned by
`contract` independently of the base version.

This module is the DISCOVERY side only. It returns registrations and tool roots; the search
(`tool_find._roots`) appends the roots, the existing name-based extension points keep their
own route. Wiring hooks/skills/usage_signals from a registration is the extension's side.

    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_extensions      # what is discovered
"""
import importlib.metadata
import sys
from pathlib import Path

# The standard entry-point group an extension declares its registration under.
CLACOTO_EXTENSIONS_GROUP = 'clacoto.extensions'
# The registration-schema version this reader understands.
CLACOTO_EXTENSIONS_CONTRACT = 1
# The base version for a checkout/submodule that is not pip-installed (keep in sync with
# pyproject.toml). A pip install reports its own version through importlib.metadata.
CLACOTO_BASE_VERSION = '0.1.0'


def clacoto_extensions() -> list:
    """Installed extensions as normalized registrations, discovered via entry points.

    Search: list installed extensions, extension registrations, discover extensions.

    Returns:
        list: one dict per usable extension — `{name, contract, min_base_version,
        tool_roots, hooks_floor, scripts_floor, skills, usage_signals}`. `tool_roots` are
        resolved `Path`s that exist as directories; the floors/skills are strings or empty.
        A broken entry point, an unknown contract, a duplicate name or a too-new
        `min_base_version` drops the extension — failure-soft, never an exception.
    """
    try:
        points = importlib.metadata.entry_points(group=CLACOTO_EXTENSIONS_GROUP)
    except Exception:  # noqa: BLE001 — no metadata backend / broken install: nothing discovered
        return []
    base = _version_tuple(_base_version())
    out, seen = [], set()
    for point in points:
        registration = _load(point)
        if registration is None:
            continue
        norm = _normalize(registration, point.name)
        if norm is None or norm['name'] in seen:
            continue
        if _version_tuple(norm['min_base_version']) > base:
            continue                        # needs a newer base — skipped, not crashed
        seen.add(norm['name'])
        out.append(norm)
    return out


def clacoto_extensions_tool_roots() -> list:
    """The tool roots of every installed extension, flat — what the search appends.

    Search: extension tool roots for cct find, extension search roots.

    Returns:
        list[Path]: existing root directories, in discovery order, deduplicated by path.
    """
    out, seen = [], set()
    for extension in clacoto_extensions():
        for root in extension['tool_roots']:
            key = str(root)
            if key not in seen:
                seen.add(key)
                out.append(root)
    return out


def _base_version() -> str:
    """The base's own version: the installed distribution's, else the checkout constant."""
    try:
        return importlib.metadata.version('clacoto')
    except importlib.metadata.PackageNotFoundError:
        return CLACOTO_BASE_VERSION


def _load(point):
    """Resolve one entry point to its registration object; a callable is called."""
    try:
        obj = point.load()
        return obj() if callable(obj) else obj
    except Exception:  # noqa: BLE001 — a broken extension is "not present", never a crash
        return None


def _normalize(registration, fallback_name: str) -> dict | None:
    """One registration dict to the fixed schema; a wrong contract or shape is dropped."""
    if not isinstance(registration, dict):
        return None
    if registration.get('contract') != CLACOTO_EXTENSIONS_CONTRACT:
        return None
    name = str(registration.get('name') or fallback_name or '').strip()
    if not name:
        return None
    roots = []
    for item in registration.get('tool_roots') or []:
        try:
            path = Path(item).expanduser().resolve()
        except (TypeError, ValueError, OSError):
            continue
        if path.is_dir():
            roots.append(path)
    return {'name': name,
            'contract': CLACOTO_EXTENSIONS_CONTRACT,
            'min_base_version': str(registration.get('min_base_version') or '0'),
            'tool_roots': roots,
            'hooks_floor': str(registration.get('hooks_floor') or ''),
            'scripts_floor': str(registration.get('scripts_floor') or ''),
            'skills': str(registration.get('skills') or ''),
            'usage_signals': str(registration.get('usage_signals') or '')}


def _version_tuple(text: str) -> tuple:
    """`X.Y[.Z]` to a comparable tuple of ints; a trailing suffix or junk part is ignored."""
    parts = []
    for piece in str(text or '0').split('.')[:3]:
        digits = ''
        for char in piece:
            if char.isdigit():
                digits += char
            else:
                break
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def _main(argv) -> int:
    """CLI: print the discovered extensions and their tool roots."""
    found = clacoto_extensions()
    print(f'base version {_base_version()}; '
          f'{len(found)} extension(s) via entry-point group {CLACOTO_EXTENSIONS_GROUP!r}')
    for extension in found:
        roots = ', '.join(str(one) for one in extension['tool_roots']) or '—'
        print(f"  {extension['name']} (min base {extension['min_base_version']}): {roots}")
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
