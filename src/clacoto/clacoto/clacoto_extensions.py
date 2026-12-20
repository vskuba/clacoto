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
        "min_api_level": 1,                   # the canonical compatibility declaration (§4)
        "tool_roots": ["/abs/path/to/src"],   # directories whose subdirs are namespaces
        "hooks_floor": "/abs/path/hooks",     # optional, for the name-based extension points
        "scripts_floor": "/abs/path/scripts",
        "skills": "/abs/path/skills",
        "usage_signals": "my_extension.retro:usage_signals",
    }

Discovery is failure-soft (the `claude_plugin_ext` rule): a missing, broken or throwing
entry point degrades to "not present", never crashes the base. An extension that requires a
newer base than the one installed — by `min_base_version` or by `min_api_level`
(`clacoto.clacoto.clacoto_api.CLACOTO_API_LEVEL`) — is skipped. The registration schema is
versioned by `contract` independently of the base version.

This module is the DISCOVERY side only. It returns registrations and tool roots; the search
(`tool_find._roots`) appends the roots, the existing name-based extension points keep their
own route. Of the registration's fields the base consumes two today: `tool_roots` (the one
resolver `tool_find_roots.tool_find_roots_extension_rows`), and `usage_signals` — resolved and
called here (`clacoto_extensions_usage_signal_providers()`) so a pip-installed extension's contributed
signals reach the decisions report (`tool_.tool_usage_decisions`) in a consumer venv. Wiring
hooks/skills from a registration stays the extension's side.
`clacoto_extensions_report()` keeps the skipped registrations too, each with its reason —
what `cct status` (`clacoto.clacoto.clacoto_versions`) prints so a mismatch is never silent.

    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_extensions      # what is discovered
"""
import importlib
import importlib.metadata
import sys
from pathlib import Path

from clacoto.clacoto.clacoto_api import CLACOTO_API_LEVEL

# The standard entry-point group an extension declares its registration under.
CLACOTO_EXTENSIONS_GROUP = 'clacoto.extensions'
# The registration-schema version this reader understands.
CLACOTO_EXTENSIONS_CONTRACT = 1
# The base version for a checkout/submodule that is not pip-installed (keep in sync with
# pyproject.toml). A pip install reports its own version through importlib.metadata.
CLACOTO_BASE_VERSION = '0.1.70'


def clacoto_extensions() -> list:
    """Installed extensions as normalized registrations, discovered via entry points.

    Search: list installed extensions, extension registrations, discover extensions.

    Returns:
        list: one dict per usable extension — `{name, contract, min_base_version,
        min_api_level, tool_roots, hooks_floor, scripts_floor, skills, usage_signals}`.
        `tool_roots` are resolved `Path`s that exist as directories; the floors/skills are
        strings or empty. A broken entry point, an unknown contract, a duplicate name, a
        too-new `min_base_version` or a too-new `min_api_level` drops the extension —
        failure-soft, never an exception. The skipped ones keep their reason in
        `clacoto_extensions_report()`.
    """
    return [norm for norm, _name, problem, _version in _discover() if not problem]


def clacoto_extensions_report() -> list:
    """Every discovered registration with its compatibility verdict — what `cct status` prints.

    Search: extension compatibility report, skipped extensions with reasons, status registrations.

    Returns:
        list: one dict per entry point, in discovery order — the normalized registration
        (see `clacoto_extensions`) plus `version` (the pip distribution's, '' when unknown)
        and `problem` ('' when usable, else one line saying why it is skipped). A registration
        that did not load or is not a contract-1 dict appears as `{name, version, problem}`
        only — the report names it, never raises.
    """
    out = []
    for norm, name, problem, version in _discover():
        row = dict(norm) if norm is not None else {'name': name}
        row['version'] = version
        row['problem'] = problem
        out.append(row)
    return out


def clacoto_extensions_tool_roots() -> list:
    """The tool roots of every installed extension (pip mode), flat — the registrations' half.

    Search: extension tool roots for cct find, extension search roots.

    The search and the stats walk the ONE resolver `tool_.tool_find_roots
    .tool_find_roots_extension_rows`, which pairs these roots with the installed plugins'
    sidecar roots (the plugin mode, `docs/ecosystem.md`); this function serves the entry-point
    registrations only — the shape frozen for extensions (§4.1).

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


def clacoto_extensions_usage_signal_providers() -> list:
    """The declared `usage_signals` providers, both install modes — the one resolver the report uses.

    Search: discover usage signal providers, extension signals entry points, signals plugin sidecar.

    The contributed-signal seam of `docs/ecosystem.md` §3.3, discovered the way the search
    discovers roots: the `usage_signals = "module:func"` field of the `clacoto.extensions`
    registrations (the pip mode, this module) ∪ the `usage_signals` rows of the installed
    plugins' sidecar (the plugin mode, served by `clacoto_stats_plugin_usage_signals`). Every
    reference is resolved here, import failure captured per provider — a broken extension
    names its error to the probe, contributes nothing to the report, never crashes it. A
    reference discovered on both routes (pip-installed and enabled as a plugin) yields one
    provider row, the entry point keeping it.

    Returns:
        list[dict]: one row per provider, in discovery order —
        `{name, mode, ref, call, error}`; `call` the resolved callable (None when the import
        or the attribute failed, with `error` naming why), `mode` one of `'entry point'`,
        `'plugin sidecar'`.
    """
    rows, seen_refs = [], set()
    try:
        extensions = clacoto_extensions()
    except Exception:  # noqa: BLE001 — a broken pip discovery still leaves the plugin mode
        extensions = []
    for extension in extensions:
        ref = str(extension.get('usage_signals') or '').strip()
        if not ref or ref in seen_refs:
            continue
        seen_refs.add(ref)
        rows.append(_provider_row(extension.get('name') or ref, 'entry point', ref))
    try:
        from clacoto.clacoto.clacoto_stats_sections import clacoto_stats_plugin_usage_signals
        for name, ref, call, error in clacoto_stats_plugin_usage_signals():
            if not ref or ref in seen_refs:
                continue                     # the same provider the entry point already keeps
            seen_refs.add(ref)
            rows.append({'name': name or ref, 'mode': 'plugin sidecar', 'ref': ref,
                         'call': call, 'error': error})
    except Exception:  # noqa: BLE001 — no plugin mode here (a wheel ships no clacoto_path)
        pass
    return rows


def _provider_row(name: str, mode: str, ref: str) -> dict:
    """Resolve one `"module:func"` provider reference; the failure rides as the row's error."""
    module_name, _, attr = str(ref).partition(':')
    call, error = None, ''
    try:
        func = getattr(importlib.import_module(module_name), attr)
        call = func if callable(func) else None
        if call is None:
            error = f'{ref} is not callable'
    except Exception as exc:  # noqa: BLE001 — a broken provider degrades to "not present"
        error = f'{type(exc).__name__}: {exc}'
    return {'name': str(name or ref), 'mode': mode, 'ref': ref, 'call': call, 'error': error}


def _discover():
    """Every entry point as `(registration-or-None, name, problem, version)`; failure-soft per point.

    The one walk both public readers share: `clacoto_extensions()` keeps the rows without a
    problem, `clacoto_extensions_report()` keeps them all. A duplicate name, a too-new
    `min_base_version` or a too-new `min_api_level` is a problem string, never an exception.
    """
    try:
        points = importlib.metadata.entry_points(group=CLACOTO_EXTENSIONS_GROUP)
    except Exception:  # noqa: BLE001 — no metadata backend / broken install: nothing discovered
        return
    base = _version_tuple(_base_version())
    seen = set()
    for point in points:
        version = _point_version(point)
        registration = _load(point)
        if registration is None:
            yield None, point.name, 'the registration did not load', version
            continue
        norm = _normalize(registration, point.name)
        if norm is None:
            yield None, point.name, 'not a contract-1 registration dict', version
            continue
        problem = ''
        if norm['name'] in seen:
            problem = 'duplicate name'
        elif _version_tuple(norm['min_base_version']) > base:
            problem = (f'needs base version {norm["min_base_version"]}, '
                       f'installed {_base_version()}')
        elif norm['min_api_level'] > CLACOTO_API_LEVEL:
            problem = (f'needs base API level {norm["min_api_level"]}, '
                       f'installed {CLACOTO_API_LEVEL}')
        if not problem:
            seen.add(norm['name'])
        yield norm, norm['name'], problem, version


def _base_version() -> str:
    """The base's own version: the installed distribution's, else the checkout constant."""
    try:
        return importlib.metadata.version('clacoto')
    except importlib.metadata.PackageNotFoundError:
        return CLACOTO_BASE_VERSION


def _point_version(point) -> str:
    """The pip distribution version an entry point belongs to; '' when it cannot be read."""
    try:
        dist = getattr(point, 'dist', None)
        return dist.version if dist is not None else ''
    except Exception:  # noqa: BLE001 — a broken metadata backend names no version
        return ''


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
            'min_api_level': _api_level(registration.get('min_api_level')),
            'tool_roots': roots,
            'hooks_floor': str(registration.get('hooks_floor') or ''),
            'scripts_floor': str(registration.get('scripts_floor') or ''),
            'skills': str(registration.get('skills') or ''),
            'usage_signals': str(registration.get('usage_signals') or '')}


def _api_level(value) -> int:
    """A declared `min_api_level` as a non-negative int; absent or unreadable — 0 (no requirement)."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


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
    print(f'base version {_base_version()}, API level {CLACOTO_API_LEVEL}; '
          f'{len(found)} extension(s) via entry-point group {CLACOTO_EXTENSIONS_GROUP!r}')
    for extension in found:
        roots = ', '.join(str(one) for one in extension['tool_roots']) or '—'
        print(f"  {extension['name']} (min base {extension['min_base_version']}, "
              f"min API {extension['min_api_level']}): {roots}")
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
