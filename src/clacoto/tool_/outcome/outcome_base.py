"""
The outcome primitives: the record shape, its lint, the per-project store, the draft builder.

Search: outcome record shape and lint, the outcome store access, atomic outcome write, the outcome
file lock, the explicit (stated) draft builder, intent id from a normalized query, values to
placeholders.
Documentation: tool_outcome

One learned answer to a search intent is one OUTCOME record (`docs/rule/pattern_outcome.md`): six pattern
fields plus the query wordings that led to it. This leaf owns everything that defines and keeps such
a record — the pattern constants and regexes, `OutcomeRecord` and its render, the note parser, the
placeholder pass, the intent identity, the validator (`outcome_base_lint`, STOP/LOOK in the shape
`code_lint` speaks), the per-project store (trusted records in git, drafts and counters machine-local,
atomic writes under an `fcntl` lock), and the draft builder that records a stated outcome and settles
it. The three family modules — `outcome.py` (the record's face), `outcome_store.py` (the store's),
`outcome_draft.py` (the lifecycle) — import from here and keep answering every historical name by
rebinding, so the record↔draft↔store↔recipe circle has no edge left in it.

The leaf stands below the search floor on purpose: its checks need only what is already below —
the word kernel (`tool_find_score`: tokens, stems, the ru→en fold), the roots law
(`tool_find_roots`: which folders carry a catalog) and the journal's key normalizers
(`tool_usage_journal`). Nothing here executes a Do step and nothing here prints: the record is data,
the store is failure-soft — a store that cannot write never breaks a tool or a hook.
`TOOL_USAGE_OFF=1` turns the automatic bookkeeping off (the usage journal's own switch, read by the
lifecycle above); an explicit `--note` or a stated draft still writes.
"""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import time
from pathlib import Path

from clacoto_tools.config_.config_root import CLACOTO_DIR
from clacoto.tool_.recipe.tool_recipe_files import (
    tool_recipe_files_root_of as tool_recipe_store_root_of)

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

# The memory folder under .clacoto/ and its machine-local half (design §6b).
OUTCOME_STORE_FOLDER = 'memory'

OUTCOME_STORE_LOCAL = 'local'

# The self-ignore of the local dir: a `.gitignore` with this content inside `.clacoto/memory/local/`
# (the pattern pip/venv/pytest caches use). `cct_setup` may also carry the dir mark in the project's
# own `.gitignore` (`PROJECT_TOOLS_GITIGNORE`); runtime code never edits that tracked file.
OUTCOME_STORE_LOCAL_IGNORE = '*'

# The watermark file: per-session cursors of the draft record check (local, never committed).
OUTCOME_STORE_WATERMARK = 'watermark'

# Identical successful drafts that earn trust without a confirmation (design P2).
OUTCOME_DRAFT_PROMOTE = 2

# A STATED outcome — the solver's own words in the MAIN session, not an inference and not a card's
# retro — earns trust at once. The card-driven half of this machine's work (DSH board sessions,
# probe and worktree searches) is synthetic by the live rule and never repeats as a LIVE draft, so
# an inference-only bar pins a person's quiet project empty by construction; the statement that
# fills the bar is the person's own assertion, made where they can heal it. A wrong stated outcome
# can mislead until it is healed rather than nothing ever being trusted; the healing paths all
# stay: the promotion lints (a STOP never writes), a restated correction replaces the record, a
# `--note` confirms over it, drift demotes after three differing finalized drafts, and the
# dashboard forgets it by id (`tool_usage_memory` forget). Two floors stand under the bar
# (lead's law 21.12.2026, after a card's retro committed stray records): an empty
# answer-only/own-code claim is uncommittable (`OUTCOME_DRAFT_EMPTY_KINDS`), and a query that is
# not a natural-language need (`OUTCOME_NEED_CODE_SHAPED`) never commits by an automatic bar.
OUTCOME_DRAFT_PROMOTE_STATED = 1

# Draft sources whose outcome is a main-session statement, not an inference and not a retro
# signal (see OUTCOME_DRAFT_PROMOTE_STATED, OUTCOME_RETRO_SIGNAL_SOURCES). `chosen` is the
# agent's pick of a listed search choice — a main-session decision, trusted at once. A later run
# inside the bounded choice link window (`used_after_pick`) settles through the same `chosen`
# provenance and overrides the earlier none_fit.
OUTCOME_DRAFT_STATED_SOURCES = ('stated', 'chosen')

# Draft sources whose provenance is a card's retro block. A RETRO-SOURCED entry is SIGNAL material
# for the decisions — searched_not_found AND hand_written alike, with content or without: none of
# them promotes to a trusted committed record by itself (lead's law 21.12.2026, from the strays a
# card's hand_written statement pushed through the stated bar). What commits an outcome is a real
# search + a `--note` confirmation, a main-session statement (`source: stated`), or two identical
# repeats from real (auto-captured) searches. Such drafts carry `signal: True` in their local
# state: repeats count for the create feed, promotion never.
OUTCOME_RETRO_SIGNAL_SOURCES = ('retro',)

# A real later tool run (the agent-as-reranker `chosen` capture, or a retro line that already names
# the tool) confirms an intent: the draft becomes kind tool and earns trust at its first settle —
# the same bar as a stated main-session outcome, with its own provenance so the page can tell them
# apart. It is not a human `.note`; the producing tool call is the proof.
OUTCOME_DRAFT_CONFIRMED_SOURCES = ('confirmed',)

# A query that states no natural-language need: a code identifier (`_is_auth_401`), a module or
# attribute address (`logs_auth._HTTP_401_RE`, `tool.run`) or a file path (`docs/guide.md`) is the
# ANSWER pasted into the query slot — the shape a retro's `what` field leaves behind, not a need
# anyone searched for. A record under such a query never commits by an automatic bar (the same
# 21.12.2026 law; a human `--note` confirms its own words regardless).
OUTCOME_NEED_CODE_SHAPED = re.compile(r'[_/]|[A-Za-z]\.[A-Za-z]')

# A trusted record must state something beyond the query. An `answer-only` or `own-code` record
# with no Do and no Look lines is the raw query re-cased — nothing an earlier search did not already
# show — so it stays a machine-local draft at most, whatever the source (the same 21.12.2026 law;
# a human `--note` confirmation is the solver's word and still commits through its own path).
OUTCOME_DRAFT_EMPTY_KINDS = ('answer-only', 'own-code')

# The finalized drafts kept for the drift test (the last three, design P3).
OUTCOME_DRAFT_LAST = 3

# The observation ledger kept in the draft's local state: `[stamp, session]` pairs, one per
# distinct (session, local day) episode, newest last, capped. The create feed's maturity judges an
# intent by its real spread — seen in two sessions or on two days, not merely repeated — and the
# ledger is the record's own memory of that spread (the audit of 2026-12-21 froze every
# memory-sourced candidate at sessions=1/days=1 because nothing carried it).
OUTCOME_OBS_MAX = 32
# The session label cap inside a ledger entry (state files stay small; ids are bounded anyway).
OUTCOME_OBS_SESSION_MAX = 80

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

def outcome_base_render(record) -> str:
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

def outcome_base_lint(record, root=None, roots=None) -> list:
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
    from clacoto_tools.data_.data_mask import data_mask_find

    record = record if isinstance(record, OutcomeRecord) else OutcomeRecord.from_dict(record)
    root = outcome_base_store_root() if root is None else root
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
    rendered = outcome_base_render(record)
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

def outcome_base_query_norm(query: str) -> str:
    """The normalized intent key of a query — `tool_find`'s own tokens and stems, space-joined.

    Search: normalize a search query, the intent key of a query, query normalization for memory.

    `tool_find._tokens` lowercases, folds the Russian yo to ye, drops filler and short words;
    `_stem` strips the endings — so "Resend callbacks" and "resend callback" are one intent. The
    order of words is kept (a different order is a different phrasing, but the stems still converge
    the endings).
    """
    from clacoto.tool_.tool_find_score import _stem, _tokens
    return ' '.join(_stem(word) for word in _tokens(str(query or '')))

def outcome_base_intent_id(query: str) -> str:
    """The stable intent id: a sha256 of the normalized query, first 16 hex chars.

    Search: intent id from a query, the memory file name of an intent, stable intent hash.

    The id names the trusted record (`<intent-id>.json`) and the local draft. It is derived
    from the normalized key only — no timestamp, no session — so every session and every
    worktree of the project computes the same id for the same intent.
    """
    return hashlib.sha256(outcome_base_query_norm(query).encode('utf-8')).hexdigest()[:16]

def outcome_base_phrase(query: str) -> str:
    """An English imperative Outcome phrase for a query — translated when the query is Cyrillic.

    Search: outcome phrase from a query, english outcome line, phrase the intent in english.

    The auto-draft's Outcome line: the query itself when English, its `tool_find_translate_ru`
    translation when Russian, capitalized and cut at a word boundary to `OUTCOME_PHRASE_MAX`.
    A solver corrects it with `--note` when the auto phrase misses the task.
    """
    from clacoto.tool_.tool_find_score import tool_find_score_translate_ru as tool_find_translate_ru
    text = str(query or '').strip()
    if OUTCOME_CYRILLIC.search(text):
        text = tool_find_translate_ru(text).strip() or text
    text = ' '.join(text.split())
    if len(text) > OUTCOME_PHRASE_MAX:
        text = text[:OUTCOME_PHRASE_MAX].rsplit(' ', 1)[0].rstrip(' ,;:')
    return text[:1].upper() + text[1:] if text else ''

def outcome_base_placeholders(text: str) -> str:
    """Mask values out of a command/text: the layer masker first, then `<snake_case>` placeholders.

    Search: values to placeholders, mask an argv for the outcome record, placeholder pass.

    Module addresses (`pkg.module`), flags (`--env`, `-o`) and already-placeholder tokens are
    kept; a quoted span with spaces becomes `<text>`, a path-like token `<path>`, a value
    pattern its named placeholder (`<uuid>`, `<url>`, ...); a bare lowercase word (a subcommand
    like `resend`, an env name like `stage`) stays. Never raises — a broken input returns the
    masker's best effort.
    """
    import shlex
    from clacoto_tools.data_.data_mask import data_mask_text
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

def outcome_base_note_fields(note: str) -> tuple:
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

def outcome_base_stale_tools(record, roots=None) -> list:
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
    return outcome_base_stale_tools_all([record], roots)[0]

def outcome_base_stale_tools_all(records, roots=None) -> list:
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

def outcome_base_avoid_tool(record) -> str:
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

def outcome_base_avoid_tool_keys(record, roots=None) -> set:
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
    token = outcome_base_avoid_tool(record)
    if not token:
        return set()
    from clacoto.tool_.tool_usage_journal import tool_usage_journal_name_key as tool_usage_name_key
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

def outcome_base_store_root(start=None) -> Path:
    """The MAIN project root of a directory — a worktree resolves to its main checkout.

    Search: outcome project root, main checkout for memory, worktree memory root.

    The recipes' own resolver (`tool_recipe_store_root_of`): superproject → git common dir →
    toplevel → cwd. Outside git — the directory itself. Read-only, never writes.
    """
    return tool_recipe_store_root_of(Path(start) if start is not None else Path.cwd())

def outcome_base_store_folder(root) -> Path:
    """The project's memory folder `.clacoto/memory/` — the store's one folder address.

    Search: memory folder path, the outcome store folder, where trusted records live.

    Every consumer that needs the folder itself (a directory check, a record path) takes it
    from here instead of rebuilding `.clacoto/memory` by hand; the folder name
    (`OUTCOME_STORE_FOLDER`) is the owner's constant, not a string a caller guesses.
    """
    return Path(root) / CLACOTO_DIR / OUTCOME_STORE_FOLDER

def outcome_base_store_dirs(start=None):
    """The store's three places `(root, memory, local)` — or None when there is no `.clacoto/`.

    Search: outcome store directories, memory and local dirs, no clacoto no-op.

    No `.clacoto/` at the main root — None (the design's no-op: a directory that is not a
    clacoto project learns nothing). The local dir is not created here — only the writer creates.
    """
    start_key = str(Path(start).resolve()) if start is not None else str(Path.cwd().resolve())
    cached = _STORE_DIRS_CACHE.get(start_key)
    if cached is not None:
        root, mark, result = cached
        try:
            current = (root / CLACOTO_DIR).stat().st_mtime_ns
        except OSError:
            current = None
        if current == mark:
            return result
    root = outcome_base_store_root(start)
    try:
        mark = (root / CLACOTO_DIR).stat().st_mtime_ns if (root / CLACOTO_DIR).is_dir() else None
    except OSError:
        mark = None
    if mark is None:
        result = None
    else:
        memory = outcome_base_store_folder(root)
        result = root, memory, memory / OUTCOME_STORE_LOCAL
    _STORE_DIRS_CACHE[start_key] = (root, mark, result)
    while len(_STORE_DIRS_CACHE) > 8:
        _STORE_DIRS_CACHE.pop(next(iter(_STORE_DIRS_CACHE)))
    return result

def outcome_base_store_trusted_load(root) -> dict:
    """Every trusted record of a project: `{intent-id: record dict}`; a broken file is skipped.

    Search: load trusted outcomes, read the memory records, trusted outcome store load.
    """
    memory = outcome_base_store_folder(root)
    try:
        files = sorted(memory.glob('*.json'))
    except OSError:
        return {}
    marks = []
    for path in files:
        try:
            stat = path.stat()
        except OSError:
            marks = None
            break
        marks.append((path.name, stat.st_mtime_ns, stat.st_size))
    if marks is not None:
        cached = _TRUSTED_LOAD_CACHE.get(str(memory))
        if cached is not None and cached[0] == tuple(marks):
            return cached[1]
    out = {}
    for path in files:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get('outcome'):
            out[path.stem] = data
    if marks is not None:
        _TRUSTED_LOAD_CACHE[str(memory)] = (tuple(marks), out)
        while len(_TRUSTED_LOAD_CACHE) > 8:
            _TRUSTED_LOAD_CACHE.pop(next(iter(_TRUSTED_LOAD_CACHE)))
    return out

def outcome_base_store_trusted_one(root, intent: str):
    """One trusted record by intent id — its dict, or None when the intent is not trusted yet.

    Search: one trusted outcome, read a memory record by intent, trusted record lookup.
    """
    path = outcome_base_store_trusted_path(root, intent)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get('outcome') else None

def outcome_base_store_trusted_save(root, intent: str, record) -> bool:
    """Write a trusted record — the pattern only, sorted keys, stable formatting, atomic.

    Search: save a trusted outcome, write the memory record, trusted record atomic write.

    No timestamps, sessions or counters ride into the committed file: only the six pattern
    fields and the query match keys. The caller lints first (`outcome_lint`); this writes.
    Failure-soft — False when the write did not land. A landed write mirrors the record into the
    machine's universal pool when it was solved with layer tools only (owner law 20.12.2026:
    a universal outcome may answer a repeat search in another project, a project-tool one
    never leaves the project) — `outcome_match_pool_sync`, silence on any pool fault.
    """
    record = record if isinstance(record, OutcomeRecord) else OutcomeRecord.from_dict(record)
    path = outcome_base_store_trusted_path(root, intent)
    text = json.dumps(record.to_dict(), ensure_ascii=False, sort_keys=True, indent=1) + '\n'
    ok = _outcome_store_atomic(path, text)
    if ok:
        from clacoto.tool_.outcome.outcome_match import outcome_match_pool_sync
        outcome_match_pool_sync(root, intent, record)
    return ok

def outcome_base_store_trusted_drop(root, intent: str) -> bool:
    """Remove a trusted record (demotion on drift) — True when a file was really removed.

    Search: drop a trusted outcome, demote a memory record, remove the trusted record.

    The universal pool mirror goes with the record: forgetting in one project must not leave the
    outcome answering searches in another (`outcome_match_pool_sync` with no record — a drop).
    """
    path = outcome_base_store_trusted_path(root, intent)
    removed = False
    try:
        path.unlink()
        removed = True
    except OSError:
        pass
    from clacoto.tool_.outcome.outcome_match import outcome_match_pool_sync
    outcome_match_pool_sync(root, intent, None)
    return removed

def outcome_base_store_trusted_path(root, intent: str) -> Path:
    """The trusted record file of one intent: `<memory>/<intent-id>.json`.

    Search: trusted record path, the memory record file, where a trusted record lives.
    """
    return outcome_base_store_folder(root) / f'{intent}.json'

def outcome_base_store_trusted_any(start=None) -> bool:
    """Whether the project has at least one trusted record — a cheap folder listing, no reading.

    Search: any trusted records, cheap trusted store check, does the memory store have records.

    The recipe search's empty-case exit pays not a second where there is nothing to show, so the
    check looks at the folder only: no `.clacoto/` store, no memory folder or no `*.json` in it —
    False. A record file that exists but is broken still counts (the load decides what is readable).
    """
    dirs = outcome_base_store_dirs(start)
    if dirs is None:
        return False
    try:
        return dirs[1].is_dir() and any(dirs[1].glob('*.json'))
    except OSError:
        return False

def outcome_base_store_local_load(root, intent: str):
    """One local draft state by intent — its dict, or None; a broken/missing file is None.

    Search: load a draft state, local outcome read, the draft counters.
    """
    path = _outcome_store_local_path(root, intent)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None

def outcome_base_store_local_save(root, intent: str, state: dict) -> bool:
    """Write a local draft state atomically (the caller holds `outcome_store_lock`).

    Search: save a draft state, local outcome write, draft counters atomic write.
    """
    path = _outcome_store_local_path(root, intent)
    text = json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return _outcome_store_atomic(path, text)

def outcome_base_store_local_list(root) -> dict:
    """Every local draft state of a project: `{intent: state}` (the watermark is not a draft).

    Search: list local drafts, all draft states, the show check's draft source.
    """
    local = _outcome_store_local_dir(root)
    out = {}
    try:
        files = sorted(local.glob('*.json'))
    except OSError:
        return out
    for path in files:
        if path.stem == OUTCOME_STORE_WATERMARK:
            continue
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out[path.stem] = data
    return out

def outcome_base_store_local_drop(root, intent: str) -> bool:
    """Remove a local draft state under the intent's lock — True when a file was really removed.

    Search: drop a local draft, remove the draft state, delete the local outcome state.

    The lock is the same one the draft writers take, so a delete never races a counter update;
    the lock sidecar and every other record stay. The watermark is not a draft — a drop of its
    name would take the watermark's file too, but no caller asks for it.
    """
    try:
        with outcome_base_store_lock(root, intent):
            _outcome_store_local_path(root, intent).unlink()
            return True
    except OSError:
        return False


@contextlib.contextmanager
def outcome_base_store_lock(root, intent: str):
    """The exclusive file lock of one intent's local state — parallel subagents serialize here.

    Search: outcome file lock, lock a draft counter, parallel writers lock.

    A sidecar `<intent>.lock` in the local dir (the state file itself is replaced atomically,
    so the lock cannot ride on it). The first lock creates the local dir with its self-ignore.
    Raises OSError when the place cannot be created — the caller is failure-soft.
    """
    local = _outcome_store_local_dir(root)
    outcome_base_store_local_ignore(root)
    fd = os.open(str(local / f'{intent}.lock'), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)

def outcome_base_store_watermark_load(root) -> dict:
    """The draft record check's per-session cursors: `{session: last closed find time}`.

    Search: outcome watermark load, the record check cursor, incremental draft watermark.
    """
    path = _outcome_store_local_path(root, OUTCOME_STORE_WATERMARK)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}

def outcome_base_store_watermark_save(root, marks: dict) -> bool:
    """Write the per-session cursors atomically (under the watermark lock), self-ignoring dir first.

    Search: outcome watermark save, move the record check cursor, watermark write.
    """
    outcome_base_store_local_ignore(root)              # the watermark is often the first local write
    path = _outcome_store_local_path(root, OUTCOME_STORE_WATERMARK)
    text = json.dumps(marks, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return _outcome_store_atomic(path, text)

def outcome_base_store_local_ignore(root) -> bool:
    """Create `.clacoto/memory/local/` so the directory ignores itself — failure-soft.

    Search: memory local gitignore, ignore the draft store, self-ignoring directory.

    The guarantee is INSIDE the directory: a `.gitignore` with `*` in `.clacoto/memory/local/` —
    the pattern pip/venv/pytest caches use — so git skips the dir and everything in it without a
    line in the project's tracked `.gitignore`. `cct_setup` may also carry the dir mark there
    (`PROJECT_TOOLS_GITIGNORE`), once, during setup; runtime code never appends to that file —
    an appended line left every touched repo with an uncommitted tracked change. Idempotent: the
    ignore file already in place — nothing written. True when the file was created.
    """
    local = _outcome_store_local_dir(root)
    file = local / '.gitignore'
    try:
        local.mkdir(parents=True, exist_ok=True)
        have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
        if OUTCOME_STORE_LOCAL_IGNORE in have:
            return False
        file.write_text(OUTCOME_STORE_LOCAL_IGNORE + '\n', encoding='utf-8')
        return True
    except OSError:
        return False



def outcome_base_observe(state: dict, session: str = '', ts=None) -> dict:
    """Append one observation stamp to a memory record's local-state ledger; returns the state.

    Search: observation ledger of a memory record, stamp a seen intent, memory draft spread over
    sessions and days.

    Every writer that sees the intent (a find captured into the draft, a stated outcome, a retro
    signal, a `--note` confirm) calls this under the intent's lock: the ledger is how the decisions
    report knows an intent recurs ACROSS sessions or days — the maturity law for a create candidate
    (occ at least 3 AND sessions or days at least 2). Entries are `[stamp, session]`, oldest first;
    an episode repeating within one session and one local day refreshes the last entry instead of
    growing the ledger (a person's ten finds today are one observation, not ten); the cap drops
    the oldest. Failure-soft on every shape: a broken ledger is rebuilt, never raised from a hook.
    """
    try:
        stamp = float(time.time() if ts is None else ts)
    except (TypeError, ValueError):
        return state
    if stamp <= 0:
        return state

    def usable(value) -> bool:
        try:
            return float(value) > 0
        except (TypeError, ValueError):
            return False

    sid = str(session or '').strip()[:OUTCOME_OBS_SESSION_MAX]
    raw = state.get('obs')
    obs = [[float(one[0]), str(one[1] or '')] for one in raw
           if isinstance(one, (list, tuple)) and len(one) >= 2
           and usable(one[0])] if isinstance(raw, list) else []
    day = time.strftime('%Y-%m-%d', time.localtime(stamp))
    if obs and time.strftime('%Y-%m-%d', time.localtime(obs[-1][0])) == day and obs[-1][1] == sid:
        obs[-1] = [stamp, sid]
    else:
        obs.append([stamp, sid])
    state['obs'] = obs[-OUTCOME_OBS_MAX:]
    return state


def outcome_base_draft_explicit(root, query: str, record, source='stated', session='',
                                signal: bool = False) -> str:
    """Record an explicit draft (a stated outcome, a retro signal) — finalized at once.

    Search: record an explicit outcome draft, retro draft, solver stated outcome, stated
    main-session trusted at once, retro statement stays a signal.

    The draft is final by construction (it was said, not inferred): a MAIN-SESSION statement
    (`source='stated'`) is trusted at its first finalization (`OUTCOME_DRAFT_PROMOTE_STATED`, the
    lint checks the write) — an inference built by `outcome_draft_refresh` is not, it must repeat
    (`OUTCOME_DRAFT_PROMOTE`). A restated correction of the same intent replaces the trusted
    record; drift, a `--note` edit over it and the dashboard forget remain the ways back.

    `source='retro'` (or `signal=True`) marks decisions material, not an answer: every RETRO-sourced
    entry — `searched_not_found` AND `hand_written` alike — records with the `signal` mark and never
    promotes to the trusted store by itself, however clean it lints (lead's law 21.12.2026, from a
    card's retro whose `hand_written` query was a code identifier and still committed). Its repeats
    still count for the decisions' create feed; only a `--note` confirmation, a main-session
    statement or real-search repeats commit the intent.
    `session` — the owning session the statement belongs to (a card's id when the retro feed
    hands a card's answer): the draft is shown only under that session, so a card-born statement
    never blocks the orchestrator's Stop hook (item 3). Empty — keep the stored session, or none.
    Returns the intent id, or '' when the store could not be written.
    """
    intent = outcome_base_intent_id(query)
    record = OutcomeRecord.from_dict(record).to_dict()
    now = time.time()
    signal = signal or source in OUTCOME_RETRO_SIGNAL_SOURCES
    try:
        with outcome_base_store_lock(root, intent):
            state = outcome_base_store_local_load(root, intent) or {}
            queries = list(dict.fromkeys((state.get('queries') or []) + [query]))
            state.update({'intent': intent, 'query': query, 'record': record,
                          'sig': _outcome_draft_sig(record), 'find_t': now,
                          'session': session or state.get('session') or '', 'worked': True, 'final': True,
                          'shown': False, 'source': source,
                          'queries': queries[:OUTCOME_QUERIES_MAX], 't': now})
            if signal:
                state['signal'] = True           # a restatement of the same intent keeps the mark:
            else:                                # a fresh statement must not inherit a signal's ban
                state.pop('signal', None)
            outcome_base_observe(state, session=state.get('session') or '', ts=now)
            event_kind = _outcome_draft_settle(root, intent, state) or 'memory.draft'
            outcome_base_store_local_save(root, intent, state)
    except OSError:
        return ''
    _outcome_draft_journal(event_kind, intent, query, record, root)
    return intent


def outcome_base_confirm(intent, tool, root=None, query: str = '', worked: bool = True,
                         session: str = '', source: str = 'confirmed') -> str:
    """Confirm a later tool run for a searched_not_found intent — the draft becomes trusted kind tool.

    Search: confirm a searched_not_found tool, outcome confirm interface, promote draft from a real
    tool run, agent reranker chosen capture, no human note needed

    The producer seam for the agent-as-reranker capture (and for a retro line that already names
    the solving tool): `intent` may be an intent id or a query wording, `tool` a module address or
    a full invocation (`cct ...` / `python -m ...`). The existing draft (or trusted record) is
    re-shaped to kind `tool`, its Do set to the confirmed invocation, its signal ban spent, and
    settled through the normal settle law with source `confirmed` — or `chosen` for the
    agent-as-reranker pick (including a later `used_after_pick` link), which keeps that
    provenance while using the same confirm path
    (trusted at once, lint-checked, and a correction replaces a differing trusted record). Worked
    False records the tool draft but cannot promote. Returns the intent id, or '' when there was
    no store or nothing to confirm.
    """
    text = str(intent or '').strip()
    tool_text = str(tool or '').strip()
    if not text or not tool_text:
        return ''
    intent_id = text if re.fullmatch(r'[0-9a-f]{16}', text) else outcome_base_intent_id(text)
    q = str(query or '').strip() or ('' if re.fullmatch(r'[0-9a-f]{16}', text) else text)
    dirs = outcome_base_store_dirs(root)
    if dirs is None:
        return ''
    root = dirs[0]
    if ' ' in tool_text or tool_text.startswith(('cct ', 'python ', 'python3 ', '/', './')):
        do = outcome_base_placeholders(tool_text)
    else:
        do = outcome_base_placeholders(f'cct {tool_text}')
    if not do:
        return ''
    now = time.time()
    src = source if source in ('confirmed', 'chosen') else 'confirmed'
    try:
        with outcome_base_store_lock(root, intent_id):
            state = outcome_base_store_local_load(root, intent_id) or {}
            base = state.get('record') or outcome_base_store_trusted_one(root, intent_id) or {}
            if not q:
                q = str(state.get('query') or (base.get('queries') or [''])[0] or '')
            record = OutcomeRecord.from_dict(base)
            if not record.outcome:
                record.outcome = outcome_base_phrase(q or tool_text)
            record.kind = 'tool'
            record.do = [do]
            if q:
                record.queries = list(dict.fromkeys(list(record.queries) + [q]))
            data = record.to_dict()
            queries = list(dict.fromkeys((state.get('queries') or []) + ([q] if q else [])))
            state.update({'intent': intent_id, 'query': q or record.outcome, 'record': data,
                          'sig': _outcome_draft_sig(data), 'find_t': state.get('find_t') or now,
                          'worked': bool(worked), 'final': True, 'shown': state.get('shown', False),
                          'source': src, 'queries': queries[:OUTCOME_QUERIES_MAX], 't': now})
            if session:
                state['session'] = session
            state.pop('signal', None)             # a real tool run spent the not-found signal
            outcome_base_observe(state, session=state.get('session') or '', ts=now)
            event_kind = _outcome_draft_settle(root, intent_id, state)
            if not event_kind and not outcome_base_store_trusted_one(root, intent_id):
                event_kind = 'memory.draft'
            outcome_base_store_local_save(root, intent_id, state)
    except OSError:
        return ''
    if event_kind:
        _outcome_draft_journal(event_kind, intent_id, q or record.outcome, data, root)
    return intent_id


# ── implementation details ──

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
    """The catalog module addresses of the given bases (default: tool_find's own roots + layer).

    A base that already carries its scanned `records` answers from them — the
    stale-tools check no longer re-calls `tool_catalog` for every query of one
    process. The module set is cached on the identity and length of those
    record lists; a fresh scan list is a new identity and rebuilds.
    """
    from clacoto.tool_.tool_catalog import tool_catalog, tool_catalog_module_name
    from clacoto.tool_.tool_find_roots import tool_find_roots as _roots

    if roots is None:
        roots = _roots(None)[0]
    if all(isinstance(one, dict) and isinstance(one.get('records'), list) for one in roots):
        key = tuple((str(one.get('base', '')), id(one['records']), len(one['records']),
                     one.get('package', '')) for one in roots)
        cached = _CATALOG_MODULES_CACHE.get(key)
        if cached is not None:
            return set(cached[0])
        pairs = [(one['records'], one.get('package', '')) for one in roots]
    else:
        pairs = []
        for one in roots:
            if isinstance(one, dict):
                pairs.append((tool_catalog(one.get('base', ''), one.get('package', '')),
                              one.get('package', '')))
            else:
                pairs.append((tool_catalog(one, ''), ''))
    modules = set()
    for records, package in pairs:
        for record in records:
            where = record.get('where') or ''
            if not where.endswith('.py'):
                continue
            name = tool_catalog_module_name(where, package)
            modules.add(name)
            for prefix in ('clacoto.', 'clacoto_tools.'):
                if name.startswith(prefix):
                    modules.add(name[len(prefix):])
    if all(isinstance(one, dict) and isinstance(one.get('records'), list) for one in roots):
        # The lists are kept: an address of a freed list could come back as another one's.
        _CATALOG_MODULES_CACHE[key] = (set(modules), [one['records'] for one in roots])
        while len(_CATALOG_MODULES_CACHE) > 4:
            _CATALOG_MODULES_CACHE.pop(next(iter(_CATALOG_MODULES_CACHE)))
    return set(modules)

def _outcome_module_known(token: str, modules: set) -> bool:
    """Whether a Do step's module token names a catalog module (the clacoto. prefix folds)."""
    token = token.strip()
    for prefix in ('clacoto.', 'clacoto_tools.'):
        if token.startswith(prefix):
            token = token[len(prefix):]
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

def _outcome_store_local_dir(root) -> Path:
    """The machine-local half of the store: `.clacoto/memory/local/`."""
    return outcome_base_store_folder(root) / OUTCOME_STORE_LOCAL

def _outcome_store_local_path(root, intent: str) -> Path:
    """The local state file of one intent (or the watermark)."""
    return _outcome_store_local_dir(root) / f'{intent}.json'

def _outcome_store_atomic(path: Path, text: str) -> bool:
    """Write text atomically: a temp sibling, then os.replace; failure-soft (False on OSError)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, path)
        return True
    except OSError:
        return False

def _outcome_draft_settle(root, intent: str, state: dict) -> str:
    """Finalize a draft: count repeats, promote it once proven, demote on drift.

    Proof depends on the source: a STATED draft (`OUTCOME_DRAFT_STATED_SOURCES` — the solver's own
    main-session words, final and worked by construction) is trusted at its first finalization, and
    a restated correction replaces the trusted record directly; an inferred draft must repeat
    identically (`OUTCOME_DRAFT_PROMOTE`). All three paths lint first — a STOP keeps the draft,
    never writes.

    Three floors stand under the proof (lead's law 21.12.2026, from stray records a card's retro
    pushed into a consumer's committed memory): a SIGNAL draft — anything whose provenance is the
    retro block (`OUTCOME_RETRO_SIGNAL_SOURCES`) or a not-found statement, both marked
    `signal` — never enters the trusted store by itself, by any bar: a retro entry is decisions
    material, its repeats still count for the create feed; a record with no content
    (`answer-only`/`own-code` with empty Do and Look — the raw query re-cased) is uncommittable
    (`OUTCOME_DRAFT_EMPTY_KINDS`); and a query that is not a natural-language need — identifier-
    or path-shaped (`OUTCOME_NEED_CODE_SHAPED`) — never commits by an automatic bar either.
    The human paths are untouched: a `--note` confirmation commits through `outcome_draft_note`,
    the dashboard forgets by id.

    Returns the journal kind to emit ('memory.trusted' / 'memory.demoted') or '' — the caller
    journals once.
    """
    sig = state.get('sig') or ''
    if state.get('last_sig') == sig:
        state['repeats'] = int(state.get('repeats') or 0) + 1
    else:
        state['repeats'] = 1
    state['last_sig'] = sig
    state['last'] = ((state.get('last') or []) + [sig])[-OUTCOME_DRAFT_LAST:]
    if state.get('signal') or state.get('source') in OUTCOME_RETRO_SIGNAL_SOURCES:
        return ''                             # a retro-sourced or not-found statement: repeats for
        # the decisions feed only — never the trusted store by itself (21.12.2026), not promoted,
        # and never a drift voice against a real record
    stated = (state.get('source') in OUTCOME_DRAFT_STATED_SOURCES
              or state.get('source') in OUTCOME_DRAFT_CONFIRMED_SOURCES)
    trusted = outcome_base_store_trusted_one(root, intent)
    if trusted is not None:
        tsig = _outcome_draft_sig(trusted)
        last = state.get('last') or []
        if len(last) >= OUTCOME_DRAFT_LAST and all(s != tsig for s in last):
            outcome_base_store_trusted_drop(root, intent)
            state['repeats'] = 1
            state.pop('trust', None)
            return 'memory.demoted'
        if stated and sig and sig != tsig and state.get('worked'):
            record = state.get('record') or {}                  # the solver corrected their statement
            stops = [f for f in outcome_base_lint(record, root=root) if f['level'] == 'stop']
            if not stops and _outcome_draft_committable(record, state.get('query') or '') \
                    and outcome_base_store_trusted_save(root, intent, record):
                state['trust'] = ('confirmed'
                                  if state.get('source') in OUTCOME_DRAFT_CONFIRMED_SOURCES
                                  else 'stated')
                return 'memory.trusted'
            return ''
        return ''
    need = OUTCOME_DRAFT_PROMOTE_STATED if stated else OUTCOME_DRAFT_PROMOTE
    if state.get('worked') and int(state.get('repeats') or 0) >= need:
        record = state.get('record') or {}
        stops = [f for f in outcome_base_lint(record, root=root) if f['level'] == 'stop']
        if not stops and _outcome_draft_committable(record, state.get('query') or '') \
                and outcome_base_store_trusted_save(root, intent, record):
            state['trust'] = ('confirmed'
                              if state.get('source') in OUTCOME_DRAFT_CONFIRMED_SOURCES
                              else ('stated' if stated else 'repeats'))  # the page tells an assertion from an inference
            return 'memory.trusted'
    return ''

def _outcome_draft_committable(record, query: str = '') -> bool:
    """Whether a settle may commit this record at all: an empty claim or a code-shaped query states nothing.

    Search: empty answer-only record never becomes trusted, own-code draft without content stays
    local, what must a record hold to commit, identifier path query refused

    Two floors, both lead's law 21.12.2026. First the QUERY: a wording carrying an underscore, a
    slash or a letter-dot-letter (`_is_auth_401`, `logs_auth._HTTP_401_RE`, `src/x.py`) is an
    identifier or a path, not a natural-language need — a record under it never earns trust by an
    automatic bar. Then the CONTENT: `answer-only` / `own-code` with no Do and no Look lines is the
    raw query re-cased — an answer only in name, the shape a failed `searched_not_found` statement
    leaves behind. Either way the draft stays machine-local (the decisions' create feed still reads
    its repeats); every other record shape is committable, and a human `--note` confirmation is the
    solver's own word and bypasses the settle law entirely (its path never comes through here).
    """
    data = record.to_dict() if isinstance(record, OutcomeRecord) else dict(record or {})
    words = str(query or (data.get('queries') or [''])[0]).strip()
    if words and OUTCOME_NEED_CODE_SHAPED.search(words):
        return False
    if str(data.get('kind') or '') not in OUTCOME_DRAFT_EMPTY_KINDS:
        return True
    return any(str(x).strip() for x in (data.get('do') or [])) \
        or any(str(x).strip() for x in (data.get('look') or []))

def _outcome_draft_sig(record) -> str:
    """The pattern signature of a record (the query keys excluded — they grow, the pattern repeats)."""
    data = OutcomeRecord.from_dict(record).to_dict()
    data.pop('queries', None)
    return hashlib.sha1(json.dumps(data, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:16]

def _outcome_draft_journal(kind: str, intent: str, query: str, record: dict, root=None) -> None:
    """One memory lifecycle event to the unified journal — failure-soft, never throws.

    The event carries the store's own project and folder at write time: the stats collector
    attributes a draft by its envelope, never by the process cwd a hook happened to run in.
    """
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append
    project, cwd = '', ''
    if root is not None:
        try:
            cwd = os.path.realpath(os.path.expanduser(str(root)))
            project = os.path.basename(cwd.rstrip(os.sep))
        except (OSError, TypeError, ValueError):
            project, cwd = '', ''
    if project in ('.', os.sep):
        project = ''
    clacoto_journal_append(kind, {'intent': intent, 'query': query,
                                  'outcome_kind': record.get('kind', ''),
                                  'outcome': record.get('outcome', '')},
                           project=project, cwd=cwd)


# In-process repeats of the store reads, guarded by content stamps (mtime+size
# of the files, the stamp of `.clacoto/` itself) — a query re-uses the last
# read while nothing under it changed; a write moves the stamps and re-reads.
# Kept at the end of the file so the caches add no line shift to the records
# above them (a record's `line` is part of a search answer).
_STORE_DIRS_CACHE: dict[str, tuple] = {}
_TRUSTED_LOAD_CACHE: dict[str, tuple] = {}
_CATALOG_MODULES_CACHE: dict[tuple, tuple] = {}
