"""Tests for pattern_pattern: one breaking and one passing case for each rule."""
from pathlib import Path

from clacoto.pattern_.pattern_lint_test import _write_sample
from clacoto.pattern_.pattern_pattern import (pattern_pattern_match, pattern_pattern_owner,
                                              pattern_pattern_pair,
                                              pattern_pattern_rule_test,
                                              pattern_pattern_rule_why,
                                              pattern_pattern_rules_match,
                                              pattern_pattern_sample,
                                              pattern_pattern_sections,
                                              pattern_pattern_single)

HEADINGS = """# Sample pattern — a sample kind

> Main point.

Search: sample pattern, check sample kind, sample shape

## 1. What it is for

A sample.

## 2. What counts as one

A file.

## 3. Where it lives

Here.

## 4. The shape

A sample.

## 5. The rules

A table.

## 6. Exceptions

None.

## 7. Moving old ones

Move it.
"""

TABLE = """| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `sample_one` | stop | lint | a thing | a reason |
"""

CARD = """PATTERN = {
    'entity': 'sample',
    'page': 'pattern_sample',
    'match': lambda path: False,
    'rules': {
        'sample_one': {'level': 'stop', 'checked': 'lint'},
    },
}
"""


def test_pattern_pair_wrong(tmp_path):
    """A page without its check stops."""
    page = _page(tmp_path)
    found = pattern_pattern_pair(page)
    assert len(found) == 1
    assert 'pattern_sample.py' in found[0]['expected']


def test_pattern_pair_right(tmp_path):
    """A page and its check together pass."""
    page = _page(tmp_path)
    _module(tmp_path)
    assert pattern_pattern_pair(page) == []


def test_pattern_sections_wrong(tmp_path):
    """A missing heading stops."""
    page = _page(tmp_path, HEADINGS.replace('## 7. Moving old ones\n', ''))
    found = pattern_pattern_sections(page)
    assert len(found) == 1
    assert '7. Moving old ones' in found[0]['expected']


def test_pattern_sections_right(tmp_path):
    """The seven headings in order pass."""
    page = _page(tmp_path)
    assert pattern_pattern_sections(page) == []


def test_pattern_rules_match_wrong(tmp_path):
    """A table level that differs from the card stops."""
    page = _page(tmp_path, HEADINGS + TABLE.replace('| stop |', '| look |'))
    _module(tmp_path)
    found = pattern_pattern_rules_match(page)
    assert len(found) == 1
    assert 'level stop' in found[0]['expected']


def test_pattern_rules_match_right(tmp_path):
    """A table that matches the card passes."""
    page = _page(tmp_path, HEADINGS + TABLE)
    _module(tmp_path)
    assert pattern_pattern_rules_match(page) == []


def test_pattern_rule_why_wrong(tmp_path):
    """An empty Why cell stops."""
    page = _page(tmp_path, HEADINGS + TABLE.replace('| a reason |', '|  |'))
    found = pattern_pattern_rule_why(page)
    assert len(found) == 1
    assert 'sample_one' in found[0]['expected']


def test_pattern_rule_why_right(tmp_path):
    """A non-empty Why cell passes."""
    page = _page(tmp_path, HEADINGS + TABLE)
    assert pattern_pattern_rule_why(page) == []


def test_pattern_rule_test_wrong(tmp_path):
    """A rule with only a wrong test stops."""
    module = _module(tmp_path)
    _write_sample(tmp_path, 'src/clacoto/pattern_/pattern_sample_test.py',
           'def test_sample_one_wrong():\n    pass\n')
    found = pattern_pattern_rule_test(module)
    assert len(found) == 1
    assert 'test_sample_one_right' in found[0]['expected']


def test_pattern_rule_test_right(tmp_path):
    """A rule with a wrong and a right test passes."""
    module = _module(tmp_path)
    _write_sample(tmp_path, 'src/clacoto/pattern_/pattern_sample_test.py',
           'def test_sample_one_wrong():\n    pass\n\n'
           'def test_sample_one_right():\n    pass\n')
    assert pattern_pattern_rule_test(module) == []


def test_pattern_sample_wrong(tmp_path):
    """A sample that fails its own kind stops."""
    page = _write_sample(tmp_path, 'docs/rule/pattern_sample.md',
                  '## 4. The shape\n\n```markdown\n'
                  '<!-- file: skills/sample/SKILL.md -->\n'
                  '---\nname: other\ndescription: A sample.\n---\n```\n')
    _module(tmp_path)
    found = pattern_pattern_sample(page)
    assert len(found) == 1
    assert 'skill_name' in found[0]['found']


def test_pattern_sample_right(tmp_path):
    """A sample that passes its own kind passes."""
    page = _write_sample(tmp_path, 'docs/rule/pattern_sample.md',
                  '## 4. The shape\n\n```markdown\n'
                  '<!-- file: skills/sample/SKILL.md -->\n'
                  '---\nname: sample\ndescription: A sample.\n---\n```\n')
    _module(tmp_path)
    assert pattern_pattern_sample(page) == []


def test_pattern_owner_wrong(tmp_path):
    """A rule name with no source in the repository stops."""
    page = _page(tmp_path, HEADINGS + TABLE)
    found = pattern_pattern_owner(page)
    assert len(found) == 1
    assert 'sample_one' in found[0]['found']


def test_pattern_owner_right(tmp_path):
    """A rule name that appears in the repository source passes."""
    page = _page(tmp_path, HEADINGS + TABLE)
    _module(tmp_path)
    assert pattern_pattern_owner(page) == []


def test_pattern_single_wrong(tmp_path):
    """Two modules that announce one entity stop."""
    first = _module(tmp_path, 'one')
    _module(tmp_path, 'two')
    found = pattern_pattern_single(first)
    assert len(found) == 1
    assert 'sample' in found[0]['expected']


def test_pattern_single_right(tmp_path):
    """One module per entity passes."""
    first = _module(tmp_path, 'one')
    _module(tmp_path, 'two', CARD.replace("'entity': 'sample'", "'entity': 'other'"))
    assert pattern_pattern_single(first) == []


def test_pattern_pattern_match(tmp_path):
    """Only a pattern page or a pattern module matches the pattern kind."""
    page = _page(tmp_path)
    module = _module(tmp_path)
    assert pattern_pattern_match(page) is True
    assert pattern_pattern_match(module) is True
    assert pattern_pattern_match(_write_sample(tmp_path, 'docs/rule/pattern_lint.md', '')) is False
    assert pattern_pattern_match(
        _write_sample(tmp_path, 'src/clacoto/pattern_/pattern_lint.py', '')) is False


def _page(root, body=HEADINGS):
    return _write_sample(root, 'docs/rule/pattern_sample.md', body)


def _module(root, entity='sample', text=CARD):
    return _write_sample(root, f'src/clacoto/pattern_/pattern_{entity}.py', text)
