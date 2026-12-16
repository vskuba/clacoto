"""Tests for `code_change`: which lines a change really touched, and which only moved.

Search: code_change tests, move-aware ranges tests, changed map tests.
"""
import subprocess
import textwrap
from pathlib import Path

from clacoto.code_.code_change import (code_change_map, code_change_ranges,
                                       code_change_stops)


# ————— code_change_ranges —————

def test_ranges_a_pure_move_leaves_nothing_changed():
    """Two blocks trade places: every line is carried to a new spot, nothing is written
    — the ranges come out empty."""
    base = textwrap.dedent('''
        def go():
            """Goes."""
            return 1


        def stop():
            """Stops."""
            return 2
    ''').lstrip('\n')
    now = textwrap.dedent('''
        def stop():
            """Stops."""
            return 2


        def go():
            """Goes."""
            return 1
    ''').lstrip('\n')

    assert code_change_ranges(base, now) == []


def test_ranges_an_edit_owes_the_line():
    """One line rewritten: the range covers exactly it."""
    base = 'def go():\n    """Goes."""\n    return 1\n'
    now = 'def go():\n    """Goes far."""\n    return 1\n'

    assert code_change_ranges(base, now) == [(2, 2)]


def test_ranges_an_edit_and_a_move_keep_the_edit():
    """A definition edited and moved: the edited line still owes the rule, the carried
    lines do not."""
    base = textwrap.dedent('''
        def go():
            """Goes."""
            return 1


        def stop():
            """Stops."""
            return 2
    ''').lstrip('\n')
    now = textwrap.dedent('''
        def stop():
            """Stops."""
            return 2


        def go():
            """Goes far."""
            return 1
    ''').lstrip('\n')

    ranges = code_change_ranges(base, now)

    # `go` sits at lines 6-8 in `now` with its edited docstring at line 7; `stop` at 1-3.
    assert any(start <= 7 <= last for start, last in ranges)
    assert not any(start <= 3 and 1 <= last for start, last in ranges)


def test_ranges_a_reindented_move_keeps_the_definition_out():
    """A definition whose text shifted (a new seam) but whose body is the same: the
    definition pass keeps its lines out of the ranges."""
    base = textwrap.dedent('''
        def helper():
            """Helps."""
            return 1


        class Box:
            """A box."""
    ''').lstrip('\n')
    now = textwrap.dedent('''
        class Box:
            """A box."""


        def helper():
            """Helps."""
            return 1
    ''').lstrip('\n')

    ranges = code_change_ranges(base, now)

    # `helper` sits at lines 5-7 in `now`; no range may cover its lines.
    assert not any(start <= 7 and 5 <= last for start, last in ranges)


def test_ranges_a_pure_addition_owes_every_added_line():
    """A block appended below the old one: every added line is a change."""
    base = 'def go():\n    """Goes."""\n    return 1\n'
    now = base + '\n\ndef stop():\n    """Stops."""\n    return 2\n'

    assert code_change_ranges(base, now) == [(4, 8)]


def test_ranges_a_docstring_only_edit_is_not_a_code_change():
    """A function whose sole edit is its docstring: the full reading owes the lines, the
    docstring-stripped reading owes nothing — the code rules must not stop on it."""
    base = 'def go():\n    """Goes."""\n    return 1\n'
    now = 'def go():\n    """Goes.\n\n    Search: go the thing.\n    """\n    return 1\n'

    assert code_change_ranges(base, now) == [(2, 5)]
    assert code_change_ranges(base, now, strip_docstrings=True) == []


def test_ranges_a_module_docstring_edit_is_not_a_code_change():
    """The module's own docstring edited: the code reading drops it too — a module Search
    line is not a code change."""
    base = '"""Mod: goes.\n\nSearch: old go.\n"""\n\n\ndef go():\n    """Goes."""\n    return 1\n'
    now = base.replace('Search: old go.', 'Search: old go, go the thing.')

    assert code_change_ranges(base, now) == [(3, 3)]
    assert code_change_ranges(base, now, strip_docstrings=True) == []


def test_ranges_a_code_edit_survives_docstring_stripping():
    """A real code edit still owes its line under the stripped reading — stripping the
    docstrings does not blind the code rules to a body change."""
    base = 'def go():\n    """Goes."""\n    return 1\n'
    now = 'def go():\n    """Goes."""\n    return 2\n'

    assert code_change_ranges(base, now, strip_docstrings=True) == [(3, 3)]


def test_ranges_a_docstring_and_code_edit_keeps_only_the_code():
    """Both a docstring and a body line edited: the stripped reading keeps the body line
    and drops the docstring lines."""
    base = 'def go():\n    """Goes."""\n    return 1\n'
    now = 'def go():\n    """Goes far.\n\n    Search: go.\n    """\n    return 2\n'

    ranges = code_change_ranges(base, now, strip_docstrings=True)

    # The body edit lands on the last line of `now` (line 6); no docstring line remains.
    assert ranges == [(6, 6)]


# ————— code_change_map —————

def test_map_a_moved_file_reads_clean(tmp_path):
    """A file whose only change is a move: not new, no changed lines."""
    repo = _repo(tmp_path)
    _write(repo / 'note_book.py', _note_book_base())
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'base')

    _write(repo / 'note_book.py', _note_book_moved())

    moved = code_change_map(repo)

    assert moved[str((repo / 'note_book.py').resolve())] == {'new': False, 'ranges': [], 'code_ranges': []}


def test_map_a_staged_move_reads_clean(tmp_path):
    """The move sits in the index: the `--cached` plan reads it the same way, with no
    spurious ranges on top of the working-tree reading."""
    repo = _repo(tmp_path)
    _write(repo / 'note_book.py', _note_book_base())
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'base')

    _write(repo / 'note_book.py', _note_book_moved())
    _git(repo, 'add', '-A')

    moved = code_change_map(repo)

    assert moved[str((repo / 'note_book.py').resolve())]['ranges'] == []


def test_map_an_untracked_file_is_new(tmp_path):
    """A file git has never seen: new, nothing to read ranges from."""
    repo = _repo(tmp_path)
    _write(repo / 'brand_new.py', '"""Brand: new things."""\n')

    moved = code_change_map(repo)

    assert moved[str((repo / 'brand_new.py').resolve())] == {'new': True, 'ranges': [], 'code_ranges': []}


def test_map_a_staged_new_file_is_new(tmp_path):
    """A file added to the index with no commit yet: new — every line in it is a change."""
    repo = _repo(tmp_path)
    _write(repo / 'brand_new.py', _note_book_base())
    _git(repo, 'add', '-A')

    moved = code_change_map(repo)

    assert moved[str((repo / 'brand_new.py').resolve())] == {'new': True, 'ranges': [], 'code_ranges': []}


def test_map_a_pure_rename_leaves_the_content_alone(tmp_path):
    """A file git moved without touching a line: in the map, not new, nothing changed —
    every finding in it keeps its debt."""
    repo = _repo(tmp_path)
    _write(repo / 'note_book.py', _note_book_base())
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'base')

    _git(repo, 'mv', 'note_book.py', 'notepad.py')

    moved = code_change_map(repo)

    assert moved[str((repo / 'notepad.py').resolve())] == {'new': False, 'ranges': [], 'code_ranges': []}


def test_map_outside_a_repository_is_none(tmp_path):
    """No history to compare: the map is None and the caller treats everything as fresh."""
    spot = tmp_path / 'loose'
    spot.mkdir()
    _write(spot / 'mod.py', 'def go():\n    """Goes."""\n    return 1\n')

    assert code_change_map(spot) is None


# ————— code_change_stops —————

def test_stops_a_new_file_owes_everything():
    """A new file has no old version to advise: any line, or the file itself, stops."""
    change = {'new': True, 'ranges': []}

    assert code_change_stops(change, 7) and code_change_stops(change)


def test_stops_an_absent_change_owes_everything():
    """No history to compare — the caller has no basis to advise."""
    assert code_change_stops(None, 7)


def test_stops_a_changed_line_stops_and_a_carried_line_does_not():
    """A finding on a really changed line stops; one on a carried line keeps its debt;
    a file that only moved advises as a whole."""
    change = {'new': False, 'ranges': [(3, 5)]}

    assert code_change_stops(change, 4)
    assert not code_change_stops(change, 9)
    assert code_change_stops(change)
    assert not code_change_stops({'new': False, 'ranges': []})


# ————— the fixture stand —————

def _note_book_base() -> str:
    """The note_book module before the move: save leads, load follows."""
    return _note_book('''def note_book_save(note: str) -> None:
    """Puts one note into the notebook."""
    _note_book_write(note)


def note_book_load() -> str:
    """Reads the notebook back."""
    return ''
''')


def _note_book_moved() -> str:
    """The same module after the move: load leads, save follows — only place changed."""
    return _note_book('''def note_book_load() -> str:
    """Reads the notebook back."""
    return ''


def note_book_save(note: str) -> None:
    """Puts one note into the notebook."""
    _note_book_write(note)
''')


def _note_book(blocks: str) -> str:
    """The note_book module around its public blocks: the docstring above, the private
    helper below — the fixture stand the map tests build on."""
    return f'''"""Notebook: keeps notes.

Search: notebook save.
"""


{blocks}

def _note_book_write(note: str) -> None:
    """Writes one note."""
'''


def _repo(tmp_path) -> Path:
    """A throwaway repository: the change map has no other home."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')

    return repo


def _write(path: Path, text: str) -> None:
    """One file in the fixture, trailing newline included."""
    path.write_text(text if text.endswith('\n') else text + '\n', encoding='utf-8')


def _git(root: Path, *args: str) -> None:
    """One git call in a throwaway repository: identity per call, never configured."""
    subprocess.run(['git', '-c', 'user.name=test', '-c', 'user.email=test@example.invalid',
                    '-c', 'commit.gpgsign=false', '-C', str(root), *args],
                   capture_output=True, text=True, check=True)