"""Recipe save CLI tests: building the recipe, cross-checking with the search, the trusted-outcome write.

The test store is a temporary clacoto project (`.clacoto/` present): no test writes into live
projects. A saved recipe is a TRUSTED outcome record (2+ Do steps) in `.clacoto/memory/<intent>.json`;
the exit codes and the text the saver sees are checked. The candidate modes act through the cached
report of a temporary `HOME` — the buttons' path, where one id stands for everything the report showed.
"""
import json
import subprocess
import time

import pytest

import clacoto.tool_.recipe.tool_recipe_save as save_mod
import clacoto.tool_.recipe.tool_recipe_store as store_mod
from clacoto.tool_.outcome.outcome import outcome_intent_id
from clacoto.tool_.recipe.tool_recipe_save import TOOL_RECIPE_SAVE_SLUG_SPLIT, tool_recipe_save_main

RECIPE_ARGS = [
    '--task', 'сделать скриншот страницы',  # cyrillic-key: task
    '--step', 'снять скриншот=web_/web_shot.py:web_shot_capture',  # cyrillic-key: step
    '--step', 'отправить боту=telegram_/telegram_ask.py:telegram_ask_send',  # cyrillic-key: step
    '--why', 'hidden_step', '--why-text', 'скрытый шаг от поиска',  # cyrillic-key: why-text
]


@pytest.fixture(autouse=True)
def _own_answers(tmp_path, monkeypatch):
    """Every test has its own machine-wide answers: one test's "not needed" is no fact of another."""
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(tmp_path / 'answers' / 'decisions.json'))


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """A temporary clacoto project with two live layer-shaped tools; the cwd is its root."""
    tools = tmp_path / '.clacoto' / 'tools'
    _write(tools / 'web_/web_shot.py', '''
        def web_shot_capture(src, out):
            """Capture a page screenshot."""
        ''')
    _write(tools / 'telegram_/telegram_ask.py', '''
        def telegram_ask_send(text, chat):
            """Send a message to the bot."""
        ''')
    monkeypatch.delenv('TOOL_RECIPE_DIR', raising=False)
    monkeypatch.setattr(store_mod, '_ROOT_CACHE', None)
    monkeypatch.setattr(store_mod, '_VIEW_MODMAP_CACHE', {})
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_slug_splits_on_junk_and_lowercases():
    """The id slug: lowercase, `ё`→`е`, junk — a single `-`, an empty task — a placeholder."""
    assert TOOL_RECIPE_SAVE_SLUG_SPLIT.sub('-',
        'Сделать Скриншот Ё-страницы?!'.lower().replace('ё', 'е')).strip('-') \
        == 'сделать-скриншот-е-страницы'  # cyrillic-key: slug
    from clacoto.tool_.recipe.tool_recipe_save import _tool_recipe_slug
    assert _tool_recipe_slug('!!!') == 'recipe'


def test_save_cli_writes_trusted_outcome(tree, capsys):
    """Good arguments — a trusted outcome record in `.clacoto/memory/<intent>.json`, 2+ Do steps."""
    code = tool_recipe_save_main(RECIPE_ARGS + ['--root', _tools_root(tree)])
    assert code == 0
    out = capsys.readouterr().out
    assert 'Saved' in out and '.clacoto/memory/' in out  # the path is said out loud

    path = _memory(tree, 'сделать скриншот страницы')  # cyrillic-key: task
    assert path.exists()
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data['kind'] == 'tool' and len(data['do']) == 2
    assert data['outcome']                              # the English Outcome phrase
    # the legacy view rides as machine-local evidence: the slug id, the task, the exact fn refs
    intent = outcome_intent_id('сделать скриншот страницы')  # cyrillic-key: task
    local = json.loads((tree / '.clacoto' / 'memory' / 'local' / f'{intent}.json')
                       .read_text(encoding='utf-8'))
    assert local['recipe']['id'] == 'сделать-скриншот-страницы'  # cyrillic-key: slug
    assert local['recipe']['why'] == 'hidden_step'
    assert local['recipe']['steps'][0]['fn'] == 'web_/web_shot.py:web_shot_capture'


def test_save_cli_phrases_land_as_query_keys(tree):
    """`--phrase` is collected into the query keys of the outcome record (a query may be Russian)."""
    code = tool_recipe_save_main([
        '--task', 'send a page screenshot to the bot', '--phrase', 'скриншот в телеграм',  # cyrillic-key: phrase
        '--step', 'снять=web_/web_shot.py:web_shot_capture',  # cyrillic-key: step
        '--step', 'отправить=telegram_/telegram_ask.py:telegram_ask_send',  # cyrillic-key: step
        '--why', 'order', '--why-text', 'порядок важен', '--root', _tools_root(tree)])  # cyrillic-key: why-text
    assert code == 0
    data = json.loads(_memory(tree, 'send a page screenshot to the bot').read_text(encoding='utf-8'))
    assert 'скриншот в телеграм' in data['queries']  # cyrillic-key: phrase
    assert len(data['do']) == 2


def test_save_cli_refuses_step_missing_everywhere(tree, monkeypatch, capsys):
    """The step is in no root — a refusal with code 2 and a clear line; nothing is written."""
    _patch_probe(monkeypatch, [
        {'text': 'шаг', 'variants': ['шаг'],  # cyrillic-key: probe
         'found': [{'where': 'other_/other.py', 'name': 'other_fn'}]},
    ])
    code = tool_recipe_save_main([
        '--task', 'задача', '--step', 'шаг=b_/b.py:gone_fn',  # cyrillic-key: task step
        '--why', 'split', '--why-text', 'текст', '--root', _tools_root(tree)])  # cyrillic-key: why-text
    assert code == 2
    err = capsys.readouterr().err
    assert 'Step not found' in err and 'b_/b.py' in err
    assert not (tree / '.clacoto' / 'memory').exists()


def test_save_cli_duplicate_task_is_error(tree, capsys):
    """A second recipe with the same task — code 1 naming the intent; the record stays intact."""
    assert tool_recipe_save_main(RECIPE_ARGS + ['--root', _tools_root(tree)]) == 0
    path = _memory(tree, 'сделать скриншот страницы')  # cyrillic-key: task
    before = path.read_text(encoding='utf-8')
    assert tool_recipe_save_main(RECIPE_ARGS + ['--root', _tools_root(tree)]) == 1
    assert 'already exists' in capsys.readouterr().err
    assert path.read_text(encoding='utf-8') == before


def test_save_cli_single_step_is_refused(tree, capsys):
    """A recipe is a chain of 2+ tools: one step is not savable — code 1, nothing written."""
    code = tool_recipe_save_main([
        '--task', 'один шаг', '--step', 'снять=web_/web_shot.py:web_shot_capture',  # cyrillic-key: task step
        '--why', 'order', '--why-text', 'текст', '--root', _tools_root(tree)])  # cyrillic-key: why-text
    assert code == 1
    assert '2+' in capsys.readouterr().err
    assert not (tree / '.clacoto' / 'memory').exists()


def test_save_cli_broken_args_are_code_two(tree, capsys):
    """An empty `--task` and a broken `--step` — the arguments did not parse, code 2, nothing written."""
    assert tool_recipe_save_main(['--task', '   ', '--step', 'шаг=web.py:fn',  # cyrillic-key: step
                                  '--why', 'order', '--why-text', 'текст']) == 2  # cyrillic-key: why-text
    assert tool_recipe_save_main(['--task', 'задача', '--step', 'шаг без ссылки',  # cyrillic-key: task step
                                  '--why', 'order', '--why-text', 'текст']) == 2  # cyrillic-key: why-text
    assert 'empty' in capsys.readouterr().err
    assert not (tree / '.clacoto' / 'memory').exists()


def test_save_cli_requires_why(tree, capsys):
    """No `--why` — the manual save is not built: code 2 before any logic, nothing is written."""
    args = [a for a in RECIPE_ARGS if a != '--why']
    args.remove('hidden_step')
    assert tool_recipe_save_main(args + ['--root', _tools_root(tree)]) == 2
    assert '--why' in capsys.readouterr().err
    assert not (tree / '.clacoto' / 'memory').exists()


def test_save_cli_search_already_finds_refuses(tree, monkeypatch, capsys):
    """The search already outputs every function of the chain — a refusal, nothing is written."""
    _patch_probe(monkeypatch, [
        {'text': 'снять скриншот', 'variants': ['снять скриншот'],  # cyrillic-key: probe
         'found': [{'where': 'web_/web_shot.py', 'name': 'web_shot_capture'},
                   {'where': 'telegram_/telegram_ask.py', 'name': 'telegram_ask_send'}]},
    ])
    code = tool_recipe_save_main(RECIPE_ARGS + ['--root', _tools_root(tree)])
    assert code == 1
    assert 'already finds this chain — not saving' in capsys.readouterr().err
    assert not (tree / '.clacoto' / 'memory').exists()


def test_save_cli_force_overrides_search_check(tree, monkeypatch):
    """`--force` saves despite the cross-check with the search; the local evidence keeps `force: true`."""
    _patch_probe(monkeypatch, [
        {'text': 'снять скриншот', 'variants': ['снять скриншот'],  # cyrillic-key: probe
         'found': [{'where': 'web_/web_shot.py', 'name': 'web_shot_capture'},
                   {'where': 'telegram_/telegram_ask.py', 'name': 'telegram_ask_send'}]},
    ])
    code = tool_recipe_save_main(RECIPE_ARGS + ['--force', '--root', _tools_root(tree)])
    assert code == 0
    intent = outcome_intent_id('сделать скриншот страницы')  # cyrillic-key: task
    local = json.loads((tree / '.clacoto' / 'memory' / 'local' / f'{intent}.json')
                       .read_text(encoding='utf-8'))
    assert local['recipe']['force'] is True


# ── the candidate modes: the report's buttons act through one id ──


@pytest.fixture
def cand(tmp_path, monkeypatch):
    """A temporary home holding a cached v4 report of two candidates; a two-tool chain lives in a
    temporary git project, the other names a module that no longer exists."""
    home = tmp_path / 'home'
    (home / '.cache' / 'clacoto' / 'report').mkdir(parents=True)
    proj = tmp_path / 'proj'
    tools = proj / '.clacoto' / 'tools' / 'zzs_'
    tools.mkdir(parents=True)
    (tools / 'zzs_main.py').write_text(
        '"""The main tool."""\n'
        'def zzs_main():\n    """Do the thing."""\n'
        'if __name__ == "__main__":\n    zzs_main()\n', encoding='utf-8')
    (tools / 'zzs_go.py').write_text(
        '"""The go tool."""\n'
        'def zzs_go_fast():\n    """Go fast."""\n'
        'if __name__ == "__main__":\n    zzs_go_fast()\n', encoding='utf-8')
    subprocess.run(['git', 'init', '-q', str(proj)], check=True)
    live, gone = 'zzs_.zzs_main', 'gone_.gone_mod'
    chain = [live, 'zzs_.zzs_go fast']
    day = time.strftime('%Y-%m-%d')
    key = '|'.join(chain)
    model = {'version': 4, 'days': [day], 'sections': [{
        'id': 'recipes',
        'data': {day: {'proj': {'executed': {key: [6, 0, time.time()],
                                             gone: [7, 0, time.time()]}}}},
        'items': {'executed': {
            key: {'tools': chain, 'assembled': False, 'needs_manual': False,
                  'task': 'do the thing then go fast', 'project': 'proj', 'root': str(proj)},
            gone: {'tools': [gone], 'assembled': False, 'needs_manual': True,
                   'task': 'gone thing', 'project': 'proj', 'root': str(proj)}}}}]}
    (home / '.cache' / 'clacoto' / 'report' / 'stats.json').write_text(json.dumps(model),
                                                                       encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setattr(save_mod, '_tool_recipe_search_finds', lambda *a, **k: False)
    monkeypatch.setattr(store_mod, '_ROOT_CACHE', None)
    from clacoto.tool_.recipe.tool_recipe_candidates import tool_recipe_candidates_id
    return {'home': home, 'proj': proj, 'live': tool_recipe_candidates_id(chain),
            'dead': tool_recipe_candidates_id([gone]), 'task': 'do the thing then go fast'}


def test_candidate_save_by_id_writes_the_outcome(tmp_path, cand, capsys):
    """[Save] by id: a trusted outcome record lands in the chain project's store — 2+ Do steps,
    the resolved refs as local evidence; the answer is one JSON line."""
    assert tool_recipe_save_main(['--candidate', cand['live']]) == 0
    out = _json_out(capsys)
    intent = outcome_intent_id(cand['task'])
    assert out['ok'] and out['path'].endswith(f'{intent}.json')
    data = json.loads((cand['proj'] / '.clacoto' / 'memory' / f'{intent}.json')
                      .read_text(encoding='utf-8'))
    assert data['kind'] == 'tool' and len(data['do']) == 2   # a recipe is a chain of 2+ tools
    assert cand['task'] in data['queries']
    # the legacy view rides as local evidence: the candidate id, the resolved refs, the order reason
    local = json.loads((cand['proj'] / '.clacoto' / 'memory' / 'local' / f'{intent}.json')
                       .read_text(encoding='utf-8'))
    assert local['recipe']['id'] == 'cand-' + cand['live']
    assert local['recipe']['steps'][0]['fn'] == 'zzs_/zzs_main.py:zzs_main'
    assert local['recipe']['why'] == 'order' and 'executed 6 times' in local['recipe']['why_text']


def test_candidate_save_twice_says_exists(cand, capsys):
    """The task intent is the recipe key — the second [Save] cannot double the chain."""
    assert tool_recipe_save_main(['--candidate', cand['live']]) == 0
    capsys.readouterr()
    assert tool_recipe_save_main(['--candidate', cand['live']]) == 1
    out = _json_out(capsys)
    assert out['ok'] is False and 'already exists' in out['message']


def test_candidate_save_refuses_unresolvable_steps(cand, capsys):
    """A step ref that no longer resolves — nothing is saved, the JSON says so in words."""
    assert tool_recipe_save_main(['--candidate', cand['dead']]) == 1
    out = _json_out(capsys)
    assert out['ok'] is False and 'resolve' in out['message']
    assert not (cand['proj'] / '.clacoto' / 'memory').exists()


def test_candidate_id_shape_checked_before_anything(cand, capsys):
    """The id crosses the wire from a page: a malformed one is code 2 before the cache is read."""
    assert tool_recipe_save_main(['--candidate', 'rm -rf']) == 2
    assert _json_out(capsys)['ok'] is False
    assert tool_recipe_save_main(['--dismiss', 'ZZZZ']) == 2


def test_candidate_flags_do_not_mix_with_manual_args(cand):
    """`--candidate` carries everything itself; manual arguments beside it are a usage mistake."""
    assert tool_recipe_save_main(['--candidate', cand['live'], '--task', 'why-bother']) == 2


def test_candidate_save_without_a_cache_names_the_refresh(tmp_path, cand, capsys):
    """No cached report — exit 1, and the JSON points at the refresh instead of pretending empty."""
    (cand['home'] / '.cache' / 'clacoto' / 'report' / 'stats.json').unlink()
    assert tool_recipe_save_main(['--candidate', cand['live']]) == 1
    out = _json_out(capsys)
    assert out['ok'] is False and 'refresh' in out['message']


def test_dismiss_by_id_records_a_forget_mark(cand, capsys):
    """[Not needed]: a forget mark in the chain project's store, and the scan of the cache marks it."""
    assert tool_recipe_save_main(['--dismiss', cand['live']]) == 0
    out = _json_out(capsys)
    intent = outcome_intent_id(cand['task'])
    assert out['ok'] and out['path'].endswith(f'local/{intent}.json')
    from clacoto.tool_.recipe.tool_recipe_candidates import tool_recipe_candidates_scan
    assert tool_recipe_candidates_scan()[cand['live']]['dismissed'] is True


def test_dismiss_unknown_candidate_refuses_without_a_stray_mark(cand, capsys):
    """A candidate absent from the cache: the dismiss refuses (code 1, the refresh hint) — it does
    not write an empty-task forget mark into the current directory's store."""
    assert tool_recipe_save_main(['--dismiss', 'deadbeef0000']) == 1
    out = _json_out(capsys)
    assert out['ok'] is False and 'refresh' in out['message']
    assert not (cand['proj'] / '.clacoto' / 'memory' / 'local').exists()


def test_auto_saves_the_mature_ones_and_says_each(cand, capsys):
    """`--auto`: the resolvable chain is saved, the unresolvable one is named as skipped, the
    JSON summary counts both; a second run finds nothing left to save."""
    assert tool_recipe_save_main(['--auto']) == 0
    out = capsys.readouterr().out
    assert 'saved candidate ' + cand['live'] in out and 'skipped candidate ' + cand['dead'] in out
    summary = _last_json(out)
    assert summary['saved'] == [cand['live']] and summary['skipped'] == [cand['dead']]
    intent = outcome_intent_id(cand['task'])
    assert (cand['proj'] / '.clacoto' / 'memory' / f'{intent}.json').exists()


def test_auto_twice_saves_nothing_the_second_time(cand, capsys):
    """A repeated `--auto` over the same cache writes nothing new: the chain already lives in
    the store, so the candidate lands in skipped — a nightly rerun is harmless."""
    assert tool_recipe_save_main(['--auto']) == 0
    capsys.readouterr()
    assert tool_recipe_save_main(['--auto']) == 0
    assert _json_out(capsys)['saved'] == []


def test_courtesy_refresh_never_spawns_a_detached_child_under_a_probe(monkeypatch):
    """The save's courtesy report refresh obeys the spawn guards: under pytest/probe it does not
    fork. A detached refresher would outlive the run, keep the scope alive and stay charged to
    the suite's memory cgroup — the leak this guard closes. A person's prompt still refreshes."""
    import clacoto.clacoto.clacoto_stats_cache as cache
    spawned = []
    monkeypatch.setattr(cache, 'clacoto_stats_cache_spawn', lambda: spawned.append(1) or True)
    # the isolation plugin marks every test a probe; the pytest guard stands too
    monkeypatch.setenv('CLACOTO_USAGE_PROBE', '1')
    monkeypatch.setenv('PYTEST_CURRENT_TEST', 'node')
    save_mod._tool_recipe_refresh()
    assert spawned == []                                    # no detached child under a test/probe
    # lift both guards — a person's prompt releases the courtesy refresh
    monkeypatch.delenv('CLACOTO_USAGE_PROBE')
    monkeypatch.delenv('PYTEST_CURRENT_TEST')
    monkeypatch.delenv('CLACOTO_STATS_REFRESH', raising=False)
    save_mod._tool_recipe_refresh()
    assert spawned == [1]


def _json_out(capsys):
    """The last stdout line as JSON — the saver's answer line."""
    return _last_json(capsys.readouterr().out)


def _last_json(stdout: str) -> dict:
    lines = [line for line in stdout.splitlines() if line.startswith('{')]
    assert lines, f'no JSON line in output:\n{stdout}'
    return json.loads(lines[-1])


# ── implementation details ──

def _patch_probe(monkeypatch, steps):
    """Patch the cross-check with the search: `tool_find_steps` returns the given steps right away."""
    import clacoto.tool_.tool_find_steps as steps_mod
    monkeypatch.setattr(steps_mod, 'tool_find_steps',
                        lambda task, **kwargs: {'steps': steps})


def _write(path, text: str) -> None:
    """Write a file, creating the parents."""
    from pathlib import Path
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def _tools_root(tree):
    """The tool base the step refs are relative to — the `--root` of the cross-check."""
    return str(tree / '.clacoto' / 'tools')


def _memory(tree, task):
    """The trusted record path of a task in the project's memory store."""
    return tree / '.clacoto' / 'memory' / f'{outcome_intent_id(task)}.json'