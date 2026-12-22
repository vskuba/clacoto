"""Tests for pattern_skill: one breaking and one passing skill for each rule."""
from pathlib import Path

from clacoto.pattern_.pattern_lint_test import _write_sample
from clacoto.pattern_.pattern_skill import (pattern_skill_command, pattern_skill_fields,
                                            pattern_skill_link, pattern_skill_match,
                                            pattern_skill_name, pattern_skill_unique)


def test_skill_name_wrong(tmp_path):
    """The front matter name must equal the folder name."""
    skill = _skill(tmp_path, folder='sample', fields={'name': 'other', 'description': 'A skill.'})
    found = pattern_skill_name(skill)
    assert len(found) == 1
    assert 'sample' in found[0]['expected']
    assert 'other' in found[0]['found']


def test_skill_name_right(tmp_path):
    """A lowercase kebab-case name that equals the folder passes."""
    skill = _skill(tmp_path, folder='sample-skill',
                   fields={'name': 'sample-skill', 'description': 'A skill.'})
    assert pattern_skill_name(skill) == []


def test_skill_fields_wrong(tmp_path):
    """A missing description and a description over the cap both stop."""
    missing = _skill(tmp_path, fields={'name': 'sample'})
    found = pattern_skill_fields(missing)
    assert len(found) == 1
    assert 'description' in found[0]['found']
    long = _skill(tmp_path, fields={'name': 'sample', 'description': 'x' * 1537})
    found = pattern_skill_fields(long)
    assert len(found) == 1
    assert '1537' in found[0]['found']


def test_skill_fields_right(tmp_path):
    """A name, a description and a when_to_use within the cap pass."""
    skill = _skill(tmp_path, fields={
        'name': 'sample', 'description': 'A skill.', 'when_to_use': 'Use it for samples.'})
    assert pattern_skill_fields(skill) == []


def test_skill_command_wrong(tmp_path):
    """A code block command that names a missing module stops."""
    skill = _skill(tmp_path, body='```bash\npython -m missing.module\n```')
    found = pattern_skill_command(skill)
    assert len(found) == 1
    assert 'missing.module' in found[0]['found']


def test_skill_command_inside_a_sentence(tmp_path):
    """An inline code span is a command too; the same words outside code are prose."""
    skill = _skill(tmp_path, body='Run `cct missing_.missing_tool`, not cct other_.other_tool.')
    found = pattern_skill_command(skill)
    assert [one['found'] for one in found] == ['no module missing_.missing_tool']


def test_skill_command_of_another_program(tmp_path):
    """One plain word after `python -m` or `cct` is a program or a verb, not a layer module."""
    skill = _skill(tmp_path, body='Run `python -m pytest` and `cct find "x"`.')
    assert pattern_skill_command(skill) == []


def test_skill_command_right(tmp_path):
    """A code block command that names a module in the base passes."""
    skill = _skill(tmp_path, body='```bash\npython -m tool_.tool_find "sample"\n```')
    assert pattern_skill_command(skill) == []


def test_skill_link_wrong(tmp_path):
    """A relative link to a missing file stops."""
    skill = _skill(tmp_path, body='See [the guide](../../docs/guide/missing.md).')
    found = pattern_skill_link(skill)
    assert len(found) == 1
    assert 'missing.md' in found[0]['found']


def test_skill_link_right(tmp_path):
    """A relative link to an existing file passes."""
    _write_sample(tmp_path, 'docs/guide/exists.md', '# Guide — exists\n')
    skill = _skill(tmp_path, body='See [the guide](../../docs/guide/exists.md).')
    assert pattern_skill_link(skill) == []


def test_skill_unique_wrong(tmp_path):
    """Two skills with one name in a plugin stop."""
    _skill(tmp_path, folder='sample', fields={'name': 'sample', 'description': 'One.'})
    other = _skill(tmp_path, folder='other', fields={'name': 'sample', 'description': 'Two.'})
    found = pattern_skill_unique(other)
    assert len(found) == 1
    assert 'sample' in found[0]['expected']


def test_skill_unique_right(tmp_path):
    """One skill with the name passes."""
    skill = _skill(tmp_path, folder='sample', fields={'name': 'sample', 'description': 'One.'})
    assert pattern_skill_unique(skill) == []


def test_pattern_skill_match(tmp_path):
    """Only skills/<name>/SKILL.md matches the skill kind."""
    skill = _skill(tmp_path)
    assert pattern_skill_match(skill) is True
    assert pattern_skill_match(_write_sample(tmp_path, 'other/SKILL.md', '')) is False


def _skill(root, folder='sample', fields=None, body=''):
    values = {'name': folder, 'description': 'A sample skill.'}
    if fields is not None:
        values = fields
    lines = ['---']
    for key, value in values.items():
        if value is not None:
            lines.append(f'{key}: {value}')
    lines.append('---')
    lines.append('')
    lines.append(body)
    return _write_sample(root, f'skills/{folder}/SKILL.md', '\n'.join(lines))
