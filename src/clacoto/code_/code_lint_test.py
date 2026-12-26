"""Checks for `code_lint`: the tool pattern — order, names, docstrings, Search lines.

One test per rule, a good fixture and a bad one; the order half carries over from
`code_def_order` byte for byte — its findings, report lines, and `--fix` refusals must
not have changed while the module grew. The diff half pins the stop/look split: new and
changed code owes the pattern, the old code only hears about it.

Search: code_lint tests, tool pattern checks tests, lint rules fixtures.
"""
import importlib.util
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from clacoto.code_.code_lint import (CODE_LINT_ALIAS_REGISTRATION, CODE_LINT_ALIAS_USE,
                                     CODE_LINT_CLI, CODE_LINT_CYRILLIC,
                                     CODE_LINT_DOCSTRING, CODE_LINT_ENV,
                                     CODE_LINT_FILE_ACTION,
                                     CODE_LINT_FOLDER_WORD, CODE_LINT_GRAMMAR,
                                     CODE_LINT_HOOK_BUDGET, CODE_LINT_HOOK_FUNC,
                                     CODE_LINT_HOOK_IMPORT,
                                     CODE_LINT_HOOK_IO, CODE_LINT_HOOK_KINDS,
                                     CODE_LINT_HOOK_NAME, CODE_LINT_HOOK_ROOT,
                                     CODE_LINT_HOOK_SHAPE, CODE_LINT_HOOK_VALVE,
                                     CODE_LINT_MAIN_LATE, CODE_LINT_PACKAGE_DIR,
                                     CODE_LINT_PREFIX, CODE_LINT_PUBLIC_LATE,
                                     CODE_LINT_SEARCH, CODE_LINT_TEST,
                                     CODE_LINT_TEST_ASSERT, CODE_LINT_TEST_CLOCK,
                                     CODE_LINT_TEST_DOCSTRING,
                                     CODE_LINT_TEST_DUPLICATE, CODE_LINT_TEST_KINDS,
                                     CODE_LINT_TEST_NAME, CODE_LINT_TEST_NETWORK,
                                     CODE_LINT_TEST_SHAPE,
                                     CODE_LINT_ORDER_KINDS, code_lint,
                                     code_lint_coverage, code_lint_fix, code_lint_format,
                                     code_lint_is_hook)

# A module that breaks no rule: docstring with Search, a public named by the file's
# prefix and carrying its own Search, the private below it. The fixtures that check one
# rule start from this shape so nothing else rings.
GOOD = '''
    """A notebook of notes: keeps them and reads them back.

    Search: notebook save, notes read back.
    """


    def note_book_save(note: str) -> None:
        """Put one note into the notebook.

        Search: notebook save note.
        """
        _note_book_write(note)


    def _note_book_write(note: str) -> None:
        return None
'''

# A runnable tool: the guard, argparse, the docstring contract — everything §3 asks of
# a module that answers on the command line.
TOOL = '''
    """Takes a note: the runnable entry of the notebook.

    Search: take a note tool.

    Run: python -m note_take --text "..."
    """
    import argparse
    import sys


    def note_take_run(text: str) -> int:
        """Take one note and store it.

        Search: take note run.
        """
        return 0


    def _main(argv) -> int:
        parser = argparse.ArgumentParser()
        parser.add_argument('--text')
        ns = parser.parse_args(argv)
        return note_take_run(ns.text or '')


    if __name__ == '__main__':
        raise SystemExit(_main(sys.argv[1:]))
'''

# A test file that breaks no test-profile rule: a module docstring saying what is covered,
# one `test_` function with a docstring and an assert. The test-profile fixtures start from
# this shape so only the rule under check rings. It needs `note_take.py` beside it for T1.
TEST_GOOD = '''
    """Checks for note_take: the note comes back as written."""


    def test_note_take_returns_the_note():
        """The note text is returned unchanged."""
        assert note_take_note('x') == 'x'
'''


# ————— the order rules, inherited from `code_def_order` —————

def test_clean_module_is_quiet(tmp_path):
    """The reference fixture: a compliant module yields no findings at all."""
    _file(tmp_path, 'note_book.py', GOOD)

    assert code_lint(tmp_path) == []


def test_public_after_private_def_is_flagged(tmp_path):
    """A public def below a private one is the order finding — both line numbers, scope module, level stop."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return 2
    ''')

    found = _order(tmp_path)

    assert [(one['name'], one['kind'], one['after'], one['scope']) for one in found] == \
        [('public_one', CODE_LINT_PUBLIC_LATE, '_helper', 'module')]
    assert found[0]['line'] == 5 and found[0]['after_line'] == 1
    assert found[0]['level'] == 'stop'          # order rules never downgraded


def test_header_constant_does_not_open_private_section(tmp_path):
    """A leading private constant does not open the private section, so a public def after it is clean."""
    _file(tmp_path, 'mod.py', '''
        _LIMIT = 5


        def public_one():
            return _LIMIT
    ''')

    assert _order(tmp_path) == []


def test_public_constant_after_private_def_is_flagged(tmp_path):
    """A public constant placed below a private def is flagged, named by the constant."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        PUBLIC = 2
    ''')

    found = _order(tmp_path)

    assert [(one['name'], one['after']) for one in found] == [('PUBLIC', '_helper')]


def test_class_body_is_checked_own_scope(tmp_path):
    """A class body is judged in its own scope: a dunder does not open the section, the late public method is flagged."""
    _file(tmp_path, 'mod.py', '''
        class Box:
            def __init__(self):
                return None


            def _priv(self):
                return 1


            def go(self):
                return 2
    ''')

    found = _order(tmp_path)

    # a dunder does not open the section; one flag — the `go` method, scope `Box`.
    assert [(one['name'], one['after'], one['scope']) for one in found] == \
        [('go', '_priv', 'Box')]


def test_nested_functions_are_left_alone(tmp_path):
    """Only top-level defs are ordered — a nested function raises no finding of its own."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            def inner():
                return 1
            return inner
    ''')

    found = _order(tmp_path)

    assert [one['name'] for one in found] == ['public_one']


def test_main_guard_must_be_last(tmp_path):
    """The __main__ guard is clean at the end and flagged when a def trails it."""
    _file(tmp_path, 'clean.py', '''
        def go():
            return 1


        if __name__ == '__main__':
            go()
    ''')
    _file(tmp_path, 'trailing.py', '''
        def go():
            return 1


        if __name__ == '__main__':
            go()


        def tail():
            return 2
    ''')

    assert _order(tmp_path / 'clean.py') == []

    found = _order(tmp_path / 'trailing.py')

    assert [(one['name'], one['kind'], one['after']) for one in found] == \
        [('__main__', CODE_LINT_MAIN_LATE, 'tail')]


def test_broken_file_silent_missing_path_raises(tmp_path):
    """A syntax-broken file is skipped silently; a missing path raises RuntimeError."""
    (tmp_path / 'broken.py').write_text('def (:\n', encoding='utf-8')

    assert code_lint(tmp_path) == []
    with pytest.raises(RuntimeError, match='no such path'):
        code_lint(tmp_path / 'nope')


# ————— the pattern rules, one section per kind —————

def test_module_docstring_required(tmp_path):
    """No docstring at all — the first finding, named by the file."""
    _file(tmp_path, 'note_book.py', GOOD.split('"""', 2)[2].lstrip('\n'))

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_DOCSTRING]

    assert len(found) == 1 and found[0]['level'] == 'stop'


def test_module_needs_a_search_line(tmp_path):
    """A summary without Search makes the module unfindable by the catalog — a finding."""
    _file(tmp_path, 'note_book.py', GOOD.replace(
        '    Search: notebook save, notes read back.\n', ''))

    found = [one for one in code_lint(tmp_path)
             if one['kind'] == CODE_LINT_SEARCH and one['name'] == 'note_book.py']

    assert len(found) == 1 and found[0]['line'] == 1


def test_public_function_needs_a_search_line(tmp_path):
    """Docstring without Search on a public function: the function itself is named."""
    _file(tmp_path, 'note_book.py', GOOD.replace(
        '        Search: notebook save note.\n', ''))

    found = [one for one in code_lint(tmp_path)
             if one['kind'] == CODE_LINT_SEARCH and one['name'] == 'note_book_save']

    assert len(found) == 1 and found[0]['line'] == 7


def test_a_misspelled_marker_is_one_finding_not_two(tmp_path):
    """`Search words:` is near enough to index wrong: the typo lane owns it, the
    "missing line" lane must stay silent on the same docstring."""
    _file(tmp_path, 'note_book.py', GOOD.replace(
        'Search: notebook save, notes read back.', 'Search words: notebook save'))

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_SEARCH]

    assert len(found) == 1 and 'misspelled' in found[0]['what']


def test_cyrillic_lane_reports_and_can_be_switched_off(tmp_path):
    """Cyrillic names come from the ready `tool_typo_cyrillic`; a caller with its own
    cyrillic check switches the lane off so nothing is reported twice."""
    _file(tmp_path, 'note_book.py', GOOD.replace(
        '        return None\n',
        '        return None\n\n\n    def ім_я():\n        return None'))  # cyrillic-key: a Cyrillic function name the rule must catch

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_CYRILLIC]
    quiet = [one for one in code_lint(tmp_path, cyrillic=False)
             if one['kind'] == CODE_LINT_CYRILLIC]

    assert len(found) >= 1 and found[0]['level'] == 'stop'
    assert quiet == []


def test_public_function_carries_the_file_prefix(tmp_path):
    """`calc_add` inside `tool_calc.py` is a second centre of naming — §1."""
    _file(tmp_path, 'tool_calc.py', '''
        """Sums: numbers added together.

        Search: sum numbers add.
        """


        def calc_add(a: int, b: int) -> int:
            """Adds two numbers.

            Search: add numbers calc.
            """
            return a + b
    ''')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_PREFIX]

    assert len(found) == 1 and found[0]['name'] == 'calc_add'


def test_the_action_stands_at_the_end_of_a_function_name(tmp_path):
    """`fact_log_save_note` reads deed-then-object: the order §1 rule 2 forbids."""
    _file(tmp_path, 'fact_log.py', '''
        """Log: facts kept."""


        def fact_log_save_note(note: str) -> None:
            return None


        def fact_log_note_read(note: str) -> None:
            return None
    ''')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_GRAMMAR]

    assert [one['name'] for one in found] == ['fact_log_save_note']


def test_a_file_name_holds_no_action_word(tmp_path):
    """`report_export.py` moves the deed into the file's name — the deed belongs to
    the function (`report.report_export()`)."""
    _file(tmp_path, 'report_export.py', '"""Exported reports."""\n')
    _file(tmp_path, 'report_maker.py', '"""Report makers."""\n')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_FILE_ACTION]

    assert [one['name'] for one in found] == ['report_export']


def test_a_verb_first_file_name_is_flagged_too(tmp_path):
    """`export_report.py` is the same crime, reversed word order."""
    _file(tmp_path, 'export_report.py', '"""Reports."""\n')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_FILE_ACTION]

    assert [one['name'] for one in found] == ['export_report']


def test_a_file_continues_the_word_of_its_folder(tmp_path):
    """Under `note_book/` a file must continue the folder's word; the chain counts —
    the nearer folder's word is enough (code_folders.md §1)."""
    (tmp_path / 'note_book').mkdir()
    _file(tmp_path / 'note_book', 'note_book_page.py', '"""A page."""\n')
    _file(tmp_path / 'note_book', 'page_flip.py', '"""Flips."""\n')
    (tmp_path / 'note_book' / 'page_deep').mkdir()
    _file(tmp_path / 'note_book' / 'page_deep', 'page_deep_fold.py', '"""Deep."""\n')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_FOLDER_WORD]

    assert [one['name'] for one in found] == ['page_flip']


def test_a_package_directory_keeps_its_trailing_underscore(tmp_path):
    """The project profile is strict: package directories end in `_`, always."""
    (tmp_path / 'note_books').mkdir()
    _file(tmp_path / 'note_books', 'note_books_page.py', '"""A page."""\n')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_PACKAGE_DIR]

    assert len(found) == 1 and found[0]['file'].endswith('note_books')
    assert found[0]['level'] == 'stop'


def test_the_import_package_and_its_hooks_keep_their_own_names(tmp_path):
    """`src/<package>/` is named by the package, `hook_/` below it by the hook grammar; the rest is judged."""
    (tmp_path / '.claude-plugin').mkdir()
    (tmp_path / '.claude-plugin' / 'plugin.json').write_text('{"name": "clacoto-toy"}', encoding='utf-8')
    package = tmp_path / 'src' / 'clacoto_toy'
    for folder in ('', 'hook_', 'hook_/claude_toy', 'hook_/claude_toy/gate', 'hook_/stray', 'notes'):
        (package / folder).mkdir(parents=True, exist_ok=True)
        _file(package / folder, '__init__.py', '"""A package."""\n')
    _file(package, 'claude_hook_ext_toy.py', '"""Found by its name."""\n')

    found = code_lint(tmp_path / 'src', profile='project')

    assert sorted(one['name'] for one in found if one['kind'] == CODE_LINT_PACKAGE_DIR) == ['notes', 'stray']
    assert not [one for one in found if one['kind'] == CODE_LINT_FOLDER_WORD]


def test_a_package_directory_with_a_free_bare_name_may_stay_bare(tmp_path):
    """The layer profile checks collisions, not style: a keyword or a stdlib name is
    taken and must keep the underscore; a provably free word may stand bare."""
    (tmp_path / 'json').mkdir()
    (tmp_path / 'note_tools').mkdir()
    _file(tmp_path / 'json', 'json_page.py', '"""Bad: `json` is taken."""\n')
    _file(tmp_path / 'note_tools', 'note_tools_page.py', '"""Fine."""\n')

    found = [one for one in code_lint(tmp_path, profile='layer')
             if one['kind'] == CODE_LINT_PACKAGE_DIR]

    assert len(found) == 1 and found[0]['file'].endswith('json')


def test_the_test_lives_next_to_the_tool(tmp_path):
    """A runnable module without its `<module>_test.py` next door — the habit dies
    when the test is nowhere to be found."""
    _file(tmp_path, 'note_take.py', TOOL)

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST]

    assert len(found) == 1

    _file(tmp_path, 'note_take_test.py', '"""Checks for `note_take`."""\n')

    assert [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST] == []


def test_a_runnable_tool_must_answer_help(tmp_path):
    """A `__main__` guard with no argparse and no argv contract in the docstring runs
    on guesswork — the user cannot know the flags before reading the source."""
    _file(tmp_path, 'note_take.py', TOOL.replace(
        '    import argparse\n    import sys\n\n', '').replace(
        '''    parser = argparse.ArgumentParser()
        parser.add_argument('--text')
        ns = parser.parse_args(argv)
        return note_take_run(ns.text or '')''',
        '    return note_take_run("x")').replace(
        'raise SystemExit(_main(sys.argv[1:]))', 'raise SystemExit(_main([]))'))

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_CLI]

    assert len(found) == 1 and found[0]['name'] == 'note_take'


def test_a_library_without_a_guard_asks_nothing(tmp_path):
    """No `__main__` guard — the library is not runnable, the test-neighbourhood and
    `--help` rules must not ask of it."""
    _file(tmp_path, 'note_take.py', TOOL.replace(
        "    if __name__ == '__main__':\n"
        '        raise SystemExit(_main(sys.argv[1:]))', ''))

    found = [one for one in code_lint(tmp_path)
             if one['kind'] in (CODE_LINT_TEST, CODE_LINT_CLI)]

    assert found == []


# ————— the stop/look split against git —————

@pytest.fixture
def debt_knob_empty(monkeypatch):
    """Empty the severity knob for a stop/look mechanics test.

    As shipped `CODE_LINT_STOP_ALWAYS` names `search_line`, so a missing `Search:` line
    stops in every file — and the split these fixtures check (a definition added since HEAD
    owes its rule, the old one only hears about it) would be invisible under it. The
    mechanics belong to the rule, not to the knob, so the knob steps aside here; the shipped
    state of the knob itself is checked in `test_the_shipped_knob_stops_the_search_line`.
    """
    from clacoto.code_ import code_lint as cl
    monkeypatch.setattr(cl, 'CODE_LINT_STOP_ALWAYS', frozenset())


def test_changed_code_stops_untouched_code_advises(tmp_path, debt_knob_empty):
    """The heart of the tool: a definition added since HEAD owes the rule as `stop`,
    the old one in the same file only hears about it as `look`."""
    _git_init(tmp_path)
    _file(tmp_path, 'old_mod.py', '''
        """Mod: goes things over.

        Search: old mod go.
        """


        def old_mod_go() -> int:
            """Goes the old thing."""
            return 1
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    spot = tmp_path / 'old_mod.py'
    spot.write_text(spot.read_text(encoding='utf-8') + '''

def old_mod_new_go() -> int:
    """Goes the new thing."""
    return 2
''', encoding='utf-8')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_SEARCH]

    levels = {one['name']: one['level'] for one in found}

    assert levels == {'old_mod_go': 'look', 'old_mod_new_go': 'stop'}

    short = code_lint_format(found)
    assert 'pattern debt (advisory, --full to list): 1' in short
    assert 'old_mod_new_go' in short and 'old_mod_go' not in short

    full = code_lint_format(found, full=True)

    assert 'old_mod_go' in full and 'pattern debt' not in full


def test_the_shipped_knob_stops_the_search_line(tmp_path):
    """The knob as it ships: `search_line` is named in `CODE_LINT_STOP_ALWAYS`, so a file
    that git has never seen a change in still owes its `Search:` lines as `stop` — no
    monkeypatch, no fixture override: this is the state the deploy precheck runs in."""
    from clacoto.code_ import code_lint as cl
    assert CODE_LINT_SEARCH in cl.CODE_LINT_STOP_ALWAYS

    _git_init(tmp_path)
    _file(tmp_path, 'old_mod.py', '''
        """Mod: goes things over.

        Search: old mod go.
        """


        def old_mod_go() -> int:
            """Goes the old thing."""
            return 1
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_SEARCH]

    assert found and all(one['level'] == 'stop' for one in found)


def test_order_rules_stay_stop_even_in_untouched_files(tmp_path):
    """The inherited rules must not be diluted by the split: old private-above-public
    still blocks, exactly as `code_def_order` blocked it."""
    _git_init(tmp_path)
    _file(tmp_path, 'old_mod.py', '''
        """Mod: goes things over.

        Search: old mod go.
        """


        def _note_book_write(note: str) -> None:
            return None


        def old_mod_go(note: str) -> None:
            """Goes the old thing.

            Search: old mod go.
            """
            _note_book_write(note)
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    found = _order(tmp_path)

    assert len(found) == 1 and found[0]['level'] == 'stop'


def test_a_fresh_file_is_new_code_whole(tmp_path):
    """Untracked: there is no old version of it, every line is new — `stop`."""
    _git_init(tmp_path)
    _git(tmp_path, 'commit', '-q', '-m', 'empty', '--allow-empty')
    _file(tmp_path, 'brand_new.py', '"""Brand: new things."""\n')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_SEARCH]

    assert len(found) == 1 and found[0]['level'] == 'stop'


def test_without_git_everything_is_fresh(tmp_path):
    """Outside a repository there is no old code to advise — everything stops.
    (The whole fixture set above quietly relies on this: tmp_path is not a repo.)"""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def mod_go():
            return _helper()
    ''')

    found = _order(tmp_path)

    assert found and all(one['level'] == 'stop' for one in found)


def test_a_moved_definition_keeps_its_old_debt_advisory(tmp_path, debt_knob_empty):
    """A definition that only changed place is not a change: the move-aware map says so,
    and its old pattern debt stays `look` instead of being promoted by the move alone."""
    _git_init(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        """Notebook: keeps notes.

        Search: notebook save.
        """


        def note_book_save(note: str) -> None:
            """Puts one note into the notebook."""
            _note_book_write(note)


        def note_book_load() -> str:
            """Reads the notebook back."""
            return ''


        def _note_book_write(note: str) -> None:
            """Writes one note."""
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    spot = tmp_path / 'note_book.py'
    spot.write_text('''"""Notebook: keeps notes.

Search: notebook save.
"""


def note_book_load() -> str:
    """Reads the notebook back."""
    return ''


def note_book_save(note: str) -> None:
    """Puts one note into the notebook."""
    _note_book_write(note)


def _note_book_write(note: str) -> None:
    """Writes one note."""
''', encoding='utf-8')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_SEARCH]

    levels = {one['name']: one['level'] for one in found}

    assert levels == {'note_book_save': 'look', 'note_book_load': 'look'}


def test_an_edited_and_moved_definition_still_stops(tmp_path, debt_knob_empty):
    """The move-aware reading is not a blind spot: a definition whose body was edited
    owes its own rule as `stop` even when it also changed place."""
    _git_init(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        """Notebook: keeps notes.

        Search: notebook save.
        """


        def note_book_save(note: str) -> None:
            """Puts one note into the notebook."""
            _note_book_write(note)


        def note_book_load() -> str:
            """Reads the notebook back."""
            return ''


        def _note_book_write(note: str) -> None:
            """Writes one note."""
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    spot = tmp_path / 'note_book.py'
    spot.write_text('''"""Notebook: keeps notes.

Search: notebook save.
"""


def note_book_load() -> str:
    """Reads the notebook back."""
    return ''


def note_book_save(note: str) -> None:
    """Puts one note into the notebook and tags it."""
    _note_book_write(note)


def _note_book_write(note: str) -> None:
    """Writes one note."""
''', encoding='utf-8')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_SEARCH]

    levels = {one['name']: one['level'] for one in found}

    assert levels == {'note_book_save': 'stop', 'note_book_load': 'look'}


# ————— a docstring-only edit is not a code change (the code rules) —————

def test_a_docstring_only_edit_does_not_stop_the_name_rules(tmp_path):
    """A public function with a wrong prefix and no Search line: editing only its docstring
    keeps the prefix debt advisory (the code did not change), while the Search rule — a
    docstring rule — still stops on the edited docstring that lacks the line."""
    _git_init(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        """Notebook: keeps notes.

        Search: notebook save.
        """


        def wrong_name(note: str) -> None:
            """Puts one note."""
            return None
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    spot = tmp_path / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8').replace(
        '"""Puts one note."""',
        '"""Puts one note into the book.\n\n    More words.\n    """'), encoding='utf-8')

    found = code_lint(tmp_path)
    prefix = [one for one in found if one['kind'] == CODE_LINT_PREFIX]
    search = [one for one in found
              if one['kind'] == CODE_LINT_SEARCH and one['name'] == 'wrong_name']

    assert prefix and all(one['level'] == 'look' for one in prefix)
    assert search and all(one['level'] == 'stop' for one in search)


def test_a_docstring_only_edit_keeps_order_debt_advisory(tmp_path):
    """The order rule blocks by inheritance, but a docstring-only edit must not promote the
    old private-above-public debt: it reads as look, not stop."""
    _git_init(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        """Notebook: keeps notes.

        Search: notebook save.
        """


        def _note_book_write(note: str) -> None:
            return None


        def note_book_save(note: str) -> None:
            """Puts one note.

            Search: notebook save note.
            """
            _note_book_write(note)
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    spot = tmp_path / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8').replace(
        '"""Puts one note.', '"""Puts one note into the book.'), encoding='utf-8')

    found = _order(tmp_path)

    assert found and all(one['level'] == 'look' for one in found)


def test_a_code_edit_keeps_order_debt_blocking(tmp_path):
    """The other side: a real code edit in the same file keeps the inherited order debt a
    stop — stripping docstrings does not dilute the rule for a code change."""
    _git_init(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        """Notebook: keeps notes.

        Search: notebook save.
        """


        def _note_book_write(note: str) -> None:
            return None


        def note_book_save(note: str) -> None:
            """Puts one note.

            Search: notebook save note.
            """
            _note_book_write(note)
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    spot = tmp_path / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8').replace(
        'return None', 'return 1'), encoding='utf-8')

    found = _order(tmp_path)

    assert found and all(one['level'] == 'stop' for one in found)


def test_a_docstring_only_edit_does_not_stop_the_test_file_rule(tmp_path):
    """A runnable tool missing its test file: a docstring-only edit keeps the missing-test
    debt advisory; a code edit makes it stop."""
    _git_init(tmp_path)
    _file(tmp_path, 'note_take.py', '''
        """Takes a note.

        Search: take a note.

        Run: python -m note_take --text x
        """
        import argparse


        def note_take_run(text: str) -> int:
            """Take one note.

            Search: take a note run.
            """
            return 0


        if __name__ == '__main__':
            note_take_run('')
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    spot = tmp_path / 'note_take.py'
    spot.write_text(spot.read_text(encoding='utf-8').replace(
        '"""Take one note.', '"""Take one note quickly.'), encoding='utf-8')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST]

    assert found and all(one['level'] == 'look' for one in found)

    spot.write_text(spot.read_text(encoding='utf-8').replace(
        'return 0', 'return 1'), encoding='utf-8')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST]

    assert found and all(one['level'] == 'stop' for one in found)


def test_a_missing_module_docstring_is_not_promoted_by_a_function_search_line(tmp_path):
    """The module-docstring rule judges its own region: a Search line added to a function
    does not promote the missing module docstring — only a change at the head does."""
    _git_init(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        def note_book_save(note: str) -> None:
            """Puts one note.

            Search: notebook save note.
            """
            return None
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    spot = tmp_path / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8').replace(
        'Search: notebook save note.', 'Search: notebook save note, save the note.'),
        encoding='utf-8')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_DOCSTRING]

    assert found and all(one['level'] == 'look' for one in found)


# ————— the fix engine, inherited untouched —————

def test_fix_moves_private_below_last_public(tmp_path):
    """The fix moves the private group below the last public, keeping its relative order."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def _other():
            return 2


        def public_one():
            return _helper() + _other()
    ''')

    report = code_lint_fix(tmp_path / 'mod.py')

    assert report == [f"{tmp_path / 'mod.py'}: moved _helper, _other below public_one"]
    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    # the moved group keeps its relative order; calls from bodies stay safe
    assert text.index('def public_one') < text.index('def _helper') < text.index('def _other')
    assert _order(tmp_path / 'mod.py') == []


def test_fix_keeps_decorators_and_leading_comments(tmp_path):
    """A moved private keeps its decorator and the comment lines that introduce it."""
    _file(tmp_path, 'mod.py', '''
        import functools


        # a note about the helper
        @functools.lru_cache(maxsize=1)
        def _helper():
            return 1


        def public_one():
            return _helper()
    ''')

    report = code_lint_fix(tmp_path / 'mod.py')

    assert report and ': manual:' not in report[0]
    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert '# a note about the helper\n@functools.lru_cache(maxsize=1)\ndef _helper():' in text
    assert text.index('def public_one') < text.index('# a note about the helper')
    assert _order(tmp_path / 'mod.py') == []


def test_fix_section_headers_stay_with_what_they_introduce(tmp_path):
    """A section header comment travels with the block it introduces, not stranded above."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        # ── public API ──

        def public_one():
            return _helper()


        # ── implementation details ──

        def _tail():
            return 2
    ''')

    code_lint_fix(tmp_path / 'mod.py')

    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert not text.startswith('\n')
    assert text.index('# ── public API ──') < text.index('def public_one')
    assert text.index('# ── implementation details ──') < text.index('def _tail')
    assert text.index('def public_one') < text.index('def _helper')
    assert _order(tmp_path / 'mod.py') == []


def test_fix_main_guard_moves_to_the_very_end(tmp_path):
    """The fix moves the private below the public and the __main__ guard to the very end."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return _helper()


        if __name__ == '__main__':
            print(public_one())


        def _tail():
            return 2
    ''')

    report = code_lint_fix(tmp_path / 'mod.py')

    assert report == [f"{tmp_path / 'mod.py'}: moved _helper below public_one",
                      f"{tmp_path / 'mod.py'}: __main__ moved to the end"]
    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert text.rstrip().endswith('print(public_one())')
    assert text.index('def _tail') < text.index("if __name__ == '__main__':")
    assert _order(tmp_path / 'mod.py') == []


def test_fix_main_guard_alone_moves(tmp_path):
    """With no private to move, the fix still relocates a trailing __main__ guard to the end."""
    _file(tmp_path, 'mod.py', '''
        def public_one():
            return 1


        if __name__ == '__main__':
            print(public_one())


        def _tail():
            return 2
    ''')

    report = code_lint_fix(tmp_path / 'mod.py')

    assert report == [f"{tmp_path / 'mod.py'}: __main__ moved to the end"]
    assert _order(tmp_path / 'mod.py') == []


def test_fix_refuses_decorator_dependency(tmp_path):
    """The fix refuses when a public decorator needs the private at definition time."""
    _file(tmp_path, 'mod.py', '''
        def _wrap(func):
            return func


        @_wrap
        def public_one():
            return 1
    ''')

    _refused(tmp_path, '_wrap')


def test_fix_refuses_default_argument_dependency(tmp_path):
    """The fix refuses when a public default argument calls the private at definition time."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one(value=_helper()):
            return value
    ''')

    _refused(tmp_path, '_helper')


def test_fix_refuses_base_class_dependency(tmp_path):
    """The fix refuses when a public class inherits the private base at definition time."""
    _file(tmp_path, 'mod.py', '''
        class _Base:
            pass


        class Public(_Base):
            pass
    ''')

    _refused(tmp_path, '_Base')


def test_fix_refuses_class_attribute_dependency(tmp_path):
    """The fix refuses when a public class attribute calls the private at definition time."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        class Public:
            value = _helper()
    ''')

    _refused(tmp_path, '_helper')


def test_fix_refuses_module_level_statement_dependency(tmp_path):
    """The fix refuses when a module-level statement needs the private at definition time."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        VALUE = _helper()


        def public_one():
            return VALUE
    ''')

    _refused(tmp_path, '_helper')


def test_fix_refuses_type_alias_dependency(tmp_path):
    """The fix refuses when a module-level type alias needs the private at definition time."""
    _file(tmp_path, 'mod.py', '''
        class _Base:
            pass


        Alias = list[_Base]


        def public_one():
            return 1
    ''')

    _refused(tmp_path, '_Base')


def test_fix_refuses_annotation_without_future_import(tmp_path):
    """The fix refuses a return annotation naming the private when annotations are evaluated eagerly."""
    _file(tmp_path, 'mod.py', '''
        class _Base:
            pass


        def public_one() -> _Base:
            return _Base()
    ''')

    _refused(tmp_path, '_Base')


def test_fix_allows_annotation_with_future_import(tmp_path):
    """With `from __future__ import annotations` the annotation is lazy, so the move is safe."""
    _file(tmp_path, 'mod.py', '''
        from __future__ import annotations


        class _Base:
            pass


        def public_one() -> _Base:
            return _Base()
    ''')

    report = code_lint_fix(tmp_path / 'mod.py')

    assert report and ': manual:' not in report[0]
    assert _order(tmp_path / 'mod.py') == []


def test_fix_allows_dependency_inside_the_moved_group(tmp_path):
    """A dependency between two moved privates is safe — they travel together, order kept."""
    _file(tmp_path, 'mod.py', '''
        def _wrap(func):
            return func


        @_wrap
        def _helper():
            return 1


        def public_one():
            return _helper()
    ''')

    report = code_lint_fix(tmp_path / 'mod.py')

    assert report == [f"{tmp_path / 'mod.py'}: moved _wrap, _helper below public_one"]
    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert text.index('def _wrap') < text.index('@_wrap') < text.index('def _helper')
    assert _order(tmp_path / 'mod.py') == []


def test_fix_leaves_private_constants_in_the_header(tmp_path):
    """Private constants stay in the header; the fix moves defs, not the constant preamble."""
    _file(tmp_path, 'mod.py', '''
        _LIMIT = 5


        def _helper():
            return _LIMIT


        def public_one():
            return _helper()
    ''')

    code_lint_fix(tmp_path / 'mod.py')

    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert text.index('_LIMIT = 5') < text.index('def public_one') < text.index('def _helper')
    assert _order(tmp_path / 'mod.py') == []


def test_fix_moves_private_below_public_constant(tmp_path):
    """A private def above a public constant is moved below that constant."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        PUBLIC = 2
    ''')

    report = code_lint_fix(tmp_path / 'mod.py')

    assert report == [f"{tmp_path / 'mod.py'}: moved _helper below PUBLIC"]
    assert _order(tmp_path / 'mod.py') == []


def test_fix_is_idempotent(tmp_path):
    """Running the fix a second time changes nothing and reports nothing to move."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return _helper()


        if __name__ == '__main__':
            print(public_one())
    ''')

    first = code_lint_fix(tmp_path / 'mod.py')
    after_first = (tmp_path / 'mod.py').read_bytes()
    second = code_lint_fix(tmp_path / 'mod.py')

    assert first and second == []
    assert (tmp_path / 'mod.py').read_bytes() == after_first


def test_fix_preserves_syntax_comments_and_blank_lines(tmp_path):
    """The rewrite keeps the docstring, imports, inner comments and two-blank-line spacing."""
    _file(tmp_path, 'mod.py', '''
        """Module docstring."""
        import os


        def _helper():
            # inner comment stays
            return os.sep


        def public_one():
            return _helper()
    ''')

    code_lint_fix(tmp_path / 'mod.py')

    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert text.startswith('"""Module docstring."""\nimport os\n')
    assert '# inner comment stays' in text
    assert '\n\n\ndef _helper():' in text          # two blank lines between top-level defs
    assert _order(tmp_path / 'mod.py') == []


def test_fix_preserves_coding_cookie_and_final_newline(tmp_path):
    """A coding cookie and a single trailing newline survive the rewrite byte-for-byte."""
    body = ('# -*- coding: latin-1 -*-\n'
            'def _helper():\n    return 1\n\n\n'
            'def public_one():\n    return _helper()\n')
    (tmp_path / 'mod.py').write_bytes(body.encode('latin-1'))

    report = code_lint_fix(tmp_path / 'mod.py')

    assert report and ': manual:' not in report[0]
    raw = (tmp_path / 'mod.py').read_bytes()
    assert raw.startswith(b'# -*- coding: latin-1 -*-\n')
    assert raw.endswith(b'return 1\n') and not raw.endswith(b'\n\n')


def test_fix_preserves_missing_final_newline(tmp_path):
    """A file without a final newline stays without one after the fix."""
    (tmp_path / 'mod.py').write_text(
        'def public_one():\n    return 1\n\n\n'
        "if __name__ == '__main__':\n    public_one()\n\n\n"
        'def _tail():\n    return 2', encoding='utf-8')

    code_lint_fix(tmp_path / 'mod.py')

    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert not text.endswith('\n')
    assert text.endswith('public_one()')
    assert _order(tmp_path / 'mod.py') == []


def test_fix_dry_shows_diff_and_writes_nothing(tmp_path):
    """Dry mode prints a unified diff and the move report but leaves the file bytes unchanged."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return _helper()
    ''')
    before = (tmp_path / 'mod.py').read_bytes()

    report = code_lint_fix(tmp_path / 'mod.py', dry=True)

    assert (tmp_path / 'mod.py').read_bytes() == before
    assert f"{tmp_path / 'mod.py'}: moved _helper below public_one" in report
    diff = next(one for one in report if one.startswith('--- '))
    assert '+++ ' in diff and '@@' in diff
    assert 'def _helper():' in diff and 'def public_one():' in diff


def test_fix_class_scope_findings_are_manual(tmp_path):
    """A class-body order finding is reported as manual — the fix does not rewrite class bodies."""
    _file(tmp_path, 'mod.py', '''
        class Box:
            def _priv(self):
                return 1


            def go(self):
                return 2
    ''')

    _refused(tmp_path, 'class bodies')


def test_fix_broken_file_is_left_alone(tmp_path):
    """A syntax-broken file is left byte-for-byte unchanged and reports nothing."""
    (tmp_path / 'broken.py').write_text('def (:\n', encoding='utf-8')

    assert code_lint_fix(tmp_path / 'broken.py') == []
    assert (tmp_path / 'broken.py').read_text(encoding='utf-8') == 'def (:\n'


# ————— the report —————

def test_format_shows_first_hit_then_every_one():
    """The short report shows the first order hit per file; --full lists every one with its scope."""
    found = [{'file': '/x/two.py', 'line': 5, 'name': 'PUBLIC', 'kind': CODE_LINT_PUBLIC_LATE,
              'after': '_p', 'after_line': 1, 'scope': 'module'},
             {'file': '/x/two.py', 'line': 8, 'name': 'other', 'kind': CODE_LINT_PUBLIC_LATE,
              'after': '_p', 'after_line': 1, 'scope': 'Box'}]

    assert code_lint_format([]) == 'pattern is correct'

    short = code_lint_format(found)
    assert 'PUBLIC (line 5) — public after private _p (line 1)' in short
    assert 'other (line 8)' not in short                 # first per file only
    assert 'files with findings: 1' in short

    full = code_lint_format(found, full=True)
    assert 'other (line 8) in class Box' in full


def test_format_names_new_kinds_with_their_hint():
    """A non-order kind is printed as `kind (line N) name: hint`."""
    found = [{'file': '/x/mod.py', 'line': 4, 'name': 'go_help',
              'kind': CODE_LINT_GRAMMAR, 'level': 'stop', 'what': 'the action must end the name'}]

    out = code_lint_format(found)

    assert 'function_grammar (line 4) go_help: the action must end the name' in out


# ————— the CLI —————

def test_cli_check_default_fix_and_dry(tmp_path):
    """The CLI: --dry writes nothing, --check equals plain, --fix repairs and is idempotent."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return _helper()
    ''')
    target = str(tmp_path / 'mod.py')
    before = (tmp_path / 'mod.py').read_bytes()

    dry = _cli('--fix', '--dry', target)
    assert dry.returncode == 0 and '--- ' in dry.stdout
    assert (tmp_path / 'mod.py').read_bytes() == before

    check = _cli('--check', target)
    assert check.returncode == 1 and 'public_after_private' not in check.stdout
    assert (tmp_path / 'mod.py').read_bytes() == before

    plain = _cli(target)
    assert plain.returncode == 1 and plain.stdout == check.stdout

    fix = _cli('--fix', target)
    assert fix.returncode == 0 and 'moved _helper below public_one' in fix.stdout
    assert _order(tmp_path / 'mod.py') == []

    again = _cli('--fix', target)
    assert again.returncode == 0 and 'nothing to move' in again.stdout


def test_cli_fix_refusal_exits_one(tmp_path):
    """A refused fix exits 1 with a `manual:` note and leaves the file unchanged."""
    _file(tmp_path, 'mod.py', '''
        def _wrap(func):
            return func


        @_wrap
        def public_one():
            return 1
    ''')
    before = (tmp_path / 'mod.py').read_bytes()

    done = _cli('--fix', str(tmp_path / 'mod.py'))

    assert done.returncode == 1 and ': manual:' in done.stdout
    assert (tmp_path / 'mod.py').read_bytes() == before


def test_cli_json_carries_the_findings(tmp_path):
    """--json prints the finding rows, each with its kind and level."""
    _file(tmp_path, 'mod.py', '"""No search line."""\n')

    got = _cli('--json', str(tmp_path / 'mod.py'))

    assert got.returncode == 1
    rows = json.loads(got.stdout)
    assert any(one['kind'] == CODE_LINT_SEARCH and one['level'] == 'stop' for one in rows)


def test_cli_full_lists_the_debt(tmp_path):
    """Without `--full` the advisory half is one count line; with it — every old line.

    The CLI runs in its own process, so the fixture carries the split itself: the public
    function has no `Search:` line — a `stop` with the knob as shipped — while the missing
    module docstring is the debt half, `look` in a file git has not seen change in.
    """
    _git_init(tmp_path)
    _file(tmp_path, 'note_take.py', '''
        def note_take_note(text: str) -> str:
            """Return the note text back."""
            return _note_clean(text)


        def _note_clean(text: str) -> str:
            return text.strip()
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')
    target = str(tmp_path / 'note_take.py')

    short = _cli(target)
    full = _cli('--full', target)

    assert short.returncode == 1 and full.returncode == 1
    assert 'search_line' in short.stdout and 'pattern debt (advisory' in short.stdout
    assert 'module_docstring' not in short.stdout          # the debt is only the count line
    assert 'module_docstring' in full.stdout and 'pattern debt' not in full.stdout


def test_cli_dry_without_fix_is_a_usage_error(tmp_path):
    """--dry without --fix is a usage error: exit 2 and a note on stderr."""
    got = _cli('--dry', str(tmp_path))

    assert got.returncode == 2 and '--fix' in got.stderr


# ————— the test profile (T1–T9) —————

def test_a_clean_test_file_is_quiet(tmp_path):
    """The reference test fixture: a module docstring, one named test with a docstring and
    an assert, the module beside it — no test-profile finding."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD)

    found = [one for one in code_lint(tmp_path)
             if one['file'].endswith('note_take_test.py')
             and one['kind'] in CODE_LINT_TEST_KINDS + (CODE_LINT_DOCSTRING,)]

    assert found == []


def test_test_shape_needs_the_module_beside_it(tmp_path):
    """T1: a new `*_test.py` with no `<module>.py` next to it is a stop."""
    _file(tmp_path, 'orphan_test.py', TEST_GOOD)

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_SHAPE]

    assert len(found) == 1 and found[0]['level'] == 'stop'


def test_test_shape_blesses_a_suite_dir(tmp_path):
    """T1: a test under a `tests/` suite dir needs no sibling module."""
    (tmp_path / 'tests').mkdir()
    _file(tmp_path / 'tests', 'suite_test.py', TEST_GOOD)

    assert [one for one in code_lint(tmp_path)
            if one['kind'] == CODE_LINT_TEST_SHAPE] == []


def test_test_shape_blesses_a_qualified_name(tmp_path):
    """T1: a qualified test name (`<module>_<extra>_test.py`) beside a module is advice."""
    _file(tmp_path, 'widget.py', '"""A widget."""\n')
    _file(tmp_path, 'widget_perf_test.py', TEST_GOOD)

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_SHAPE]

    assert len(found) == 1 and found[0]['level'] == 'look'


def test_a_public_helper_in_a_test_file_is_flagged(tmp_path):
    """T2: a public function of a test file must be a `test_` — a helper becomes private."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD + '''

    def helper_not_a_test():
        """A public helper that belongs below, private."""
        return 1
    ''')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_NAME]

    assert [one['name'] for one in found] == ['helper_not_a_test']


def test_a_pytest_fixture_keeps_its_public_name(tmp_path):
    """T2: a fixture is glue — pytest finds it by the decorator and tests request it by
    name, so a public non-`test_` fixture raises no name finding."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD + '''

    @pytest.fixture(autouse=True)
    def sandbox(tmp_path):
        """The stubbed environment the tests share."""
        return tmp_path
    ''')

    assert [one for one in code_lint(tmp_path)
            if one['kind'] == CODE_LINT_TEST_NAME] == []


def test_test_docstring_is_stop_for_a_new_test(tmp_path):
    """T4: a new test function without a docstring stops."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD.replace(
        '        """The note text is returned unchanged."""\n', ''))

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_DOCSTRING]

    assert len(found) == 1 and found[0]['level'] == 'stop'


def test_test_docstring_debt_is_look(tmp_path):
    """T4: an old test without a docstring is advisory until someone touches it."""
    _git_init(tmp_path)
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD.replace(
        '        """The note text is returned unchanged."""\n', ''))
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_DOCSTRING]

    assert len(found) == 1 and found[0]['level'] == 'look'


def test_a_test_must_assert_or_raise(tmp_path):
    """T8: a test with neither an assert nor pytest.raises is flagged."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD.replace(
        "        assert note_take_note('x') == 'x'", "        note_take_note('x')"))

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_ASSERT]

    assert len(found) == 1 and found[0]['name'] == 'test_note_take_returns_the_note'


def test_pytest_raises_counts_as_a_check(tmp_path):
    """T8: a test that only checks a raise is a real test."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD.replace(
        "        assert note_take_note('x') == 'x'",
        '        with pytest.raises(ValueError):\n            note_take_note(None)'))

    assert [one for one in code_lint(tmp_path)
            if one['kind'] == CODE_LINT_TEST_ASSERT] == []


def test_clock_difference_against_a_number_is_a_stop(tmp_path):
    """T10: elapsed, scaled, absolute and chained clock differences against numbers stop."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD + '''

    import time


    def test_direct_elapsed():
        """The direct clock difference against a number."""
        started = time.monotonic()
        assert time.monotonic() - started < 2.0


    def test_assigned_elapsed():
        """An assigned clock difference against a number."""
        started = time.monotonic()
        elapsed = time.monotonic() - started
        assert elapsed < 2.0


    def test_scaled_elapsed():
        """A clock difference scaled by a number."""
        started = time.perf_counter()
        elapsed = (time.perf_counter() - started) * 1000
        assert elapsed < 2000


    def test_absolute_clock_difference():
        """An absolute clock difference against a number."""
        record = {'t': time.time()}
        assert abs(record['t'] - time.time()) < 60


    def test_chained_clock_difference():
        """A chained comparison with a clock difference and numbers."""
        started = time.monotonic()
        elapsed = time.monotonic() - started
        assert 0.3 <= elapsed < 3.0


    def test_named_number_limit():
        """A clock difference against a numeric name."""
        limit = 2
        started = time.monotonic()
        elapsed = time.monotonic() - started
        assert elapsed < limit
    ''')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_CLOCK]

    assert [one['name'] for one in found] == [
        'test_direct_elapsed', 'test_assigned_elapsed', 'test_scaled_elapsed',
        'test_absolute_clock_difference', 'test_chained_clock_difference',
        'test_named_number_limit']
    assert all(one['level'] == 'stop' for one in found)


def test_clock_watchdog_and_number_comparison_are_quiet(tmp_path):
    """T10: a deadline watchdog and a plain number comparison do not decide by the clock."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD + '''

    import time


    def test_deadline_watchdog():
        """Two clock points compared to each other are a watchdog, not an elapsed claim."""
        deadline = time.monotonic() + 5
        assert time.monotonic() < deadline


    def test_number_comparison():
        """Two numbers compared to each other have no clock in them."""
        assert 1 < 2
    ''')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_CLOCK]

    assert found == []


def test_clock_comparison_in_a_failing_if_is_a_stop(tmp_path):
    """T10: an if guarding a raise is a comparison that decides by the clock."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD + '''

    import time


    def test_clock_failing_if():
        """Raise when the fake elapsed clock crosses the limit."""
        started = time.monotonic()
        elapsed = time.monotonic() - started
        if elapsed > 1:
            raise AssertionError('took too long')
    ''')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_CLOCK]

    assert [one['name'] for one in found] == ['test_clock_failing_if']
    assert found[0]['level'] == 'stop'


def test_clock_comparison_in_a_nonfailing_if_is_quiet(tmp_path):
    """T10: a non-failing if does not turn a clock comparison into a test verdict."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD + '''

    import time


    def test_clock_nonfailing_if():
        """Record the elapsed value without deciding anything by it."""
        seen = []
        started = time.monotonic()
        elapsed = time.monotonic() - started
        if elapsed > 1:
            seen.append(elapsed)
        assert seen == []
    ''')

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_CLOCK]

    assert found == []


def test_a_documented_no_raise_test_opts_out(tmp_path):
    """T8: a `no-assert` note in the docstring silences the rule for a no-raise test."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD.replace(
        '        """The note text is returned unchanged."""',
        '        """A no-assert test: calling it must not raise."""').replace(
        "        assert note_take_note('x') == 'x'", "        note_take_note('x')"))

    assert [one for one in code_lint(tmp_path)
            if one['kind'] == CODE_LINT_TEST_ASSERT] == []


def test_a_test_that_asserts_through_a_helper_is_quiet(tmp_path):
    """T8: a test that delegates its check to a local asserting helper is a real test."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD.replace(
        "        assert note_take_note('x') == 'x'", "        _check_note()") + '''

    def _check_note():
        """The shared check the test delegates to."""
        assert note_take_note('x') == 'x'
    ''')

    assert [one for one in code_lint(tmp_path)
            if one['kind'] == CODE_LINT_TEST_ASSERT] == []


def test_network_import_without_a_stub_is_advisory(tmp_path):
    """T5: a network import with no stub/guard in the file is a look, never a stop."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD.replace(
        '    """Checks for note_take: the note comes back as written."""',
        '    """Checks for note_take: the note comes back as written."""\n    import requests'))

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_NETWORK]

    assert len(found) == 1 and found[0]['level'] == 'look'


def test_network_import_with_a_stub_is_quiet(tmp_path):
    """T5: a file that names monkeypatch (or a fixture/mock) is taken to stub its calls."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD.replace(
        '    """Checks for note_take: the note comes back as written."""',
        '    """Checks for note_take: the note comes back as written."""\n    import requests')
        .replace('    def test_note_take_returns_the_note():',
                 '    def test_note_take_returns_the_note(monkeypatch):'))

    assert [one for one in code_lint(tmp_path)
            if one['kind'] == CODE_LINT_TEST_NETWORK] == []


def test_a_test_file_needs_a_module_docstring(tmp_path):
    """T3: a test file without a module docstring is flagged; no Search line is asked of it."""
    _file(tmp_path, 'note_take.py', '"""Takes a note."""\n')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD.split('"""', 2)[2].lstrip('\n'))

    found = [one for one in code_lint(tmp_path)
             if one['kind'] == CODE_LINT_DOCSTRING and one['file'].endswith('_test.py')]

    assert len(found) == 1 and found[0]['level'] == 'stop'


def test_test_order_debt_is_look_and_touch_makes_it_stop(tmp_path):
    """The order rule reads the same in a test, but its debt is look until the file changes."""
    _git_init(tmp_path)
    _file(tmp_path, 'mod_test.py', '''
        """Checks for mod."""


        def _helper():
            return 1


        def test_mod_uses_helper():
            """Catches the helper value."""
            assert _helper() == 1
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    old = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_PUBLIC_LATE]

    assert len(old) == 1 and old[0]['level'] == 'look'

    spot = tmp_path / 'mod_test.py'
    spot.write_text(spot.read_text(encoding='utf-8') + '''

def test_mod_another_case():
    """Catches another case."""
    assert _helper() == 1
''', encoding='utf-8')

    touched = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_PUBLIC_LATE]

    assert touched and all(one['level'] == 'stop' for one in touched)


def test_fix_moves_a_test_helper_below_the_tests(tmp_path):
    """`--fix` repairs the test order too: the helper lands below the last test."""
    _file(tmp_path, 'mod_test.py', '''
        """Checks for mod."""


        def _helper():
            return 1


        def test_mod_uses_helper():
            """Catches the helper value."""
            assert _helper() == 1
    ''')

    report = code_lint_fix(tmp_path / 'mod_test.py')

    assert report and ': manual:' not in report[0]
    text = (tmp_path / 'mod_test.py').read_text(encoding='utf-8')
    assert text.index('def test_mod_uses_helper') < text.index('def _helper')


def test_conftest_gets_the_docstring_rule_not_test_rules(tmp_path):
    """conftest.py is glue: a missing module docstring is flagged, a public fixture is not
    called a bad test name."""
    _file(tmp_path, 'conftest.py', '''
        import pytest


        @pytest.fixture
        def thing():
            return 1
    ''')

    kinds = {one['kind'] for one in code_lint(tmp_path)
             if one['file'].endswith('conftest.py')}

    assert CODE_LINT_DOCSTRING in kinds
    assert CODE_LINT_TEST_NAME not in kinds and CODE_LINT_TEST_SHAPE not in kinds


def test_duplicate_helper_across_three_files_is_advisory(tmp_path):
    """T7: one helper body copied into three test files is a look suggesting a fixture."""
    for name in ('a', 'b', 'c'):
        _file(tmp_path, f'{name}_test.py', '''
            """Checks."""


            def _rows():
                return [1, 2, 3]


            def test_%s_rows():
                """Catches rows."""
                assert _rows() == [1, 2, 3]
        ''' % name)

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_TEST_DUPLICATE]

    assert len(found) == 3 and all(one['level'] == 'look' for one in found)


def test_coverage_reports_public_functions_no_test_names(tmp_path):
    """T9: a public function no test file mentions is reported; a mentioned one is not."""
    _file(tmp_path, 'note_take.py', '''
        """Takes a note.

        Search: take a note.
        """


        def note_take_note(text: str) -> str:
            """Take one note.

            Search: take note.
            """
            return text


        def note_take_unused() -> None:
            """Nobody calls this.

            Search: unused note.
            """
            return None
    ''')
    _file(tmp_path, 'note_take_test.py', TEST_GOOD)

    rows = code_lint_coverage(tmp_path)

    assert len(rows) == 1 and rows[0]['names'] == ['note_take_unused']


def test_cli_coverage_is_a_hint_and_exits_zero(tmp_path):
    """`--coverage` never gates: it prints the hint and exits 0 even with unmentioned names."""
    _file(tmp_path, 'note_take.py', '''
        """Takes a note.

        Search: take a note.
        """


        def note_take_unused() -> None:
            """Nobody calls this.

            Search: unused note.
            """
            return None
    ''')

    got = _cli('--coverage', str(tmp_path))

    assert got.returncode == 0 and 'note_take_unused' in got.stdout


def test_e2e_harness_files_are_not_test_profile(tmp_path):
    """`tests_/e2e/` harness code (no `_test` suffix, `tests_` not `tests`) stays a tool file."""
    (tmp_path / 'tests_' / 'e2e').mkdir(parents=True)
    _file(tmp_path / 'tests_' / 'e2e', 'tests_e2e_probe.py', '''
        """The e2e probe harness."""


        def probe_run():
            """Runs the probe."""
            return 1
    ''')

    found = code_lint(tmp_path / 'tests_' / 'e2e' / 'tests_e2e_probe.py')

    assert CODE_LINT_TEST_NAME not in {one['kind'] for one in found}


# ── the env registry rule ──

# A clean tool that reads one declared variable: only the env rule could ring on it.
ENV_TOOL = '''
    """A notebook reader: reads its settings from the environment.

    Search: notebook env read.
    """
    import os


    def note_book_read() -> str:
        """Read the database host setting.

        Search: notebook read host.
        """
        return os.environ.get('MYSQL_HOST', 'mysql')
'''


def test_env_read_of_a_declared_var_is_quiet(tmp_path):
    """A variable the registry declares passes without a finding."""
    _file(tmp_path, 'note_book.py', ENV_TOOL)

    assert [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_ENV] == []


def test_env_read_of_an_undeclared_var_is_flagged(tmp_path):
    """A variable absent from the registry is a finding, stop in a new file."""
    _file(tmp_path, 'note_book.py', ENV_TOOL.replace('MYSQL_HOST', 'BRAND_NEW_VAR_XYZ'))

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_ENV]

    assert len(found) == 1 and found[0]['name'] == 'BRAND_NEW_VAR_XYZ'
    assert found[0]['level'] == 'stop'


def test_env_family_name_is_not_flagged(tmp_path):
    """A provider key matches the open `*_API_KEY` family — declared, so quiet."""
    _file(tmp_path, 'note_book.py', ENV_TOOL.replace('MYSQL_HOST', 'OPENAI_API_KEY'))

    assert [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_ENV] == []


def test_env_config_get_key_is_judged_uppercased(tmp_path):
    """config_get uppercases its key: a lowercase call reads the uppercase variable."""
    _file(tmp_path, 'note_book.py', ENV_TOOL.replace(
        "import os", "from clacoto_tools.config_.config_ import config_get").replace(
        "os.environ.get('MYSQL_HOST', 'mysql')", "config_get('brand_new_key')"))

    found = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_ENV]

    assert len(found) == 1 and found[0]['name'] == 'BRAND_NEW_KEY'


def test_env_runtime_key_is_left_alone(tmp_path):
    """A read whose key is a run-time variable cannot be named — no finding."""
    _file(tmp_path, 'note_book.py', ENV_TOOL.replace(
        "os.environ.get('MYSQL_HOST', 'mysql')", "os.environ.get(name)"))

    assert [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_ENV] == []


def test_env_debt_is_look_and_touch_makes_it_stop(tmp_path):
    """An old undeclared read is look; changing the function that holds it makes it stop."""
    _git_init(tmp_path)
    _file(tmp_path, 'note_book.py', ENV_TOOL.replace('MYSQL_HOST', 'BRAND_NEW_VAR_XYZ'))
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    old = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_ENV]

    assert len(old) == 1 and old[0]['level'] == 'look'

    spot = tmp_path / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8').replace("'mysql'", "'mysql2'"),
                    encoding='utf-8')

    new = [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_ENV]

    assert len(new) == 1 and new[0]['level'] == 'stop'


def test_env_read_declared_in_the_repo_file_is_quiet(tmp_path):
    """A path-plugged extension repo declares its vars in `.clacoto/env.json` — quiet."""
    (tmp_path / '.clacoto').mkdir()
    (tmp_path / '.clacoto' / 'env.json').write_text(json.dumps(
        [{'name': 'BRAND_NEW_VAR_XYZ', 'purpose': 'a repo switch', 'default': '0',
          'secret': False, 'owner': 'note_book.py'}]), encoding='utf-8')

    _file(tmp_path, 'note_book.py', ENV_TOOL.replace('MYSQL_HOST', 'BRAND_NEW_VAR_XYZ'))

    assert [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_ENV] == []


def test_env_family_from_the_repo_file_is_quiet(tmp_path):
    """A family declared in the repo file covers a derived name, the fallback name too."""
    (tmp_path / 'clacoto.env.json').write_text(json.dumps(
        [{'name': 'NOTE_BOOK_*_DIR', 'purpose': 'a repo family', 'owner': 'note_book.py'}]),
        encoding='utf-8')

    _file(tmp_path, 'note_book.py', ENV_TOOL.replace('MYSQL_HOST', 'NOTE_BOOK_CACHE_DIR'))

    assert [one for one in code_lint(tmp_path) if one['kind'] == CODE_LINT_ENV] == []


# ── the deprecated-alias rules ──

# `alias_use` names a registered old function or module; `alias_registration` catches an alias
# site the registry has no row for. Both stop on new/changed code and look on the debt; a row
# past its remove_after is a wall. The registry and the env registry hold old names on purpose.

def test_alias_use_stops_on_a_new_call_of_an_old_function(tmp_path):
    """A new module calling a registered old function name is a stop."""
    _file(tmp_path, 'note_book.py', '''
        """A consumer."""
        from project.project import project_root


        def note_book_run(path):
            """Use the old name."""
            return project_root(path)
    ''')
    found = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_USE]
    assert found and all(one['level'] == 'stop' for one in found)
    assert any(one['name'] == 'project_root' for one in found)


def test_alias_use_stops_on_a_new_import_of_an_old_module(tmp_path):
    """A new module importing a registered old module address is a stop."""
    _file(tmp_path, 'note_book.py', '''
        """A consumer."""
        import mysql_.backup_engine


        def note_book_run():
            """Touch the old address."""
            return mysql_.backup_engine
    ''')
    found = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_USE]
    assert found and all(one['level'] == 'stop' for one in found)


def test_alias_use_stops_on_a_prefixed_import_of_a_path_renamed_module(tmp_path):
    """A `clacoto.`-prefixed import of a path-renamed module is a stop, not a blind spot.

    The path-rename rows are registered by reference as bare addresses
    (`sqllite3.sqllite3_`), while layer code imports the prefixed spelling
    (`clacoto.sqllite3.sqllite3_`); a match on the written form alone let such an
    import slip past the rule — the wheel crash the renamed-imports guard caught.
    """
    _file(tmp_path, 'note_book.py', '''
        """A consumer."""
        from clacoto.sqllite3.sqllite3_ import sqllite3_copy_readonly


        def note_book_run(path):
            """Use the old address."""
            return sqllite3_copy_readonly(path)
    ''')
    found = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_USE]
    assert found and all(one['level'] == 'stop' for one in found)
    assert any(one['name'] == 'clacoto.sqllite3.sqllite3_' for one in found)


def test_alias_use_prefixed_module_import_debt_is_look_and_touch_makes_it_stop(tmp_path):
    """The prefixed old module import is look on committed debt; editing its line makes it stop."""
    _git_init(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        """A consumer."""
        from clacoto.sqllite3.sqllite3_ import sqllite3_copy_readonly


        def note_book_run(path):
            """Use the old address."""
            return sqllite3_copy_readonly(path)
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    old = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_USE]
    assert old and all(one['level'] == 'look' for one in old)
    assert any(one['name'] == 'clacoto.sqllite3.sqllite3_' for one in old)

    spot = tmp_path / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8').replace(
        'from clacoto.sqllite3.sqllite3_ import sqllite3_copy_readonly',
        'from clacoto.sqllite3.sqllite3_ import sqllite3_copy_readonly  # touched'),
        encoding='utf-8')
    new = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_USE]
    assert any(one['level'] == 'stop' and one['name'] == 'clacoto.sqllite3.sqllite3_'
               for one in new)


def test_alias_use_reads_a_call_string_only_as_a_dotted_address(tmp_path, monkeypatch):
    """A string in a call hits a module row only when it is dotted: `git config` is data.

    A bare word named by a module row is an everyday collision — a git subcommand, a dict
    key — while every real use of an old module address in a call is a dotted one.
    """
    from clacoto.code_ import code_lint as cl
    from clacoto.clacoto.clacoto_alias import DeprecatedAlias
    dotted = DeprecatedAlias('config_.config_def', 'config_.config_lint', 'module', 'x.py:1',
                             '2026-06-01', '2027-01-15')
    bare = DeprecatedAlias('config', 'config_', 'module', 'x.py:2', '2026-06-01', '2027-01-15')
    monkeypatch.setattr(cl, '_alias_index',
                        lambda: ({}, {'config_.config_def': dotted, 'config': bare}))
    _file(tmp_path, 'note_book.py', '''
        """A consumer."""
        import importlib


        def note_book_run():
            """Hand a git section name and one real old address to a call."""
            print('config')
            return importlib.import_module('config_.config_def')
    ''')
    found = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_USE]
    assert [one['name'] for one in found] == ['config_.config_def']


def test_alias_use_debt_is_look_and_touch_makes_it_stop(tmp_path):
    """An old call of a deprecated name is look; editing the function that holds it makes it stop."""
    _git_init(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        """A consumer."""
        from project.project import project_root


        def note_book_run(path):
            """Use the old name."""
            return project_root(path)
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')

    old = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_USE]
    assert old and all(one['level'] == 'look' for one in old)

    spot = tmp_path / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8').replace('return project_root(path)',
                                                            'return project_root(path or ".")'),
                    encoding='utf-8')
    new = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_USE]
    assert any(one['level'] == 'stop' and one['name'] == 'project_root' for one in new)


def test_alias_use_wall_stops_past_remove_after(tmp_path, monkeypatch):
    """A row past its remove_after is a wall: the use stops even on an untouched debt line."""
    from clacoto.code_ import code_lint as cl
    from clacoto.clacoto.clacoto_alias import DeprecatedAlias
    row = DeprecatedAlias('note_book_old', 'note_book_new', 'function', 'x.py:1',
                          '2020-01-01', '2020-01-02')
    monkeypatch.setattr(cl, '_alias_index', lambda: ({'note_book_old': row}, {}))
    _git_init(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        """A consumer."""
        def note_book_run():
            """Use the past-due name."""
            return note_book_old()
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')
    found = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_USE]
    assert found and all(one['level'] == 'stop' for one in found)
    assert any('remove_after' in one['what'] for one in found)


def test_alias_registration_stops_on_a_new_unregistered_site(tmp_path):
    """A new old = new function rebind in the layer, with no registry row, is a stop."""
    _alias_layer(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        """A module."""
        note_book_root = config_root_note_book_root
    ''')
    found = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_REGISTRATION]
    assert len(found) == 1 and found[0]['level'] == 'stop'
    assert found[0]['name'] == 'note_book_root'


def test_alias_registration_quiet_on_a_registered_site(tmp_path):
    """A rebind whose old name is registered gives no registration finding."""
    _alias_layer(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        """A module."""
        project_root = config_root_project_root
    ''')
    assert [one for one in _alias_kinds(tmp_path)
            if one['kind'] == CODE_LINT_ALIAS_REGISTRATION] == []


def test_alias_registration_silent_outside_the_layer(tmp_path):
    """An extension/project cannot register into the layer registry — the rule is silent there."""
    _file(tmp_path, 'deps_js.py', '''
        """A dependency walker."""
        from clacoto_tools.file_.file_walk import FILE_WALK_SKIP

        DEPS_JS_SKIP = FILE_WALK_SKIP
    ''')
    assert [one for one in _alias_kinds(tmp_path)
            if one['kind'] == CODE_LINT_ALIAS_REGISTRATION] == []


def test_alias_use_stays_outside_the_layer_while_registration_is_silent(tmp_path):
    """In an extension a registered old name still stops on use; an unregistered rebind is silent."""
    _file(tmp_path, 'deps_js.py', '''
        """A dependency walker."""
        from clacoto_tools.file_.file_walk import FILE_WALK_SKIP
        from project.project import project_root

        DEPS_JS_SKIP = FILE_WALK_SKIP


        def deps_js_run(path):
            """Use the old name."""
            return project_root(path)
    ''')
    found = _alias_kinds(tmp_path)
    assert [one for one in found if one['kind'] == CODE_LINT_ALIAS_REGISTRATION] == []
    use = [one for one in found if one['kind'] == CODE_LINT_ALIAS_USE]
    assert use and all(one['level'] == 'stop' for one in use)


def test_alias_registration_constant_reuse_is_look_in_the_layer(tmp_path):
    """An imported cross-prefix UPPER_CASE rebind in the layer is advisory look, not a stop."""
    _alias_layer(tmp_path)
    _file(tmp_path, 'deps_js.py', '''
        """A dependency walker."""
        from clacoto_tools.file_.file_walk import FILE_WALK_SKIP, file_walk

        DEPS_JS_SKIP = FILE_WALK_SKIP


        def deps_js_run(path):
            """Walk."""
            return file_walk(path, ('.js',), skip=DEPS_JS_SKIP)
    ''')
    found = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_REGISTRATION]
    assert len(found) == 1 and found[0]['level'] == 'look'
    assert found[0]['name'] == 'DEPS_JS_SKIP'


def test_alias_registration_same_prefix_constant_rebind_still_stops(tmp_path):
    """A same-module-prefix UPPER_CASE rebind is a genuine alias candidate — still a stop."""
    _alias_layer(tmp_path)
    _file(tmp_path, 'note_book.py', '''
        """A module."""
        from note_book_walk import NOTE_BOOK_SKIP, note_book_walk_run

        NOTE_BOOK_OLD_SKIP = NOTE_BOOK_SKIP


        def note_book_run(path):
            """Walk."""
            return note_book_walk_run(path, skip=NOTE_BOOK_OLD_SKIP)
    ''')
    found = [one for one in _alias_kinds(tmp_path) if one['kind'] == CODE_LINT_ALIAS_REGISTRATION]
    assert len(found) == 1 and found[0]['level'] == 'stop'
    assert found[0]['name'] == 'NOTE_BOOK_OLD_SKIP'


def test_alias_rules_exempt_the_registry_and_the_env_registry():
    """The registry and config_env hold the old names on purpose — no alias findings there."""
    root = Path(__file__).resolve().parents[3]
    paths = [root / 'src/clacoto/clacoto/clacoto_alias.py']
    spec = importlib.util.find_spec('clacoto_tools.config_.config_env')
    if spec and spec.origin:
        paths.append(Path(spec.origin))
    for path in paths:
        assert [one for one in code_lint(path)
                if one['kind'] in (CODE_LINT_ALIAS_USE, CODE_LINT_ALIAS_REGISTRATION)] == []


# ── the hook profile ──

# The next step is one dispatcher per event importing every hook of that event, so these rules
# are not style: a hook the dispatcher cannot import and call is a hook that does not run.

def test_hook_of_the_new_shape_is_quiet(tmp_path):
    """The shape of `docs/rule/pattern_hook.md`: the card, the function named as the file, the
    heavy import inside, three lines of shim. Nothing to say — and no `cli_help`, no trailing
    underscore: the CLI and the project-package rules stand down in a hook tree."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150}",
        '        from clacoto.tool_.tool_usage_bash import tool_usage_bash_log\n'
        '        tool_usage_bash_log(event)\n\n        return {}\n'))

    assert _hook(spot) == []


def test_hook_without_card_is_reported(tmp_path):
    """A hook the dispatcher cannot place: no `HOOK`, so no event, no matcher, no budget."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src('', '        return {}\n'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_SHAPE]

    assert len(found) == 1 and 'no `HOOK`' in found[0]['what']


def test_hook_card_missing_a_key_is_reported(tmp_path):
    """`budget_ms` is what the live check measures the hook against — a card without it lies."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show'}",
        '        return {}\n'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_SHAPE]

    assert len(found) == 1 and '`budget_ms` is missing' in found[0]['what']


def test_hook_card_invented_key_is_reported(tmp_path):
    """`timeout` is a key of `hooks.json`, not of the card: two places would say one thing."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150,\n"
        "       'timeout': 10}", '        return {}\n'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_SHAPE]

    assert len(found) == 1 and '`timeout`' in found[0]['what']


def test_hook_card_event_of_another_event_is_reported(tmp_path):
    """An event Claude Code never calls: the hook sits registered and silent forever."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostTool', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150}",
        '        return {}\n'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_SHAPE]

    assert len(found) == 1 and 'PostTool' in found[0]['what']


def test_hook_budget_over_a_second_needs_a_word(tmp_path):
    """A hook is paid on every tool call; a card claiming over a second either measured it
    or guessed. The validator cannot tell which — it asks, and the `budget_why` key answers."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 4000}",
        '        return {}\n'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_BUDGET]

    assert len(found) == 1 and found[0]['level'] == 'stop'
    assert 'budget_why' in found[0]['what'] and '4000' in found[0]['what']


def test_hook_budget_why_is_a_word_of_excuse(tmp_path):
    """The key silences the rule, not the measurement: over a second stands when a sentence
    in the card says why. An empty sentence argues nothing and reports again."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 4000,\n"
        "       'budget_why': 'the deploy command this gate watches runs the precheck'}",
        '        return {}\n'))

    assert _hook(spot) == []

    spot = _hook_tree(tmp_path / 'empty', 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 4000,\n"
        "       'budget_why': '   '}", '        return {}\n'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_BUDGET]

    assert len(found) == 1


def test_hook_gate_without_valve_is_reported(tmp_path):
    """A gate with nothing to mute it is a gate nobody can get past."""
    spot = _hook_tree(tmp_path, 'claude_hook_deploy.py', _hook_src(
        "HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate', 'budget_ms': 200}",
        '        return {}\n'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_VALVE]

    assert len(found) == 1 and 'no `valve`' in found[0]['what']


def test_hook_gate_valve_named_otherwise_is_reported(tmp_path):
    """One grammar for the mutes — `deploy_doctor` lists them by that shape."""
    spot = _hook_tree(tmp_path, 'claude_hook_deploy.py', _hook_src(
        "HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate', 'budget_ms': 200,\n"
        "       'valve': 'DEPLOY_GATE_OK'}", '        return {}\n'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_VALVE]

    assert len(found) == 1 and 'DEPLOY_GATE_OK' in found[0]['what']


def test_hook_gate_valve_new_and_old_spellings_are_quiet(tmp_path):
    """`CLAUDE_HOOK_<WHAT>_PASS` is the valve now; the old `CLAUDE_GATE_` spelling still passes."""
    for valve in ('CLAUDE_HOOK_DEPLOY_PASS', 'CLAUDE_GATE_DEPLOY_PASS'):
        spot = _hook_tree(tmp_path, 'claude_hook_deploy.py', _hook_src(
            f"HOOK = {{'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate', "
            f"'budget_ms': 200, 'valve': '{valve}'}}", '        return {}\n'))

        assert [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_VALVE] == []


def test_hook_name_says_another_kind_than_the_card(tmp_path):
    """An extension `gate_` prefix is the reader's first word about what stops a call; a card
    saying `show` there means either the name or the card lies. A core hook carries no kind
    in its file name, so only the extension names still speak for themselves."""
    (tmp_path / '.claude-plugin').mkdir()
    (tmp_path / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': 'clacoto-foo'}), encoding='utf-8')
    spot = tmp_path / 'hooks' / 'claude_foo' / 'gate'
    spot.mkdir(parents=True)
    _file(spot, 'claude_foo_gate_bar.py', _hook_src(
        "HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'show', "
        "'budget_ms': 200, 'valve': 'CLAUDE_GATE_BAR_PASS'}",
        '        return {}\n', entry='claude_foo_gate_bar'))
    _hook_registry(tmp_path, 'hooks/claude_foo/gate/claude_foo_gate_bar.py')

    found = [one for one in code_lint(tmp_path / 'hooks') if one['kind'] == CODE_LINT_HOOK_NAME]

    assert len(found) == 1 and 'the file reads as a gate' in found[0]['what']


def test_hook_without_entry_function_is_reported(tmp_path):
    """The dispatcher imports the module and calls the function named as the file; under
    another name the hook cannot be called at all."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150}",
        '        return {}\n', entry='claude_hook_usage_say'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_FUNC]

    assert len(found) == 1 and 'no `claude_hook_tool_usage()`' in found[0]['what']


def test_hook_entry_function_of_other_parameters_is_reported(tmp_path):
    """One parameter — the event. Where there are more, the dispatcher has to know where
    each of them comes from, and that knowledge belongs to no hook."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150}",
        '        return {}\n', args='event: dict, cwd: str'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_FUNC]

    assert len(found) == 1 and 'event, cwd' in found[0]['what']


def test_hook_printing_outside_the_shim_is_reported(tmp_path):
    """What a hook has to say goes into the object it returns: `print` here writes into
    whichever process imported it."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150}",
        "        print('cost')\n\n        return {}\n"))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_IO]

    assert len(found) == 1 and found[0]['name'] == 'print'


def test_hook_shim_may_read_the_pipe_and_answer_with_a_code(tmp_path):
    """The three lines under `if __name__` are the CLI of the migration period — stdin, the
    printed answer, the exit code. Quiet, while the function itself stays clean."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150}",
        '        return {}\n',
        shim='        import sys\n\n        print(sys.stdin.read())\n'
             '\n        raise SystemExit(0)'))

    assert _hook(spot) == []


def test_hook_heavy_import_at_module_top_is_reported(tmp_path):
    """The dispatcher pays a module top in every process it starts; the layer goes inside."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150}",
        '        return {}\n',
        top='from clacoto.tool_.tool_usage_bash import tool_usage_bash_log'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_IMPORT]

    assert len(found) == 1 and found[0]['name'] == 'clacoto'


def test_hook_standard_library_at_module_top_is_quiet(tmp_path):
    """`json` and `sys` cost nothing: the rule is about the layer, not about imports."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150}",
        '        return {}\n', top='import json\nimport sys'))

    assert _hook(spot) == []


def test_hook_finding_the_root_itself_is_reported(tmp_path):
    """A line of `sys.path` against `__file__` is one finding, not three: the launcher lays
    the floors, and a hook that lays them again runs from wherever it was copied to."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150}",
        '        return {}\n',
        top='import sys\nfrom pathlib import Path\n\n'
            'sys.path.insert(0, str(Path(__file__).resolve().parents[1]))'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_ROOT]

    assert len(found) == 1


def test_hook_tree_folders_follow_the_hook_grammar(tmp_path):
    """`claude_hook/`, `claude_toy/`, `gate/`, `hook/` — and the trailing underscore of a
    project package would break the path the launcher lays for exactly these files."""
    spot = tmp_path / 'hooks'

    _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150}",
        '        return {}\n'))
    (spot / 'claude_hook' / 'gate').mkdir(parents=True)
    (spot / 'claude_hook' / 'tools_').mkdir()
    _file(spot / 'claude_hook' / 'gate', 'claude_hook_tool_shadow.py', GOOD)
    _file(spot / 'claude_hook' / 'tools_', 'tools_read.py', GOOD)

    found = [one for one in code_lint(spot) if one['kind'] == CODE_LINT_PACKAGE_DIR]

    assert [one['name'] for one in found] == ['tools_']


def test_hook_plumbing_is_judged_as_a_tool_not_as_a_hook(tmp_path):
    """`claude_hook.py` reads the pipe and chooses the exit code — that is its work; the card
    rules belong to the hooks it calls."""
    spot = tmp_path / 'src' / 'clacoto' / 'hook_' / 'claude_hook'
    spot.mkdir(parents=True)
    _file(spot, 'claude_hook.py', GOOD)

    assert [one for one in code_lint(spot) if one['kind'] in CODE_LINT_HOOK_KINDS] == []


def test_hook_profile_is_picked_from_the_path(tmp_path):
    """The `hooks/` in the path is the whole switch, and `--profile hook` forces it over a tree."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src('', '        return {}\n'))

    assert any(one['kind'] == CODE_LINT_HOOK_SHAPE for one in code_lint(spot))

    got = _cli('--profile', 'hook', str(spot))

    assert got.returncode == 1 and 'invalid choice' not in got.stderr


def test_hook_new_file_blocks_and_old_debt_advises(tmp_path):
    """The migration rule: the shape is a wall for a hook written or touched now, and only an
    announcement for the hooks that grew before it."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src('', '        return {}\n'))
    _git_init(tmp_path)
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'hooks before the shape')
    _file(spot, 'claude_hook_new_hook.py', _hook_src('', '        return {}\n'))
    _hook_registry(tmp_path, 'src/clacoto/hook_/claude_hook/claude_hook_tool_usage.py',
                   'src/clacoto/hook_/claude_hook/claude_hook_new_hook.py')

    old = [one for one in _hook(spot) if 'tool_usage' in one['file']]
    new = [one for one in _hook(spot) if 'new_hook' in one['file']]

    assert {one['level'] for one in old} == {'look'}
    assert {one['level'] for one in new} == {'stop'}


def test_hook_helper_under_hooks_is_an_ordinary_tool(tmp_path):
    """A plugin's hooks package holds helpers too — the shared `__main__` shim the hooks import:
    the wiring does not name it and it carries no card, so the tool profile speaks about it
    (the function prefix here), and none of the hook rules does."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src(
        "HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 150}",
        '        return {}\n'))
    _file(spot, 'claude_hook_shim.py', '''
        """The shared shim the hooks call: the pipe in, the answer out.

        Search: hook shim, shared main shim.
        """


        def say_answer(run, event):
            """Run one hook on the parsed event and answer.

            Search: shim run hook answer.
            """
            return run(event)
    ''')

    found = [one for one in code_lint(spot) if one['file'].endswith('claude_hook_shim.py')]

    assert not code_lint_is_hook(spot / 'claude_hook_shim.py')
    assert code_lint_is_hook(spot / 'claude_hook_tool_usage.py')
    assert {one['kind'] for one in found} == {CODE_LINT_PREFIX}


def test_hook_registered_without_a_card_is_still_a_hook(tmp_path):
    """The wiring is the registration: a hook `hooks.json` names owes the card even before it
    carries one — the missing card is the debt the profile reports, not an exemption from it."""
    spot = _hook_tree(tmp_path, 'claude_hook_tool_usage.py', _hook_src('', '        return {}\n'))

    found = [one for one in _hook(spot) if one['kind'] == CODE_LINT_HOOK_SHAPE]

    assert code_lint_is_hook(spot / 'claude_hook_tool_usage.py')
    assert len(found) == 1 and 'no `HOOK`' in found[0]['what']


def test_hook_card_without_registration_is_still_a_hook(tmp_path):
    """The card is the module's own registration: a hook nothing wires yet is judged by the hook
    rules all the same — here the card says a gate, so the gate owes a valve, even though the
    file name says nothing about a kind. A tool routing would say nothing."""
    spot = tmp_path / 'src' / 'clacoto' / 'hook_' / 'claude_hook'
    spot.mkdir(parents=True)
    _file(spot, 'claude_hook_orphan.py', _hook_src(
        "HOOK = {'event': 'Stop', 'matcher': '', 'kind': 'gate', 'budget_ms': 150}",
        '        return {}\n', entry='claude_hook_orphan'))

    found = [one for one in code_lint(spot) if one['kind'] in CODE_LINT_HOOK_KINDS]

    assert code_lint_is_hook(spot / 'claude_hook_orphan.py')
    assert {one['kind'] for one in found} == {CODE_LINT_HOOK_VALVE}


def test_hook_extension_prefix_from_the_plugin_manifest(tmp_path):
    """An extension names its hooks after itself: a manifest `clacoto-foo` allows
    `claude_foo_gate_*` as a gate and `claude_foo/` as a subject folder — the registered hook is
    judged by the hook rules and passes them, and no folder finding rings."""
    (tmp_path / '.claude-plugin').mkdir()
    (tmp_path / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': 'clacoto-foo'}), encoding='utf-8')
    spot = tmp_path / 'hooks' / 'claude_foo' / 'gate'
    spot.mkdir(parents=True)
    _file(spot, 'claude_foo_gate_bar.py', _hook_src(
        "HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate', "
        "'budget_ms': 150, 'valve': 'CLAUDE_GATE_BAR_PASS'}",
        '        return {}\n', entry='claude_foo_gate_bar'))
    _hook_registry(tmp_path, 'hooks/claude_foo/gate/claude_foo_gate_bar.py')

    found = code_lint(tmp_path / 'hooks')

    assert code_lint_is_hook(spot / 'claude_foo_gate_bar.py')
    assert not [one for one in found if one['kind'] in CODE_LINT_HOOK_KINDS]
    assert not [one for one in found if one['kind'] == CODE_LINT_PACKAGE_DIR]


def test_hook_extension_prefix_comes_from_the_manifest(tmp_path):
    """The kind comes from the card, not from the prefix: a `claude_foo_gate_*` file with a
    gate card passes the name rule with or without the manifest — the manifest's own
    `claude_foo_` prefix is only what admits the extension's subject to the name rule at
    all, and a gate card owes its valve either way."""
    spot = tmp_path / 'hooks' / 'claude_foo' / 'gate'
    spot.mkdir(parents=True)
    _file(spot, 'claude_foo_gate_bar.py', _hook_src(
        "HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate', "
        "'budget_ms': 150, 'valve': 'CLAUDE_GATE_BAR_PASS'}",
        '        return {}\n', entry='claude_foo_gate_bar'))
    _hook_registry(tmp_path, 'hooks/claude_foo/gate/claude_foo_gate_bar.py')

    def named() -> list:
        return [one for one in code_lint(tmp_path / 'hooks')
                if one['kind'] == CODE_LINT_HOOK_NAME]

    def valved() -> list:
        return [one for one in code_lint(tmp_path / 'hooks')
                if one['kind'] == CODE_LINT_HOOK_VALVE]

    assert named() == [] and valved() == []

    (tmp_path / '.claude-plugin').mkdir()
    (tmp_path / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': 'clacoto-foo'}), encoding='utf-8')

    assert named() == [] and valved() == []


# ── implementation details ──

def _hook_src(card: str, body: str, entry: str = '', args: str = 'event: dict',
              top: str = '', shim: str = '') -> str:
    """A hook module of the new shape, with the card, the body and the shim given.

    Everything comes out indented by one level, as `_file` dedents the fixtures of this file;
    the docstrings are the file's own — a hook is a module of the layer and owes the same
    Search lines as any other file. The fixtures vary the shape, not the manners.

    Args:
        card: the `HOOK` assignment; empty for a hook that has no card yet.
        body: lines of the entry function, already indented as its body.
        entry: the function name — by default the stem of the file, as the shape asks.
        args: the parameter list of the entry function.
        top: lines between the docstring and the card, indented as the module top.
        shim: the lines under `if __name__`; the three of the shape by default.
    """
    name = entry or 'claude_hook_tool_usage'
    shim = (textwrap.indent(textwrap.dedent(shim).strip('\n'), '    ') if shim else
            f'    from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli\n'
            f'\n'
            f'    claude_hook_cli({name}, HOOK)')
    lines = ['"""Answers one Claude Code event and says what it saw.',
             '',
             'Search: hook event answer, claude hook shape.',
             '"""']

    if top:
        lines.extend(['', textwrap.dedent(top).strip('\n')])

    if card:
        lines.extend(['', '', textwrap.dedent(card).strip('\n')])

    lines.extend(['', '',
                  f'def {name}({args}) -> dict:',
                  '    """What the event asks of the hook; the answer object, empty — quiet.',
                  '',
                  '    Search: hook event answer object.',
                  '    """',
                  textwrap.indent(textwrap.dedent(body).strip('\n'), '    '),
                  '',
                  "if __name__ == '__main__':",
                  shim])

    return '\n'.join(lines)


def _hook_tree(tmp_path, name: str, code: str) -> Path:
    """The module plus the test next door, under a `src/clacoto/hook_/claude_hook/` tree, and the wiring
    that registers it: a hook is what `hooks.json` names or what carries a card, so the fixture
    says both — the module is registered even when its card is the thing under test.

    The test is the card's own rule: a hook without a test next to it is a hook nobody ran.

    Search: hook module fixture with its test next door
    """
    spot = tmp_path / 'src' / 'clacoto' / 'hook_' / 'claude_hook'
    spot.mkdir(parents=True, exist_ok=True)
    (spot / name).write_text(code, encoding='utf-8')
    _hook_registry(tmp_path, f'src/clacoto/hook_/claude_hook/{name}')
    _file(spot, f"{name.removesuffix('.py')}_test.py", '''
        """Checks for the hook: the event in, the answer out.

        Search: hook test, claude hook shape test.
        """
        import json


        def test_hook_answers_an_empty_event():
            """An event with nothing in it still answers with an object."""
            assert json.loads('{}') == {}
    ''')

    return spot


def _hook_registry(tmp_path, *rels: str) -> None:
    """The `hooks/hooks.json` of a fixture repo: one command entry per registered file."""
    wiring = {'hooks': {'PreToolUse': [{'matcher': 'Bash', 'hooks': [
        {'type': 'command', 'command': '${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh', 'args': [rel]}
        for rel in rels]}]}}
    spot = tmp_path / 'hooks'
    spot.mkdir(parents=True, exist_ok=True)
    (spot / 'hooks.json').write_text(json.dumps(wiring), encoding='utf-8')


def _hook(root) -> list:
    """The findings the hook profile is about, and the two rules it takes over: the test next
    door, and the folder names."""
    kinds = set(CODE_LINT_HOOK_KINDS) | {CODE_LINT_TEST, CODE_LINT_PACKAGE_DIR, CODE_LINT_CLI}

    return [one for one in code_lint(root) if one['kind'] in kinds]


def _order(root) -> list:
    """The order findings only: the fixtures live outside git, so the pattern rules
    there are noisy by design — the order half must stay provably unchanged."""
    return [one for one in code_lint(root) if one['kind'] in CODE_LINT_ORDER_KINDS]


def _alias_kinds(root) -> list:
    """The deprecated-alias findings only: a use of an old name, a site without a row."""
    return [one for one in code_lint(root)
            if one['kind'] in (CODE_LINT_ALIAS_USE, CODE_LINT_ALIAS_REGISTRATION)]


def _alias_layer(root: Path) -> Path:
    """Make `root` a layer checkout: the registry file an alias must be registered into.

    The alias-registration gate is scoped to the layer; a bare tmp_path is an extension/project.
    """
    marker = root / 'src' / 'clacoto' / 'clacoto' / 'clacoto_alias.py'
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text('"""The registry marker for the scope test."""\n', encoding='utf-8')
    return root


def _file(root, name: str, code: str) -> None:
    (root / name).write_text(textwrap.dedent(code).lstrip('\n'), encoding='utf-8')


def _refused(tmp_path, reason: str) -> None:
    """The file stays byte-identical and the report says `manual:` with the reason."""
    before = (tmp_path / 'mod.py').read_bytes()

    report = code_lint_fix(tmp_path / 'mod.py')

    assert len(report) == 1 and ': manual:' in report[0] and reason in report[0]
    assert (tmp_path / 'mod.py').read_bytes() == before


def _git_init(root: Path) -> None:
    """A throwaway repository: the stop/look split has no other home."""
    _git(root, 'init', '-q')
    _git(root, 'config', 'user.name', 'test')
    _git(root, 'config', 'user.email', 'test@example.invalid')


def _git(root: Path, *args: str) -> None:
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-C', str(root), *args],
                   capture_output=True, text=True, check=True)


def _cli(*args: str):
    """Run the module CLI over this checkout (the shared stand runs another copy)."""
    root = Path(__file__).resolve().parents[3]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, (root / 'src', root, root / 'clacoto-tools'))))
    return subprocess.run([sys.executable, '-m', 'clacoto.code_.code_lint', *args],
                          capture_output=True, text=True, env=env, timeout=60)
