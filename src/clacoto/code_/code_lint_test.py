"""Checks for `code_lint`: the tool pattern — order, names, docstrings, Search lines.

One test per rule, a good fixture and a bad one; the order half carries over from
`code_def_order` byte for byte — its findings, report lines, and `--fix` refusals must
not have changed while the module grew. The diff half pins the stop/look split: new and
changed code owes the pattern, the old code only hears about it.

Search: code_lint tests, tool pattern checks tests, lint rules fixtures.
"""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from clacoto.code_.code_lint import (CODE_LINT_CLI, CODE_LINT_CYRILLIC,
                                     CODE_LINT_DOCSTRING, CODE_LINT_FILE_ACTION,
                                     CODE_LINT_FOLDER_WORD, CODE_LINT_GRAMMAR,
                                     CODE_LINT_MAIN_LATE, CODE_LINT_PACKAGE_DIR,
                                     CODE_LINT_PREFIX, CODE_LINT_PUBLIC_LATE,
                                     CODE_LINT_SEARCH, CODE_LINT_TEST,
                                     CODE_LINT_ORDER_KINDS, code_lint,
                                     code_lint_fix, code_lint_format)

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


# ————— the order rules, inherited from `code_def_order` —————

def test_clean_module_is_quiet(tmp_path):
    """The reference fixture: a compliant module yields no findings at all."""
    _file(tmp_path, 'note_book.py', GOOD)

    assert code_lint(tmp_path) == []


def test_public_after_private_def_is_flagged(tmp_path):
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
    _file(tmp_path, 'mod.py', '''
        _LIMIT = 5


        def public_one():
            return _LIMIT
    ''')

    assert _order(tmp_path) == []


def test_public_constant_after_private_def_is_flagged(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        PUBLIC = 2
    ''')

    found = _order(tmp_path)

    assert [(one['name'], one['after']) for one in found] == [('PUBLIC', '_helper')]


def test_class_body_is_checked_own_scope(tmp_path):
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
    the nearer folder's word is enough (§1.1)."""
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

def test_changed_code_stops_untouched_code_advises(tmp_path):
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


# ————— the fix engine, inherited untouched —————

def test_fix_moves_private_below_last_public(tmp_path):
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
    _file(tmp_path, 'mod.py', '''
        def _wrap(func):
            return func


        @_wrap
        def public_one():
            return 1
    ''')

    _refused(tmp_path, '_wrap')


def test_fix_refuses_default_argument_dependency(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one(value=_helper()):
            return value
    ''')

    _refused(tmp_path, '_helper')


def test_fix_refuses_base_class_dependency(tmp_path):
    _file(tmp_path, 'mod.py', '''
        class _Base:
            pass


        class Public(_Base):
            pass
    ''')

    _refused(tmp_path, '_Base')


def test_fix_refuses_class_attribute_dependency(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        class Public:
            value = _helper()
    ''')

    _refused(tmp_path, '_helper')


def test_fix_refuses_module_level_statement_dependency(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        VALUE = _helper()


        def public_one():
            return VALUE
    ''')

    _refused(tmp_path, '_helper')


def test_fix_refuses_type_alias_dependency(tmp_path):
    _file(tmp_path, 'mod.py', '''
        class _Base:
            pass


        Alias = list[_Base]


        def public_one():
            return 1
    ''')

    _refused(tmp_path, '_Base')


def test_fix_refuses_annotation_without_future_import(tmp_path):
    _file(tmp_path, 'mod.py', '''
        class _Base:
            pass


        def public_one() -> _Base:
            return _Base()
    ''')

    _refused(tmp_path, '_Base')


def test_fix_allows_annotation_with_future_import(tmp_path):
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
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        PUBLIC = 2
    ''')

    report = code_lint_fix(tmp_path / 'mod.py')

    assert report == [f"{tmp_path / 'mod.py'}: moved _helper below PUBLIC"]
    assert _order(tmp_path / 'mod.py') == []


def test_fix_is_idempotent(tmp_path):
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
    _file(tmp_path, 'mod.py', '''
        class Box:
            def _priv(self):
                return 1


            def go(self):
                return 2
    ''')

    _refused(tmp_path, 'class bodies')


def test_fix_broken_file_is_left_alone(tmp_path):
    (tmp_path / 'broken.py').write_text('def (:\n', encoding='utf-8')

    assert code_lint_fix(tmp_path / 'broken.py') == []
    assert (tmp_path / 'broken.py').read_text(encoding='utf-8') == 'def (:\n'


# ————— the report —————

def test_format_shows_first_hit_then_every_one():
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
    found = [{'file': '/x/mod.py', 'line': 4, 'name': 'go_help',
              'kind': CODE_LINT_GRAMMAR, 'level': 'stop', 'what': 'the action must end the name'}]

    out = code_lint_format(found)

    assert 'function_grammar (line 4) go_help: the action must end the name' in out


# ————— the CLI —————

def test_cli_check_default_fix_and_dry(tmp_path):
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
    _file(tmp_path, 'mod.py', '"""No search line."""\n')

    got = _cli('--json', str(tmp_path / 'mod.py'))

    assert got.returncode == 1
    rows = json.loads(got.stdout)
    assert any(one['kind'] == CODE_LINT_SEARCH and one['level'] == 'stop' for one in rows)


def test_cli_full_lists_the_debt(tmp_path):
    """Without `--full` the advisory half is one count line; with it — every old line."""
    _git_init(tmp_path)
    _file(tmp_path, 'mod.py', '''
        """No search line here."""


        def _helper():
            return 1


        def mod_go():
            return _helper()
    ''')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')
    target = str(tmp_path / 'mod.py')

    short = _cli(target)
    full = _cli('--full', target)

    assert short.returncode == 1 and full.returncode == 1
    assert 'pattern debt (advisory' in short.stdout and 'search_line' not in short.stdout
    assert 'search_line' in full.stdout and 'pattern debt' not in full.stdout


def test_cli_dry_without_fix_is_a_usage_error(tmp_path):
    got = _cli('--dry', str(tmp_path))

    assert got.returncode == 2 and '--fix' in got.stderr


# ── implementation details ──

def _order(root) -> list:
    """The order findings only: the fixtures live outside git, so the pattern rules
    there are noisy by design — the order half must stay provably unchanged."""
    return [one for one in code_lint(root) if one['kind'] in CODE_LINT_ORDER_KINDS]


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
    env = dict(os.environ, PYTHONPATH=f'{root / "src"}{os.pathsep}{root}')
    return subprocess.run([sys.executable, '-m', 'clacoto.code_.code_lint', *args],
                          capture_output=True, text=True, env=env, timeout=60)
