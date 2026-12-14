"""Tests for `json_out`: human-readable JSON out — Cyrillic as letters, dates via `str()`.

Pure serialization without external systems: it checks the three promises of the module —
`ensure_ascii=False`, indentation (including `0` and `None`, collapsed to one line)
and non-serializable values going through `str()` rather than a refusal.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import json_` trips over the
# sibling `json_.py`; we rearrange the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

from clacoto.json_.json_ import json_from_string
from clacoto.json_.json_out import json_out


def test_cyrillic_survives_as_letters():
    r"""Cyrillic — as letters, `\uXXXX` never appears in the output."""
    out = json_out({'ключ': 'значение'})
    assert '"ключ": "значение"' in out
    assert '\\u' not in out


def test_default_indent_is_one_space_per_level():
    """Default indent — 1 space per nesting level."""
    assert json_out({'a': {'b': 1}}) == '{\n "a": {\n  "b": 1\n }\n}'


def test_indent_two_grows_tree():
    """`indent=2` — the tree is twice as wide, the nesting reads by eye."""
    assert json_out({'a': {'b': 1}}, indent=2) == '{\n  "a": {\n    "b": 1\n  }\n}'


def test_zero_and_none_indent_collapse_to_one_line():
    """`0` and `None` — one line: `indent or None` collapses the indent into a compact output."""
    for indent in (0, None):
        out = json_out({'a': 1, 'b': [1, 2]}, indent=indent)
        assert out == '{"a": 1, "b": [1, 2]}', indent
        assert '\n' not in out


def test_path_datetime_and_custom_object_go_via_str():
    """Path, datetime and a custom object — via `default=str`, not a serializer refusal."""
    obj = {'путь': Path('/tmp/файл.txt'),
           'момент': datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
           'вещь': _Thing()}
    assert json.loads(json_out(obj, indent=0)) == {
        'путь': str(Path('/tmp/файл.txt')),
        'момент': str(datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)),
        'вещь': 'вещь!',
    }


def test_plain_string_and_scalars_quote_themselves():
    """A string, numbers, bool and null — valid top-level JSON."""
    assert json_out('привет') == '"привет"'
    assert json_out([None, True, 1.5], indent=0) == '[null, true, 1.5]'


def test_empty_containers_render_empty():
    """Empty dict and list — `{}` and `[]`, without junk inside."""
    assert json_out({}, indent=0) == '{}'
    assert json_out([], indent=0) == '[]'


def test_round_trip_back_through_json_from_string():
    """The reverse half: an object handed out is read back by `json_from_string` whole."""
    obj = {'ключ': [1, 2, {'внутри': 'текст'}], 'флаг': False}
    assert json_from_string(json_out(obj)) == obj


class _Thing:
    """An object unrelated to JSON — it must go out via its own `str()`."""

    def __str__(self):
        return 'вещь!'
