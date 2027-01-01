"""The core's settings: every knob the core reads, declared once.

Search: core settings, settings declarations core, loop settings, search settings, memory settings,
retro channels settings.
Registry: clacoto.settings_.settings:settings_registration
Documentation: clacoto_settings

The core declares its knobs once here, in the one settings file of the package; the universal
tools package declares its own rows in `clacoto_tools/settings_/settings.py` and the store reads
those directly. The core registers through the `clacoto.settings` entry point, and every reader
asks the value through `config_setting_get`. A tab of the Settings page is a page of the dashboard
menu, a group is a tab of that page; `tab`, `group` and `order` place the row exactly as the owner
approved in the design mock, and `label` / `short` / `help` are the words the row shows there.
"""
from clacoto_tools.config_.config_setting import ConfigSetting

SETTINGS = (
    ConfigSetting(key='memory.similarity', label='Memory match', kind='float',
                  default=0.70, short='',
                  help='How close a new question must be to an old one for the old answer to be '
                       'reused. A lower number reuses more answers but makes more mistakes.',
                  bounds=(0.50, 0.95), step=0.01, tab='search', group='memory', order=240,
                  env='CLACOTO_MEMORY_SIMILARITY', owner='tool_/outcome/outcome_match.py',
                  since='0.1.67'),
    ConfigSetting(key='search.found_min_percent', label='Found from', kind='float',
                  default=80.0, short='',
                  help='From this confidence up, the first result counts as found. Raise it to be '
                       'stricter: more searches then end with a list of choices.',
                  bounds=(0.0, 100.0), step=1.0, unit='%', tab='search', group='needs', order=10,
                  env='CLACOTO_SEARCH_FOUND_MIN_PERCENT', owner='tool_/tool_find_score.py'),
    ConfigSetting(key='search.weak_min_percent', label='Weak from', kind='float',
                  default=50.0, short='',
                  help='Between this number and "Found from", the agent picks from a list of '
                       'choices. Below it, the search counts as not found; 0 — no weak band, so '
                       'everything below "Found from" is a miss.',
                  bounds=(0.0, 100.0), step=1.0, unit='%', tab='search', group='needs', order=20,
                  env='CLACOTO_SEARCH_WEAK_MIN_PERCENT', owner='tool_/tool_find_score.py'),
    ConfigSetting(key='search.ambiguous_margin', label='Clear lead', kind='float',
                  default=1.5, short='',
                  help='The first result must outweigh the second by this many times to be given '
                       'alone. A higher number shows the list of choices more often.',
                  bounds=(0.0, 10.0), step=0.05, unit='times', tab='search', group='needs',
                  order=30, env='CLACOTO_SEARCH_AMBIGUOUS_MARGIN',
                  owner='tool_/tool_find_choices.py'),
    ConfigSetting(key='search.choices_k', label='Choices shown', kind='int', default=3, short='',
                  help='How many results the list of choices holds. More choices miss less, but '
                       'the agent reads more text each time.',
                  bounds=(1, 10), step=1, tab='search', group='needs',
                  order=40, env='CLACOTO_SEARCH_CHOICES_K', owner='tool_/tool_find_choices.py'),
    ConfigSetting(key='search.choice_link_minutes', label='Credit a run within',
                  kind='int', default=15, short='',
                  help='If the agent runs an offered tool within this time, the statistics credit '
                       'the search; the next search closes the window sooner. A higher number '
                       'credits more runs, some of them by chance.',
                  bounds=(1, 1440), step=1, unit='min', tab='search', group='needs',
                  order=50, env='CLACOTO_SEARCH_CHOICE_LINK_MINUTES',
                  owner='tool_/tool_find_choices.py'),
    ConfigSetting(key='search.choice_link_calls', label='Credit a run within, tool calls',
                  kind='int', default=5, short='Credit a run within',
                  help='The same credit, counted in tool calls after the search. A higher number '
                       'credits more runs, some of them by chance.',
                  bounds=(1, 100), step=1, unit='calls', tab='search', group='needs',
                  order=60, env='CLACOTO_SEARCH_CHOICE_LINK_CALLS',
                  owner='tool_/tool_find_choices.py'),
    ConfigSetting(key='loop.enabled', label='Offer new tools at the end of a turn', kind='bool',
                  default=True, short='Offer new tools',
                  help='When a need keeps coming back, Claude is told about it at the end of a '
                       'turn. Switched off, needs are still counted, but nothing is offered or '
                       'created.',
                  tab='search', group='candidates', order=80,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.ask_every', label='Pause between offers', kind='int', default=60,
                  short='',
                  help='The shortest time between two offers in one session. A higher number means '
                       'fewer interruptions; a lower one means you hear about a need sooner.',
                  bounds=(1, 1440), step=5, unit='min', tab='search', group='candidates',
                  order=110, owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.daily_max', label='Offers per day', kind='int', default=3, short='',
                  help='The most offers one session may make in a day. When the limit is reached, '
                       'the rest wait until tomorrow.',
                  bounds=(1, 100), step=1, tab='search', group='candidates', order=120,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.min_weight', label='Smallest weight', kind='float',
                  default=1.0, short='',
                  help='Each need has a weight that grows as it comes back. Raise the number to '
                       'hear only about strong needs; lower it to hear about weaker ones too.',
                  bounds=(0.0, 1000.0), step=0.1, tab='search', group='candidates', order=130,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.universal_checkout', label='Folder of the universal tools checkout',
                  kind='text', default='', short='Checkout folder',
                  help='The folder where universal tools are written. Left empty, every new tool '
                       'is offered as a tool of its project.',
                  tab='search', group='universal', order=190,
                  owner='tool_/tool_loop_universal.py'),
    ConfigSetting(key='release.lost_rules', label='When a lekalo14 rule is lost', kind='enum',
                  default='stop', choices=('stop', 'show'), short='When a rule is lost',
                  help='Stop: a release that loses a rule waits for your code. Show: it lists the '
                       'lost rules and goes on; after you return to stop, it asks about all of '
                       'them at once.',
                  tab='lekalo14', group='runs', order=10, owner='deploy_/deploy_lekalo14.py'),
    ConfigSetting(key='release.joint_workers', label='Repositories at once', kind='int',
                  default=4, short='',
                  help='How many repositories a joint release checks side by side. A higher number '
                       'is faster; a lower one leaves room for other work.',
                  bounds=(1, 16), step=1, tab='deploy', group='releases', order=30,
                  env='CLACOTO_RELEASE_JOINT_WORKERS',
                  owner='pipeline_/pipeline_joint.py'),
    ConfigSetting(key='search.collections_order', label='Order of collections',
                  kind='text', default='', short='',
                  help='Tool collections named first are searched first and win when two tools fit '
                       'equally. Left empty, other collections come before clacoto-tools.',
                  tab='search', group='needs', order=70,
                  owner='tool_/tool_collections.py', since='0.1.101'),
    ConfigSetting(key='loop.create_mode', label='How a tool is created',
                  kind='enum', default='auto', choices=('ask', 'auto'), short='',
                  help='Auto: the agent writes the tool with its test, commits it in the project '
                       'and reports afterwards. Ask: it waits for your yes first.',
                  tab='search', group='candidates', order=90,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.universal_create_mode',
                  label='How a universal tool is created',
                  kind='enum', default='ask', choices=('ask', 'auto'),
                  short='How a tool is created',
                  help='Ask: the agent waits for your yes. Auto: it writes the tool and commits it '
                       'in the checkout, but never publishes it.',
                  tab='search', group='universal', order=200,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.answer_later_days', label='"Later" lasts',
                  kind='int', default=7, bounds=(1, 365), unit='days', short='',
                  help='After you answer "later", the same offer stays hidden for this many days. '
                       'A lower number brings it back sooner.',
                  tab='search', group='candidates', order=170,
                  owner='tool_/tool_loop_answer.py'),
    ConfigSetting(key='loop.answer_keep_days', label='"Never" lasts',
                  kind='int', default=90, bounds=(1, 3650), unit='days', short='',
                  help='How long a rejected offer is remembered. When the time is over the answer '
                       'is forgotten, and the offer may come back.',
                  tab='search', group='candidates', order=180,
                  owner='tool_/tool_loop_answer.py'),
    ConfigSetting(key='badges.candidate_processed_days', label='Processed candidate is shown for',
                  kind='int', default=7, bounds=(1, 90), unit='days', short='Processed shown for',
                  help='An answered candidate stays in the Candidates table for this many days, '
                       'the day of the answer included, then leaves. A higher number keeps it longer.',
                  tab='search', group='candidates', order=185,
                  owner='tool_/tool_usage_decisions.py'),
    ConfigSetting(key='badges.proposal_processed_days', label='Processed proposal is shown for',
                  kind='int', default=7, bounds=(1, 90), unit='days', short='Processed shown for',
                  help='An answered proposal stays in the Proposals table for this many days, '
                       'the day of the answer included, then leaves. A higher number keeps it longer.',
                  tab='retro', group='proposals', order=25,
                  owner='tool_/tool_usage_decisions.py'),
    ConfigSetting(key='badges.new_days', label='Tool is new for',
                  kind='int', default=7, bounds=(1, 365), unit='days', short='New for',
                  help='A new tool carries the badge "new" for this many days, the first day '
                       'included. A higher number keeps the badge longer.',
                  tab='tools', group='tools', order=10,
                  owner='tool_/tool_stats_changes.py'),
    ConfigSetting(key='badges.recipe_new_days', label='Recipe is new for',
                  kind='int', default=7, bounds=(1, 365), unit='days', short='New for',
                  help='A saved recipe carries the badge "new" for this many days, the first day '
                       'included. A higher number keeps the badge longer.',
                  tab='search', group='recipes', order=260,
                  owner='tool_/tool_stats_changes.py', since='0.1.213'),
    ConfigSetting(key='badges.improved_days', label='Tool is improved for',
                  kind='int', default=7, bounds=(1, 365), unit='days', short='Improved for',
                  help='A changed tool carries the badge "improved" for this many days, the first '
                       'day included. A higher number keeps the badge longer.',
                  tab='tools', group='tools', order=20,
                  owner='tool_/tool_stats_changes.py'),
    ConfigSetting(key='badges.error_processed_days', label='Processed error is shown for',
                  kind='int', default=7, bounds=(1, 90), unit='days', short='Processed shown for',
                  help='A tool error answered through its fix proposal carries the badge '
                       '"processed" in the Errors table for this many days, the day of the answer '
                       'included, then leaves. A higher number keeps it longer.',
                  tab='tools', group='tools', order=25,
                  owner='tool_/tool_usage_decisions.py'),
    ConfigSetting(key='badges.event_processed_days', label='Processed event is shown for',
                  kind='int', default=7, bounds=(1, 90), unit='days', short='Processed shown for',
                  help='An event alert answered on the Events page carries the badge '
                       '"processed" for this many days, the day of the answer included, then '
                       'leaves. A higher number keeps it longer.',
                  tab='tools', group='tools', order=26,
                  owner='tool_/tool_usage_decisions.py'),
    ConfigSetting(key='unused.recipe_days', label='Recipe is unused after',
                  kind='int', default=30, bounds=(1, 3650), unit='days', short='Unused after',
                  help='A saved recipe that did not run for this many days gets the badge '
                       '"unused". A lower number marks it sooner. Nothing is ever deleted.',
                  tab='search', group='recipes', order=270,
                  owner='tool_/tool_unused.py'),
    ConfigSetting(key='unused.project_days', label='Project tool is unused after',
                  kind='int', default=45, bounds=(1, 3650), unit='days', short='',
                  help='A project tool that did not run for this many days gets the badge '
                       '"unused". A lower number marks it sooner. Nothing is ever deleted.',
                  tab='tools', group='tools', order=30,
                  owner='tool_/tool_unused.py'),
    ConfigSetting(key='unused.universal_days', label='Universal tool is unused after',
                  kind='int', default=90, bounds=(1, 3650), unit='days', short='',
                  help='A universal or plugin tool that did not run for this many days gets the '
                       'badge "unused". A lower number marks it sooner. Nothing is ever deleted.',
                  tab='tools', group='tools', order=40,
                  owner='tool_/tool_unused.py'),
    ConfigSetting(key='unused.memory_days', label='Memory record is unused after',
                  kind='int', default=60, bounds=(1, 3650), unit='days', short='Unused after',
                  help='A remembered answer that nobody read for this many days gets the badge '
                       '"unused". A lower number marks it sooner. Nothing is ever deleted.',
                  tab='search', group='memory', order=250,
                  owner='tool_/tool_unused.py'),
    ConfigSetting(key='tests.check_timeout_s', label='Time limit of a check', kind='int',
                  default=3600, short='',
                  help='A check that runs longer than this is stopped and counts as failed. Raise '
                       'it if slow but healthy checks are cut off.',
                  bounds=(1, 86400), step=60, unit='s', tab='deploy', group='landings', order=10,
                  env='CLACOTO_TESTS_PROOF_TIMEOUT_S', owner='deploy_/deploy_command.py'),
    ConfigSetting(key='tests.log_keep', label='Logs kept', kind='int', default=5, short='',
                  help='How many of the newest check logs each repository keeps. A higher number '
                       'shows more history and takes more disk space.',
                  bounds=(1, 100), step=1, tab='deploy', group='landings', order=20,
                  env='CLACOTO_TESTS_LOG_KEEP', owner='deploy_/deploy_integrate.py'),
    ConfigSetting(key='api.port', label='API port', kind='int', default=8765, short='Port',
                  help='The port where the local API listens, on this machine only. Programs that '
                       'call the API must use the same number; a change needs a service restart.',
                  bounds=(1, 65535), step=1, tab='dashboard', group='api', order=10, restart=True,
                  env='CLACOTO_API_PORT', owner='api_/api_server.py'),
    ConfigSetting(key='hooks.widgets_off', label='Muted hooks',
                  kind='json', default=[], short='',
                  help='Messages of these hooks are hidden from you; the agent still gets them, '
                       'and a failure always shows. This list wins over "Always shown hooks".',
                  tab='hooks', group='widgets', order=50,
                  owner='clacoto/clacoto_hook_widgets.py'),
    ConfigSetting(key='hooks.widgets_on', label='Always shown hooks',
                  kind='json', default=[], short='',
                  help='Messages of these hooks are shown even if the hook is silent by itself. '
                       'Remove a name and the hook decides again.',
                  tab='hooks', group='widgets', order=60,
                  owner='clacoto/clacoto_hook_widgets.py'),
    ConfigSetting(key='hooks.badges', label='Badges of outcomes',
                  kind='json', default={}, short='',
                  help='The word and colour of the badge that says what a hook did. Reset a row, '
                       'and its first badge returns.',
                  tab='hooks', group='claude_hooks', order=30,
                  check='clacoto.hook_.hook_event:hook_event_badges_error',
                  owner='hook_/hook_event.py'),
    ConfigSetting(key='hooks.titles', label='Hook names',
                  kind='json', default={}, short='',
                  help='The name a hook message opens with. Clear a name, and the hook uses its '
                       'own again.',
                  tab='hooks', group='clacoto_hooks', order=10,
                  check='clacoto.hook_.hook_title:hook_title_error',
                  owner='hook_/hook_title.py'),
    ConfigSetting(key='hooks.title_colours', label='Colours of hook names',
                  kind='json', default={}, short='',
                  help='The colour of the name a hook message opens with. Every name is orange '
                       'until you choose another colour.',
                  tab='hooks', group='clacoto_hooks', order=20,
                  check='clacoto.hook_.hook_title:hook_title_colour_error',
                  owner='hook_/hook_title.py'),
    ConfigSetting(key='hooks.group_colours', label='Colours of tool groups',
                  kind='json', default={}, short='',
                  help='The colour of the group written beside a tool in search results, for '
                       'example [project].',
                  tab='hooks', group='widgets', order=70,
                  check='clacoto.hook_.hook_tool_group:hook_tool_group_error',
                  owner='hook_/hook_tool_group.py'),
    ConfigSetting(key='hooks.outcomes_off', label='Muted outcomes',
                  kind='json', default=[], short='',
                  help='Mutes one outcome of a hook and leaves its other messages visible. Remove '
                       'an outcome to see it again.',
                  tab='hooks', group='claude_hooks', order=40,
                  check='clacoto.hook_.hook_event:hook_event_outcomes_off_error',
                  owner='hook_/hook_event.py'),
)


def settings_registration() -> dict:
    """The `clacoto.settings` registration of the core package.

    Search: core settings entry point, settings registration rows, core settings contract.
    """
    return {'contract': 1, 'settings': [row.to_dict() for row in SETTINGS]}
