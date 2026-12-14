"""Tests for `json_from_string`: extracting a JSON object from a dirty LLM response — offline, no network.

No live model needed: the input is plain text, only the parsing branches are checked —
the cut before the first `{`, the brace balance for the tail, failure types and the
`raise_on_error` flag. The logger is replaced with a string collector: the tests write
neither to a file nor to stdout.
"""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import json_` trips over the
# sibling `json_.py`; we rearrange the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

import pytest

import clacoto.json_.json_ as mod
from clacoto.json_.json_ import json_from_string


@pytest.fixture(autouse=True)
def logged(monkeypatch):
    """Quiet `logger_info`: collects strings instead of the log; autouse — noise does not leak."""
    lines = []
    monkeypatch.setattr(mod, 'logger_info', lambda msg='', **_: lines.append(str(msg)))
    return lines


# ————— already-parsed input and junk instead of a string —————

def test_dict_passes_through_untouched():
    """A dict on input — the same dict on output, without a string scan."""
    source = {'plan': ['шаг'], 'вложен': {'a': 1}}
    assert json_from_string(source) is source


def test_non_string_types_give_empty_dict(logged):
    """None, number, list, True — neither a string nor a dict: a quiet `{}` without an exception."""
    for junk in (None, 42, [1, 2], 3.5, True):
        assert json_from_string(junk) == {}, junk
    assert logged == []   # the log is not needed on this input


def test_non_string_raises_when_asked():
    """`raise_on_error` on a foreign type — ValueError with the type name in the text."""
    with pytest.raises(ValueError, match='NoneType'):
        json_from_string(None, raise_on_error=True)
    with pytest.raises(ValueError, match='list'):
        json_from_string([1], raise_on_error=True)


# ————— dirty text: chatter, wrappers, tails —————

def test_plain_object_parses():
    """A clean object — parsed without loss, nesting intact."""
    assert json_from_string('{"a": 1, "б": {"в": [1, 2]}}') == {'a': 1, 'б': {'в': [1, 2]}}


def test_chatter_before_object_is_cut():
    """"Done, blah-blah. {…}" — the prefix is cut before the first `{`."""
    assert json_from_string('Готово, бла-бла. {"план": "сделал"}') == {'план': 'сделал'}


def test_markdown_fence_is_cut():
    """The ```json wrapper — the same cut: fence on the left, tail via the Extra data branch on the right."""
    assert json_from_string('  \n```json\n{"a": 1}\n```  \n') == {'a': 1}


def test_text_after_object_is_cut_by_brace_balance():
    """A tail after the closing brace — the Extra data branch, the object is taken by brace balance."""
    assert json_from_string('{"a": 1}\n\nПроверь: всё в порядке') == {'a': 1}


def test_braces_inside_string_values_do_not_fool_balance():
    """`}` and `{` inside strings, including escaped ones, are not object boundaries."""
    assert json_from_string('{"a": "тут } и { внутри", "b": {"c": 1}} хвост { мусор') == \
        {'a': 'тут } и { внутри', 'b': {'c': 1}}
    assert json_from_string('{"q": "a\\"}b"} хвост') == {'q': 'a"}b'}


def test_two_objects_takes_the_first():
    """Two objects in a row — the first is taken, the second is part of the junk tail."""
    assert json_from_string('{"a": 1} {"b": 2}') == {'a': 1}


def test_recovered_object_does_not_raise_although_asked():
    """The tail was cut successfully — the object is returned, `raise_on_error` stays silent."""
    assert json_from_string('{"a": 1} хвост', raise_on_error=True) == {'a': 1}


def test_control_chars_in_strings_allowed_by_nonstrict():
    """`strict=False`: line breaks inside values are not a parse error."""
    assert json_from_string('{"a": "строка\nв две\nчерты"}') == {'a': 'строка\nв две\nчерты'}


# ————— failures —————

def test_top_level_array_and_primitive_are_errors(logged):
    """A top-level array and primitive — `{}` and a warning line in the log."""
    assert json_from_string('[1, 2]') == {}
    assert json_from_string('42') == {}
    assert len(logged) == 2 and all('Expected a JSON object' in line for line in logged)


def test_non_dict_types_up_top_raise_when_asked():
    """The same array and primitive with the flag — TypeError, not a quiet `{}`."""
    with pytest.raises(TypeError):
        json_from_string('[1, 2]', raise_on_error=True)
    with pytest.raises(TypeError):
        json_from_string('"строкой"', raise_on_error=True)


def test_junk_without_braces_gives_empty_dict():
    """Text without a single `{` — a silent `{}` unless the flag is raised."""
    assert json_from_string('совсем не json') == {}


def test_unterminated_object_raises_only_when_asked():
    """An object without a closing brace — a quiet `{}`, JSONDecodeError by the flag."""
    assert json_from_string('{"a": 1') == {}
    with pytest.raises(ValueError):   # JSONDecodeError subclasses ValueError
        json_from_string('{"a": 1', raise_on_error=True)


def test_first_brace_inside_chatter_is_known_limitation():
    """The cut before the FIRST `{` — a known method boundary: `{` in chatter breaks the parse."""
    assert json_from_string('текст {вот так {"a": 1}') == {}


def test_empty_strings_give_empty_dict_even_when_asked():
    """Empty and whitespace-only strings — `{}` without exceptions: nothing to parse, not an error."""
    assert json_from_string('') == {}
    assert json_from_string('   \n ', raise_on_error=True) == {}


def test_parse_failure_is_logged_once(logged):
    """One parse failure — one line in the log, not two copies of the stack."""
    assert json_from_string('мусор без скобок') == {}
    assert len(logged) == 1
