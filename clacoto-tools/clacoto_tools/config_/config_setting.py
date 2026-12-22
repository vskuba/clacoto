"""The one settings store of the machine: the registry of knobs and the sparse file behind them.

Search: settings store, one settings file, setting value env precedence, where a setting is stored,
Documentation: config_setting
setting registry, cct settings, change a setting from the dashboard, setting.set journal,
plugin registers a setting, settings extension point.

Every knob of the ecosystem (the base's own, a plugin's) is declared once as a `ConfigSetting` row
and lives in one file — `~/.config/clacoto/settings.json` — the settings page, `cct settings` and
the `setting.set` action all read and write it, and every reader asks the value through
`config_setting_get`. Before this module each knob kept its own corner (slots.json, a page
constant, a bare env read); the same number was owned in two places and drifted.

Precedence is one rule for every key: **env > setting > default**. The env name of a row shadows
the file (a card, a CI job, an old habit); an env value that does not parse is ignored and shown
as `env_invalid`, never silently trusted. A stored value outside the row's bounds is a stored bug,
not a runtime license: reads fall back to the declared default and name it `valid: False`.

The file is sparse — only values that differ from the default are stored, so a fresh machine has
no file at all — and it survives unknown keys: a plugin that was uninstalled leaves its values in
place (the state lists them as `orphaned`), a reinstall finds them again. The schema version rides
in the file; a read of an older schema migrates on the next write and keeps a `settings.json.bak`
of the file it replaces.

Writes are all-or-nothing under a lock: every change is validated against the registry first, a
single refusal cancels the whole request (nothing lands), and the caller's `etag` — the file
version it read — must still stand, or the write is refused as a conflict instead of silently
trampling a change made meanwhile. Each stored value gets a `meta` line (when, who) — the change
log's companion. The journal event `setting.set` is written by the setters that can reach the
journal (the core facade the core's `clacoto_settings`, and the seams that journal through
their channel), so this universal module stays free of the core (rule 2).

The registry is base rows plus the extensions' rows: a plugin registers through the
`clacoto.settings` entry-point group (a callable returning `{'contract': 1, 'tabs': [...],
'settings': [...]}`) or, when installed by path, through the sidecar `.clacoto/settings.json` of
the plugin (the same discovery shape as `stats_sections`). A duplicate key is refused — the first
owner wins — and the base never names a plugin: discovery is by the group alone.

    PYTHONPATH=src:. python -m clacoto_tools.config_.config_setting [list | get KEY | set KEY VALUE | reset KEY]
"""
import argparse
import fcntl
import hashlib
import importlib.metadata
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

# The store file: XDG config (machine-wide, survives a `~/.cache` wipe), `~` expanded at call
# time so a test's temporary home redirects it, the way the journal's `_target` does.
CLACOTO_SETTINGS_FILE = '~/.config/clacoto/settings.json'
# The environment override of the file path (tests point the store at a scratch file).
CLACOTO_SETTINGS_FILE_ENV = 'CLACOTO_SETTINGS_FILE'
# The schema version written into the file; an older one migrates on the next write, with a `.bak`.
CLACOTO_SETTINGS_SCHEMA = 1
# The entry-point group a plugin registers its settings under (the twin of `clacoto.stats_sections`).
CLACOTO_SETTINGS_EXTENSION_GROUP = 'clacoto.settings'
# The sidecar file inside a path-installed plugin, for owners whose package carries no entry point.
CLACOTO_SETTINGS_SIDECAR = 'settings.json'
# The contract version of one extension registration (the same shape the stats sections carry).
CLACOTO_SETTINGS_CONTRACT = 1
# Who a one-time file migration names in the value's meta (the change log reads it honestly).
CLACOTO_SETTINGS_WHO_MIGRATION = 'migration'
# The journal kind one stored change answers with; `tests.slots.set` is the legacy kind the slots
# doorway still writes for one release (the change log merges both kinds).
SETTING_SET_KIND = 'setting.set'
# The kinds a row may declare; validation and the page control key on these.
CONFIG_SETTING_KINDS = ('bool', 'int', 'float', 'enum', 'text', 'json')
# The shape of a key: a lowercase namespace plus at least one lowercase member.
_KEY_SHAPE = re.compile(r'^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$')
# The sidecar walk of path-installed plugins (the dirs the channel ledger already documents).
CLACOTO_SETTINGS_PLUGIN_DIRS = ('~/.claude/plugins/repos',)

# A process memo of the file: (path, mtime_ns, size) -> the parsed document, so a second read of
# an untouched file costs a stat, not a parse (the page asks for the whole state every refresh).
_CACHE: dict = {}
# The extensions' rows, keyed by setting key: `_MANUAL` came through `config_setting_register`
# (kept until re-registered), `_DISCOVERED` through the entry-point/sidecar scan, memoized by
# time (a page refresh must not re-walk plugin metadata on every call). Both are dicts so the
# per-test cache reset of the isolation plugin clears them like any other process memo.
_MANUAL: dict = {}
_DISCOVERED: dict = {}
_DISCOVERED_AT = 0.0
_DISCOVERED_TTL = 60.0


class ConfigSettingError(ValueError):
    """A setting is not declared, or a value does not fit its declaration; the message names the key."""


@dataclass(frozen=True)
class ConfigSetting:
    """One knob as the whole layer sees it: a declaration, never a stored value.

    key: the namespaced id (`memory.similarity`); the first segment is the owner namespace.
    kind: `bool` / `int` / `float` / `enum` / `text` / `json`; it decides parsing, bounds and the page control.
    bounds: the inclusive `(low, high)` pair for numbers; choices: the allowed spellings for `enum`.
    env: the variable that shadows the stored value (its name stands registered in `config_env`).
    tab/group/order: where the settings page shows the row (a plugin's tabs carry its own ids).
    owner: the file that reads the value — the place to ask what the knob does.
    check: an optional cross-field validator, a `module:name` callable `(value, all) -> error`.
    """

    key: str
    label: str
    kind: str
    default: Any
    help: str = ''
    bounds: Optional[tuple] = None
    choices: Optional[tuple] = None
    unit: str = ''
    step: Any = None
    tab: str = ''
    group: str = ''
    order: int = 0
    env: str = ''
    env_invert: bool = False
    owner: str = ''
    restart: bool = False
    since: str = ''
    check: str = ''

    def __post_init__(self):
        if self.kind not in CONFIG_SETTING_KINDS:
            raise ValueError(f'setting {self.key!r}: kind {self.kind!r} is not one of '
                             f'{" ".join(CONFIG_SETTING_KINDS)}')
        if not isinstance(self.key, str) or not _KEY_SHAPE.match(self.key):
            raise ValueError(f'setting key {self.key!r} is not a lowercase dotted name')

    def to_dict(self) -> dict:
        """The plain-data spelling the sidecar files and the page contract carry."""
        return {'key': self.key, 'label': self.label, 'kind': self.kind, 'default': self.default,
                'help': self.help, 'bounds': list(self.bounds) if self.bounds else None,
                'choices': list(self.choices) if self.choices else None, 'unit': self.unit,
                'step': self.step, 'tab': self.tab, 'group': self.group, 'order': self.order,
                'env': self.env, 'env_invert': self.env_invert, 'owner': self.owner,
                'restart': self.restart, 'since': self.since, 'check': self.check}

    @classmethod
    def from_dict(cls, raw: dict) -> 'ConfigSetting':
        """A row out of a sidecar / extension mapping; unknown fields pass by, a bad shape raises."""
        data = raw if isinstance(raw, dict) else {}
        known = {f: data[f] for f in ('key', 'label', 'kind', 'default', 'help', 'unit', 'step',
                                      'tab', 'group', 'order', 'env', 'env_invert', 'owner',
                                      'restart', 'since', 'check') if f in data}
        for name in ('bounds', 'choices'):
            if isinstance(data.get(name), list):
                known[name] = tuple(data[name])
        if 'key' not in known or 'kind' not in known or 'default' not in known:
            raise ConfigSettingError('a setting row needs at least key, kind and default')
        return cls(**known)


# The base rows this store ships with. A row is the ONE place a knob is declared (rule 9); readers
# answer from the registry. These three carry the seams that already existed (proposal §5).
CLACOTO_SETTINGS_BASE: tuple = (
    ConfigSetting(key='memory.similarity', label='Memory match by meaning', kind='float',
                  default=0.70,
                  help='How close a new wording must be, by meaning, for the memory to answer '
                       'it; lower answers more but admits noise.',
                  bounds=(0.50, 0.95), step=0.01, tab='memory', order=10,
                  env='CLACOTO_MEMORY_SIMILARITY', owner='tool_/outcome/outcome_match.py',
                  since='0.1.67'),
    ConfigSetting(key='search.found_min_percent', label='Found floor confidence %', kind='float',
                  default=80.0,
                  help='The top-hit confidence from which a search line reads as found (✓): '
                       'the top weight as a percent of the weight a perfect hit would get for '
                       'this query; from the weak floor up to it the agent reranks numbered '
                       'choices, and the journal, statistics and outcome memory use the same '
                       'floors.',
                  bounds=(0.0, 100.0), step=1.0, tab='memory', group='verdict', order=20,
                  env='CLACOTO_SEARCH_FOUND_MIN_PERCENT', owner='tool_/tool_find_score.py'),
    ConfigSetting(key='search.weak_min_percent', label='Weak band floor confidence %', kind='float',
                  default=50.0,
                  help='The lower edge of the weak band (a yellow ?): from this percent up to the '
                       'found floor the agent reranks the numbered choices; 0 — no weak band, so '
                       'everything below the found floor is a miss.',
                  bounds=(0.0, 100.0), step=1.0, tab='memory', group='verdict', order=30,
                  env='CLACOTO_SEARCH_WEAK_MIN_PERCENT', owner='tool_/tool_find_score.py'),
    ConfigSetting(key='search.ambiguous_margin', label='Ambiguous lead margin', kind='float',
                  default=1.5,
                  help='When the top hit is below this multiple of the runner-up weight, the '
                       'search is ambiguous and the hook lists the top choices instead of one '
                       'answer.',
                  bounds=(0.0, 10.0), step=0.05, tab='memory', group='choices', order=40,
                  env='CLACOTO_SEARCH_AMBIGUOUS_MARGIN', owner='tool_/tool_find_choices.py'),
    ConfigSetting(key='search.choices_k', label='Choices shown', kind='int', default=3,
                  help='How many top candidates the hook lists as numbered choices when the '
                       'search is weak or ambiguous (1 to 10).',
                  bounds=(1, 10), step=1, tab='memory', group='choices', order=50,
                  env='CLACOTO_SEARCH_CHOICES_K', owner='tool_/tool_find_choices.py'),
    ConfigSetting(key='search.choice_link_minutes', label='Choice link window, minutes',
                  kind='int', default=15,
                  help='After a search choice closes as none_fit, how many minutes the same '
                       'session stays open for a later run of an offered candidate to link as '
                       'used after pick; the next find closes it sooner.',
                  bounds=(1, 1440), step=1, unit='min', tab='memory', group='choices',
                  order=60, env='CLACOTO_SEARCH_CHOICE_LINK_MINUTES',
                  owner='tool_/tool_find_choices.py'),
    ConfigSetting(key='search.choice_link_calls', label='Choice link window, tool calls',
                  kind='int', default=5,
                  help='How many observed tool calls after a shown search stay inside its '
                       'choice link window; a later run of an offered candidate inside the '
                       'window links as used after pick.',
                  bounds=(1, 100), step=1, tab='memory', group='choices', order=70,
                  env='CLACOTO_SEARCH_CHOICE_LINK_CALLS', owner='tool_/tool_find_choices.py'),
    ConfigSetting(key='tests.slots', label='Parallel full-suite runs', kind='int', default=2,
                  help='How many FULL-suite runs one machine allows at once; further runs wait '
                       'their turn, and the number never exceeds the core count.',
                  bounds=(1, 64), step=1, tab='tests', order=10,
                  env='CLACOTO_TESTS_SLOTS', owner='tests_/tests_budget.py'),
    ConfigSetting(key='tests.sandbox_keep_failed', label='Kept failed test trees', kind='int',
                  default=3,
                  help='How many newest failed test-sandbox trees the retention sweep keeps on '
                       'every sandboxed run; a tree stays only while the age bound allows it '
                       'too, the rest is removed on the next run.',
                  bounds=(0, 100), step=1, tab='tests', order=20,
                  env='CLACOTO_TESTS_SANDBOX_KEEP', owner='tests_/tests_sandbox.py'),
    ConfigSetting(key='tests.sandbox_keep_max_age_hours', label='Failed test trees live, hours',
                  kind='float', default=24.0,
                  help='Failed test-sandbox trees older than these hours are removed by the '
                       'retention sweep even when the keep cap has room — a cap without an age '
                       'bound keeps failures of the whole past forever.',
                  bounds=(0.0, 720.0), step=1.0, tab='tests', order=30,
                  env='CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS', owner='tests_/tests_sandbox.py'),
    ConfigSetting(key='report.refresh_s', label='Recount and refresh every', kind='int',
                  default=900,
                  help='How often the stats page re-reads itself and the background recount may '
                       'run, in seconds; the env CLACOTO_STATS_REFRESH=0 still only switches '
                       'the background spawn off.',
                  bounds=(300, 7200), step=60, unit='s', tab='report', order=10,
                  env='CLACOTO_STATS_REFRESH', owner='clacoto/clacoto_stats_cache.py'),
    # The dashboard page constructor's server store. The two keys are one family by scope:
    # `dashboard.layout.project` holds the layouts per project and `dashboard.layout.global`
    # the layouts shared by all projects; each value is JSON keyed by page id. The browser
    # keeps only an offline cache; the server rows are the truth, so a layout survives a
    # browser or machine change.
    ConfigSetting(key='dashboard.layout.project', label='Dashboard layout — this project',
                  kind='json', default={},
                  help='Saved page-constructor layouts per project: JSON '
                       '{projects: {<project id>: {pages: {<page id>: layout state}}}}; the '
                       'dashboard reads and writes it through the settings action, '
                       'localStorage is only the offline cache.',
                  tab='report', group='layout', order=20),
    ConfigSetting(key='dashboard.layout.global', label='Dashboard layout — all projects',
                  kind='json', default={},
                  help='Saved page-constructor layouts shared by all projects: JSON '
                       '{pages: {<page id>: layout state}}; the dashboard reads and writes it '
                       'through the settings action, localStorage is only the offline cache.',
                  tab='report', group='layout', order=30),
    # The tool loop: subagent retro channels and the project-tool creation hook. A channel is
    # data, never a name in the base: the default is the native Agent tool, the owner adds
    # other tools and the command/path patterns that recognize their calls.
    ConfigSetting(key='retro.channels', label='Subagent retro channels', kind='json',
                  default=[{'name': 'native', 'tool': 'Agent', 'out': '', 'in': '',
                            'out_field': 'prompt'}],
                  help='Channels the retro contract rides: {tool, out, in} with a regular '
                       'expression for the OUT command and the IN command or answer path; the '
                       'default is the native Agent tool.',
                  tab='retro', group='subagents', order=10,
                  check='config_.config_retro:config_retro_channels_error',
                  owner='clacoto/clacoto_retro.py'),
    ConfigSetting(key='loop.enabled', label='Offer project tools at turn end', kind='bool',
                  default=True,
                  help='The creation hook asks about matured project-scope candidates at the '
                       'end of a turn, at most every loop.ask_every minutes.',
                  tab='retro', group='creation', order=20,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.ask_every', label='Ask at most every', kind='int', default=60,
                  help='Minutes between two creation-hook questions in one project session.',
                  bounds=(1, 1440), step=5, unit='min', tab='retro', group='creation', order=30,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.daily_max', label='Questions per day', kind='int', default=3,
                  help='How many times one project session may be asked in a local day.',
                  bounds=(1, 100), step=1, tab='retro', group='creation', order=40,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.min_weight', label='Minimum candidate weight', kind='float',
                  default=1.0,
                  help='A CREATE candidate must reach this weight before the hook offers it.',
                  bounds=(0.0, 1000.0), step=0.1, tab='retro', group='creation', order=50,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.quiet_hours', label='Quiet hours', kind='text', default='',
                  help='Local hours when the hook stays silent, e.g. 22:00-07:00; empty — no '
                       'quiet window.',
                  tab='retro', group='creation', order=60,
                  check='config_.config_retro:config_retro_quiet_error',
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.create_min_occurrences', label='Create maturity: occurrences',
                  kind='int', default=3,
                  help='CREATE candidates need at least this many occurrences.',
                  bounds=(1, 1000), step=1, tab='retro', group='creation', order=70,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.create_min_sessions', label='Create maturity: sessions',
                  kind='int', default=2,
                  help='CREATE candidates need this many sessions, or loop.create_min_days '
                       'distinct days, across the occurrences.',
                  bounds=(1, 1000), step=1, tab='retro', group='creation', order=80,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.create_min_days', label='Create maturity: days', kind='int',
                  default=2,
                  help='CREATE candidates need this many distinct days, or '
                       'loop.create_min_sessions sessions.',
                  bounds=(1, 1000), step=1, tab='retro', group='creation', order=90,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.improve_min_occurrences', label='Improve maturity: occurrences',
                  kind='int', default=3,
                  help='IMPROVE candidates need at least this many occurrences.',
                  bounds=(1, 1000), step=1, tab='retro', group='creation', order=100,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.archive_days', label='Archive silent decisions after', kind='int',
                  default=30,
                  help='Days without a new signal before a decision is archived.',
                  bounds=(1, 3650), step=1, unit='d', tab='retro', group='creation', order=110,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.universal_checkout', label='Universal-tools checkout', kind='text',
                  default='',
                  help='Path to a writable checkout of the universal-tools repo; a git checkout '
                       'that declares universal_tools.json. Empty — no universal candidates, '
                       'every need is offered as a project tool.',
                  tab='retro', group='creation', order=120,
                  owner='tool_/tool_loop_universal.py'),
    ConfigSetting(key='loop.universal_min_occurrences', label='Universal maturity: occurrences',
                  kind='int', default=0,
                  help='UNIVERSAL candidates need at least this many occurrences; 0 — follow '
                       'loop.create_min_occurrences.',
                  bounds=(0, 1000), step=1, tab='retro', group='creation', order=130,
                  owner='tool_/tool_loop_universal.py'),
    ConfigSetting(key='loop.universal_min_sessions', label='Universal maturity: sessions',
                  kind='int', default=0,
                  help='UNIVERSAL candidates need this many sessions, or loop.universal_min_days '
                       'distinct days; 0 — follow loop.create_min_sessions.',
                  bounds=(0, 1000), step=1, tab='retro', group='creation', order=140,
                  owner='tool_/tool_loop_universal.py'),
    ConfigSetting(key='loop.universal_min_days', label='Universal maturity: days', kind='int',
                  default=0,
                  help='UNIVERSAL candidates need this many distinct days, or '
                       'loop.universal_min_sessions sessions; 0 — follow loop.create_min_days.',
                  bounds=(0, 1000), step=1, tab='retro', group='creation', order=150,
                  owner='tool_/tool_loop_universal.py'),
)


# ---------------------------------------------------------------- registry (base + extensions)


# ---------------------------------------------------------------- registry (base + extensions)

def config_setting_registry(refresh: bool = False) -> dict:
    """Every declared row by key, plus the `refused` list the discovery left behind.

    Search: settings registry rows, where plugin settings are discovered, duplicate setting owner

    Extension discovery is failure-soft (a broken plugin row passes by, the base rows stand) and
    cheap (the metadata scan is memoized by time; `refresh` forces a re-scan). A duplicate key is
    refused — the first owner wins — and surfaces under `refused`, never silently dropped.
    """
    rows = {row.key: row for row in CLACOTO_SETTINGS_BASE}
    refused: list = []
    global _DISCOVERED_AT
    now = time.monotonic()
    if refresh or now - _DISCOVERED_AT > _DISCOVERED_TTL:
        _DISCOVERED.clear()
        for row in _config_setting_extension_rows():
            _DISCOVERED.setdefault(row.key, row)
        _DISCOVERED_AT = now
    for row in list(_MANUAL.values()) + list(_DISCOVERED.values()):
        if row.key in rows:
            refused.append({'key': row.key, 'owner': row.owner or 'extension',
                            'first': rows[row.key].owner})
            continue
        rows[row.key] = row
    return {'rows': rows, 'refused': refused}


def config_setting_declaration(key: str):
    """The row behind a key; None when nothing declares it (an orphaned value has no row).

    Search: the declaration behind a key, the registry row of one setting.
    """
    return config_setting_registry()['rows'].get(str(key or ''))


def config_setting_register(rows) -> int:
    """Take extension rows registered by hand (the core loader, a test); returns how many landed.

    Search: register plugin settings at run time, settings extension seam register

    The same first-owner-wins law as discovery: a row whose key already stands is refused. The
    explicit seam exists because a path-installed plugin without wheel metadata still needs its
    sidecar rows in — discovery reads them; this is where they land.
    """
    have = set(_MANUAL) | {r.key for r in CLACOTO_SETTINGS_BASE}
    added = 0
    for row in rows:
        if row.key in have:
            continue
        _MANUAL[row.key] = row           # first owner wins: a standing key is refused
        have.add(row.key)
        added += 1
    return added


# ---------------------------------------------------------------------- the file (sparse, 0600)

def config_setting_path() -> Path:
    """The store file: `CLACOTO_SETTINGS_FILE` or `~/.config/clacoto/settings.json`, at call time.

    Search: settings.json location, override settings file path for tests
    """
    override = str(os.environ.get(CLACOTO_SETTINGS_FILE_ENV, '') or '').strip()
    if override:
        return Path(os.path.expandvars(os.path.expanduser(override)))
    return Path(os.path.expanduser(CLACOTO_SETTINGS_FILE))


def config_setting_get(key: str, default=None, env=None):
    """The effective value of one key: env over the stored value over the declared default.

    Search: read a setting value, env over setting over default, the accessor every reader calls

    Cheap: a second call reads the file only when its stat moved. An env value that does not
    parse reads as the default; one that parses stands as typed — bounds govern stored values
    and the page editor, never an operator's export (the knob's own reader owns its sentinel).

    Args:
        key: the declared key (`memory.similarity`); an undeclared key raises.
        default: a local fallback for a reader that must never raise (a plugin's own floor);
            when it stands and the key is undeclared, it answers instead of the raise.
        env: the environment to read the override from; None — `os.environ`.

    Returns:
        The typed value: bool / int / float / the enum spelling.

    Raises:
        ConfigSettingError: the key is declared nowhere and no `default` was given.
    """
    row = config_setting_registry()['rows'].get(str(key or ''))
    if row is None:
        if default is None:
            raise ConfigSettingError(f'no setting {key!r} is declared')
        return default
    return _config_setting_effective(row, _config_setting_read(config_setting_path()),
                                     os.environ if env is None else env)['value']


# ------------------------------------------------------------------------------- the page view

def config_setting_state(keys=None, env=None) -> dict:
    """Everything a settings page shows: the rows with sources, the tabs, the orphans, the etag.

    Search: settings page data, setting source default or env, settings etag conflict token

    Returns:
        dict: `{'etag', 'rows': {key: {'value', 'source': env|setting|default, 'default',
        'stored', 'env_name', 'env_raw', 'env_invalid', 'shadowed', 'valid', 'meta', 'label',
        'kind', 'bounds', 'choices', 'unit', 'step', 'tab', 'group', 'order', 'owner', 'restart',
        'since', 'help'}}, 'tabs': [...], 'orphaned': [...], 'refused': [...]}`. `shadowed` marks
        a stored value the env outranks (the page says so instead of hiding it); `etag` names the
        file version — a `set` that carries a stale one is refused.
    """
    registry = config_setting_registry()
    rows = registry['rows']
    doc = _config_setting_read(config_setting_path())
    env = os.environ if env is None else env
    wanted = [str(k) for k in keys] if keys is not None else sorted(rows)
    out = {}
    for key in wanted:
        row = rows.get(key)
        if row is None:
            continue
        state = _config_setting_effective(row, doc, env)
        out[key] = dict(state, env_name=row.env, label=row.label, kind=row.kind,
                        bounds=list(row.bounds) if row.bounds else None,
                        choices=list(row.choices) if row.choices else None, unit=row.unit,
                        step=row.step, tab=row.tab, group=row.group, order=row.order,
                        owner=row.owner, restart=row.restart, since=row.since, help=row.help)
    return {'etag': doc['digest'], 'rows': out,
            'tabs': sorted({row['tab'] for row in out.values() if row['tab']}),
            'orphaned': sorted(k for k in doc['values'] if k not in rows),
            'refused': registry['refused']}


# --------------------------------------------------------------------------------- the setter

def config_setting_set(changes, who: str = '', etag: str = '', env=None) -> dict:
    """Store (or reset, when a value is None) a batch of settings: all-or-nothing, validated, locked.

    Search: save settings atomically, settings etag 409 conflict, reset a setting, who changed a setting

    Every change is checked against its row before anything is touched: one refusal cancels the
    batch (the answer names every refusal by key). The caller's `etag` — the file version it read
    — must still stand, otherwise the write is refused as a `conflict` (another writer moved the
    file meanwhile; the answer carries the fresh state to re-read). Each stored value gets its
    `meta` line (when, who). Journaling (`setting.set`, one event per changed key) belongs to the
    setter that can reach the journal — the core facade the core's `clacoto_settings` — this
    universal module stays free of it (rule 2).

    Args:
        changes: `{key: value | None}`; None resets the key to its declared default.
        who: who asked — `dashboard` / `cli` / a card slug; it lands in meta and in the event.
        etag: the `state` version the caller edited; empty — no conflict check (the CLI's own read).
        env: the environment to check shadowing against; None — `os.environ`.

    Returns:
        dict: `{ok, errors: {key: msg}, conflict, changed: [{key, old, new, stored,
        source_after, shadowed}], state, etag}` — `changed` lists the keys that really moved (the
        journaling lines for the setter); `state`/`etag` are the fresh view either way.
    """
    env = os.environ if env is None else env
    rows = config_setting_registry()['rows']
    errors = {}
    prepared = {}
    for key, value in dict(changes or {}).items():
        row = rows.get(str(key))
        if row is None:
            errors[str(key)] = 'no such setting is declared'
            continue
        if value is None:
            prepared[row.key] = None
            continue
        ok, message = _config_setting_validate(row, value)
        if not ok:
            errors[row.key] = message
            continue
        prepared[row.key] = _config_setting_typed(row, value)
    doc = _config_setting_read(config_setting_path())
    if errors:
        return {'ok': False, 'errors': errors, 'conflict': False, 'changed': [],
                'state': config_setting_state(env=env)['rows'], 'etag': doc['digest']}
    if etag and etag != doc['digest']:
        state = config_setting_state(env=env)
        return {'ok': False, 'errors': {'_file': 'the settings file changed since it was read — '
                                                 'the new state is sent with the answer'},
                'conflict': True, 'changed': [], 'state': state['rows'], 'etag': state['etag']}
    before = {key: _config_setting_effective(rows[key], doc, env) for key in prepared}
    values, meta = dict(doc['values']), dict(doc['meta'])
    stamp = round(time.time(), 3)
    for key, value in prepared.items():
        if value is None:
            values.pop(key, None)
            meta.pop(key, None)
        else:
            values[key] = value
            meta[key] = {'t': stamp, 'who': str(who or 'cli')}
    doc['values'], doc['meta'] = values, meta
    try:
        stored = _config_setting_write(doc)
    except (OSError, ConfigSettingError) as err:
        return {'ok': False, 'errors': {'_file': str(err)}, 'conflict': False, 'changed': [],
                'state': config_setting_state(env=env)['rows'], 'etag': doc['digest']}
    after = _config_setting_read(config_setting_path())
    changed = []
    for key, old in before.items():
        new = _config_setting_effective(rows[key], after, env)
        if new['value'] != old['value'] or new['stored'] != old['stored']:
            changed.append({'key': key, 'old': old['value'], 'new': new['value'],
                            'stored': stored.get(key), 'source_after': new['source'],
                            'shadowed': new['shadowed'], 'env_raw': new['env_raw'],
                            'reset': prepared[key] is None})
    state = config_setting_state(env=env)
    return {'ok': True, 'errors': {}, 'conflict': False, 'changed': changed,
            'state': state['rows'], 'etag': state['etag']}


def config_setting_reset(key: str, who: str = '', etag: str = '', env=None) -> dict:
    """One key back to its default (the sparse file simply loses it); the batch rules apply.

    Search: reset one setting to default, undo a stored value, drop a key from the store.
    """
    return config_setting_set({key: None}, who=who, etag=etag, env=env)


# ------------------------------------------------------------------ one-time file migrations

def config_setting_legacy_import(key: str, value, who: str = CLACOTO_SETTINGS_WHO_MIGRATION) -> bool:
    """Record a legacy value once (no overwrite of a real change); True when it landed.

    Search: migrate a legacy setting file, one-time import slots.json

    The helper every §5 file-migration calls, from the module that owns the legacy file: the
    value lands only when the key has nothing stored and no migration line yet — a machine that
    already changed the setting online keeps its answer. Either way the `migrated` marker stands
    afterwards (also when a stored value already holds the key), so the legacy file is consulted
    exactly once and a later `reset` returns the default instead of resurrecting the old file.
    """
    rows = config_setting_registry()['rows']
    row = rows.get(str(key))
    if row is None:
        return False
    doc = _config_setting_read(config_setting_path())
    if doc['migrated'].get(key):
        return False
    if key in doc['values']:                           # a real change stands: the file lands nothing,
        doc['migrated'][key] = time.strftime('%Y-%m-%d')   # yet the marker must stand so a later
        try:                                          # reset keeps the default, never the old file
            _config_setting_write(doc)
        except (OSError, ConfigSettingError):
            return False
        return False
    ok, _message = _config_setting_validate(row, value)
    if value is None or not ok:                       # nothing usable in the legacy file: noted,
        doc['migrated'][key] = time.strftime('%Y-%m-%d')   # done — the marker stands, nothing lands
        try:
            _config_setting_write(doc)
        except (OSError, ConfigSettingError):
            return False
        return False
    doc['values'][key] = _config_setting_typed(row, value)
    doc['meta'][key] = {'t': round(time.time(), 3), 'who': str(who or CLACOTO_SETTINGS_WHO_MIGRATION)}
    doc['migrated'][key] = time.strftime('%Y-%m-%d')
    try:
        _config_setting_write(doc)
    except (OSError, ConfigSettingError):
        return False
    return True


def config_setting_migrated(key: str) -> bool:
    """Whether the §5 migration marker for this key already stands in the store.

    Search: settings migration marker check, has the legacy file been imported yet

    The owner module asks this before reading its legacy file at all — the one-time promise
    without the per-read cost: `False` only until the first import attempt has marked.
    """
    return bool(_config_setting_read(config_setting_path())['migrated'].get(str(key)))


# --------------------------------------------------------------------------------------- cli

def config_setting_cli(argv=None, apply=None) -> int:
    """`settings [list [--tab T] | get KEY | set KEY VALUE | reset KEY]`; plain text to stdout.

    Search: settings cli command, cct settings list get set reset

    `set` takes the whole tail as the value's spelling (an enum may hold spaces); bools answer
    on/off. A refusal prints every keyed error and changed nothing (the batch is all-or-nothing).
    `apply` — the setter a journaling caller passes (the core facade the core's `clacoto_settings`
    adds the `setting.set` events); empty — the store's own `config_setting_set`, which cannot
    journal (rule 8: the universal side names no core module). The dispatching `cct settings`
    command goes through the facade, so a command-line change is in the journal too.
    """
    parser = argparse.ArgumentParser(prog='cct settings', description='The one settings store.')
    parser.add_argument('command', nargs='?', default='list',
                        choices=('list', 'get', 'set', 'reset'))
    parser.add_argument('args', nargs='*', default=[])
    parser.add_argument('--tab', default='', help='list only this tab')
    ns = parser.parse_args(list(argv) if argv is not None else None)
    state = config_setting_state()
    if ns.command == 'list':
        for key, row in sorted(state['rows'].items()):
            if ns.tab and row['tab'] != ns.tab:
                continue
            print(_setting_line(key, row))
        if state['orphaned']:
            print(f'orphaned (no row declares them; kept for the plugin that returns): '
                  f'{", ".join(state["orphaned"])}')
        return 0
    if not ns.args:
        print('cct settings needs the key', file=sys.stderr)
        return 2
    key = ns.args[0]
    if ns.command == 'get':
        row = state['rows'].get(key)
        if row is None:
            print(f'no setting {key} is declared', file=sys.stderr)
            return 2
        print(f'{_setting_spelling(row["value"], row["kind"])}\t{row["source"]}')
        return 0
    if key not in state['rows']:
        print(f'no setting {key} is declared', file=sys.stderr)
        return 2
    changes = {key: None if ns.command == 'reset' else ' '.join(ns.args[1:])}
    answer = (apply or (lambda changes: config_setting_set(changes, who='cli')))(changes)
    for message in (answer.get('errors') or {}).values():
        print(message, file=sys.stderr)
    if not answer['ok']:
        return 2
    print(f'{key}: {"saved" if answer["changed"] else "nothing changed"}')
    return 0


def _config_setting_extension_rows() -> list:
    """Rows and sidecars the installed extensions offer; every failure passes by silently.

    Search: clacoto.settings entry point discovery, settings sidecar discovery
    """
    out = []
    try:
        points = importlib.metadata.entry_points(group=CLACOTO_SETTINGS_EXTENSION_GROUP)
    except Exception:                                     # noqa: BLE001 — no metadata, no rows
        points = ()
    for point in points:
        try:
            out.extend(_config_setting_registration(point.load()))
        except Exception:                                 # noqa: BLE001 — a broken plugin passes by
            continue
    for path in _config_setting_sidecar_paths():
        try:
            out.extend(_config_setting_registration(json.loads(path.read_text(encoding='utf-8'))))
        except (OSError, ValueError, TypeError):
            continue
    return out


def _config_setting_registration(raw) -> list:
    """Rows out of one registration (a callable's answer or a sidecar dict); contract-checked."""
    answer = raw() if callable(raw) else raw
    if not isinstance(answer, dict) or int(answer.get('contract') or 0) > CLACOTO_SETTINGS_CONTRACT:
        return []
    return [ConfigSetting.from_dict(one) for one in answer.get('settings') or []
            if isinstance(one, dict)]


def _config_setting_sidecar_paths() -> list:
    """The `.clacoto/settings.json` the plugin directories carry; a missing dir passes by.

    The walk is by directory, never by plugin name (rule 6): the plugin repos clones the channel
    ledger documents — a plugin declares its rows in its own sidecar, wherever it is cloned.
    """
    roots = [Path(os.path.expanduser(one)) for one in CLACOTO_SETTINGS_PLUGIN_DIRS]
    out = []
    for root in roots:
        try:
            out.extend(repo / '.clacoto' / CLACOTO_SETTINGS_SIDECAR for repo in sorted(root.iterdir()))
        except OSError:
            continue
    return [one for one in out if one.is_file()]


def _config_setting_read(path: Path) -> dict:
    """The parsed store memoized by (path, mtime, size); absent or broken reads as an empty doc.

    A broken file is an empty doc for READING (the defaults answer, nothing crashes), never for
    writing: `_config_setting_write` re-reads under the lock and refuses to erase a file whose
    content it could not parse — a settings store must not eat its own values on a stray byte.
    """
    try:
        st = path.stat()
        stamp = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        _CACHE.clear()
        return {'schema': 0, 'values': {}, 'meta': {}, 'migrated': {}, 'unreadable': False,
                'digest': _config_setting_digest('')}
    if _CACHE.get('stamp') != stamp:
        doc = {'schema': 0, 'values': {}, 'meta': {}, 'migrated': {}, 'unreadable': False}
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(raw, dict):
                raise ValueError('not an object')
            for name in ('values', 'meta', 'migrated'):
                if isinstance(raw.get(name), dict):
                    doc[name] = raw[name]
            doc['schema'] = int(raw.get('schema') or 0)
        except (OSError, ValueError, TypeError):
            doc['unreadable'] = True
        _CACHE.clear()
        _CACHE.update({'stamp': stamp, 'doc': doc})
    doc = dict(_CACHE['doc'])
    doc['digest'] = _config_setting_digest(json.dumps(
        {'values': doc['values'], 'meta': doc['meta'], 'migrated': doc['migrated'],
         'schema': doc['schema']}, sort_keys=True))
    return doc


def _config_setting_digest(text: str) -> str:
    """The file version an `etag` carries: a short hash over the canonical spelling."""
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def _config_setting_write(doc: dict) -> dict:
    """Write the document: locked, sparse, 0600, schema current, a `.bak` over an older schema.

    Search: settings store write atomic, settings.json lock backup

    Unknown keys that stood in `values` stay (the read never dropped them); a value equal to its
    declared default is dropped here — sparse is what makes a fresh machine need no file at all.
    The write is `file_write_atomic` under the `<stem>.lock` flock: a reader never sees a half
    file, a concurrent writer never interleaves. The return is the values as they landed.
    """
    from clacoto_tools.file_.file_write_atomic import file_write_atomic  # noqa: PLC0415 — the shared writer
    path = config_setting_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.stem + '.lock')
    with open(lock, 'a+', encoding='utf-8') as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            live = _config_setting_read(path)
            if live['unreadable'] and path.is_file():
                raise ConfigSettingError(
                    f'the settings file {path} does not parse; it was not overwritten')
            rows = config_setting_registry()['rows']
            values = {}
            for key, value in (doc.get('values') or {}).items():
                row = rows.get(key)
                if row is None or value != row.default:
                    values[key] = value
            meta = {k: v for k, v in (doc.get('meta') or {}).items() if k in values}
            target = {'schema': CLACOTO_SETTINGS_SCHEMA, 'values': values, 'meta': meta}
            if doc.get('migrated'):
                target['migrated'] = doc['migrated']
            if path.is_file() and live['schema'] < CLACOTO_SETTINGS_SCHEMA:
                path.with_name(path.name + '.bak').write_bytes(path.read_bytes())
            file_write_atomic(str(path), json.dumps(target, ensure_ascii=False, indent=1) + '\n')
            os.chmod(path, 0o600)
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
    _CACHE.clear()
    return _config_setting_read(path)['values']


# ------------------------------------------------------------------------ the typed value

def _config_setting_env_value(row: ConfigSetting, env: dict) -> tuple:
    """The env half of the precedence: (typed value | None, raw, invalid) for one row."""
    raw = str(env.get(row.env, '') or '').strip() if row.env else ''
    if not raw:
        return None, None, False
    if row.kind == 'bool':
        low = raw.lower()
        if low in ('1', 'true', 'yes', 'on'):
            return not row.env_invert, raw, False
        if low in ('0', 'false', 'no', 'off'):
            return bool(row.env_invert), raw, False
        return None, raw, True
    if row.kind == 'enum':
        fits = raw in (row.choices or ())
        return (raw if fits else None), raw, not fits
    if row.kind == 'text':
        return raw, raw, False
    if row.kind == 'json':
        try:
            return json.loads(raw), raw, False
        except ValueError:
            return None, raw, True
    try:
        value = float(raw) if row.kind == 'float' else int(raw)
    except ValueError:
        return None, raw, True
    # The env must only be readable, never re-bounded: bounds govern stored values and the page
    # slider, while an operator's export stands as typed (a knob's own reader owns its sentinel —
    # `memory.similarity` ≤ 0, for instance, switches matching off).
    return value, raw, False


def _config_setting_effective(row: ConfigSetting, doc: dict, env: dict) -> dict:
    """One row's value with its provenance: the machinery `get` and `state` share."""
    env_value, env_raw, env_invalid = _config_setting_env_value(row, env)
    stored = doc['values'].get(row.key)
    stored, valid = _config_setting_coerce(row, stored) if stored is not None else (None, True)
    state = {'default': row.default, 'stored': stored, 'env_raw': env_raw,
             'env_invalid': env_invalid, 'valid': valid, 'meta': doc['meta'].get(row.key)}
    if env_value is not None:
        state.update(value=env_value, source='env', shadowed=stored is not None)
    elif stored is not None and valid:
        state.update(value=stored, source='setting', shadowed=False)
    else:
        state.update(value=row.default, source='default', shadowed=False)
    return state


def _config_setting_inside(row: ConfigSetting, value) -> bool:
    """Whether a number stands inside the row's bounds; a row without bounds lets any number pass."""
    return not row.bounds or row.bounds[0] <= value <= row.bounds[1]


def _config_setting_coerce(row: ConfigSetting, value) -> tuple:
    """(typed value, fits) of a stored blob: a wrong type is a stored bug, flagged, not trusted."""
    try:
        if row.kind == 'bool':
            return bool(value), isinstance(value, bool)
        if row.kind == 'int':
            got = int(value)
            fits = (isinstance(value, int) and not isinstance(value, bool)
                    and _config_setting_inside(row, got))
            return got, fits
        if row.kind == 'float':
            got = float(value)
            fits = (isinstance(value, (int, float)) and not isinstance(value, bool)
                    and _config_setting_inside(row, got))
            return got, fits
        if row.kind == 'text':
            return value, isinstance(value, str)
        if row.kind == 'json':
            if isinstance(value, str):
                value = json.loads(value)
            json.dumps(value)
            expected = type(row.default)
            return value, (value is None or isinstance(value, expected))
        return value, value in (row.choices or ())
    except (TypeError, ValueError):
        return value, False


def _config_setting_check(row: ConfigSetting, value) -> tuple:
    """The optional cross-field `check` hook: (ok, message) with the row key in front."""
    if not row.check:
        return True, ''
    try:
        module_name, _, attr = row.check.partition(':')
        message = getattr(importlib.import_module(module_name), attr)(value, {})
    except Exception as err:                               # noqa: BLE001 — a broken check refuses
        return False, f'{row.key}: the validator stumbled: {err}'
    return (False, f'{row.key}: {message}') if message else (True, '')


def _config_setting_validate(row: ConfigSetting, value) -> tuple:
    """(ok, message): the value fits its row; the `check` hook may refuse a passing shape."""
    if value is None:
        return True, ''
    if row.kind == 'bool':
        if isinstance(value, bool):
            return _config_setting_check(row, value)
        if isinstance(value, str) and value.strip().lower() in ('true', 'false', '1', '0',
                                                                'yes', 'no', 'on', 'off'):
            return _config_setting_check(row, value)
        return False, f'{row.key}: on or off expected, got {value!r}'
    if row.kind == 'enum':
        if str(value) in (row.choices or ()):
            return _config_setting_check(row, str(value))
        return False, f'{row.key}: one of {" ".join(str(c) for c in row.choices or ())} expected'
    if row.kind == 'text':
        if not isinstance(value, str):
            return False, f'{row.key}: text expected, got {value!r}'
        return _config_setting_check(row, value)
    if row.kind == 'json':
        try:
            if isinstance(value, str):
                value = json.loads(value)
            json.dumps(value)
        except (TypeError, ValueError):
            return False, f'{row.key}: JSON expected, got {value!r}'
        expected = type(row.default)
        if value is not None and not isinstance(value, expected):
            return False, f'{row.key}: a JSON {expected.__name__} expected, got {type(value).__name__}'
        return _config_setting_check(row, value)
    text = value.strip() if isinstance(value, str) else value
    try:
        if row.kind == 'float':
            got = float(text)
        else:
            got = int(float(text)) if isinstance(text, float) else int(text)
            if isinstance(text, float) and got != text:
                return False, f'{row.key}: a whole number expected, got {value!r}'
    except (TypeError, ValueError):
        return False, f'{row.key}: a {"whole " if row.kind == "int" else ""}number expected, ' \
                      f'got {value!r}'
    if row.bounds and not row.bounds[0] <= got <= row.bounds[1]:
        low, high = row.bounds
        return False, f'{row.key}: between {low} and {high}' \
                      f'{(" " + row.unit) if row.unit else ""} expected, got {got}'
    return _config_setting_check(row, got)


def _config_setting_typed(row: ConfigSetting, value):
    """The stored spelling of an accepted value: typed the way the row keeps it in the file."""
    if row.kind == 'bool':
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ('true', '1', 'yes', 'on')
    if row.kind == 'float':
        return float(value.strip() if isinstance(value, str) else value)
    if row.kind == 'int':
        text = value.strip() if isinstance(value, str) else value
        return int(float(text)) if isinstance(text, float) else int(text)
    if row.kind == 'text':
        return str(value)
    if row.kind == 'json':
        return json.loads(value) if isinstance(value, str) else value
    return str(value)


def _setting_spelling(value, kind: str) -> str:
    """The value as a human reads it on the CLI: bools answer on/off, the rest is itself."""
    if kind == 'bool':
        return {True: 'on', False: 'off'}.get(value, value)
    if kind == 'json':
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    return value


def _setting_line(key: str, row: dict) -> str:
    """One list line: `key = value  [source]  label`."""
    mark = {'env': f"env {row['env_name']}={row['env_raw']}", 'setting': 'saved',
            'default': 'default'}[row['source']]
    note = ' (shadowed by the env)' if row['shadowed'] else ''
    return (f"{key} = {_setting_spelling(row['value'], row['kind'])} "
            f"[{mark}]{note} {row['label']}")
