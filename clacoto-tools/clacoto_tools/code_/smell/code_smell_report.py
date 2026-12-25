"""Smell reports: the report dict as text or as JSON — one place that prints a run.

Search: smell report as text, smell report as JSON, findings by severity with evidence lines
Documentation: code_smell

    from clacoto_tools.code_.smell.code_smell_report import code_smell_report_text, code_smell_report_json

    print(code_smell_report_text(code_smell_detect(['src'])))   # sections per smell, evidence under each
    print(code_smell_report_json(code_smell_detect(['src'])))   # the same report, machine readable

The text report: a header (label, files, languages, findings by severity), one section per
smell of the catalog in registry order — the heading shows the count and the languages the
smell covers, a section with no findings says so, and each finding is one line
`severity  file:line  detail` with its evidence indented under it. The errors section (files
that did not parse, capped) comes last. The JSON report is the report dict itself — the same
numbers, for a machine to read. Both are stable for the same input: findings are sorted by
severity then file then line before they are rendered.
"""
import json

from clacoto_tools.code_.smell.code_smell_catalog import CODE_SMELL_CATALOG, CODE_SMELL_SEVERITIES

CODE_SMELL_REPORT_LIST_LIMIT = 8      # evidence lists longer than this are cut with an ellipsis
CODE_SMELL_REPORT_ERROR_LIMIT = 10    # errors shown before the rest are counted away


def code_smell_report_text(report: dict) -> str:
    """The smell report as text: header, one section per smell, the errors last.

    Search: smell report sections with evidence lines, findings sorted by severity in text

    Args:
        report: the report shape of `code_smell_detect` — `label`, `files`, `langs`, `counts`,
            `coverage`, `thresholds`, `findings`, `errors`.

    Returns:
        str: the report, one section after another, stable for the same input.
    """
    counts = report.get('counts', {})
    by_severity = counts.get('by_severity', {name: 0 for name in CODE_SMELL_SEVERITIES})
    severity_line = ', '.join(f'{name} {by_severity.get(name, 0)}' for name in CODE_SMELL_SEVERITIES)
    langs = ' · '.join(report.get('langs', [])) or 'no languages parsed'
    lines = [f'Smell report — {report.get("label", ".")}',
             f'  {report.get("files", 0)} files · {langs} · '
             f'{counts.get("findings", 0)} findings: {severity_line}']

    for entry in CODE_SMELL_CATALOG:
        smell_id = entry['id']
        found = [finding for finding in report.get('findings', []) if finding['smell'] == smell_id]
        lines += ['', f'{entry["name"]} ({smell_id}) — {len(found)} findings · '
                      f'covers {", ".join(entry["languages"])}', f'  {entry["desc"]}']
        if not found:
            lines.append('  (no findings)')
            continue
        for finding in found:
            lines.append(f'  {finding["severity"]:<6}  {finding["file"]}:{finding["line"]}  {finding["detail"]}')
            evidence = _code_smell_report_evidence_line(finding.get('evidence', {}))
            if evidence:
                lines.append(f'          {evidence}')

    errors = report.get('errors', [])
    if errors:
        lines += ['', f'Files that did not parse cleanly ({len(errors)}):']
        for error in errors[:CODE_SMELL_REPORT_ERROR_LIMIT]:
            lines.append(f'  {error["file"]}: {error["error"]}')
        if len(errors) > CODE_SMELL_REPORT_ERROR_LIMIT:
            lines.append(f'  … {len(errors) - CODE_SMELL_REPORT_ERROR_LIMIT} more')
    return '\n'.join(lines)


def code_smell_report_json(report: dict) -> str:
    """The smell report as a JSON string — the report dict itself, for a machine to read.

    Search: smell report as JSON string, machine readable smell findings with evidence

    Args:
        report: the report shape of `code_smell_detect`.

    Returns:
        str: the report as JSON — `label`, `files`, `langs`, `counts`, `coverage`,
        `thresholds`, `findings`, `errors`, two-space indented.
    """
    return json.dumps(report, indent=2)


def _code_smell_report_evidence_line(evidence: dict) -> str:
    """One evidence dict as a single line: lists cut at the limit, partner dicts as `name x count`."""
    parts = []
    for key, value in evidence.items():
        if isinstance(value, (list, tuple)):
            parts.append(f'{key}: {_code_smell_report_list_text(value)}')
        elif isinstance(value, dict):
            parts.append(f'{key}: {value}')
        else:
            parts.append(f'{key}: {value}')
    return ' · '.join(parts)


def _code_smell_report_list_text(items) -> str:
    """A list of evidence values as text — partner dicts as `name x count`, the rest joined."""
    rendered = []
    for item in items[:CODE_SMELL_REPORT_LIST_LIMIT]:
        if isinstance(item, dict) and 'file' in item and 'count' in item:
            rendered.append(f'{item["file"]} x{item["count"]}')
        else:
            rendered.append(str(item))
    if len(items) > CODE_SMELL_REPORT_LIST_LIMIT:
        rendered.append('…')
    return ', '.join(rendered)