"""Skipped tests in JS suites: who is hidden, switched off by which condition, and with what justification.

    Search: skipped tests in js suites, who switched tests off and with what justification, it dot skip without a reason
    Documentation: js_test_skip

    PYTHONPATH=clacoto python -m js_.js_test_skip specs/                # report in words
    PYTHONPATH=clacoto python -m js_.js_test_skip . --json              # machine-readable
    PYTHONPATH=clacoto python -m js_.js_test_skip specs --tag '@note' --fail-on missing_note,only

A silently green run means exactly one thing: the suite checks something. A test
with `.skip` checks nothing and still does not turn red — it looks like work.
After half a year nobody can tell an `it.skip` left in a file from a broken
suite check, and an `it.only` forgotten after debugging switches off the whole
run. Hence three categories of findings:

| Category | What it is | By default |
|----------|------------|------------|
| `skip` | `it.skip`, `xit`, `this.skip()`, `pending()` — a test hidden explicitly | needs a justification comment |
| `conditional` | switched off by a condition: `(isItSaturday ? describe : describe.skip)`, `config.env === prod && this.skip()` | info |
| `only` | `.only`, `fit`, `fdescribe` — isolated, the rest did not run | error |

The justification is a comment next to the skip line, required to carry the
configured tag (`@note` by default): on the line above or at the tail of the
same line. A plain comment nearby does not count; the tag is configurable, as
is which categories fail the exit code.

## ⚠⚠ Our own parse: strings, comments and regexes are dimmed in one pass

Searching for `.skip` in raw text is useless: it lands in strings (test titles,
data), in regexes and in comments, where it was already removed. The dimmer is
`js_mask_text` (`js_/js_mask.py`): literals, template strings, `//`, `/* */` and
regex literals become spaces, **the length and the line numbers stay intact** —
findings are addressed by them.

## ⚠ Nesting is counted by brackets, not by AST

There is no node to parse with: the module is static and offline, and a `grep`
over the file does not know into which `describe` a skip fell. Depth is kept by
curly braces, and each finding has a path `describe "…" › it "…"`, and a
`this.skip()` in a hook also gets a `before`. The flip side: a body not built by
a function literal (a suite wrapper, a loop) will not enter the path; the skip
itself is still found.

## ⚠ Repository copies inside the repository itself are not counted

`file_walk` does not enter service directories, but agent copies of the tree
live in `.claude/worktrees` **inside** the checked repository: with them 34
files with skips become 82 and every number doubles. `JS_TEST_SKIP_SKIP_DIRS`
adds them to the `file_walk` skip list.

## ⚠ A conditional skip can be dynamic

`const skipOn = cond ? it : it.skip` with `skipOn('title', …)` calls cannot be
judged statically: the spot where the marker stands (the assignment itself) is
found, not each call through the variable. Likewise a skip built by a loop or
from a config stays invisible.
"""
import argparse
import bisect
import json
import re
import sys

from dataclasses import asdict, dataclass
from pathlib import Path

from clacoto_tools.file_.file_walk import FILE_WALK_SKIP, file_walk
from clacoto_tools.js_.js_mask import js_mask_text

# The justification tag by default: a comment next to the skip line must carry it.
JS_TEST_SKIP_NOTE_TAGS = ('@note',)

# An explicit marker at the call: `it.skip(`, `describe['skip'](`, `this.skip(`. The receiver can be
# anything — `customSuite.skip` switches a test off just the same; a known name affects the finding's
# name and the path.
JS_TEST_SKIP_CALL = re.compile(
    r'(?<![\w$.])([A-Za-z_$][\w$]*)\s*(?:\.\s*(skip|only)|\[\s*[\'"](skip|only)[\'"]\s*\])\s*$')
# The bracketed marker form: `describe['skip']` — in the parsed text there are no words, read the source.
JS_TEST_SKIP_BRACKET = re.compile(r"""["']\s*(skip|only)\s*["']""")
JS_TEST_SKIP_ALIASES = {'xit': 'skip', 'xtest': 'skip', 'xspec': 'skip', 'xdescribe': 'skip',
                        'xcontext': 'skip', 'pending': 'skip', 'fit': 'only',
                        'fspec': 'only', 'fdescribe': 'only'}

# Calls that build the suite tree (they build the nesting path even without a marker).
JS_TEST_SKIP_SUITES = ('describe', 'context', 'suite', 'feature', 'scenario')
JS_TEST_SKIP_TESTS = ('it', 'test', 'spec')
JS_TEST_SKIP_HOOKS = ('before', 'beforeEach', 'after', 'afterEach', 'beforeAll', 'afterAll')
JS_TEST_SKIP_TREE = JS_TEST_SKIP_SUITES + JS_TEST_SKIP_TESTS + JS_TEST_SKIP_HOOKS + ('this',)

# What looks like a switch-off condition: calendar, environment, config, flag, constant.
JS_TEST_SKIP_GATE = re.compile(
    r'new\s+Date\b|Date\s*\.\s*now\b|get(?:Day|Date|Month|Hours|Time)\s*\('
    r'|process\s*\.\s*env\b|\.env\b|\b[A-Z][A-Z0-9_]{2,}\b'
    r'|\w*(?:[Ss]atur|[Ss]unday|[Ww]eekend|[Ww]eekday|[Hh]oliday|[Dd]ay|[Dd]ate'
    r'|[Hh]our|[Mm]onth|[Nn]ight|[Zz]one|[Cc]onfig|[Ff]lag|[Ee]nv)\w*')
JS_TEST_SKIP_BY_DATE = re.compile(
    r'Date|day|satur|sunday|weekend|weekday|holiday|night|hour|month|zone|time|year', re.I)
JS_TEST_SKIP_BY_ENV = re.compile(r'env|config|flag|prod|stage|dev|qa', re.I)

JS_TEST_SKIP_SUFFIXES = ('.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx')
# The service `file_walk` dirs plus copies of the same tree: there are two — and every number doubles.
JS_TEST_SKIP_SKIP_DIRS = tuple(FILE_WALK_SKIP) + ('.claude', 'coverage', 'allure-results')
JS_TEST_SKIP_CATEGORIES = ('skip', 'conditional', 'only')
# Rules that fail the exit code: justification, forgotten isolation, any condition, any skip.
JS_TEST_SKIP_RULES = ('missing_note', 'only', 'conditional', 'skip')
JS_TEST_SKIP_FAIL_ON = ('missing_note', 'only')


@dataclass(frozen=True)
class JsTestSkip:
    """One skip (or `.only`): where it stands, where in the suite tree, and what justifies it."""

    file: str = ''
    line: int = 0
    col: int = 0
    kind: str = ''            # 'describe.skip', 'this.skip', 'xit', 'it.only'
    action: str = 'skip'      # 'skip' | 'only'
    category: str = 'skip'    # one of JS_TEST_SKIP_CATEGORIES
    title: str = ''           # the test/suite name at the marker itself
    scope: str = ''           # the nesting path: 'describe "…" › before'
    gate: str = ''            # the condition's words, if the skip is conditional
    by: str = ''              # 'date' | 'env' | 'code' | ''
    noted: bool = False       # there is a comment with a justification tag nearby
    note: str = ''            # the justification text (with the tag)
    comment: str = ''         # any comment nearby, even without a tag
    code: str = ''            # the source line

    def to_dict(self) -> dict:
        """The finding as a dict — for `--json` and for the project wrapper."""
        return asdict(self)


# ── public API of the module ──

def js_test_skip_scan_text(text: str, *, path: str = '',
                           note_tags=JS_TEST_SKIP_NOTE_TAGS, require_tag: bool = True,
                           gate_re=JS_TEST_SKIP_GATE) -> list:
    """Find skipped tests in one JS text; nothing is read and nothing is written.

    Search: find skipped tests in one js text, which its are skipped in a spec, skip conditions in a file

    Args:
        text: the contents of a spec file.
        path: how to label the findings (goes into the result as is).
        note_tags: substrings of the justification tag; a comment must contain any.
        require_tag: False — any comment nearby counts as a justification.
        gate_re: what to search the switch-off condition's words with (days, date, environment).

    Returns:
        list[JsTestSkip]: in file-line order; `category` is 'skip',
        'conditional' or 'only'.
    """
    masked, comments = js_mask_text(text)
    return _scan_masked(masked, text, comments, _line_starts(text), str(path),
                        tuple(note_tags), require_tag, gate_re)


def js_test_skip_scan(paths, *, suffixes=JS_TEST_SKIP_SUFFIXES,
                      skip=JS_TEST_SKIP_SKIP_DIRS, note_tags=JS_TEST_SKIP_NOTE_TAGS,
                      require_tag: bool = True, gate_re=JS_TEST_SKIP_GATE) -> list:
    """Find skipped tests in a tree (or in single files); read-only.

    Search: skipped tests across a tree of specs, find all it.skip in a folder, read only scan of disabled tests

    Args:
        paths: a file, a directory, or a list of either.
        suffixes: which extensions count as spec code.
        skip: directory names not to enter (at any level).
        note_tags, require_tag, gate_re: see `js_test_skip_scan_text`.

    Returns:
        list[JsTestSkip]: findings of all files, by files and lines; the path in
        `file` is as the walk found the file, with slashes.
    """
    found = []
    for one in _files(paths, suffixes, skip):
        try:
            text = Path(one).read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        found += js_test_skip_scan_text(text, path=_slash(one), note_tags=note_tags,
                                        require_tag=require_tag, gate_re=gate_re)
    return sorted(found, key=lambda one: (one.file, one.line, one.col))


def js_test_skip_lint(roots, *, suffixes=JS_TEST_SKIP_SUFFIXES,
                      skip=JS_TEST_SKIP_SKIP_DIRS, note_tags=JS_TEST_SKIP_NOTE_TAGS,
                      require_tag: bool = True, gate_re=JS_TEST_SKIP_GATE,
                      fail_on=JS_TEST_SKIP_FAIL_ON) -> dict:
    """Run the rules over a tree and give a verdict: numbers by category and what is violated.

    Search: verdict on skipped tests by category, lint rules over skipped specs, who violates the skip policy

    Args:
        roots: files and directories to check.
        suffixes, skip, note_tags, require_tag, gate_re: see `js_test_skip_scan`.
        fail_on: what counts as a violation — 'missing_note' (a skip without a tag),
            'only' (forgotten isolation), 'conditional' (any switch-off condition),
            'skip' (any skip at all).

    Returns:
        dict: {'roots', 'files', 'findings', 'violations', 'counts', 'fail_on'}.
        `counts` — numbers by category plus 'noted'/'missing_note'/'findings'/
        'violations'/'files'; `violations` — findings with a `why` field (which
        rule did not hold).
    """
    found = js_test_skip_scan(roots, suffixes=suffixes, skip=skip, note_tags=note_tags,
                              require_tag=require_tag, gate_re=gate_re)
    fail_on = tuple(fail_on)
    violations = []
    for one in found:
        why = _violates(one, fail_on)
        if why:
            violations.append(dict(asdict(one), why=why))

    counts = {name: sum(1 for one in found if one.category == name)
              for name in JS_TEST_SKIP_CATEGORIES}
    plain = [one for one in found if one.category == 'skip']
    counts['noted'] = sum(1 for one in plain if one.noted)
    counts['missing_note'] = sum(1 for one in plain if not one.noted)
    counts['findings'] = len(found)
    counts['violations'] = len(violations)
    counts['files'] = len({one.file for one in found})

    return {'roots': [_slash(one) for one in _as_list(roots)], 'files': counts['files'],
            'findings': [one.to_dict() for one in found], 'violations': violations,
            'counts': counts, 'fail_on': list(fail_on)}


def js_test_skip_format(report: dict, *, limit: int = 0) -> str:
    """The report in words: numbers by category and the list of findings by file. Empty — "nothing found".

    Search: skipped tests report in words, numbers by category and findings by file, readable skip report
    """
    counts = report['counts']
    out = [f"Files with findings: {counts['files']}.",
           f"  skip:         {counts['skip']} "
           f"(noted {counts['noted']}, without {counts['missing_note']})",
           f"  conditional:  {counts['conditional']}",
           f"  only:         {counts['only']}",
           f"  violations:   {counts['violations']} "
           f"(rules: {', '.join(report['fail_on']) or 'none'})", '']

    if not report['findings']:
        out.append('No skips found.')
        return '\n'.join(out)

    shown = report['findings'][:limit] if limit else report['findings']
    file_now = ''
    for one in shown:
        if one['file'] != file_now:
            file_now = one['file']
            out.append(f'── {file_now}')
        tail = (f"  ⚠ {one['why']}" if one.get('why') else f"  ← {one['note']}" if one['note']
                else '  ⚠ no note' if one['category'] == 'skip'
                else '  · no note' if one['category'] == 'conditional' else '')
        scope = f"  [{one['scope']}]" if one['scope'] else ''
        gate = f"  gate={one['gate']}" if one['gate'] else ''
        title = f' "{one["title"]}"' if one['title'] else ''
        out.append(f"   {one['line']:>5}:{one['col']:<4}{one['category']:12}"
                   f"{one['kind']:15}{title}{scope}{gate}{tail}")
    if limit and len(report['findings']) > limit:
        out.append(f'   … {len(report["findings"]) - limit} more (--limit 0 for all)')
    return '\n'.join(out)


def main() -> int:
    """CLI: python -m js_.js_test_skip <file|directory> … [--json] [--tag @note] [--fail-on …].

    Search: skipped tests report from the command line, js test skip cli scan, run the skip audit as a tool
    """
    ap = argparse.ArgumentParser(
        description='skipped tests in mocha/wdio: where, in which nesting, with what justification.')
    ap.add_argument('roots', nargs='+', help='spec trees or single files')
    ap.add_argument('--json', action='store_true', help='report machine-readable')
    ap.add_argument('--tag', action='append', default=None,
                    help='justification tag, repeatable (@note by default)')
    ap.add_argument('--any-comment', action='store_true',
                    help='count any nearby comment as justification, not only one with a tag')
    ap.add_argument('--fail-on', default=','.join(JS_TEST_SKIP_FAIL_ON),
                    help=f'what fails with exit code 1: {", ".join(JS_TEST_SKIP_RULES)}')
    ap.add_argument('--limit', type=int, default=25, help='list lines in the report, 0 — all')
    ns = ap.parse_args()

    report = js_test_skip_lint(ns.roots, note_tags=tuple(ns.tag or JS_TEST_SKIP_NOTE_TAGS),
                               require_tag=not ns.any_comment,
                               fail_on=tuple(x for x in ns.fail_on.split(',') if x))
    print(json.dumps(report, ensure_ascii=False) if ns.json else
          js_test_skip_format(report, limit=ns.limit))

    return 1 if report['violations'] else 0


# ── implementation details ──

def _scan_masked(masked, raw, comments, starts, path, note_tags, require_tag, gate_re):
    """A walk over the dimmed text: brackets give nesting and conditions, markers — findings."""
    found = []
    stack, scopes, guards = [], [], []
    last_if = None

    for i, ch in enumerate(masked):
        if ch == '(':
            call = _call_of(masked, raw, i)
            stack.append({'ch': '(', 'call': call, 'cond': i
                          if _word_before(masked, i) in ('if', 'while') else None})
            if call and call['finding']:
                found.append(_finding(call, masked, raw, comments, starts, path, i, scopes,
                                      guards, last_if, note_tags, require_tag, gate_re))
            last_if = None
            continue

        if ch == ')':
            top = stack.pop() if stack else None
            if top and top.get('cond') is not None:
                gate = masked[top['cond'] + 1:i]
                stop = masked.find('\n', i)
                stop = len(masked) if stop < 0 else stop
                last_if = {'at': i, 'gate': gate, 'inline': masked.find('{', i, stop) < 0}
            continue

        if ch in '{[}':
            if ch in '{[':
                entry = {'ch': ch, 'scope': False, 'guard': False, 'plain': True}
                if ch == '{' and last_if and last_if['at'] == _prev_code(masked, i) \
                        and not last_if['inline']:
                    entry['guard'], entry['plain'] = True, False
                    guards.append(last_if['gate'])
                elif ch == '{':
                    body = _body_of(masked, i, stack)
                    if body:
                        entry['scope'], entry['plain'] = True, False
                        scopes.append((body['base'], _title_of(raw, body['at'] + 1)))
                stack.append(entry)
            elif stack:
                entry = stack.pop()
                if entry.get('guard'):
                    guards.pop()
                if entry.get('scope'):
                    scopes.pop()
            last_if = None
            continue

        if ch == ';':
            last_if = None

    return found


def _finding(call, masked, raw, comments, starts, path, i, scopes, guards, last_if,
             note_tags, require_tag, gate_re):
    """The marker's finding: category, path through the suite tree, condition and justification nearby."""
    line = bisect.bisect_right(starts, i)
    line_start = starts[line - 1]
    line_end = raw.find('\n', line_start)
    line_end = len(raw) if line_end < 0 else line_end

    gate_words = _gate_words(' '.join(guards) + ' ' + masked[line_start:i], gate_re)
    if last_if and last_if['inline']:
        gate_words += [one for one in _gate_words(last_if['gate'], gate_re)
                       if one not in gate_words]

    comment, note = _note_of(comments, starts, raw, line, i, note_tags, require_tag)
    action = call['action']
    category = 'only' if action == 'only' else ('conditional' if gate_words else 'skip')

    return JsTestSkip(
        file=path, line=line, col=i - line_start + 1, kind=call['kind'], action=action,
        category=category, title=_title_of(raw, i + 1),
        scope=' › '.join(f'{kind} "{title}"' if title else kind for kind, title in scopes),
        gate=' '.join(gate_words), by=_by(' '.join(gate_words)), noted=bool(note),
        note=note, comment=comment, code=raw[line_start:line_end].strip()[:160])


def _call_of(masked, raw, i):
    """What call starts at `(`: name, mode (`skip`/`only`), whether it is a finding."""
    base, mode, gate = _target_of(masked, raw, i)
    if not base:
        return None
    low = base.lower()

    if mode:
        kind = 'this.skip' if low == 'this' and mode == 'skip' else f'{low}.{mode}'
        return {'base': low, 'action': mode, 'kind': kind, 'finding': True, 'gate': gate,
                'at': i}
    if low in JS_TEST_SKIP_ALIASES:
        return {'base': low, 'action': JS_TEST_SKIP_ALIASES[low], 'kind': low,
                'finding': True, 'gate': gate, 'at': i}
    if low in JS_TEST_SKIP_TREE:
        return {'base': low, 'action': '', 'kind': low, 'finding': False, 'gate': '', 'at': i}
    return None


def _target_of(masked, raw, i):
    """The receiver's name before `(`: an explicit marker, a marker-name, or a selector from a ternary.

    Literals are switched off in the parsed text, so the bracket form `describe['skip']`
    shows only in the source: the same span, but with words.
    """
    j = _prev_code(masked, i)
    if j < 0:
        return '', '', ''

    if masked[j] == ']':
        open_at = _match_bracket(masked, j)
        gate = raw[open_at + 1:j] if open_at >= 0 else ''
        hit = JS_TEST_SKIP_BRACKET.search(gate)
        if not hit:
            return '', '', ''
        back = re.search(r'([A-Za-z_$][\w$]*)\s*$', masked[max(0, open_at - 40):open_at])
        return (back.group(1) if back else ''), hit.group(1), ''

    if masked[j] == ')':
        open_at = _match_open(masked, j)
        inner = masked[open_at + 1:j] if open_at >= 0 else ''
        if '?' not in inner:
            return '', '', ''
        hit = JS_TEST_SKIP_CALL.search(inner)
        base = hit.group(1) if hit else ''
        mode = (hit.group(2) or hit.group(3)) if hit else ''
        if not base:
            hit = re.search(r'(?<![\w$.])([A-Za-z_$][\w$]*)\s*(?:\)|$)', inner)
            base = hit.group(1) if hit else ''
            mode = JS_TEST_SKIP_ALIASES.get(base.lower(), '')
        return base, mode or 'skip', inner.split('?')[0]

    hit = JS_TEST_SKIP_CALL.search(masked[max(0, j - 90):j + 1])
    if hit:
        return hit.group(1), hit.group(2) or hit.group(3), ''

    # A bare call: `describe(`, `it(`, `before(`, `xit(` — the name carries the meaning in `JS_TEST_SKIP_*`.
    return _word_before(masked, i), '', ''


def _body_of(masked, i, stack):
    """A suite/test/hook body opened — return its call's entry, else None.

    A body is a `{` after `=>` or after the `)` of an anonymous function; an
    `if`/`for` block, an object literal, and a plain code block are never bodies.
    """
    prev = _prev_code(masked, i)
    if prev < 0:
        return None
    if masked[prev] == ')':
        open_at = _match_open(masked, prev)
        if open_at >= 0 and _word_before(masked, open_at) in ('if', 'for', 'while', 'switch',
                                                              'catch', 'do'):
            return None
    elif not (masked[prev] == '>' and masked[prev - 1:prev] == '='):
        return None

    for entry in reversed(stack):
        if entry['ch'] in '{[':
            return None
        if entry['ch'] == '(' and entry.get('call') and entry['call']['base'] != 'this':
            return entry['call']
    return None


def _match_bracket(masked, close):
    """The index of the `[` paired with the `]` to the left, or -1."""
    depth = 0
    for i in range(close, -1, -1):
        if masked[i] == ']':
            depth += 1
        elif masked[i] == '[':
            depth -= 1
            if depth == 0:
                return i
    return -1


def _title_of(raw, i):
    """The test/suite name from the first argument: a string literal or an expression."""
    i = _next_code(raw, i)
    hit = re.match(r"""["'`]([^"'`\n]{0,80})""", raw[i:i + 90])
    if hit:
        return hit.group(1).strip()
    hit = re.match(r'[^,)]{0,40}', raw[i:i + 40])
    expr = hit.group(0).strip() if hit else ''
    # A function body and other service text are never a test name — the path by it is empty.
    return '' if re.match(r'(function|async|\(|$)', expr) else expr


def _note_of(comments, starts, raw, line, i, note_tags, require_tag):
    """Comments next to the skip: at the tail of its line and on the lines above, with no code break."""
    lines = raw.splitlines()
    near = [one['text'] for one in comments
            if one['at'] > i and bisect.bisect_right(starts, one['at']) == line and one['text']]

    above, walk, blanks = [], line - 2, 0
    while 0 <= walk < len(lines) and blanks < 2:
        text = lines[walk].strip()
        if not text:
            blanks += 1
            walk -= 1
            continue
        if not text.lstrip('/* ').startswith(('/', '*')) and not text.startswith('//'):
            break
        above.append(text.lstrip('/').lstrip('*').strip())
        walk -= 1

    near += list(reversed(above))
    comment = ' | '.join(one for one in near if one)
    note = next((one for one in near
                 if any(tag.lower() in one.lower() for tag in note_tags)), '') if comment else ''
    if comment and not note and not require_tag:
        note = comment
    return comment, note


def _violates(finding, fail_on):
    """Which rule the finding did not hold; empty — no violations.

    A justification is required of an explicitly switched-off test; a conditional
    skip is its own category and its own rule (`conditional`), otherwise a
    standing weekend check would redden the run every day.
    """
    if finding.action == 'only' and 'only' in fail_on:
        return 'only'
    if finding.action != 'skip':
        return ''
    if 'skip' in fail_on:
        return 'skip'
    if finding.category == 'conditional':
        return 'conditional' if 'conditional' in fail_on else ''
    if 'missing_note' in fail_on and finding.action == 'skip' and not finding.noted:
        return 'missing_note'
    return ''


def _gate_words(text, gate_re):
    """The switch-off condition's words from a piece of code, no repeats, at most three."""
    words = []
    for hit in gate_re.finditer(text):
        word = ' '.join(hit.group(0).split())
        if word not in words:
            words.append(word)
    return words[:3]


def _by(gate):
    """What switched it off: the calendar, the environment, or just code."""
    if not gate:
        return ''
    if JS_TEST_SKIP_BY_DATE.search(gate):
        return 'date'
    return 'env' if JS_TEST_SKIP_BY_ENV.search(gate) else 'code'


def _word_before(text, i):
    stop = j = _prev_code(text, i)
    if j < 0 or not (text[j].isalnum() or text[j] in '_$'):
        return ''
    while stop >= 0 and (text[stop].isalnum() or text[stop] in '_$'):
        stop -= 1
    return text[stop + 1:j + 1]


def _prev_code(text, i):
    while i > 0 and text[i - 1].isspace():
        i -= 1
    return i - 1


def _next_code(text, i):
    while i < len(text) and text[i].isspace():
        i += 1
    return min(i, len(text))


def _match_open(masked, close):
    """The index of the `(` paired with the `)` to the left, or -1."""
    depth = 0
    for i in range(close, -1, -1):
        if masked[i] == ')':
            depth += 1
        elif masked[i] == '(':
            depth -= 1
            if depth == 0:
                return i
    return -1


def _line_starts(text):
    starts, start = [0], 0
    while True:
        start = text.find('\n', start)
        if start < 0:
            return starts
        starts.append(start + 1)
        start += 1


def _files(paths, suffixes, skip):
    out = []
    for one in _as_list(paths):
        out += file_walk(one, suffixes=suffixes, skip=skip)
    return out


def _as_list(paths):
    return [paths] if isinstance(paths, (str, Path)) else list(paths)


def _slash(path):
    return str(path).replace('\\', '/')


if __name__ == '__main__':
    sys.exit(main())
