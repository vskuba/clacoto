"""CLI verdict tests: one confidence law, the hook's head line, JSON and the filtered map.

The three probe queries run against a fixture catalog (no real layer, no encoder): the output,
its `--json` companion and the weak/not-found forms all speak the same verdict. A fake encoder
keeps the recipe tests off the shared model.
"""
import json
import textwrap
from pathlib import Path

import pytest

import clacoto.tool_.tool_find as tf_module
import clacoto.tool_.tool_find_roots as roots_module
import clacoto.tool_.recipe.tool_recipe_search as recipe_search
import clacoto.tool_.recipe.tool_recipe_block as recipe_block
from clacoto.tool_.tool_find_verdict import (tool_find_verdict_choices,
                                            tool_find_verdict_head, tool_find_verdict_json,
                                            tool_find_verdict_tail)

PROBES = (
    'headless chrome screenshot of a page with console errors',
    'precheck',
    'send money to the moon',
)


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    """A fixture catalog with the three probe topics and strict isolated search settings."""
    base = tmp_path / 'fixture'
    _put(base / 'web_/web_tools.py', '''
        def web_drive_eval(page, script):
            """Execute JS on a loaded page of headless chrome and return console errors.

            Search: headless chrome page console errors evaluate script.
            """
        def web_shot_capture(page, out):
            """Render a page into PNG with headless chrome."""
            Search: headless chrome page screenshot capture.
            """
        def web_shot_browser():
            """The path to the headless chrome binary."""
    ''')
    _put(base / 'deploy_/deploy_precheck.py', '''
        def deploy_precheck_main(root):
            """What to check before a deploy: fast static checks in one command.

            Search: precheck.
            """
    ''')
    _put(base / 'pay_/pay.py', '''
        def telegram_stars_payment(update):
            """Parse the successful payment update and confirm the money."""
    ''')
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')
    monkeypatch.setenv('TOOL_RECIPE', '0')
    monkeypatch.setenv('TOOL_FIND_MEMORY', '0')
    monkeypatch.chdir(tmp_path)
    return base


@pytest.mark.parametrize('query', PROBES)
def test_three_probes_speak_one_verdict_and_json_carries_it(monkeypatch, catalog, capsys, query):
    """Each probe has one head verdict and one confidence; `--json` carries both, every row a percent."""
    text = _run_cli(monkeypatch, catalog, capsys, [query, '--probe'])
    payload = json.loads(_run_cli(monkeypatch, catalog, capsys, [query, '--probe', '--json']))

    assert payload['verdict'] in ('confident', 'weak', 'none')
    assert isinstance(payload['confidence'], (int, float))
    assert payload['results'] and all('confidence' in row for row in payload['results'])
    assert payload['query'] == query
    assert 'match quality' not in text and '(weight ' not in text
    head = next(line for line in text.splitlines() if line.startswith('Search: "'))
    assert head == tool_find_verdict_head(query, payload['results'], payload['verdict'])
    if payload['verdict'] == 'confident':
        assert '✓' in head
    elif payload['verdict'] == 'weak':
        assert '?' in head
        assert 'pick one of these and run it, or reply that none fits' in text
    else:
        assert 'not found ⚠ (closest:' in head
    for line in text.splitlines():
        if '🔧' in line:
            assert '%' in line and '(weight ' not in line


def test_candidate_weight_only_under_verbose(monkeypatch, catalog, capsys):
    """The normal candidate tail is confidence percent; `--verbose` adds the raw weight."""
    quiet = _run_cli(monkeypatch, catalog, capsys, ['precheck', '--probe'])
    loud = _run_cli(monkeypatch, catalog, capsys, ['precheck', '--probe', '--verbose'])

    assert '(weight ' not in quiet and '(weight ' in loud
    assert '%' in quiet and '%' in loud


def test_head_and_choices_are_the_hooks_words():
    """The three head forms and the weak instruction match the hook's vocabulary exactly."""
    confident = [{'kind': 'func', 'name': 'one', 'where': 'a.py', 'weight': 8.0,
                  'confidence': 92.0, 'coverage': 1.0}]
    weak = [{'kind': 'func', 'name': 'one', 'where': 'a.py', 'weight': 6.0,
             'confidence': 61.0, 'coverage': 1.0}]
    missing = [{'kind': 'func', 'name': 'closest', 'where': 'a.py', 'weight': 2.0,
                'confidence': 21.0, 'coverage': 1.0}]

    assert tool_find_verdict_head('q', confident, 'confident') == 'Search: "q" → one ✓ (92%)'
    assert tool_find_verdict_head('q', weak, 'weak') == 'Search: "q" → one ? (61%)'
    assert tool_find_verdict_head('q', missing, 'none') == \
        'Search: "q" → not found ⚠ (closest: closest 21%)'
    assert tool_find_verdict_head('q', [], 'none') == 'Search: "q" — nothing found'
    choices = tool_find_verdict_choices('q', weak, 'weak')
    assert choices and choices[-1] == '  pick one of these and run it, or reply that none fits'
    assert tool_find_verdict_choices('q', missing, 'none') == []
    assert tool_find_verdict_tail(confident[0]) == '  (92%)'
    assert tool_find_verdict_tail(confident[0], verbose=True) == '  (92%)  (weight 8.0)'
    payload = json.loads(tool_find_verdict_json('q', weak, 'weak'))
    assert payload['verdict'] == 'weak' and payload['confidence'] == 61.0


def test_recipes_relevant_live_and_at_most_two(monkeypatch, tmp_path):
    """Only confidence-qualified, wholly-live recipes show, at most two, with the fake encoder."""
    root = tmp_path / 'proj'
    _put(root / 'web_/web_tools.py', 'def web_shot_capture(src, out): pass\n')
    lines = [
        _recipe('shot-one', 'take a screenshot'),
        _recipe('shot-two', 'take a screenshot of a page'),
        _recipe('shot-three', 'take a screenshot and send'),
        _recipe('shot-dead', 'take a screenshot from a vanished file', dead=True),
        _recipe('mysql', 'query mysql and dump a file'),
    ]
    _put(root / '.recipe' / 'web_.jsonl',
         '\n'.join(json.dumps(row) for row in lines) + '\n')
    monkeypatch.setenv('TOOL_RECIPE_DIR', str(root / '.recipe'))
    monkeypatch.setattr(roots_module, 'TOOL_CATALOG_ROOT', root)
    monkeypatch.setattr(recipe_search, 'TOOL_RECIPE_SEMANTIC_CACHE', tmp_path / 'recipes.npz')

    block, top = recipe_block.tool_recipe_block_show('screenshot', roots=[root], encoder=_encoder)

    assert block.count('℞ ') == 2 and top and top['id'].startswith('shot-')
    assert 'shot-dead' not in block and 'mysql' not in block


def test_map_skips_test_modules_and_non_namespace_files(tmp_path, monkeypatch):
    """The namespace map lists real namespace directories only — no test modules, no loose files."""
    from clacoto.tool_ import tool_find_roots as roots_mod
    monkeypatch.setattr('clacoto.clacoto.clacoto_versions.clacoto_tools_state',
                        lambda: {'source': 'missing', 'version': ''})
    monkeypatch.setattr(roots_mod, 'tool_collections', lambda: [])
    roots_mod.tool_find_roots_tools_layer.cache_clear()
    base = tmp_path / 'core'
    _put(base / 'ns_/ns_tool.py', 'def ns_tool(x):\n    """A tool."""\n')
    _put(base / 'ns_/ns_tool_test.py', 'def ns_tool_test(x):\n    """A test."""\n')
    _put(base / 'ns_/test_ns.py', 'def test_ns(x):\n    """A test."""\n')
    _put(base / 'loose_tool.py', 'def loose_tool(x):\n    """Not in a namespace."""\n')
    _put(base / 'hooks/loose_hook.py', 'def loose_hook(x):\n    """Not in a namespace."""\n')

    try:
        chart = tf_module.tool_find_map(root=base)

        assert chart['namespaces'] == [('ns_', 1, 0)]
    finally:
        roots_mod.tool_find_roots_tools_layer.cache_clear()


def _run_cli(monkeypatch, catalog, capsys, argv):
    """Run `tool_find_main` on the fixture catalog only: no real layer, no model, no journal."""
    bases, _skipped = tf_module._roots([catalog], root=catalog)
    base = next(item for item in bases if Path(item['base']) == catalog.resolve())
    monkeypatch.setattr(tf_module, '_roots', lambda extra=None, root=None: ([base], []))
    monkeypatch.setattr(tf_module, 'tool_find_semantic_hits', lambda *a, **k: [])
    monkeypatch.setattr(tf_module, 'tool_find_map', lambda *a, **k: {
        'roots': [{'tag': 'fixture', 'namespaces': []}], 'namespaces': [], 'topics': []})
    tf_module.tool_find_main(argv)
    return capsys.readouterr().out


def _recipe(rid, task, dead=False):
    fn = 'web_/web_tools.py:web_shot_capture' if not dead else 'web_/gone.py:gone_capture'
    return {'id': rid, 'task': task, 'phrases': [], 'steps': [
        {'text': 'take a screenshot', 'fn': fn}], 'why': 'split', 'why_text': 'two steps'}


def _encoder(texts):
    """The fake encoder: every text shares one vector, so the semantic list never invents relevance."""
    return [[1.0, 0.0] for _ in texts]


def _put(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = textwrap.dedent(body)
    path.write_text(text, encoding='utf-8')
    return path
