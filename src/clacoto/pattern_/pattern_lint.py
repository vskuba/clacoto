"""The pattern lint engine: load PATTERN cards, find file kinds, run their rules.

Search: run pattern lint, load PATTERN cards, find file kind, pattern lint report,
pattern lint exceptions, check pattern rules.

Documentation: pattern_lint

The engine reads every PATTERN card in this package, asks each card whether a file belongs to
its kind, and runs the card's `lint` rules (and `live` rules with `--live`). A rule returns
findings with a line, the expected value, the value found and a hint. The engine turns them
into the same rows `docs_lint` prints, applies `pattern_lint: allow <rule> — <why>` markers
from the file itself, and exits non-zero on a stop finding.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import sys
from pathlib import Path

PATTERN_LINT_SKIP = {
    '.git', '.hg', '.svn', '.venv', 'venv', '__pycache__', 'node_modules', '.idea',
    '.mypy_cache', '.pytest_cache', '.ruff_cache', 'dist', 'build', '.next', '.tox',
    '.nox', '.cache', '.eggs', '.claude',
}
PATTERN_LINT_DOT_KEEP = {'.claude-plugin'}

_PATTERN_LINT_ALLOW_HTML = re.compile(
    r'<!--\s*pattern_lint:\s*allow\b(.*?)-->', re.S)
_PATTERN_LINT_ALLOW_LINE = re.compile(
    r'(?:^|\s)(?:#|//)\s*pattern_lint:\s*allow\b(.*)$', re.M)
_PATTERN_LINT_ALLOW_CONTENT = re.compile(
    r'^\s*(\w+)\s*(?:—|--|-)\s*(.*?)\s*$')


def pattern_lint_cards() -> list:
    """Load every PATTERN card in this package.

    Search: load pattern cards, list pattern kinds, discover pattern modules,
    read PATTERN cards.

    Returns:
        list: one card dict per `pattern_*.py` module that declares `PATTERN`; the engine
        module and test modules are skipped.
    """
    cards = []
    package_dir = Path(__file__).resolve().parent
    for path in sorted(package_dir.glob('pattern_*.py')):
        if path.name == 'pattern_lint.py' or path.stem.endswith('_test'):
            continue
        module = importlib.import_module(f'{__package__}.{path.stem}')
        card = getattr(module, 'PATTERN', None)
        if isinstance(card, dict):
            cards.append(dict(card))
    return cards


def pattern_lint_report(root, cards=None, live: bool = False) -> dict:
    """Lint a file or folder and return the findings, the matched file count and exceptions.

    Search: pattern lint report, check a file against patterns, run all pattern rules,
    lint a repository with patterns.

    Args:
        root: file or folder to check.
        cards: cards to use; None loads the package's cards.
        live: run `live` rules too.

    Returns:
        dict: `findings` (rows with file, line, kind, level, what, hint), `files` (files that
        matched a kind) and `exceptions` (valid allow markers).
    """
    target = Path(root)
    if not target.exists():
        raise FileNotFoundError(f'no such file or folder: {root}')
    loaded = pattern_lint_cards() if cards is None else list(cards)
    matched = []
    findings = []
    for path in _pattern_lint_files(target):
        card = _pattern_lint_pick(path, loaded)
        if card is None:
            continue
        matched.append(path)
        findings.extend(_pattern_lint_run_file(path, card, loaded, live))
    known_rules = set()
    for card in loaded:
        rules = card.get('rules')
        if isinstance(rules, dict):
            known_rules.update(rules)
    findings, exceptions = _pattern_lint_apply_allows(findings, matched, known_rules)
    findings.sort(key=lambda row: (row['file'], row['line'], row['kind']))
    return {'findings': findings, 'files': len(matched), 'exceptions': exceptions}


def pattern_lint_findings(items, check) -> list:
    """Collect findings for many items in one file, each finding keeping its own line.

    Search: several findings per rule, findings with lines, rule over records in one file.

    A rule that reads a file with several records (a service record file, a settings file)
    calls this with `(line, item)` pairs and a `check(item)` that returns one finding dict or
    a list of them. The helper flattens the answers and sets each finding's `line` when the
    check did not name one itself. The engine already runs every returned row as its own
    finding; this is the small shared spelling for the rules that have many records per file.
    """
    out = []
    for line, item in items:
        found = check(item)
        if not found:
            continue
        rows = found if isinstance(found, (list, tuple)) else [found]
        for row in rows:
            if not isinstance(row, dict):
                continue
            row = dict(row)
            row.setdefault('line', line)
            out.append(row)
    return out


def pattern_lint_format(found: list, meta: dict = None) -> str:
    """Render findings as text, with the exception count and the summary line.

    Search: format pattern lint output, pattern lint text report, print pattern findings.
    """
    lines = []
    for one in found:
        lines.append(f"{one['file']}:{one['line']}: {one['level']} {one['kind']}: {one['what']}")
        if one.get('hint'):
            lines.append(f"    {one['hint']}")
    if meta is not None:
        lines.append(f"files: {meta['files']}, exceptions: {meta['exceptions']}")
    stops = sum(1 for one in found if one['level'] == 'stop')
    looks = sum(1 for one in found if one['level'] == 'look')
    if not found:
        lines.append('pattern is correct')
    elif stops:
        lines.append(f'{stops} stop findings, {looks} look findings')
    else:
        lines.append(f'{looks} look findings, no stops')
    return '\n'.join(lines)


def _pattern_lint_files(root: Path) -> list:
    if root.is_file():
        return [root]
    found = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(
            name for name in dirs
            if name not in PATTERN_LINT_SKIP
            and (name in PATTERN_LINT_DOT_KEEP or not name.startswith('.'))
            and not name.endswith('.egg-info'))
        for name in sorted(names):
            found.append(Path(folder) / name)
    return found


def _pattern_lint_pick(path: Path, cards: list):
    hits = []
    for card in cards:
        match = card.get('match')
        if not callable(match):
            continue
        try:
            if match(path):
                hits.append(card)
        except Exception:
            continue
    if not hits:
        return None
    if len(hits) == 1:
        return hits[0]
    by_entity = {card.get('entity'): card for card in hits}
    derived = [card for card in hits if card.get('base') in by_entity]
    if len(derived) == 1:
        return derived[0]
    names = ', '.join(str(card.get('entity')) for card in hits)
    raise ValueError(f'file {path} matches more than one pattern kind: {names}')


def _pattern_lint_chain(card: dict, cards: list) -> list:
    by_entity = {one.get('entity'): one for one in cards}
    chain = [card]
    seen = {card.get('entity')}
    current = card
    while current.get('base'):
        base = by_entity.get(current['base'])
        if base is None or base.get('entity') in seen:
            break
        chain.append(base)
        seen.add(base.get('entity'))
        current = base
    return chain


def _pattern_lint_run_file(path: Path, card: dict, cards: list, live: bool) -> list:
    out = []
    seen_rules = set()
    for current in _pattern_lint_chain(card, cards):
        rules = current.get('rules')
        if not isinstance(rules, dict):
            continue
        for name, spec in rules.items():
            if name in seen_rules or not isinstance(spec, dict):
                continue
            seen_rules.add(name)
            checked = spec.get('checked')
            if checked == 'reader':
                continue
            if checked == 'live' and not live:
                continue
            if checked not in ('lint', 'live'):
                continue
            level = spec.get('level', 'stop')
            run = spec.get('run')
            if not callable(run):
                out.append(_pattern_lint_row(
                    path, 1, 'stop', name,
                    'expected a rule function, found none',
                    'add the function named by the card'))
                continue
            try:
                rows = run(path) or []
            except Exception as err:  # noqa: BLE001 — a broken rule is a loud finding, not a crash
                rows = [_pattern_lint_finding(
                    1, 'a rule result', f'error: {type(err).__name__}: {err}')]
            for row in rows:
                if not isinstance(row, dict):
                    continue
                out.append(_pattern_lint_row(
                    path, row.get('line', 1), level, name,
                    row.get('what') or _pattern_lint_what(row),
                    row.get('hint', ''), row.get('file')))
    return out


def _pattern_lint_row(path, line, level, kind, what, hint='', file=None) -> dict:
    return {
        'file': str(path if file is None else file),
        'line': int(line or 1),
        'kind': kind,
        'level': level,
        'what': what,
        'hint': hint or '',
    }


def _pattern_lint_finding(line, expected, found, hint='') -> dict:
    return {'line': int(line or 1), 'expected': expected, 'found': found, 'hint': hint or ''}


def _pattern_lint_what(row: dict) -> str:
    return f"expected {row.get('expected')}, found {row.get('found')}"


def _pattern_lint_repo_root(path) -> Path:
    spot = Path(path).resolve()
    for ancestor in spot.parents:
        if ((ancestor / '.git').exists()
                or (ancestor / 'pyproject.toml').is_file()
                or (ancestor / '.claude-plugin' / 'plugin.json').is_file()):
            return ancestor
    for ancestor in spot.parents:
        if ancestor.name == 'docs' and (ancestor / 'rule').is_dir():
            return ancestor.parent
        if ancestor.name == 'skills':
            return ancestor.parent
    return spot.parent


def _pattern_lint_read_text(path):
    try:
        return Path(path).read_text(encoding='utf-8'), ''
    except OSError as err:
        return '', str(err)


def _pattern_lint_json(path):
    text, error = _pattern_lint_read_text(path)
    if error:
        return None, error
    try:
        return json.loads(text), ''
    except json.JSONDecodeError as err:
        return None, f'{err.msg} at line {err.lineno}'


def _pattern_lint_toml(path):
    text, error = _pattern_lint_read_text(path)
    if error:
        return None, error
    try:
        import tomllib
    except ImportError:  # Python 3.10: read the two project keys by text
        return _pattern_lint_toml_fallback(text), ''
    try:
        return tomllib.loads(text), ''
    except Exception as err:  # noqa: BLE001 — a broken TOML is a finding, not a crash
        return None, str(err)


def _pattern_lint_toml_fallback(text: str) -> dict:
    data = {}
    section = ''
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            section = stripped[1:-1].strip()
            continue
        if section == 'project' and '=' in stripped:
            key, value = stripped.split('=', 1)
            key = key.strip()
            if key in ('name', 'version'):
                data.setdefault('project', {})[key] = value.strip().strip('"\'')
    return data


def _pattern_lint_line_of(path, needle: str) -> int:
    text, _error = _pattern_lint_read_text(path)
    spot = text.find(str(needle))
    return text.count('\n', 0, spot) + 1 if spot >= 0 else 1


def _pattern_lint_strip_fences(text: str) -> str:
    lines = text.splitlines(keepends=True)
    out = []
    fence = None
    for line in lines:
        stripped = line.lstrip()
        if fence is None:
            match = re.match(r'^(`{3,}|~{3,})', stripped)
            if match:
                fence = match.group(1)
                out.append('\n' if line.endswith('\n') else '')
                continue
            out.append(line)
            continue
        if stripped.startswith(fence[0] * len(fence)) and stripped.strip().strip(fence[0]) == '':
            fence = None
        out.append('\n' if line.endswith('\n') else '')
    return ''.join(out)


def _pattern_lint_markers(path) -> list:
    text, error = _pattern_lint_read_text(path)
    if error:
        return []
    if Path(path).suffix.lower() in ('.md', '.markdown'):
        text = _pattern_lint_strip_fences(text)
    found = []
    for match in _PATTERN_LINT_ALLOW_HTML.finditer(text):
        found.append((match.start(), match.group(1)))
    for match in _PATTERN_LINT_ALLOW_LINE.finditer(text):
        found.append((match.start(), match.group(1)))
    out = []
    for start, content in sorted(found, key=lambda one: one[0]):
        line = text.count('\n', 0, start) + 1
        parsed = _PATTERN_LINT_ALLOW_CONTENT.match(content.strip())
        if parsed and parsed.group(2).strip():
            out.append((line, parsed.group(1), parsed.group(2).strip(), True))
        else:
            out.append((line, '', '', False))
    return out


def _pattern_lint_apply_allows(findings: list, matched: list, known_rules: set) -> tuple:
    by_file = {}
    for row in findings:
        by_file.setdefault(row['file'], []).append(row)
    paths = {str(path): path for path in matched}
    for row in findings:
        paths.setdefault(row['file'], Path(row['file']))
    exceptions = 0
    out = []
    allow_rows = []
    for file_text, path in sorted(paths.items()):
        rows = by_file.get(file_text, [])
        for line, rule, why, valid in _pattern_lint_markers(path):
            if not valid:
                allow_rows.append(_pattern_lint_row(
                    path, line, 'stop', 'allow',
                    'expected a rule and a reason, found an incomplete exception',
                    'write `pattern_lint: allow <rule> — <why>`'))
                continue
            if rule not in known_rules:
                continue
            exceptions += 1
            matching = [row for row in rows if row['kind'] == rule]
            if matching:
                rows = [row for row in rows if row not in matching]
            else:
                allow_rows.append(_pattern_lint_row(
                    path, line, 'stop', 'allow',
                    f'expected rule `{rule}` to silence a finding here, found none',
                    'remove the stale exception or fix the finding it was meant for'))
        out.extend(rows)
    out.extend(allow_rows)
    return out, exceptions


def _pattern_lint_main(argv: list) -> int:
    parser = argparse.ArgumentParser(
        description='Check files against the PATTERN cards and print the findings.')
    parser.add_argument('root', nargs='?', default='.', help='file or folder to check')
    parser.add_argument('--json', action='store_true', help='print findings as JSON')
    parser.add_argument('--live', action='store_true', help='run live rules too')
    args = parser.parse_args(argv)
    try:
        report = pattern_lint_report(args.root, live=args.live)
    except (FileNotFoundError, ValueError) as err:
        print(f'error: {err}', file=sys.stderr)
        return 2
    found = report['findings']
    if args.json:
        print(json.dumps(found, ensure_ascii=False, indent=2))
    else:
        print(pattern_lint_format(found, report))
    return 1 if any(one['level'] == 'stop' for one in found) else 0


if __name__ == '__main__':
    raise SystemExit(_pattern_lint_main(sys.argv[1:]))
