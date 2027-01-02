"""The answers a person wrote for the Overview error rows: `meta.row_answers`.

One source: the `event.note` journal rows with `closes` and `answered` whose subject
starts with `overview:` — the same events `event_answer` writes for alerts. The model
carries them once, newest per subject, pruned to 90 days: a page never reads the journal
for an answer.

Search: row answers of the Overview, meta row_answers, overview answers newest per subject.
Documentation: tool_report
"""
TOOL_STATS_ROW_ANSWERS_PREFIX = 'overview:'
TOOL_STATS_ROW_ANSWERS_KEEP_DAYS = 90


def tool_stats_row_answers(journal: list, now: float) -> dict:
    """`{subject: {'t': epoch seconds, 'note': detail}}` of the overview answers in `journal`.

    Search: collect row answers, overview answers newest per subject, answers kept 90 days.

    Only an `event.note` with `closes` and `answered` and a subject of the `overview:`
    family counts; a later answer of the same subject replaces an earlier one, and one
    older than `TOOL_STATS_ROW_ANSWERS_KEEP_DAYS` days before `now` is dropped.
    """
    keep_from = float(now) - TOOL_STATS_ROW_ANSWERS_KEEP_DAYS * 86400
    out: dict = {}
    for event in journal or []:
        if not isinstance(event, dict) or event.get('kind') != 'event.note':
            continue
        payload = event.get('payload')
        if not isinstance(payload, dict) or payload.get('closes') is not True \
                or payload.get('answered') is not True:
            continue
        subject = str(payload.get('subject') or '')
        if not subject.startswith(TOOL_STATS_ROW_ANSWERS_PREFIX):
            continue
        try:
            t = float(event.get('t') or 0)
        except (TypeError, ValueError):
            continue
        if t < keep_from:
            continue
        current = out.get(subject)
        if current is None or t >= current['t']:
            out[subject] = {'t': t, 'note': str(payload.get('detail') or '')}
    return out
