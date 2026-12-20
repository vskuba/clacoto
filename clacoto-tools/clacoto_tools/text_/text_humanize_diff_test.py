"""Tests for `text_humanize_diff` — offline, on two tiny pages."""
import pytest

from clacoto_tools.text_.text_humanize_diff import text_humanize_diff_html

A = '<html><body><h2><span>1</span>Summary</h2><p>It is worth noting that <b>all</b> is well.</p><p>No edits.</p></body></html>'
B = A.replace('It is worth noting that ', '')


def test_only_changed_blocks_with_word_marks():
    got = text_humanize_diff_html(A, B)
    assert got['changed'] == 1 and got['total'] == 3
    assert '<del>It is worth noting that ' in got['html'] and 'No edits' not in got['html']
    assert '1 Summary' in got['html'] and ' .' not in got['html'].split('<main>')[1]


def test_markup_mismatch_refused():
    with pytest.raises(ValueError, match='diverged'):
        text_humanize_diff_html(A, B.replace('<p>No edits.</p>', ''))
