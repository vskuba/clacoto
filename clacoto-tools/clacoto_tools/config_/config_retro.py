"""Settings data of the subagent retro channels and the tool-loop creation hook.

Search: retro channels setting, subagent channel patterns, quiet hours setting, loop thresholds,
Documentation: config_setting
configured retro channels, validate channel regex.

The contract itself lives in the core (`clacoto/clacoto_retro.py`): this universal floor only
owns the settings shape, the pattern validation and the reader every consumer asks. A channel is
data, never a name in the base code: the default is the native Agent tool, and the owner adds
other tools with a regular expression for the outgoing command and one for the incoming command
or answer path. The base never names a subagent system. Extension channels are merged with this
owner list by the core retro reader (the core's `clacoto_retro`).

    retro.channels = [{"name": "native", "tool": "Agent", "out": "", "in": "",
                       "out_field": "prompt"}]

`out` is a regular expression over the OUT command (for a Bash channel) or the task field; `in`
is a regular expression over the IN command or the answer path. An empty expression matches every
call of that tool. `out_field` names the tool input the contract is appended to for a non-shell
tool; a shell channel receives the contract through the command's environment (`CLACOTO_RETRO_OUT`).
"""
import json
import re
import time

from clacoto_tools.config_.config_setting import config_setting_get

# The channel list when the setting is fresh: the native Agent tool only. The base names no
# deeper subagent system; another system is a row the owner writes into retro.channels, or an
# extension channel merged by the core retro reader.
CONFIG_RETRO_CHANNEL_KEY = 'retro.channels'
CONFIG_RETRO_CHANNEL_DEFAULT = (
    {'name': 'native', 'tool': 'Agent', 'out': '', 'in': '', 'out_field': 'prompt'},
)
# The field of a non-shell tool input that carries the task text when the channel does not name one.
CONFIG_RETRO_CHANNEL_FIELD = 'prompt'
# The environment assignment prefix the OUT hook puts on a configured shell command; the
# receiving program appends its value to the task prompt.
CONFIG_RETRO_OUT_ENV = 'CLACOTO_RETRO_OUT'
# The quiet-hours spelling: one local interval `HH:MM-HH:MM`, possibly across midnight.
CONFIG_RETRO_QUIET_RE = re.compile(r'^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-4]):([0-5]\d)$')


def config_retro_channels_error(value, all_values=None) -> str:
    """Why a `retro.channels` value is refused, or '' when every channel is well formed.

    Search: validate retro channels, channel regex validation, bad channel pattern message.
    """
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return 'the channel list must be JSON'
    if not isinstance(value, list):
        return 'the channel list must be a JSON array'
    seen = set()
    for index, channel in enumerate(value):
        where = f'channel {index + 1}'
        if not isinstance(channel, dict):
            return f'{where}: an object expected'
        name = str(channel.get('name') or '')
        tool = str(channel.get('tool') or '').strip()
        if not tool:
            return f'{where}: tool is required'
        if name:
            if name in seen:
                return f'{where}: duplicate name {name!r}'
            seen.add(name)
        for direction in ('out', 'in'):
            pattern = channel.get(direction, '')
            if not isinstance(pattern, str):
                return f'{where}: {direction} must be a regular expression string'
            if pattern:
                try:
                    re.compile(pattern)
                except re.error as err:
                    return f'{where}: {direction} is not a valid regular expression: {err}'
        field = channel.get('out_field', CONFIG_RETRO_CHANNEL_FIELD)
        if not isinstance(field, str) or not field.strip():
            return f'{where}: out_field must be a non-empty field name'
    return ''


def config_retro_quiet_error(value, all_values=None) -> str:
    """Why a `loop.quiet_hours` value is refused: empty or one `HH:MM-HH:MM` interval.

    Search: validate quiet hours setting, quiet interval setting error.
    """
    if value is None or value == '':
        return ''
    if not isinstance(value, str) or not CONFIG_RETRO_QUIET_RE.match(value.strip()):
        return 'quiet hours must be empty or HH:MM-HH:MM (e.g. 22:00-07:00)'
    start, end = config_retro_quiet_bounds(value)
    if start == end:
        return 'quiet hours must not be an empty interval'
    return ''


def config_retro_channels_get() -> list:
    """The configured channels, normalized: name, tool, out, in and out_field on every row.

    Search: read retro channels setting, normalized channel list, configured subagent channels.
    """
    raw = config_setting_get(CONFIG_RETRO_CHANNEL_KEY)
    rows = raw if isinstance(raw, list) else list(CONFIG_RETRO_CHANNEL_DEFAULT)
    out = []
    for index, channel in enumerate(rows):
        if not isinstance(channel, dict) or not str(channel.get('tool') or '').strip():
            continue
        out.append({
            'name': str(channel.get('name') or f'channel {index + 1}'),
            'tool': str(channel.get('tool') or '').strip(),
            'out': str(channel.get('out') or ''),
            'in': str(channel.get('in') or ''),
            'out_field': str(channel.get('out_field') or CONFIG_RETRO_CHANNEL_FIELD).strip(),
        })
    return out


def config_retro_channel_match(channel: dict, direction: str, tool: str, subject: str) -> bool:
    """Whether one channel watches this tool and subject in the OUT or IN direction.

    Search: channel pattern match, does a subagent channel watch this call, out or in regex.
    """
    if str(channel.get('tool') or '').lower() != str(tool or '').lower():
        return False
    pattern = str(channel.get(direction) or '')
    if not pattern:
        return True
    try:
        return bool(re.search(pattern, str(subject or '')))
    except re.error:
        return False


def config_retro_channel_command_match(command: str, tool: str = 'Bash') -> bool:
    """Whether a shell command belongs to a configured channel (its OUT or IN pattern matches).

    Search: configured channel command match, classify a configured subagent command.
    """
    text = str(command or '')
    if not text:
        return False
    for channel in config_retro_channels_get():
        if str(channel.get('tool') or '').lower() != str(tool or '').lower():
            continue
        if config_retro_channel_match(channel, 'out', tool, text) \
                or config_retro_channel_match(channel, 'in', tool, text):
            return True
    return False


def config_retro_quiet_bounds(value: str) -> tuple:
    """The two minutes-of-day bounds of a quiet interval; (0, 0) for anything unparsable.

    Search: quiet hours bounds, parse a quiet interval, minute of day range.
    """
    match = CONFIG_RETRO_QUIET_RE.match(str(value or '').strip())
    if not match:
        return 0, 0
    return (int(match.group(1)) * 60 + int(match.group(2)),
            int(match.group(3)) * 60 + int(match.group(4)))


def config_retro_quiet_now(now: float = None) -> bool:
    """Whether the current local minute stands inside the configured quiet hours.

    Search: quiet hours now, is the hook silent now, local quiet window check.
    """
    value = config_setting_get('loop.quiet_hours')
    start, end = config_retro_quiet_bounds(str(value) if value is not None else '')
    if start == end:
        return False
    stamp = time.localtime(time.time() if now is None else now)
    minute = stamp.tm_hour * 60 + stamp.tm_min
    if start < end:
        return start <= minute < end
    return minute >= start or minute < end


def config_retro_matured_create(decision: dict) -> bool:
    """Whether a CREATE decision has reached the configured project-tool maturity thresholds.

    Search: create decision maturity, project tool candidate matured, threshold check for create.
    """
    occurrences = int(decision.get('occurrences') or 0)
    sessions = int(decision.get('sessions') or 0)
    days = int(decision.get('days') or 0)
    min_occurrences = int(config_setting_get('loop.create_min_occurrences'))
    min_sessions = int(config_setting_get('loop.create_min_sessions'))
    min_days = int(config_setting_get('loop.create_min_days'))
    return occurrences >= min_occurrences and (sessions >= min_sessions or days >= min_days)


def config_retro_create_chain_days() -> int:
    """The different days a chain must run on to become a `create` decision of its own.

    Search: chain decision days threshold, create chain days setting, repeated chain new tool days.

    A chain that cannot be saved as a recipe has no weight, session or occurrence threshold of
    its own: the days are its threshold, and one session repeating it is enough.
    """
    try:
        return max(1, int(config_setting_get('loop.create_chain_days')))
    except Exception:  # noqa: BLE001 — an undeclared or unreadable setting keeps the declared default
        return 5


def config_retro_universal_thresholds() -> tuple:
    """The universal maturity thresholds, resolved: a universal setting wins, 0 follows create.

    Search: universal maturity thresholds resolve, universal thresholds follow create.
    """
    min_occurrences = int(config_setting_get('loop.universal_min_occurrences'))
    if min_occurrences <= 0:
        min_occurrences = int(config_setting_get('loop.create_min_occurrences'))
    min_sessions = int(config_setting_get('loop.universal_min_sessions'))
    if min_sessions <= 0:
        min_sessions = int(config_setting_get('loop.create_min_sessions'))
    min_days = int(config_setting_get('loop.universal_min_days'))
    if min_days <= 0:
        min_days = int(config_setting_get('loop.create_min_days'))
    return min_occurrences, min_sessions, min_days


def config_retro_matured_universal(decision: dict) -> bool:
    """Whether a CREATE decision has reached the universal-tool maturity thresholds.

    Search: universal decision maturity, universal tool candidate matured, universal thresholds.
    """
    occurrences = int(decision.get('occurrences') or 0)
    sessions = int(decision.get('sessions') or 0)
    days = int(decision.get('days') or 0)
    min_occurrences, min_sessions, min_days = config_retro_universal_thresholds()
    return occurrences >= min_occurrences and (sessions >= min_sessions or days >= min_days)


def config_retro_matured_improve(decision: dict) -> bool:
    """Whether a shown-but-not-used IMPROVE candidate has reached its repetition threshold.

    Search: improve decision maturity, shown not run threshold, improve candidate occurrences.
    """
    occurrences = int(decision.get('occurrences') or 0)
    min_occurrences = int(config_setting_get('loop.improve_min_occurrences'))
    return occurrences >= min_occurrences


def config_retro_archive_days() -> int:
    """Days without a new signal before an active decision is archived.

    Search: archive silent decisions, decision archive window, archive days setting.
    """
    try:
        days = int(config_setting_get('loop.archive_days'))
    except (TypeError, ValueError):
        days = 30
    return max(days, 1)
