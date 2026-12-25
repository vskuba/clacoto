"""
Pattern inventory: one row per detected instance — pattern, roles, completeness, drifts.

Search: pattern inventory of a code folder, which instances of which patterns the code has, role filling and drifts per instance
Documentation: code_pattern

    from clacoto_tools.code_.pattern.code_pattern_inventory import code_pattern_inventory

    rows = code_pattern_inventory(['src/App'])['rows']
    # row: {'id', 'name_en', 'file', 'line', 'language', 'confidence', 'completeness',
    #       'roles': [...], 'drifts': [...]}  — one row per instance, not per pattern

    python -m clacoto_tools.code_.pattern.code_pattern_inventory src/App        # text report
    python -m clacoto_tools.code_.pattern.code_pattern_inventory src/App --json # machine readable

The detector (`code_pattern_detect`) answers "is this an instance?"; the inventory asks the
question of the next step — "what did the author actually build here?". Each instance of the
detector becomes a row: the catalog pattern (with its dialect resolved to the parent shape,
`code_pattern_roles`), the roles that fill (`symbol`, `file`, `line`) and the roles that are gaps,
the percent of required roles filled (`completeness`) and the drifts from the catalog shape —
`absent` (a role nobody fills) or `contradiction` (roles that disagree with each other, like a
container config declaring a factory the code never calls).

Confidence is carried over from the detector and demoted when the roles disagree with it: an
instance whose completeness is under `CODE_PATTERN_INVENTORY_TRUST` percent, which carries two or more
drifts, or carries a `contradiction` drift, drops one level (`high → medium`, `medium → low`).
A high-confidence detection of a half-built pattern is a question for the next step, not a
verdict.

The same facts the detector saw are the only input: `code_tree_facts` + sources → detect →
role check. Python, PHP, JS/TS — whatever `code_tree_facts` reads; a language the rules do not
cover simply yields fewer rows, never an error. Exit code is always 0.
"""
import argparse
import sys

from clacoto_tools.code_.code_tree import code_tree_facts, code_tree_lang
from clacoto_tools.code_.pattern.code_pattern import code_pattern_texts
from clacoto_tools.code_.pattern.code_pattern import code_pattern_detect, CodePatternCtx
from clacoto_tools.code_.pattern.code_pattern_roles import code_pattern_roles_check

# Completeness under this percent — the instance is a partial shape; confidence drops one level.
CODE_PATTERN_INVENTORY_TRUST = 70
# Drifts at this count — several roles off the catalog shape; confidence drops one level.
CODE_PATTERN_INVENTORY_DRIFT_SPREAD = 2
# Confidence after recognition, per detector confidence, when completeness or drifts say "partial".
CODE_PATTERN_INVENTORY_DEMOTED = {'high': 'medium', 'medium': 'low'}


def code_pattern_inventory_confidence(detected: str, completeness: int, drifts: list) -> str:
    """Detector confidence, demoted one level when the role model disagrees with it.

    Search: inventory confidence demotion, detected confidence questioned by roles,
    completeness and drifts demote high to medium

    Disagreement — completeness under `CODE_PATTERN_INVENTORY_TRUST`, `CODE_PATTERN_INVENTORY_DRIFT_SPREAD` drifts or
    more, or at least one `contradiction` drift: a role that contradicts another is a sharper
    signal than a plain absence, so one contradiction already questions the detection.
    """
    contradict = any(drift['kind'] == 'contradiction' for drift in drifts)
    if completeness >= CODE_PATTERN_INVENTORY_TRUST and len(drifts) < CODE_PATTERN_INVENTORY_DRIFT_SPREAD and not contradict:
        return detected
    return CODE_PATTERN_INVENTORY_DEMOTED.get(detected, detected)


def code_pattern_inventory(paths, texts: dict | None = None) -> dict:
    """Recognise the patterns a code folder implements: a row per instance with roles and drifts.

    Search: pattern inventory; which patterns the code implements and how completely; role
    filling, completeness and drifts per instance; pattern recognition report data

    Args:
        paths: files or directories with code (any language `code_tree_facts` reads).
        texts: optional pre-read sources — `{file: text}`; by default the files are read here.

    Returns:
        dict: `label` (paths joined), `files`, `langs`, `rows` — one per detector instance,
        sorted by category, pattern, file, line; `hints` — signs that did not become an
        instance (input for the next step, not rows).
    """
    paths = list(paths if isinstance(paths, (list, tuple)) else [paths]) or ['.']
    facts = code_tree_facts(paths)
    texts = code_pattern_texts(facts) if texts is None else texts
    detected = code_pattern_detect(facts, texts)
    ctx = CodePatternCtx(facts, texts)
    rows = []
    for inst in detected['instances']:
        verdict = code_pattern_roles_check(inst['id'], inst, ctx)
        rows.append({'id': inst['id'], 'shape': verdict['shape'],
                     'name_en': inst['name_en'], 'name_ru': inst['name_ru'],
                     'category': inst['category'], 'file': inst['file'], 'line': inst['line'],
                     'language': code_tree_lang(inst['file']),
                     'detected': inst['confidence'],
                     'confidence': code_pattern_inventory_confidence(
                         inst['confidence'], verdict['completeness'], verdict['drifts']),
                     'completeness': verdict['completeness'],
                     'roles': verdict['roles'], 'drifts': verdict['drifts'],
                     'classes': inst['classes'], 'funcs': inst['funcs']})
    order = {'creational': 0, 'structural': 1, 'behavioral': 2, 'architectural': 3}
    rows.sort(key=lambda row: (order.get(row['category'], 9), row['id'], row['file'], row['line']))
    return {'label': ' · '.join(str(path) for path in paths) or '.',
            'files': facts['files'], 'langs': facts['langs'], 'rows': rows,
            'hints': detected['hints']}


def _main(argv) -> int:
    """The CLI: the text report by default, the JSON report with `--json`; always exits 0."""
    from clacoto_tools.code_.pattern.code_pattern_report import code_pattern_report_json, code_pattern_report_text
    parser = argparse.ArgumentParser(
        prog='code_pattern_inventory',
        description='Recognise which catalog patterns the code implements and how completely: '
                    'a pattern inventory — one row per instance with roles, drifts and confidence.',
        epilog='Exit code is always 0 — a file that cannot be read simply yields no rows, never a crash.',
    )
    parser.add_argument('paths', nargs='*', default=['.'], help='folders and files to scan (default: .)')
    parser.add_argument('--json', action='store_true', help='print the JSON report instead of text')
    args = parser.parse_args(argv)

    report = code_pattern_inventory(args.paths)
    print(code_pattern_report_json(report) if args.json else code_pattern_report_text(report))
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))
