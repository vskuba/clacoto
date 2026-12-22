"""
Installed versions and API levels in one read-only report: the base and every extension.

Search: installed versions status, base and extension api levels, version mismatch report,
cct status, ecosystem compatibility overview.
Documentation: clacoto_extensions

The owner's decision (`docs/guide/ecosystem_versioning.md` §1): each repository carries its own semver, and
compatibility is checked by the base's API level. This module answers "what is installed on
this machine, and does it fit together" — the base's version and API level, then every
extension's version, declared `min_api_level` and verdict. It reads only: the pip metadata,
the installed-plugins registry and the plugin manifests; nothing is written, no install is
refreshed.

The universal side rides along (the tools row of the report, contract.md): the core no longer
carries the tools tree, so the `clacoto-tools` distribution is discovered in the metadata and
the row carries its version, the range the core declares (the core's own metadata wins, a
constant answers for a checkout) and an in-range verdict — a tools install outside the core's
range or a missing distribution is one honest line, never a hidden skew. Tools know nothing of
core; core is the one reading tools metadata.

Two discovery sources, merged by name (the pip entry point wins — the pip install is
canonical, the same rule as the report sections):

* **pip mode** — the `clacoto.extensions` entry-point registrations
  (`clacoto_extensions_report`, which keeps the skipped ones with their reason);
* **plugin mode** — the installed enabled clacoto-dependent plugins of the Claude Code
  registry (`clacoto_path` helpers); their version comes from `.claude-plugin/plugin.json`,
  their `min_api_level` from the manifest's `clacoto` registration block (the `docs/guide/ecosystem_versioning.md` §1 fallback
  for a plugin that is not pip-installed).

A mismatch is flagged, never hidden and never fatal: the report prints one line per problem
saying what to update, and the exit code stays 0 — a status command informs, it does not gate.

    cct status                     # the table
    cct status --json              # the report model
    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_versions
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

from clacoto.clacoto.clacoto_api import CLACOTO_API_LEVEL, clacoto_api_check
from clacoto.clacoto.clacoto_extensions import (_base_version, _version_tuple,
                                                clacoto_extensions_report)

# The manifest block a plugin-mode extension carries its registration in (`docs/guide/ecosystem_versioning.md` §1 fallback).
CLACOTO_VERSIONS_MANIFEST_BLOCK = 'clacoto'
# The plugin manifest path inside an install directory.
CLACOTO_VERSIONS_MANIFEST = '.claude-plugin/plugin.json'

# The pip distribution name of the universal side (contract.md); '' major means the face
# module is out of reach and the constant below answers for the tools major.
CLACOTO_TOOLS_DIST = 'clacoto-tools'
# The floor of the range the core builds against (contract.md: the lowest tools Y that
# carries what the core uses). The core's own distribution metadata overrides it when
# the split has landed and the core really declares the dependency.
CLACOTO_TOOLS_FLOOR = '1.0'
# The tools major fallback when `clacoto_tools.api` (the face module) is not importable.
CLACOTO_TOOLS_MAJOR_FALLBACK = 1
# In a monorepo checkout the workspace member sits beside the core's own tree: its manifest
# declares the tools version where pip metadata answers nothing (the `checkout` source).
# None derives the spot from the checkout root at read time; a test points it at one file.
CLACOTO_TOOLS_CHECKOUT_PYPROJECT: Path | None = None

# A PEP 508 specifier of one comparator: `>=1.0`, `<2`.
CLACOTO_VERSIONS_SPECIFIER = re.compile(r'(>=|<=|==|!=|>|<)\s*([0-9][0-9a-zA-Z.]*)')


def clacoto_versions() -> dict:
    """The installed base and extensions with their versions, API levels and verdicts.

    Search: installed versions report, base api level and extension min api levels, mismatches.

    Returns:
        dict: `{'base': {name, version, api_level, source}, 'tools': {name, source, version,
        range, major, fits, problem}, 'extensions': [{name, version,
        min_api_level, min_base_version, source, problem}], 'problems': N}`. `source` is
        `pip`/`checkout` for the base and `pip`/`plugin` for an extension; `problem` is '' when
        the extension fits, else one line saying what to update. The `tools` row is the universal
        side — `clacoto_tools_state()` in full. Failure-soft throughout: a
        broken registry, manifest or registration degrades alone, never raises.
    """
    try:
        import importlib.metadata
        importlib.metadata.version('clacoto')
        source = 'pip'
    except Exception:  # noqa: BLE001 — not pip-installed: the checkout constant answers
        source = 'checkout'
    base = {'name': 'clacoto', 'version': _base_version(),
            'api_level': CLACOTO_API_LEVEL, 'source': source}
    tools = clacoto_tools_state()
    merged = {}
    for row in _plugin_rows():
        merged[row['name']] = row
    for row in _entry_rows():
        merged[row['name']] = row          # the pip install is canonical
    extensions = list(merged.values())
    return {'base': base, 'tools': tools, 'extensions': extensions,
            'problems': sum(1 for one in extensions if one['problem'])
                      + (0 if tools['fits'] else 1)}


def clacoto_versions_text(report: dict) -> str:
    """The report as a short table with one line per mismatch — what `cct status` prints.

    Search: versions status table, mismatch lines, status report text.
    """
    base = report['base']
    lines = [f'clacoto {base["version"]} ({base["source"]}) — API level {base["api_level"]}',
             clacoto_tools_line(report['tools'])]
    extensions = report['extensions']
    if not extensions:
        lines.append('no extensions discovered (entry points and installed plugins)')
        if report['tools'].get('problem'):
            lines.append(f'{report["problems"]} mismatch(es) — update the base or the tools '
                         f'named above (cct status --json for the model)')
        return '\n'.join(lines)
    lines.append(f'extensions ({len(extensions)}):')
    width = max(len(one['name']) for one in extensions)
    for one in extensions:
        version = one['version'] or '?'
        lines.append(f'  {one["name"]:<{width}}  {version:<8} {one["source"]:<6} '
                     f'min API {one["min_api_level"]}'
                     + ('' if not one['problem'] else f'  MISMATCH: {one["problem"]}'))
    if report['problems']:
        lines.append(f'{report["problems"]} mismatch(es) — update the base or the extension '
                     f'named above (cct status --json for the model)')
    else:
        lines.append('all extensions fit the installed base')
    return '\n'.join(lines)


def clacoto_tools_state() -> dict:
    """The universal tools as the core sees them: where they live, their version, the verdict.

    Search: clacoto-tools version, tools range verdict, installed tools, missing tools
    distribution, out of range warning.

    The ONE reader of the tools side (contract.md: tools know nothing of core, core is the one
    reading tools metadata). The `clacoto-tools` distribution is discovered in the pip
    metadata — `source` is `installed`, and the range the core declares decides `fits`:
    metadata first, the floor constant plus the face major as the checkout fallback. In a
    monorepo checkout, where the member lives beside the core and pip says nothing, the
    member's own manifest speaks — `source` is `checkout`. Without either `source` is
    `missing`, `fits` is False and `problem` names the install —
    the base no longer carries the universal packages itself.

    Returns:
        dict: `{'name', 'source', 'version', 'range', 'major', 'fits', 'problem'}`. `source` is
        `installed`, `checkout` or `missing`; `version` is '' while missing; `range` is the
        specifier part of what the core declares (`>=1.0,<2`); `fits` is False for a missing
        distribution or a version outside that range; `problem` is '' or the one line saying
        what to update. Failure-soft throughout: a broken metadata backend degrades to the
        missing shape, never raises.
    """
    version, installed = '', False
    try:
        import importlib.metadata
        version = importlib.metadata.version(CLACOTO_TOOLS_DIST)
        installed = True
    except Exception:  # noqa: BLE001 — no distribution: the base carries no tools tree
        pass
    major = _tools_face_major()
    spec = _core_declared_tools_range() or f'>={CLACOTO_TOOLS_FLOOR},<{major + 1}'
    fits, problem = True, ''
    source = 'installed'
    if not installed:
        version = _tools_checkout_version()
        source = 'checkout' if version else 'missing'
    if version:
        fits = _range_fits(version, spec)
        if not fits:
            problem = (f'{CLACOTO_TOOLS_DIST} {version} is outside the range the core declares '
                       f'({CLACOTO_TOOLS_DIST}{spec}) — update the tools or the core')
    else:
        fits = False
        problem = (f'{CLACOTO_TOOLS_DIST} is not installed — install '
                   f'{CLACOTO_TOOLS_DIST}{spec}')
    return {'name': CLACOTO_TOOLS_DIST, 'source': source,
            'version': version, 'range': spec, 'major': major, 'fits': fits, 'problem': problem}


def clacoto_tools_line(tools: dict, verbose: bool = True) -> str:
    """The tools row in one line: what `cct status` and the find header print.

    Search: tools line for status, find header tools version, missing tools wording.
    """
    if tools['source'] == 'missing':
        face = f' — face major {tools["major"]}' if verbose else ''
        return f'{CLACOTO_TOOLS_DIST}: missing{face} — {tools.get("problem") or "not installed"}'
    warn = '' if tools['fits'] else f' — MISMATCH: {tools["problem"]}'
    return (f'{CLACOTO_TOOLS_DIST} {tools["version"]} ({tools["source"]}) — '
            f'core range {CLACOTO_TOOLS_DIST}{tools["range"]}{warn}')


def _tools_checkout_version() -> str:
    """The version the monorepo's workspace member declares beside this checkout; '' without it.

    Search: monorepo member version, checkout tools version, clacoto-tools pyproject version.
    The checkout root comes from `config_root_layer_checkout` (None in a wheel install, where
    only an installed distribution can answer), unless the module constant names one spot.
    """
    spot = CLACOTO_TOOLS_CHECKOUT_PYPROJECT
    if spot is None:
        from clacoto_tools.config_.config_root import config_root_layer_checkout  # noqa: PLC0415
        checkout = config_root_layer_checkout(__file__)
        if checkout is None:
            return ''
        spot = Path(checkout) / 'clacoto-tools' / 'pyproject.toml'
    try:
        import tomllib
        data = tomllib.loads(Path(spot).read_text(encoding='utf-8'))
        return str((data.get('project') or {}).get('version') or '')
    except (OSError, ValueError):
        return ''


def _tools_face_major() -> int:
    """The tools major from the face module (`clacoto_tools.api`); the constant without it."""
    try:
        import clacoto_tools.api  # noqa: PLC0415 — the face travels with the tools side
        return int(clacoto_tools.api.CLACOTO_TOOLS_API_MAJOR)
    except Exception:  # noqa: BLE001 — out of reach (a wheel without the root module): fallback
        return CLACOTO_TOOLS_MAJOR_FALLBACK


def _core_declared_tools_range() -> str:
    """The tools range the core's own distribution declares; '' for a checkout without metadata."""
    try:
        import importlib.metadata
        requires = importlib.metadata.requires('clacoto') or []
    except Exception:  # noqa: BLE001 — no core metadata: the constants answer
        return ''
    for line in requires:
        head = line.split(';')[0]                      # the marker half is not the name
        name = re.split(r'[<>=!~\[(\s]', head, maxsplit=1)[0].strip().lower().replace('_', '-')
        if name == CLACOTO_TOOLS_DIST:
            spec = head[len(name):].strip().strip('()')
            return spec
    return ''


def _range_fits(version: str, spec: str) -> bool:
    """Whether a X.Y.Z version sits inside `>=a.b,<c` — the contract's shape, plain arithmetic."""
    got = _version_tuple(version)
    found = CLACOTO_VERSIONS_SPECIFIER.findall(spec)
    if not got or not found:
        return True                                   # nothing to check the version against
    for op, bound in found:
        want = _version_tuple(bound)
        if not want:
            continue
        if ((op == '>=' and got < want) or (op == '>' and got <= want)
                or (op == '<=' and got > want) or (op == '<' and got >= want)
                or (op == '==' and got != want) or (op == '!=' and got == want)):
            return False
    return True


def _entry_rows() -> list:
    """The pip-mode rows: every entry-point registration, usable or skipped, with its verdict."""
    out = []
    try:
        report = clacoto_extensions_report()
    except Exception:  # noqa: BLE001 — a broken metadata backend discovers nothing
        return out
    for row in report:
        out.append({'name': row.get('name') or '?',
                    'version': row.get('version') or '',
                    'min_api_level': int(row.get('min_api_level') or 0),
                    'min_base_version': str(row.get('min_base_version') or ''),
                    'source': 'pip',
                    'problem': row.get('problem') or ''})
    return out


def _plugin_rows() -> list:
    """The plugin-mode rows: installed enabled clacoto-dependent plugins, read-only, failure-soft."""
    try:
        from clacoto.clacoto.clacoto_extensions import (  # noqa: PLC0415 — the plugin-mode seam
            clacoto_plugin_depends_on, clacoto_plugin_enabled,
            clacoto_plugin_registry_entries)
        entries = clacoto_plugin_registry_entries(os.path.expanduser('~'))
    except Exception:  # noqa: BLE001 — a broken registry: no plugin mode
        return []
    out = []
    for name, install in entries:
        try:
            if not clacoto_plugin_depends_on(install) or not clacoto_plugin_enabled(name):
                continue
            out.append(_plugin_row(name, Path(install)))
        except Exception:  # noqa: BLE001 — one plugin's failure degrades alone
            continue
    return out


def _plugin_row(name: str, install: Path) -> dict:
    """One plugin-mode extension: the manifest's version and registration block, with a verdict."""
    data = {}
    try:
        data = json.loads((install / CLACOTO_VERSIONS_MANIFEST).read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        pass
    block = data.get(CLACOTO_VERSIONS_MANIFEST_BLOCK)
    block = block if isinstance(block, dict) else {}
    try:
        min_api_level = max(0, int(block.get('min_api_level') or 0))
    except (TypeError, ValueError):
        min_api_level = 0
    min_base_version = str(block.get('min_base_version') or '')
    problem = clacoto_api_check(min_api_level, name)
    if not problem and min_base_version and _version_tuple(min_base_version) > _version_tuple(_base_version()):
        problem = (f'{name} needs base version {min_base_version}, '
                   f'installed {_base_version()} — update the base')
    if not problem and not block:
        problem = (f'{name} declares no registration (plugin mode, not pip-installed) — '
                   f'pip install -e the plugin or add the manifest `clacoto` block')
    return {'name': str(data.get('name') or name), 'version': str(data.get('version') or ''),
            'min_api_level': min_api_level, 'min_base_version': min_base_version,
            'source': 'plugin', 'problem': problem}


def _main(argv=None) -> int:
    """CLI: print the installed versions and API levels; `--json` for the model. Exit 0 always."""
    ap = argparse.ArgumentParser(prog='clacoto_versions',
                                 description='Installed versions and API levels: the base and '
                                             'every extension, read-only.')
    ap.add_argument('--json', action='store_true', help='print the report model as JSON')
    ns = ap.parse_args(argv)
    report = clacoto_versions()
    print(json.dumps(report, indent=2) if ns.json else clacoto_versions_text(report))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
