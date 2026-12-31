"""
The usage journal's readers: the leaf that reads and normalizes events, without the writers.

Search: usage journal readers leaf, load journal events normalize keys, is a journal event live.
Documentation: tool_usage

`tool_usage` is the journal's front — it writes events and reports on them. These primitives
are what any reader needs — `tool_usage_journal_load` (the merged stream), the key normalization
(`tool_usage_journal_name_key`, `tool_usage_journal_short_map`), and the live filter
(`tool_usage_journal_event_live`) — and they depend on nothing but the core journal
(`clacoto.clacoto.clacoto_journal`). They live here so the core's own readers (the graduation
report `code_graduation`) can take them without pulling the reporting hub: the hub imports
nothing from `code_`, the core reads the journal through this leaf, and no ring closes between
them. The hub re-imports every name under the frozen `tool_usage_*` aliases, so
`tool_usage.<name>` stays the one address everyone already uses. The journal file itself is
named by the one rule `tool_usage_journal_path` — an explicit path, then `TOOL_USAGE_FILE`,
then the default — so no reader or writer derives it a second time.
"""
import json
import os
import time
from pathlib import Path

from clacoto.clacoto.clacoto_journal import (TOOL_USAGE_DSH_SESSION_PREFIX,
                                             clacoto_journal_legacy,
                                             clacoto_journal_line_is_out,
                                             clacoto_journal_load,
                                             clacoto_journal_merge,
                                             clacoto_journal_synthetic_origin,
                                             clacoto_journal_window_text)

# The default journal path — part of the frozen plugin-facing surface (docs/reference/api_names.md):
# an extension reads the journal through `tool_usage_session_counts`, the format is documented there.
TOOL_USAGE_FILE = Path.home() / '.cache' / 'tool_usage' / 'usage.jsonl'

# The layer prefix the Bash hook writes for layer modules (`clacoto_tools.mysql_.mysql_remote`); the
# dispatcher writes the bare module (`mysql_.mysql_remote`). One journal key per tool: both forms
# count as the same tool.
TOOL_USAGE_LAYER_PREFIX = 'clacoto.'
TOOL_USAGE_TOOLS_PREFIX = 'clacoto_tools.'     # the same tool runs as `web_.web_shot` and with its package


def tool_usage_journal_path(path: str = '') -> Path:
    """The legacy usage journal file: an explicit path, the `TOOL_USAGE_FILE` environment, then the default.

    Search: usage journal path, resolve the journal file, TOOL_USAGE_FILE default.

    The one rule every reader and writer uses — the argument wins, then the environment,
    then `~/.cache/tool_usage/usage.jsonl` (`TOOL_USAGE_FILE`). A caller that names a path
    takes it as-is; the environment and the default are read at call time.
    """
    return Path(path or os.environ.get('TOOL_USAGE_FILE') or TOOL_USAGE_FILE)

def tool_usage_journal_event_actor(event: dict) -> str:
    """Who did the work a journal event records: `'agent'`, `'subagent'`, or `''` for neither.

    Search: who did this journal event, agent or subagent, actor of a usage event, card event.

    A card's work is a subagent's: a `continuous-…` board session id, or a record marked
    `origin: dsh-subagent` / `dsh-session` at the source. Everything else synthetic — a probe
    (even inside a card session: the probe's own kind, not the session's), a bench, a smoke
    check — is neither. The agent's own work includes a Claude session (a bare uuid, not a
    `continuous-…` id) working inside a `.claude/worktrees/dsh-*` copy: that is the agent's
    own checkout, marked `origin: dsh-worktree` at the source. Old records written before the
    marking are judged by the same rules where the record alone decides
    (`clacoto_journal_synthetic_origin`). Absence of a session alone is NOT taken as
    synthetic: the live journal shows real project intents recorded without a session id, so
    a blanket no-session rule would drop real decisions. `tool_usage_event_live` is the
    `'agent'` half of this one rule.
    """
    origin = str(event.get('origin') or '')
    session = str(event.get('session') or '')
    if origin == 'probe':
        return ''
    if session.startswith(TOOL_USAGE_DSH_SESSION_PREFIX) or origin in ('dsh-subagent', 'dsh-session'):
        return 'subagent'
    if origin == 'dsh-worktree':
        return 'agent'
    if event.get('synthetic'):
        return ''
    judged = clacoto_journal_synthetic_origin(session, str(event.get('cwd') or ''))
    if judged == 'dsh-worktree':
        return 'agent'
    return '' if judged else 'agent'


def tool_usage_journal_event_live(event: dict) -> bool:
    """Whether a journal event is live work (counts toward decisions and the weak-query stats).

    The agent's own work only — `tool_usage_journal_event_actor(event) == 'agent'`: a card's work is
    a subagent's, and a probe, a bench, a smoke check is neither. The agent's own session
    inside a `.claude/worktrees/dsh-*` copy counts as live; a `continuous-…` card session
    does not. Absence of a session alone is NOT taken as synthetic: the live journal shows
    real project intents recorded without a session id (8 of 12 session-less weak clusters of
    a consumer project are genuine intents), so a blanket no-session rule would drop real
    decisions. The probe-like session-less events are removed instead by the topic check and
    the junk filter in `tool_usage_decisions` (they carry no project affinity / no content word).

    Search: is a journal event live, does a search count toward decisions, exclude synthetic events.
    """
    return tool_usage_journal_event_actor(event) == 'agent'


def tool_usage_journal_short_map(inventory) -> dict:
    """`stem -> full module name` from an inventory of `{'module': 'pkg.stem'}` records.

    Search: stem to full module name map, expand short module names, the short name inventory map

    The journal carries short keys too (`db_query` for `db_.db_query`); the map resolves a short
    key to the same tool the full forms count. First record wins when two packages share a stem
    (the inventory is ordered: `.clacoto/` overrides the inherited layer).
    """
    short: dict = {}
    for tool in inventory or []:
        module = str((tool or {}).get('module') or '')
        stem = module.rsplit('.', 1)[-1] if '.' in module else module
        if stem:
            short.setdefault(stem, module)
    return short


def tool_usage_journal_name_key(name, short_map: dict | None = None) -> str:
    """One journal key per tool: strip the package (`clacoto.`, `clacoto_tools.`) and expand a short key.

    Search: one journal key per tool, strip layer prefix and expand short key, normalize a tool key

    `clacoto_tools.mysql_.mysql_remote` → `mysql_.mysql_remote`; `db_query` → `db_.db_query` through
    the inventory map. A hook keeps the name of its own folder wherever that folder stands:
    `clacoto.hook_.claude_hook.x` → `claude_hook.x`. A name without a dot and without a map entry stays as it is — there is
    nothing better to resolve it to.
    """
    name = str(name or '').strip()
    for prefix in (TOOL_USAGE_TOOLS_PREFIX, TOOL_USAGE_LAYER_PREFIX):
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    folder = f'.{name}'.partition('.hook_.')[2]
    if '.' in folder:
        name = folder                                  # `<package>.hook_.claude_hook.x` → `claude_hook.x`
    if short_map and '.' not in name:
        return short_map.get(name, name)
    return name


def tool_usage_journal_load(path: str = '', days: int = 0, project: str = '') -> list:
    """Journal events in order; broken lines are skipped, `days`/`project` are filters.

    The unified event journal is the stream read (`tool.*` events projected into the legacy
    record shape); the legacy file is the compat fallback merged in — it goes back further
    than the journal, and a writer without the dual-write still lands there. A dual-written
    pair is deduped by `(kind, t, name/session)` and the legacy copy wins the tie (the frozen
    byte-format). An explicit `path` names the legacy file as the only source;
    `CLACOTO_JOURNAL_READ=0` turns the journal half off entirely.

    Search: journal events in order with filters, read the usage journal by days and project, load tool usage events
    """
    target = tool_usage_journal_path(path)
    events = _usage_legacy_load(target, days, project)
    if path or os.environ.get('CLACOTO_JOURNAL_READ') == '0':
        return events
    envelopes = clacoto_journal_load(days=days, project=project, prefix='tool.')
    rows = [row for row in (clacoto_journal_legacy(e) for e in envelopes) if row is not None]
    return clacoto_journal_merge(rows, events, _usage_merge_key, slack=1)


def _usage_legacy_load(target: Path, days: int, project: str) -> list:
    """The legacy usage file's events in order; broken lines skipped, `days`/`project` filters.

    The stamp prefilter (`clacoto_journal_line_is_out`) passes lines that are older than the
    window by, and `clacoto_journal_window_text` starts the read near the window's edge — the
    file is append-only and grows every dual-write, so without them every hot-path read would
    open and parse the whole history again.
    """
    if not target.is_file():
        return []
    since = time.time() - days * 86400 if days else 0
    events = []
    for line in clacoto_journal_window_text(str(target), since).splitlines():
        if clacoto_journal_line_is_out(line, since):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if (isinstance(event, dict) and event.get('t', 0) >= since
                and (not project or event.get('project') == project)):
            events.append(event)
    return sorted(events, key=lambda e: e.get('t', 0))


def _usage_merge_key(event: dict) -> tuple:
    """The usage dedupe key: kind, whole second, the tool/query/recipe name, the session."""
    return (event.get('kind'), int(event.get('t') or 0),
            str(event.get('name') or event.get('query') or event.get('recipe') or ''),
            str(event.get('session') or ''))
