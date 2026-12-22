"""The universal tools' settings: the test-run knobs every project asks the store for.

Search: universal tools settings, tests settings rows, settings declarations tools layer.
Documentation: config_setting

The universal tools distribution declares its own knobs once here, in the one settings file of
the package; the store reads `SETTINGS` directly from this package through a lazy import, so the
tools know their own rows without metadata and without a checkout around them. Every record is a
`ConfigSetting` row, and every reader asks the value through `config_setting_get`.
"""
from clacoto_tools.config_.config_setting import ConfigSetting

SETTINGS = (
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
    ConfigSetting(key='retro.channels', label='Subagent retro channels', kind='json',
                  default=[{'name': 'native', 'tool': 'Agent', 'out': '', 'in': '',
                            'out_field': 'prompt'}],
                  help='Channels the retro contract rides: {tool, out, in} with a regular '
                       'expression for the OUT command and the IN command or answer path; the '
                       'default is the native Agent tool.',
                  tab='retro', group='subagents', order=10,
                  check='clacoto_tools.config_.config_retro:config_retro_channels_error',
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.quiet_hours', label='Quiet hours', kind='text', default='',
                  help='Local hours when the hook stays silent, e.g. 22:00-07:00; empty — no '
                       'quiet window.',
                  tab='retro', group='creation', order=60,
                  check='clacoto_tools.config_.config_retro:config_retro_quiet_error',
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.create_min_occurrences', label='Create maturity: occurrences',
                  kind='int', default=3,
                  help='CREATE candidates need at least this many occurrences.',
                  bounds=(1, 1000), step=1, tab='retro', group='creation', order=70,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.create_min_sessions', label='Create maturity: sessions',
                  kind='int', default=2,
                  help='CREATE candidates need this many sessions, or loop.create_min_days '
                       'distinct days, across the occurrences.',
                  bounds=(1, 1000), step=1, tab='retro', group='creation', order=80,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.create_min_days', label='Create maturity: days', kind='int',
                  default=2,
                  help='CREATE candidates need this many distinct days, or '
                       'loop.create_min_sessions sessions.',
                  bounds=(1, 1000), step=1, tab='retro', group='creation', order=90,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.improve_min_occurrences', label='Improve maturity: occurrences',
                  kind='int', default=3,
                  help='IMPROVE candidates need at least this many occurrences.',
                  bounds=(1, 1000), step=1, tab='retro', group='creation', order=100,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.archive_days', label='Archive silent decisions after', kind='int',
                  default=30,
                  help='Days without a new signal before a decision is archived.',
                  bounds=(1, 3650), step=1, unit='d', tab='retro', group='creation', order=110,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.universal_min_occurrences', label='Universal maturity: occurrences',
                  kind='int', default=0,
                  help='UNIVERSAL candidates need at least this many occurrences; 0 — follow '
                       'loop.create_min_occurrences.',
                  bounds=(0, 1000), step=1, tab='retro', group='creation', order=130,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.universal_min_sessions', label='Universal maturity: sessions',
                  kind='int', default=0,
                  help='UNIVERSAL candidates need this many sessions, or loop.universal_min_days '
                       'distinct days; 0 — follow loop.create_min_sessions.',
                  bounds=(0, 1000), step=1, tab='retro', group='creation', order=140,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.universal_min_days', label='Universal maturity: days', kind='int',
                  default=0,
                  help='UNIVERSAL candidates need this many distinct days, or '
                       'loop.universal_min_sessions sessions; 0 — follow loop.create_min_days.',
                  bounds=(0, 1000), step=1, tab='retro', group='creation', order=150,
                  owner='config_/config_retro.py'),
)
