"""The report has values and their change only: no goal key, no status by a threshold."""

import ast
import json
from pathlib import Path

from clacoto.tool_.tool_stats import _tool_stats_sections


ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / 'src' / 'clacoto' / 'tool_'
THRESHOLD_KEYS = {'goal', 'warn_rule', 'state_rule', 'break_rule', 'broken_rule'}
REMOVED_GOAL_NAMES = (
    'TOOL_STATS_OVERVIEW_GOALS', 'TOOL_STATS_GOALS_FILE', 'TOOL_STATS_GOALS_ENV',
    'tool_stats_overview_goals', 'report_goals.json', 'CLACOTO_REPORT_GOALS',
)


def _dict_keys(node):
    """Yield every literal dictionary key in the subtree, with its line."""
    for item in ast.walk(node):
        if isinstance(item, ast.Dict):
            for key in item.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    yield key.value, item.lineno


def _walk(node, path=''):
    """Yield (path, mapping) for every mapping in the model sections."""
    if isinstance(node, dict):
        yield path, node
        for key, value in node.items():
            yield from _walk(value, f'{path}.{key}')
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk(value, f'{path}[{index}]')


def test_report_model_carries_no_goal_and_no_threshold_status():
    """No widget or section mapping carries a goal or a threshold-status field; KPI tiles carry no rule."""
    for section in _tool_stats_sections():
        for path, mapping in _walk(section, section['id']):
            assert not (THRESHOLD_KEYS & set(mapping)), (path, THRESHOLD_KEYS & set(mapping))
            if mapping.get('type') == 'kpi':
                assert 'rule' not in mapping, path


def test_report_modules_carry_no_goal_key_or_removed_goal_helpers():
    """Every report module is free of the literal `goal` key and of the removed goal tables and loader."""
    modules = [path for path in sorted(REPORT_DIR.glob('tool_stats*.py'))
               if not path.name.endswith('_test.py')]
    assert modules
    for path in modules:
        source = path.read_text(encoding='utf-8')
        tree = ast.parse(source, filename=str(path))
        assert not [line for key, line in _dict_keys(tree) if key == 'goal'], path
        for name in REMOVED_GOAL_NAMES:
            assert name not in source, (path, name)


def test_time_has_no_cut_target_flag_or_verdict_sentence():
    """The Time page has no cut-next flag, target check or verdict sentence reading one."""
    sections = _tool_stats_sections()
    time = next(section for section in sections if section['id'] == 'time')
    widgets = {widget['id']: widget for widget in time['widgets']}
    assert 'time_flags' not in widgets and 'time_verdict' not in widgets
    blob = json.dumps(sections)
    for gone in ('time_cut', 'over_target', 'Cut next', 'above the category target'):
        assert gone not in blob, gone


def test_report_has_no_limit_knobs_and_no_limit_comparing_flag_checks():
    """No widget shows a read-only limit table; flag checks that compared with our limits are gone."""
    sections = _tool_stats_sections()
    widgets = [widget for section in sections for widget in section.get('widgets') or []]
    assert not [widget for widget in widgets if widget.get('type') == 'knobs']
    blob = json.dumps(sections)
    for gone in ('Current thresholds', 'tool_knobs', 'search_knobs', 'recipe_knobs',
                 'time_knobs', 'retro_thresholds', 'tests_notes'):
        assert gone not in blob, gone
    rules = [rule for widget in widgets if widget.get('type') == 'flags'
             for rule in widget.get('rules') or []]
    assert not ({rule.get('check') for rule in rules}
                & {'over_target', 'cap_share', 'map_grew', 'stat_map'})
    assert not ({rule['id'] for rule in rules}
                & {'time_cut', 'memory', 'repo_grew', 'budget', 'slow_event'})


def test_env_registry_has_no_report_goals_setting():
    """The removed report-goals environment setting is gone from the registry and its generated page."""
    registry = ROOT / 'clacoto-tools' / 'clacoto_tools' / 'config_' / 'config_env.py'
    page = ROOT / 'clacoto-tools' / 'docs' / 'reference' / 'env_registry.md'
    assert 'CLACOTO_REPORT_GOALS' not in registry.read_text(encoding='utf-8')
    assert 'CLACOTO_REPORT_GOALS' not in page.read_text(encoding='utf-8')
