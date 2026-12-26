"""Tests for `docs_blocks`: the marker block engine, its renderers, and the CLI — offline.

A fake tree is built in `tmp_path`: gate modules, a hook registry, a tools dir, docs pages.
The renderers are checked on real files, not on mocks; the CLI is checked by its exit code
and what it writes.
"""
import json
from pathlib import Path

import clacoto.docs_.docs_about as da
import clacoto.docs_.docs_blocks as db


def test_block_wraps_body_in_both_markers():
    """The block is exactly the two markers around the body, one per line."""
    block = db.docs_blocks_block('demo', 'body line')
    assert block.splitlines() == ['<!-- generated:demo -->', 'body line', '<!-- /generated:demo -->']


def test_replace_appends_block_when_markers_absent():
    """A file without markers gets the block appended, its prose kept."""
    text = '# Page\n\nProse.\n'
    new = db.docs_blocks_replace(text, 'demo', '| a | b |')
    assert new.startswith('# Page\n\nProse.')
    assert '<!-- generated:demo -->' in new and '<!-- /generated:demo -->' in new
    assert '| a | b |' in new


def test_replace_swaps_content_between_markers_keeps_prose():
    """Only the block content is swapped; everything outside is byte-identical."""
    text = ('# Page\n\n<!-- generated:demo -->\nold body\n<!-- /generated:demo -->\n\nTail.\n')
    new = db.docs_blocks_replace(text, 'demo', 'new body')
    assert new == ('# Page\n\n<!-- generated:demo -->\nnew body\n<!-- /generated:demo -->\n\nTail.\n')


def test_replace_handles_dangling_markers_and_is_stable():
    """A half marker is repaired and a second pass changes nothing."""
    dangling_open = db.docs_blocks_replace('# Page\n<!-- generated:demo -->\nold\n', 'demo', 'new')
    assert dangling_open.count('<!-- generated:demo -->') == 1
    dangling_close = db.docs_blocks_replace('# Page\nold\n<!-- /generated:demo -->\n', 'demo', 'new')
    assert dangling_close.count('<!-- /generated:demo -->') == 1
    once = db.docs_blocks_replace(dangling_open, 'demo', 'new')
    assert once == dangling_open


def test_tools_table_rows_skip_test_modules(tmp_path):
    """One row per tool module, test modules left out."""
    table = db.docs_blocks_tools_table(_fake_tree(tmp_path) / 'tools')
    assert '| Package | Module | What it does |' in table
    assert '| `demo_` | `demo_tool` | The demo tool: does one thing well. |' in table
    assert 'demo_tool_test' not in table


def test_tools_table_missing_dir_is_a_note_row():
    """A missing tools dir renders a note row, not a crash."""
    assert db.docs_blocks_tools_table('/tmp/does-not-exist-xyz') == '_(no tools found)_'


def test_hook_table_rows_from_hooks_and_registry(tmp_path):
    """Rows come from the gate-kind hook modules and the parsed hook registry, with doc-page links.
    The kind is read from the `HOOK` card, not the file name: a `show` card is left out
    although it sits in the same folder as the hooks."""
    root = _fake_tree(tmp_path)
    (root / 'docs' / 'tool' / 'claude_hook_demo.md').write_text('# Demo\n', encoding='utf-8')
    show = root / 'src' / 'clacoto' / 'hook_' / 'claude_hook' / 'claude_hook_show.py'
    show.write_text('"""The demo show: says something, stops nothing."""\n'
                    "HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', "
                    "'budget_ms': 100}\n", encoding='utf-8')
    table = db.docs_blocks_hook_table(root)
    assert '| Hook | Answers for | About |' in table
    assert '[`claude_hook_demo.py`](../tool/claude_hook_demo.md)' in table
    assert '`Write`, `Edit`' in table
    assert 'The demo hook: stands in the path of a write.' in table
    assert '| `claude_hook_other.py` | — | — |' in table
    assert 'claude_hook_show.py' not in table


def test_hook_table_without_registry_degrades_to_dash_tools(tmp_path):
    """A missing or unparseable registry leaves the rows, tools become a dash."""
    root = _fake_tree(tmp_path)
    (root / 'src' / 'clacoto' / 'clacoto' / 'clacoto_hook.py').write_text('X = 1\n', encoding='utf-8')
    table = db.docs_blocks_hook_table(root)
    assert 'claude_hook_demo.py' in table and '`Write`, `Edit`' not in table


def test_docs_toc_rows_are_page_heads_in_numbered_folders(tmp_path):
    """One row per page in its folder, with its title explanation and main point."""
    table = db.docs_blocks_docs_toc(_fake_tree(tmp_path))
    assert '## 1. Reference' in table
    assert '| Page | What it is about | Main point |' in table
    assert '| [`reference/claude_hooks.md`](reference/claude_hooks.md) | Hooks | — |' in table
    assert 'guide' not in table and 'readme.md' not in table


def test_a_main_point_keeps_no_relative_link_and_no_open_code_mark(tmp_path):
    """The main point of a page is moved to another folder: links become text, the cut stays readable."""
    page = tmp_path / 'docs' / 'guide' / 'one.md'
    page.parent.mkdir(parents=True)
    page.write_text('# One — the first page\n\n> Start with [the setup](getting_started.md) and **then** '
                    + 'word ' * 24 + '`a long code sample that is cut in the middle`.\n', encoding='utf-8')
    row = [one for one in db.docs_blocks_docs_toc(tmp_path).splitlines() if 'one.md' in one][0]
    point = row.split(' | ')[-1]
    assert point.startswith('Start with the setup and then word')
    assert 'getting_started' not in point and '`' not in point and point.endswith('word… |')


def test_docs_toc_missing_dir_is_a_note_row():
    """A missing docs dir renders a note row, not a crash."""
    assert db.docs_blocks_docs_toc('/tmp/does-not-exist-xyz') == '_(no docs found)_'


def test_tools_docs_toc_covers_the_tools_folder_and_is_registered(tmp_path):
    """The tools index uses the same contents renderer, fed from `clacoto-tools/docs`."""
    root = _fake_tree(tmp_path)
    page = root / 'clacoto-tools' / 'docs' / 'tool' / 'tool_page.md'
    page.parent.mkdir(parents=True)
    page.write_text('# Tool page — what it does\n\n> The main point.\n', encoding='utf-8')
    table = db.docs_blocks_tools_docs_toc(root)
    assert '## 1. Tool' in table
    assert '| [`tool/tool_page.md`](tool/tool_page.md) | Tool page — what it does | The main point. |' in table
    assert 'readme.md' not in table
    assert ('clacoto-tools/docs/readme.md', 'docs-toc', db.docs_blocks_tools_docs_toc) in db.DOCS_BLOCKS


def test_page_home_drift_stops_a_page_whose_module_lives_in_the_other_package(tmp_path):
    """A page placed away from the module it names is a stop; the right folder passes."""
    core = tmp_path / 'src' / 'clacoto' / 'code_'
    core.mkdir(parents=True)
    (core / 'code_widget.py').write_text('"""Widget."""\n', encoding='utf-8')
    wrong = tmp_path / 'clacoto-tools' / 'docs' / 'code_widget.md'
    wrong.parent.mkdir(parents=True)
    wrong.write_text('# Widget\n', encoding='utf-8')
    findings = db.docs_blocks_page_home_drift(tmp_path)
    assert [(one['where'], one['level']) for one in findings] == [
        ('clacoto-tools/docs/code_widget.md', 'stop')]
    assert 'move the page to docs/' in findings[0]['what']
    moved = tmp_path / 'docs' / 'code_widget.md'
    moved.parent.mkdir(parents=True)
    wrong.rename(moved)
    assert db.docs_blocks_page_home_drift(tmp_path) == []


def test_api_names_renders_the_level_and_the_frozen_addresses(tmp_path):
    """The block reads the level and names from clacoto_api.py — never importing it."""
    spot = tmp_path / 'src' / 'clacoto' / 'clacoto' / 'clacoto_api.py'
    spot.parent.mkdir(parents=True)
    spot.write_text('"""API."""\nCLACOTO_API_LEVEL = 4\n'
                    'CLACOTO_API_NAMES = ("mod_a:NAME_A", "mod_b:func_b")\n', encoding='utf-8')
    table = db.docs_blocks_api_names(tmp_path)
    assert 'API level: **4**.' in table
    assert '| `NAME_A` | `mod_a` |' in table
    assert '| `func_b` | `mod_b` |' in table


def test_api_names_without_the_module_is_a_note(tmp_path):
    """A tree without clacoto_api.py renders a note, not a crash."""
    assert db.docs_blocks_api_names(tmp_path) == '_(no clacoto_api.py declarations found)_'


def test_api_names_block_is_registered_for_the_api_names_page():
    """The api-names block is wired to docs/reference/api_names.md in the registry."""
    assert ('docs/reference/api_names.md', 'api-names', db.docs_blocks_api_names) in db.DOCS_BLOCKS


def test_regenerate_then_drift_is_clean(tmp_path):
    """After a regenerate, the drift check is empty."""
    root = _fake_tree(tmp_path)
    db.docs_blocks_regenerate(root)
    assert db.docs_blocks_drift(root) == []


def test_drift_reports_missing_file_marker_and_content(tmp_path):
    """A missing file, missing markers and drifted content are each a finding naming the command."""
    root = _fake_tree(tmp_path)
    (root / 'docs' / 'readme.md').unlink()
    (root / 'docs' / 'reference' / 'claude_hooks.md').write_text('# Hooks\n\nNo markers here.\n', encoding='utf-8')
    levels = {one['where']: one['level'] for one in db.docs_blocks_drift(root)}
    assert levels['docs/readme.md'] == 'look'
    assert levels['docs/reference/claude_hooks.md'] == 'stop'
    assert all('python -m clacoto.docs_.docs_blocks --docs' in one['what'] for one in db.docs_blocks_drift(root))


def test_drift_reports_drifted_content(tmp_path):
    """A page added since the regenerate drifts the TOC block."""
    root = _fake_tree(tmp_path)
    db.docs_blocks_regenerate(root)
    (root / 'docs' / 'guide' / 'extra_page.md').write_text('# An extra page\n\nNew since the regenerate.\n', encoding='utf-8')
    findings = db.docs_blocks_drift(root)
    assert [one['where'] for one in findings] == ['docs/readme.md']
    assert findings[0]['level'] == 'stop'


def test_drift_reports_a_renderer_failure_as_a_loud_stop(tmp_path):
    """A renderer that fails loudly (absent tools manifest) is a stop finding, never a crash."""
    root = _fake_tree(tmp_path)
    db.docs_blocks_regenerate(root)
    (root / da.DOCS_ABOUT_TOOLS_MANIFEST).unlink()
    findings = db.docs_blocks_drift(root)
    stops = [one for one in findings if one['where'] == 'docs/reference/clacoto_about.html']
    assert stops and all(one['level'] == 'stop' for one in stops)
    assert any('clacoto_tools.json' in one['what'] for one in stops)


def test_regenerate_creates_missing_files_and_is_idempotent(tmp_path):
    """Missing files are created and a second pass changes nothing."""
    results = db.docs_blocks_regenerate(tmp_path)
    assert [one['what'] for one in results] == ['created'] * len(db.DOCS_BLOCKS)
    assert (tmp_path / 'docs' / 'reference' / 'claude_hooks.md').is_file()
    expected = [{'where': rel, 'what': 'already current'} for rel, _, _ in db.DOCS_BLOCKS]
    assert db.docs_blocks_regenerate(tmp_path) == expected


def test_cli_check_and_docs_exit_codes(tmp_path, capsys):
    """The CLI exits 1 on drift and 0 after a regenerate."""
    root = _fake_tree(tmp_path)
    assert db._main(['--root', str(root), '--check']) == 1
    assert db._main(['--root', str(root), '--docs']) == 0
    assert db._main(['--root', str(root), '--check']) == 0
    out = capsys.readouterr().out
    assert 'updated' in out and 'docs blocks are current' in out


def test_cli_only_restricts_to_the_named_files(tmp_path, capsys):
    """--docs --only regenerates just the named registered file; the others stay drifted."""
    root = _fake_tree(tmp_path)
    assert db._main(['--root', str(root), '--docs', '--only', 'docs/readme.md']) == 0
    out = capsys.readouterr().out
    assert 'docs/readme.md' in out and 'docs/reference/claude_hooks.md' not in out
    assert db._main(['--root', str(root), '--check', '--only', 'docs/readme.md']) == 0
    assert db._main(['--root', str(root), '--check']) == 1


def test_layer_dir_ignores_a_foreign_tree_with_its_own_readme(tmp_path):
    """An extension with docs/readme.md but without the layer's source is not held to the layer's blocks."""
    (tmp_path / 'docs').mkdir()
    (tmp_path / 'docs' / 'readme.md').write_text('# Extension docs\n', encoding='utf-8')
    assert db.docs_blocks_layer_dir(tmp_path) is None


def test_prose_numbers_stop_when_the_stated_count_disagrees(tmp_path):
    """A typed package count the tree disagrees with is a stop finding naming the line."""
    root = _fake_tree(tmp_path)
    (root / 'README.md').write_text(
        '# Clacoto\n\n├── src/clacoto/  the single importable package: the 5 packages flat under it\n',
        encoding='utf-8')
    findings = db.docs_blocks_prose_numbers(root)
    stops = [one for one in findings if one['level'] == 'stop']
    assert len(stops) == 1
    assert stops[0]['where'] == 'README.md'
    assert 'line 3' in stops[0]['what'] and 'the 5 packages' in stops[0]['what']
    assert 'the tree holds 1' in stops[0]['what']
    # the fake tree carries no docs/guide/clacoto.md — that absence is a look, never a crash
    assert {'where': 'docs/guide/clacoto.md', 'level': 'look'} in [
        {'where': one['where'], 'level': one['level']} for one in findings]


def test_prose_numbers_clean_when_both_files_state_the_count(tmp_path):
    """Both registered files stating the tree's own count leave no findings."""
    root = _fake_tree(tmp_path)
    (root / 'README.md').write_text('# Clacoto\n\nthe 1 packages flat under src/clacoto/\n', encoding='utf-8')
    (root / 'docs' / 'guide' / 'clacoto.md').write_text(
        '| site-packages/clacoto/ | the 1 packages flat under it |\n', encoding='utf-8')
    assert db.docs_blocks_prose_numbers(root) == []


def test_prose_numbers_flags_each_wrong_line_separately(tmp_path):
    """Two mentions in one file: the wrong one is found with its own line number, the right one is left alone."""
    root = _fake_tree(tmp_path)
    (root / 'README.md').write_text('# Clacoto\n\nthe 1 packages here.\n\nthe 99 packages there.\n', encoding='utf-8')
    (root / 'docs' / 'guide' / 'clacoto.md').write_text('the 1 packages there.\n', encoding='utf-8')
    findings = db.docs_blocks_prose_numbers(root)
    assert len(findings) == 1
    assert findings[0]['where'] == 'README.md'
    assert 'line 5' in findings[0]['what'] and 'the 99 packages' in findings[0]['what']


def test_repo_docs_readme_gets_one_page_head_contents(tmp_path):
    """Any repository's docs/readme gets the docs-toc block from the page heads."""
    root = tmp_path / 'acme'
    (root / 'docs' / 'guide').mkdir(parents=True)
    (root / 'docs' / 'rule').mkdir()
    (root / 'docs' / 'readme.md').write_text('# Acme docs\n\nHand-written intro.\n', encoding='utf-8')
    (root / 'docs' / 'guide' / 'start.md').write_text(
        '# Start here — the first steps\n\n> The main point.\n\n## 1 Begin\n', encoding='utf-8')
    (root / 'docs' / 'rule' / 'keep.md').write_text(
        '# Keep the rule — what stays\n\n## 1 Stay\n', encoding='utf-8')
    (root / 'docs' / 'old.md').write_text('# Old page — outside the folders\n', encoding='utf-8')
    results = db.docs_blocks_regenerate(root)
    assert [row['where'] for row in results] == ['docs/readme.md']
    text = (root / 'docs' / 'readme.md').read_text(encoding='utf-8')
    assert 'Hand-written intro.' in text
    assert '<!-- generated:docs-toc -->' in text
    assert '## 1. Guide' in text and '## 2. Rule' in text
    assert '### guide' not in text and 'Tool' not in text and 'Reference' not in text
    assert '[`guide/start.md`](guide/start.md)' in text
    assert 'Start here — the first steps' in text and 'The main point.' in text
    assert 'Keep the rule — what stays' in text
    assert 'Old page' not in text
    assert db.docs_blocks_drift(root) == []

    (root / 'docs' / 'guide' / 'start.md').write_text(
        '# Start here — a changed explanation\n\n## 1 Begin\n', encoding='utf-8')
    findings = db.docs_blocks_drift(root)
    assert [one['where'] for one in findings] == ['docs/readme.md']
    assert findings[0]['level'] == 'stop'
    db.docs_blocks_regenerate(root)
    assert db.docs_blocks_drift(root) == []
    assert 'a changed explanation' in (root / 'docs' / 'readme.md').read_text(encoding='utf-8')


def test_cli_docs_and_check_work_for_any_repository(tmp_path, capsys):
    """--docs --root renders a foreign repository's docs-toc block and --check verifies it."""
    root = tmp_path / 'acme'
    (root / 'docs' / 'rule').mkdir(parents=True)
    (root / 'docs' / 'readme.md').write_text(
        '# Acme docs — index\n\n> Main point.\n\nSearch: acme docs, find page, page map\n',
        encoding='utf-8')
    (root / 'docs' / 'rule' / 'a.md').write_text('# A rule — explained\n', encoding='utf-8')
    assert db._main(['--docs', '--root', str(root)]) == 0
    text = (root / 'docs' / 'readme.md').read_text(encoding='utf-8')
    assert '<!-- generated:docs-toc -->' in text and '[`rule/a.md`](rule/a.md)' in text
    assert db._main(['--check', '--root', str(root)]) == 0
    assert 'docs blocks are current' in capsys.readouterr().out


def test_repo_docs_toc_is_created_when_docs_folder_exists(tmp_path):
    """A repository with docs/ but no readme gets the docs-toc file with its prose empty."""
    root = tmp_path / 'acme'
    (root / 'docs' / 'rule').mkdir(parents=True)
    (root / 'docs' / 'rule' / 'a.md').write_text('# A rule — explained\n', encoding='utf-8')
    assert [row['where'] for row in db.docs_blocks_regenerate(root)] == ['docs/readme.md']
    text = (root / 'docs' / 'readme.md').read_text(encoding='utf-8')
    assert text.startswith('<!-- generated:docs-toc -->')
    assert '## 1. Rule' in text
    assert '[`rule/a.md`](rule/a.md)' in text
    assert db.docs_blocks_drift(root) == []


def test_contents_rows_truncate_main_point_and_keep_folder_numbers_consecutive(tmp_path):
    """An empty folder is skipped, so the next folder takes the next number; long points cut at 160."""
    root = tmp_path / 'acme'
    (root / 'docs' / 'rule').mkdir(parents=True)
    (root / 'docs' / 'reference').mkdir()
    long_point = ' '.join(f'word{i:03d}' for i in range(40))
    (root / 'docs' / 'rule' / 'a.md').write_text(
        f'# A rule — explained\n\n> {long_point}\n', encoding='utf-8')
    (root / 'docs' / 'reference' / 'b.md').write_text(
        '# A reference — facts\n\n> Short point.\n', encoding='utf-8')
    table = db.docs_blocks_docs_toc(root)
    assert '## 1. Rule' in table and '## 2. Reference' in table
    assert 'Guide' not in table and 'Tool' not in table
    row = next(line for line in table.splitlines() if 'rule/a.md' in line)
    cells = [cell.strip() for cell in row.strip('|').split('|')]
    assert len(cells) == 3 and len(cells[2]) <= 160
    assert cells[2].endswith('…')
    assert 'A rule — explained' in cells[1]


def test_pattern_entities_table_lists_one_word_pages_only(tmp_path):
    """A new `pattern_<entity>.md` brings its row; a topic page of a pattern does not."""
    rules = tmp_path / 'docs' / 'rule'
    rules.mkdir(parents=True)
    assert 'no pattern pages' in db.docs_blocks_pattern_entities(tmp_path)
    (rules / 'pattern_hook.md').write_text(
        '# Hook pattern — one shape\n\n> A hook has a card.\n\n`code_lint` holds it.\n', encoding='utf-8')
    (rules / 'pattern_hook_budget.md').write_text('# Hook budget — a part\n\n> Budget.\n', encoding='utf-8')
    (rules / 'pattern_skill.md').write_text(
        '# Skill pattern — one shape\n\n> A skill.\n\n`lekalo14` holds it.\n', encoding='utf-8')
    rows = db.docs_blocks_pattern_entities(tmp_path).splitlines()[2:]
    assert rows == ['| `hook` | [pattern_hook.md](pattern_hook.md) | A hook has a card. | `code_lint` |',
                    '| `skill` | [pattern_skill.md](pattern_skill.md) | A skill. | `lekalo14` |']


def test_pattern_entities_table_starts_with_the_pattern_itself(tmp_path):
    """`pattern.md` is a kind too; the lint its text mentions most is its holder."""
    rules = tmp_path / 'docs' / 'rule'
    rules.mkdir(parents=True)
    (rules / 'pattern.md').write_text(
        '# Pattern — one shape\n\n> A page and a check.\n\n`docs_lint`, `docs_lint`.\n', encoding='utf-8')
    (rules / 'pattern_docs.md').write_text('# Docs — one shape\n\n> A page.\n\n`lekalo14`.\n', encoding='utf-8')
    rows = db.docs_blocks_pattern_entities(tmp_path).splitlines()[2:]
    assert rows == ['| `pattern` | [pattern.md](pattern.md) | A page and a check. | `docs_lint` |',
                    '| `docs` | [pattern_docs.md](pattern_docs.md) | A page. | `lekalo14` |']


def _fake_tree(root: Path) -> Path:
    """A minimal layer tree: two hooks, a hook registry, a tools dir, two docs pages."""
    hooks = root / 'src' / 'clacoto' / 'hook_' / 'claude_hook'
    hooks.mkdir(parents=True)
    (hooks / 'claude_hook_demo.py').write_text(
        '"""\nThe demo hook: stands in the path of a write.\n\nLonger policy below.\n"""\n'
        "HOOK = {'event': 'PreToolUse', 'matcher': 'Write|Edit', 'kind': 'gate', "
        "'budget_ms': 100, 'valve': 'CLAUDE_GATE_DEMO_PASS'}\n", encoding='utf-8')
    (hooks / 'claude_hook_other.py').write_text('X = 1\n', encoding='utf-8')
    hook = root / 'src' / 'clacoto' / 'clacoto'
    hook.mkdir(parents=True)
    (hook / 'clacoto_hook.py').write_text(
        "CLACOTO_HOOK_CHECKS = {\n"
        "    'demo': {'file': 'src/clacoto/hook_/claude_hook/claude_hook_demo.py', 'tools': ('Write', 'Edit'), 'kind': 'gate'},\n"
        "    'other': {'file': 'src/clacoto/hook_/claude_hook/claude_hook_other.py', 'tools': ()},\n"
        "}\n", encoding='utf-8')
    tools = root / 'tools' / 'demo_'
    tools.mkdir(parents=True)
    (tools / 'demo_tool.py').write_text('"""The demo tool: does one thing well."""\n', encoding='utf-8')
    (tools / 'demo_tool_test.py').write_text('"""Test module — not a tool."""\n', encoding='utf-8')
    for folder in ('guide', 'reference', 'rule', 'tool'):
        (root / 'docs' / folder).mkdir(parents=True)
    (root / 'docs' / 'reference' / 'claude_hooks.md').write_text('# Hooks\n\nProse around the table.\n', encoding='utf-8')
    (root / 'docs' / 'readme.md').write_text('# Docs\n\nContents below.\n', encoding='utf-8')
    manifest = root / da.DOCS_ABOUT_TOOLS_MANIFEST
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({
        'distribution': 'clacoto-tools', 'version': '1.0.0', 'revision': 'test',
        'namespaces': ['demo_'],
    }), encoding='utf-8')
    return root
