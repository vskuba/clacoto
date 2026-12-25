"""
Recognize reports: the inventory dict as text or as JSON — one place that prints a run.

Search: pattern inventory as text, inventory as JSON, rows grouped by pattern with roles and drifts
Documentation: code_pattern

    from clacoto_tools.code_.pattern.code_pattern_report import code_pattern_report_text, code_pattern_report_json

    print(code_pattern_report_text(code_pattern_inventory(['src/App'])))   # sections per pattern, rows under each
    print(code_pattern_report_json(code_pattern_inventory(['src/App'])))   # the same inventory, machine readable

The text report: a header (label, files, languages, instances, rows that drift), then one
section per pattern that has rows — in inventory order — each row one line
`file:line  completeness%  confidence` followed by the role lines (`role = symbol (file:line)`
or `role — gap: <expectation>`) and the drift lines with kind, text and evidence. The hints
section (signs that did not become instances) is capped and comes last. The JSON report is
the inventory dict itself. Both are stable for the same input — the rows are sorted by the
inventory before rendering.
"""
import json

CODE_PATTERN_REPORT_LIST_LIMIT = 6    # role/drift lists longer than this are cut with an ellipsis
CODE_PATTERN_REPORT_HINT_LIMIT = 10   # hints shown before the rest are counted away


def code_pattern_report_text(inventory: dict) -> str:
    """The pattern inventory as text: header, one section per pattern, the hints last.

    Search: inventory sections per pattern, role lines and drift lines in text

    Args:
        inventory: the report shape of `code_pattern_inventory` — `label`, `files`, `langs`,
            `rows`, `hints`.

    Returns:
        str: the report, one section after another, stable for the same input.
    """
    rows = inventory.get('rows', [])
    langs = ' · '.join(inventory.get('langs', [])) or 'no languages parsed'
    drifting = sum(1 for row in rows if row['drifts'])
    lines = [f'Pattern inventory — {inventory.get("label", ".")}',
             f'  {inventory.get("files", 0)} files · {langs} · '
             f'{len(rows)} instances, {drifting} with drifts']

    seen = []
    for row in rows:
        if row['id'] not in seen:
            seen.append(row['id'])
    for pattern_id in seen:
        found = [row for row in rows if row['id'] == pattern_id]
        lines += ['', f'{found[0]["name_en"]} ({pattern_id}) — {len(found)} instances']
        for row in found:
            lines.append(f'  {row["file"]}:{row["line"]}  {row["completeness"]}% complete  '
                         f'{row["confidence"]}'
                         + (f' (detected {row["detected"]})' if row['confidence'] != row['detected'] else ''))
            for role in row['roles'][:CODE_PATTERN_REPORT_LIST_LIMIT]:
                if role['found']:
                    symbols = ', '.join(f"{symbol['symbol']} ({symbol['file']}:{symbol['line']})"
                                        for symbol in role['symbols'][:3])
                    lines.append(f'      {role["role"]} = {symbols}')
                else:
                    lines.append(f'      {role["role"]} — gap: {role["expect"]}')
            if len(row['roles']) > CODE_PATTERN_REPORT_LIST_LIMIT:
                lines.append(f'      … {len(row["roles"]) - CODE_PATTERN_REPORT_LIST_LIMIT} more roles')
            for drift in row['drifts'][:CODE_PATTERN_REPORT_LIST_LIMIT]:
                evidence = drift['evidence']
                spot = (f'{evidence["file"]}:{evidence["line"]}' if 'file' in evidence
                        else evidence.get('symbol', ''))
                lines.append(f'      drift [{drift["kind"]}] {drift["id"]}: {drift["text"]}'
                             + (f'  ({spot})' if spot else ''))

    hints = inventory.get('hints', [])
    if hints:
        lines += ['', f'Signs that did not become instances ({len(hints)}):']
        for hint in hints[:CODE_PATTERN_REPORT_HINT_LIMIT]:
            lines.append(f'  {hint["file"]}:{hint["line"]}  {hint["id"]}  {hint["text"]}')
        if len(hints) > CODE_PATTERN_REPORT_HINT_LIMIT:
            lines.append(f'  … {len(hints) - CODE_PATTERN_REPORT_HINT_LIMIT} more')
    return '\n'.join(lines)


def code_pattern_report_json(inventory: dict) -> str:
    """The pattern inventory as a JSON string — the inventory dict itself, for a machine to read.

    Search: inventory as JSON string, machine readable rows roles drifts

    Args:
        inventory: the report shape of `code_pattern_inventory`.

    Returns:
        str: the inventory as JSON — `label`, `files`, `langs`, `rows`, `hints`, two-space
        indented, keys sorted so the same input gives the same text.
    """
    return json.dumps(inventory, indent=2, sort_keys=True)
