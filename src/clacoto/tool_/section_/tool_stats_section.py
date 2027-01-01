"""The prepared inputs of one stats collection pass, shared by every section plugin.

Search: stats section run inputs, prepared stats collection pass.
Documentation: stats_section
"""
from dataclasses import dataclass, field

# A health tile answers in five lines — label + state, value, counts, delta, the page link —
# so it asks the renderer to grow with its content instead of a fixed pane.
_TILE_PLACE = {'fit': True}

# The tool origin as the owner reads it (18.12): the base's tools are the UNIVERSAL tools layer, so
# no page says "layer" where it means a class of tools. The STORED value stays `layer` — the journal
# record, the bucket metric (`layer_runs`) and the tab's `order`/filter key are untouched; only the
# display word changes, and it comes from this one map: the Tools origin bar legend, the All-tools
# table tabs (`tabs.labels`), the table's Origin column (a column's `labels` map, drawn by the
# renderer) and the Overview activity series.
TOOL_STATS_ORIGIN_LABELS = {'layer': 'Universal', 'project': 'Project', 'extension': 'Extension',
                            'package': 'Package'}

# The ONE failing-tool rule (the Tools redesign §3a, owner 20.12): the page's Red/Amber/Watch
# groups, this page's verdict, the sidebar dot and the Overview "Failing tool" flag all read the
# SAME numbers — a tool is never red in one place and clean in another. A tool with fewer than
# `watch_runs` runs never turns red however loud its rate (lead decision 3: Watch stays visible,
# amber at most); it enters Watch at `watch_fails` fails and `watch_share` %; `red_mult` also
# marks red a tool whose failures multiplied against the previous window.
# Item 12 (model 34): a relative percent over a tiny baseline is noise, not a measurement.
# One shared delta helper reads these: below 5 units or below 1 % of the current value, or a
# relative change at/over 1000 %, the chip says `n/a` (a zero baseline with a positive value
# still says `new`). The dashboard's own helper reads the same thresholds (batch D).
TOOL_STATS_TOOL_FAIL_RULES = {'runs_slot': 0, 'fails_slot': 1, 'nonzero_slot': 2,
                              'red_runs': 20, 'red_share': 20, 'red_mult': 2,
                              'amber_share': 10, 'watch_runs': 20, 'watch_fails': 3,
                              'watch_share': 40, 'watch_show': 3}

# The day the `CLACOTO_TESTS_SLOT_WAIT` marker was born: the budget wrapper started handing the
# waited seconds to the child, and the isolation plugin records them as `slot_wait_s` on the
# `tests.run` event (owner's ask 19.12 — the Tests page slots card). Runs before it waited
# unknowingly; the card states the day, a window without a waited run reads its honest zero.
TOOL_STATS_SLOT_WAIT_BORN = '2026-12-19'


@dataclass
class StatsRun:
    """One prepared collection pass over the window, day or rolling hours.

    Search: stats section run inputs, prepared stats collection pass.

    Fields only: the model prepares them once; every section plugin reads the same run and
    writes its own numbers into `data` and `items`.
    """

    journal: list
    journal_all: list
    events: list
    recipes: list
    misses: list
    data: dict
    items: dict
    now: float
    since: float
    days: int
    root: str
    project: str
    show_queries: bool
    catalog: list
    aliases: dict
    outcome_map: dict
    retro_records: list
    closings: list = field(default_factory=list)
    recipes_path: str = ''
    journal_path: str = ''
    tokens_cache_path: str = ''
    outcome_cache_path: str = ''
    time_cache_path: str = ''
    bucket_key: object = None
    hourly: bool = False
    modules: set = field(default_factory=set)
    origin: object = None
    exit_crash_codes: dict = field(default_factory=dict)
    journal_flag_keys: set = field(default_factory=set)
    recipe_show_keys: set = field(default_factory=set)
    record_coverage: bool = False
    machine_catalog: bool = False
    known_roots: list = field(default_factory=list)
    run_cwds: dict = field(default_factory=dict)
    roster: list = field(default_factory=list)
    slots_live: dict = field(default_factory=dict)
    time_sessions: dict = field(default_factory=dict)
    finishers: list = field(default_factory=list)
