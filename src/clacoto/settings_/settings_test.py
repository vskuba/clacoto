"""Every declared row stands in one page and tab of the approved Settings contract.

The contract is the design mock the owner approved (tabs, groups, places, labels): a row of
the core or of the universal tools must carry its id, group and place exactly there, say what
it does in one or two sentences, and keep its left-list name short enough for the narrow
column. These tests are the guard that a later edit does not drift the rows away from it.
"""
import json

import pytest

from clacoto.settings_.settings import SETTINGS as CORE_ROWS
from clacoto_tools.config_.config_setting import (CONFIG_SETTING_PAGE_GROUPS,
                                                  CONFIG_SETTING_PAGE_TABS,
                                                  CONFIG_SETTING_SHORT_MAX,
                                                  config_setting_state)
from clacoto_tools.settings_.settings import SETTINGS as TOOLS_ROWS

# The approved place of every key: (page tab, group tab, order). A row not listed here and a
# listed row standing elsewhere both fail the test. The `local` page belongs to a plugin, and
# the `tokens` tab is drawn by the page itself, not from a row.
_PLACES = {
    'badges.new_days': ('tools', 'tools', 10),
    'badges.improved_days': ('tools', 'tools', 20),
    'badges.error_processed_days': ('tools', 'tools', 25),
    'badges.event_processed_days': ('tools', 'tools', 26),
    'unused.project_days': ('tools', 'tools', 30),
    'unused.universal_days': ('tools', 'tools', 40),
    'search.found_min_percent': ('search', 'needs', 10),
    'search.weak_min_percent': ('search', 'needs', 20),
    'search.ambiguous_margin': ('search', 'needs', 30),
    'search.choices_k': ('search', 'needs', 40),
    'search.choice_link_minutes': ('search', 'needs', 50),
    'search.choice_link_calls': ('search', 'needs', 60),
    'search.collections_order': ('search', 'needs', 70),
    'loop.enabled': ('search', 'candidates', 80),
    'loop.create_mode': ('search', 'candidates', 90),
    'loop.quiet_hours': ('search', 'candidates', 100),
    'loop.ask_every': ('search', 'candidates', 110),
    'loop.daily_max': ('search', 'candidates', 120),
    'loop.min_weight': ('search', 'candidates', 130),
    'loop.create_min_occurrences': ('search', 'candidates', 140),
    'loop.create_min_sessions': ('search', 'candidates', 150),
    'loop.create_min_days': ('search', 'candidates', 160),
    'loop.create_chain_days': ('search', 'candidates', 165),
    'loop.answer_later_days': ('search', 'candidates', 170),
    'loop.answer_keep_days': ('search', 'candidates', 180),
    'badges.candidate_processed_days': ('search', 'candidates', 185),
    'loop.universal_checkout': ('search', 'universal', 190),
    'loop.universal_create_mode': ('search', 'universal', 200),
    'loop.universal_min_occurrences': ('search', 'universal', 210),
    'loop.universal_min_sessions': ('search', 'universal', 220),
    'loop.universal_min_days': ('search', 'universal', 230),
    'memory.similarity': ('search', 'memory', 240),
    'unused.memory_days': ('search', 'memory', 250),
    'badges.recipe_new_days': ('search', 'recipes', 260),
    'unused.recipe_days': ('search', 'recipes', 270),
    'loop.improve_min_occurrences': ('retro', 'proposals', 10),
    'loop.archive_days': ('retro', 'proposals', 20),
    'badges.proposal_processed_days': ('retro', 'proposals', 25),
    'retro.channels': ('retro', 'reports', 30),
    'tests.workers': ('tests', 'full_run', 10),
    'tests.slots': ('tests', 'full_run', 20),
    'tests.memory_limit_mb': ('tests', 'full_run', 30),
    'tests.fast': ('tests', 'full_run', 40),
    'tests.dist': ('tests', 'full_run', 50),
    'tests.sandbox_keep_failed': ('tests', 'failed_runs', 60),
    'tests.sandbox_keep_max_age_hours': ('tests', 'failed_runs', 70),
    'tests.slow_seconds': ('tests', 'slow_and_heavy', 80),
    'tests.memory_mib': ('tests', 'slow_and_heavy', 90),
    'release.lost_rules': ('lekalo14', 'runs', 10),
    'hooks.titles': ('hooks', 'clacoto_hooks', 10),
    'hooks.title_colours': ('hooks', 'clacoto_hooks', 20),
    'hooks.badges': ('hooks', 'claude_hooks', 30),
    'hooks.outcomes_off': ('hooks', 'claude_hooks', 40),
    'hooks.widgets_off': ('hooks', 'widgets', 50),
    'hooks.widgets_on': ('hooks', 'widgets', 60),
    'hooks.group_colours': ('hooks', 'widgets', 70),
    'tests.check_timeout_s': ('deploy', 'landings', 10),
    'tests.log_keep': ('deploy', 'landings', 20),
    'release.joint_workers': ('deploy', 'releases', 30),
    'api.port': ('dashboard', 'api', 10),
}


def test_the_contract_pages_are_the_ones_the_store_names():
    """Every page a row stands on exists in the store's page contract, with its groups."""
    rows = _all_rows()
    assert {row.tab for row in rows.values()} <= set(CONFIG_SETTING_PAGE_TABS)
    for row in rows.values():
        assert row.group in CONFIG_SETTING_PAGE_GROUPS.get(row.tab, {}), \
            f'{row.key}: group {row.group!r} is not a tab of page {row.tab!r}'


def test_every_row_stands_exactly_where_the_mock_put_it():
    """Each key answers with the mock's page, tab and place; no row stands outside the map."""
    rows = _all_rows()
    assert set(rows) == set(_PLACES), (f'declared {sorted(set(rows) - set(_PLACES))} vs '
                                        f'mock {sorted(set(_PLACES) - set(rows))}')
    for key, (tab, group, order) in _PLACES.items():
        row = rows[key]
        assert (row.tab, row.group, row.order) == (tab, group, order), key


def test_every_row_names_itself_and_says_what_it_does():
    """Label, short (empty or at most 26 characters) and help agree with the contract shape."""
    for key, row in _all_rows().items():
        assert row.label and row.label.strip(), key
        assert row.help and row.help.strip(), key
        assert len(row.help) >= 30, f'{key}: the help is too short to say anything'
        assert len(row.short) <= CONFIG_SETTING_SHORT_MAX, f'{key}: short {row.short!r}'
        assert not row.short or row.short != row.label, f'{key}: short repeats the label'


def test_places_never_collide_and_groups_stand_together():
    """One order per page, and every group's rows are consecutive on the page's line."""
    by_tab: dict = {}
    for row in _all_rows().values():
        by_tab.setdefault(row.tab, []).append(row)
    for tab, one_page in by_tab.items():
        orders = [row.order for row in one_page]
        assert len(set(orders)) == len(orders), f'{tab}: orders collide'
        seen_groups: list = []
        for row in sorted(one_page, key=lambda one: one.order):
            if not seen_groups or seen_groups[-1] != row.group:
                assert row.group not in seen_groups, f'{tab}: group {row.group} is split'
                seen_groups.append(row.group)


def test_the_page_view_carries_the_short_name(tmp_path, monkeypatch):
    """`config_setting_state` returns `short` beside `label`, so the page can draw both lists."""
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    state = config_setting_state(env={})
    row = state['rows']['badges.new_days']
    assert row['short'] == 'New for' and row['label'] == 'Tool is new for'
    row = state['rows']['tests.workers']
    assert row['short'] == '' and row['label'] == 'Workers per run'


@pytest.mark.parametrize('key', ['report.refresh_s', 'dashboard.kit_url', 'tmp.stale_hours'])
def test_a_stored_value_of_a_retired_key_lists_as_no_longer_used(tmp_path, monkeypatch, key):
    """A key the page dropped does not break reading: it lands in `orphaned`, defaults answer."""
    store = tmp_path / 'settings.json'
    store.write_text(json.dumps({'schema': 1, 'values': {key: 11}, 'meta': {}}),
                     encoding='utf-8')
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(store))
    state = config_setting_state(env={})
    assert key in state['orphaned']
    assert key not in state['rows']


def _all_rows():
    return {row.key: row for row in list(CORE_ROWS) + list(TOOLS_ROWS)}
