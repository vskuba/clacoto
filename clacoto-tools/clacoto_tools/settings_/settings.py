"""The universal tools' settings: the test-run knobs every project asks the store for.

Search: universal tools settings, tests settings rows, settings declarations tools layer.
Registry: clacoto_tools.settings_.settings:settings_registration
Documentation: config_setting

The universal tools distribution declares its own knobs once here, in the one settings file of
the package and registers them through the `clacoto.settings` entry point, as every package does.
The store lives in this package too, so it takes these rows by a lazy import when there is no
metadata around it. Every record is a `ConfigSetting` row, and every reader asks the value through
`config_setting_get`.
"""
from clacoto_tools.config_.config_setting import ConfigSetting

SETTINGS = (
    ConfigSetting(key='tests.workers', label='Workers per full test run', kind='int', default=8,
                  help='Workers of one full test run: named when the command asks no -n, and the '
                       'ceiling when it does; still bounded by the cores and active full runs.',
                  bounds=(1, 64), step=1, tab='tests', order=1,
                  env='CLACOTO_TESTS_WORKERS', owner='tests_/tests_budget.py'),
    ConfigSetting(key='tests.memory_limit_mb', label='Full-run memory limit, MiB', kind='int',
                  default=3072,
                  help='The MemoryMax of one full test run in MiB: the layer test default, the '
                       'precheck headroom and the test sandbox read it. A repository may state '
                       'its own need as [tool.clacoto.tests] memory_mib in pyproject.toml; an '
                       'explicit setting or its env override still wins.',
                  bounds=(256, 65536), step=256, unit='MiB', tab='tests', order=2,
                  env='CLACOTO_TESTS_MEMORY_LIMIT_MB', owner='tests_/tests_budget.py'),
    ConfigSetting(key='tests.dist', label='Full-run worker distribution', kind='enum',
                  default='worksteal',
                  help='The xdist --dist mode a full run gets when it names none; a command '
                       'that names its own --dist keeps it.',
                  choices=('worksteal', 'loadfile', 'loadgroup', 'loadscope'),
                  tab='tests', order=3,
                  env='CLACOTO_TESTS_DIST', owner='tests_/tests_budget.py'),
    ConfigSetting(key='tests.fast', label='Fast test lane by default', kind='bool', default=False,
                  help='Whether an ordinary whole-suite pytest run is narrowed to the tests '
                       'the change touches; off (the default) means the whole suite unless '
                       '--fast is passed. A single-branch land is fast by its own default.',
                  tab='tests', order=4,
                  env='CLACOTO_TESTS_FAST_DEFAULT', owner='tests_/tests_budget.py'),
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


def settings_registration() -> dict:
    """The `clacoto.settings` registration of the universal tools.

    Search: universal tools settings entry point, settings registration rows of the tools.
    """
    return {'contract': 1, 'settings': [row.to_dict() for row in SETTINGS]}
