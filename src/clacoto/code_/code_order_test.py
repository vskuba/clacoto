"""Checks for `code_order`: the order of lines across files, misses, first occurrence."""
from clacoto.code_.code_order import code_order


def test_lines_in_order_are_ok(tmp_path):
    path = tmp_path / 'flow.md'
    path.write_text('# Title\n\nstep_one here\n\nstep_two here\n', encoding='utf-8')

    got = code_order(path, ['Title', 'step_one', 'step_two'])

    assert got['ok'] is True
    assert got['missed'] == []
    assert [(one['item'], one['line'], one['file']) for one in got['places']] == [
        ('Title', 1, 'flow.md'), ('step_one', 3, 'flow.md'), ('step_two', 5, 'flow.md')]


def test_swapped_lines_not_ok_but_places_kept(tmp_path):
    path = tmp_path / 'flow.md'
    path.write_text('step_one here\n\nstep_two here\n', encoding='utf-8')

    got = code_order(path, ['step_two', 'step_one'])

    assert got['ok'] is False
    # the order of places — as asked, not as in the file: by it the verdict is made.
    assert [one['item'] for one in got['places']] == ['step_two', 'step_one']


def test_missed_item_listed_and_rest_measured(tmp_path):
    path = tmp_path / 'f1.txt'
    path.write_text('alpha\n', encoding='utf-8')

    got = code_order([path], ['alpha', 'omega'])

    assert got['ok'] is True
    assert got['missed'] == ['omega']
    assert [one['item'] for one in got['places']] == ['alpha']


def test_first_occurrence_wins_docstring_above_counts(tmp_path):
    path = tmp_path / 'mod.py'
    path.write_text('def build():\n    """step is assembled below."""\n'
                    '    return step()\n', encoding='utf-8')

    got = code_order(path, ['step'])

    # the line does not know it is a docstring: the first occurrence counts as the place.
    assert got['places'][0]['line'] == 2


def test_multiple_files_read_in_given_order(tmp_path):
    first = tmp_path / 'a.md'
    first.write_text('shared\nalpha\n', encoding='utf-8')
    second = tmp_path / 'b.md'
    second.write_text('beta\nshared\n', encoding='utf-8')

    got = code_order([first, second], ['shared', 'alpha', 'beta'])

    # `shared` is taken from the first file — it is earlier in the reading order.
    assert got['ok'] is True
    assert [one['file'] for one in got['places']] == ['a.md', 'a.md', 'b.md']
    assert [one['line'] for one in got['places']] == [1, 2, 1]
