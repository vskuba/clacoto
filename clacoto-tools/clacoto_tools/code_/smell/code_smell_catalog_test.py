"""Checks for `code_smell_catalog`: registry integrity — ids, names, languages, thresholds, and the catalog in step with the detectors."""
from clacoto_tools.code_.smell.code_smell_catalog import (
    CODE_SMELL_CATALOG, CODE_SMELL_LANGUAGES, CODE_SMELL_SEVERITIES, CODE_SMELL_SEVERITY_HIGH_RATIO,
    CODE_SMELL_SEVERITY_MEDIUM_RATIO,
)
from clacoto_tools.code_.smell.code_smell import CODE_SMELL_DETECTORS, code_smell_detect_severity


def test_catalog_ids_are_unique_and_each_entry_is_complete():
    """Every catalog entry has a unique id, a name and a description — the registry is one place."""
    ids = [entry['id'] for entry in CODE_SMELL_CATALOG]
    assert len(ids) == len(set(ids))
    for entry in CODE_SMELL_CATALOG:
        assert entry['id'] and entry['name'] and entry['desc']
        assert set(entry) == {'id', 'name', 'desc', 'languages', 'thresholds'}


def test_catalog_languages_come_from_the_registry():
    """Every smell names languages from `CODE_SMELL_LANGUAGES` — none invented, none empty."""
    for entry in CODE_SMELL_CATALOG:
        assert entry['languages'], entry['id']
        assert set(entry['languages']) <= set(CODE_SMELL_LANGUAGES), entry['id']


def test_catalog_thresholds_are_positive_numbers():
    """Every threshold is a positive number — a smell with a zero or text threshold is a bug."""
    for entry in CODE_SMELL_CATALOG:
        assert entry['thresholds'], entry['id']
        for key, value in entry['thresholds'].items():
            assert isinstance(value, (int, float)) and not isinstance(value, bool), (entry['id'], key)
            assert value > 0, (entry['id'], key)


def test_catalog_and_detectors_are_in_step_both_ways():
    """Every catalog id has a detector and every detector has a catalog entry — the two lists match."""
    assert set(CODE_SMELL_DETECTORS) == {entry['id'] for entry in CODE_SMELL_CATALOG}


def test_severities_are_three_distinct_words():
    """The severity scale is three distinct words — high, medium, low."""
    assert len(CODE_SMELL_SEVERITIES) == len(set(CODE_SMELL_SEVERITIES)) == 3
    assert CODE_SMELL_SEVERITY_HIGH_RATIO > CODE_SMELL_SEVERITY_MEDIUM_RATIO > 1.0


def test_severity_is_one_ratio_rule_for_every_smell():
    """`code_smell_detect_severity` is the single rule: 2x its threshold is high, 1.5x medium, the rest low."""
    assert code_smell_detect_severity(10, 5) == 'high'      # exactly 2.0x
    assert code_smell_detect_severity(12, 5) == 'high'      # above 2.0x
    assert code_smell_detect_severity(6, 4) == 'medium'     # exactly 1.5x
    assert code_smell_detect_severity(8, 5) == 'medium'     # 1.6x
    assert code_smell_detect_severity(6, 5) == 'low'        # 1.2x
    assert code_smell_detect_severity(5, 5) == 'low'        # exactly at the threshold
    assert code_smell_detect_severity(3, 0) == 'high'       # a zero threshold takes any positive measure