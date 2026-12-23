"""Tests for pattern_lint: cards, report, allow markers, live gating and the command."""
from pathlib import Path

from clacoto.pattern_.pattern_lint import (_pattern_lint_main, pattern_lint_cards,
                                           pattern_lint_findings, pattern_lint_format,
                                           pattern_lint_report)


def test_pattern_lint_cards_lists_every_kind():
    """The package exposes the plugin, skill, pattern, service, setting and event cards."""
    cards = pattern_lint_cards()
    assert {card['entity'] for card in cards} == {'plugin', 'skill', 'pattern', 'service',
                                                    'setting', 'event'}


def test_pattern_lint_report_finds_a_bad_skill(tmp_path):
    """A missing relative link is a stop finding in the report."""
    _skill(tmp_path, 'See [the guide](../../docs/guide/missing.md).')
    report = pattern_lint_report(tmp_path)
    assert report['files'] == 1
    assert any(row['kind'] == 'skill_link' for row in report['findings'])


def test_pattern_lint_findings_keeps_each_record_line():
    """The helper flattens several findings per file and keeps the record line."""
    items = [(3, {'name': 'a'}), (9, {'name': 'b'})]

    def check(item):
        if item['name'] == 'a':
            return [{'expected': 'x', 'found': 'y'}, {'expected': 'z', 'found': 'w'}]
        return {'expected': 'only', 'found': 'one', 'line': 11}

    found = pattern_lint_findings(items, check)
    assert [one['line'] for one in found] == [3, 3, 11]
    assert [one['expected'] for one in found] == ['x', 'z', 'only']


def test_pattern_lint_allow_silences_a_finding(tmp_path):
    """A valid marker with a reason silences the rule and is counted."""
    _skill(tmp_path, 'See [the guide](../../docs/guide/missing.md).\n\n'
                     '<!-- pattern_lint: allow skill_link — the page is a sample -->\n')
    report = pattern_lint_report(tmp_path)
    assert report['findings'] == []
    assert report['exceptions'] == 1


def test_pattern_lint_allow_without_reason_stops(tmp_path):
    """A marker without a reason is itself a stop finding."""
    _skill(tmp_path, '<!-- pattern_lint: allow skill_link -->\n')
    report = pattern_lint_report(tmp_path)
    assert any(row['kind'] == 'allow' and row['level'] == 'stop'
               for row in report['findings'])


def test_pattern_lint_stale_allow_stops(tmp_path):
    """A marker for a pattern rule that silences nothing is a stop."""
    _skill(tmp_path, '<!-- pattern_lint: allow skill_link — no finding here -->\n')
    report = pattern_lint_report(tmp_path)
    assert any(row['kind'] == 'allow' and row['level'] == 'stop'
               for row in report['findings'])


def test_pattern_lint_ignores_markers_for_other_lints(tmp_path):
    """A valid marker naming a non-pattern rule is not a pattern exception."""
    _skill(tmp_path, '<!-- pattern_lint: allow command — docs_lint marker -->\n')
    report = pattern_lint_report(tmp_path)
    assert report['exceptions'] == 0
    assert not any(row['kind'] == 'allow' for row in report['findings'])


def test_pattern_lint_live_gating(tmp_path):
    """A live rule runs only with live on."""
    target = _write_sample(tmp_path, 'note.txt', 'a note\n')

    def run(_path):
        return [{'line': 1, 'expected': 'x', 'found': 'y'}]

    card = {
        'entity': 'probe',
        'page': 'probe',
        'match': lambda path: Path(path) == target,
        'rules': {'probe_live': {'level': 'stop', 'checked': 'live', 'run': run}},
    }
    assert pattern_lint_report(target, cards=[card], live=False)['findings'] == []
    found = pattern_lint_report(target, cards=[card], live=True)['findings']
    assert len(found) == 1
    assert found[0]['kind'] == 'probe_live'


def test_pattern_lint_format_shows_both_values_and_counts():
    """The text format carries expected, found, the counts and the summary."""
    rows = [{'file': 'a.py', 'line': 3, 'kind': 'probe', 'level': 'stop',
             'what': 'expected x, found y', 'hint': 'fix it'}]
    text = pattern_lint_format(rows, {'files': 1, 'exceptions': 2})
    assert 'a.py:3: stop probe: expected x, found y' in text
    assert '    fix it' in text
    assert 'files: 1, exceptions: 2' in text
    assert '1 stop findings' in text


def test_pattern_lint_main_exits_on_stop_and_passes_clean(tmp_path, capsys):
    """The command exits 1 on a stop and 0 on a clean skill."""
    clean = tmp_path / 'clean'
    _skill(clean)
    assert _pattern_lint_main([str(clean)]) == 0
    bad = tmp_path / 'bad'
    _skill(bad, 'See [the guide](../../docs/guide/missing.md).')
    assert _pattern_lint_main([str(bad)]) == 1
    assert 'skill_link' in capsys.readouterr().out


def _write_sample(root, rel, text):
    """One file of a sample repository; the tests of every pattern card share it."""
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def _skill(root, body=''):
    return _write_sample(root, 'skills/sample/SKILL.md',
                  '---\nname: sample\ndescription: A sample skill.\n---\n\n' + body)
