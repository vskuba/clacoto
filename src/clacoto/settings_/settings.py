"""The core's settings: every knob the core reads, declared once.

Search: core settings, settings declarations core, loop settings, search settings, memory settings,
dashboard layout settings, retro channels settings, report refresh settings.
Documentation: clacoto_settings

The core declares its knobs once here, in the one settings file of the package; the universal
tools package declares its own rows in `clacoto_tools/settings_/settings.py` and the store reads
those directly. The core registers through the `clacoto.settings` entry point, and every reader
asks `config_setting_get`.
"""
from clacoto_tools.config_.config_setting import ConfigSetting

# pattern_lint: allow setting_owner — dashboard.layout.* records move to the dashboard add-on with its adoption; no core reader remains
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
    ConfigSetting(key='dashboard.layout.project', label='Dashboard layout — this project',
                  kind='json', default={},
                  help='Saved page-constructor layouts per project: JSON '
                       '{projects: {<project id>: {pages: {<page id>: layout state}}}}; the '
                       'dashboard reads and writes it through the settings action, '
                       'localStorage is only the offline cache.',
                  tab='report', group='layout', order=20,
                  owner='clacoto/clacoto_settings.py'),
    ConfigSetting(key='dashboard.layout.global', label='Dashboard layout — all projects',
                  kind='json', default={},
                  help='Saved page-constructor layouts shared by all projects: JSON '
                       '{pages: {<page id>: layout state}}; the dashboard reads and writes it '
                       'through the settings action, localStorage is only the offline cache.',
                  tab='report', group='layout', order=30,
                  owner='clacoto/clacoto_settings.py'),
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
    ConfigSetting(key='search.collections_order', label='Tool collection search order',
                  kind='text', default='',
                  help='Comma-separated collection names, highest priority first; empty searches '
                       'other collections before clacoto-tools.',
                  tab='search', group='collections', order=60,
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
                       'offer it again. `never` stays suppressed for good; `yes` proceeds at once.',
                  tab='retro', group='creation', order=126,
                  owner='tool_/tool_loop_answer.py')
)


def settings_registration() -> dict:
    """The `clacoto.settings` registration of the core package.

    Search: core settings entry point, settings registration rows, core settings contract.
    """
    return {'contract': 1, 'settings': [row.to_dict() for row in SETTINGS]}
