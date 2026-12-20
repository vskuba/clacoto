"""The outcome record: one learned answer to a search intent — its shape, render and lint.

Search: outcome record shape, render the outcome block, lint an outcome record,
intent id from a normalized query, values to placeholders, outcome fields from a note,
outcome from a subagent retro block.

A learned outcome and a recipe are ONE format (the OUTCOME pattern, `docs/outcome_pattern.md`):
`Outcome / Kind / Do / Look / Avoid / Guard`. This module is the record's FACE — the name every
consumer imports (`outcome.outcome_lint`, `outcome.outcome_from_retro`). The record itself, its
lint, the per-project store and the draft builder live one floor below in `outcome_base.py`, so
the draft lifecycle and the recipe store take them from the leaf instead of from here: the record
hub used to import the very modules that import it back, and that circle is what this split
breaks. Everything below is re-bound under the historical names, so no importer changed.

Privacy (design P6): values become `<snake_case>` placeholders before anything is stored — the
layer masker (`data_.data_mask`) runs first, then value patterns (uuid, url, email, ip, date,
long hex, numbers, tokens). The record is English; queries may be Russian (a Cyrillic query is
phrased through the word kernel's `tool_find_translate_ru`). Nothing here executes a Do step.
"""
from clacoto.tool_.outcome.outcome_base import (
    OUTCOME_CYRILLIC, OUTCOME_DO_MAX, OUTCOME_DO_MODULE, OUTCOME_KINDS, OUTCOME_LINE_MAX,
    OUTCOME_LOOK_MAX, OUTCOME_MODULE_TOKEN, OUTCOME_NOTE_FIELDS, OUTCOME_PLACEHOLDER,
    OUTCOME_PHRASE_MAX, OUTCOME_QUERIES_MAX, OUTCOME_TOOL_KINDS, OUTCOME_VALUE_PATTERNS,
    OutcomeRecord, outcome_base_avoid_tool as outcome_avoid_tool,
    outcome_base_draft_explicit as outcome_draft_explicit,
    outcome_base_store_dirs as outcome_store_dirs,
    outcome_base_avoid_tool_keys as outcome_avoid_tool_keys,
    outcome_base_intent_id as outcome_intent_id, outcome_base_lint as outcome_lint,
    outcome_base_note_fields as outcome_note_fields,
    outcome_base_phrase as outcome_phrase,
    outcome_base_placeholders as outcome_placeholders,
    outcome_base_query_norm as outcome_query_norm, outcome_base_render as outcome_render,
    outcome_base_stale_tools as outcome_stale_tools,
    outcome_base_stale_tools_all as outcome_stale_tools_all)


def outcome_from_retro(project, retro_dict: dict, session: str = '') -> list:
    """Record explicit drafts from a subagent retro block — the solver's own outcome statements.

    Search: outcome from a retro block, record a subagent retro, searched_not_found hand_written.

    A dsh answer carries a ```retro {searched_not_found, hand_written, ...}``` block (design §7.3):
    `searched_not_found` entries ({query, what_i_did_instead}) become own-code drafts (answer-only
    when nothing was done instead), `hand_written` entries ({what, where}) become own-code drafts
    with the helper's place as a Look reference. These are explicit drafts (source `retro`), but the
    two lists carry DIFFERENT law (lead 21.12.2026, after a card's retro committed three stray
    "records" that stated nothing but a failed search): a `hand_written` statement names an answer
    and is trusted at its first finalization (the lint gates the write, a restatement, `--note`,
    drift or the dashboard forget heal it); a `searched_not_found` entry is recorded with the
    `signal` mark — the statement is "nothing answered this", decisions create material, NEVER a
    trusted committed record: it stays a machine-local draft however often it repeats. An inference
    earns trust by repetition only; the empty claim (`answer-only`/`own-code` with no Do/Look) is
    uncommittable by any automatic bar. Wiring the retro reader into dsh is a later card; this is
    the function it will call.

    Args:
        project: the project root (a path); a worktree resolves to the main checkout.
        retro_dict: the parsed retro JSON object.
        session: the card the statements belong to (its id rides onto every draft as the owning
            session): a card-born draft stays with the card and never blocks the orchestrator's
            Stop gate (item 3). Empty — the drafts land session-less, as before.

    Returns:
        list[str]: the intent ids recorded; empty when there is no `.clacoto/` project or no entries.
    """
    dirs = outcome_store_dirs(project)
    if dirs is None or not isinstance(retro_dict, dict):
        return []
    root = dirs[0]
    out = []
    for item in retro_dict.get('searched_not_found') or []:
        if not isinstance(item, dict) or not str(item.get('query') or '').strip():
            continue
        query = str(item['query']).strip()
        instead = str(item.get('what_i_did_instead') or '').strip()
        record = OutcomeRecord(outcome=outcome_phrase(query),
                               kind='own-code' if instead else 'answer-only',
                               do=[instead] if instead else [], queries=[query])
        # a not-found is a signal for the decisions, never an answer (lead 21.12.2026)
        out.append(outcome_draft_explicit(root, query, record.to_dict(), source='retro',
                                         session=session, signal=True))
    for item in retro_dict.get('hand_written') or []:
        if not isinstance(item, dict) or not str(item.get('what') or '').strip():
            continue
        what = str(item['what']).strip()
        where = str(item.get('where') or '').strip()
        look = [where] if where and ('/' in where or '.' in where) else []
        record = OutcomeRecord(outcome=outcome_phrase(what), kind='own-code',
                               do=[what], look=look, queries=[what])
        out.append(outcome_draft_explicit(root, what, record.to_dict(),
                                         source='retro', session=session))
    return out
