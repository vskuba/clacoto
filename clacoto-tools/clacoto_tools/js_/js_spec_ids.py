"""A map of test-case ids in JS specs (mocha/wdio/playwright): titles, levels, anomalies.

Search: map of test case ids in js specs, duplicate or missing case ids in describe titles, spec ids found against the expected list
Documentation: js_spec_ids

A suite writes the case id into the `describe`/`it` title (`describe('C1411 Check ...')`),
and live repositories share one set of ailments: an id at the wrong nesting level, one id
in two files, a Cyrillic Es (U+0421) in place of the Latin `C` before digits —
identical to the eye, invisible to the matcher. The module parses specs statically and
returns a structured map: who carries an id, where a duplicate is, where a letter is
substituted, where there is no id at all.

Nothing domain-specific lives here: the id template, which calls count as levels, which
level must carry an id — all are parameters. A project wrapper (a TestRail layer, say)
imports the functions and passes its own values.

```python
from js_.js_spec_ids import js_spec_ids_map, js_spec_ids_compare

report = js_spec_ids_map('specs', expected_level='it')
report.duplicates            # {'C1411': [CaseEntry, CaseEntry]}
js_spec_ids_compare(report.ids(), js_spec_ids_expected_read('ids.json'))
```

## ⚠ The parse is our own, not `code_cyrillic`

`code_cyrillic` judges python NAMES through `ast`; here the subject is string
literals inside JS, `ast` does not reach them, and `grep` drowns in Russian
comments of neighboring projects. So the scanner builds the "code / not code"
mask itself (comments, strings, templates, regexes) and searches for calls in
code only.

## ⚠ What the parse does NOT do

* a title from a variable (`describe(NAME, ...)`) is not expanded — literals
  and templates only;
* a regex inside `${...}` in a template can break the mask — never seen in
  titles, rare in spec code;
* a file without `describe`/`it` is not considered a spec and does not land in
  "without ids".
"""
import argparse
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

# ── public API of the module ──

JS_SPEC_IDS_PATTERN = r'\bC\d+\b'

# Which calls count as levels: name → level. Also plays a role in `--calls`.
JS_SPEC_IDS_CALLS = {
    'describe': 'describe', 'xdescribe': 'describe', 'context': 'describe',
    'it': 'it', 'xit': 'it', 'fit': 'it', 'test': 'it', 'specify': 'it',
}

# Modifier suffixes after the name: `it.skip(...)`, `test.describe(...)`.
_JS_SUFFIXES = ('only', 'skip', 'serial', 'parallel', 'step', 'fixme', 'fail',
                'concise', 'describe')

# Cyrillic letters typed in place of Latin ones in an id before digits. The right
# column is the meaning that was intended; the "as written / as seen" comparison
# is built on this pair.
JS_SPEC_IDS_LOOKALIKES = {
    '\u0421': 'C', '\u0441': 'c', '\u0410': 'A', '\u0430': 'a',
    '\u0412': 'B', '\u0415': 'E', '\u0435': 'e', '\u041e': 'O', '\u043e': 'o',
    '\u0420': 'P', '\u0440': 'p', '\u0422': 'T', '\u0442': 't',
    '\u041c': 'M', '\u041d': 'H', '\u043d': 'h', '\u0425': 'X', '\u0445': 'x',
    '\u041a': 'K', '\u043a': 'k',
}

# Spec files by default: by names, not contents.
JS_SPEC_IDS_GLOBS = ('*.spec.js', '*.spec.ts', '*.spec.mjs', '*.spec.cjs',
                     '*.test.js', '*.test.ts')

_CALL_RE = re.compile(
    r'(?<![\w$.-])(' + '|'.join(sorted(JS_SPEC_IDS_CALLS, key=len, reverse=True)) +
    r')(?:\.(?:' + '|'.join(_JS_SUFFIXES) + r'))?\s*\(')


@dataclass
class CaseEntry:
    """One occurrence of an id: file, title line, level, and how the id is spelled."""
    case_id: str
    raw_id: str
    file: str
    line: int
    level: str
    title: str
    chain: list
    cyrillic: bool = False
    cyrillic_chars: list = field(default_factory=list)


@dataclass
class CaseMap:
    """The result of a pass: all occurrences plus ready groupings of anomalies."""
    entries: list
    files: list
    files_no_id: list
    duplicates: dict
    cyrillic: list
    level_mismatches: dict
    levels_by_id: dict
    expected_level: str
    pattern: str

    def ids(self) -> set:
        """The set of normalized ids found in the specs."""
        return {e.case_id for e in self.entries}

    def problems(self) -> bool:
        """Is there at least one anomaly — the CLI exits with code 1 on it."""
        return bool(self.duplicates or self.cyrillic or self.level_mismatches
                    or self.files_no_id)

    def to_dict(self) -> dict:
        """The map as a plain dict for `--json` and for the project wrapper."""
        out = asdict(self)
        out['ids'] = sorted(self.ids())
        return out


def js_spec_ids_titles(text: str, file: str = '',
                       calls: dict = JS_SPEC_IDS_CALLS) -> list:
    """Parse the text of a JS spec: every describe/it with its level, nesting and line.

    Search: parse describe and it titles with levels, test titles with nesting and lines, every it in a js spec with its level

    Literal titles only; nesting is counted by overlap of call spans, comments,
    strings and code bodies do not match.

    Returns:
        A list of dict(file, line, level, fn, title, chain) in file order.
    """
    mask = _code_mask(text)
    calls_found = []
    for m in _call_re(calls).finditer(text):
        if not mask[m.start()] or text[m.end() - 1] != '(':
            continue
        end, title, title_at = _call_body(text, m.end() - 1, mask)
        calls_found.append({'start': m.start(), 'end': end,
                            'level': _level_of(m.group(0).split('(')[0].strip(), calls),
                            'fn': re.split(r'\s*\(', m.group(0))[0],
                            'title': title,
                            'line': _line_of(text, title_at if title_at else m.start()),
                            '_at': m.start(), 'file': file})
    for c in calls_found:
        c['chain'] = [o['title'] for o in calls_found
                      if o is not c and o['start'] < c['_at'] < o['end']]
    for c in calls_found:
        c.pop('_at', None)
    return calls_found


def js_spec_ids_files(target, globs=JS_SPEC_IDS_GLOBS) -> list:
    """Find spec files in a directory (or a single file) by names, without node_modules and .git.

    Search: find spec files in a directory, glob e2e spec files without node modules, list of spec js files
    """
    root = Path(target)
    if root.is_file():
        return [str(root)]
    found = set()
    for g in globs:
        for p in root.rglob(g):
            if not any(part in ('node_modules', '.git') or part.startswith('.')
                       for part in p.relative_to(root).parts[:-1]):
                found.add(str(p))
    return sorted(found)


def js_spec_ids_map(target, pattern: str = JS_SPEC_IDS_PATTERN,
                    calls: dict = JS_SPEC_IDS_CALLS, globs=JS_SPEC_IDS_GLOBS,
                    expected_level: str = 'it',
                    lookalikes=JS_SPEC_IDS_LOOKALIKES) -> CaseMap:
    """Build the id map over specs: occurrences, duplicates, Cyrillic, levels, empty files.

    Search: build the id map over specs, duplicate ids and cyrillic and empty files, anomalies in test case ids of a suite

    Args:
        target: a directory with specs or a single file.
        pattern: the id regex, applied to the normalized title.
        calls: call name → level ('describe'/'it'); the whole registry by default.
        globs: spec file names.
        expected_level: the level obliged to carry an id; 'any' — do not judge.
        lookalikes: Cyrillic → Latin, by which the id becomes "visible" to the matcher.

    Returns:
        CaseMap: entries + duplicates, cyrillic, level_mismatches, files_no_id.
    """
    rx = re.compile(pattern)
    entries, scanned, no_id = [], [], []
    for path in js_spec_ids_files(target, globs):
        text = Path(path).read_text(encoding='utf-8', errors='replace')
        found = js_spec_ids_titles(text, path, calls)
        scanned.append(path)
        mine = []
        for call in found:
            norm = _normalize(call['title'], lookalikes)
            for m in rx.finditer(norm):
                raw = call['title'][m.start():m.end()]
                cyr = raw != m.group(0)
                chars = sorted({ch for ch in raw if lookalikes.get(ch, ch) != ch}) if cyr else []
                mine.append(CaseEntry(
                    case_id=m.group(0), raw_id=raw, file=path,
                    line=call['line'] + call['title'][:m.start()].count('\n'),
                    level=call['level'], title=call['title'], chain=call['chain'],
                    cyrillic=cyr, cyrillic_chars=chars))
        entries.extend(mine)
        if found and not mine:  # a spec with titles but not a single id
            no_id.append(path)
    return _report_build(entries, scanned, no_id, pattern, expected_level)


def js_spec_ids_compare(found, expected) -> dict:
    """Reconcile what was found with an external id list: what is missing on each side.

    Search: found ids against the expected list, which cases are missing on each side, reconcile spec ids with an external list
    """
    found_ids = found.ids() if isinstance(found, CaseMap) else \
        {e.case_id for e in found} if found and isinstance(found[0], CaseEntry) else set(found)
    exp = {str(x) for x in expected}
    return {'only_expected': sorted(exp - found_ids), 'only_found': sorted(found_ids - exp)}


def js_spec_ids_expected_read(path) -> list:
    """Read the expected id list: JSON (an array, {'ids': …}, an array of objects) or line by line.

    Search: read the expected id list from json, list of ids line by line or json, load the case ids to check against

    In an array of objects the id is looked up by the case_id/id/test_id keys.
    """
    raw = Path(path).read_text(encoding='utf-8')
    try:
        data = json.loads(raw)
    except ValueError:
        return sorted({t for t in (line.strip() for line in raw.splitlines())
                       if t and not t.startswith('#')})
    if isinstance(data, dict):
        data = data.get('ids', [])
    out = []
    for item in data:
        if isinstance(item, dict):
            for key in ('case_id', 'id', 'test_id'):
                if key in item:
                    out.append(str(item[key]))
                    break
        else:
            out.append(str(item))
    return sorted(set(out))


def main(argv=None) -> int:
    """CLI: python -m js_.js_spec_ids <directory|file> [--json] [--pattern …] [--expected-level …].

    Search: spec ids check from the command line, js spec ids map from the cli, run the spec ids report as a tool

    Exit code 1 if there is at least one anomaly (or a difference from --against).
    """
    ap = argparse.ArgumentParser(prog='python -m js_.js_spec_ids')
    ap.add_argument('target', help='a directory with specs or a single .spec.js')
    ap.add_argument('--pattern', default=JS_SPEC_IDS_PATTERN, help='the id template')
    ap.add_argument('--globs', default=','.join(JS_SPEC_IDS_GLOBS))
    ap.add_argument('--expected-level', default='it', choices=('it', 'describe', 'any'),
                    help='which level is obliged to carry an id')
    ap.add_argument('--against', default='', help='an id list file for reconciliation')
    ap.add_argument('--json', action='store_true', dest='as_json')
    ns = ap.parse_args(argv)
    report = js_spec_ids_map(ns.target, pattern=ns.pattern, globs=tuple(ns.globs.split(',')),
                             expected_level=ns.expected_level)
    diff = None
    if ns.against:
        diff = js_spec_ids_compare(report, js_spec_ids_expected_read(ns.against))
    if ns.as_json:
        out = report.to_dict()
        if diff is not None:
            out['against'] = diff
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(js_spec_ids_digest(report, diff))
    bad = report.problems() or (diff and (diff['only_expected'] or diff['only_found']))
    return 1 if bad else 0


def js_spec_ids_digest(report: CaseMap, diff=None) -> str:
    """A short human-readable summary of a pass — a few lines with numbers.

    Search: short summary of the spec ids pass, a few lines with the anomaly numbers, readable digest of the ids report
    """
    ids = report.ids()
    lines = [f"files: {len(report.files)}, titles with id: {len(report.entries)}, "
             f"unique ids: {len(ids)}"]
    if report.duplicates:
        lines.append("duplicates: " + ', '.join(
            f"{i} ({len(places)} places)" for i, places in sorted(report.duplicates.items())))
    if report.cyrillic:
        chars = sorted({ch for e in report.cyrillic for ch in e.cyrillic_chars})
        lines.append(f"cyrillic in ids: {len(report.cyrillic)} "
                     f"(lookalikes: {' '.join(chars)})")
    if report.level_mismatches:
        lines.append(f"ids outside level '{report.expected_level}': {len(report.level_mismatches)} "
                     f"({', '.join(sorted(report.level_mismatches)[:5])}"
                     f"{' …' if len(report.level_mismatches) > 5 else ''})")
    if report.files_no_id:
        lines.append(f"specs without ids: {len(report.files_no_id)}")
    if diff is not None:
        lines.append(f"missing in specs: {len(diff['only_expected'])}, "
                     f"missing in the list: {len(diff['only_found'])}")
    return '\n'.join(lines)


# ── implementation details ──

def _call_re(calls):
    names = sorted(calls or JS_SPEC_IDS_CALLS, key=len, reverse=True)
    return re.compile(r'(?<![\w$.-])(' + '|'.join(map(re.escape, names)) +
                      r')(?:\.(?:' + '|'.join(_JS_SUFFIXES) + r'))?\s*\(')


def _level_of(fn: str, calls: dict) -> str:
    parts = fn.split('.')
    if parts[0] == 'test' and len(parts) > 1 and parts[-1] == 'describe':
        return 'describe'
    base = parts[0]
    return (calls or JS_SPEC_IDS_CALLS).get(base, 'it')


def _normalize(title: str, lookalikes) -> str:
    return ''.join(lookalikes.get(ch, ch) for ch in title)


def _line_of(text: str, pos: int) -> int:
    return text.count('\n', 0, pos) + 1


def _report_build(entries, scanned, no_id, pattern, expected_level):
    by_id = {}
    for e in entries:
        by_id.setdefault(e.case_id, []).append(e)
    duplicates = {i: p for i, p in by_id.items() if len(p) > 1}
    levels = {i: sorted({p.level for p in pl}) for i, pl in by_id.items()}
    mismatches = {}
    if expected_level != 'any':
        mismatches = {i: lv for i, lv in levels.items() if expected_level not in lv}
    return CaseMap(entries=entries, files=scanned, files_no_id=list(no_id),
                   duplicates=duplicates, cyrillic=[e for e in entries if e.cyrillic],
                   level_mismatches=mismatches, levels_by_id=levels,
                   expected_level=expected_level, pattern=pattern)


def _string_end(text: str, i: int, quote: str) -> int:
    n = len(text)
    j = i + 1
    while j < n:
        c = text[j]
        if c == '\\':
            j += 2
            continue
        if c == quote or (c == '\n' and quote != '`'):
            return j + 1
        j += 1
    return n


def _code_mask(text: str) -> list:
    """True — the character is in code; False — in a comment, string, template or regex."""
    n = len(text)
    mask = [True] * n
    i, prev = 0, ''
    tpl = []  # bracket depth inside ${…} of the current template
    while i < n:
        c = text[i]
        if tpl and tpl[-1] < 0:  # inside the code ${…} — leave it alone
            if c == '{':
                tpl[-1] -= 1
            elif c == '}':
                tpl[-1] += 1
                if tpl[-1] == 0:
                    tpl.pop()
            i += 1
            continue
        if c == '/' and text[i + 1:i + 2] == '/':
            j = text.find('\n', i)
            j = n if j < 0 else j
            mask[i:j] = [False] * (j - i)
            i = j
            continue
        if c == '/' and text[i + 1:i + 2] == '*':
            j = text.find('*/', i + 2)
            j = n if j < 0 else j + 2
            mask[i:j] = [False] * (j - i)
            i = j
            continue
        if c in ('"', "'"):
            j = _string_end(text, i, c)
            mask[i + 1:j] = [False] * (j - i - 1)
            prev, i = c, j
            continue
        if c == '`':
            j = _template_mask(text, i, mask)
            prev, i = '`', j
            continue
        if c == '/' and _regex_allowed(prev):
            j = _regex_end(text, i)
            if j > i:
                mask[i + 1:j] = [False] * (j - i - 1)
                prev, i = '/', j
                continue
        if not c.isspace():
            prev = c
        i += 1
    return mask


def _template_mask(text: str, i: int, mask: list) -> int:
    """Template text is not code; the contents of `${…}` is code again (no recursion into strings)."""
    n = len(text)
    j, depth = i + 1, 0
    while j < n:
        c = text[j]
        if depth:
            if c == '{':
                depth += 1
            elif c == '}':
                depth -= 1
            j += 1
            continue
        if c == '\\':
            mask[j] = mask[j + 1] = False
            j += 2
            continue
        if c == '`':
            return j + 1
        if c == '$' and text[j + 1:j + 2] == '{':
            mask[j + 1:j + 2] = [True]
            depth = 1
            j += 2
            continue
        mask[j] = False
        j += 1
    return n


def _regex_allowed(prev: str) -> bool:
    return prev == '' or prev in '=(,:[!&|?{};+-*%<>~^\n'


def _regex_end(text: str, i: int) -> int:
    n = len(text)
    j, cls = i + 1, False
    while j < n:
        c = text[j]
        if c == '\\':
            j += 2
            continue
        if c == '\n':
            return i
        if c == '[':
            cls = True
        elif c == ']':
            cls = False
        elif c == '/' and not cls:
            return j + 1
        j += 1
    return i


def _call_body(text: str, open_idx: int, mask: list):
    """Where the call ends and where its first string argument (the title) is."""
    n = len(text)
    depth = 0
    j = open_idx
    title_at, title = None, ''
    while j < n:
        c = text[j]
        if mask[j] and c in '"\'`':  # opening quote stays "code" in the mask
            end = _string_end(text, j, c)
            if title_at is None:
                title_at = j + 1
                if c == '`':
                    title = ''.join(ch for k, ch in enumerate(text[j + 1:end - 1], j + 1)
                                    if not mask[k])
                else:
                    title = text[j + 1:end - 1]
            j = end
            continue
        if mask[j]:
            if c in '([{':
                depth += 1
            elif c in ')]}':
                depth -= 1
                if (c == ')' and depth <= 0) or depth < 0:
                    return j, title, title_at
        j += 1
    return n, title, title_at


if __name__ == '__main__':
    sys.exit(main())
