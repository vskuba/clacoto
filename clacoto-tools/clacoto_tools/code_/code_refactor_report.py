"""Report rendering for pattern proposals: the text a human reads and the JSON a machine reads.

Search: render ranked pattern proposals as text and stable JSON, one block per plan
Documentation: code_refactor

    from clacoto_tools.code_.code_refactor_plan import code_refactor_plan_report
    from clacoto_tools.code_.code_refactor_report import code_refactor_report_text, code_refactor_report_json

    print(code_refactor_report_text(code_refactor_plan_report(['src/App'])))     # ranked plans, one block each
    print(code_refactor_report_json(code_refactor_plan_report(['src/App'])))     # the same report, machine readable

The text report opens with a header (label, files, langs, plan counts by kind, risk and
verdict), then one block per plan in ranking order — the top `CODE_REFACTOR_REPORT_SHOW_LIMIT` (10)
by default, `show=None` or the CLI `--all` for every plan: id, kind, title, a `[leave as is]`
marker for leave verdicts, the evidence spot, the pattern with its `why`, the reuse list (an
existing device, or `no existing device — a new seam`), the files, the interfaces, the tests to
write first, the ordered steps, and the risk line. The JSON report is the report dict itself —
`json.dumps` with sorted keys, so two runs over the same tree give byte-identical output and
diffs stay meaningful.
"""
import json

# Listing caps for the text report — a block stays readable; the dict keeps everything.
CODE_REFACTOR_REPORT_EVIDENCE_LIMIT = 3
CODE_REFACTOR_REPORT_REUSE_LIMIT = 4
CODE_REFACTOR_REPORT_INTERFACES_LIMIT = 5
CODE_REFACTOR_REPORT_TESTS_LIMIT = 3
CODE_REFACTOR_REPORT_STEPS_LIMIT = 6
# How many plans the text report shows by default — the ranked head, the rest counted in the
# header line and reachable with `--all` or `show=None`.
CODE_REFACTOR_REPORT_SHOW_LIMIT = 10


def code_refactor_report_text(report: dict, show=CODE_REFACTOR_REPORT_SHOW_LIMIT) -> str:
    """The proposals as a text report: header, then one block per plan in ranking order.

    Search: a text report of pattern proposals — one block per plan in ranking order

    Args:
        report: the dict `code_refactor_plan_report` returns.
        show: how many ranked plans to render; `None` shows every plan.

    Returns:
        str: the report — the header line counts every plan, the blocks show the top `show`.
    """
    counts = report['counts']
    lines = [
        f"Pattern proposals — {report['label']}",
        f"  {report['files']} files · {', '.join(report['langs']) or 'no languages'} · "
        f"{counts['plans']} plans "
        f"({counts['by_kind']['smell']} from smells, {counts['by_kind']['drift']} from drifts; "
        f"risk: {counts['by_risk']['low']} low, {counts['by_risk']['medium']} medium, "
        f"{counts['by_risk']['high']} high; "
        f"verdict: {counts['by_verdict']['propose']} propose, "
        f"{counts['by_verdict']['leave_as_is']} leave as is)",
    ]
    if not report['plans']:
        lines.append('')
        lines.append('  No findings — no smells and no drifted instances in the scanned roots.')
        return '\n'.join(lines)
    shown = report['plans'] if show is None else report['plans'][:show]
    for plan in shown:
        marker = '  [leave as is]' if plan['verdict'] == 'leave_as_is' else ''
        lines.append('')
        lines.append(f"{plan['id']}  [{plan['kind']}] {plan['title']}{marker}  "
                     f"(value {plan['value']}, risk {plan['risk']['level']})")
        for spot in plan['evidence'][:CODE_REFACTOR_REPORT_EVIDENCE_LIMIT]:
            lines.append(f"  evidence: {spot['id']} ({spot['kind']}) at {spot['file']}:{spot['line']} "
                         f"— {spot['text']}")
        lines.append(f"  pattern: {plan['pattern']['id']} — {plan['pattern']['why']}")
        reuse = ', '.join(f"{item['symbol']} ({item['file']}:{item['line']})"
                          for item in plan['reuse'][:CODE_REFACTOR_REPORT_REUSE_LIMIT])
        lines.append(f"  reuse: {reuse or 'no existing device — a new seam'}")
        lines.append(f"  files: {', '.join(plan['files'])}")
        for interface in plan['interfaces'][:CODE_REFACTOR_REPORT_INTERFACES_LIMIT]:
            lines.append(f"  interface: {interface}")
        for test in plan['tests_first'][:CODE_REFACTOR_REPORT_TESTS_LIMIT]:
            lines.append(f"  tests first: {test}")
        lines.append('  steps:')
        for index, step in enumerate(plan['steps'][:CODE_REFACTOR_REPORT_STEPS_LIMIT], start=1):
            lines.append(f"    {index}. {step}")
        lines.append(f"  risk: {plan['risk']['level']} — {plan['risk']['notes']}")
    overflow = len(report['plans']) - len(shown)
    if overflow > 0:
        lines.append('')
        lines.append(f"  {overflow} more plans — re-run with --all to see every plan.")
    return '\n'.join(lines)


def code_refactor_report_json(report: dict) -> str:
    """The proposals as JSON: the report dict, sorted keys, two spaces — stable for diffs.

    Search: the pattern proposals as JSON — sorted keys, stable for diffs
    """
    return json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)