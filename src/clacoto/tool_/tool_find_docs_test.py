"""Tests of the docs search: one shared scorer, project pages first, old pages and sections."""
import json
from pathlib import Path

from clacoto.tool_.tool_find_docs import (TOOL_FIND_DOCS_KIND, tool_find_docs,
                                          tool_find_docs_hint, tool_find_docs_journal,
                                          tool_find_docs_main, tool_find_docs_roots,
                                          tool_find_docs_text, tool_find_docs_page_line)


def test_docs_roots_project_first_then_layer_and_extensions(tmp_path):
    """Project pages are first; the layer and each extension appear once from their own place."""
    project, core, tools = _fixture(tmp_path)
    ext = tmp_path / 'ext'
    _page(ext / 'docs' / 'reference' / 'api.md', 'API reference', 'extension calls')
    (ext / 'pyproject.toml').write_text('[project]\nname = "acme-ext"\n', encoding='utf-8')
    rows = _roots(project, core, tools, [(ext / 'src', 'acme-ext')])
    assert [row['package'] for row in rows][:2] == ['acme', 'clacoto']
    assert [row['source'] for row in rows] == ['project', 'core', 'tools', 'extension']


def test_docs_search_uses_head_fields_and_section(tmp_path):
    """Title, explanation, main point, Search phrases and headings are indexed, the body is not."""
    project, core, tools = _fixture(tmp_path)
    roots = _roots(project, core, tools)
    found = tool_find_docs('rolling back deploy', roots=roots)
    assert found and found[0]['package'] == 'acme'
    assert found[0]['file'] == 'rule/deploy.md'
    assert found[0]['kind'] == 'rule'
    assert found[0]['section']['number'] == '4'
    assert found[0]['section']['title'] == 'Rolling back'
    text = tool_find_docs_text('rolling back deploy', found)
    assert 'acme  rule/deploy.md § 4 Rolling back' in text
    assert '%' in text and 'A deploy ships changes' in text
    # same file name in another package stays a separate row with its package
    labels = {(hit['package'], hit['file']) for hit in found}
    assert ('acme', 'rule/deploy.md') in labels and ('clacoto', 'rule/deploy.md') in labels
    # a word only in the body is not indexed
    assert tool_find_docs('bodyword', roots=roots) == []


def test_docs_old_page_and_folder_filter(tmp_path):
    """An old-location page without Search is found with empty kind; the folder filter excludes it."""
    project, core, tools = _fixture(tmp_path)
    roots = _roots(project, core, tools)
    found = tool_find_docs('legacy old location', roots=roots)
    assert found and found[0]['file'] == 'old.md' and found[0]['kind'] == ''
    assert tool_find_docs('deploy service', folder='rule', roots=roots)
    assert all(hit['kind'] == 'rule' for hit in tool_find_docs('deploy service', folder='rule', roots=roots))
    assert tool_find_docs('legacy old location', folder='rule', roots=roots) == []


def test_docs_hint_and_project_first(tmp_path):
    """A confident docs answer gives the closing line; the project page outranks the installed one."""
    project, core, tools = _fixture(tmp_path)
    roots = _roots(project, core, tools)
    found = tool_find_docs('how to roll out deploy changes', roots=roots)
    assert found[0]['package'] == 'acme'
    hint = tool_find_docs_hint('how to roll out deploy changes', project_base=project,
                               core_root=core / 'docs', tools_root=tools / 'docs', extensions=[])
    assert hint.startswith('📄 Docs: ') and '- cct find --docs "how to roll out deploy changes"' in hint
    assert tool_find_docs_hint('nothing here at all', project_base=project, core_root=core / 'docs',
                               tools_root=tools / 'docs', extensions=[]) == ''


def test_docs_journal_has_its_own_kind(tmp_path, monkeypatch, capsys):
    """A docs search prints, journals its own kind and does not enter tool find statistics."""
    from clacoto.tool_.tool_usage import tool_usage_load
    project, core, tools = _fixture(tmp_path)
    roots = _roots(project, core, tools)
    journal = tmp_path / 'usage.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(journal))
    found = tool_find_docs_main('rolling back deploy', roots=roots, project='acme')
    assert found and 'rule/deploy.md' in capsys.readouterr().out
    events = tool_usage_load(str(journal), 0, '')
    docs = [event for event in events if event.get('kind') == TOOL_FIND_DOCS_KIND]
    assert docs and docs[0]['query'] == 'rolling back deploy'
    assert docs[0]['hits'] and docs[0]['cwd']
    assert tool_find_docs_page_line('docs_lint').endswith('docs/tool/docs_lint.md')


def test_docs_cache_follows_a_home_moved_after_the_import(tmp_path, monkeypatch):
    """The cache is written under the home of the call, not under the one of the import."""
    monkeypatch.delenv('TOOL_CATALOG_CACHE', raising=False)
    monkeypatch.delenv('TOOL_FIND_CACHE_DIR', raising=False)
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    project, core, tools = _fixture(tmp_path)
    assert tool_find_docs('rolling back deploy', roots=_roots(project, core, tools))
    assert (tmp_path / 'home' / '.cache' / 'clacoto' / 'tool_find_docs.pickle').is_file()


def test_docs_cache_refreshes_when_a_page_changes(tmp_path, monkeypatch):
    """A changed page is reread on the next search; the disk cache is not stale."""
    monkeypatch.setenv('TOOL_FIND_CACHE_DIR', str(tmp_path / 'cache'))
    project, core, tools = _fixture(tmp_path)
    roots = _roots(project, core, tools)
    assert tool_find_docs('rolling back deploy', roots=roots)
    page = project / 'docs' / 'rule' / 'deploy.md'
    page.write_text(page.read_text(encoding='utf-8').replace(
        'how to roll out changes', 'fresh acme cacheword explanation'), encoding='utf-8')
    found = tool_find_docs('fresh acme cacheword', roots=roots)
    assert found and found[0]['file'] == 'rule/deploy.md'
    assert 'cacheword' in found[0]['about']


def _page(path: Path, title: str, about: str = '', summary: str = '',
          search: str = '', sections: tuple = (), body: str = ''):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f'# {title}' + (f' — {about}' if about else ''), '']
    if summary:
        lines += [f'> {summary}', '']
    if search:
        lines += [f'Search: {search}', '']
    for number, heading in sections:
        lines += [f'## {number} {heading}', '']
    if body:
        lines += [body, '']
    path.write_text('\n'.join(lines), encoding='utf-8')


def _fixture(tmp_path):
    project = tmp_path / 'acme'
    core = tmp_path / 'core'
    tools = tmp_path / 'tools'
    _page(project / 'docs' / 'rule' / 'deploy.md', 'Deploy the service',
          'how to roll out changes', 'A deploy ships changes to the service.',
          'deploy service, roll out changes', (('1', 'First steps'), ('4', 'Rolling back')))
    _page(project / 'docs' / 'old.md', 'Legacy page',
          body='The old location still works. bodyword lives only here.')
    (project / 'docs' / 'readme.md').write_text(
        '| File | Contents |\n|---|---|\n| `deploy.md` | old readme topic |\n', encoding='utf-8')
    _page(core / 'docs' / 'rule' / 'deploy.md', 'Deploy the layer',
          'how to roll out changes', 'The layer deploy ships changes.',
          'deploy service', (('2', 'Layer rolling back'),))
    _page(tools / 'docs' / 'guide' / 'usage.md', 'Usage guide',
          'how the tools are used', 'The guide main point.', 'tools usage guide',
          (('1', 'Start'),))
    return project, core, tools


def _roots(project, core, tools, extensions=()):
    return tool_find_docs_roots(project_base=project, core_root=core / 'docs',
                                tools_root=tools / 'docs', extensions=list(extensions))
