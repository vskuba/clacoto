"""Smell detection: the five detectors keyed by the registry ids, the report shape, the CLI.

Search: detect long parameter lists and god classes, feature envy detection, git co-change shotgun surgery detection, duplicated key family detection
Documentation: code_smell

    from clacoto_tools.code_.smell.code_smell import code_smell_detect, code_smell_detect_severity

    report = code_smell_detect(['src'])          # the report shape of the module docstring
    code_smell_detect_severity(12, 5)                   # 'high' — 2.4x its threshold

`CODE_SMELL_DETECTORS` maps each `CODE_SMELL_CATALOG` id to a detector; the catalog test keeps the two
registry lists in step. A detector takes `(facts, thresholds, paths)` and returns findings —
each one a dict with `smell`, `name`, `severity`, `file`, `line`, `measured`, `threshold`,
`detail`, `evidence`, `languages`: the evidence rule is that a finding without a file, a
line, the measured number and the threshold it crossed is dropped before the report is built.

Severity is one rule for all smells (`code_smell_detect_severity`): measured over threshold — at or above
`CODE_SMELL_SEVERITY_HIGH_RATIO` is `high`, at or above `CODE_SMELL_SEVERITY_MEDIUM_RATIO` is `medium`,
the rest is `low`.

The report shape:

| Key | What it holds |
|---|---|
| `label` | what was scanned — the paths joined, `.` when none |
| `files` / `langs` | files walked and the languages found |
| `counts` | `findings`, `by_severity` (high/medium/low, zeros included), `by_smell` (every catalog id, zeros included) |
| `coverage` | every catalog id with its languages — what each smell covers |
| `thresholds` | the merged thresholds: catalog values with the caller's overrides on top |
| `findings` | the findings, sorted by severity then file then line |
| `errors` | files that did not parse (`code_smell_facts` records them; the walk went on) |

The CLI prints the text report by default and the JSON report with `--json`; it always exits 0
— a parse failure is a finding of its own (in `errors`), never a crash.

    python -m clacoto_tools.code_.smell.code_smell src --json

`shotgun_surgery` is the only detector that reaches outside the walk: read-only `git log`
over a bounded window (`git_window_commits` commits, `max_files_per_commit` files per commit)
counting which modules co-change. Bulk commits (over `bulk_files_max` files), merge commits
and rename-only commits are excluded before the counts — a lint-debt pass or a mass rename
co-changes everything with everything and says nothing about coupling — and a pair of files
counts only when it persists in at least `min_persist` of the remaining commits. Candidates
are the parsed files inside the repository; a folder outside a git repository simply shows
no findings of this smell.
"""
import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from clacoto_tools.code_.smell.code_smell_catalog import (
    CODE_SMELL_CATALOG, CODE_SMELL_CATALOG_BY_ID, CODE_SMELL_SEVERITIES, CODE_SMELL_SEVERITY_HIGH_RATIO,
    CODE_SMELL_SEVERITY_MEDIUM_RATIO,
)
from clacoto_tools.code_.smell.code_smell_facts import code_smell_facts_map
from clacoto_tools.code_.smell.code_smell_report import code_smell_report_json, code_smell_report_text

CODE_SMELL_DETECTORS = {}   # id -> detector, registered by the defs below


def code_smell_detect_severity(measured, threshold) -> str:
    """The severity of one measured number over its threshold — one rule for every smell.

    Search: severity from measured over threshold, smell severity high medium low ratio

    At or above `CODE_SMELL_SEVERITY_HIGH_RATIO` (2x) the finding is `high`, at or above
    `CODE_SMELL_SEVERITY_MEDIUM_RATIO` (1.5x) it is `medium`, the rest is `low`. A threshold of 0
    or less is `high` — the caller asked for a finding at any positive measure.
    """
    if threshold <= 0:
        return CODE_SMELL_SEVERITIES[0]
    return _code_smell_ratio_severity(measured / threshold)


def code_smell_detect(paths, thresholds=None) -> dict:
    """The smell report of a folder, a file or a list of them.

    Search: detect code smells in a folder, run the five smell detectors with threshold overrides

    Args:
        paths: a folder, a file, or a list of them — the same inputs `code_smell_facts_map` takes.
        thresholds: optional overrides per smell id, merged over the catalog values
            (`{'long_parameter_list': {'max_params': 4}}`). Unknown ids are ignored.

    Returns:
        dict: the report shape of the module docstring — `label`, `files`, `langs`, `counts`,
        `coverage`, `thresholds`, `findings`, `errors`. Findings without evidence are dropped;
        a parse failure is an `errors` entry, never a crash.
    """
    if isinstance(paths, (str, Path)):
        paths = [paths]
    facts = code_smell_facts_map(paths)
    merged = {entry['id']: dict(entry['thresholds']) for entry in CODE_SMELL_CATALOG}
    for smell_id, overrides in (thresholds or {}).items():
        if smell_id in merged:
            merged[smell_id].update(overrides)

    findings = []
    for entry in CODE_SMELL_CATALOG:
        detector = CODE_SMELL_DETECTORS.get(entry['id'])
        if detector is None:
            continue
        findings += [finding for finding in detector(facts, merged[entry['id']], paths)
                     if _code_smell_has_evidence(finding)]

    rank = {name: index for index, name in enumerate(CODE_SMELL_SEVERITIES)}
    findings.sort(key=lambda item: (rank.get(item['severity'], len(rank)), item['file'], item['line']))

    counts = {'findings': len(findings),
              'by_severity': {name: 0 for name in CODE_SMELL_SEVERITIES},
              'by_smell': {entry['id']: 0 for entry in CODE_SMELL_CATALOG}}
    for finding in findings:
        counts['by_severity'][finding['severity']] += 1
        counts['by_smell'][finding['smell']] += 1

    return {
        'label': ' · '.join(str(path) for path in (paths if isinstance(paths, (list, tuple)) else [paths])) or '.',
        'files': facts['files'],
        'langs': facts['langs'],
        'counts': counts,
        'coverage': {entry['id']: list(entry['languages']) for entry in CODE_SMELL_CATALOG},
        'thresholds': merged,
        'findings': findings,
        'errors': facts['errors'],
    }


def _code_smell_ratio_severity(ratio: float) -> str:
    """The severity of one ratio — the single rule every smell's severity comes from."""
    if ratio >= CODE_SMELL_SEVERITY_HIGH_RATIO:
        return CODE_SMELL_SEVERITIES[0]
    if ratio >= CODE_SMELL_SEVERITY_MEDIUM_RATIO:
        return CODE_SMELL_SEVERITIES[1]
    return CODE_SMELL_SEVERITIES[2]


def _code_smell_finding(smell_id: str, file: str, line: int, measured, threshold, detail: str,
                   evidence: dict, severity: str = None) -> dict:
    entry = CODE_SMELL_CATALOG_BY_ID[smell_id]
    return {
        'smell': smell_id,
        'name': entry['name'],
        'severity': severity or code_smell_detect_severity(measured, threshold),
        'file': str(file),
        'line': line,
        'measured': measured,
        'threshold': threshold,
        'detail': detail,
        'evidence': evidence,
        'languages': list(entry['languages']),
    }


def _code_smell_detect_long_parameter_list(facts, thresholds, paths):
    """Functions and methods with more declared parameters than `max_params`."""
    limit = thresholds['max_params']
    found = []
    for cls in facts['classes']:
        for method in cls['methods']:
            if method['param_count'] > limit:
                found.append(_code_smell_finding(
                    'long_parameter_list', method['file'], method['line'], method['param_count'],
                    limit,
                    f"{cls['name']}::{method['name']} — {method['param_count']} params > {limit}",
                    {'in': f"class {cls['name']}", 'name': method['name'],
                     'params': method['param_names'], 'max_params': limit}))
    for func in facts['funcs']:
        if func['param_count'] > limit:
            found.append(_code_smell_finding(
                'long_parameter_list', func['file'], func['line'], func['param_count'], limit,
                f"{func['name']}() — {func['param_count']} params > {limit}",
                {'in': 'function', 'name': func['name'],
                 'params': func['param_names'], 'max_params': limit}))
    found.sort(key=lambda item: (-item['measured'], item['file'], item['line']))
    return found


def _code_smell_detect_god_class(facts, thresholds, paths):
    """Classes crossing both `min_methods` methods and `min_fan_out` distinct other classes."""
    min_methods, min_fan_out = thresholds['min_methods'], thresholds['min_fan_out']
    found = []
    for cls in facts['classes']:
        methods, refs = len(cls['methods']), len(cls['refs'])
        if methods >= min_methods and refs >= min_fan_out:
            # severity from the worse of the two dimensions — both are shown in the evidence
            severity = _code_smell_ratio_severity(max(methods / min_methods, refs / min_fan_out))
            found.append(_code_smell_finding(
                'god_class', cls['file'], cls['line'], methods, min_methods,
                f"{cls['name']} — {methods} methods (>= {min_methods}) and fan-out {refs} (>= {min_fan_out})",
                {'class': cls['name'], 'methods': methods, 'min_methods': min_methods,
                 'fan_out': refs, 'min_fan_out': min_fan_out, 'refs': cls['refs']},
                severity=severity))
    found.sort(key=lambda item: (-item['measured'], item['file'], item['line']))
    return found


def _code_smell_detect_feature_envy(facts, thresholds, paths):
    """Class methods whose foreign member uses cross `min_foreign_uses` and beat their own."""
    min_foreign = thresholds['min_foreign_uses']
    found = []
    for cls in facts['classes']:
        for method in cls['methods']:
            if method['foreign_uses'] >= min_foreign and method['foreign_uses'] > method['own_uses']:
                found.append(_code_smell_finding(
                    'feature_envy', method['file'], method['line'], method['foreign_uses'], min_foreign,
                    f"{cls['name']}::{method['name']} — {method['foreign_uses']} foreign vs "
                    f"{method['own_uses']} own member uses",
                    {'class': cls['name'], 'method': method['name'],
                     'foreign_uses': method['foreign_uses'], 'own_uses': method['own_uses'],
                     'min_foreign_uses': min_foreign,
                     'foreign_members': method['foreign_members']}))
    found.sort(key=lambda item: (-item['measured'], item['file'], item['line']))
    return found


def _code_smell_detect_shotgun_surgery(facts, thresholds, paths):
    """Parsed files whose persistent `git log` co-change crosses `min_co_changes` in the window."""
    min_co, window = thresholds['min_co_changes'], thresholds['git_window_commits']
    cochange = _code_smell_git_cochange(facts['paths'], window, thresholds['max_files_per_commit'],
                                   thresholds['bulk_files_max'], thresholds['min_persist'])
    if cochange is None:
        return []
    first_line = {}
    for cls in facts['classes']:
        first_line.setdefault(cls['file'], cls['line'])
    for func in facts['funcs']:
        first_line.setdefault(func['file'], func['line'])
    found = []
    for path in facts['paths']:
        resolved = Path(path).resolve()
        try:
            rel = str(resolved.relative_to(_code_smell_git_root(paths)))
        except (ValueError, OSError):
            continue   # outside the repository: a partner, never a candidate
        partners = cochange.get(rel)
        if partners and len(partners) >= min_co:
            found.append(_code_smell_finding(
                'shotgun_surgery', path, first_line.get(str(path), 1), len(partners), min_co,
                f"{rel} — co-changes with {len(partners)} distinct files (>= {min_co}) over "
                f"{window} commits, each pair in >= {thresholds['min_persist']} non-bulk commits",
                {'file': rel, 'co_changes': len(partners), 'min_co_changes': min_co,
                 'partners': [{'file': name, 'count': count} for name, count in partners.most_common(8)],
                 'window_commits': window, 'min_persist': thresholds['min_persist'],
                 'bulk_files_max': thresholds['bulk_files_max']}))
    found.sort(key=lambda item: (-item['measured'], item['file'], item['line']))
    return found


def _code_smell_detect_duplicated_key_families(facts, thresholds, paths):
    """Key sets that appear in at least `min_files` distinct files with `min_keys` keys each."""
    min_keys, min_files = thresholds['min_keys'], thresholds['min_files']
    families = {}
    for family in facts['key_families']:
        if len(family['keys']) < min_keys:
            continue
        families.setdefault(tuple(family['keys']), []).append(family)
    found = []
    for keys, spots in sorted(families.items(), key=lambda item: (-len(item[1]), item[0])):
        spots.sort(key=lambda spot: (spot['file'], spot['line']))
        files = sorted({spot['file'] for spot in spots})
        if len(files) >= min_files:
            occurrences = ', '.join(f"{spot['file']}:{spot['line']}" for spot in spots[:8])
            found.append(_code_smell_finding(
                'duplicated_key_families', spots[0]['file'], spots[0]['line'], len(files), min_files,
                f"keys {{{', '.join(keys)}}} in {len(files)} files (>= {min_files})",
                {'keys': list(keys), 'files': files, 'occurrences': len(spots),
                 'min_files': min_files, 'where': occurrences}))
    return found


CODE_SMELL_DETECTORS.update({
    'long_parameter_list': _code_smell_detect_long_parameter_list,
    'god_class': _code_smell_detect_god_class,
    'feature_envy': _code_smell_detect_feature_envy,
    'shotgun_surgery': _code_smell_detect_shotgun_surgery,
    'duplicated_key_families': _code_smell_detect_duplicated_key_families,
})


def _code_smell_git_root(paths) -> str:
    """The git repository a path lives in — read-only, `None` when it is none or git fails."""
    root = Path(paths[0] if paths else '.').resolve()
    if root.is_file():
        root = root.parent
    try:
        done = subprocess.run(['git', '-C', str(root), 'rev-parse', '--show-toplevel'],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _code_smell_git_cochange(paths, window: int, cap: int, bulk_max: int, min_persist: int):
    """`{file: Counter(partner -> count)}` of persistent co-changes over the last `window` commits.

    Bulk commits (more than `bulk_max` files), merge commits and rename-only commits are excluded:
    a lint-debt pass or a mass rename co-changes everything with everything and says nothing about
    coupling. A pair counts only when it persists in at least `min_persist` of the remaining
    commits — a one-off pairing is noise, a repeated one is a signal.
    """
    root = _code_smell_git_root(paths)
    if root is None:
        return None
    spec = [str(Path(path).resolve()) for path in paths] or ['.']
    try:
        done = subprocess.run(
            ['git', '-C', root, 'log', '--name-status', '--pretty=format:C %H %P',
             '-n', str(window), '--'] + spec,
            capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    cochange = {}
    for block in done.stdout.split('\n\n'):
        files = _code_smell_commit_files(block, cap, bulk_max)
        if files is None:
            continue
        for index, first in enumerate(files):
            for second in files[index + 1:]:
                cochange.setdefault(first, Counter())[second] += 1
                cochange.setdefault(second, Counter())[first] += 1
    return {name: Counter({partner: count for partner, count in partners.items()
                           if count >= min_persist}) for name, partners in cochange.items()}


def _code_smell_commit_files(block: str, cap: int, bulk_max: int):
    """The files one commit block changed, or `None` when the commit carries no coupling signal.

    A block is a `C <hash> <parents…>` line (from `--pretty=format:C %H %P`) followed by
    `git log --name-status` rows (`<status>\\t<path>`). Merge commits (two or more parents) and
    rename-only commits (every row an `R` status) are excluded, and so is a bulk commit — more
    than `bulk_max` files. A rename or copy row contributes the new path, the other statuses the
    single path they carry.
    """
    lines = [line for line in block.splitlines() if line.strip()]
    if not lines or not lines[0].startswith('C '):
        return None
    if len(lines[0].split()) - 2 >= 2:                      # two or more parents: a merge commit
        return None
    files, renames = [], True
    for line in lines[1:]:
        fields = line.split('\t')
        letter = fields[0][0] if fields and fields[0] else ''
        if letter in ('R', 'C') and len(fields) > 2:
            files.append(fields[2])                         # the new name of a rename or copy
        elif len(fields) > 1:
            files.append(fields[1])
        renames = renames and letter == 'R'
    if renames or not files or len(files) > bulk_max:       # rename-only or bulk: no signal
        return None
    return files[:cap]


def _code_smell_has_evidence(finding) -> bool:
    """The evidence rule: a file, a line, the measured number and the threshold it crossed."""
    return bool(finding.get('file')) and finding.get('line') is not None \
        and 'measured' in finding and 'threshold' in finding


def _main(argv) -> int:
    """The CLI: the text report by default, the JSON report with `--json`; always exits 0."""
    parser = argparse.ArgumentParser(
        prog='code_smell',
        description='Detect code smells with evidence: long parameter lists, god classes, '
                    'feature envy, shotgun surgery candidates, duplicated key families.',
        epilog='Exit code is always 0 — a file that does not parse is an error of the report, not a crash.',
    )
    parser.add_argument('paths', nargs='*', default=['.'], help='folders and files to scan (default: .)')
    parser.add_argument('--json', action='store_true', help='print the JSON report instead of text')
    args = parser.parse_args(argv)

    report = code_smell_detect(args.paths)
    print(code_smell_report_json(report) if args.json else code_smell_report_text(report))
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))