"""Checks for `code_python`: annotations and f-strings on the oldest promised Python."""
import subprocess
import textwrap
import tokenize

from clacoto.code_.code_python import code_python, code_python_main


def test_unbound_return_annotation_is_found(tmp_path):
    """A name imported only inside the function is not bound when the def runs."""
    _repo(tmp_path, {'a.py': '''
        def show(payload) -> Widget:
            from widget_ import Widget
            return Widget(payload)
    '''})
    found = code_python(tmp_path)
    assert len(found) == 1
    assert found[0].startswith('a.py:1  ') and "'Widget'" in found[0]


def test_quoted_annotation_is_not_found(tmp_path):
    """A quoted annotation defers the name, so it loads on every promised Python."""
    _repo(tmp_path, {'a.py': "def show(payload) -> 'Widget':\n    return None\n"})
    assert code_python(tmp_path) == []


def test_future_annotations_are_not_found(tmp_path):
    """`from __future__ import annotations` defers every annotation in the module."""
    _repo(tmp_path, {'a.py': '''
        from __future__ import annotations
        def show(payload) -> Widget:
            return None
    '''})
    assert code_python(tmp_path) == []


def test_name_imported_at_top_is_not_found(tmp_path):
    """A module-level import binds the name before any def in the module runs."""
    _repo(tmp_path, {'a.py': '''
        from widget_ import Widget
        def show(payload) -> Widget:
            return Widget(payload)
    '''})
    assert code_python(tmp_path) == []


def test_name_bound_in_try_except_import_is_not_found(tmp_path):
    """A `try` import with an `except` fallback binds the name at module level."""
    _repo(tmp_path, {'a.py': '''
        try:
            from widget_ import Widget
        except ImportError:
            Widget = object
        def show(payload) -> Widget:
            return Widget(payload)
    '''})
    assert code_python(tmp_path) == []


def test_name_bound_only_under_type_checking_is_found(tmp_path):
    """`if TYPE_CHECKING:` never runs at import, so its import does not bind the name."""
    _repo(tmp_path, {'a.py': '''
        from typing import TYPE_CHECKING
        if TYPE_CHECKING:
            from widget_ import Widget
        def show(payload) -> Widget:
            return None
    '''})
    found = code_python(tmp_path)
    assert len(found) == 1 and "'Widget'" in found[0]


def test_argument_vararg_and_kwargs_annotations_are_found(tmp_path):
    """Positional, `*args` and `**kwargs` annotations are evaluated at the def too."""
    _repo(tmp_path, {'a.py': '''
        def f(x: Missing, *args: AlsoMissing, **kw: KwMissing) -> None:
            pass
    '''})
    found = code_python(tmp_path)
    assert len(found) == 3
    assert "'Missing'" in found[0] and "'AlsoMissing'" in found[1]
    assert "'KwMissing'" in found[2]


def test_module_and_class_variable_annotations_are_found(tmp_path):
    """A class or module variable annotation is evaluated when the body runs."""
    _repo(tmp_path, {'a.py': '''
        thing: Missing = None
        class Holder:
            other: AlsoMissing = None
    '''})
    found = code_python(tmp_path)
    assert len(found) == 2
    assert "'Missing'" in found[0] and "'AlsoMissing'" in found[1]


def test_class_body_name_is_not_found(tmp_path):
    """A method annotation may use a name bound in the class body itself."""
    _repo(tmp_path, {'a.py': '''
        class Holder:
            Missing = object
            def make(self) -> Missing:
                return Missing
    '''})
    assert code_python(tmp_path) == []


def test_nested_function_sees_enclosing_function_names(tmp_path):
    """A nested function's annotation runs inside the enclosing function, so its
    parameters and bindings are in scope there."""
    _repo(tmp_path, {'a.py': '''
        def outer(Missing):
            def inner(x: Missing) -> None:
                pass
            return inner
    '''})
    assert code_python(tmp_path) == []


def test_function_inside_a_method_does_not_see_class_names(tmp_path):
    """A class body binds names for its own methods only, not for a function inside a method."""
    _repo(tmp_path, {'a.py': '''
        class Box:
            Item = int
            def put(self, one: Item):
                def inner(two: Item):
                    return two
                return inner(one)
    '''})
    found = code_python(tmp_path)
    assert len(found) == 1
    assert found[0].startswith('a.py:4  ') and "'Item'" in found[0]


def test_nested_function_unbound_name_is_found(tmp_path):
    """A nested function does not gain a name nobody bound around it."""
    _repo(tmp_path, {'a.py': '''
        def outer():
            def inner(x: Missing) -> None:
                pass
            return inner
    '''})
    found = code_python(tmp_path)
    assert len(found) == 1 and "'Missing'" in found[0]


def test_local_variable_annotation_is_not_found(tmp_path):
    """A local annotation is not evaluated, so an unbound name there is harmless."""
    _repo(tmp_path, {'a.py': '''
        def f():
            thing: Missing = None
            return thing
    '''})
    assert code_python(tmp_path) == []


def test_fstring_with_its_own_quote_inside_braces_is_found(tmp_path):
    """Before 3.12 the expression inside `{}` cannot reuse the f-string's quote."""
    _repo(tmp_path, {'a.py': 'x = f"{"nested"}"\n'})
    found = code_python(tmp_path)
    assert len(found) == 1 and found[0].startswith('a.py:1  ') and 'own quote' in found[0]


def test_fstring_with_a_backslash_inside_braces_is_found(tmp_path):
    """Before 3.12 the expression inside `{}` cannot contain a backslash."""
    _repo(tmp_path, {'a.py': "x = f'{\"a\\\\nb\"}'\n"})
    found = code_python(tmp_path)
    assert len(found) == 1 and 'backslash' in found[0]


def test_fstring_with_a_line_break_inside_braces_is_found(tmp_path):
    """A single-quoted f-string cannot span lines, before or after 3.12."""
    _repo(tmp_path, {'a.py': "x = f'{\nname}'\n"})
    found = code_python(tmp_path)
    assert len(found) == 1 and 'line break' in found[0]


def test_fstring_with_the_other_quote_is_not_found(tmp_path):
    """The other quote inside `{}` was always allowed, so it is not a finding."""
    _repo(tmp_path, {'a.py': 'x = f"{\'nested\'}"\n'})
    assert code_python(tmp_path) == []


def test_nested_fstring_with_the_other_quote_is_not_found(tmp_path):
    """A nested f-string with the other quote does not reuse the outer quote."""
    _repo(tmp_path, {'a.py': 'x = f"outer {f\'inner {name}\'} end"\n'})
    assert code_python(tmp_path) == []


def test_triple_quoted_fstring_with_a_line_break_is_not_found(tmp_path):
    """Triple quotes allow line breaks, so the scan stays silent for them."""
    _repo(tmp_path, {'a.py': "x = f'''line\n{bad}\nmore'''\n"})
    assert code_python(tmp_path) == []


def test_backslash_in_the_literal_part_is_not_found(tmp_path):
    """A backslash in the literal part of an f-string was never a problem."""
    _repo(tmp_path, {'a.py': "x = f'\\n {name}'\n"})
    assert code_python(tmp_path) == []


def test_oldest_python_314_skips_annotations(tmp_path):
    """Python 3.14 evaluates annotations lazily, so unbound names are fine there."""
    _repo(tmp_path, {'a.py': 'def f(x: Missing) -> None:\n    pass\n'},
          requires='>=3.14')
    assert code_python(tmp_path) == []


def test_oldest_python_312_skips_fstring_rules(tmp_path):
    """PEP 701 (3.12) allows nested quotes and backslashes inside `{}`."""
    _repo(tmp_path, {'a.py': 'x = f"{"nested"}"\n'}, requires='>=3.12')
    assert code_python(tmp_path) == []


def test_missing_requires_python_is_one_finding(tmp_path):
    """No `requires-python` means no promise, and the lint says so instead of passing."""
    _repo(tmp_path, {'a.py': 'x = 1\n'}, requires=None)
    found = code_python(tmp_path)
    assert len(found) == 1 and 'requires-python' in found[0]


def test_requires_python_without_a_lower_bound_is_a_finding(tmp_path):
    """A promise with only an upper bound does not name an oldest Python."""
    _repo(tmp_path, {'a.py': 'x = 1\n'}, requires='<4')
    found = code_python(tmp_path)
    assert len(found) == 1 and 'lower bound' in found[0]


def test_syntax_error_is_reported(tmp_path):
    """A file that does not parse on this Python is reported, not skipped."""
    _repo(tmp_path, {'a.py': 'def broken(:\n    pass\n'})
    found = code_python(tmp_path)
    assert len(found) == 1 and found[0].startswith('a.py:1  ')


def test_only_tracked_files_are_scanned(tmp_path):
    """`git ls-files` decides: an untracked file with the same bug is not counted."""
    _repo(tmp_path, {'tracked.py': 'def f(x: Missing) -> None:\n    pass\n',
                     'untracked.py': 'def g(x: AlsoMissing) -> None:\n    pass\n'})
    subprocess.run(['git', '-C', str(tmp_path), 'init', '-q'], check=True)
    subprocess.run(['git', '-C', str(tmp_path), 'add', 'tracked.py', 'pyproject.toml'],
                   check=True)
    found = code_python(tmp_path)
    assert len(found) == 1 and found[0].startswith('tracked.py:1  ')


def test_without_fstring_tokens_the_parse_error_is_the_finding(tmp_path, monkeypatch):
    """On a Python without `FSTRING_START` tokens, `ast.parse` itself is the scan."""
    monkeypatch.delattr(tokenize, 'FSTRING_START', raising=False)
    _repo(tmp_path, {'a.py': 'x = f"{unclosed\n'})
    found = code_python(tmp_path)
    assert len(found) == 1 and 'syntax error' in found[0]


def test_main_returns_one_on_findings_and_zero_when_clean(tmp_path, capsys):
    """The CLI exits 1 when there are findings and 0 when there are none."""
    _repo(tmp_path, {'a.py': 'def f(x: Missing) -> None:\n    pass\n'})
    assert code_python_main([str(tmp_path)]) == 1
    assert 'oldest-python findings: 1' in capsys.readouterr().out
    _repo(tmp_path, {'a.py': 'x = 1\n'})
    assert code_python_main([str(tmp_path)]) == 0


# ── implementation details ──


def _repo(root, files, requires='>=3.10'):
    """A repository root with a `pyproject.toml` and the given `.py` files."""
    if requires is None:
        (root / 'pyproject.toml').write_text('[project]\nname = "one"\n',
                                             encoding='utf-8')
    else:
        (root / 'pyproject.toml').write_text(
            f'[project]\nname = "one"\nrequires-python = "{requires}"\n', encoding='utf-8')
    for name, code in files.items():
        _write(root, name, code)
    return root


def _write(root, name, code):
    """Write one sample file, dedented so tests can be indented in the test file."""
    path = root / name
    path.write_text(textwrap.dedent(code).lstrip(), encoding='utf-8')
    return path
