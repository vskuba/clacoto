"""
The search journal: every live search appends a line, the hook shows a session the new ones.

Search: search journal, find log, journal records, session cursor.
Documentation: tool_find_journal

The `PostToolUse` hook used to guess from the Bash stdout what the search found: parsing
someone else's text is fragile (the output format changes — the parse silently misses) and
depends on whether the output survived in the ribbon. Here the search leaves a record
itself — data, not text: the query, the kind of search (a step chain or a flat output), the
steps with their tool choice (the first lexical find, its weight, the numbered choices and
their ambiguity, the shift by the neighbour connection) and the best saved recipe. The hook reads the journal,
shows the session the new lines and moves the session cursor — the show is one-shot: a
repeated show of the same search does not happen.

    ~/.cache/claude_recipe_show/recipes.jsonl     # search records (appended, 0600)
    ~/.cache/claude_recipe_show/cursor-<session>  # the time of the last show (written by the hook)

A record never throws and never holds the search: any failure — silent. `TOOL_USAGE_OFF=1`
turns the writing off entirely (the same switch as the `tool_usage` journal). Only the text
inputs of the search write (`tool_find`, `tool_find_steps`, `ToolFindProject.main`) — library
calls, hooks and benches do not multiply the journal. Every record is also dual-written to the
unified event journal (`find.show`), and `tool_find_journal_load` is cut over to that stream:
the legacy file stays the compat fallback (the legacy copy wins a dedupe tie while dual-write
runs; `CLACOTO_JOURNAL_READ=0` reads legacy only), the hook's cursor semantics are unchanged. A step
with verdict `none` is also appended to the miss registry (`tool_missing`, `docs/tool/tool_find.md`
§7), and a shown search links its later `find.choice` outcome by `search_id`.

    from clacoto.tool_.tool_find_journal import tool_find_journal_flat
    tool_find_journal_flat('capture a page screenshot', hits, saved_recipe=top)
"""
import json
import os
import time
import uuid
from pathlib import Path

from clacoto.tool_.tool_usage import tool_usage_is_probe, tool_usage_session_id

# The show-journal directory: records and session cursors live in one place, like the `tool_usage` journal.
TOOL_FIND_JOURNAL_DIR = Path.home() / '.cache' / 'claude_recipe_show'
# The records file: an appendable JSONL, one line per search; the path changes with `TOOL_FIND_JOURNAL_FILE`.
TOOL_FIND_JOURNAL_FILE = TOOL_FIND_JOURNAL_DIR / 'recipes.jsonl'
# The writing switch — the same one as the `tool_usage` journal: one switch for both records.
TOOL_FIND_JOURNAL_OFF_ENV = 'TOOL_USAGE_OFF'
# The journal path from the environment: for tests and for whoever keeps the journal in their own place.
TOOL_FIND_JOURNAL_FILE_ENV = 'TOOL_FIND_JOURNAL_FILE'
# The kind of search: a step chain (`tool_find_steps`) or a flat output under one query — the kind
# decides how the hook draws the show line.
TOOL_FIND_JOURNAL_KIND_CHAIN = 'chain'
TOOL_FIND_JOURNAL_KIND_FLAT = 'flat'
# Digits after the comma in scores: the journal is read by eyes, extra ones are noise. The write
# time is full: the hook's cursor compares it with the show time, rounding would lose a record in the same moment.
TOOL_FIND_JOURNAL_ROUND = 3


def tool_find_journal_dir() -> Path:
    """The folder of the session files: the journal file's folder, the default `~/.cache/claude_recipe_show`.

    Search: find journal folder, session files directory, cursor and pending folder.

    The pending choice files and the session cursors live beside the journal file, so the
    folder follows the same rule as the file itself (`_target`): `TOOL_FIND_JOURNAL_FILE` from
    the environment names its folder, else the default `TOOL_FIND_JOURNAL_DIR` — read at call
    time, so a test that re-points the constant moves the folder too. A file beside the journal
    never guesses the folder a second time.
    """
    override = os.environ.get(TOOL_FIND_JOURNAL_FILE_ENV)
    if override:
        return Path(override).parent
    return Path(TOOL_FIND_JOURNAL_DIR)

def tool_find_journal_add(query: str, kind: str, steps: list, saved_recipe=None, path=None,
                          search_id=None, chain_id=None, split_by=None) -> bool:
    """Append one search record to the journal; never throws.

    The record is also dual-written to the unified event journal (`clacoto_journal_append`,
    kind `find.show`) — failure-soft, and the legacy record here stays byte-identical.

    Args:
        query: the human's query — what they asked; for a chain the query whole, for a flat
            search the same query (it is also the text of the single step).
        kind: `TOOL_FIND_JOURNAL_KIND_CHAIN` or `TOOL_FIND_JOURNAL_KIND_FLAT` — the kind of search.
        steps: the search steps — a list of dicts; the choice fields are taken from each
            (`text`, `lexical`, `lexical_score`, `confidence`, `affinity_moved`, `weak`, `verdict`,
            `cache`, `memory`, `choices`, `ambiguous`), the extra is dropped, the missing — empty. An
            empty list still writes a record: the search happened, the output did not. The record
            also carries record-level `cache`/`memory` aggregated from the steps and the flattened
            `choices` for the agent.
        saved_recipe: the best saved recipe — a dict with `title` (and `similarity`) or empty.
        path: the journal file; empty — `TOOL_FIND_JOURNAL_FILE` from the environment or the default.
        search_id: the id that links a shown search to its later `find.choice` outcome.
        chain_id: the id of the multi-step call; empty — `search_id` for a chain.
        split_by: how the chain got its steps — `agent` (the agent pre-split), `connector`
            (the old one-query cut) or `single`; empty — inferred from the kind.

    Returns:
        bool: True — written; False — turned off (`TOOL_USAGE_OFF=1`, or pytest runs without
        an explicit path and without a path in the environment), a probe from a non-agent context
        (`CLACOTO_USAGE_PROBE=1` and no session id) or the writing failed.

    ⚠ A probe (`CLACOTO_USAGE_PROBE=1`) with a session id — the agent's own explicit probe in its
    session — is still written and shown: the show is per-session and reaches only that agent. A
    probe with no session (a deploy smoke check) is written for no session and shown to no one.

    ⚠ The search never calls an external reranker: the hook lists the numbered choices and the
    agent chooses in its turn; a `find.choice` event later links the pick by `search_id`. The
    name fields are `None`, not an empty string: the record has no choice — that is null, not a
    name without letters.

    Search: append a search show record, journal a find for the session, skip a session-less probe.
    """
    if os.environ.get(TOOL_FIND_JOURNAL_OFF_ENV) == '1':
        return False
    target = _target(path)
    if target is None:
        return False  # under pytest without an explicit path the home journal is not written
    session = tool_usage_session_id()
    if tool_usage_is_probe() and not session:
        # A probe from a non-agent context (a deploy smoke check): not a person's search, so it is
        # written for no session and shown to no one. An agent's own probe in its session keeps a
        # session id and still shows — the show is per-session, it reaches only that agent.
        return False
    sid = str(search_id or uuid.uuid4().hex[:16])
    cid = str(chain_id or (sid if kind == TOOL_FIND_JOURNAL_KIND_CHAIN else ''))
    rows = [_step_of(step, chain_id=cid) for step in (steps or [])]
    record = {'t': time.time(), 'session': session,
              'cwd': os.getcwd(), 'kind': kind, 'query': str(query or ''),
              'search_id': sid}
    if kind == TOOL_FIND_JOURNAL_KIND_CHAIN or chain_id or split_by:
        record.update({'chain_id': cid,
                       'split_by': str(split_by or 'connector'),
                       'pre_split': str(split_by or '') == 'agent'})
    record.update({'steps': rows, 'saved_recipe': _saved_of(saved_recipe),
                   # search memory M3, record-level: the cache hit only when every step hit; the
                   # memory is the strongest any step read (trusted > draft > none) — the stats KPIs
                   # read these
                   'cache': _record_cache(rows), 'memory': _record_memory(rows)})
    record.update(_record_choices(rows))
    try:
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_layer_version
        layer_version = clacoto_hook_widgets_layer_version()
        if layer_version:
            record['layer_version'] = layer_version
    except Exception:                                          # noqa: BLE001 — the stamp is optional
        pass
    if not _write(target, record):
        return False
    _journal_note(record)                            # the unified journal's half of the dual-write
    if any(step.get('verdict') == 'none' for step in record['steps']):
        _missing_note(record)                        # the miss also lives in the miss registry
    return True


def tool_find_journal_chain(query: str, result: dict, path=None, search_id=None) -> bool:
    """Record a search chain: the `tool_find_steps` steps, their choices and the recipe.

    Search: record a search chain with steps and choices, journal a multi step search, log the find step chain

    Args:
        query: the query whole — the title of the human's show.
        result: what `tool_find_steps()` returned after printing `tool_find_steps_text()`: a step —
            `{'text', 'found', 'moved'}`, and `result['saved_recipe']` — the top recipe find (or empty).
        path: the journal file; empty — the default.
        search_id: the id that links the shown search to its later choice outcome.

    Returns:
        bool: True — written (see `tool_find_journal_add`).
    """
    result = result if isinstance(result, dict) else {}
    return tool_find_journal_add(query, TOOL_FIND_JOURNAL_KIND_CHAIN,
                                 [_chain_step(step) for step in result.get('steps') or []],
                                 saved_recipe=result.get('saved_recipe'), path=path,
                                 search_id=search_id, chain_id=result.get('chain_id'),
                                 split_by=result.get('split_by'))


def tool_find_journal_flat(query: str, hits, saved_recipe=None, weak=None, path=None,
                           cache='miss', memory='none', search_id=None) -> bool:
    """Record a flat search: one output under the query, without a step chain.

    Search: record a flat search one output under query, journal a single search, log a flat find

    Args:
        query: the human's query — it is also the text of the record's single step.
        hits: the flat-output findings of `tool_find` (the first — the chosen one); empty — there was no output.
        saved_recipe: the best saved recipe — a dict with `title` (and `similarity`) or empty.
        weak: the output is weak (`tool_find_weak`) — the hook shows the miss instead of a check.
        path: the journal file; empty — the default.
        cache: the result-cache status of the search — 'hit' or 'miss' (search memory M3).
        memory: the memory the search read — 'trusted', 'similar', 'draft' or 'none' (search memory M3, M4).
        search_id: the id that links the shown search to its later choice outcome.

    Returns:
        bool: True — written (see `tool_find_journal_add`).
    """
    return tool_find_journal_add(query, TOOL_FIND_JOURNAL_KIND_FLAT,
                                 [_flat_step(query, hits, weak, cache, memory)],
                                 saved_recipe=saved_recipe, path=path, search_id=search_id)


def tool_find_journal_load(path=None, session: str = '', since: float = 0.0) -> list:
    """The journal records in time order; broken lines pass by, `session` and `since` — filters.

    The unified event journal is the stream read (`find.show` events projected into the legacy
    record shape, float `t` kept whole — the cursor compares floats); the legacy file is the
    compat fallback merged in, a dual-written pair deduped by `(kind, t, session, query)` with
    the legacy copy winning the tie. An explicit `path` names the legacy file as the only
    source; `CLACOTO_JOURNAL_READ=0` turns the journal half off entirely.

    Search: journal records in append order, read the find journal with filters, load search history

    Args:
        path: the journal file; empty — `TOOL_FIND_JOURNAL_FILE` from the environment or the default.
        session: the session id; empty — the records of all sessions.
        since: the time of the last shown record; records not older than it (inclusive) — pass by.

    Returns:
        list: the records as dicts; no file or the file does not read — an empty list. The journal
        is someone else's file: a line can be garbage, the garbage is skipped, not thrown at. Under
        pytest without an explicit path — an empty list: the home journal is not read and not written in tests.
    """
    target = _target(path)
    records = _find_journal_legacy_load(target, session, since)
    if path or os.environ.get('CLACOTO_JOURNAL_READ') == '0':
        return records
    from clacoto.clacoto.clacoto_journal import (clacoto_journal_events, clacoto_journal_legacy,
                                                 clacoto_journal_merge)
    envelopes = list(clacoto_journal_events('find.show', session=session, since=since))
    rows = []
    for envelope in envelopes:
        try:
            if float(envelope.get('t') or 0.0) <= since:
                continue
        except (TypeError, ValueError):
            continue
        record = clacoto_journal_legacy(envelope)
        if record is not None:
            rows.append(record)
    return clacoto_journal_merge(rows, records, _find_journal_merge_key)


# ── implementation details ──

def _target(path):
    """The journal file: an explicit path, else `TOOL_FIND_JOURNAL_FILE` from the environment, else the default.

    None — under pytest without an explicit path and without a path in the environment: the tests
    do not write into the home `~/.cache` (the same rule as `tool_usage_log`).
    """
    if path:
        return Path(path)
    override = os.environ.get(TOOL_FIND_JOURNAL_FILE_ENV)
    if override:
        return Path(override)
    if 'PYTEST_CURRENT_TEST' in os.environ:
        return None
    return TOOL_FIND_JOURNAL_FILE


def _find_journal_legacy_load(target, session: str, since: float) -> list:
    """The legacy recipes file's records; broken lines pass by, `session`/`since` filters. None target — []."""
    if target is None:
        return []
    try:
        rows = target.read_text(encoding='utf-8').splitlines()
    except OSError:
        return []

    records = []

    for row in rows:
        try:
            record = json.loads(row)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if session and record.get('session') != session:
            continue
        try:
            if float(record.get('t') or 0.0) <= since:
                continue
        except (TypeError, ValueError):
            continue
        records.append(record)

    return records


def _find_journal_merge_key(record: dict) -> tuple:
    """The show-record dedupe key: the search kind, the exact float time, the session, the query."""
    return (record.get('kind'), record.get('t'), str(record.get('session') or ''),
            str(record.get('query') or ''))


def _write(target: Path, record: dict) -> bool:
    """Append a record line to the journal: the directory is created, the file — 0600; a failure — False, without a throw."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as out:
            out.write(json.dumps(record, ensure_ascii=False) + '\n')
        return True
    except (OSError, TypeError, ValueError):
        return False


def _missing_note(record: dict) -> None:
    """The misses of the record into the `tool_missing` registry: a journal guest, any of its failures — silence.

    The registry decides itself where to write and whether to read the transcript; here only the fact of the miss.
    `tool_missing_add` does not throw, but this safeguard is in place too: the journal does not
    lose its record because of someone else's brokenness.
    """
    try:
        from clacoto.tool_.tool_missing import tool_missing_add        # late: without a miss the import is not needed
        tool_missing_add(record)
    except Exception:                                          # noqa: BLE001 — the search has no right to stall
        pass


def _journal_note(record: dict) -> None:
    """The unified-journal half of the dual-write: a `find.show` event beside the legacy record.

    Failure-soft: the legacy `recipes.jsonl` line stays byte-identical and the hook's show
    keeps working whatever the unified journal does. The record's float `t` rides along
    unchanged (the cursor compares floats — rounding would lose a record in the same moment).
    """
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        payload = {key: record[key] for key in ('kind', 'query', 'steps', 'saved_recipe',
                                                'cache', 'memory', 'search_id', 'chain_id',
                                                'split_by', 'pre_split', 'choices',
                                                'ambiguous', 'verdict', 'layer_version') if key in record}
        clacoto_journal_append('find.show', payload, session=str(record.get('session') or ''),
                               ts=record.get('t'))
    except Exception:                                          # noqa: BLE001 — the dual-write must not break the show
        pass


def _step_of(step, chain_id: str = '') -> dict:
    """One step of the record: the choice fields; the extra — pass by, a missing field — empty."""
    step = step if isinstance(step, dict) else {}
    confidence = _score_of(step.get('confidence'))
    verdict = str(step.get('verdict') or '')
    if step.get('agent'):
        verdict = 'agent'
    elif verdict not in ('confident', 'weak', 'none', 'agent'):
        fallback = ('none' if step.get('reranker_none')
                    else 'weak' if step.get('weak') else 'confident')
        if confidence is None:
            verdict = fallback
        else:
            try:
                from clacoto.tool_.tool_find_score import tool_find_score_floor_verdict
                verdict = tool_find_score_floor_verdict(confidence, fallback)
            except Exception:                               # noqa: BLE001 — a record without a verdict must still be written
                verdict = 'weak' if step.get('weak') else 'confident'
    row = {'text': str(step.get('text') or ''), 'lexical': _tool_name(step.get('lexical')),
           'lexical_score': _score_of(step.get('lexical_score')),
           'confidence': confidence,
           'affinity_moved': bool(step.get('affinity_moved')),
           'weak': verdict != 'confident' and verdict != 'agent',
           # the verdict of the top hit — `tool_find_score_confidence` over the step's findings; a step
           # built without one is clamped to the same confidence percent floors, and a step without
           # a confidence keeps the honest half of it from the `weak` flag
           'verdict': verdict,
           # search memory M3, M4: the result-cache status of the step ('hit' | 'miss') and the
           # memory it read ('trusted' | 'similar' | 'draft' | 'none'); an old caller without
           # them reads miss / none
           'cache': str(step.get('cache') or 'miss'), 'memory': str(step.get('memory') or 'none'),
           'choices': _choices_of(step.get('choices')), 'ambiguous': bool(step.get('ambiguous'))}
    shown = _choices_of(step.get('shown'))
    if shown:
        row['shown'] = shown
    if ('index' in step or 'step_index' in step or 'chain_id' in step or 'agent' in step):
        row['chain_id'] = str(step.get('chain_id') or chain_id or '')
        row['step_index'] = int(step.get('step_index') or step.get('index') or 0)
        row['agent'] = bool(step.get('agent'))
    return row


def _chain_step(step) -> dict:
    """A chain step in the record: the text, the first lexical find with its weight, the choices, the shift by connection."""
    step = step if isinstance(step, dict) else {}
    found = [hit for hit in (step.get('found') or []) if isinstance(hit, dict)]
    top = found[0] if found else {}
    verdict, confidence = _verdict_confidence(found, str(step.get('text') or ''))
    if step.get('agent'):
        verdict, confidence = 'agent', None
    plan = _plan_of(str(step.get('text') or ''), found, verdict) if verdict != 'agent' else {
        'choices': [], 'shown': [], 'ambiguous': False, 'verdict': 'agent'}
    row = {'text': str(step.get('text') or ''), 'lexical': _tool_name(top.get('name')),
           'lexical_score': _score_of(top.get('weight')),
           'confidence': confidence,
           'affinity_moved': bool(step.get('moved')),
           'weak': verdict != 'confident' and verdict != 'agent', 'verdict': verdict,
           'cache': str(step.get('cache') or 'miss'), 'memory': str(step.get('memory') or 'none'),
           'choices': plan['choices'], 'shown': plan.get('shown') or [],
           'ambiguous': plan['ambiguous']}
    if ('index' in step or 'step_index' in step or 'chain_id' in step or 'agent' in step):
        row['chain_id'] = str(step.get('chain_id') or '')
        row['step_index'] = int(step.get('step_index') or step.get('index') or 0)
        row['agent'] = bool(step.get('agent'))
        row['where'] = str(top.get('where') or '')
    return row


def _flat_step(query: str, hits, weak=None, cache='miss', memory='none') -> dict:
    """A flat-search step in the record: the step is one — the query and its output (the top findings with weight and the choices)."""
    hits = [hit for hit in (hits or []) if isinstance(hit, dict)]
    top = hits[0] if hits else {}
    verdict, confidence = _verdict_confidence(hits, str(query or ''))
    plan = _plan_of(str(query or ''), hits, verdict)
    return {'text': str(query or ''), 'lexical': _tool_name(top.get('name')),
            'lexical_score': _score_of(top.get('weight')),
            'confidence': confidence,
            'affinity_moved': False,
            'weak': verdict != 'confident', 'verdict': verdict,
            'cache': str(cache or 'miss'), 'memory': str(memory or 'none'),
            'choices': plan['choices'], 'shown': plan.get('shown') or [],
            'ambiguous': plan['ambiguous']}


def _plan_of(query: str, hits, verdict: str) -> dict:
    """The numbered choices of a weak or ambiguous step; empty when the step is confident."""
    try:
        from clacoto.tool_.tool_find_choices import tool_find_choices_limits, tool_find_choices_plan
        margin, count = tool_find_choices_limits()
        return tool_find_choices_plan(query, hits, verdict=verdict, k=count, margin=margin)
    except Exception:                                       # noqa: BLE001 — a record without choices must still be written
        return {'choices': [], 'shown': [], 'ambiguous': False, 'verdict': verdict}


def _choices_of(value) -> list:
    """The record's choices, sanitized: a name, a description, a run line and numeric evidence.

    The numeric fields (`weight`, `confidence`, `perfect_weight`) are kept when the finding
    counted them: the human hint prints each candidate's own confidence percent and leaves a
    row without a weight without a bar and a percent. The agent's numbered lines never read
    these fields, so the additionalContext text stays byte-identical.
    """
    out = []
    for choice in value if isinstance(value, (list, tuple)) else ():
        if not isinstance(choice, dict):
            continue
        item = {'name': str(choice.get('name') or ''),
                'label': str(choice.get('label') or choice.get('name') or ''),
                'tool': str(choice.get('tool') or choice.get('name') or ''),
                'where': str(choice.get('where') or ''),
                'summary': str(choice.get('summary') or ''),
                'run': str(choice.get('run') or '')}
        if choice.get('origin'):
            item['origin'] = str(choice['origin'])
        for field in ('weight', 'confidence', 'perfect_weight'):
            try:
                item[field] = round(float(choice.get(field)), 3)
            except (TypeError, ValueError):
                continue
        out.append(item)
    return out


def _record_choices(steps: list) -> dict:
    """The record-level choices, ambiguity and verdict: the first step's verdict, all choices."""
    choices, seen = [], set()
    for step in steps or []:
        for choice in step.get('choices') or []:
            key = str(choice.get('tool') or choice.get('name') or '')
            if not key or key in seen:
                continue
            seen.add(key)
            choices.append(choice)
    first = next((step for step in (steps or []) if step.get('verdict') != 'agent'),
                 (steps or [{}])[0])
    return {'choices': choices,
            'ambiguous': any(bool(step.get('ambiguous')) for step in (steps or [])),
            'verdict': str(first.get('verdict') or 'none')}


def _verdict_confidence(hits, query: str = '') -> tuple:
    """The top hit's verdict and numeric confidence percent from the one scorer.

    The journal exports the same `confidence` field the hook, the console and the statistics
    read: `verdict` is the level (`confident` / `weak` / `none`), `confidence` the clamped
    0-100 percent, or None when the finding carries no honest number. `tool_find_score_confidence`
    is called with the step's query so the one-word lead rule and the configured floors speak.
    """
    try:
        from clacoto.tool_.tool_find_score import tool_find_score_confidence, tool_find_score_query_groups   # late: the scoring leaf, import-free — no circle
        verdict, confidence = tool_find_score_confidence(
            [hit for hit in (hits or []) if isinstance(hit, dict)],
            words=len(tool_find_score_query_groups(query)))
        return verdict, confidence
    except Exception:                                       # noqa: BLE001 — a record without a verdict must still be written
        return 'weak', None


def _verdict_of(hits, query: str = '') -> str:
    """The verdict of the top hit — `confident` / `weak` / `none` — from the one scorer's numbers."""
    return _verdict_confidence(hits, query)[0]


def _record_cache(steps: list) -> str:
    """The record's cache status: 'hit' only when every step hit the result cache, else 'miss'.

    Search: record cache status, chain cache hit only when all steps hit, find show cache flag.
    """
    return 'hit' if steps and all(step.get('cache') == 'hit' for step in steps) else 'miss'


def _record_memory(steps: list) -> str:
    """The record's memory: the strongest any step read — 'trusted' > 'similar' > 'draft' > 'none'.

    Search: record memory status, strongest memory across steps, find show memory flag,
    similar memory stronger than draft.

    A trusted record (exact intent, L1) is the strongest voice; then a similar one (a wording
    variant that reached a trusted record through the corpus, search memory M4); then an
    unconfirmed draft; nothing — 'none'. `similar` outranks `draft` because it is a real learned
    record, only reached by different words, while a draft is unproven.
    """
    seen = {step.get('memory') for step in steps}
    for status in ('trusted', 'similar', 'draft', 'none'):
        if status in seen:
            return status
    return 'none'


def _saved_of(saved) -> dict:
    """The best saved recipe in the record: the title and the similarity; no recipe — None."""
    if not isinstance(saved, dict):
        return None
    title = str(saved.get('title') or saved.get('id') or '').strip()
    if not title:
        return None
    return {'title': title, 'similarity': _score_of(saved.get('similarity'))}


def _tool_name(value) -> str:
    """The tool name from the `path:name` address or from a single name; no choice — None."""
    name = str(value or '').rsplit(':', 1)[-1].strip()
    return name or None


def _score_of(value):
    """A score (of the recipe similarity or a step weight) as a number with rounding; no score — None."""
    try:
        return round(float(value), TOOL_FIND_JOURNAL_ROUND)
    except (TypeError, ValueError):
        return None