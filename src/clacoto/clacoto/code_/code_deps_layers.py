"""
The inward boundary of `code_deps`: every reference from outside the core into it.

Search: layer boundary check, tool to core references, stop or look findings, seam
allowlist reading, diff-aware finding level, which line is new in the diff, findings of
the core/tools split.

The boundary rule of the split (`docs/clacoto.md`, `docs/ecosystem.md`): a tool must not
reach into the core — `code_deps_layers` walks the graph of `code_deps_graph.py` and
reports every edge from a non-core namespace into one of `CODE_DEPS_CORE` (re-exported
from the graph module, one list with the docs). A finding is `stop` when its line is new
or changed in the diff, `look` when it is existing debt — the same split `code_lint`
uses. The seam allowlist (`code_deps_allow.txt`, next to these modules) covers only the
designed extension seams; in a consumer project the adapter `clacoto_` stands on the
core side too. The stop/look machinery (`_level_of`, `_diff_lines`, `_parse_diff`) is
shared with the outward companions `code_deps_domains.py` and `code_deps_floors.py`,
which ask the same diff question about a different edge.
"""
import re
import subprocess
from pathlib import Path

from clacoto.clacoto.code_.code_deps_graph import (CODE_DEPS_CORE,
                                                   CODE_DEPS_PROJECT_ADAPTER,
                                                   code_deps_graph, _shown)

# A finding level: `stop` blocks the deploy, `look` is existing debt the report names.
CODE_DEPS_STOP = 'stop'
CODE_DEPS_LOOK = 'look'

# The diff that decides stop/look — the same hunk shape `code_lint` parses.
CODE_DEPS_DIFF_ADDED = re.compile(r'@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@')

# A reference into the core is a finding; the allowlist is only for the designed
# extension seams — `path:line: reason`, the `code_private_allow.txt` form.
CODE_DEPS_ALLOW_DEFAULT = 'code_deps_allow.txt'


def code_deps_layers(root='.', base='') -> list:
    """The boundary rule in force: every reference from outside the core into the core.

    Search: layer boundary check, tool imports core, core split findings.

    Args:
        root: anything `code_deps_graph` walks — a root or a single `.py` file (the
            edit gate calls it per file of the batch).
        base: git ref to compare against for the stop/look split; empty — the working
            tree against HEAD only.

    A finding is `{'file', 'line', 'level', 'kind', 'from', 'to', 'what'}`: `stop` on
    a line that is new or changed in the diff, `look` on existing debt — the
    `code_lint` model, no exemption for tests. Covered by `code_deps_allow.txt`
    does not become a finding.

    In a consumer project the adapter `clacoto_` stands on the core side
    (`CODE_DEPS_PROJECT_ADAPTER`): it may read the core, and a tool reading it is a
    finding like any tool → core edge. In the layer the adapter name carries no
    privilege — there is no such package there.
    """
    allow = _allow_list()
    diffs = {}
    out = []
    adapter = _project_adapter_core(root)

    for edge in code_deps_graph(root)['edges']:
        if not _is_core(edge['to'], adapter) or _is_core(edge['from'], adapter):
            continue
        for site in edge['sites']:
            if _allowed(site['file'], site['line'], allow):
                continue
            out.append({'file': site['file'], 'line': site['line'],
                        'level': _level_of(diffs, base, site['file'], site['line']),
                        'kind': site['kind'], 'from': edge['from'], 'to': edge['to'],
                        'what': f'{site["kind"]} reference into core `{edge["to"]}`'
                                + (f' ({", ".join(edge["names"])})' if edge['names'] else '')})
    return sorted(out, key=lambda one: (str(one['file']), one['line']))


def code_deps_layers_format(found) -> str:
    """The boundary report in words; no findings — the boundary is clean.

    Search: layer boundary report text.
    """
    if not found:
        return 'No references into the core from outside it.'

    stop = sum(1 for one in found if one['level'] == CODE_DEPS_STOP)
    out = [f'{len(found)} reference(s) into the core from outside it, '
           f'of them stop {stop}.']
    for one in found[:40]:
        out.append(f"  {one['level']:5} {_shown(one['file'])}:{one['line']} "
                   f"{one['from']} -> {one['to']}: {one['what']}")
    if len(found) > 40:
        out.append(f'  … and {len(found) - 40} more')
    return '\n'.join(out)


def _allow_list(path=None) -> list:
    """The seam allowlist: [(path glob, line glob, reason)]; a missing file is empty."""
    spot = Path(path) if path else Path(__file__).with_name(CODE_DEPS_ALLOW_DEFAULT)
    out = []
    if not spot.is_file():
        return out
    for raw in spot.read_text(encoding='utf-8', errors='replace').splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        parts = line.split(':', 2)
        if len(parts) >= 2:
            out.append((parts[0], parts[1], parts[2].strip() if len(parts) > 2 else ''))
    return out


def _project_adapter_core(root) -> bool:
    """Whether the walked tree is a consumer project, where the adapter stands in the core.

    The layer is `src/clacoto/`; a consumer project's own code is `.clacoto/tools/`
    (the same floors `_walk_spots` takes). A single file is judged by its path. Only
    in a project does `clacoto_` — the project's adapter to the layer — stand on the
    core side; the layer has no such package and keeps the rule unchanged.
    """
    base = Path(root)
    if base.is_file():
        parts = str(base).replace('\\', '/').split('/')
        return any(parts[i] == '.clacoto' and parts[i + 1] == 'tools'
                   for i in range(len(parts) - 1))
    if (base / 'src' / 'clacoto').is_dir():
        return False
    return (base / '.clacoto' / 'tools').is_dir()


def _is_core(ns: str, adapter: bool = False) -> bool:
    """Core by the split rule: the nested namespace, the old core names, the floors.

    `adapter` — the walked tree is a consumer project, so the project's adapter
    `clacoto_` stands on the core side too (`CODE_DEPS_PROJECT_ADAPTER`).
    """
    return (ns == 'clacoto' or ns.startswith('clacoto.') or ns in CODE_DEPS_CORE
            or (adapter and ns == CODE_DEPS_PROJECT_ADAPTER))


def _allow_entry(file, line, allow):
    """The allowlist entry covering `path:line` (`*` covers a whole file), or None."""
    import fnmatch
    text = str(file).replace('\\', '/')
    for entry in allow:
        if fnmatch.fnmatch(text, entry[0]) and fnmatch.fnmatch(str(line), entry[1]):
            return entry
    return None


def _allowed(file, line, allow) -> bool:
    """Whether `path:line` stands in the seam allowlist (`*` covers a whole file)."""
    return _allow_entry(file, line, allow) is not None


def _level_of(diffs, base, file, line) -> str:
    """`stop` on a line new or changed in the diff, `look` on existing debt.

    The diff of each repository touched is taken once and cached in `diffs`; outside
    a repository there is no history to compare — everything counts as fresh.
    """
    spot = str(Path(file).parent)
    if f'top:{spot}' not in diffs:
        try:
            got = subprocess.run(['git', '-C', spot, 'rev-parse', '--show-toplevel'],
                                 capture_output=True, text=True, check=True)
            diffs[f'top:{spot}'] = got.stdout.strip()
        except (subprocess.CalledProcessError, OSError):
            diffs[f'top:{spot}'] = ''
        if diffs[f'top:{spot}'] and diffs[f'top:{spot}'] not in diffs:
            diffs[diffs[f'top:{spot}']] = _diff_lines(base, Path(diffs[f'top:{spot}']))

    top = diffs[f'top:{spot}']
    if not top:
        return CODE_DEPS_STOP                       # no history to compare — all fresh

    info = diffs[top].get(str(Path(file).resolve()))
    if info is None:
        return CODE_DEPS_LOOK
    if info['new']:
        return CODE_DEPS_STOP
    return CODE_DEPS_STOP if any(one[0] <= line <= one[1] for one in info['ranges']) \
        else CODE_DEPS_LOOK


def _diff_lines(base: str, top: Path) -> dict:
    """Added line ranges per file against HEAD (and `base`) — the `code_lint` trio."""
    out = {}
    calls = [['diff', '-U0', 'HEAD'], ['diff', '-U0', '--cached']]
    if base:
        calls.insert(0, ['diff', '-U0', f'{base}...HEAD'])

    for args in calls:
        run = subprocess.run(['git', '-C', str(top), *args],
                             capture_output=True, text=True, check=False)
        if run.returncode == 0:
            _parse_diff(run.stdout, top, out)

    run = subprocess.run(['git', '-C', str(top), 'ls-files', '--others',
                          '--exclude-standard'],
                         capture_output=True, text=True, check=False)
    if run.returncode == 0:
        for one in run.stdout.splitlines():
            if one.strip():
                out[str((top / one).resolve())] = {'new': True, 'ranges': []}
    return out


def _parse_diff(text: str, top: Path, out: dict) -> None:
    """The `+`-side ranges of a `-U0` diff, folded per file."""
    current = None
    for line in text.splitlines():
        if line.startswith('+++ b/'):
            current = str((top / line[6:]).resolve())
            out.setdefault(current, {'new': False, 'ranges': []})
        elif line.startswith('--- /dev/null'):
            if current is not None:
                out[current] = {'new': True, 'ranges': []}
        elif line.startswith('+++ ') or line.startswith('diff --git '):
            current = None
        elif line.startswith('@@') and current is not None:
            got = CODE_DEPS_DIFF_ADDED.match(line)
            if got:
                start = int(got[1])
                count = int(got[2] or 1)
                if count:
                    out[current]['ranges'].append((start, start + count - 1))
