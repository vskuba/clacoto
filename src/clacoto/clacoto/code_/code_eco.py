"""The reverse-leak source guard (rule 6): the base never names a graduated extension.

Search: reverse leak guard, base names no extension, ecosystem source name guard,
extension name allow-list.
Documentation: code_eco

`code_deps` guards the import boundary (a tool reaching into the core, `--layers`) and the
domain boundary (`--domains`); this guards the NAME side of the reverse rule
(`docs/guide/ecosystem.md` §1.1, rule 6): the base's code floors (`src/`, `hooks/`, `scripts/`)
and its ecosystem artifacts must not name a graduated extension — neither the distribution
`clacoto-<domain>` nor its package form `clacoto_<domain>`.

No extension name lives here. The watched names and the known sites are read from
`code_eco_allow.txt` (next to this module): `extension <name>` lines declare what to watch
for, `path:line: reason` lines document the sites that exist today. A documented site is
existing debt (`look`); a name on a new or changed line that no entry covers is `stop` —
the same split `code_lint` and `code_deps` use. The guard reads the allow-list; it never
hard-codes an extension, so a newly graduated extension is watched by adding one line.
"""
import re
import sys
from pathlib import Path

from clacoto_tools.file_.file_walk import file_walk
from clacoto.project.project import project_code_packages, project_is_layer_dir
from clacoto.clacoto.code_.code_deps import (CODE_DEPS_LOOK, CODE_DEPS_STOP,
                                             CODE_DEPS_SKIP, _allow_entry, _diff_lines,
                                             _level_of, _shown)

# The allow-list/manifest read for the watched names and the known sites.
CODE_ECO_ALLOW_DEFAULT = 'code_eco_allow.txt'

# The code floors the reverse rule covers, plus the ecosystem artifacts that name
# extensions by design (the About page in both copies, the marketplace catalog).
CODE_ECO_SPOTS = ('src', 'hooks', 'scripts')
CODE_ECO_EXTRA = ('docs/reference/clacoto_about.html', 'src/clacoto/docs_/about/clacoto.html',
                  '.claude-plugin/marketplace.json')
CODE_ECO_SUFFIXES = ('.py', '.sh')


def code_eco_allow(path=None):
    """The watched extension names and the known-site allow-list, read from one file.

    Search: reverse leak allow-list, watched extension names, known reverse leak sites.

    Args:
        path: explicit file; empty — `code_eco_allow.txt` next to this module.

    Returns:
        tuple: `(extensions, allow)` — `extensions` the declared `clacoto-<domain>` names
        in file order; `allow` the `[(path glob, line glob, reason)]` known sites, the
        `code_deps_allow` shape. `extension <name>` lines declare a name; `path:line: reason`
        lines declare a site; `#` starts a comment. A missing file is empty.
    """
    spot = Path(path) if path else Path(__file__).with_name(CODE_ECO_ALLOW_DEFAULT)
    extensions, allow = [], []
    if not spot.is_file():
        return extensions, allow
    for raw in spot.read_text(encoding='utf-8', errors='replace').splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        if line.startswith('extension '):
            name = line.split(None, 1)[1].strip()
            if name and name not in extensions:
                extensions.append(name)
            continue
        parts = line.split(':', 2)
        if len(parts) >= 2:
            allow.append((parts[0], parts[1], parts[2].strip() if len(parts) > 2 else ''))
    return extensions, allow


def code_eco_names(extensions):
    """The regex matching any watched name in either form, or None when nothing is watched.

    Search: extension name regex, distribution and package form match.

    A distribution `clacoto-<domain>` and its package `clacoto_<domain>` are both a name of
    the extension; both forms are matched. The names come from the allow-list, never code.
    """
    forms = set()
    for name in extensions:
        forms.add(re.escape(name))
        forms.add(re.escape(name.replace('-', '_')))
    return re.compile('|'.join(sorted(forms))) if forms else None


def code_eco_reverse(root='.', base=''):
    """The reverse-leak findings: extension names in the base, `look` known/existing, `stop` new.

    Search: reverse leak findings, base names extension check, rule 6 source guard.

    Args:
        root: the base root whose code floors are walked.
        base: the git ref the stop/look split compares against (empty — HEAD only).

    Returns:
        list[dict]: `{'file', 'line', 'name', 'level', 'what'}` per name occurrence, sorted
        by place. A site the allow-list covers is `look` (documented debt, with its reason);
        an uncovered site takes the `code_deps` split — `stop` on a new/changed line, `look`
        on existing debt. No watched name or no file — an empty list.
    """
    extensions, allow = code_eco_allow()
    pattern = code_eco_names(extensions)
    if pattern is None:
        return []

    top = Path(root)
    files = []
    spots = [one for one in CODE_ECO_SPOTS if (top / one).is_dir()]
    spots += [one for one in project_code_packages(top) if one not in spots]
    for spot in spots:
        files += file_walk(top / spot, CODE_ECO_SUFFIXES, skip=CODE_DEPS_SKIP,
                           prune=project_is_layer_dir)
    for rel in CODE_ECO_EXTRA:
        one = top / rel
        if one.is_file():
            files.append(one)

    diffs, found, seen = {}, [], set()
    for path in files:
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        for lineno, text in enumerate(lines, 1):
            for match in pattern.finditer(text):
                key = (str(path), lineno, match.group(0))
                if key in seen:
                    continue
                seen.add(key)
                entry = _allow_entry(str(path), lineno, allow)
                if entry is not None:
                    level = CODE_DEPS_LOOK
                    what = entry[2] or 'documented reverse-leak site'
                else:
                    level = _level_of(diffs, base, str(path), lineno)
                    what = f'extension name `{match.group(0)}` in the base (rule 6)'
                found.append({'file': str(path), 'line': lineno, 'name': match.group(0),
                              'level': level, 'what': what})
    return sorted(found, key=lambda one: (one['file'], one['line'], one['name']))


def code_eco_reverse_format(found) -> str:
    """The reverse-leak report in words; no findings — the base names no extension.

    Search: reverse leak report text.
    """
    if not found:
        return 'No extension names in the base.'
    stop = sum(1 for one in found if one['level'] == CODE_DEPS_STOP)
    out = [f'{len(found)} extension name(s) in the base, of them stop {stop}.']
    for one in found[:40]:
        out.append(f"  {one['level']:5} {_shown(one['file'])}:{one['line']} "
                   f"{one['name']}: {one['what']}")
    if len(found) > 40:
        out.append(f'  … and {len(found) - 40} more')
    return '\n'.join(out)


def _main(argv) -> int:
    """CLI: `code_eco [root] [--base REF]`; the exit code is the stop count."""
    args = list(argv)
    base = ''
    if '--base' in args:
        index = args.index('--base')
        base = args[index + 1] if index + 1 < len(args) else ''
        del args[index:index + 2]
    root = args[0] if args else '.'
    found = code_eco_reverse(root, base)
    print(code_eco_reverse_format(found))
    return sum(1 for one in found if one['level'] == CODE_DEPS_STOP)


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
