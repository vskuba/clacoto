"""Tests for docs_lint: one breaking page and one passing page for each page rule."""
import subprocess
from pathlib import Path

import pytest
from clacoto.clacoto.clacoto_git_test_helpers import _commit, _git, _real_repo

from clacoto.docs_.docs_blocks import docs_blocks_regenerate
from clacoto.docs_.docs_lint import (docs_lint, docs_lint_format, docs_lint_new,
                                     docs_lint_report, docs_lint_switch, docs_lint_sync,
                                     _docs_lint_find_repo_root, _docs_lint_main)


def test_clean_rule_page_has_no_findings(tmp_path):
    """The reference page shape: every required part is present and nothing rings."""
    page = _write(tmp_path, 'docs/rule/sample.md', _rule('sample'))
    _write(tmp_path, 'docs/readme.md',
           '# Docs — index\n\n> Main point.\n\nSearch: docs index, find docs, page map\n')
    docs_blocks_regenerate(tmp_path)

    assert docs_lint(tmp_path) == []
    assert docs_lint(page) == []


def test_folder_name_nesting_and_root_page_rules(tmp_path):
    """The four folders, the root readme and no nesting are checked separately."""
    _write(tmp_path, 'docs/other.md', _rule('other'))
    _write(tmp_path, 'docs/guide/Bad-Name.md', _guide('bad'))
    _write(tmp_path, 'docs/rule/rule_thing.md', _rule('thing'))
    _write(tmp_path, 'docs/guide/sub/deep.md', _guide('deep'))

    found = docs_lint(tmp_path)
    kinds = {one['kind'] for one in found}

    assert {'root_page', 'name', 'nesting'}.issubset(kinds)
    assert not [one for one in found if one['kind'] == 'folder']


def test_title_requires_one_h1_with_an_em_dash_explanation(tmp_path):
    """A title without the explanation, or a second H1, stops."""
    no_dash = _write(tmp_path, 'docs/rule/no_dash.md',
                     _rule('no_dash').replace('# No Dash — a rule page', '# No Dash'))
    second = _write(tmp_path, 'docs/rule/second.md', _rule('second') + '\n# Another — title\n')

    assert any(one['kind'] == 'title' for one in _for(no_dash))
    assert any(one['kind'] == 'title' for one in _for(second))


def test_main_point_needs_a_blockquote_and_not_the_meta_sentence(tmp_path):
    """No blockquote, or 'this page describes', both stop."""
    missing = _write(tmp_path, 'docs/rule/missing.md',
                     _rule('missing').replace('> Main point about missing.\n', ''))
    meta = _write(tmp_path, 'docs/rule/meta.md',
                  _rule('meta').replace('> Main point about meta.', '> This page describes meta.'))

    assert any(one['kind'] == 'main_point' for one in _for(missing))
    assert any(one['kind'] == 'main_point' for one in _for(meta))


def test_search_phrase_count_is_three_to_eight(tmp_path):
    """Two and nine phrases stop; three and eight pass."""
    two = _write(tmp_path, 'docs/rule/two.md', _rule('two', search='two one, two two'))
    nine = _write(tmp_path, 'docs/rule/nine.md',
                  _rule('nine', search=', '.join(f'nine phrase {i}' for i in range(9))))
    eight = _write(tmp_path, 'docs/rule/eight.md',
                   _rule('eight', search=', '.join(f'eight phrase {i}' for i in range(8))))

    assert any(one['kind'] == 'search' for one in _for(two))
    assert any(one['kind'] == 'search' for one in _for(nine))
    assert not any(one['kind'] == 'search' for one in _for(eight))


def test_sections_must_be_numbered_in_order(tmp_path):
    """An unnumbered section and a wrong subsection both stop; the valid shape passes."""
    unnumbered = _write(tmp_path, 'docs/rule/unnumbered.md',
                        _rule('unnumbered').replace('## 1. The rule', '## The rule'))
    wrong_sub = _write(tmp_path, 'docs/rule/wrong_sub.md',
                       _rule('wrong_sub') + '\n### 1.9 Wrong subsection\n')
    good = _write(tmp_path, 'docs/rule/good.md', _rule('good') + '\n### 3.1 A child\n')

    assert any(one['kind'] == 'sections' for one in _for(unnumbered))
    assert any(one['kind'] == 'sections' for one in _for(wrong_sub))
    assert not any(one['kind'] == 'sections' for one in _for(good))


def test_each_folder_requires_its_parts(tmp_path):
    """Guide, rule, tool and reference each stop when a required part is absent."""
    guide = _write(tmp_path, 'docs/guide/guide.md',
                   _guide('guide').replace('\n## 3. Check the result\n\n<How to see that the job is done.>\n', ''))
    rule = _write(tmp_path, 'docs/rule/rule.md',
                  _rule('rule').replace('\n## 2. Why\n\nReason text for rule.\n', ''))
    tool = _write(tmp_path, 'docs/tool/tool.md',
                  _tool('tool').replace('\n## 4. Known problems\n\n<Limits and traps.>\n', ''))
    ref = _write(tmp_path, 'docs/reference/ref.md', _reference('ref').split('## 2. The table')[0])

    assert any(one['kind'] == 'required' for one in _for(guide))
    assert any(one['kind'] == 'required' for one in _for(rule))
    assert any(one['kind'] == 'required' for one in _for(tool))
    assert any(one['kind'] == 'required' for one in _for(ref))


def test_length_is_a_look_at_200_and_a_stop_at_300(tmp_path):
    """201 lines warns, 301 stops, and a generated page is exempt."""
    over = _write(tmp_path, 'docs/rule/over.md',
                  _rule('over') + '\n' + '\n'.join(f'Filler line {i}.' for i in range(210)))
    too_long = _write(tmp_path, 'docs/rule/too_long.md',
                      _rule('too_long') + '\n' + '\n'.join(f'Filler line {i}.' for i in range(310)))
    generated = _write(tmp_path, 'docs/reference/generated.md',
                       '<!-- docs_lint: generated — cct a_.b --docs -->\n'
                       + _reference('generated') + '\n' + '\n'.join(f'Row line {i}.' for i in range(310)))

    over_rows = [one for one in _for(over) if one['kind'] == 'length']
    long_rows = [one for one in _for(too_long) if one['kind'] == 'length']
    gen_rows = [one for one in _for(generated) if one['kind'] == 'length']

    assert over_rows and over_rows[0]['level'] == 'look'
    assert long_rows and long_rows[0]['level'] == 'stop'
    assert gen_rows == []


def test_links_anchors_and_section_references(tmp_path):
    """A broken file link, anchor and section number stop; valid ones pass."""
    _write(tmp_path, 'docs/rule/target.md', _rule('target'))
    good = _write(tmp_path, 'docs/guide/good.md',
                  _guide('good', extra='\nSee [target](../rule/target.md), '
                        '[why](../rule/target.md#2-why), § 2 and ../rule/target.md § 2, § 3.\n'
                        '\n> `../rule/target.md`\n> § 3.\n'))
    broken_link = _write(tmp_path, 'docs/guide/broken.md',
                         _guide('broken', extra='\nSee [gone](../rule/gone.md).\n'))
    broken_anchor = _write(tmp_path, 'docs/guide/anchor.md',
                           _guide('anchor', extra='\nSee [bad](../rule/target.md#nope).\n'))
    broken_ref = _write(tmp_path, 'docs/guide/ref.md',
                        _guide('ref', extra='\nSee § 9 and ../rule/target.md § 9.\n'))

    assert not [one for one in _for(good) if one['kind'] in ('link', 'anchor', 'section_ref')]
    assert any(one['kind'] == 'link' for one in _for(broken_link))
    assert any(one['kind'] == 'anchor' for one in _for(broken_anchor))
    refs = [one for one in _for(broken_ref) if one['kind'] == 'section_ref']
    assert len(refs) == 2


def test_history_traces_are_a_look_only(tmp_path):
    """History language is advisory, never a stop."""
    page = _write(tmp_path, 'docs/rule/history.md',
                  _rule('history', extra='\nThis was previously different.\n'))

    rows = [one for one in _for(page) if one['kind'] == 'history']

    assert rows and rows[0]['level'] == 'look'


def test_same_search_phrase_on_two_pages_stops_both(tmp_path):
    """One Search phrase belongs to one page; both pages are named."""
    one = _write(tmp_path, 'docs/rule/one.md',
                 _rule('one', search='same phrase, one phrase, one more'))
    two = _write(tmp_path, 'docs/rule/two.md',
                 _rule('two', search='same phrase, two phrase, two more'))

    rows = [one_row for one_row in docs_lint(tmp_path)
            if one_row['kind'] == 'search_duplicate']

    assert len(rows) == 2
    files = {Path(one['file']).name for one in rows}
    assert files == {'one.md', 'two.md'}
    assert 'two' in rows[0]['what'] or 'two.md' in rows[0]['what']


def test_shared_twelve_word_run_stops_both_pages(tmp_path):
    """A copied 12-word run outside code stops; the same run inside code does not count."""
    shared = 'alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu'
    one = _write(tmp_path, 'docs/rule/one.md',
                 _rule('one', extra=f'\n{shared}.\n'))
    two = _write(tmp_path, 'docs/rule/two.md',
                 _rule('two', extra=f'\n{shared}.\n'))

    rows = [one_row for one_row in docs_lint(tmp_path)
            if one_row['kind'] == 'duplicate_text']

    assert len(rows) == 2
    assert {Path(one['file']).name for one in rows} == {'one.md', 'two.md'}

    code_one = _write(tmp_path, 'docs/rule/code_one.md',
                      _rule('code_one').replace('<the command>', shared))
    code_two = _write(tmp_path, 'docs/rule/code_two.md',
                      _rule('code_two').replace('<the command>', shared))
    assert not [one for one in _for(code_one)
                if one['kind'] == 'duplicate_text' and 'code_two' in one['what']]
    assert code_two.exists()


def test_a_copied_run_never_crosses_a_heading_or_a_table_cell(tmp_path):
    """Equal table heads and short equal cells are the shape of a page, a long equal cell is a copy."""
    table = ('\n| Rule | Level | Checked | What is right | Why | Where | Who | When | How | Cost | Risk |\n'
             '|---|---|---|---|---|---|---|---|---|---|---|\n'
             '| one two three | four five six | seven eight nine | ten eleven twelve |\n')
    long_cell = '| alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu | why |\n'
    _write(tmp_path, 'docs/rule/one.md', _rule('one', extra=table))
    _write(tmp_path, 'docs/rule/two.md', _rule('two', extra=table))
    assert not [row for row in docs_lint(tmp_path) if row['kind'] == 'duplicate_text']

    _write(tmp_path, 'docs/rule/one.md', _rule('one', extra=table + long_cell))
    _write(tmp_path, 'docs/rule/two.md', _rule('two', extra=table + long_cell))
    assert len([row for row in docs_lint(tmp_path) if row['kind'] == 'duplicate_text']) == 2


def test_generated_blocks_and_old_generated_preamble_are_not_compared(tmp_path):
    """Generated regions and pages with the older preamble do not create duplicate finds."""
    shared = 'alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu'
    _write(tmp_path, 'docs/rule/gen_a.md',
           _rule('gen_a') + f'\n<!-- generated:toc -->\n{shared}.\n<!-- /generated:toc -->\n')
    _write(tmp_path, 'docs/rule/gen_b.md',
           _rule('gen_b') + f'\n<!-- generated:toc -->\n{shared}.\n<!-- /generated:toc -->\n')
    preamble = '> Generated from `src/example.py` — do not edit by hand.\n>\n> '
    _write(tmp_path, 'docs/rule/old_a.md',
           _rule('old_a').replace('> Main point about old_a.', preamble + 'Main point about old_a.')
           + f'\n{shared}.\n')
    _write(tmp_path, 'docs/rule/old_b.md',
           _rule('old_b').replace('> Main point about old_b.', preamble + 'Main point about old_b.')
           + f'\n{shared}.\n')

    rows = [one for one in docs_lint(tmp_path) if one['kind'] == 'duplicate_text']

    assert not [one for one in rows if any(name in one['file']
                                           for name in ('gen_a.md', 'gen_b.md',
                                                        'old_a.md', 'old_b.md'))]


def test_many_shared_rare_words_is_a_look_naming_both_pages(tmp_path):
    """Two pages with the same unusual vocabulary warn, with both names."""
    rare = ('quuxalpha quuxbeta quuxgamma quuxdelta quuxepsilon quuxzeta '
            'quuxeta quuxtheta')
    one = _write(tmp_path, 'docs/rule/rare_one.md',
                 _rule('rare_one', extra=f'\nMarkers: {rare}.\n'))
    two = _write(tmp_path, 'docs/rule/rare_two.md',
                 _rule('rare_two', extra=f'\nDifferent prose but: {rare}.\n'))

    rows = [one_row for one_row in docs_lint(tmp_path)
            if one_row['kind'] == 'rare_words']

    assert len(rows) == 2
    assert {Path(one['file']).name for one in rows} == {'rare_one.md', 'rare_two.md'}
    assert all(one['level'] == 'look' for one in rows)
    assert one.exists() and two.exists()


def test_commands_check_module_existence_and_long_options(tmp_path):
    """A known module and option pass; a ghost module or option stops."""
    _write(tmp_path, 'src/clacoto/test_/note_take.py', _command_tool('note_take'))
    good = _write(tmp_path, 'docs/guide/good_cmd.md',
                  _guide('good_cmd', command='cct test_.note_take --json'))
    bad_option = _write(tmp_path, 'docs/guide/bad_option.md',
                        _guide('bad_option', command='cct test_.note_take --ghost'))
    bad_module = _write(tmp_path, 'docs/guide/bad_module.md',
                        _guide('bad_module', command='cct no_such_.tool --json'))

    assert not [one for one in _for(good) if one['kind'] == 'command']
    assert any(one['kind'] == 'command' for one in _for(bad_option))
    assert any(one['kind'] == 'command' for one in _for(bad_module))


def test_python_m_commands_check_core_modules_but_skip_external_runner(tmp_path):
    """`python -m clacoto...` is checked; `python -m pytest` is not a project module."""
    _write(tmp_path, 'src/clacoto/test_/note_take.py', _command_tool('note_take'))
    good = _write(tmp_path, 'docs/guide/py_good.md',
                  _guide('py_good', command='python -m clacoto.test_.note_take --json'))
    missing = _write(tmp_path, 'docs/guide/py_missing.md',
                     _guide('py_missing', command='python -m clacoto.ghost --json'))
    external = _write(tmp_path, 'docs/guide/py_external.md',
                      _guide('py_external', command='python -m pytest'))

    assert not [one for one in _for(good) if one['kind'] == 'command']
    assert any(one['kind'] == 'command' for one in _for(missing))
    assert not [one for one in _for(external) if one['kind'] == 'command']


def test_commands_skip_cct_builtins_and_placeholders(tmp_path):
    """Short cct entries are builtins, and angle-bracket or ellipsis samples are not commands."""
    stats = _write(tmp_path, 'docs/guide/stats_cmd.md',
                   _guide('stats_cmd', command='cct stats --json'))
    placeholders = _write(tmp_path, 'docs/guide/placeholders.md',
                          _guide('placeholders', extra='\n```bash\n'
                                'cct <module> --x\npython -m <module>\ncct …\n```\n'))

    assert not [one for one in _for(stats) if one['kind'] == 'command']
    assert not [one for one in _for(placeholders) if one['kind'] == 'command']


def test_project_short_names_drop_trailing_underscore_and_honor_renames(tmp_path):
    """A project tool answers by its short file name and by its old name in the resolver table."""
    _write(tmp_path, '.clacoto/tools/logs_/logs_.py', _command_tool('logs'))
    _write(tmp_path, '.clacoto/tools/db_/db_query.py', _command_tool('db_query'))
    _write(tmp_path, '.clacoto/tools/clacoto_/clacoto_resolve.py',
           'CLACOTO_RESOLVE_RENAMED = {"old_query": "db_query", "dash-gql": "db_query"}\n')
    short = _write(tmp_path, 'docs/guide/project_short.md',
                   _guide('project_short', command='cct logs --json'))
    renamed = _write(tmp_path, 'docs/guide/project_renamed.md',
                     _guide('project_renamed', command='cct old_query --json'))
    dashed = _write(tmp_path, 'docs/guide/project_dashed.md',
                    _guide('project_dashed', command='cct dash-gql --json'))

    for page in (short, renamed, dashed):
        assert not [one for one in _for(page) if one['kind'] == 'command']


def test_old_module_address_resolves_through_the_alias_registry(tmp_path):
    """A documented old address passes when its canonical module exists."""
    _write(tmp_path, 'clacoto-tools/clacoto_tools/web_/web_shot.py',
           _command_tool('web_shot'))
    old = _write(tmp_path, 'docs/guide/old_module.md',
                 _guide('old_module', command='python -m clacoto.web_.web_shot --json'))

    assert not [one for one in _for(old) if one['kind'] == 'command']


def test_switch_is_true_only_when_docs_holds_readme_and_the_four_folders(tmp_path):
    """The deploy switch is the docs-root shape, not a repository setting."""
    docs = tmp_path / 'docs'
    (docs / 'readme.md').parent.mkdir(parents=True)
    (docs / 'readme.md').write_text('# Docs — index\n', encoding='utf-8')
    for folder in ('guide', 'rule', 'tool', 'reference'):
        (docs / folder).mkdir()

    assert docs_lint_switch(tmp_path) is True
    (docs / 'old_page.md').write_text('# Old — page\n', encoding='utf-8')
    assert docs_lint_switch(tmp_path) is False
    (docs / 'old_page.md').unlink()

    (docs / 'readme.md').write_text('# Docs — index\n', encoding='utf-8')
    assert docs_lint_switch(tmp_path) is True


def test_new_page_template_has_the_parts_of_its_folder(tmp_path):
    """--new writes a template with every required part and the clean parts pass the lint."""
    docs = tmp_path / 'docs'
    docs.mkdir()
    for folder, name in (('guide', 'sample_a'), ('rule', 'sample_b'),
                         ('tool', 'sample_c'), ('reference', 'sample_d')):
        spot = Path(docs_lint_new(folder, name, root=tmp_path))
        assert spot.is_file() and spot.parent == docs / folder
        kinds = {one['kind'] for one in docs_lint(spot)}
        assert not (kinds & {'required', 'title', 'main_point', 'search', 'sections',
                             'folder', 'name', 'nesting', 'root_page', 'length', 'link',
                             'anchor', 'section_ref', 'history', 'command'})

    with pytest.raises(ValueError):
        docs_lint_new('unknown', 'sample_bad', root=tmp_path)


def test_format_prints_counts_and_exception_number(tmp_path):
    """The text report always names the exception count and the stop/look totals."""
    page = _write(tmp_path, 'docs/guide/format.md',
                  _guide('format', command='cct no_such_.tool'))
    report = docs_lint_report(tmp_path)
    text = docs_lint_format(report['findings'], full=True, meta=report)

    assert 'exceptions: 0' in text
    assert Path(page).exists()


def test_sync_resolves_a_page_name_in_the_worked_repository(tmp_path, monkeypatch):
    """The docs_lint sync wrapper accepts a bare tool page name from the current folder."""
    _write(tmp_path, 'src/clacoto/test_/note_take.py', _command_tool('note_take'))
    page = _write(tmp_path, 'docs/tool/note_take.md',
                  _tool('note_take', command='cct test_.note_take --json'))
    monkeypatch.chdir(tmp_path)

    result = docs_lint_sync('note_take')

    assert result['ok'] is True
    assert 'docs_lint:synced' in page.read_text(encoding='utf-8')


def test_format_reports_looks_when_full_is_off():
    """Looks are counted and named even when their rows are hidden."""
    rows = [{'file': 'a.md', 'line': 1, 'kind': 'length', 'level': 'look',
             'what': 'page is 201 lines', 'hint': 'split the page'}]

    text = docs_lint_format(rows, full=False)

    assert '1 look findings' in text
    assert '--full' in text
    assert 'documentation pattern is correct' not in text


def test_tool_page_name_may_repeat_the_folder_word_for_its_namespace(tmp_path):
    """A tool page named from its module or namespace may start with `tool_`."""
    modules = {
        'tool_typo': 'src/clacoto/tool_/tool_typo.py',
        'tool_report': 'src/clacoto/tool_/tool_report.py',
        'tool_cost': 'src/clacoto/tool_/tool_cost.py',
        'claude_hook_tool_shadow': 'src/clacoto/hook_/claude_hook/claude_hook_tool_shadow.py',
    }
    pages = []
    for name, rel in modules.items():
        _write(tmp_path, rel, _command_tool(name))
        page = _write(tmp_path, f'docs/tool/{name}.md', _tool(name))
        pages.append(page)

    for page in pages:
        assert not [one for one in _for(page) if one['kind'] == 'name']

    # One page for the whole folder is named after it, without the closing underscore.
    _write(tmp_path, 'src/clacoto/video_/video_cut.py', _command_tool('video_cut').replace(
        'Documentation: video_cut', 'Documentation: video'))
    whole = _write(tmp_path, 'docs/tool/video.md', _tool('video'))
    assert not [one for one in _for(whole) if one['kind'] == 'name']

    unlinked = _write(tmp_path, 'docs/tool/notes_tool.md', _tool('notes_tool'))
    assert any(one['kind'] == 'name' for one in _for(unlinked))


def test_pattern_rule_page_needs_no_separate_why_or_example(tmp_path):
    """The fixed seven pattern sections answer the reason and example requirements."""
    page = _write(tmp_path, 'docs/rule/pattern_demo.md', _pattern_rule('demo'))

    assert not [one for one in _for(page) if one['kind'] == 'required']


def test_tracked_markdown_outside_docs_stops_with_exceptions(tmp_path):
    """Only tracked markdown outside docs stops, and the listed exceptions are not linted."""
    _write(tmp_path, 'docs/rule/sample.md', _rule('sample'))
    _write(tmp_path, 'notes.md', '# Notes\n')
    _write(tmp_path, 'plugins/demo/docs/guide/page.md', _guide('page'))
    _write(tmp_path, 'clacoto-tools/pyproject.toml', '[project]\nname = "demo"\n')
    _write(tmp_path, 'clacoto-tools/docs/guide/allowed.md', _guide('allowed'))
    for rel in ('README.md', 'CLAUDE.md', 'skills/demo/SKILL.md', 'CHANGELOG.md',
                'LICENSE.md', 'plans/plan.md', 'node_modules/pkg/README.md',
                'vendor/lib/LICENSE.md', 'src/demo/static/VENDORED.md'):
        _write(tmp_path, rel, '# Exception\n')
    subprocess.run(['git', 'init', '-q'], cwd=tmp_path, check=True)
    subprocess.run(['git', 'add', '.'], cwd=tmp_path, check=True)
    _write(tmp_path, 'untracked.md', '# Untracked\n')

    found = docs_lint(tmp_path)
    outside = [one for one in found if one['kind'] == 'outside_docs']
    rels = {Path(one['file']).relative_to(tmp_path).as_posix() for one in outside}

    assert rels == {'notes.md', 'plugins/demo/docs/guide/page.md'}
    assert all(one['level'] == 'stop' for one in outside)
    assert all('move it into docs/<folder>/' in one['what'] for one in outside)
    file_found = docs_lint(tmp_path / 'notes.md')
    assert len(file_found) == 1 and file_found[0]['kind'] == 'outside_docs'


def test_contents_rule_requires_a_current_docs_toc_block(tmp_path, capsys):
    """A missing readme, a missing marker and drifted content each stop with the exact command."""
    _write(tmp_path, 'docs/rule/sample.md', _rule('sample'))
    found = [one for one in docs_lint(tmp_path) if one['kind'] == 'contents']
    assert len(found) == 1 and found[0]['level'] == 'stop'
    assert 'python -m clacoto.docs_.docs_blocks --docs --root' in found[0]['hint']
    readme = _write(tmp_path, 'docs/readme.md',
                    '# Docs — index\n\n> Main point.\n\nSearch: docs index, find docs, page map\n')
    found = [one for one in docs_lint(tmp_path) if one['kind'] == 'contents']
    assert len(found) == 1 and 'docs-toc' in found[0]['what']
    docs_blocks_regenerate(tmp_path)
    assert not [one for one in docs_lint(tmp_path) if one['kind'] == 'contents']
    _write(tmp_path, 'docs/rule/extra.md', _rule('extra'))
    found = [one for one in docs_lint(tmp_path) if one['kind'] == 'contents']
    assert len(found) == 1 and 'current' in found[0]['what']


def test_contents_rule_stops_a_second_contents_table(tmp_path):
    """A hand-kept table next to the generated one repeats the section numbers: expected and found are named."""
    _write(tmp_path, 'docs/rule/sample.md', _rule('sample'))
    readme = _write(tmp_path, 'docs/readme.md', '# Docs — index\n\n> Main point.\n\nSearch: docs index, find docs, '
                    'page map\n\n<!-- generated:docs-toc -->\n<!-- /generated:docs-toc -->\n\n## 2. Install\n')
    docs_blocks_regenerate(tmp_path)
    assert not [one for one in docs_lint(tmp_path) if one['kind'] == 'contents']
    text = readme.read_text(encoding='utf-8')
    readme.write_text(text.replace('<!-- generated:docs-toc -->', '## 1. Contents\n\n<!-- generated:docs-toc -->', 1),
                      encoding='utf-8')
    found = [one for one in docs_lint(tmp_path) if one['kind'] == 'contents']
    assert len(found) == 1 and 'expected [1, 2, 3], found [1, 1, 2]' in found[0]['what']


def test_new_page_creates_the_readme_with_its_marker_when_missing(tmp_path):
    """--new creates the page and a docs/readme with the docs-toc marker when the readme is absent."""
    spot = docs_lint_new('rule', 'sample', tmp_path)
    readme = tmp_path / 'docs' / 'readme.md'
    assert Path(spot).is_file() and readme.is_file()
    text = readme.read_text(encoding='utf-8')
    assert '<!-- generated:docs-toc -->' in text
    assert '## 1. Rule' in text
    assert not [one for one in docs_lint(tmp_path) if one['kind'] == 'contents']


def test_search_rank_wins_for_its_own_phrases_and_loses_for_a_borrowed_one(tmp_path):
    """A page is in the first three docs results for its own phrases; a borrowed phrase stops."""
    docs_blocks_regenerate(tmp_path)
    owner = _write(tmp_path, 'docs/rule/owner.md',
                   _rule('owner', search='owner unique phrase, owner phrase two, owner phrase three'))
    for index in range(4):
        _write(tmp_path, f'docs/rule/aaa_{index}.md',
               _rule(f'aaa_{index}',
                     search='quux alpha beta, quux gamma delta, quux epsilon zeta'))
    losing = _write(tmp_path, 'docs/rule/zzz_losing.md',
                    _rule('losing', search='quux alpha beta, losing phrase two, losing phrase three'))
    rows = [one for one in docs_lint(tmp_path) if one['kind'] == 'search_rank']
    assert not any(one['file'] == str(owner.resolve()) for one in rows)
    assert any(one['file'] == str(losing.resolve()) and 'quux alpha beta' in one['what']
               for one in rows)


def test_search_rank_uses_only_the_checked_repository_docs(tmp_path):
    """The rank check passes when the page wins among the repository's own pages."""
    _write(tmp_path, 'docs/rule/unique.md', _rule('unique'))
    docs_blocks_regenerate(tmp_path)
    rows = [one for one in docs_lint(tmp_path) if one['kind'] == 'search_rank']
    assert rows == []


def test_sync_search_lines_name_docstring_and_code_change_phrases():
    """The module and the sync function carry the phrases people search for."""
    from clacoto.docs_ import docs_lint as docs_lint_module

    module_doc = docs_lint_module.__doc__ or ''
    sync_doc = docs_lint_module.docs_lint_sync.__doc__ or ''
    for phrase in ('sync documentation fingerprints after a docstring edit',
                   'refresh stale doc page hash after code change',
                   'docs page is stale fix it'):
        assert phrase in module_doc and phrase in sync_doc


def test_sync_accepts_several_pages_one_line_each_and_worst_exit(tmp_path, capsys):
    """--sync takes several pages, reports one line per page and exits with the worst code."""
    root = tmp_path / 'repo'
    for name, page in (('alpha', 'alpha_page'), ('beta', 'beta_page')):
        _write(root, f'src/demo_pkg/{name}_/{name}.py',
               _command_tool(name).replace(f'Documentation: {name}',
                                           f'Documentation: {page}'))
        _write(root, f'docs/tool/{page}.md', _tool(page))
    first = root / 'docs' / 'tool' / 'alpha_page.md'
    second = root / 'docs' / 'tool' / 'beta_page.md'

    code = _docs_lint_main(['--sync', str(first), str(second)])
    out = capsys.readouterr().out
    assert code == 0
    assert 'synced docs/tool/alpha_page.md' in out
    assert 'synced docs/tool/beta_page.md' in out
    assert 'pages: 2' in out

    result = docs_lint_sync([first, second])
    assert result['ok'] and result['total'] == 2 and result['code'] == 0
    assert [one['rel'] for one in result['pages']] == ['docs/tool/alpha_page.md',
                                                       'docs/tool/beta_page.md']

    missing = root / 'docs' / 'tool' / 'missing.md'
    code = _docs_lint_main(['--sync', str(first), str(missing)])
    out = capsys.readouterr().out
    assert code == 2
    assert 'synced docs/tool/alpha_page.md' in out
    assert 'skipped' in out and 'missing.md' in out


def test_sync_of_several_pages_names_the_refused_one(tmp_path, capsys, monkeypatch):
    """A page the sync refuses without naming it is still reported by its path, the rest are synced."""
    first, second = tmp_path / 'first.md', tmp_path / 'second.md'
    first.write_text('# First\n', encoding='utf-8')
    second.write_text('# Second\n', encoding='utf-8')
    answers = {first: {'ok': False, 'error': 'tool side changed'},
               second: {'ok': True, 'rel': 'docs/second.md', 'unverified': 0, 'written': True}}
    monkeypatch.setattr('clacoto.docs_.docs_lint.docs_tie_sync', lambda page, **_: answers[page])
    assert _docs_lint_main(['--sync', str(first), str(second)]) == 1
    out = capsys.readouterr().out
    assert f'skipped {first}: tool side changed' in out
    assert 'synced docs/second.md' in out


def test_sync_folder_writes_every_tool_page_and_marks_new_pairs(tmp_path):
    """--sync on a root writes blocks to tool pages with tools and prints one line per page."""
    root = tmp_path / 'repo'
    for name, page in (('alpha', 'alpha_page'), ('beta', 'beta_page')):
        _write(root, f'src/demo_pkg/{name}_/{name}.py',
               _command_tool(name).replace(f'Documentation: {name}',
                                           f'Documentation: {page}'))
        _write(root, f'docs/tool/{page}.md', _tool(page))
    code = _docs_lint_main(['--sync', str(root)])
    assert code == 0
    assert '<!-- docs_lint:synced' in (root / 'docs' / 'tool' / 'alpha_page.md').read_text(encoding='utf-8')
    assert '<!-- docs_lint:synced' in (root / 'docs' / 'tool' / 'beta_page.md').read_text(encoding='utf-8')


def test_sync_folder_skips_a_page_with_a_syntax_error_and_exits_one(tmp_path, capsys):
    """A syntax-error page is reported and skipped; the healthy page still gets its block."""
    root = tmp_path / 'repo'
    _write(root, 'src/demo_pkg/alpha_/alpha.py',
           _command_tool('alpha').replace('Documentation: alpha', 'Documentation: alpha_page'))
    _write(root, 'docs/tool/alpha_page.md', _tool('alpha_page'))
    _write(root, 'src/demo_pkg/bad_/bad.py',
           '"""Broken tool.\n\nSearch: broken tool.\nDocumentation: bad_page\n"""\n\n'
           'def bad(:\n')
    _write(root, 'docs/tool/bad_page.md', _tool('bad_page'))
    code = _docs_lint_main(['--sync', str(root)])
    out = capsys.readouterr().out
    assert code == 1
    assert 'skipped docs/tool/bad_page.md' in out
    assert 'pages: 2' in out and 'skipped: 1' in out
    assert '<!-- docs_lint:synced' in (root / 'docs' / 'tool' / 'alpha_page.md').read_text(encoding='utf-8')
    assert '<!-- docs_lint:synced' not in (root / 'docs' / 'tool' / 'bad_page.md').read_text(encoding='utf-8')


def test_plugin_package_docs_use_its_own_root_and_relative_siblings(tmp_path):
    """A plugin in a multi-plugin repository owns its docs and resolves siblings from its package."""
    repo = tmp_path / 'plugins'
    _write(repo, 'README.md', '# plugins\n')
    subprocess.run(['git', 'init', '-q', '-b', 'master'], cwd=str(repo), check=True)
    base = tmp_path / 'clacoto'
    _write(base, 'docs/rule/target.md', _rule('target'))
    _write(repo, 'alpha/pyproject.toml',
           '[project]\nname = "alpha"\nversion = "0.1.0"\n'
           '[[tool.clacoto.docs.siblings]]\n'
           'name = "clacoto"\n'
           'path = "../../clacoto"\n'
           'prefixes = ["clacoto", "clacoto-tools"]\n'
           'url = "https://github.com/vskuba/clacoto"\n')
    _write(repo, 'alpha/.claude-plugin/plugin.json',
           '{"name": "alpha", "version": "0.1.0"}\n')
    _write(repo, 'alpha/src/alpha.py', _command_tool('alpha'))
    _write(repo, 'alpha/docs/readme.md',
           '# Docs — index\n\n> Main point.\n\nSearch: docs index, find docs, page map\n')
    _write(repo, 'alpha/docs/tool/alpha.md', _tool('alpha'))
    source = _write(repo, 'alpha/docs/rule/source.md',
                    _rule('source', extra='\nSee `clacoto/docs/rule/target.md § 2`.\n'))
    docs_blocks_regenerate(repo / 'alpha')
    docs_lint_sync(repo / 'alpha')
    _write(repo, 'beta/pyproject.toml',
           '[project]\nname = "beta"\nversion = "0.1.0"\n')
    _write(repo, 'beta/.claude-plugin/plugin.json',
           '{"name": "beta", "version": "0.1.0"}\n')
    _write(repo, 'beta/docs/rule/broken.md',
           _rule('broken').replace('# Broken — a rule page', '# Broken'))

    assert _docs_lint_find_repo_root(repo / 'alpha') == (repo / 'alpha').resolve()
    assert _docs_lint_find_repo_root(repo / 'alpha' / 'src' / 'alpha.py') == \
        (repo / 'alpha').resolve()
    assert docs_lint(repo / 'alpha') == []
    assert not [one for one in docs_lint(source) if one['kind'].startswith('sibling_')]
    assert docs_lint(repo / 'beta')


def test_single_package_repository_root_and_docs_unchanged(tmp_path):
    """A repository holding one package still resolves to its root and checks its docs."""
    root = tmp_path / 'single'
    _write(root, 'pyproject.toml', '[project]\nname = "single"\nversion = "0.1.0"\n')
    _write(root, 'docs/readme.md',
           '# Docs — index\n\n> Main point.\n\nSearch: docs index, find docs, page map\n')
    _write(root, 'docs/rule/sample.md', _rule('sample'))
    docs_blocks_regenerate(root)

    assert _docs_lint_find_repo_root(root) == root.resolve()
    assert docs_lint(root) == []


def test_repo_root_answers_nested_pyproject_worktree_and_plugins(tmp_path):
    """Real git: nested pyproject never wins; worktree and both plugin marker shapes own their root."""
    repo = _real_repo(tmp_path, 'repo')
    _write(repo, '.clacoto/env.json', '{"vars": []}\n')
    _write(repo, 'backend/pyproject.toml', '[project]\nname = "backend"\n')
    _write(repo, 'backend/src/mod.py', 'x = 1\n')
    _commit(repo)

    assert _docs_lint_find_repo_root(repo / 'backend') == repo.resolve()
    worktree = tmp_path / 'worktree'
    _git(repo, 'worktree', 'add', '-q', '--detach', str(worktree))
    assert _docs_lint_find_repo_root(worktree / 'backend') == worktree.resolve()

    plugins = _real_repo(tmp_path, 'plugins')
    alpha = plugins / 'alpha'
    _write(alpha, '.claude-plugin/plugin.json', '{"name": "alpha", "version": "0.1.0"}\n')
    _write(alpha, 'pyproject.toml', '[project]\nname = "alpha"\n')
    _write(alpha, 'src/mod.py', 'x = 1\n')
    beta = plugins / 'beta'
    _write(beta, '.clacoto/env.json', '{"vars": []}\n')
    _write(beta, 'pyproject.toml', '[project]\nname = "beta"\n')
    _write(beta, 'src/mod.py', 'x = 1\n')
    _commit(plugins)

    assert _docs_lint_find_repo_root(alpha / 'src') == alpha.resolve()
    assert _docs_lint_find_repo_root(beta / 'src') == beta.resolve()


def test_sibling_links_check_local_checkout_page_anchor_and_section(tmp_path):
    """A configured sibling page, anchor and § reference are checked offline; dead ones stop."""
    root = tmp_path / 'repo'
    base = tmp_path / 'base'
    _write(root, 'pyproject.toml',
           '[[tool.clacoto.docs.siblings]]\n'
           'name = "clacoto"\n'
           'path = "../base"\n'
           'prefixes = ["clacoto", "clacoto-tools"]\n'
           'url = "https://github.com/vskuba/clacoto"\n')
    _write(base, 'docs/rule/target.md', _rule('target'))
    _write(base, 'clacoto-tools/docs/rule/tools_target.md', _rule('tools_target'))
    page = _write(root, 'docs/rule/source.md', _rule('source', extra='''
See `clacoto/docs/rule/target.md § 2`, `clacoto-tools/docs/rule/tools_target.md § 2`,
`docs/rule/target.md § 2` and
https://github.com/vskuba/clacoto/blob/master/docs/rule/target.md#2-why.
'''))

    found = [one for one in docs_lint(page) if one['kind'].startswith('sibling_')]
    assert found == []

    broken = _write(root, 'docs/rule/broken.md', _rule('broken', extra='''
See `clacoto/docs/rule/gone.md`, `clacoto/docs/rule/target.md#nope` and
`clacoto/docs/rule/target.md § 9`.
'''))
    rows = [one for one in docs_lint(broken) if one['kind'].startswith('sibling_')]
    kinds = {one['kind'] for one in rows}
    assert kinds == {'sibling_link', 'sibling_anchor'}
    assert sum(1 for one in rows if one['kind'] == 'sibling_link') == 1
    assert sum(1 for one in rows if one['kind'] == 'sibling_anchor') == 2
    assert all(one['level'] == 'stop' for one in rows)


def test_sibling_links_without_checkout_are_reported_not_checked(tmp_path):
    """A configured sibling with no local checkout is a visible look, never a silent pass."""
    root = tmp_path / 'repo'
    _write(root, 'pyproject.toml',
           '[[tool.clacoto.docs.siblings]]\n'
           'name = "clacoto"\n'
           'path = "../absent"\n'
           'url = "https://github.com/vskuba/clacoto"\n')
    page = _write(root, 'docs/rule/source.md', _rule('source', extra='''
See `clacoto/docs/rule/target.md` and
https://github.com/vskuba/clacoto/blob/master/docs/rule/target.md.
'''))

    report = docs_lint_report(page)
    rows = [one for one in report['findings'] if one['kind'] == 'sibling_unchecked']

    assert len(rows) == 2
    assert all(one['level'] == 'look' for one in rows)
    assert all('not checked' in one['what'] for one in rows)
    assert report['unchecked'] == 2
    text = docs_lint_format(report['findings'], full=False, meta=report)
    assert 'unchecked: 2' in text


def test_sibling_links_need_repository_configuration(tmp_path):
    """Without configuration a GitHub link to a known checkout is not treated as a sibling."""
    root = tmp_path / 'repo'
    page = _write(root, 'docs/rule/source.md', _rule('source', extra='''
See [target](https://github.com/vskuba/clacoto/blob/master/docs/rule/target.md).
'''))

    assert not [one for one in docs_lint(page) if one['kind'].startswith('sibling_')]


def test_sibling_configuration_errors_are_not_silent(tmp_path):
    """A malformed sibling configuration is a look finding in pyproject.toml."""
    root = tmp_path / 'repo'
    _write(root, 'pyproject.toml',
           '[tool.clacoto.docs]\nsiblings = "not a list"\n')
    page = _write(root, 'docs/rule/source.md', _rule('source'))

    rows = [one for one in docs_lint(page) if one['kind'] == 'sibling_unchecked']

    assert rows and all(one['level'] == 'look' for one in rows)
    assert rows[0]['file'].endswith('pyproject.toml')


def test_sibling_unresolved_bare_page_is_not_green(tmp_path):
    """A bare docs path absent locally and in every checkout is a visible look."""
    root = tmp_path / 'repo'
    base = tmp_path / 'base'
    _write(root, 'pyproject.toml',
           '[[tool.clacoto.docs.siblings]]\n'
           'name = "clacoto"\n'
           'path = "../base"\n')
    _write(base, 'docs/rule/target.md', _rule('target'))
    page = _write(root, 'docs/rule/source.md', _rule('source', extra='''
See `docs/rule/gone.md`.
'''))

    rows = [one for one in docs_lint(page) if one['kind'] == 'sibling_unchecked']

    assert len(rows) == 1
    assert rows[0]['level'] == 'look'
    assert 'neither local' in rows[0]['what']








def _pattern_rule(name: str) -> str:
    title = name.replace('_', ' ').title()
    return f"""# Pattern {title} — a pattern page

> Main point about pattern {name}.

Search: pattern {name} one, pattern {name} two, pattern {name} three

## 1. What it is for

What the pattern is for.

## 2. What counts as one

What counts as one.

## 3. Where it lives

Where it lives.

## 4. The shape

The shape.

## 5. The rules

The rules.

## 6. Exceptions

The exceptions.

## 7. Moving old ones

How to move old ones.
"""


def _write(root: Path, rel: str, text: str) -> Path:
    spot = root / rel
    spot.parent.mkdir(parents=True, exist_ok=True)
    spot.write_text(text, encoding='utf-8')
    return spot


def _for(page: Path) -> list:
    return [one for one in docs_lint(page) if one['file'] == str(page.resolve())]


def _rule(name: str, search: str = None, extra: str = '') -> str:
    phrases = search or f'{name} phrase one, {name} phrase two, {name} phrase three'
    title = name.replace('_', ' ').title()
    return f'''# {title} — a rule page

> Main point about {name}.

Search: {phrases}

## 1. The rule

Rule text for {name}.

## 2. Why

Reason text for {name}.

## 3. Example

❌ wrong {name}

✅ right {name}
{extra}'''


def _guide(name: str, command: str = '<the command>', extra: str = '') -> str:
    title = name.replace('_', ' ').title()
    return f'''# {title} — a guide page

> Main point about {name}.

Search: {name} phrase one, {name} phrase two, {name} phrase three

## 1. Before you start

<What must be true before the first step.>

## 2. Steps

1. Do the first step for {name}.

    ```bash
    {command}
    ```

2. Do the second step.

## 3. Check the result

<How to see that the job is done.>

## 4. If it fails

<What to do when a step fails.>
{extra}'''


def _tool(name: str, command: str = '<the command>') -> str:
    title = name.replace('_', ' ').title()
    return f'''# {title} — a tool page

> Main point about {name}.

Search: {name} phrase one, {name} phrase two, {name} phrase three

## 1. Purpose

<What {name} is for.>

## 2. Commands

<How to run it.>

```bash
{command}
```

## 3. How it works

<The order of calls and what it returns.>

## 4. Known problems

<Limits and traps.>
'''


def _reference(name: str) -> str:
    title = name.replace('_', ' ').title()
    return f'''# {title} — a reference page

> Main point about {name}.

Search: {name} phrase one, {name} phrase two, {name} phrase three

## 1. How to read the table

The first column names the entry and the second says what it means.

## 2. The table

| Name | Meaning |
|------|---------|
| {name} | a sample row |
'''


def _command_tool(name: str) -> str:
    return f'''"""A command tool: takes a note and prints it.

Search: {name} command, run {name}.
Documentation: {name}
"""
import argparse


def {name}_run(text: str) -> int:
    """Run {name} on one note text.

    Search: {name} run tool.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument('--json', action='store_true')
    return 0
'''
