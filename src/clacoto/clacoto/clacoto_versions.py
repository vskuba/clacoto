"""
Installed versions and API levels in one read-only report: the base and every extension.

Search: installed versions status, base and extension api levels, version mismatch report,
cct status, ecosystem compatibility overview.

The owner's decision (`docs/ecosystem.md` §4): each repository carries its own semver, and
compatibility is checked by the base's API level. This module answers "what is installed on
this machine, and does it fit together" — the base's version and API level, then every
extension's version, declared `min_api_level` and verdict. It reads only: the pip metadata,
the installed-plugins registry and the plugin manifests; nothing is written, no install is
refreshed.

Two discovery sources, merged by name (the pip entry point wins — the pip install is
canonical, the same rule as the report sections):

* **pip mode** — the `clacoto.extensions` entry-point registrations
  (`clacoto_extensions_report`, which keeps the skipped ones with their reason);
* **plugin mode** — the installed enabled clacoto-dependent plugins of the Claude Code
  registry (`clacoto_path` helpers); their version comes from `.claude-plugin/plugin.json`,
  their `min_api_level` from the manifest's `clacoto` registration block (the §3.1 fallback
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
import sys
from pathlib import Path

from clacoto.clacoto.clacoto_api import CLACOTO_API_LEVEL, clacoto_api_check
from clacoto.clacoto.clacoto_extensions import (_base_version, _version_tuple,
                                                clacoto_extensions_report)

# The manifest block a plugin-mode extension carries its registration in (§3.1 fallback).
CLACOTO_VERSIONS_MANIFEST_BLOCK = 'clacoto'
# The plugin manifest path inside an install directory.
CLACOTO_VERSIONS_MANIFEST = '.claude-plugin/plugin.json'


def clacoto_versions() -> dict:
    """The installed base and extensions with their versions, API levels and verdicts.

    Search: installed versions report, base api level and extension min api levels, mismatches.

    Returns:
        dict: `{'base': {name, version, api_level, source}, 'extensions': [{name, version,
        min_api_level, min_base_version, source, problem}], 'problems': N}`. `source` is
        `pip`/`checkout` for the base and `pip`/`plugin` for an extension; `problem` is '' when
        the extension fits, else one line saying what to update. Failure-soft throughout: a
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
    merged = {}
    for row in _plugin_rows():
        merged[row['name']] = row
    for row in _entry_rows():
        merged[row['name']] = row          # the pip install is canonical
    extensions = list(merged.values())
    return {'base': base, 'extensions': extensions,
            'problems': sum(1 for one in extensions if one['problem'])}


def clacoto_versions_text(report: dict) -> str:
    """The report as a short table with one line per mismatch — what `cct status` prints.

    Search: versions status table, mismatch lines, status report text.
    """
    base = report['base']
    lines = [f'clacoto {base["version"]} ({base["source"]}) — API level {base["api_level"]}']
    extensions = report['extensions']
    if not extensions:
        lines.append('no extensions discovered (entry points and installed plugins)')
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
        from clacoto_path import (_plugin_depends_on_clacoto,  # noqa: PLC0415 — the plugin-mode seam
                                  _plugin_install_entries, clacoto_path_plugin_enabled)
        entries = _plugin_install_entries(os.path.expanduser('~'))
    except Exception:  # noqa: BLE001 — no clacoto_path (a wheel) or a broken registry: no plugin mode
        return []
    out = []
    for name, install in entries:
        try:
            if not _plugin_depends_on_clacoto(install) or not clacoto_path_plugin_enabled(name):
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
