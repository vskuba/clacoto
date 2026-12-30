"""Tests for docs_tie: Documentation lines, page links and fingerprint sync checks."""
import ast
import json
import subprocess
from pathlib import Path

from clacoto.docs_.docs_tie import (docs_tie_findings, docs_tie_page_hash,
                                    docs_tie_sync, docs_tie_tree_sync, docs_tie_tools,
                                    _docs_tie_fingerprint)


def test_tools_walk_finds_python_skips_tests_and_js_sources(tmp_path):
    """The tool list is the catalog walk minus tests/glue, plus hand-written JS/CSS."""
    root, _tool, _page_path = _write_repo(tmp_path)
    (root / 'tests').mkdir()
    (root / 'tests' / 'test_pdf_extract.py').write_text('"""Tests."""\n', encoding='utf-8')
    (root / 'src' / 'clacoto' / 'pdf_' / '__init__.py').write_text('', encoding='utf-8')
    web = root / 'web' / 'src'
    web.mkdir(parents=True)
    (web / 'panel.js').write_text('/* Panel — the widget.\n\nSearch: panel widget.\nDocumentation: panel\n*/\n', encoding='utf-8')

    tools = docs_tie_tools(root)
    names = {one['name'] for one in tools}

    assert 'pdf_extract' in names and 'panel' in names
    assert 'test_pdf_extract' not in names and '__init__' not in names
    assert next(one for one in tools if one['name'] == 'pdf_extract')['namespace'] == 'pdf_'


def test_test_named_tool_with_documentation_line_is_included(tmp_path):
    """A tool can be named like a test; the tie line tells it apart from a real test module."""
    root, _tool, _page_path = _write_repo(tmp_path)
    path = root / 'src' / 'clacoto' / 'pdf_' / 'project_test.py'
    path.write_text('"""A tool.\n\nSearch: run the suite.\nDocumentation: pdf_tooling\n"""\n',
                    encoding='utf-8')
    tests_dir = root / 'tests'
    tests_dir.mkdir()
    (tests_dir / 'project_test.py').write_text(
        '"""Tests.\n\nDocumentation: pdf_tooling\n"""\n', encoding='utf-8')

    names = {one['name'] for one in docs_tie_tools(root)}

    assert 'project_test' in names
    assert all('tests' not in one['rel'].split('/') for one in docs_tie_tools(root))


def test_floor_folder_is_not_a_namespace(tmp_path):
    """`scripts/` and `hooks/` are layout in any repository: the package under them names the pages."""
    root, _tool, _page_path = _write_repo(tmp_path)
    for rel in ('scripts/demo_/demo_run.py', 'hooks/claude_demo/hook/demo_hook.py', 'scripts/demo_flat.py'):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text('"""Tool."""\n', encoding='utf-8')

    found = {one['name']: one['namespace'] for one in docs_tie_tools(root)}

    assert (found['demo_run'], found['demo_hook'], found['demo_flat']) == ('demo_', 'claude_demo', '')


def test_missing_documentation_line_is_a_stop(tmp_path):
    """A tool module without the Documentation line in its docstring."""
    source = '''"""A tool: does the thing.

Search: no line tool.
"""

def no_line_run() -> int:
    """Run it.

    Search: no line run.
    """
    return 0
'''
    root, _tool, _page_path = _write_repo(tmp_path, name='no_line', page='no_line',
                                          source=source, page_text='no_line text')

    found = _kinds(root, 'documentation_line')

    assert len(found) == 1 and found[0]['level'] == 'stop'


def test_documentation_line_names_a_missing_page(tmp_path):
    """A line naming a page that does not exist stops the tie."""
    root, _tool, page_path = _write_repo(tmp_path, name='pdf_extract', page='absent')
    page_path.unlink()

    found = _kinds(root, 'documentation_page')

    assert len(found) == 1 and found[0]['level'] == 'stop'
    assert 'absent' in found[0]['what']


def test_documentation_line_with_folder_or_extension_is_not_a_page_name(tmp_path):
    """The value is a bare page name in tool/, not a path."""
    root, _tool, _page_path = _write_repo(
        tmp_path, name='pdf_extract', page='pdf_tooling',
        source=_tool_source('pdf_extract', 'rule/docs_pattern'))

    found = _kinds(root, 'documentation_page')

    assert len(found) == 1 and 'without folder or extension' in found[0]['what']


def test_page_no_tool_names_it_is_a_stop(tmp_path):
    """A page in tool/ that no tool names with Documentation:."""
    root, _tool, _other_page = _write_repo(tmp_path, name='pdf_extract', page='other')
    page_path = root / 'docs' / 'tool' / 'pdf_tooling.md'
    page_path.write_text(_page('pdf_tooling'), encoding='utf-8')

    found = _kinds(root, 'tool_page')

    assert len(found) == 1 and found[0]['level'] == 'stop'
    assert found[0]['file'].endswith('docs/tool/pdf_tooling.md')


def test_page_never_mentioning_a_tool_is_a_stop(tmp_path):
    """The line was filled in only to pass: the page never names the tool."""
    root, _tool, page_path = _write_repo(
        tmp_path, name='pdf_extract', page='pdf_tooling',
        page_text='# Pdf tooling — a page\n\n> Point.\n\n## 1. Purpose\n\nSome words without the tool name.\n')

    found = _kinds(root, 'page_mentions')

    assert len(found) == 1 and found[0]['level'] == 'stop'


def test_page_mentioning_its_only_tool_passes(tmp_path):
    """A page with one tool is mentioned when the text names it."""
    root, _tool, page_path = _write_repo(
        tmp_path, name='pdf_extract', page='pdf_tooling',
        page_text='# Pdf tooling — a page\n\n> Point.\n\n## 1. Purpose\n\npdf_extract reads files.\n')

    assert not _kinds(root, 'page_mentions')


def test_page_must_mention_every_tool_and_ignores_the_synced_block(tmp_path):
    """Every tool naming the page is required; the synced block never counts as a mention."""
    root, _tool, page_path = _write_repo(
        tmp_path, name='pdf_extract', page='pdf_tooling',
        page_text='# Pdf tooling — a page\n\n> Point.\n\n## 1. Purpose\n\npdf_extract reads files.\n')
    merge = root / 'src' / 'clacoto' / 'pdf_' / 'pdf_merge.py'
    merge.write_text(_tool_source('pdf_merge', 'pdf_tooling'), encoding='utf-8')

    found = _kinds(root, 'page_mentions')

    assert len(found) == 1 and found[0]['level'] == 'stop'
    assert 'pdf_merge' in found[0]['what'] and 'pdf_extract' not in found[0]['what']

    _sync(page_path)
    found = _kinds(root, 'page_mentions')

    assert len(found) == 1 and 'pdf_merge' in found[0]['what']
    assert 'pdf_extract' in page_path.read_text(encoding='utf-8')


def test_colliding_tool_stems_use_dotted_module_paths_in_fingerprint_rows(tmp_path):
    """Two tools with the same stem on one page keep distinct fingerprint rows."""
    root = tmp_path
    for package in ('a_', 'b_'):
        tool = root / 'src' / 'clacoto' / package / 'same.py'
        tool.parent.mkdir(parents=True, exist_ok=True)
        tool.write_text(_tool_source('same', 'shared'), encoding='utf-8')
    page_path = root / 'docs' / 'tool' / 'shared.md'
    page_path.parent.mkdir(parents=True)
    page_path.write_text(
        '# Shared — a tool page\n\n> Point.\n\nSearch: shared tool, run shared.\n\n'
        '## 1. Purpose\n\nsame does the thing.\n', encoding='utf-8')

    result = _sync(page_path)
    text = page_path.read_text(encoding='utf-8')

    assert result['ok'] is True
    assert 'clacoto.a_.same' in text and 'clacoto.b_.same' in text
    assert not _kinds(root, 'fingerprint')


def test_syntax_error_tool_is_a_stop_and_cannot_be_synced(tmp_path):
    """A Python tool that cannot be parsed is reported and gets no fingerprint block."""
    root, _tool, page_path = _write_repo(
        tmp_path, name='pdf_extract', page='pdf_tooling',
        source='"""A tool: does the thing.\n\nSearch: pdf extract tool.\n'
               'Documentation: pdf_tooling\n"""\n\ndef broken(:\n    return 0\n')

    found = _kinds(root)

    assert any(one['level'] == 'stop' and 'syntax' in one['what'] for one in found)
    result = _sync(page_path)
    assert result['ok'] is False
    assert 'docs_lint:synced' not in page_path.read_text(encoding='utf-8')


def test_unreadable_tool_fingerprint_is_not_a_valid_hash(tmp_path):
    """A tool whose file disappeared must not hash like an empty module."""
    root, _tool, _page_path = _write_repo(tmp_path)
    tool = next(one for one in docs_tie_tools(root) if one['name'] == 'pdf_extract')
    tool['path'].unlink()

    assert _docs_tie_fingerprint(tool) is None


def test_more_than_fifteen_tools_on_one_page_is_a_look(tmp_path):
    """A page with too many tools is split; the warning is not a stop."""
    root, _tool, _page_path = _write_repo(tmp_path, name='pdf_extract', page='pdf_tooling',
                                          page_text='# Pdf tooling — x\n\n> Point.\n\npdf_extract does.\n')
    for index in range(15):
        name = f'pdf_tool_{index:02d}'
        path = root / 'src' / 'clacoto' / 'pdf_' / f'{name}.py'
        path.write_text(_tool_source(name, 'pdf_tooling'), encoding='utf-8')

    found = _kinds(root, 'many_tools')

    assert len(found) == 1 and found[0]['level'] == 'look'


def test_missing_synced_block_is_a_stop(tmp_path):
    """A tool page without the fingerprint block asks for --sync."""
    root, _tool, _page_path = _write_repo(tmp_path, name='pdf_extract', page='pdf_tooling')

    found = _kinds(root, 'fingerprint')

    assert len(found) == 1 and 'no docs_lint:synced' in found[0]['what']


def test_fingerprint_finding_names_real_sync_command_and_unchanged_form(tmp_path):
    """A stale tool page names the copyable command with its page path and the unchanged form."""
    root, tool, page_path = _write_repo(
        tmp_path, name='pdf_extract', page='pdf_tooling',
        page_text='# Pdf tooling — x\n\n> Point.\n\npdf_extract does.\n')
    command = 'cct docs_.docs_lint --sync docs/tool/pdf_tooling.md'

    missing = _kinds(root, 'fingerprint')
    assert len(missing) == 1 and command in missing[0]['what']
    assert '--unchanged "<why>"' in missing[0]['hint']

    _sync(page_path)
    tool.write_text(tool.read_text(encoding='utf-8').replace('does the thing', 'does the thing well'),
                    encoding='utf-8')
    changed = _kinds(root, 'fingerprint')
    assert len(changed) == 1
    assert command in changed[0]['what']
    assert command + ' --unchanged "<why>"' in changed[0]['hint']

    _sync(page_path, unchanged='docstring wording only')
    page_path.write_text(page_path.read_text(encoding='utf-8').replace('Point.', 'Changed point.'),
                         encoding='utf-8')
    page_side = _kinds(root, 'fingerprint')
    assert len(page_side) == 1 and 'page side changed' in page_side[0]['what']
    assert command in page_side[0]['what']


def test_sync_writes_sorted_stable_block_and_new_pairs_unverified(tmp_path):
    """The block has a page row and sorted tool rows; a new pair starts unverified."""
    root, _tool, page_path = _write_repo(tmp_path, name='pdf_extract', page='pdf_tooling',
                                          page_text='# Pdf tooling — x\n\n> Point.\n\npdf_extract does.\n')
    before_body = docs_tie_page_hash(page_path.read_text(encoding='utf-8'))

    result = _sync(page_path)
    text = page_path.read_text(encoding='utf-8')
    again = _sync(page_path)

    assert result['ok'] and result['written']
    assert '<!-- docs_lint:synced — written by docs_lint, do not edit' in text
    assert f'page          {before_body}' in text
    assert 'pdf_extract   ' in text and 'unverified' in text
    assert docs_tie_page_hash(text) == before_body
    assert again['written'] is False and again['block'] == result['block']
    assert not _kinds(root, 'fingerprint')


def test_verified_clears_the_unverified_mark(tmp_path):
    """--verified records that a reader compared the pair."""
    root, _tool, page_path = _write_repo(tmp_path, name='pdf_extract', page='pdf_tooling',
                                          page_text='# Pdf tooling — x\n\n> Point.\n\npdf_extract does.\n')
    _sync(page_path)

    result = _sync(page_path, verified=True)

    assert result['ok'] and result['unverified'] == 0
    assert 'unverified' not in page_path.read_text(encoding='utf-8')
    assert not _kinds(root, 'fingerprint')


def test_page_change_without_tool_change_is_a_page_side_mismatch(tmp_path):
    """The block names the side that changed: page text differs from its recorded hash."""
    root, _tool, page_path = _write_repo(tmp_path, name='pdf_extract', page='pdf_tooling',
                                          page_text='# Pdf tooling — x\n\n> Point.\n\npdf_extract does.\n')
    _sync(page_path)
    text = page_path.read_text(encoding='utf-8').replace('Point.', 'Changed point.')
    page_path.write_text(text, encoding='utf-8')

    found = _kinds(root, 'fingerprint')

    assert len(found) == 1 and 'page side changed' in found[0]['what']


def test_tool_change_requires_unchanged_reason_and_is_journaled(tmp_path, monkeypatch):
    """A changed tool with unchanged page text cannot be synced silently; the reason is logged."""
    root, tool, page_path = _write_repo(tmp_path, name='pdf_extract', page='pdf_tooling',
                                         page_text='# Pdf tooling — x\n\n> Point.\n\npdf_extract does.\n')
    _sync(page_path)
    tool.write_text(_tool_source('pdf_extract', 'pdf_tooling',
                                 extra='\ndef pdf_extract_extra(value: str) -> str:\n'
                                       '    """Extra public helper.\n\n    Search: pdf extra helper.\n    """\n'
                                       '    return value\n'), encoding='utf-8')
    old_text = page_path.read_text(encoding='utf-8')

    refused = _sync(page_path)
    assert refused['ok'] is False and '--unchanged' in refused['error']
    assert page_path.read_text(encoding='utf-8') == old_text
    journal = tmp_path / 'journal.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    accepted = _sync(page_path, unchanged='the helper is internal to the same behaviour')

    assert accepted['ok'] is True and accepted['journaled'] is True
    lines = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()]
    assert lines[-1]['kind'] == 'docs.unchanged'
    assert lines[-1]['payload']['reason'] == 'the helper is internal to the same behaviour'
    assert 'pdf_extract' in lines[-1]['payload']['tools']


def test_tool_change_with_changed_page_needs_no_reason(tmp_path):
    """When the page text changed too, the comparison is visible in the page itself."""
    root, tool, page_path = _write_repo(tmp_path, name='pdf_extract', page='pdf_tooling',
                                         page_text='# Pdf tooling — x\n\n> Point.\n\npdf_extract does.\n')
    _sync(page_path)
    tool.write_text(tool.read_text(encoding='utf-8') + '\n# changed body only\n', encoding='utf-8')
    page_path.write_text(page_path.read_text(encoding='utf-8').replace('Point.', 'New point.'), encoding='utf-8')

    result = _sync(page_path)

    assert result['ok'] is True
    assert result['page_changed'] is True
    assert not _kinds(root, 'fingerprint')


def test_tool_change_detail_names_function_and_option(tmp_path):
    """A cheap diff from the last commit says what moved on the tool side."""
    root, tool, page_path = _write_repo(tmp_path, name='pdf_extract', page='pdf_tooling',
                                         page_text='# Pdf tooling — x\n\n> Point.\n\npdf_extract does.\n')
    _sync(page_path)
    for command in (['git', 'init', '-q'], ['git', 'add', '.'],
                    ['git', '-c', 'user.name=test', '-c', 'user.email=test@example.com',
                     'commit', '-qm', 'fixture']):
        subprocess.run(command, cwd=root, check=True)
    # The tool changed in the working tree after the block was committed: its function moved.
    source = tool.read_text(encoding='utf-8')
    source = source.replace('def pdf_extract_run(text: str) -> int:', 'def pdf_extract_run(text: str, twice: bool = False) -> int:')
    tool.write_text(source, encoding='utf-8')

    found = _kinds(root, 'fingerprint')

    assert len(found) == 1
    assert 'pdf_extract_run' in found[0]['what']


def test_javascript_tool_missing_line_is_a_look_not_a_stop(tmp_path):
    """JS/CSS has no stable signature: its documentation problems are best-effort looks."""
    root = tmp_path / 'docs' / 'tool'
    root.mkdir(parents=True)
    (root / 'panel.md').write_text(_page('panel'), encoding='utf-8')
    web = tmp_path / 'web'
    web.mkdir()
    (web / 'panel.js').write_text('const x = 1;\n', encoding='utf-8')

    found = _kinds(tmp_path, 'documentation_line')

    assert len(found) == 1 and found[0]['level'] == 'look'


def test_layout_prefixes_are_stripped_before_the_namespace(tmp_path):
    """Every layout floor is stripped from the front; a file standing directly there has none."""
    root = tmp_path
    files = {
        'src/demo_pkg/tmp_/tmp_guard.py': 'tmp_',
        'src/demo_pkg/hooks/hook_sub/hook_one.py': 'hook_sub',
        'src/demo_pkg/scripts/script_sub/script_one.py': 'script_sub',
        'hooks/hook_flat/hook_two.py': 'hook_flat',
        'scripts/script_flat/script_two.py': 'script_flat',
        '.clacoto/tools/tool_flat/tool_two.py': 'tool_flat',
        'plugins/demo/src/parts/panel.mjs': '',
        'plugins/demo/src/index.mjs': '',
        'src/demo_pkg/direct.py': '',
        'src/demo_pkg/demo_pkg/code_/code_one.py': 'code_',
        'src/demo_pkg/demo_pkg/demo_one.py': 'demo_pkg',
        'src/demo_pkg/static/direct_ui.py': '',
        'src/demo_pkg/static/parts/part_one.py': 'parts',
        'hooks/direct_hook.py': '',
        'scripts/direct_script.py': '',
        'etc/direct_check.py': '',
        '.clacoto/tools/direct_tool.py': '',
    }
    for rel in files:
        spot = root / rel
        spot.parent.mkdir(parents=True, exist_ok=True)
        if rel.endswith('.mjs'):
            spot.write_text('/* Panel.\n\nSearch: panel widget.\nDocumentation: panel\n*/\n', encoding='utf-8')
        else:
            spot.write_text('"""Tool."""\n', encoding='utf-8')
    found = {one['rel']: one['namespace'] for one in docs_tie_tools(root)}
    for rel, namespace in files.items():
        assert found[rel] == namespace, rel


def test_runnable_python_tool_without_search_and_documentation_gets_one_finding(tmp_path):
    """A tool with neither line reports both in one finding, not two."""
    root, _tool, _page_path = _write_repo(
        tmp_path, name='bare', page='bare',
        source='"""A runnable tool without lines."""\n\ndef bare_run() -> int:\n    return 0\n')

    found = _kinds(root, 'documentation_line')

    assert len(found) == 1 and found[0]['level'] == 'stop'
    assert 'no Search: line and no Documentation: line' in found[0]['what']
    assert 'Search:' in found[0]['hint'] and 'Documentation:' in found[0]['hint']


def test_python_tool_with_documentation_but_no_search_gets_one_finding(tmp_path):
    """A tool with Documentation but no Search gets one clear Search finding."""
    root, _tool, _page_path = _write_repo(
        tmp_path, name='bare', page='bare',
        source='"""A tool with only a page.\n\nDocumentation: bare\n"""\n\ndef bare_run() -> int:\n    return 0\n')

    found = _kinds(root, 'documentation_line')

    assert len(found) == 1 and found[0]['level'] == 'stop'
    assert 'no Search: line before the Documentation: line' in found[0]['what']
    assert 'Search:' in found[0]['hint'] and 'Documentation:' in found[0]['hint']


def test_init_tests_and_conftest_need_no_lines(tmp_path):
    """__init__.py, tests and conftest.py are not tools and need neither line."""
    root, _tool, _page_path = _write_repo(tmp_path)
    for rel in ('src/clacoto/pdf_/__init__.py', 'src/clacoto/pdf_/pdf_extract_test.py',
                'tests/test_pdf_extract.py', 'conftest.py'):
        spot = root / rel
        spot.parent.mkdir(parents=True, exist_ok=True)
        spot.write_text('X = 1\n', encoding='utf-8')

    assert not [one for one in _kinds(root, 'documentation_line')
                if any(name in one['file'] for name in ('__init__.py', 'pdf_extract_test.py',
                                                         'test_pdf_extract.py', 'conftest.py'))]


def test_member_build_file_needs_no_lines_but_a_setup_tool_does(tmp_path):
    """A setup.py beside its pyproject.toml builds a member; any other setup.py is a tool."""
    root, _tool, _page_path = _write_repo(tmp_path)
    for rel in ('member/setup.py', 'member/pyproject.toml', 'src/clacoto/pdf_/setup.py'):
        spot = root / rel
        spot.parent.mkdir(parents=True, exist_ok=True)
        spot.write_text('' if rel.endswith('.toml') else 'X = 1\n', encoding='utf-8')

    found = [one['file'] for one in _kinds(root, 'documentation_line')
             if one['file'].endswith('setup.py')]
    assert len(found) == 1 and found[0].endswith('pdf_/setup.py')


def test_mjs_source_is_scanned_like_js(tmp_path):
    """A plugin index.mjs with a first comment carrying Documentation: is a tool."""
    root = tmp_path
    plugin = root / 'plugins' / 'demo' / 'src' / 'index.mjs'
    plugin.parent.mkdir(parents=True)
    plugin.write_text('/*\nPanel — the widget.\n\nSearch: panel widget.\nDocumentation: panel\n*/\n'
                      'export const x = 1;\n', encoding='utf-8')
    page = root / 'docs' / 'tool' / 'panel.md'
    page.parent.mkdir(parents=True)
    page.write_text(_page('panel', '# Panel — a tool page\n\n> Point.\n\nSearch: panel widget.\n\n'
                                   '## 1. Purpose\n\nindex does the thing.\n'), encoding='utf-8')

    tools = docs_tie_tools(root)
    row = next(one for one in tools if one['rel'] == 'plugins/demo/src/index.mjs')
    assert row['kind'] == 'mjs'
    assert row['doc_entries'] and row['doc_entries'][0][1] == 'panel'
    assert not [one for one in _kinds(root, 'documentation_line')
                if one['file'].endswith('index.mjs')]


def test_a_script_and_its_style_get_two_fingerprint_rows(tmp_path):
    """`panel.js` and `panel.css` share a stem: each keeps its own row, and a second sync changes nothing."""
    static = tmp_path / 'src' / 'demo_ui' / 'static'
    static.mkdir(parents=True)
    for suffix in ('js', 'css'):
        source = f'/* Panel {suffix}.\n\nSearch: panel {suffix}.\nDocumentation: panel\n*/\n'
        (static / f'panel.{suffix}').write_text(source, encoding='utf-8')
    page = tmp_path / 'docs' / 'tool' / 'panel.md'
    page.parent.mkdir(parents=True)
    page.write_text('# Panel — a tool page\n\n> Point.\n\nSearch: panel widget.\n\n## 1. Purpose\n\npanel.\n',
                    encoding='utf-8')
    docs_tie_sync(page)
    text = page.read_text(encoding='utf-8')
    assert 'demo_ui.static.panel.js ' in text and 'demo_ui.static.panel.css ' in text
    docs_tie_sync(page)
    assert page.read_text(encoding='utf-8') == text


def test_sync_tree_writes_every_tool_page_and_skips_a_syntax_error(tmp_path):
    """Tree sync writes healthy pages, reports and skips a syntax-error page."""
    root = tmp_path / 'repo'
    for name, page in (('alpha', 'alpha_page'), ('beta', 'beta_page')):
        _write_repo(root, name=name, page=page)
    _write_repo(root, name='bad', page='bad_page',
                source='"""Broken.\n\nSearch: bad tool.\nDocumentation: bad_page\n"""\n\ndef bad(:\n')
    result = docs_tie_tree_sync(root)
    assert result['ok'] is False
    assert result['total'] == 3 and result['written'] == 2 and result['skipped'] == 1
    skipped = [one for one in result['pages'] if not one['ok']]
    assert len(skipped) == 1 and skipped[0]['rel'] == 'docs/tool/bad_page.md'
    assert '<!-- docs_lint:synced' in (root / 'docs' / 'tool' / 'alpha_page.md').read_text(encoding='utf-8')
    assert '<!-- docs_lint:synced' in (root / 'docs' / 'tool' / 'beta_page.md').read_text(encoding='utf-8')
    assert '<!-- docs_lint:synced' not in (root / 'docs' / 'tool' / 'bad_page.md').read_text(encoding='utf-8')


def test_sync_tree_adds_a_new_pair_without_clearing_a_verified_one(tmp_path):
    """A new tool pair is unverified; an existing unchanged verified pair stays verified."""
    root = tmp_path / 'repo'
    _root, _tool, page_path = _write_repo(root, name='alpha', page='alpha_page')
    docs_tie_tree_sync(root)
    docs_tie_sync(page_path, verified=True)
    assert 'unverified' not in page_path.read_text(encoding='utf-8')
    (root / 'src' / 'clacoto' / 'pdf_' / 'beta.py').write_text(
        _tool_source('beta', 'alpha_page'), encoding='utf-8')

    result = docs_tie_tree_sync(root)

    assert result['ok'] is True
    text = page_path.read_text(encoding='utf-8')
    alpha_line = next(line for line in text.splitlines() if line.startswith('alpha '))
    beta_line = next(line for line in text.splitlines() if line.startswith('beta '))
    assert 'unverified' not in alpha_line
    assert 'unverified' in beta_line


def _tool_source(name: str, page: str, extra: str = '') -> str:
    return f'''"""A tool called {name}: does the thing.

Search: {name} tool, run {name}.
Documentation: {page}
"""
{extra}
def {name}_run(text: str) -> int:
    """Run {name} on text.

    Search: {name} run tool.
    """
    return 0
'''


def _page(name: str, text: str = '', synced: str = '') -> str:
    body = text or f'# {name} — a tool page\n\n> The main point.\n\nSearch: {name} tool, run {name}.\n\n## 1. Purpose\n\n{name} does the thing.\n'
    return body + synced


def _write_repo(tmp_path: Path, name: str = 'pdf_extract', page: str = 'pdf_tooling',
                source: str = None, page_text: str = '', synced: str = '') -> tuple:
    tool = tmp_path / 'src' / 'clacoto' / 'pdf_' / f'{name}.py'
    tool.parent.mkdir(parents=True, exist_ok=True)
    tool.write_text(source if source is not None else _tool_source(name, page), encoding='utf-8')
    docs = tmp_path / 'docs' / 'tool'
    docs.mkdir(parents=True, exist_ok=True)
    page_path = docs / f'{page}.md'
    page_path.write_text(_page(page, page_text, synced), encoding='utf-8')
    return tmp_path, tool, page_path


def _sync(page_path: Path, **kwargs) -> dict:
    return docs_tie_sync(page_path, **kwargs)


def _kinds(root: Path, kind: str = None) -> list:
    rows = docs_tie_findings(root)
    if kind is None:
        return rows
    return [one for one in rows if one['kind'] == kind]
