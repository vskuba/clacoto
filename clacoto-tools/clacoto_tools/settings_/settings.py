"""The universal tools' settings: the test-run knobs every project asks the store for.

Search: universal tools settings, tests settings rows, settings declarations tools layer.
Registry: clacoto_tools.settings_.settings:settings_registration
Documentation: config_setting

The universal tools distribution declares its own knobs once here, in the one settings file of
the package and registers them through the `clacoto.settings` entry point, as every package does.
The store lives in this package too, so it takes these rows by a lazy import when there is no
metadata around it. Every record is a `ConfigSetting` row, and every reader asks the value through
`config_setting_get`. `tab`, `group` and `order` place each row on the Settings page exactly as
the owner approved in the design mock; `label`, `short` and `help` are the words it shows there.
"""
from clacoto_tools.config_.config_setting import ConfigSetting

SETTINGS = (
    ConfigSetting(key='tests.workers', label='Workers per run', kind='int', default=8,
                  short='',
                  help='How many tests one full run executes at the same time. A higher number '
                       'finishes sooner but takes more processor and memory.',
                  bounds=(1, 64), step=1, tab='tests', group='full_run', order=10,
                  env='CLACOTO_TESTS_WORKERS', owner='tests_/tests_budget.py'),
    ConfigSetting(key='tests.memory_limit_mb', label='Memory per run', kind='int',
                  default=3072, short='',
                  help='A full run that needs more memory than this is stopped. Raise it if big '
                       'runs are killed; lower it to protect the rest of the machine. A repository '
                       'may state its own need in pyproject.toml.',
                  bounds=(256, 65536), step=256, unit='MiB', tab='tests', group='full_run',
                  order=30,
                  env='CLACOTO_TESTS_MEMORY_LIMIT_MB', owner='tests_/tests_budget.py'),
    ConfigSetting(key='tests.dist', label='Sharing between workers', kind='enum',
                  default='worksteal', short='',
                  help='With worksteal, a free worker takes tests from a busy one, which is '
                       'usually fastest. The others keep the tests of one file, group or scope on '
                       'the same worker.',
                  choices=('worksteal', 'loadfile', 'loadgroup', 'loadscope'),
                  tab='tests', group='full_run', order=50,
                  env='CLACOTO_TESTS_DIST', owner='tests_/tests_budget.py'),
    ConfigSetting(key='tests.fast', label='Only affected tests', kind='bool', default=False,
                  short='',
                  help='Switched on, an ordinary run takes only the tests that your change '
                       'touches. Switched off, the whole suite runs unless you pass --fast.',
                  tab='tests', group='full_run', order=40,
                  env='CLACOTO_TESTS_FAST_DEFAULT', owner='tests_/tests_budget.py'),
    ConfigSetting(key='tests.slots', label='Full runs at once', kind='int', default=2,
                  short='',
                  help='How many full runs this machine allows at the same time; the others wait '
                       'in line. A lower number leaves more room for other work.',
                  bounds=(1, 64), step=1, tab='tests', group='full_run', order=20,
                  env='CLACOTO_TESTS_SLOTS', owner='tests_/tests_budget.py'),
    ConfigSetting(key='tests.sandbox_keep_failed', label='Failed runs kept', kind='int',
                  default=3, short='',
                  help='How many folders of failed runs stay on disk for study. A higher number '
                       'takes more space; 0 keeps none.',
                  bounds=(0, 100), step=1, tab='tests', group='failed_runs', order=60,
                  env='CLACOTO_TESTS_SANDBOX_KEEP', owner='tests_/tests_sandbox.py'),
    ConfigSetting(key='tests.sandbox_keep_max_age_hours', label='Kept no longer than',
                  kind='float', default=24.0, short='',
                  help='Folders of failed runs older than this are removed, even if fewer than the '
                       'limit are left. A higher number keeps them longer.',
                  bounds=(0.0, 720.0), step=1.0, unit='h', tab='tests', group='failed_runs',
                  order=70,
                  env='CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS', owner='tests_/tests_sandbox.py'),
    ConfigSetting(key='tests.slow_seconds', label='Slow test: longer than', kind='int',
                  default=10, short='',
                  help='A test that takes at least this long counts as slow in the Tests page. '
                       'Lower it to see more slow tests; raise it to keep only the longest.',
                  bounds=(1, 3600), step=1, unit='s', tab='tests', group='slow_and_heavy',
                  order=80,
                  env='CLACOTO_TESTS_SLOW_SECONDS', owner='tests_/tests_isolation.py'),
    ConfigSetting(key='tests.memory_mib', label='Heavy test: more memory than', kind='int',
                  default=200, short='',
                  help='A test whose process and its children peak at least this far above the '
                       'start level counts as heavy in the Tests page. Lower it to see more '
                       'memory-heavy tests; raise it to keep only the biggest.',
                  bounds=(1, 65536), step=10, unit='MiB', tab='tests', group='slow_and_heavy',
                  order=90,
                  env='CLACOTO_TESTS_MEMORY_MIB', owner='tests_/tests_isolation.py'),
    ConfigSetting(key='retro.channels', label='Subagent channels', kind='json',
                  default=[{'name': 'native', 'tool': 'Agent', 'out': '', 'in': '',
                            'out_field': 'prompt'}],
                  short='',
                  help='Where tasks to subagents go out and where their answers come back, so that '
                       'each answer brings a short retrospective. Remove a channel, and its '
                       'subagents are no longer asked for one.',
                  tab='retro', group='reports', order=30,
                  check='clacoto_tools.config_.config_retro:config_retro_channels_error',
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.quiet_hours', label='Quiet hours', kind='text', default='',
                  short='',
                  help='Between these local times nothing is offered. Leave it empty to allow '
                       'offers at any hour.',
                  tab='search', group='candidates', order=100,
                  check='clacoto_tools.config_.config_retro:config_retro_quiet_error',
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.create_min_occurrences', label='New tool: times seen',
                  kind='int', default=3, short='',
                  help='How many times a need must appear before a new tool is offered. A higher '
                       'number means fewer offers, with better proof behind each.',
                  bounds=(1, 1000), step=1, tab='search', group='candidates', order=140,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.create_min_sessions', label='New tool: sessions',
                  kind='int', default=2, short='',
                  help='The need must appear in this many sessions, or on enough different days; '
                       'either one is enough. A higher number filters out needs of a single task.',
                  bounds=(1, 1000), step=1, tab='search', group='candidates', order=150,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.create_min_days', label='New tool: days', kind='int',
                  default=2, short='',
                  help='The need must appear on this many different days, or in enough sessions; '
                       'either one is enough. A higher number filters out the needs of one busy '
                       'day.',
                  bounds=(1, 1000), step=1, unit='days', tab='search', group='candidates',
                  order=160,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.create_chain_days', label='New tool: a chain seen on', kind='int',
                  default=5, short='New tool: chain days',
                  help='A chain of tools that cannot be saved as a recipe becomes a new tool '
                       'when it ran on this many different days. One session repeating it is enough.',
                  bounds=(2, 365), step=1, unit='days', tab='search', group='candidates',
                  order=165,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.improve_min_occurrences', label='Better tool: times seen',
                  kind='int', default=3, short='',
                  help='How many times the same trouble with an existing tool must appear before a '
                       'fix is offered. A lower number brings fixes sooner.',
                  bounds=(1, 1000), step=1, tab='retro', group='proposals', order=10,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.archive_days', label='Archive silent needs after', kind='int',
                  default=30, short='',
                  help='A need that does not come back for this many days goes to the archive. A '
                       'higher number keeps old needs in the list longer.',
                  bounds=(1, 3650), step=1, unit='days', tab='retro', group='proposals', order=20,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.universal_min_occurrences', label='Universal tool: times seen',
                  kind='int', default=0, short='Times seen',
                  help='How many times a need must appear before a universal tool is offered. A '
                       'higher number means fewer offers; 0 uses the number from the group '
                       'Candidates.',
                  bounds=(0, 1000), step=1, tab='search', group='universal', order=210,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.universal_min_sessions', label='Universal tool: sessions',
                  kind='int', default=0, short='Sessions',
                  help='In how many sessions the need must appear; enough days will do instead. A '
                       'higher number means fewer offers; 0 uses the number from the group '
                       'Candidates.',
                  bounds=(0, 1000), step=1, tab='search', group='universal', order=220,
                  owner='config_/config_retro.py'),
    ConfigSetting(key='loop.universal_min_days', label='Universal tool: days', kind='int',
                  default=0, short='Days',
                  help='On how many days the need must appear; enough sessions will do instead. A '
                       'higher number means fewer offers; 0 uses the number from the group '
                       'Candidates.',
                  bounds=(0, 1000), step=1, unit='days', tab='search', group='universal',
                  order=230,
                  owner='config_/config_retro.py'),
)


def settings_registration() -> dict:
    """The `clacoto.settings` registration of the universal tools.

    Search: universal tools settings entry point, settings registration rows of the tools.
    """
    return {'contract': 1, 'settings': [row.to_dict() for row in SETTINGS]}
