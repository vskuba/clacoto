"""The outcome record: one learned answer to a search intent — its shape, render and lint.

Search: outcome record shape, render the outcome block, lint an outcome record,
intent id from a normalized query, values to placeholders, outcome fields from a note,
outcome from a subagent retro block.

A learned outcome and a recipe are ONE format (the OUTCOME pattern, `docs/outcome_pattern.md`):
`Outcome / Kind / Do / Look / Avoid / Guard`. This module owns the record itself — the
`OutcomeRecord` shape, the text block (`outcome_render`), the validator (`outcome_lint`,
STOP/LOOK levels as `code_lint`) and the intent identity (`outcome_intent_id`: a stable hash
of the query normalized by `tool_find`'s own token/stem rules, so many wordings of one task
land on one record). Storage is per project (`outcome_store.py`, design §6b); the draft
lifecycle is `outcome_draft.py`.

Privacy (design P6): values become `<snake_case>` placeholders before anything is stored —
the layer masker (`data_.data_mask`) runs first, then value patterns (uuid, url, email, ip,
date, long hex, numbers, tokens). The record is English; queries may be Russian (a Cyrillic
query is phrased through `tool_find_translate_ru`). Nothing here executes a Do step.
"""
import hashlib
import re

# The record kinds (the OUTCOME pattern). A classifier kind maps onto these in outcome_draft.
OUTCOME_KINDS = ('tool', 'other-tool', 'own-code', 'shell', 'web', 'subagent', 'answer-only')
# The kinds whose Do steps are catalog tools (a command line); the rest describe the action in words.
OUTCOME_TOOL_KINDS = ('tool', 'other-tool')
OUTCOME_PHRASE_MAX = 80      # the Outcome phrase: one imperative line
OUTCOME_LINE_MAX = 200       # every rendered line
OUTCOME_DO_MAX = 3           # ordered Do steps
OUTCOME_LOOK_MAX = 3         # Look references
OUTCOME_QUERIES_MAX = 8      # query wordings kept as match keys on the record
# Cyrillic as data (the English-only rule checks against it); escaped so the code stays Latin.
OUTCOME_CYRILLIC = re.compile('[\u0410-\u044f\u0401\u0451]')
# A value placeholder: <snake_case>.
OUTCOME_PLACEHOLDER = re.compile(r'^<[a-z][a-z0-9_]*>$')
# The module address a Do step names: `cct pkg.module ...` or `python3 -m pkg.module ...`.
OUTCOME_DO_MODULE = re.compile(r'(?:^|\s)(?:cct|python3?\s+-m)\s+([A-Za-z0-9_.]+)')
# A module address token (kept intact by the placeholder pass): pkg.module[.sub]. The first
# segment must carry a letter/underscore — an all-numeric dotted token (an IP) is a value, not a module.
OUTCOME_MODULE_TOKEN = re.compile(r'^(?=[a-z0-9_]*[a-z_])[a-z0-9_]+(?:\.[a-z0-9_]+)+$')
# Value patterns → placeholders, in order (the first match wins; the masker ran before them).
OUTCOME_VALUE_PATTERNS = (
    (re.compile(r'\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-'
                r'[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b'), '<uuid>'),
    (re.compile(r'https?://\S+'), '<url>'),
    (re.compile(r'\b[\w.+-]+@[\w-]+\.[\w.]+\b'), '<email>'),
    (re.compile(r'\b\d{1,3}(?:\.\d{1,3}){3}\b'), '<ip>'),
    (re.compile(r'\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?\b'), '<date>'),
    (re.compile(r'\b[0-9a-fA-F]{8,}\b'), '<hash>'),
    (re.compile(r'\b\d{4,}\b'), '<id>'),
    (re.compile(r'\b[A-Za-z0-9_\-]{20,}\b'), '<token>'),
)
# The note fields a solver may write (`cct find --note "<query>" "<Field>: ..."`).
OUTCOME_NOTE_FIELDS = ('Outcome', 'Kind', 'Do', 'Look', 'Avoid', 'Guard')


class OutcomeRecord:
    """One outcome in the OUTCOME pattern: the six pattern fields plus the query match keys.

    Search: the outcome record object, build an outcome record, outcome record to dict.

    The pattern fields are what a trusted record stores (`outcome_store`); `queries` are the
    wordings that led to this intent — match keys for the search (design L2), never rendered.
    Construction normalizes: stripped strings, ordered unique steps/queries, no empty items.
    """

    __slots__ = ('outcome', 'kind', 'do', 'look', 'avoid', 'guard', 'queries')

    def __init__(self, outcome='', kind='', do=(), look=(), avoid='', guard='', queries=()):
        self.outcome = str(outcome or '').strip()
        self.kind = str(kind or '').strip()
        self.do = _outcome_steps(do)
        self.look = _outcome_steps(look)
        self.avoid = str(avoid or '').strip()
        self.guard = str(guard or '').strip()
        self.queries = _outcome_steps(queries)[:OUTCOME_QUERIES_MAX]

    def to_dict(self) -> dict:
        """The record as a plain dict — the pattern keys plus `queries`, ready for JSON."""
        return {'outcome': self.outcome, 'kind': self.kind, 'do': list(self.do),
                'look': list(self.look), 'avoid': self.avoid, 'guard': self.guard,
                'queries': list(self.queries)}

    @classmethod
    def from_dict(cls, data) -> 'OutcomeRecord':
        """A record from a dict (a stored JSON, a draft); unknown keys are dropped, never raised."""
        data = data if isinstance(data, dict) else {}
        return cls(outcome=data.get('outcome', ''), kind=data.get('kind', ''),
                   do=data.get('do') or (), look=data.get('look') or (),
                   avoid=data.get('avoid', ''), guard=data.get('guard', ''),
                   queries=data.get('queries') or ())


def outcome_render(record) -> str:
    """The OUTCOME text block — what the search output and the report tooltip show.

    Search: render the outcome block, outcome text, the outcome pattern lines.

    Accepts an `OutcomeRecord` or its dict. Empty optional fields are omitted; multiple Do/Look
    steps ride on aligned continuation lines. The query keys are machine fields, not rendered.
    """
    record = record if isinstance(record, OutcomeRecord) else OutcomeRecord.from_dict(record)
    lines = [f'Outcome: {record.outcome}', f'Kind:    {record.kind}']
    lines += _outcome_field_lines('Do:     ', record.do)
    lines += _outcome_field_lines('Look:   ', record.look)
    if record.avoid:
        lines.append(f'Avoid:   {record.avoid}')
    if record.guard:
        lines.append(f'Guard:   {record.guard}')
    return '\n'.join(lines)


def outcome_lint(record, root=None, roots=None) -> list:
    """Validate an outcome record — findings in the `code_lint` shape, STOP/LOOK levels.

    Search: lint an outcome record, validate the outcome pattern, outcome lint stop look.

    STOP: a missing/overlong/non-English Outcome, an unknown Kind, a missing or over-count Do,
    a Do tool step that resolves to no catalog tool of the project's roots (plus the layer),
    a raw value where only a `<snake_case>` placeholder belongs, a command body in a words-only
    step, a Look path that does not exist, a secret the masker still sees, an overlong line.
    LOOK: a Look reference that is a bare name (a table/dashboard, not a path), a Do on an
    answer-only record. `root` is the project root Look paths resolve against (default: the
    store's main root); `roots` are the catalog bases (default: `tool_find`'s own roots).

    Args:
        record: an OutcomeRecord or its dict.
        root: the project root for Look path existence; None — resolved by outcome_store.
        roots: catalog base directories; None — tool_find's roots (the project's plus the layer).

    Returns:
        list[dict]: `{where, line, name, kind, what, level}` — empty when the record is clean.
    """
    from clacoto.data_.data_mask import data_mask_find
    from clacoto.tool_.outcome.outcome_store import outcome_store_root

    record = record if isinstance(record, OutcomeRecord) else OutcomeRecord.from_dict(record)
    root = outcome_store_root() if root is None else root
    modules = _outcome_catalog_modules(roots)
    out = []

    def add(kind, what, level='stop', name=''):
        out.append({'where': 'outcome', 'line': 1, 'name': name or kind,
                    'kind': kind, 'what': what, 'level': level})

    if not record.outcome:
        add('outcome_missing', 'the Outcome phrase is required')
    elif len(record.outcome) > OUTCOME_PHRASE_MAX:
        add('outcome_long', f'the Outcome phrase is {len(record.outcome)} chars — '
                            f'at most {OUTCOME_PHRASE_MAX}')
    if record.kind not in OUTCOME_KINDS:
        add('kind_unknown', f'Kind {record.kind!r} is not one of {", ".join(OUTCOME_KINDS)}')
    if record.kind == 'answer-only':
        if record.do:
            add('do_answer', 'an answer-only outcome has no Do steps', 'look')
    elif not record.do:
        add('do_missing', 'the Do steps are required (every kind but answer-only)')
    elif len(record.do) > OUTCOME_DO_MAX:
        add('do_count', f'{len(record.do)} Do steps — at most {OUTCOME_DO_MAX}')
    for step in record.do:
        named = OUTCOME_DO_MODULE.search(step)
        if record.kind in OUTCOME_TOOL_KINDS:
            if not named:
                add('do_tool', f'a {record.kind} Do step names no catalog tool '
                               f'(`cct pkg.module ...`): {step!r}')
            elif not _outcome_module_known(named.group(1), modules):
                add('do_unknown', f'Do tool {named.group(1)!r} resolves to no catalog tool '
                                  f'of this project\'s roots')
            bare = _outcome_bare_values(step)
            if bare:
                add('do_value', f'values only as <snake_case> placeholders — saw {bare!r}')
        elif named:
            add('do_body', f'a {record.kind} Do step describes the action in words, '
                           f'no command body: {step!r}')
    if len(record.look) > OUTCOME_LOOK_MAX:
        add('look_count', f'{len(record.look)} Look references — at most {OUTCOME_LOOK_MAX}')
    for ref in record.look:
        if '/' in ref or '.' in ref:
            from pathlib import Path
            if not (Path(root) / ref).exists():
                add('look_path', f'the Look path does not exist: {ref!r}')
        else:
            add('look_name', f'the Look reference is a bare name, not a path: {ref!r}', 'look')
    for field, text in (('outcome', record.outcome), ('avoid', record.avoid),
                        ('guard', record.guard)):
        if OUTCOME_CYRILLIC.search(text):
            add('english', f'the {field} line is not English (the record is English; '
                           f'queries may be Russian)')
    for step in record.do + record.look:
        if OUTCOME_CYRILLIC.search(step):
            add('english', f'a Do/Look line is not English: {step!r}')
    rendered = outcome_render(record)
    for line in rendered.splitlines():
        if len(line) > OUTCOME_LINE_MAX:
            add('line_long', f'a rendered line is {len(line)} chars — at most {OUTCOME_LINE_MAX}')
    for token in re.findall(r'<[^>]*>', rendered):
        if not OUTCOME_PLACEHOLDER.match(token):
            add('placeholder', f'a placeholder is not <snake_case>: {token!r}')
    hits, _ = data_mask_find(rendered)
    if hits:
        add('secret', f'the masker still sees {len(hits)} sensitive value(s) in the record')
    return out


def outcome_query_norm(query: str) -> str:
    """The normalized intent key of a query — `tool_find`'s own tokens and stems, space-joined.

    Search: normalize a search query, the intent key of a query, query normalization for memory.

    `tool_find._tokens` lowercases, folds the Russian yo to ye, drops filler and short words;
    `_stem` strips the endings — so "Resend callbacks" and "resend callback" are one intent. The
    order of words is kept (a different order is a different phrasing, but the stems still converge
    the endings).
    """
    from clacoto.tool_.tool_find import _stem, _tokens
    return ' '.join(_stem(word) for word in _tokens(str(query or '')))


def outcome_intent_id(query: str) -> str:
    """The stable intent id: a sha256 of the normalized query, first 16 hex chars.

    Search: intent id from a query, the memory file name of an intent, stable intent hash.

    The id names the trusted record (`<intent-id>.json`) and the local draft. It is derived
    from the normalized key only — no timestamp, no session — so every session and every
    worktree of the project computes the same id for the same intent.
    """
    return hashlib.sha256(outcome_query_norm(query).encode('utf-8')).hexdigest()[:16]


def outcome_phrase(query: str) -> str:
    """An English imperative Outcome phrase for a query — translated when the query is Cyrillic.

    Search: outcome phrase from a query, english outcome line, phrase the intent in english.

    The auto-draft's Outcome line: the query itself when English, its `tool_find_translate_ru`
    translation when Russian, capitalized and cut at a word boundary to `OUTCOME_PHRASE_MAX`.
    A solver corrects it with `--note` when the auto phrase misses the task.
    """
    from clacoto.tool_.tool_find import tool_find_translate_ru
    text = str(query or '').strip()
    if OUTCOME_CYRILLIC.search(text):
        text = tool_find_translate_ru(text).strip() or text
    text = ' '.join(text.split())
    if len(text) > OUTCOME_PHRASE_MAX:
        text = text[:OUTCOME_PHRASE_MAX].rsplit(' ', 1)[0].rstrip(' ,;:')
    return text[:1].upper() + text[1:] if text else ''


def outcome_placeholders(text: str) -> str:
    """Mask values out of a command/text: the layer masker first, then `<snake_case>` placeholders.

    Search: values to placeholders, mask an argv for the outcome record, placeholder pass.

    Module addresses (`pkg.module`), flags (`--env`, `-o`) and already-placeholder tokens are
    kept; a quoted span with spaces becomes `<text>`, a path-like token `<path>`, a value
    pattern its named placeholder (`<uuid>`, `<url>`, ...); a bare lowercase word (a subcommand
    like `resend`, an env name like `stage`) stays. Never raises — a broken input returns the
    masker's best effort.
    """
    import shlex
    from clacoto.data_.data_mask import data_mask_text
    masked, _ = data_mask_text(str(text or ''))
    try:
        tokens = shlex.split(masked)
    except ValueError:
        tokens = masked.split()
    out = []
    for token in tokens:
        if token.startswith('-'):
            flag, eq, value = token.partition('=')
            out.append(flag + eq + (_outcome_value_token(value) if eq else ''))
        elif OUTCOME_MODULE_TOKEN.match(token) or OUTCOME_PLACEHOLDER.match(token):
            out.append(token)
        elif ' ' in token:
            out.append('<text>')
        else:
            out.append(_outcome_value_token(token))
    return ' '.join(out)


def outcome_note_fields(note: str) -> tuple:
    """Parse a `--note` text into record fields: `Field: value` lines, a bare text is `Outcome:`.

    Search: parse the note fields, outcome note line, the note field parser.

    Repeated `Do:`/`Look:` lines collect into lists (the ordered steps / references). An unknown
    field name is an error — the pattern has six fields, a typo silently lost would teach nothing.

    Returns:
        (fields dict, error str): the error is empty on success; on error the fields are partial.
    """
    fields: dict = {}
    for line in str(note or '').splitlines():
        line = line.strip()
        if not line:
            continue
        head, sep, value = line.partition(':')
        name = head.strip().capitalize()
        if sep and name in OUTCOME_NOTE_FIELDS:
            value = value.strip()
            if name in ('Do', 'Look'):
                fields.setdefault(name.lower(), []).append(value)
            else:
                fields[name.lower()] = value
        elif sep and head.strip() and not OUTCOME_CYRILLIC.search(head) \
                and re.match(r'^[A-Za-z]+$', head.strip()):
            return fields, f'unknown field {head.strip()!r} — one of {", ".join(OUTCOME_NOTE_FIELDS)}'
        else:
            fields['outcome'] = (fields.get('outcome', '') + ' ' + line).strip()
    return fields, ''


def outcome_from_retro(project, retro_dict: dict, session: str = '') -> list:
    """Record explicit drafts from a subagent retro block — the solver's own outcome statements.

    Search: outcome from a retro block, record a subagent retro, searched_not_found hand_written.

    A dsh answer carries a ```retro {searched_not_found, hand_written, ...}``` block (design §7.3):
    `searched_not_found` entries ({query, what_i_did_instead}) become own-code drafts (answer-only
    when nothing was done instead), `hand_written` entries ({what, where}) become own-code drafts
    with the helper's place as a Look reference. These are explicit drafts (source `retro`) — a
    stated outcome is trusted at its first finalization (the lint gates the write, a restatement,
    `--note`, drift or the dashboard forget heal it); an inference still earns trust by repetition
    only. Wiring the retro reader into dsh is a later card; this is the function it will call.

    Args:
        project: the project root (a path); a worktree resolves to the main checkout.
        retro_dict: the parsed retro JSON object.
        session: the card the statements belong to (its id rides onto every draft as the owning
            session): a card-born draft stays with the card and never blocks the orchestrator's
            Stop gate (item 3). Empty — the drafts land session-less, as before.

    Returns:
        list[str]: the intent ids recorded; empty when there is no `.clacoto/` project or no entries.
    """
    from clacoto.tool_.outcome.outcome_draft import outcome_draft_explicit
    from clacoto.tool_.outcome.outcome_store import outcome_store_dirs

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
        out.append(outcome_draft_explicit(root, query, record.to_dict(), source='retro', session=session))
    for item in retro_dict.get('hand_written') or []:
        if not isinstance(item, dict) or not str(item.get('what') or '').strip():
            continue
        what = str(item['what']).strip()
        where = str(item.get('where') or '').strip()
        look = [where] if where and ('/' in where or '.' in where) else []
        record = OutcomeRecord(outcome=outcome_phrase(what), kind='own-code',
                               do=[what], look=look, queries=[what])
        out.append(outcome_draft_explicit(root, what, record.to_dict(), source='retro', session=session))
    return out


def outcome_stale_tools(record, roots=None) -> list:
    """The Do modules no longer in the catalog — the record is stale and must be re-learned.

    Search: stale learned outcome, Do tool gone from catalog, re-learning marker, read-side staleness.

    The read-side check (search memory M3): a trusted record whose Do tool was removed or
    renamed is not shown as learned. Unlike the write-side `outcome_lint` `do_unknown` STOP
    (which refuses to save a bad record), staleness on read is a LOOK — the search still ranks
    fresh, the record is demoted and marked for re-learning in `local/`. The catalog check is
    the same one the lint uses (`_outcome_catalog_modules`), so a tool is "known" by one rule.

    Args:
        record: an OutcomeRecord or its dict.
        roots: catalog base directories (as `outcome_lint` takes them); None — tool_find's roots.

    Returns:
        list[str]: the Do module names absent from the catalog; empty — the record is fresh.
    """
    return outcome_stale_tools_all([record], roots)[0]


def outcome_stale_tools_all(records, roots=None) -> list:
    """The same staleness law for many records at once — one catalog walk, answers in input order.

    Search: batch staleness check, stale check many learned records, one catalog pass for memory entries.

    The learned entries of the ranking corpus (search memory M4) filter a whole trusted store by
    staleness; calling `outcome_stale_tools` per record would rebuild the catalog module set every
    time. One rule, one pass: the per-record answer is identical to what `outcome_stale_tools` gives.

    Args:
        records: OutcomeRecords or their dicts.
        roots: catalog base directories; None — tool_find's roots.

    Returns:
        list[list[str]]: per input record the absent Do module names; empty — the record is fresh.
    """
    modules = _outcome_catalog_modules(roots)
    out = []
    for record in records:
        record = record if isinstance(record, OutcomeRecord) else OutcomeRecord.from_dict(record)
        gone = []
        for step in record.do:
            for name in OUTCOME_DO_MODULE.findall(step):
                if not _outcome_module_known(name, modules) and name not in gone:
                    gone.append(name)
        out.append(gone)
    return out


def outcome_avoid_tool(record) -> str:
    """The tool an Avoid line names, or '' when the line names no tool.

    Search: tool named by an avoid line, the wrongly offered tool of a record, parse the avoid tool key

    The auto-format of a draft Avoid is `<tool> — offered by the search, not used`
    (`outcome_draft`); a human note may word it `<tool> — <why it is wrong>`. The tool is the
    first segment before the dash; it must read as a module/function key (ASCII, a dot or an
    underscore, no spaces) — a prose Avoid ("guessing a module name") names no tool and answers
    ''. The key is returned as written; the caller normalizes it to the journal form.
    """
    record = record if isinstance(record, OutcomeRecord) else OutcomeRecord.from_dict(record)
    for line in str(record.avoid or '').splitlines():
        text = line.strip()
        for sep in (' — ', ' – ', ' - '):
            if sep in text:
                text = text.split(sep, 1)[0].strip()
                break
        if not text or ' ' in text or not text.isascii():
            continue
        if '.' in text or '_' in text:
            return text
    return ''


def outcome_avoid_tool_keys(record, roots=None) -> set:
    """The journal-key forms of the tool an Avoid names, when it is a real catalog tool; else empty.

    Search: avoid tool key forms for ranking penalty, the wrongly offered tool normalized, avoid penalty gate

    The ranking penalty (search memory M5) demotes the tool an Avoid names — but only a tool that
    actually exists in the catalog: a prose Avoid or a gone tool earns no penalty. The key is
    normalized to the journal form (`tool_usage_name_key`: the `clacoto.` layer prefix folds) and
    returned in the forms a ranking record may carry — the full module address, its bare stem and
    the layer-prefixed address — so the scorer matches whichever form the hit holds. A dotted key
    must name a catalog module; a bare key must match a module stem. `roots` — the catalog bases
    (None: tool_find's own roots).
    """
    token = outcome_avoid_tool(record)
    if not token:
        return set()
    from clacoto.tool_.tool_usage import tool_usage_name_key
    key = tool_usage_name_key(token)
    stem = key.rsplit('.', 1)[-1]
    modules = _outcome_catalog_modules(roots)
    if '.' in key:
        known = _outcome_module_known(key, modules)
    else:
        known = stem in {m.rsplit('.', 1)[-1] for m in modules}
    if not known:
        return set()
    return {key, stem, f'clacoto.{key}'}


def _outcome_steps(values) -> list:
    """Ordered unique non-empty strings from a step/query list (a str rides as one item)."""
    if isinstance(values, str):
        values = [values]
    out = []
    for value in values or ():
        text = str(value).strip()
        if text and text not in out:
            out.append(text)
    return out


def _outcome_field_lines(label: str, steps: list) -> list:
    """One pattern field's lines: the first under its label, the rest aligned below it."""
    if not steps:
        return []
    pad = ' ' * len(label)
    return [f'{label} {steps[0]}'] + [f'{pad} {step}' for step in steps[1:]]


def _outcome_catalog_modules(roots) -> set:
    """The catalog module addresses of the given bases (default: tool_find's own roots + layer)."""
    from clacoto.tool_.tool_catalog import tool_catalog, tool_catalog_module_name
    from clacoto.tool_.tool_find import _roots

    if roots is None:
        bases = [one['base'] for one in _roots(None)[0]]
    else:
        bases = list(roots)
    modules = set()
    for base in bases:
        for record in tool_catalog(base):
            where = record.get('where') or ''
            if not where.endswith('.py'):
                continue
            name = tool_catalog_module_name(where)
            modules.add(name)
            if name.startswith('clacoto.'):
                modules.add(name[len('clacoto.'):])
    return modules


def _outcome_module_known(token: str, modules: set) -> bool:
    """Whether a Do step's module token names a catalog module (the clacoto. prefix folds)."""
    token = token.strip()
    if token.startswith('clacoto.'):
        token = token[len('clacoto.'):]
    return token in modules


def _outcome_value_token(token: str) -> str:
    """One argv token with its value masked: a pattern placeholder, a path, a kept word."""
    if not token:
        return token
    if OUTCOME_PLACEHOLDER.match(token) or OUTCOME_MODULE_TOKEN.match(token):
        return token
    for pattern, placeholder in OUTCOME_VALUE_PATTERNS:
        if pattern.fullmatch(token):
            return placeholder
    if '/' in token:
        return '<path>'
    if re.match(r'^[a-z][a-z0-9_]*$', token):
        return token                     # a subcommand / keyword word (resend, stage)
    return '<value>'


def _outcome_bare_values(step: str) -> list:
    """The value-like tokens of a tool Do step that are not placeholders (the lint's evidence)."""
    import shlex
    try:
        tokens = shlex.split(step)
    except ValueError:
        tokens = step.split()
    out = []
    for token in tokens:
        if token.startswith('-') or OUTCOME_PLACEHOLDER.match(token) \
                or OUTCOME_MODULE_TOKEN.match(token):
            continue
        for pattern, _ in OUTCOME_VALUE_PATTERNS:
            if pattern.fullmatch(token):
                out.append(token)
                break
    return out
