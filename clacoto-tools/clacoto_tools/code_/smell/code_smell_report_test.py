"""Checks for `code_smell_report`: the text report's sections and evidence lines, the JSON report's shape."""
import json

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.smell.code_smell_catalog import CODE_SMELL_CATALOG
from clacoto_tools.code_.smell.code_smell import code_smell_detect
from clacoto_tools.code_.smell.code_smell_report import code_smell_report_json, code_smell_report_text


def test_text_report_has_a_header_and_a_section_per_smell(tmp_path):
    """The text report opens with the label and counts, then one section per catalog smell."""
    report = _fixture(tmp_path)

    text = code_smell_report_text(report)

    lines = text.splitlines()
    assert lines[0] == f'Smell report — {tmp_path}'
    assert 'files' in lines[1] and 'findings:' in lines[1]
    for entry in CODE_SMELL_CATALOG:
        assert f'{entry["name"]} ({entry["id"]})' in text
        assert ', '.join(entry['languages']) in text


def test_text_report_shows_findings_with_severity_file_line_and_evidence(tmp_path):
    """Each finding is one `severity file:line detail` line with its evidence indented under it."""
    report = _fixture(tmp_path)

    text = code_smell_report_text(report)

    finding = report['findings'][0]
    assert f'{finding["severity"]:<6}  {finding["file"]}:{finding["line"]}' in text
    assert finding['detail'] in text
    assert 'keys:' in text and 'files:' in text          # the key family evidence, indented


def test_text_report_marks_smells_without_findings(tmp_path):
    """A smell with no findings still gets its section, saying so — the catalog is fully shown."""
    _write(tmp_path, 'tiny.py', 'def tiny(a):\n    return a\n')

    text = code_smell_report_text(code_smell_detect(tmp_path))

    for entry in CODE_SMELL_CATALOG:
        assert f'{entry["name"]} ({entry["id"]})' in text
    assert '(no findings)' in text                        # at least one smell found nothing


def test_text_report_ends_with_the_parse_errors(tmp_path):
    """Files that did not parse cleanly are listed in their own section at the end."""
    _write(tmp_path, 'broken.py', 'def f(\n')
    _write(tmp_path, 'good.py', 'class Good:\n    pass\n')

    text = code_smell_report_text(code_smell_detect(tmp_path))

    assert 'did not parse cleanly' in text
    assert 'broken.py' in text


def test_json_report_is_the_report_dict(tmp_path):
    """The JSON report parses back to the same report — every key survives the round trip."""
    report = _fixture(tmp_path)

    loaded = json.loads(code_smell_report_json(report))

    assert set(loaded) == set(report)
    assert loaded['counts'] == report['counts']
    assert loaded['findings'] == report['findings']
    assert loaded['errors'] == report['errors']


def test_reports_are_stable_for_the_same_input(tmp_path):
    """The same input renders the same text twice — the report is stable for a diff."""
    report = _fixture(tmp_path)

    assert code_smell_report_text(report) == code_smell_report_text(code_smell_detect(tmp_path))


def _write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def _fixture(tmp_path):
    _write(tmp_path, 'wide.py', 'def wide(a, b, c, d, e, f, g):\n    return a\n')
    _write(tmp_path, 'one.py', "row = {'name': 1, 'size': 2, 'color': 3}\n")
    _write(tmp_path, 'two.py', "row = {'name': 9, 'size': 8, 'color': 7}\n")
    return code_smell_detect(tmp_path)