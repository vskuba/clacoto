"""The outcome record: one learned answer to a search intent — its shape, render and lint.

Search: outcome record shape, render the outcome block, lint an outcome record,
intent id from a normalized query, values to placeholders, outcome fields from a note,
outcome from a subagent retro block.
Documentation: tool_outcome

A learned outcome and a recipe are ONE format (the OUTCOME pattern, `docs/rule/pattern_outcome.md`):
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
    outcome_base_confirm as outcome_confirm,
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
    """Record SIGNAL drafts from a subagent retro block — decisions material, never answers alone.

    Search: outcome from a retro block, record a subagent retro, searched_not_found hand_written.

    A dsh answer carries a ```retro {searched_not_found, hand_written, ...}``` block (design §7.3):
    `searched_not_found` entries ({query, what_i_did_instead}) become own-code drafts (answer-only
    when nothing was done instead), `hand_written` entries ({what, where}) become own-code drafts
    with the helper's place as a Look reference. The two lists carry ONE law (lead 21.12.2026,
    after a card's retro committed stray "records" — first three that stated nothing but a failed
    search, then a `hand_written` entry whose query was a code identifier): a RETRO-sourced entry
    is SIGNAL material for the decisions, recorded with the `signal` mark — its repeats count for
    the create feed, and no retro entry promotes to a trusted committed record by itself UNLESS
    the line already names the solving tool (then `outcome_confirm` records the real tool run as a
    confirmed kind-tool record through the normal settle path). Otherwise what commits an intent
    is a real search plus a `--note` confirmation, the solver's own statement in the MAIN session
    (`source: stated`), a later confirmed tool run, or two identical repeats from real searches;
    on top of that, a query that is not a natural-language need (identifier- or path-shaped) is
    refused at the automatic bars. Wiring the retro reader into dsh is a later card; this is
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
    catalog_cache: dict = {}
    for item in retro_dict.get('searched_not_found') or []:
        if not isinstance(item, dict) or not str(item.get('query') or '').strip():
            continue
        query = str(item['query']).strip()
        instead = str(item.get('what_i_did_instead') or '').strip()
        tool = _retro_tool_name(item, instead, catalog_cache)
        if tool:
            # the retro already names the tool that solved it: a real tool run confirms the
            # intent through the producer seam (the draft becomes trusted kind tool)
            confirmed = outcome_confirm(query, tool, root=root, query=query, session=session)
            if confirmed:
                out.append(confirmed)
                continue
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
        # a hand-written helper is a retro entry too: decisions signal, never a committed record
        # by itself (lead's law 21.12.2026 — the stray bf3733ce came through this exact line)
        out.append(outcome_draft_explicit(root, what, record.to_dict(), source='retro',
                                         session=session, signal=True))
    return out


def _retro_tool_name(item: dict, instead: str, cache=None) -> str:
    """The catalog tool a retro not-found line already names, or ''.

    Search: retro names solving tool, confirm tool from retro, tool hint in what_i_did_instead

    An explicit `tool` / `used_tool` field wins; otherwise a `cct <module>` / `python -m <module>`
    invocation or a dotted module token is the tool, and a bare module stem is accepted when the
    catalog knows exactly one module with that stem. Never guesses from generic prose, paths or
    file names.
    """
    import re  # noqa: PLC0415
    explicit = str(item.get('tool') or item.get('used_tool') or '').strip()
    if explicit:
        return explicit
    if not instead:
        return ''
    from clacoto.tool_.outcome.outcome_base import (  # noqa: PLC0415
        OUTCOME_DO_MODULE, OUTCOME_MODULE_TOKEN, _outcome_catalog_modules, _outcome_module_known)
    match = OUTCOME_DO_MODULE.search(instead)
    if match:
        return match.group(1)
    if cache is not None and 'modules' not in cache:
        cache['modules'] = _outcome_catalog_modules(None)
    modules = cache['modules'] if cache is not None else _outcome_catalog_modules(None)
    tokens = re.findall(r'[A-Za-z_][A-Za-z0-9_.]*', instead)
    file_ext = ('.py', '.md', '.json', '.txt', '.sh', '.yaml', '.yml', '.toml', '.lock', '.log')
    for token in tokens:
        if not OUTCOME_MODULE_TOKEN.match(token) or token.lower().endswith(file_ext):
            continue
        if _outcome_module_known(token, modules) or '.' in token:
            return token
    stems: dict = {}
    for module in modules:
        if '.' in module:
            stems.setdefault(module.rsplit('.', 1)[-1], set()).add(module)
    for token in tokens:
        if len(token) > 5 and token in stems and len(stems[token]) == 1:
            return next(iter(stems[token]))
    return ''
