"""
The inward boundary of `code_deps`: every reference from outside the core into it.

Search: layer boundary check, tool to core references, stop or look findings, seam
allowlist reading, diff-aware finding level, which line is new in the diff, findings of
the core/tools split, the frozen public face a consumer may cross.
Documentation: code_deps

The boundary rule of the split (`docs/guide/clacoto.md`, `docs/guide/ecosystem.md`): a tool must not
reach into the core — `code_deps_layers` walks the graph of `code_deps_graph.py` and
reports every edge from a non-core namespace into one of `CODE_DEPS_CORE` (re-exported
from the graph module, one list with the docs). A finding is `stop` when its line is new
or changed in the diff, `look` when it is existing debt — the same split `code_lint`
uses. The seam allowlist (`code_deps_allow.txt`, next to these modules) covers only the
designed extension seams; in a consumer project the adapter `clacoto_` stands on the
core side too. Rules 3 and 4 of `docs/guide/ecosystem.md` §1.1 add the exception a namespace
alone cannot show: a **consumer** — a plugin or a project tool — may reach the core
through its public API, so a site naming only frozen `module:name` pairs of
`clacoto_api.CLACOTO_API_NAMES` stands on the face and is not a finding (the same list
`code_surface` guards by name). Inside the base's own `src/clacoto/` floor the face does
not apply: rule 2 forbids a universal tool to reach the core at all, frozen name
included. The stop/look machinery (`_level_of`, `_diff_lines`, `_parse_diff`) is shared
with the outward companions `code_deps_domains.py` and `code_deps_floors.py`, which ask
the same diff question about a different edge.
"""
import re
import subprocess
from pathlib import Path

from clacoto.clacoto.clacoto_api import CLACOTO_API_NAMES
from clacoto.clacoto.code_.code_deps_graph import (CODE_DEPS_CORE,
                                                   CODE_DEPS_PROJECT_ADAPTER,
                                                   code_deps_graph, _file_refs, _shown)

# A finding level: `stop` blocks the deploy, `look` is existing debt the report names.
CODE_DEPS_STOP = 'stop'
CODE_DEPS_LOOK = 'look'

# The diff that decides stop/look — the same hunk shape `code_lint` parses.
CODE_DEPS_DIFF_ADDED = re.compile(r'@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@')

# A reference into the core is a finding; the allowlist is only for the designed
# extension seams — `path:line: reason`, the `code_private_allow.txt` form.
CODE_DEPS_ALLOW_DEFAULT = 'code_deps_allow.txt'

# The public face of the core: the `module:name` pairs a consumer may import, read live from its
# declaration — one list with `code_surface`, never a copied snapshot of it.
CODE_DEPS_FACE = frozenset(CLACOTO_API_NAMES)

# The floor of the base's own package: a site under it is the layer speaking, not a consumer,
# and rules 1-2 hold there without the face exception.
CODE_DEPS_LAYER_FLOOR = ('src', 'clacoto')


def code_deps_layers(root='.', base='') -> list:
    """The boundary rule in force: every reference from outside the core into the core.

    Search: layer boundary check, tool imports core, core split findings, a frozen core
    name imported by a project tool.

    Args:
        root: anything `code_deps_graph` walks — a root or a single `.py` file (the
            edit gate calls it per file of the batch).
        base: git ref to compare against for the stop/look split; empty — the working
            tree against HEAD only.

    A finding is `{'file', 'line', 'level', 'kind', 'from', 'to', 'what'}`: `stop` on
    a line that is new or changed in the diff, `look` on existing debt — the
    `code_lint` model, no exemption for tests. Covered by `code_deps_allow.txt`, or
    standing on the core's frozen public face from a consumer file (`_on_face`), does not
    become a finding.

    In a consumer project the adapter `clacoto_` stands on the core side
    (`CODE_DEPS_PROJECT_ADAPTER`): it may read the core, and a tool reading it is a
    finding like any tool → core edge. In the layer the adapter name carries no
    privilege — there is no such package there.
    """
    allow = _allow_list()
    diffs, refs = {}, {}
    out = []
    adapter = _project_adapter_core(root)

    for edge in code_deps_graph(root)['edges']:
        if not _is_core(edge['to'], adapter) or _is_core(edge['from'], adapter):
            continue
        for site in edge['sites']:
            if _allowed(site['file'], site['line'], allow) or _on_face(refs, site):
                continue        # the seam allowlist, or a crossing at the public face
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


def _on_face(refs: dict, site) -> bool:
    """Whether a consumer site crosses into the core only at its frozen public names.

    Rules 3 and 4 of `docs/guide/ecosystem.md` §1.1 let a plugin and a project tool use the core
    through its public API, and that API is exactly `CODE_DEPS_FACE` — such a line stands on
    the face of the core, not inside it, so the boundary has nothing to report. Two things
    keep the exception honest: a site under the base's own `src/clacoto/` floor is the layer
    speaking, where rule 2 forbids a universal tool to reach the core at all, frozen name
    included; and a site that names nothing behind the module — `import clacoto.x.y`, an
    `import_module` string — crosses a module rather than the face, and stays a finding for
    `code_surface` to judge by name.

    `refs` caches each file's references (the same `_file_refs` the graph walked); a site
    matches a reference by line, the line the graph reported it on.
    """
    parts = str(site['file']).replace('\\', '/').split('/')
    if any(tuple(parts[i:i + 2]) == CODE_DEPS_LAYER_FLOOR for i in range(len(parts) - 1)):
        return False
    for ref in _refs_of(refs, site['file']):
        if ref['line'] != site['line'] or not ref['names']:
            continue
        if all(f"{ref['module']}:{one}" in CODE_DEPS_FACE for one in ref['names']):
            return True
    return False


def _refs_of(refs: dict, file) -> list:
    """The module references of a site's file, parsed once per run; `refs` is that cache."""
    if file not in refs:
        refs[file] = _file_refs(Path(file))
    return refs[file]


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
