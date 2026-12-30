"""
Search miss registry: where we looked and did not find — with the project and the human's context.

A search step whose verdict is `none` — the result is below the found floor, or the agent chose
"none fits" among the listed choices — sinks into the impressions journal
(`tool_find_journal`): there it is a search line, and a miss is one field inside. Without
context a miss is useless: "send a callback again" says nothing about what the human was doing.
Here each such step gets its own line in `~/.cache/tool_usage/missing.jsonl` with the project and
the last human remark before the search; `tool_missing_report` collapses the lines into a
repetition table — what is searched again and again is the candidate for a tool
(`docs/guide/retrospective.md`, §3). The reader also ignores old whole-query rows that glued a
chain's steps into one string (no chain identity, step equal to query and to a multi-step chain's
query or joined steps in the same session, when that phrase is not itself a step); the registry
itself is never rewritten.

    python3 -m clacoto.tool_.tool_missing [--days N] [--project X] [--limit N] [--json] [--backfill]

It writes the impressions journal itself (`tool_find_journal_add` calls `tool_missing_add` only
when the record has a miss): without a miss the transcript is not read at all. `--backfill`
backfills old misses from `recipes.jsonl` that are not yet in the registry — idempotently.
Every written line is also dual-written to the unified event journal (`find.miss`), and
`tool_missing_load` is cut over to that stream with the legacy registry as the compat fallback
(the legacy copy wins a dedupe tie while dual-write runs; `CLACOTO_JOURNAL_READ=0` reads legacy only).

    from clacoto.tool_.tool_missing import tool_missing_add, tool_missing_report
    n = tool_missing_add(record)                       # from the impressions journal
    rows = tool_missing_report(days=7)                 # repetition table

⚠ The context is the **last human remark**, not the intent: an entire agent turn may have lain
between it and the query, and the remark may have gone stale. This is an anchor for memory, not a quote.

⚠ Grouping is textual (case, spaces, trailing punctuation): "find payment" and "payment by uuid"
— different report lines, even about the same thing. Synonyms are collapsed by the human eye, not code.

Search: search miss registry; what was searched and not found; misses repetition table; tool candidate mining.
Documentation: tool_find_journal
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from clacoto.claude_.session.claude_session_transcript import claude_session_transcript_path
from clacoto.tool_.tool_find_journal import tool_find_journal_load
from clacoto.tool_.tool_usage import tool_usage_session_id

# The registry lies next to the `tool_usage` journal — the same directory, the same switch.
TOOL_MISSING_DIR = Path.home() / '.cache' / 'tool_usage'
TOOL_MISSING_FILE = TOOL_MISSING_DIR / 'missing.jsonl'
TOOL_MISSING_FILE_ENV = 'TOOL_MISSING_FILE'          # path from the environment: tests and their own places
TOOL_MISSING_OFF_ENV = 'TOOL_USAGE_OFF'              # the same switch as both records
# Context characters in the registry and in the table: the remark is trimmed, the tables must not spread.
TOOL_MISSING_CONTEXT_CHARS = 400
TOOL_MISSING_TABLE_CONTEXT_CHARS = 120
# Records of the transcript tail: the human remark stands before all the turn's tools,
# 400 lines — with a margin for a turn of dozens of calls; the tail is read, not the file.
TOOL_MISSING_ROWS = 400
# Seconds for the git question about the root: `rev-parse` answers instantly, if it hangs we fall back to cwd.
TOOL_MISSING_GIT_TIMEOUT = 2
# Marks "this was said by the human": harness inserts (`system`, `task_notification`) pass by.
TOOL_MISSING_HUMAN_MARKS = ('', 'human', 'user', 'typed')
# The tail sign when trimming.
TOOL_MISSING_ELLIPSIS = '…'


def tool_missing_add(record, path=None) -> int:
    """Record the search misses from one journal record: a line per step whose verdict is `none`.

    Each written line is also dual-written to the unified event journal
    (`clacoto_journal_append`, kind `find.miss`) — failure-soft, the legacy line stays
    byte-identical, and the journal's copy of `context` gains the secret scrub.

    Search: record search misses from a journal record, log a step with no tool pick, add a search miss

    Args:
        record: the impressions journal record (`tool_find_journal_add`) — `t`, `session`, `cwd`,
            `query`, `steps`.
        path: the registry file; empty — `TOOL_MISSING_FILE` from the environment or the default.

    Returns:
        int: how many lines were appended; 0 — no misses, the record is off or did not write.

    ⚠ It does not throw and does not hold the search: the transcript is read only when a miss
    exists, any read failure — a line without context, a write failure — silence.

    ⚠ `context` is the last human remark before the search, not the query's intent; an entire
    agent turn may have lain between it and the step.
    """
    if os.environ.get(TOOL_MISSING_OFF_ENV) == '1':
        return 0
    record = record if isinstance(record, dict) else {}
    steps = [s for s in (record.get('steps') or []) if isinstance(s, dict) and _is_miss(s)]
    if not steps:
        return 0                                     # no miss — the transcript is not touched
    target = _target(path)
    if target is None:
        return 0                                     # under pytest without an explicit path we do not write
    session = str(record.get('session') or '') or tool_usage_session_id()
    cwd = str(record.get('cwd') or os.getcwd())
    project = _project_of(cwd)
    context = _context_of(session, cwd)
    written = 0
    for step in steps:
        row = _row_of(record, step, session, cwd, project, context)
        if _write(target, row):
            written += 1
            _journal_note(row)                       # the unified journal's half of the dual-write
    return written


def tool_missing_backfill(journal=None, path=None) -> int:
    """Backfill old misses from the impressions journal that are not yet in the registry; idempotently.

    Search: backfill old misses from the impressions journal, idempotent miss backfill, fill the miss registry from history

    A registry repeat does not multiply: the `session` + record time + step text tie, already
    present in the registry, is skipped.

    Args:
        journal: the `recipes.jsonl` file; empty — the usual `tool_find_journal` path:
            environment or default.
        path: the registry file; empty — the `tool_missing_add` default.

    Returns:
        int: how many lines were appended.

    ⚠ The context here is the last human remark **before** the record time: the transcript
    is read from the tail and lines newer than the record are cut; sessions that ran far ahead
    with context would be missed (the remark is already another).
    """
    if os.environ.get(TOOL_MISSING_OFF_ENV) == '1':
        return 0
    target = _target(path)
    if target is None:
        return 0
    records = tool_find_journal_load(path=journal)
    seen = {_key(r) for r in tool_missing_load(path=target)}
    added = 0
    for record in records:
        steps = [s for s in (record.get('steps') or []) if isinstance(s, dict) and _is_miss(s)]
        session = str(record.get('session') or '')
        cwd = str(record.get('cwd') or '')
        stamp = _num(record.get('t'))
        project = context = fetched = None
        for step in steps:
            row_key = _key({'session': session, 't': stamp, 'step': step.get('text')})
            if row_key in seen:
                continue
            if not fetched:
                project, context, fetched = _project_of(cwd), _context_of(session, cwd, before=stamp), True
            if _write(target, _row_of(record, step, session, cwd, project, context)):
                seen.add(row_key)
                added += 1
    return added


def tool_missing_load(days=None, project=None, path=None) -> list:
    """The miss registry lines in time order; broken lines pass by.

    The unified event journal is the stream read (`find.miss` events projected into the legacy
    row shape); the legacy registry is the compat fallback merged in — it goes back further
    than the journal. A dual-written pair is deduped by `(t, session, step)` and the legacy
    copy wins the tie (its `context` is the unscrubbed frozen format). An explicit `path` names
    the legacy file as the only source; `CLACOTO_JOURNAL_READ=0` turns the journal half off.

    Search: miss registry lines in append order, read the search miss registry, load recorded misses

    Args:
        days: window in days from now; empty or 0 — the whole registry.
        project: the project name; empty — all.
        path: the registry file; empty — environment or default.

    Returns:
        list: dictionaries of records; no file — an empty list. Under pytest without an explicit
        path — an empty list: the home cache is not read by tests.
    """
    target = _target(path)
    out = _missing_legacy_load(target, days, project)
    if path or os.environ.get('CLACOTO_JOURNAL_READ') == '0':
        return _missing_without_glued(out)
    from clacoto.clacoto.clacoto_journal import (clacoto_journal_events, clacoto_journal_legacy,
                                                 clacoto_journal_merge)
    envelopes = list(clacoto_journal_events('find.miss', days=int(days or 0),
                                            project=project or ''))
    rows = [row for row in (clacoto_journal_legacy(e) for e in envelopes) if row is not None]
    return _missing_without_glued(clacoto_journal_merge(rows, out, _missing_merge_key))


def tool_missing_report(days=None, project=None) -> list:
    """The misses summary: a line per (project, step text), repeats in front.

    Search: misses summary per project and step, repeats in front, summarize the search misses

    Grouping is textual: case, spaces and trailing punctuation are normalized, synonyms of one
    intent are different lines (see the ⚠ in the module docstring).

    Args:
        days: window in days; 0 — the whole registry.
        project: the project name; empty — all.

    Returns:
        list: rows `{'count', 'project', 'step', 'query', 'sessions', 'first_t',
        'last_t', 'context', 'lexical', 'lexical_score'}` — the repeat count,
        the number of distinct sessions, the times of the first and last miss, the context and
        what the lexical search offered — from the **last** record of the group. Order:
        count descending, then the last time.
    """
    groups: dict = {}
    for row in tool_missing_load(days=days, project=project):
        stamp = _num(row.get('t')) or 0.0
        key = (str(row.get('project') or ''), _norm(row.get('step')))
        group = groups.setdefault(key, {'count': 0, 'sessions': set(), 'first_t': stamp,
                                        'last_t': stamp, 'last': row})
        group['count'] += 1
        group['sessions'].add(str(row.get('session') or ''))
        group['first_t'] = min(group['first_t'], stamp)
        group['last_t'] = max(group['last_t'], stamp)
        if stamp >= group['last_t'] and stamp > 0:
            group['last'] = row
    out = []
    for (name, _norm_step), group in groups.items():
        last = group['last']
        out.append({'count': group['count'], 'project': name,
                    'step': str(last.get('step') or ''), 'query': str(last.get('query') or ''),
                    'sessions': len(group['sessions']), 'first_t': group['first_t'],
                    'last_t': group['last_t'], 'context': str(last.get('context') or ''),
                    'lexical': last.get('lexical'), 'lexical_score': last.get('lexical_score')})
    return sorted(out, key=lambda r: (-r['count'], -r['last_t']))


def tool_missing_text(rows: list, limit=None) -> str:
    """The repetition table for printing: `Times | Project | Query | Sessions | Last time | Context`.

    Search: repetition table for printing, times project query sessions last time, render the miss table

    Args:
        rows: the `tool_missing_report` rows.
        limit: maximum lines; empty or 0 — all.

    Returns:
        str: print-ready text with the header.
    """
    lines = ['Times | Project | Query | Sessions | Last time | Context']
    for row in (rows[:limit] if limit else rows):
        lines.append(' | '.join([str(row['count']), row['project'] or '—', row['step'],
                                 str(row['sessions']), _when(row['last_t']),
                                 _trim(row['context'], TOOL_MISSING_TABLE_CONTEXT_CHARS)]))
    return '\n'.join(lines)


# ── implementation details ──

def _target(path):
    """The registry file: explicit path, else environment, else default; under pytest without a path — None."""
    if path:
        return Path(path)
    override = os.environ.get(TOOL_MISSING_FILE_ENV)
    if override:
        return Path(override)
    if 'PYTEST_CURRENT_TEST' in os.environ:
        return None                                  # tests do not write the home cache
    return TOOL_MISSING_FILE


def _missing_legacy_load(target, days, project) -> list:
    """The legacy registry's rows; broken lines pass by, `days`/`project` filters. None target — []."""
    if target is None:
        return []
    try:
        rows = target.read_text(encoding='utf-8').splitlines()
    except OSError:
        return []
    since = time.time() - days * 86400 if days else None
    out = []
    for line in rows:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if since is not None and (_num(row.get('t')) or 0.0) < since:
            continue
        if project and row.get('project') != project:
            continue
        out.append(row)
    return out


def _missing_without_glued(rows: list) -> list:
    """Drop legacy whole-query rows that glued a chain's steps into one string.

    The old `none_fit` close wrote the whole query as a step even when the search was a chain.
    The exact old shape is a row without chain id, index or agent mark whose step equals its
    query, matching the query or space-joined steps of a multi-step chain in the same session
    when that phrase is not itself one of the chain's steps. The real per-step rows (they carry
    chain id and step index), one-step chain misses and flat misses are kept. The registry itself
    is never rewritten; only the reader ignores the old rows.
    """
    if not rows:
        return rows
    if not any(_is_glued_candidate(row) for row in rows):
        return rows
    glued = _missing_chain_glued()
    if not glued:
        return rows
    return [row for row in rows
            if not (_is_glued_candidate(row)
                    and (str(row.get('session') or ''), str(row.get('step') or '')) in glued)]


def _is_glued_candidate(row: dict) -> bool:
    """The legacy glued-row shape: no chain identity and the query repeated as the step."""
    return (not row.get('chain_id') and not row.get('step_index') and not row.get('agent')
            and str(row.get('step') or '') == str(row.get('query') or ''))


def _missing_chain_glued() -> set:
    """The `(session, text)` pairs a chain glued into one phrase: its query and joined steps."""
    try:
        records = tool_find_journal_load()
    except Exception:                                  # noqa: BLE001 — a broken show journal hides no miss
        return set()
    out = set()
    for record in records:
        if not isinstance(record, dict):
            continue
        if not (record.get('chain_id') or record.get('split_by')
                or str(record.get('kind') or '') == 'chain'):
            continue
        steps = [str(step.get('text') or '') for step in (record.get('steps') or [])
                 if isinstance(step, dict)]
        steps = [text for text in steps if text]
        if len(steps) < 2:
            continue
        session = str(record.get('session') or '')
        query = str(record.get('query') or '')
        if query and query not in steps:
            out.add((session, query))
        joined = ' '.join(steps)
        if joined and joined not in steps:
            out.add((session, joined))
    return out


def _missing_merge_key(row: dict) -> tuple:
    """The miss dedupe key: the exact record time, the session, the step text (the backfill key's shape)."""
    return (row.get('t'), str(row.get('session') or ''), str(row.get('step') or ''))


def _write(target: Path, row: dict) -> bool:
    """Append a registry line: the directory is created, the file is 0600; a failure is False, without a throw."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as out:
            out.write(json.dumps(row, ensure_ascii=False) + '\n')
        return True
    except (OSError, TypeError, ValueError):
        return False


def _journal_note(row: dict) -> None:
    """The unified-journal half of the dual-write: a `find.miss` event beside the legacy line.

    Failure-soft: the legacy `missing.jsonl` line stays byte-identical. In the unified
    journal the `context` (the last human remark) gains the secret scrub it does not have
    in the legacy registry — the one API scrubs every payload string. The row's own `cwd`
    rides in the payload: the envelope's cwd is the append-time directory, and the reader
    cutover projects the row's cwd back (a record handed to `tool_missing_add` from another
    directory keeps its own).
    """
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        payload = {key: value for key, value in row.items()
                   if key not in ('t', 'session', 'project')}
        clacoto_journal_append('find.miss', payload, session=str(row.get('session') or ''),
                               project=str(row.get('project') or ''), ts=row.get('t'))
    except Exception:                                # noqa: BLE001 — the dual-write must not break the registry
        pass


def _is_miss(step: dict) -> bool:
    """Whether a step is a miss: verdict `none`, or the legacy reranker refusal field."""
    return str(step.get('verdict') or '') == 'none' or bool(step.get('reranker_none'))


def _row_of(record, step, session, cwd, project, context) -> dict:
    """The registry line from a journal record and its miss step; the scores — whatever there are."""
    row = {'t': _num(record.get('t')) or time.time(), 'session': session, 'project': project,
           'cwd': cwd, 'query': str(record.get('query') or ''), 'step': str(step.get('text') or ''),
           'lexical': step.get('lexical'), 'context': context}
    if step.get('lexical_score') is not None:
        row['lexical_score'] = step['lexical_score']
    if step.get('chain_id'):
        row['chain_id'] = str(step.get('chain_id'))
    if step.get('step_index') is not None:
        row['step_index'] = int(step.get('step_index') or 0)
    if step.get('agent'):
        row['agent'] = True
    return row


def _key(row: dict) -> str:
    """The repeat-miss key: session + record time + step text — `--backfill` judges by it."""
    return f"{row.get('session') or ''}|{round(_num(row.get('t')) or 0.0, 3)}|{row.get('step') or ''}"


def _project_of(cwd: str) -> str:
    """The project name: the project root at cwd, else the git root or the cwd basename."""
    root = ''
    if cwd:
        try:
            from clacoto_tools.config_.config_root import config_root_project  # noqa: PLC0415
            place = config_root_project(cwd)
            if place['project_root'] is not None:
                root = str(place['project_root'])
        except Exception:                            # noqa: BLE001 — git has no right to interfere
            try:
                got = subprocess.run(['git', '-C', cwd, 'rev-parse', '--show-toplevel'],
                                     capture_output=True, text=True,
                                     timeout=TOOL_MISSING_GIT_TIMEOUT)
                root = got.stdout.strip() if got.returncode == 0 else ''
            except Exception:                        # noqa: BLE001 — git has no right to interfere
                root = ''
    return os.path.basename(root.rstrip('/')) or os.path.basename(str(cwd).rstrip('/')) or ''


def _context_of(session: str, cwd: str, before=None) -> str:
    """The last human remark before the search; no transcript or a failure — empty.

    `before` — unix time: transcript lines newer than it do not count (needed for `--backfill`).
    """
    try:
        from clacoto.hook_.claude_hook.claude_hook import claude_hook_transcript_rows  # lazy: only this path reads a transcript
        path = claude_session_transcript_path(session, cwd)
        if not path:
            return ''
        return _last_human_text(claude_hook_transcript_rows(path, TOOL_MISSING_ROWS), before)
    except Exception:                                # noqa: BLE001 — the context is not worth the search
        return ''


def _last_human_text(rows, before=None) -> str:
    """The text of the last human remark in the tail: without tool outputs, in one line."""
    for row in reversed(rows or []):
        if not isinstance(row, dict) or not _row_is_human(row):
            continue
        if before is not None:
            stamp = _epoch_of(row.get('timestamp') or row.get('time'))
            if stamp is not None and stamp > before:
                continue
        text = _trim(_row_text(row), TOOL_MISSING_CONTEXT_CHARS)
        if text:
            return text
    return ''


def _row_is_human(row: dict) -> bool:
    """A human remark, not a harness insert: the forms of Claude Code and the subagent harness journal."""
    kind = str(row.get('type') or '')
    if kind == 'user/message':                       # journal form: the remark is in `data.message`
        return ((row.get('data') or {}).get('source') or {}).get('kind') == 'user'
    if kind != 'user' or row.get('isMeta'):
        return False
    for name in ('promptSource', 'turnOrigin'):
        value = str(row.get(name) or '').lower()
        if value and value not in TOOL_MISSING_HUMAN_MARKS:
            return False
    origin = row.get('origin')
    if isinstance(origin, dict) and str(origin.get('kind') or '').lower() not in TOOL_MISSING_HUMAN_MARKS:
        return False
    content = (row.get('message') or {}).get('content')
    if isinstance(content, list):                    # tool output arrives as type: user
        return not any(isinstance(part, dict) and part.get('type') == 'tool_result' for part in content)
    return bool(str(content or '').strip())


def _row_text(row: dict) -> str:
    """The remark text: as a string or in `text` parts; we do not peek into the call arguments."""
    body = row.get('message')
    if not isinstance(body, dict):
        body = (row.get('data') or {}).get('message') if isinstance(row.get('data'), dict) else {}
    content = body.get('content') if isinstance(body, dict) else body
    if isinstance(content, list):
        return ' '.join(str(part.get('text') or '') for part in content
                        if isinstance(part, dict) and part.get('type') == 'text')
    return str(content or '') if isinstance(content, str) else ''


def _trim(text, chars) -> str:
    """Prose in one line and no longer than chars: line breaks and gaps — into a space, the tail — …"""
    text = ' '.join(str(text or '').split())
    return text if len(text) <= chars else text[:chars].rstrip() + TOOL_MISSING_ELLIPSIS


def _norm(text) -> str:
    """The step text for grouping: lower case, spaces into one, trailing punctuation removed."""
    text = ' '.join(str(text or '').split()).casefold()
    return text.rstrip('.,;:!?-—«»"\'() ')


def _num(value):
    """The record time as a number; not a number — None."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _epoch_of(stamp):
    """The ISO time of a transcript line (`2026-09-25T11:49:26.264Z`) as a number; none — None."""
    text = str(stamp or '').strip()
    if not text:
        return None
    try:
        return datetime.datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def _when(stamp) -> str:
    """The record time for the table: `dd.mm hh:mm` local time."""
    try:
        return time.strftime('%d.%m %H:%M', time.localtime(float(stamp)))
    except (TypeError, ValueError):
        return '—'


def _main(argv=None) -> int:
    """CLI: `python3 -m clacoto.tool_.tool_missing [--days N] [--project X] [--limit N] [--json] [--backfill]`."""
    ap = argparse.ArgumentParser(
        prog='python3 -m clacoto.tool_.tool_missing',
        description='Search miss registry: what was searched and not found, by project and context.')
    ap.add_argument('--days', type=int, default=0, help='registry window in days; 0 — the whole registry')
    ap.add_argument('--project', default='', help='only this project')
    ap.add_argument('--limit', type=int, default=0, help='maximum table lines; 0 — all')
    ap.add_argument('--json', action='store_true', help='JSON lines instead of the table')
    ap.add_argument('--backfill', action='store_true',
                    help='append the misses from the impressions journal that are not yet in the registry')
    args = ap.parse_args(argv)

    if args.backfill:
        print(f'Journal: backfilled {tool_missing_backfill()} misses.')

    rows = tool_missing_report(days=args.days or None, project=args.project or None)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    elif not rows:
        print('No misses: either the search was confident every time, or the registry is empty — use `--backfill`.')
    else:
        print(tool_missing_text(rows, limit=args.limit or None))
    return 0


if __name__ == '__main__':
    sys.exit(_main())
