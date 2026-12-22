"""Tests for `docs_paths`: the two docs folders and their page lookup."""
from pathlib import Path

import clacoto.docs_.docs_paths as dp


def test_indexes_are_the_two_folder_readmes():
    """Each docs folder has one index, returned repo-relative in order."""
    assert dp.docs_paths_indexes() == ('docs/readme.md', 'clacoto-tools/docs/readme.md')


def test_page_lookup_prefers_the_existing_folder_and_can_be_restricted(tmp_path):
    """A page is found in either folder; a folder argument keeps the lookup there."""
    core = tmp_path / 'docs' / 'core_page.md'
    core.parent.mkdir(parents=True)
    core.write_text('# Core\n', encoding='utf-8')
    tools = tmp_path / 'clacoto-tools' / 'docs' / 'tool_page.md'
    tools.parent.mkdir(parents=True)
    tools.write_text('# Tool\n', encoding='utf-8')
    assert dp.docs_paths_page(tmp_path, 'core_page.md') == core
    assert dp.docs_paths_page(tmp_path, 'tool_page.md') == tools
    assert dp.docs_paths_page(tmp_path, 'tool_page.md', 'docs') is None
    assert dp.docs_paths_page(tmp_path, 'missing.md') is None


def test_page_home_matches_a_unique_module_stem_and_normalizes_the_namespace_suffix(tmp_path):
    """A page whose stem names a module belongs to that module's package folder."""
    core = tmp_path / 'src' / 'clacoto' / 'code_'
    core.mkdir(parents=True)
    (core / 'code_rule.py').write_text('"""Rule."""\n', encoding='utf-8')
    tools = tmp_path / 'clacoto-tools' / 'clacoto_tools' / 'round_'
    tools.mkdir(parents=True)
    (tools / 'round_.py').write_text('"""Round."""\n', encoding='utf-8')
    assert dp.docs_paths_page_home(tmp_path, 'code_rule') == 'docs'
    assert dp.docs_paths_page_home(tmp_path, 'round') == 'clacoto-tools/docs'
    assert dp.docs_paths_page_home(tmp_path, 'readme') == ''
    assert dp.docs_paths_page_home(tmp_path, 'no_such_module') == ''


def test_page_home_ignores_tests_and_returns_nothing_when_both_folders_match(tmp_path):
    """A test-only stem is not an owner; a name in both packages is ambiguous."""
    core = tmp_path / 'src' / 'clacoto' / 'code_'
    core.mkdir(parents=True)
    (core / 'shared_thing_test.py').write_text('"""Test."""\n', encoding='utf-8')
    tools = tmp_path / 'clacoto-tools' / 'clacoto_tools' / 'code_'
    tools.mkdir(parents=True)
    (tools / 'shared_thing.py').write_text('"""Tool."""\n', encoding='utf-8')
    assert dp.docs_paths_page_home(tmp_path, 'shared_thing') == 'clacoto-tools/docs'
    (core / 'shared_thing.py').write_text('"""Core."""\n', encoding='utf-8')
    assert dp.docs_paths_page_home(tmp_path, 'shared_thing') == ''


def test_page_home_reads_ownership_from_both_indexes(tmp_path):
    """An index page belongs to the folder whose index names it, even without a module stem."""
    core = tmp_path / 'docs'
    tools = tmp_path / 'clacoto-tools' / 'docs'
    core.mkdir()
    tools.mkdir(parents=True)
    (core / 'readme.md').write_text('| File | Contents |\n|---|---|\n| `core_rule.md` | Rule |\n', encoding='utf-8')
    (tools / 'readme.md').write_text(
        '| package | purpose | docs |\n|---|---|---|\n'
        '| [`browser`](../clacoto_tools/browser/) | browser | [`tool/browser_control.md`](browser_control.md) |\n',
        encoding='utf-8')
    assert dp.docs_paths_page_home(tmp_path, 'browser_control') == 'clacoto-tools/docs'
    assert dp.docs_paths_page_home(tmp_path, 'core_rule') == 'docs'
    assert dp.docs_paths_page_home(tmp_path, 'unlisted') == ''
