"""The one retro contract of the tool loop: the instruction, the block shape and its parser.

Search: retro contract, subagent retro block, fenced retro instruction, retro parser, retro content hash.
Documentation: clacoto_retro

A subagent answer may end with a fenced ```retro block carrying the evidence the main agent needs
to spot missing tools and friction. Three things are ONE module so the sender and the receiver never
drift:

* `CLACOTO_RETRO_ASK` — the instruction appended to a subagent task (the OUT side);
* `clacoto_retro_extract` / `clacoto_retro_normalize` / `clacoto_retro_parse` — the block reader
  (the IN side);
* `clacoto_retro_hash` — the canonical content hash a repeated delivery is deduplicated by.

The five keys keep the shape that already existed (`searched_not_found`, `hand_written`,
`hook_blocks`, `time_sinks`, `suggestions`): a missing key becomes an empty list, a wrong type is
coerced, and an empty object is a valid retro with nothing to report. The old `gate_blocks` key
(and its entry field `gate`) is accepted on input too — old answers and old stored rows keep it.
A retro block is decision SIGNAL material, never a trusted committed record — the receiver stores
it as a signal record.
"""
import hashlib
import json
import os
import re
import time
from pathlib import Path

from clacoto_tools.config_.config_retro import (CONFIG_RETRO_CHANNEL_FIELD, CONFIG_RETRO_OUT_ENV,
                                             config_retro_channel_match, config_retro_channels_error,
                                             config_retro_channels_get)

# The keys of a retro object, in the order the instruction shows them.
CLACOTO_RETRO_KEYS = ('searched_not_found', 'hand_written', 'hook_blocks', 'time_sinks',
                      'suggestions')
# The instruction a subagent receives at the tail of its task. The block sits after the answer's
# details, so a short SUMMARY stays short.
CLACOTO_RETRO_ASK = (
    'RETROSPECTIVE — a short JSON block that helps the orchestrator spot missing tools and '
    'friction. End your final answer with a fenced code block labelled `retro` holding one JSON '
    'object. Place it AFTER the details; it is not part of the SUMMARY. Write it in English, keep '
    'it short, empty lists are fine:\n'
    '```retro\n'
    '{\n'
    '  "searched_not_found": [{"query": "the tool or data you looked for", '
    '"what_i_did_instead": "what you did instead", '
    '"proposed": {"name": "the tool name you would give it", "namespace": "the folder of the '
    'nearest tool you found", "scope": "layer|project"}}],\n'
    '  "hand_written": [{"what": "a helper you wrote by hand", "where": "file or command", '
    '"reusable": true, "proposed": {"name": "the tool name it should have been"}}],\n'
    '  "hook_blocks": [{"hook": "the hook or check that blocked you", "why": "why it blocked", '
    '"resolved": "how you resolved it"}],\n'
    '  "time_sinks": [{"what": "what ate the time", "minutes": 10}],\n'
    '  "suggestions": ["what would make the next round faster"]\n'
    '}\n'
    '```\n'
    'searched_not_found — tools or data you searched for and did not find; give each `query` as '
    'the LITERAL `cct find` query you ran — the project answer memory keys the entry on it, so '
    'the wording is what makes the intent match. hand_written — helpers '
    'you wrote yourself this round (say whether they are reusable). proposed — optional, for both: '
    'the name you would give the missing tool (`<topic>_<matter>`, the shape of docs/guide/project_tools.md §2); '
    'the layer validates it and derives one where it fails. hook_blocks — hooks or checks '
    'that blocked you. time_sinks — what cost time, roughly how many minutes. suggestions — ideas '
    'for the next round.')


def clacoto_retro_instruction(leading: str = '\n\n') -> str:
    """The contract text a subagent gets; `leading` keeps the caller's paragraph gap.

    Search: retro instruction text, append retro contract to a subagent prompt.
    """
    return f'{leading}{CLACOTO_RETRO_ASK}'


def clacoto_retro_out_instruction(leading: str = '\n\n') -> str:
    """The OUT instruction the core hook put on this shell call's environment, or ''.

    A shell channel cannot have its task rewritten safely, so the PreToolUse hook prefixes the
    command with `CLACOTO_RETRO_OUT=<contract>`; the receiving program appends the value through
    this public call (the plugin names no contract text of its own).

    Search: retro OUT instruction from env, append the contract to a shell-dispatched task.
    """
    text = os.environ.get(CONFIG_RETRO_OUT_ENV, '')
    return f'{leading}{text}' if text else ''


def clacoto_retro_extract(text) -> str | None:
    """The content of the first ```retro fenced block in an answer; None — there is none.

    Tolerant of the opening fence with or without a newline after the label, and of a truncated
    answer (an opening fence with no closing one — the rest of the text is the block). The label
    is exactly `retro`: `retrospective` and other neighbours do not match.

    Search: extract the retro block from an answer, fenced retro json content.
    """
    if not text:
        return None
    match = re.search(r'```retro\b[^\S\n]*\n?(.*?)```', str(text), re.DOTALL)
    if match is None:
        match = re.search(r'```retro\b[^\S\n]*\n?(.*)', str(text), re.DOTALL)
    if match is None:
        return None
    return match.group(1).strip() or None


def clacoto_retro_normalize(block_text) -> dict | None:
    """A retro block's text to a normalized dict; None — broken or not a JSON object.

    The schema is fixed (see `CLACOTO_RETRO_ASK`); a missing key becomes an empty list, a wrong
    type is coerced. An empty object `{}` is a valid retro (all lists empty), not a break.

    Search: normalize a retro block to the schema, retro json dict coercion.
    """
    data = _clacoto_retro_json(block_text)
    if not isinstance(data, dict):
        return None

    def entries(key):
        value = data.get(key)
        return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []

    def hook_entries():
        """The block entries under either key — new `hook_blocks` or old `gate_blocks`."""
        return entries('hook_blocks') + entries('gate_blocks')

    def text_of(item, key):
        return str(item.get(key) or '').strip()

    def proposed_of(item):
        """The card's optional name for the missing tool, kept in shape or dropped."""
        proposed = item.get('proposed')
        if not isinstance(proposed, dict):
            return {}
        name = text_of(proposed, 'name')
        if not name:
            return {}
        scope = proposed.get('scope')
        if isinstance(scope, dict):
            scope = scope.get('kind') or ''          # the `{kind, name}` form is accepted too
        return {'proposed': {'name': name, 'namespace': text_of(proposed, 'namespace'),
                             'scope': str(scope or '').strip()}}

    raw_suggestions = data.get('suggestions')
    clean_suggestions = ([str(item).strip() for item in raw_suggestions if str(item or '').strip()]
                         if isinstance(raw_suggestions, list) else [])
    return {
        'searched_not_found': [
            {'query': text_of(item, 'query'),
             'what_i_did_instead': text_of(item, 'what_i_did_instead'),
             **proposed_of(item)}
            for item in entries('searched_not_found')],
        'hand_written': [
            {'what': text_of(item, 'what'), 'where': text_of(item, 'where'),
             'reusable': bool(item.get('reusable')), **proposed_of(item)}
            for item in entries('hand_written')],
        'hook_blocks': [
            {'hook': text_of(item, 'hook') or text_of(item, 'gate'),
             'why': text_of(item, 'why'),
             'resolved': text_of(item, 'resolved')}
            for item in hook_entries()],
        'time_sinks': [
            {'what': text_of(item, 'what'), 'minutes': _clacoto_retro_minutes(item.get('minutes'))}
            for item in entries('time_sinks')],
        'suggestions': clean_suggestions,
    }


def clacoto_retro_parse(text) -> dict | None:
    """The first retro block in an answer, extracted and normalized; None — no usable block.

    Search: parse the retro block from an answer, retro contract reader.
    """
    block = clacoto_retro_extract(text)
    return clacoto_retro_normalize(block) if block is not None else None


def clacoto_retro_hash(normalized: dict) -> str:
    """The canonical content hash of a normalized retro — the dedupe key of an ingesting hook.

    Search: retro content hash, dedupe key for a retro block, canonical retro JSON hash.
    """
    payload = json.dumps(normalized if isinstance(normalized, dict) else {},
                         sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


# The resolved channel list is read once per tool call by the retro classifier; the same
# settings file and plugin registry stay in force for a whole transcript scan, so the resolution
# (settings parse, entry-point discovery, sidecar reads) is memoized briefly. The key carries the
# function identities so tests that monkeypatch a source see their own answer immediately.
_CLACOTO_RETRO_CHANNELS_CACHE = {}
_CLACOTO_RETRO_CHANNELS_TTL = 60.0


def _plugin_registry_path() -> Path:
    """The installed-plugins registry path the extension discovery reads."""
    from clacoto.clacoto.clacoto_extensions import CLAUDE_SETTINGS_DIR_ENV  # noqa: PLC0415
    base = os.environ.get(CLAUDE_SETTINGS_DIR_ENV) or os.path.join(os.path.expanduser('~'), '.claude')
    return Path(base) / 'plugins' / 'installed_plugins.json'


def _settings_path() -> Path:
    """The settings file path, mirroring `config_setting_path` without naming it on the face."""
    from clacoto_tools.config_.config_setting import CLACOTO_SETTINGS_FILE_ENV  # noqa: PLC0415
    override = str(os.environ.get(CLACOTO_SETTINGS_FILE_ENV, '') or '').strip()
    if override:
        return Path(os.path.expandvars(os.path.expanduser(override)))
    return Path(os.path.expanduser('~/.config/clacoto/settings.json'))


def _clacoto_retro_channels_signature() -> tuple:
    """The cache key of the resolved channels: sources, file stamps and monkeypatched identities."""
    from clacoto.clacoto import clacoto_extensions as _extensions  # noqa: PLC0415
    from clacoto.clacoto import clacoto_stats_sections as _sections  # noqa: PLC0415
    from clacoto_tools.config_ import config_setting as _config_setting  # noqa: PLC0415
    stamps = []
    for path in (_settings_path(), _plugin_registry_path()):
        try:
            stat = path.stat()
            stamps.append((str(path), stat.st_mtime_ns, stat.st_size))
        except OSError:
            stamps.append((str(path), None, None))
    return (
        id(config_retro_channels_get),
        id(_clacoto_retro_extension_channels),
        id(_config_setting.config_setting_get),
        id(_extensions.clacoto_extensions),
        id(_sections._plugin_retro_channels),
        id(_sections._plugin_sidecars),
        tuple(stamps),
    )


def _clacoto_retro_channels_get() -> list:
    """The owner's configured channels followed by extension-declared channels.

    The owner's `retro.channels` rows come first; an extension row with a duplicate name loses.
    Extension rows come from the `clacoto.extensions` registrations and the installed plugins'
    sidecar, so a plugin starts catching its answers without a Settings edit. Resolution is
    memoized briefly: the weekly transcript scan asks this once per shell tool use.
    """
    signature = _clacoto_retro_channels_signature()
    now = time.monotonic()
    cached = _CLACOTO_RETRO_CHANNELS_CACHE.get('entry')
    if cached and cached['signature'] == signature \
            and now - cached['at'] < _CLACOTO_RETRO_CHANNELS_TTL:
        return list(cached['rows'])
    rows = list(config_retro_channels_get())
    seen = {row['name'] for row in rows}
    for channel in _clacoto_retro_extension_channels():
        norm = _clacoto_retro_channel_row(channel, f'channel {len(rows) + 1}')
        if norm is None or norm['name'] in seen:
            continue
        rows.append(norm)
        seen.add(norm['name'])
    _CLACOTO_RETRO_CHANNELS_CACHE['entry'] = {'signature': signature, 'rows': rows, 'at': now}
    return list(rows)


def _clacoto_retro_channel_command_match(command: str, tool: str = 'Bash', channels=None,
                                        direction: str = '') -> bool:
    """Whether a shell command belongs to an owner or extension retro channel.

    `channels` is an already-resolved channel list for callers scanning many commands at once
    (a transcript scan resolves the sources once, not once per command); None resolves now.
    `direction` '' matches either side of a channel (out and in); `'out'` or `'in'` matches
    only that side — a caller that tells work handed to a card apart from its status looked
    at matches the out side only.
    """
    text = str(command or '')
    if not text:
        return False
    directions = (direction,) if direction in ('out', 'in') else ('out', 'in')
    rows = _clacoto_retro_channels_get() if channels is None else channels
    for channel in rows:
        if str(channel.get('tool') or '').lower() != str(tool or '').lower():
            continue
        if any(config_retro_channel_match(channel, one, tool, text) for one in directions):
            return True
    return False


def _clacoto_retro_channel_row(channel, fallback_name: str) -> dict | None:
    """One well-formed extension channel row normalized; a malformed row drops."""
    if not isinstance(channel, dict) or config_retro_channels_error([channel]):
        return None
    return {
        'name': str(channel.get('name') or fallback_name),
        'tool': str(channel.get('tool') or '').strip(),
        'out': str(channel.get('out') or ''),
        'in': str(channel.get('in') or ''),
        'out_field': str(channel.get('out_field') or CONFIG_RETRO_CHANNEL_FIELD).strip(),
    }


def _clacoto_retro_extension_channels() -> list:
    """Channels declared by installed extensions in both install modes, failure-soft."""
    rows = []
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_extensions
        for extension in clacoto_extensions():
            rows.extend(extension.get('retro_channels') or [])
    except Exception:  # noqa: BLE001 — pip discovery is one optional source
        pass
    try:
        from clacoto.clacoto.clacoto_stats_sections import _plugin_retro_channels
        rows.extend(_plugin_retro_channels())
    except Exception:  # noqa: BLE001 — no plugin mode here (a wheel ships no clacoto_tools.path)
        pass
    return rows


def _clacoto_retro_json(text):
    """Parse a JSON object out of block text; None — not parseable. Tolerant of surrounding
    prose: the first `{` starts the object, its matching `}` (brace balance) ends it."""
    if not text:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        pass
    start = str(text).find('{')
    if start < 0:
        return None
    depth = 0
    for index in range(start, len(str(text))):
        char = str(text)[index]
        if char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(str(text)[start:index + 1])
                except ValueError:
                    return None
    return None


def _clacoto_retro_minutes(value) -> int:
    """A `time_sinks` minutes value as a whole minute count; junk becomes 0."""
    try:
        return max(0, int(round(float(value))))
    except (TypeError, ValueError):
        return 0
