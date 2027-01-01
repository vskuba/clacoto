"""The core's settings: every knob the core reads, declared once.

Search: core settings, settings declarations core, loop settings, search settings, memory settings,
retro channels settings, report refresh settings.
Registry: clacoto.settings_.settings:settings_registration
Documentation: clacoto_settings

The core declares its knobs once here, in the one settings file of the package; the universal
tools package declares its own rows in `clacoto_tools/settings_/settings.py` and the store reads
those directly. The core registers through the `clacoto.settings` entry point, and every reader
asks `config_setting_get`.
"""
from clacoto_tools.config_.config_setting import ConfigSetting

SETTINGS = (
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
    ConfigSetting(key='report.refresh_s', label='Recount and refresh every', kind='int',
                  default=900,
                  help='How often the stats page re-reads itself and the background recount may '
                       'run, in seconds; the env CLACOTO_STATS_REFRESH=0 still only switches '
                       'the background spawn off.',
                  bounds=(300, 7200), step=60, unit='s', tab='report', order=10,
                  env='CLACOTO_STATS_REFRESH', owner='clacoto/clacoto_report.py'),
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
    ConfigSetting(key='loop.universal_checkout', label='Universal-tools checkout', kind='text',
                  default='',
                  help='Path to a writable checkout of the universal-tools repo; a git checkout '
                       'that declares universal_tools.json. Empty — no universal candidates, '
                       'every need is offered as a project tool.',
                  tab='retro', group='creation', order=120,
                  owner='tool_/tool_loop_universal.py'),
    ConfigSetting(key='release.lost_rules', label='A rule of lekalo14 is lost', kind='enum',
                  default='stop', choices=('stop', 'show'),
                  help='stop: a release that loses a rule asks a person for a code. show: the lost rules are '
                       'shown and the release goes on, for the time while the architecture still changes; '
                       'back on stop, everything lost meanwhile is asked about at once.',
                  tab='tests', group='release', order=200, owner='deploy_/deploy_lekalo14.py'),
    ConfigSetting(key='release.joint_workers', label='Joint release check workers', kind='int',
                  default=4,
                  help='How many repositories of one joint release run their checks side by side. '
                       'A lower number leaves room for the tests and the live machine.',
                  bounds=(1, 16), step=1, tab='tests', group='release', order=210,
                  env='CLACOTO_RELEASE_JOINT_WORKERS',
                  owner='pipeline_/pipeline_joint.py'),
    ConfigSetting(key='search.collections_order', label='Tool collection search order',
                  kind='text', default='',
                  help='Comma-separated collection names, highest priority first; empty searches '
                       'other collections before clacoto-tools.',
                  tab='memory', group='collections', order=60,
                  owner='tool_/tool_collections.py', since='0.1.101'),
    ConfigSetting(key='loop.create_mode', label='Create tools automatically, without asking',
                  kind='enum', default='auto', choices=('ask', 'auto'),
                  help='In auto (the default), the creation hook tells the agent to create matured '
                       'project tools directly (tool + test + lint + probe, commit in the project '
                       'checkout) and report after. Universal (layer) tools have their own switch '
                       'in maintainer mode.',
                  tab='retro', group='creation', order=21,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.universal_create_mode',
                  label='Create universal tools automatically, without asking',
                  kind='enum', default='ask', choices=('ask', 'auto'),
                  help='Maintainer mode only (shown when loop.universal_checkout is set). Defaults '
                       'to ask. In auto, the creation hook tells the agent to create matured '
                       'universal (layer) tools directly in the universal-tools checkout (tool + '
                       'test + lint + probe, commit in that checkout) and report after. It never '
                       'pushes or publishes — publishing the public repository stays a manual step.',
                  tab='retro', group='creation', order=125,
                  owner='tool_/tool_loop_creation.py'),
    ConfigSetting(key='loop.answer_later_days', label='Snooze a tool answer for days',
                  kind='int', default=7, bounds=(1, 365), unit='days',
                  help='How many days a human `later` answer hides the decision before the nudge may '
                       'offer it again. `never` hides it for `loop.answer_keep_days` days; '
                       '`yes` proceeds at once.',
                  tab='retro', group='creation', order=126,
                  owner='tool_/tool_loop_answer.py'),
    ConfigSetting(key='loop.answer_keep_days', label='Keep tool answers for days',
                  kind='int', default=90, bounds=(1, 3650), unit='days',
                  help='How long an answer to a proposed tool is remembered. A rejected proposal '
                       'does not come back while the answer is remembered; after that it is forgotten.',
                  tab='retro', group='creation', order=127,
                  owner='tool_/tool_loop_answer.py'),
    ConfigSetting(key='badges.new_days', label='New for days',
                  kind='int', default=7, bounds=(1, 365), unit='days',
                  help='How many calendar days, the first one among them, a new tool or a saved '
                       'recipe carries the badge new on the dashboard.',
                  tab='retro', group='unused', order=128,
                  owner='tool_/tool_stats_changes.py'),
    ConfigSetting(key='badges.improved_days', label='Improved for days',
                  kind='int', default=7, bounds=(1, 365), unit='days',
                  help='How many calendar days, the first one among them, a changed tool carries '
                       'the badge improved on the dashboard.',
                  tab='retro', group='unused', order=129,
                  owner='tool_/tool_stats_changes.py'),
    ConfigSetting(key='unused.recipe_days', label='Recipe is unused after days',
                  kind='int', default=30, bounds=(1, 3650), unit='days',
                  help='A saved recipe that did not run for this many days '
                       'carries the badge unused on the dashboard. Nothing is removed.',
                  tab='retro', group='unused', order=130,
                  owner='tool_/tool_unused.py'),
    ConfigSetting(key='unused.project_days', label='Project tool is unused after days',
                  kind='int', default=45, bounds=(1, 3650), unit='days',
                  help='A tool of a project that did not run for this many days '
                       'carries the badge unused on the dashboard. Nothing is removed.',
                  tab='retro', group='unused', order=131,
                  owner='tool_/tool_unused.py'),
    ConfigSetting(key='unused.universal_days', label='Universal tool is unused after days',
                  kind='int', default=90, bounds=(1, 3650), unit='days',
                  help='A universal tool, or a tool of a plugin, that did not run for this many days '
                       'carries the badge unused on the dashboard. Nothing is removed.',
                  tab='retro', group='unused', order=132,
                  owner='tool_/tool_unused.py'),
    ConfigSetting(key='unused.memory_days', label='Memory record is unused after days',
                  kind='int', default=60, bounds=(1, 3650), unit='days',
                  help='A search memory record that nobody read for this many days '
                       'carries the badge unused on the dashboard. Nothing is removed.',
                  tab='retro', group='unused', order=133,
                  owner='tool_/tool_unused.py'),
    ConfigSetting(key='tests.check_timeout_s', label='Check command timeout, seconds', kind='int',
                  default=3600,
                  help='Seconds one integration check command (the suite included) may run '
                       'before deploy_integrate stops it as a timeout.',
                  bounds=(1, 86400), step=60, unit='s', tab='tests', order=5,
                  env='CLACOTO_TESTS_PROOF_TIMEOUT_S', owner='deploy_/deploy_command.py'),
    ConfigSetting(key='tests.log_keep', label='Check logs kept per repository', kind='int',
                  default=5,
                  help='How many newest deploy_integrate check logs one repository keeps; gc '
                       'drops the older ones.',
                  bounds=(1, 100), step=1, tab='tests', order=6,
                  env='CLACOTO_TESTS_LOG_KEEP', owner='deploy_/deploy_integrate.py'),
    ConfigSetting(key='api.port', label='API listening port', kind='int', default=8765,
                  help='Port the protected local API listens on (127.0.0.1 only); the service '
                       'reads this setting at start, and an explicit --port overrides it for '
                       'tests and the release check.',
                  bounds=(1, 65535), step=1, tab='report', group='api', order=20,
                  env='CLACOTO_API_PORT', owner='api_/api_server.py'),
    ConfigSetting(key='hooks.widgets_off', label='Hook messages hidden from the person',
                  kind='json', default=[],
                  help='Hooks whose message the person does not see, written as '
                       'package/hook name (for example clacoto/retro_out). A hidden '
                       'systemMessage goes out; a block with a reason on Stop, SubagentStop '
                       'or PostToolUse shows one short line and the full reason still reaches '
                       'the agent in additionalContext. A failure message always shows. '
                       'The off list wins over hooks.widgets_on, then the hook declaration.',
                  tab='hooks', group='widgets', order=10,
                  owner='clacoto/clacoto_hook_widgets.py'),
    ConfigSetting(key='hooks.widgets_on', label='Hook messages shown to the person',
                  kind='json', default=[],
                  help='Hooks whose message the person sees, written as package/hook '
                       'name (for example clacoto/find_first). The off list wins over '
                       'this list, then the hook declaration decides. A hook without a '
                       'look of its own gets one common message when it is on.',
                  tab='hooks', group='widgets', order=11,
                  owner='clacoto/clacoto_hook_widgets.py'),
    ConfigSetting(key='hooks.badges', label='Badge words and colours per outcome',
                  kind='json', default={},
                  help='Badge word and colour per event and outcome, written as '
                       '{"Stop": {"decision: block": {"word": "HELD", "colour": "orange"}}}. '
                       'The word is 1-16 capital letters, digits or spaces; the colour is '
                       'one of pink, yellow, green, blue, violet, orange, gray. A broken '
                       'entry is ignored and the start badge shows. Own badges of '
                       'recipe_show and loop are written under their badge id the same way.',
                  tab='hooks', group='widgets', order=12,
                  check='clacoto.hook_.hook_event:hook_event_badges_error',
                  owner='hook_/hook_event.py'),
    ConfigSetting(key='hooks.titles', label='Hook names in the terminal',
                  kind='json', default={},
                  help='The name a hook message opens with, per hook, written as '
                       '{"clacoto/recipe_show": "TOOL SEARCH"}. The name is 1-24 capital '
                       'letters, digits or spaces. A hook without an entry keeps its own '
                       'name; a broken entry is ignored.',
                  tab='hooks', group='widgets', order=14,
                  check='clacoto.hook_.hook_title:hook_title_error',
                  owner='hook_/hook_title.py'),
    ConfigSetting(key='hooks.title_colours', label='Colours of the hook names in the terminal',
                  kind='json', default={},
                  help='The colour of the name a hook message opens with, per hook, written as '
                       '{"clacoto/recipe_show": "blue"}. The colour is one of pink, yellow, '
                       'green, blue, violet, orange, gray. A hook without an entry keeps '
                       'orange; a broken entry is ignored.',
                  tab='hooks', group='widgets', order=15,
                  check='clacoto.hook_.hook_title:hook_title_colour_error',
                  owner='hook_/hook_title.py'),
    ConfigSetting(key='hooks.group_colours', label='Colours of the tool groups in the terminal',
                  kind='json', default={},
                  help='The colour of the group a search names beside a tool, written as '
                       '{"project": "blue"}. The groups are project, universal, plugin and '
                       'package; the colour is one of pink, yellow, green, blue, violet, '
                       'orange, gray. A group without an entry keeps its start colour.',
                  tab='hooks', group='widgets', order=16,
                  check='clacoto.hook_.hook_tool_group:hook_tool_group_error',
                  owner='hook_/hook_tool_group.py'),
    ConfigSetting(key='hooks.outcomes_off', label='Outcomes that print nothing',
                  kind='json', default=[],
                  help='Outcomes whose message the person does not see, written as '
                       '[{"hook": "package/name", "event": "Stop", "outcome": "decision: block"}]. '
                       'The whole-hook rule (hooks.widgets_off) stays above it. Own badges of '
                       'recipe_show and loop switch off the same way, under their badge id.',
                  tab='hooks', group='widgets', order=13,
                  check='clacoto.hook_.hook_event:hook_event_outcomes_off_error',
                  owner='hook_/hook_event.py'),
)


def settings_registration() -> dict:
    """The `clacoto.settings` registration of the core package.

    Search: core settings entry point, settings registration rows, core settings contract.
    """
    return {'contract': 1, 'settings': [row.to_dict() for row in SETTINGS]}
