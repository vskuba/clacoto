"""Tests of the project search base: delegation, gluing, fallback, header (no network).

The shared layer is substituted: `tool_find` in the base module is replaced by a fixture so the
inventory of four hundred files does not take part in the gluing check — here we check what the
base does with its result. A live call remains where the base is responsible for the format whole:
the `Search roots:` header is compared with `tool_find`'s own output.
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from clacoto.tool_.tool_find import TOOL_FIND_LIMIT, TOOL_FIND_ROOTS_ENV, tool_find_text
from clacoto.tool_.tool_find_project import ToolFindProject, tool_find_project_main
import clacoto.tool_.tool_find_project as base_module
import clacoto.tool_.tool_find_journal as journal_module
import clacoto.tool_.tool_find_steps as steps_module
import clacoto.tool_.tool_usage as usage_module

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def project(tmp_path):
    """A project root `proj/src` with the namespaces `ci_` and `db_` and `bin/app` beside it."""
    base = tmp_path / 'proj'
    _write(base / 'src/ci_/acme_ci_which.py', '''
        def acme_ci_which(repo):
            """Show which CI builds this repository."""
    ''')
    _write(base / 'src/db_/db_query.py', '''
        def db_query(sql):
            """One-off database query."""
    ''')
    _write(base / 'bin/app', '#!/bin/sh\n')
    (base / '.git').mkdir()
    return base / 'src'


def test_base_requires_roots_only_and_names_the_common_entry():
    """The only required thing of an heir is `roots()`; the entry name is common to all projects."""
    assert ToolFindProject.__abstractmethods__ == frozenset({'roots'})

    with pytest.raises(TypeError):
        ToolFindProject()

    class One(ToolFindProject):
        def roots(self):
            return []

    assert One().entry() == 'cct find'


def test_default_runner_is_the_common_entry():
    """A class that did not override `entry()` calls the found `cct <module>`."""
    class Plain(ToolFindProject):
        def roots(self):
            return []

    assert Plain()._runner() == 'cct'


def test_journal_label_prefers_project_name(monkeypatch):
    """The journal label: `CLACOTO_NAME` outranks the entry name — a common bin does not hide the project."""
    import clacoto.tool_.tool_usage as usage
    logged = []
    monkeypatch.setattr(usage, 'tool_usage_log', lambda *a, **k: logged.append(a))
    monkeypatch.setenv('CLACOTO_NAME', 'sferum')
    _Finder([])._log('query', [])
    monkeypatch.delenv('CLACOTO_NAME')
    _Finder([])._log('query', [])

    assert logged[0][1] == 'sferum'
    assert logged[1][1] == 'proj'          # the old way: the basename of `bin/proj find`


def test_a_search_that_found_nothing_writes_its_nearest_tools_with_percents(monkeypatch):
    """Nothing was offered, so `offered` is empty; `closest` names the nearest tools, each with its percent."""
    import clacoto.tool_.tool_usage as usage
    logged = []
    monkeypatch.setattr(usage, 'tool_usage_log', lambda *a, **k: logged.append(k))
    far = [{'kind': 'tool', 'name': name, 'module': name, 'weight': 1.0, 'coverage': 0.1, 'confidence': percent,
            'perfect_weight': 10.0} for name, percent in (('docx_.docx_toc', 21.42), ('web_.web_probe', 9.0))]
    _Finder([])._log('write css for a page table', far)

    assert logged[0]['verdict'] == 'none' and logged[0]['offered'] == []
    assert [percent for _tool, percent in logged[0]['closest']] == [21.4, 9.0]


def test_defaults_are_empty_and_limit_is_shared_one():
    """`docs()` and `local()` are empty by default, the base's `limit` is shared with `tool_find`."""
    finder = _Finder([])

    assert finder.docs() == []
    assert finder.local('anything', TOOL_FIND_LIMIT) == []
    assert finder.limit == TOOL_FIND_LIMIT


def test_project_roots_go_to_shared_search_as_roots(project, monkeypatch):
    """Its own roots are the `roots` of the common `tool_find`, not a separate local reranker."""
    calls = _layer(monkeypatch, [])

    _Finder([project]).search('which repository')

    assert calls['roots'] == [str(project)]
    assert calls['query'] == 'which repository'


def test_local_rows_join_the_ranked_list_by_weight(project, monkeypatch):
    """An own finding is a row like the rest: the scored module whose docstring answers the query
    stands above a shared row that only brushes it, and the whole list is one weight order."""
    _layer(monkeypatch, [_shared('ns_thing', 'ns_/ns_thing.py')])
    mine = dict(_mine('queue_unstick', project / 'queue_/queue_unstick.py'),
                summary='Unstick a hung queue')

    hits = _Finder([project], [mine]).search('hung queue')

    assert [hit['name'] for hit in hits] == ['queue_unstick', 'ns_thing']
    assert hits[0]['kind'] == 'module' and hits[0]['local'] is True
    weights = [hit['weight'] for hit in hits]
    assert weights == sorted(weights, reverse=True)


def test_page_screenshot_ranks_the_tools_above_the_unrelated_module(project, monkeypatch):
    """The bug of the 'acme-service-ai' project, kept by hand: the local index saw `deposit_page` (its
    docstring shares a word with the query), the old glue force-placed it above the real
    screenshot tools of the layer. Scored by the same scorer the module weighs little — and the
    tools that answer the query stand first, the module below them, with its own weight."""
    _layer(monkeypatch, [_shared('web_shot_capture', 'browser_/web_shot.py', weight=12.9),
                         _shared('browser_capture_shot', 'browser_/browser_capture.py', weight=13.3)])
    mine = dict(_mine('deposit_page', project / 'banking_/deposit_page.py'),
                summary='Screen of the deposit page')

    hits = _Finder([project], [mine]).search('page screenshot')

    assert [hit['name'] for hit in hits] == ['browser_capture_shot', 'web_shot_capture', 'deposit_page']
    assert hits[0]['weight'] > hits[2]['weight'] < hits[1]['weight']
    assert hits[2]['kind'] == 'module' and hits[2]['local'] is True  # shown as a row, not as a verdict


def test_local_hit_already_in_shared_output_is_not_repeated(project, monkeypatch):
    """A module the shared layer showed does not surface again in its own block."""
    _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])
    mine = _mine('db_query', project / 'db_/db_query.py')

    hits = _Finder([project], [mine]).search('one-off database query')

    assert [hit['name'] for hit in hits] == ['db_query']


def test_module_row_hands_its_weight_to_the_function_it_names(project, monkeypatch):
    """The module row the layer showed deep in its list is a pointer, not a second voice: it neither
    force-sinks nor takes a place of its own under the file's name — where the module stands in the
    list, the pointer's number rides onto the module's best function, which buys the place."""
    shared = [_shared('ns_heavy', 'ns_/ns_heavy.py', weight=16.0),
              _shared('db_helper', 'db_/db_query.py', weight=5.0)]
    _layer(monkeypatch, shared)
    mine = _mine('db_query', project / 'db_/db_query.py')

    hits = _Finder([project], [mine]).search('разовый запрос к базе')  # cyrillic-key: Russian query phrase — test data

    assert [hit['name'] for hit in hits] == ['ns_heavy', 'db_helper']
    assert hits[1]['kind'] == 'func'                    # the instrument stands, never the address
    assert hits[1]['weight'] > 5.0                      # the pointer's number rides on its function
    assert hits[1]['weight'] < 16.0                     # and buys the place below the layer's top


def test_module_row_yields_to_its_shared_function_unless_louder(project, monkeypatch):
    """Two rows about one module settle by weight, not by block: the quieter pointer is a repeat of
    its shown function and drops; the louder one does not take a place of its own — it lifts the
    function it points at."""
    _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py', weight=6.0)])
    quieter = _mine('db_export', project / 'db_/db_query.py')

    hits = _Finder([project], [quieter]).search('one-off database query')

    assert [hit['name'] for hit in hits] == ['db_query']  # the module is already shown — the quieter row is its repeat

    _layer(monkeypatch, [_shared('db_helper', 'db_/db_query.py', weight=5.0)])
    louder = _mine('db_query', project / 'db_/db_query.py')

    hits = _Finder([project], [louder]).search('разовый запрос к базе')  # cyrillic-key: Russian query phrase — test data

    assert [hit['name'] for hit in hits] == ['db_helper']  # 5.4 against 5.0 — the pointer lifts its function
    assert hits[0]['weight'] > 5.0


def test_local_hit_of_shared_module_named_by_dotted_module_is_not_repeated(project, monkeypatch):
    """An own record with the dotted `module` name is recognized as the same module, not a new one."""
    _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])
    mine = {'name': 'db_query', 'module': 'db_.db_query', 'summary': 'Query', 'score': 4.0}

    hits = _Finder([project], [mine]).search('one-off database query')

    assert [hit['name'] for hit in hits] == ['db_query']


def test_shared_rows_are_never_dropped_by_a_local_row(project, monkeypatch):
    """The pointer law works one way: the module's row lifts its function, the shared list
    never loses a row — even when the pointer stands louder than every function of its module."""
    _layer(monkeypatch, [_shared('db_helper', 'db_/db_query.py', weight=5.0),
                         _shared('ns_a', 'ns_/ns_a.py')])
    mine = _mine('db_query', project / 'db_/db_query.py')

    hits = _Finder([project], [mine]).search('разовый запрос к базе')  # cyrillic-key: Russian query phrase — test data

    assert [hit['name'] for hit in hits] == ['db_helper', 'ns_a']
    assert hits[0]['weight'] > 5.0                       # the module row lifted its function — no row died


def test_pointer_over_a_counting_function_names_the_instrument_not_the_file(project, monkeypatch):
    """The shape of the dead-letter regression (the consumer bench, 2026-12-18): a module docstring
    aggregates the words of the functions inside, so its row outweighs every one of them and, named
    after the file, buries the counted tool the person came for. The pointer law: the function the
    pointer names stands in its place, carrying the pointer's number."""
    _layer(monkeypatch, [_shared('queue_stats', 'queue_/queue_.py', weight=12.8),
                         _shared('queue_peek', 'queue_/queue_.py', weight=9.0)])
    mine = dict(_mine('queue_', project / 'queue_/queue_.py'),
                summary='How many messages are in the queue, dead letter queue depth')

    hits = _Finder([project], [mine]).search('how many messages are in the dead letter queue')

    assert [hit['name'] for hit in hits] == ['queue_stats', 'queue_peek']
    assert hits[0]['kind'] == 'func' and hits[0]['weight'] > 12.8  # the counted tool, raised by the pointer


def test_chain_step_is_not_steered_by_a_module_below_the_fold(project, monkeypatch, capsys):
    """The shape of the report-check regression (the consumer bench, 2026-12-18): the step's wording
    misses the module's functions — they sit below the step's short list — and the pointer, louder
    than the shown rows, would head the step under the file's name. The pointer law: borrowed weight
    does not carry a tool into a contest it loses on its own words — the step takes what the list
    shows, the address never stands in it."""
    _layer_by(monkeypatch, {'open the summary': [_shared('ns_open', 'ns_/ns_open.py', weight=9.0)],
                            'check the report before publishing':
                                [_shared('layer_answer', 'ns_/ns_answer.py', weight=11.0),
                                 _shared('ns_b', 'ns_/ns_b.py', weight=10.0),
                                 _shared('ns_c', 'ns_/ns_c.py', weight=9.0),
                                 _shared('ns_d', 'ns_/ns_d.py', weight=8.0),
                                 _shared('ns_e', 'ns_/ns_e.py', weight=7.0),
                                 _shared('deep_verify', 'report_/report_check.py', weight=4.0)]})
    _offline_affinity(monkeypatch)
    mine = dict(_mine('report_check', project / 'report_/report_check.py'),
                summary='Check the report before publishing')

    class Local(_Finder):
        def local(self, query, limit):
            return [mine] if 'publishing' in query else []

    Local([project]).main(['open', 'the', 'summary;', 'check', 'the', 'report', 'before', 'publishing'])

    out = capsys.readouterr().out
    assert '→ layer_answer' in out                            # the step — the shown answer, by weight
    assert '→ report_check' not in out                       # the pointer never heads a step
    assert ':report_check' not in out                        # its module's tool stays below the fold, unraised


def test_local_hit_without_a_word_of_the_query_leaves_the_list(project, monkeypatch):
    """An own finding with no word of the query in it weighs nothing and leaves the list on its
    own — no local threshold filters it, the shared scorer simply has nothing to give it."""
    _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])
    mine = _mine('telegram_send_file', project / 'telegram_/telegram_send.py')

    hits = _Finder([project], [mine]).search('one-off database query')

    assert [hit['name'] for hit in hits] == ['db_query']
    assert all('local' not in hit for hit in hits)


def test_local_noise_hit_sinks_below_the_shared_answer(project, monkeypatch):
    """A local module sharing one stray word with a long query weighs next to nothing: the coverage
    floor is gone — the noise is not filtered out, it simply lands below the shared answer, with
    its honest weight in the line."""
    _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])
    noisy = _mine('confluence_apm', project / 'wiki_/confluence_apm.py')

    hits = _Finder([project], [noisy]).search('resolve git merge conflict markers take one side')

    assert [hit['name'] for hit in hits] == ['db_query', 'confluence_apm']
    assert hits[1]['weight'] < 1.0                      # noise weighs less than a single name hit


def test_show_speaks_the_hook_verdict_on_a_weak_query(project, monkeypatch):
    """An irrelevant query answered by fragment matches gets the hook's weak verdict: `?`, the
    numbered choices and the instruction — never the old second `match quality` number."""
    _layer(monkeypatch, [dict(_shared('confluence_apm', 'wiki_/confluence_apm.py', weight=4.95), coverage=0.31)])

    finder = _Finder([project])
    text = finder.show(finder.search('resolve git merge conflict markers'))

    assert 'Search: "resolve git merge conflict markers" → confluence_apm ? (100%)' in text
    assert 'pick one of these and run it, or reply that none fits' in text
    assert 'match quality' not in text and 'No fitting tool found' not in text


def test_cli_flat_journal_records_the_weak_verdict(project, monkeypatch, tmp_path):
    """The flat search of the project entry writes the weak verdict into the show journal: the hook
    will show the miss, not a success check."""
    monkeypatch.setenv(journal_module.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path / 'recipes.jsonl'))
    monkeypatch.delenv(usage_module.TOOL_USAGE_PROBE_ENV, raising=False)
    _layer(monkeypatch, [dict(_shared('confluence_apm', 'wiki_/confluence_apm.py', weight=4.95), coverage=0.31)])

    _Finder([project]).main(['resolve', 'merge', 'conflict', 'markers'])

    record, = journal_module.tool_find_journal_load(tmp_path / 'recipes.jsonl')

    assert record['kind'] == journal_module.TOOL_FIND_JOURNAL_KIND_FLAT
    assert record['steps'][0]['weak'] is True


def test_local_fragment_hit_is_not_checked_it_just_weighs_less(project, monkeypatch):
    """There is no containment check any more: a short token inside a longer word buys the module a
    small real weight, and the weight alone decides the place in the list — under the strong shared
    match, not forced above it and not filtered out by a kinship ban."""
    _layer(monkeypatch, [_shared('board_line', 'ci_/board_line.py', weight=7.55)])
    frag = _mine('dashboard', project / 'dash_/dashboard.py')

    hits = _Finder([project], [frag]).search('show the board line')

    assert [hit['name'] for hit in hits] == ['board_line', 'dashboard']
    assert hits[1]['weight'] < hits[0]['weight']


def test_every_scoring_local_row_joins_the_list(project, monkeypatch):
    """There is no cap on the own block: every row the scorer gave a weight to is in the list —
    three rows out of three, and a fourth with no word of the query stays out by its zero weight."""
    _layer(monkeypatch, [])
    mine = [dict(_mine('queue_unstick', project / 'queue_/queue_unstick.py'), summary='Unstick a hung queue'),
            dict(_mine('queue_stick', project / 'queue_/queue_stick.py'), summary='Stick a hung queue'),
            _mine('telegram_send_file', project / 'telegram_/telegram_send.py')]

    hits = _Finder([project], mine).search('hung queue')

    assert [hit['name'] for hit in hits] == ['queue_stick', 'queue_unstick']  # equal weights — the path orders
    assert all(hit['weight'] > 0 for hit in hits)


def test_fallback_to_local_index_when_shared_search_raises(project, monkeypatch, capsys):
    """Without the shared layer the search does not break: the local index remains — every row with
    its own number (the index's score stands in where the corpus scorer could not run) — and the
    person is warned."""
    def boom(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        raise RuntimeError('no Clacoto')

    monkeypatch.setattr(base_module, 'tool_find', boom)
    weak = dict(_mine('acme_ci_which', project / 'ci_/acme_ci_which.py'), score=0.5)
    finder = _Finder([project], [weak])

    hits = finder.search('which repository')

    assert [hit['name'] for hit in hits] == ['acme_ci_which']
    assert hits[0]['weight'] == 0.5                      # nothing to divide among the weak — the row still prints
    assert 'shared search did not answer' in capsys.readouterr().err
    assert 'local index' in finder.show(hits)


def test_show_explains_fallback_even_when_local_index_silent(project, monkeypatch, capsys):
    """An empty output because of a dead shared layer does not look like a successful answer."""
    def boom(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        raise RuntimeError('no Clacoto')

    monkeypatch.setattr(base_module, 'tool_find', boom)
    finder = _Finder([project])

    text = finder.show(finder.search('which repository'))

    assert 'shared search did not answer' in text
    assert 'nothing to search with' in text
    capsys.readouterr()  # the reason lives in the output, stderr has nothing to do with it here


def test_show_header_is_the_line_the_shared_cli_prints(project):
    """The `Search roots:` header is `tool_find`'s own line; the test does not tolerate a second format."""
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto.tool_.tool_find', '--root', 'src', 'which repository'],
        # A clean environment without PYTEST_CURRENT_TEST — we switch the statistics journal off explicitly,
        # otherwise the subprocess writes the search into the real `~/.cache/tool_usage`. The heavy
        # semantic/recipe/memory subsystems stay off: the test compares the lexical header line only,
        # and the minimal-env child must not load the bge-m3 encoder from the real home's model cache.
        # HOME is carried explicitly: an env-less child falls back to the pwd home and would then
        # discover the machine's installed extensions (the search's plugin floors are machine-wide),
        # while the test process runs under the isolation plugin's clean HOME — the two must agree.
        cwd=project.parent, env={'PYTHONPATH': str(REPO), 'TOOL_USAGE_OFF': '1',
                                 'TOOL_FIND_SEMANTIC': '0', 'TOOL_RECIPE': '0', 'TOOL_FIND_MEMORY': '0',
                                 'HOME': str(Path.home()),
                                 'CLAUDE_CONFIG_DIR': os.environ.get('CLAUDE_CONFIG_DIR', '')},
        capture_output=True, text=True, timeout=120)

    assert proc.returncode == 0, proc.stderr
    finder = _Finder([project])
    assert finder.show(finder.search('which repository')).splitlines()[0] \
        == proc.stdout.splitlines()[0]
    assert '[proj/src]' in proc.stdout.splitlines()[0]


def test_show_holds_shared_hits_as_shared_search_prints_them(project, monkeypatch):
    """The delegated output lands in the line in `tool_find`'s letters, not a retelling."""
    shared = [_shared('db_query', 'db_/db_query.py', weight=6.0)]
    _layer(monkeypatch, shared)
    finder = _Finder([project])

    text = finder.show(finder.search('one-off database query'))

    assert tool_find_text(shared) in text
    assert 'Tool db_query' in text


def test_cli_passes_words_and_limit_to_shared_search(project, monkeypatch, capsys):
    """`--limit` and the query words reach the shared layer once and without loss; the fetch
    itself takes the common window — the pointer law judges a module on the whole ranking,
    the list prints the asked few (`_halves`)."""
    calls = _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])

    _Finder([project]).main(['one-off', 'query', '--limit', '2'])

    out = capsys.readouterr().out
    assert 'db_/db_query.py:db_query' in out
    assert 'Search roots:' in out
    assert calls['query'] == 'one-off query' and calls['limit'] == TOOL_FIND_LIMIT  # fetch wide, print narrow


def test_cli_flat_skips_semantic_and_hints_on_strong_card(project, monkeypatch, capsys):
    """Confident lexicon: the project entry does not call the top-up — instead of a block, one hint line."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    _layer(monkeypatch, [_shared(f'db_q{n}', f'db_/db_{n}.py', weight=30.0 - n) for n in range(5)])
    asked = []
    monkeypatch.setattr(base_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    _Finder([project]).main(['one-off', 'query'])

    out = capsys.readouterr().out
    assert asked == [] and 'by meaning — `--sem`' in out


def test_cli_flat_sem_flag_forces_semantic(project, monkeypatch, capsys):
    """`--sem` is an explicit call: the top-up is called even on confident lexicon, the hint is not printed."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    _layer(monkeypatch, [_shared(f'db_q{n}', f'db_/db_{n}.py', weight=30.0 - n) for n in range(5)])
    asked = []
    monkeypatch.setattr(base_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    _Finder([project]).main(['one-off', 'query', '--sem'])

    out = capsys.readouterr().out
    assert len(asked) == 1 and 'by meaning' not in out


def test_cli_chain_sem_flag_reaches_steps(project, monkeypatch, capsys):
    """`--sem` reaches the chain steps: the top-up is called on each, although the steps' lexicon is correct."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    strong = [_shared('db_query', 'db_/db_query.py', weight=6.0)]
    _layer_by(monkeypatch, {'разовый запрос к базе': strong * 3, 'какой CI собирает': strong * 3})  # cyrillic-key: Russian query phrases — test data for the Russian search
    _offline_affinity(monkeypatch)
    asked = []
    monkeypatch.setattr(steps_module, 'tool_find_semantic_hits', lambda *a, **k: asked.append(1) or [])

    _Finder([project]).main(['разовый', 'запрос', 'к', 'базе', 'потом', 'какой', 'CI', 'собирает',  # cyrillic-key: tool_find_steps chain — handled elsewhere
                             '--sem'])

    out = capsys.readouterr().out
    assert 'Chain of 2 steps' in out and len(asked) == 2 and 'by meaning' not in out


def test_cli_without_words_is_usage_with_code_two(capsys):
    """An empty call — a hint in `stderr` and code 2, not a map and not a silent list."""
    with pytest.raises(SystemExit) as stop:
        _Finder([]).main([])

    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert 'usage: bin/proj find' in err and '--map' in err


def test_cli_map_shows_namespaces_of_project_and_shared_layers(project, monkeypatch, capsys):
    """`--map` is a map of the same roots: the project's namespaces and topics, the shared layer's code."""
    chart = {'roots': [{'tag': 'proj/src', 'namespaces': [('db_', 1, 1)]},
                       {'tag': 'clacoto', 'namespaces': [('tool_', 9, 4)]}],
             'namespaces': [('db_', 1, 1)], 'topics': [('tool_find', 'Найти инструмент')]}  # cyrillic-key: tool_find_steps chain — handled elsewhere
    monkeypatch.setattr(base_module, 'tool_find_map', lambda roots=None, warn=True: chart)

    _Finder([project]).main(['--map'])

    out = capsys.readouterr().out
    assert '📦 NAMESPACE' in out and '[proj/src]' in out and '📄 TOPICS' in out


def test_cli_multi_step_answers_chain_with_local_module(project, monkeypatch, capsys):
    """A multi-step query is a chain: each step is searched by its own query, the project's module closes its step.

    The base does not implement the chain — it hands it to `tool_find_steps`; the gluing is checked:
    a local-index record without `kind` enters the step, and the step's shared layer did not sink in
    the neighbour's words."""
    monkeypatch.setenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', '1.0')
    calls = _layer_by(monkeypatch, {'разовый запрос к базе': [_shared('db_query', 'db_/db_query.py')],  # cyrillic-key: Russian query phrases — test data for the Russian search
                                    'покажи репозиторий': []})  # cyrillic-key: tool_find_steps chain — handled elsewhere
    _offline_affinity(monkeypatch)
    mine = dict(_mine('acme_ci_which', project / 'ci_/acme_ci_which.py'),
                summary='Show which CI builds this repository')

    class Local(_Finder):
        def local(self, query, limit):
            return [mine] if 'репозиторий' in query else []  # cyrillic-key: tool_find_steps chain — handled elsewhere

    Local([project]).main(['разовый', 'запрос', 'к', 'базе', 'потом', 'покажи', 'репозиторий'])  # cyrillic-key: tool_find_steps chain — handled elsewhere

    out = capsys.readouterr().out
    assert calls == ['разовый запрос к базе', 'покажи репозиторий']  # not as a single query  # cyrillic-key: tool_find_steps chain — handled elsewhere
    assert 'Chain of 2 steps' in out and 'Search roots:' in out
    assert '→ db_query' in out                            # step 1 — the shared layer, by its own query
    assert '→ acme_ci_which' in out                    # step 2 — by its own module, not "not found"
    assert '⚠ weak' not in out                     # the scored own row covers the step's words — the step is not weak
    assert '`bin/proj find --flat`' in out           # the flat list is mentioned under the chain


def test_cli_chain_journals_one_event_per_step(project, monkeypatch, capsys):
    """The chain in the journal — one event per step, as in `tool_find_steps`: not the whole query and not twice."""
    monkeypatch.setenv('CLACOTO_SEARCH_FOUND_MIN_PERCENT', '1.0')
    _layer_by(monkeypatch, {'разовый запрос к базе': [_shared('db_query', 'db_/db_query.py')],  # cyrillic-key: Russian query phrases — test data for the Russian search
                            'покажи репозиторий': []})  # cyrillic-key: tool_find_steps chain — handled elsewhere
    _offline_affinity(monkeypatch)
    events = _journal(monkeypatch)
    mine = dict(_mine('acme_ci_which', project / 'ci_/acme_ci_which.py'),
                summary='Show which CI builds this repository')

    class Local(_Finder):
        def local(self, query, limit):
            return [mine] if 'репозиторий' in query else []  # cyrillic-key: tool_find_steps chain — handled elsewhere

    Local([project]).main(['разовый', 'запрос', 'к', 'базе', 'потом', 'покажи', 'репозиторий'])  # cyrillic-key: tool_find_steps chain — handled elsewhere
    capsys.readouterr()

    finds = [e for e in events if e['kind'] == 'find']  # the recipe block writes its own events — we filter them out
    assert [e['query'] for e in finds] == ['разовый запрос к базе', 'покажи репозиторий']  # cyrillic-key: tool_find_steps chain — handled elsewhere
    assert finds[0]['source'] == 'proj' and finds[0]['hits'] == ['db_.db_query']
    assert finds[1]['hits'] == ['ci_.acme_ci_which']
    assert finds[1]['weak'] is False  # the step is closed strongly — the journal must not lie about weakness


def test_cli_single_step_is_flat_list_to_the_byte(project, monkeypatch, capsys):
    """A single-step query — output and journal as before chains: `main` does not distinguish them."""
    _layer_by(monkeypatch, {'разовый запрос к базе': [_shared('db_query', 'db_/db_query.py')]})  # cyrillic-key: Russian query phrases — test data for the Russian search
    _offline_affinity(monkeypatch)
    events = _journal(monkeypatch)
    finder = _Finder([project], [_mine('db_query', project / 'db_/db_query.py')])

    finder.main(['разовый', 'запрос', 'к', 'базе'])  # cyrillic-key: tool_find_steps chain — handled elsewhere
    plain = capsys.readouterr().out

    finder.main(['разовый', 'запрос', 'к', 'базе', '--flat'])  # cyrillic-key: tool_find_steps chain — handled elsewhere
    flat = capsys.readouterr().out

    assert plain == flat and 'Chain' not in plain
    finds = [e for e in events if e['kind'] == 'find']  # the recipe block writes its own events — we filter them out
    assert [e['query'] for e in finds] == ['разовый запрос к базе'] * 2  # without chain probes  # cyrillic-key: tool_find_steps chain — handled elsewhere


def test_cli_flat_flag_keeps_list_for_multi_step_query(project, monkeypatch, capsys):
    """`--flat` on the same query — the old behavior: the chain is not built and not searched by steps."""
    calls = _layer_by(monkeypatch, {'разовый запрос к базе потом какой CI собирает':  # cyrillic-key: Russian query phrases — test data for the Russian search
                                    [_shared('db_query', 'db_/db_query.py')]})
    _offline_affinity(monkeypatch)

    _Finder([project]).main(['разовый', 'запрос', 'к', 'базе', 'потом', 'какой', 'CI',  # cyrillic-key: tool_find_steps chain — handled elsewhere
                             'собирает', '--flat'])  # cyrillic-key: tool_find_steps chain — handled elsewhere

    out = capsys.readouterr().out
    assert 'Chain' not in out and 'Search roots:' in out
    assert calls == ['разовый запрос к базе потом какой CI собирает']  # once, whole  # cyrillic-key: tool_find_steps chain — handled elsewhere


def test_cli_chain_step_prefers_project_wrapper(project, monkeypatch, capsys):
    """The step picked a wrapped function of the shared layer — the project's module is picked, the address is in `wraps:`.

    The wrapper takes part in the step as an ordinary project record (with `run` and the project mark); the import scan
    is taken from `tool_find_wraps` over the project's roots. A function without a wrapper in the
    project stays as it is — no rearrangement out of thin air here.
    """
    _write(project / 'logs_/logs_.py', '''
        def logs_count(env):
            """Сколько строк в логах за смену."""  # cyrillic-key: tool_find_steps chain — handled elsewhere
            from opensearch_.opensearch_ import opensearch_count
    ''')
    _layer_by(monkeypatch, {  # cyrillic-key: Russian query phrases — test data for the Russian search
        'посчитать ошибки в логах': [_shared('opensearch_count', 'opensearch_/opensearch_.py',  # cyrillic-key: tool_find_steps chain — handled elsewhere
                                             weight=5.0),
                                     {**_shared('logs_count', 'logs_/logs_.py', weight=2.0),
                                      'run': 'bin/app logs_.logs_count', 'project': True}],
        'найти файлы билда': [_shared('circleci_api_pipelines', 'circleci_/circleci_api.py')]})  # cyrillic-key: tool_find_steps chain — handled elsewhere
    _offline_affinity(monkeypatch)

    _Finder([project]).main(['посчитать', 'ошибки', 'в', 'логах', 'потом', 'найти', 'файлы',  # cyrillic-key: tool_find_steps chain — handled elsewhere
                             'билда'])  # cyrillic-key: tool_find_steps chain — handled elsewhere

    out = capsys.readouterr().out
    assert '→ logs_count' in out                                   # the step is closed by the wrapper
    assert 'wraps: opensearch_/opensearch_.py:opensearch_count' in out
    assert 'run: bin/app logs_.logs_count' in out              # what to call it with, not only the name
    assert '→ circleci_api_pipelines' in out                      # without a wrapper — as it was
    assert out.count('wraps:') == 1

    _Finder([project]).main(['посчитать', 'ошибки', 'в', 'логах', 'потом', 'найти', 'файлы',  # cyrillic-key: tool_find_steps chain — handled elsewhere
                             'билда', '--flat'])  # cyrillic-key: tool_find_steps chain — handled elsewhere
    assert 'Chain' not in capsys.readouterr().out               # the flat path knows no wrappers


def test_chain_step_votes_by_weight_not_by_halves(project, monkeypatch, capsys):
    """The step's candidates are ordered by weight: a weak own hit does not go ahead of a strong
    shared-layer function just because it is its own."""
    _layer_by(monkeypatch, {'покажи поды на проде':  # cyrillic-key: Russian query phrases — test data for the Russian search
                            [_shared('logs_rollout', 'logs_/logs_rollout.py', weight=16.0)],
                            'сверь дашборд': []})  # cyrillic-key: tool_find_steps chain — handled elsewhere
    _offline_affinity(monkeypatch)
    mine = _mine('acme_ci_which', project / 'ci_/acme_ci_which.py', score=2.7)

    class Local(_Finder):
        def local(self, query, limit):
            return [mine] if 'поды' in query else []  # cyrillic-key: tool_find_steps chain — handled elsewhere

    Local([project]).main(['покажи', 'поды', 'на', 'проде', 'потом', 'сверь', 'дашборд'])  # cyrillic-key: tool_find_steps chain — handled elsewhere

    assert '→ logs_rollout' in capsys.readouterr().out  # 16 against 2.7 — the layer's is stronger


def test_chain_step_winner_matches_flat_find_by_weight(project, monkeypatch, capsys):
    """The same words — the same winner: what the flat search ranked first by weight, the step takes
    too. The layer's strong top is not pushed aside by the own module — the module's pointer lifts its
    function, and both views agree."""
    _layer_by(monkeypatch, {'разовый запрос к базе':  # cyrillic-key: Russian query phrases — test data for the Russian search
                            [_shared('ns_heavy', 'ns_/ns_heavy.py', weight=16.0),
                             _shared('db_helper', 'db_/db_query.py', weight=5.0)],
                            'сверь дашборд': []})  # cyrillic-key: tool_find_steps chain — handled elsewhere
    _offline_affinity(monkeypatch)
    mine = _mine('db_query', project / 'db_/db_query.py')

    class Local(_Finder):
        def local(self, query, limit):
            return [mine] if 'дашборд' not in query else []  # cyrillic-key: tool_find_steps chain — handled elsewhere

    finder = Local([project])
    assert finder.search('разовый запрос к базе')[0]['name'] == 'ns_heavy'  # the layer's top — by weight  # cyrillic-key: Russian query phrases — test data

    finder.main(['разовый', 'запрос', 'к', 'базе', 'потом', 'сверь', 'дашборд'])  # cyrillic-key: tool_find_steps chain — handled elsewhere

    out = capsys.readouterr().out
    assert '→ ns_heavy' in out                                   # the step — the same winner as the flat list
    assert ':db_query' not in out                               # the module's pointer lifts its function, never stands itself
    assert 'db_helper' in out                                   # the lifted function stands in the step's list


def test_chain_wrapper_surfaces_by_deep_reprobe(project, monkeypatch, capsys):
    """The wrapper is not in the step's short list — the step is re-asked deeper: it is visible in the
    narrow follow-up — the pick changes to the wrapper, even when its word was not in the short list."""
    _write(project / 'dash_/dash_.py', '''
        def dash_rollout(env):
            """Открыть экран выката."""  # cyrillic-key: tool_find_steps chain — handled elsewhere
            from logs_.logs_rollout import logs_rollout
    ''')
    deep = [_shared('logs_rollout', 'logs_/logs_rollout.py', weight=9.0)] + \
        [_shared(f'aa_{n}', f'aa_/aa_{n}.py', weight=float(9 - n)) for n in range(1, 7)] + \
        [{**_shared('dash_rollout', 'dash_/dash_.py', weight=0.3),
          'run': 'bin/app dash_.dash_rollout', 'project': True}]

    def fake(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        return [dict(hit) for hit in deep if query == 'покажи поды на проде'][:limit]  # cyrillic-key: tool_find_steps chain — handled elsewhere

    monkeypatch.setattr(base_module, 'tool_find', fake)
    _offline_affinity(monkeypatch)

    _Finder([project]).main(['покажи', 'поды', 'на', 'проде', 'потом', 'сверь', 'дашборд'])  # cyrillic-key: tool_find_steps chain — handled elsewhere

    out = capsys.readouterr().out
    assert '→ dash_rollout' in out                                  # the wrapper was found in the depth
    assert 'wraps: logs_/logs_rollout.py:logs_rollout' in out
    assert 'run: bin/app dash_.dash_rollout' in out


def test_chain_wrapper_prefers_name_echo_over_weight(project, monkeypatch, capsys):
    """In the depth there are two candidates of the same wrapper: the one whose name echoes the wrapped
    word is taken (`dash_rollout` ← `logs_rollout`), not just the first by weight."""
    _write(project / 'dash_/dash_.py', '''
        def dash_rollout(env):
            """Открыть экран выката."""  # cyrillic-key: tool_find_steps chain — handled elsewhere
            from logs_.logs_rollout import logs_rollout

        def dash_status(env):
            """Открыть статус проекта."""  # cyrillic-key: tool_find_steps chain — handled elsewhere
            from logs_.logs_rollout import logs_rollout
    ''')
    deep = [_shared('logs_rollout', 'logs_/logs_rollout.py', weight=9.0)] + \
        [_shared(f'aa_{n}', f'aa_/aa_{n}.py', weight=float(9 - n)) for n in range(1, 7)] + \
        [{**_shared('dash_status', 'dash_/dash_.py', weight=0.4),
          'run': 'bin/app dash_.dash_status', 'project': True},
         {**_shared('dash_rollout', 'dash_/dash_.py', weight=0.3),
          'run': 'bin/app dash_.dash_rollout', 'project': True}]

    def fake(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        return [dict(hit) for hit in deep if query == 'покажи поды на проде'][:limit]  # cyrillic-key: tool_find_steps chain — handled elsewhere

    monkeypatch.setattr(base_module, 'tool_find', fake)
    _offline_affinity(monkeypatch)

    _Finder([project]).main(['покажи', 'поды', 'на', 'проде', 'потом', 'сверь', 'дашборд'])  # cyrillic-key: tool_find_steps chain — handled elsewhere

    out = capsys.readouterr().out
    assert '→ dash_rollout' in out                                  # the name echoes — it is the pick


def test_public_chain_is_the_exact_cli_chain_for_the_bench(project, monkeypatch):
    """`chain()` is the public entry of the exact chain: a two-step query gives the same chain
    `main()` answers with, wrapper swap included; a one-step query — None. The bench measures
    the project through it: `tool_find_bench(..., find_steps=FIND.chain)`."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    _write(project / 'dash_/dash_.py', '''
        def dash_rollout(env):
            """Открыть экран выката."""  # cyrillic-key: tool_find_steps chain — handled elsewhere
            from logs_.logs_rollout import logs_rollout
    ''')
    deep = [_shared('logs_rollout', 'logs_/logs_rollout.py', weight=9.0),
            {**_shared('dash_rollout', 'dash_/dash_.py', weight=0.3),
             'run': 'bin/app dash_.dash_rollout', 'project': True}]

    def fake(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        return [dict(hit) for hit in deep if query == 'покажи поды на проде'][:limit]  # cyrillic-key: tool_find_steps chain — handled elsewhere

    monkeypatch.setattr(base_module, 'tool_find', fake)
    _offline_affinity(monkeypatch)

    result = _Finder([project]).chain('покажи поды на проде потом сверь дашборд')  # cyrillic-key: tool_find_steps chain — handled elsewhere

    assert [s['found'][0]['name'] for s in result['steps'] if s['found']] == ['dash_rollout']
    assert result['steps'][0]['found'][0].get('wraps')          # the swap to the project wrapper


def test_public_chain_of_one_step_query_is_none(project, monkeypatch):
    """A single-step query through the public entry — None: the answer stays a plain ranked list."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    _layer(monkeypatch, [])

    assert _Finder([project]).chain('разовый запрос к базе') is None  # cyrillic-key: one-step query data, the chain must say None


def test_main_helper_wires_project_entry_in_three_lines(project, monkeypatch, capsys):
    """`tool_find_project_main(class)` is the same CLI as `class().main()`: the project writes two words."""
    calls = _layer(monkeypatch, [_shared('db_query', 'db_/db_query.py')])

    class AcmeFind(ToolFindProject):
        def roots(self):
            return [project]

        def entry(self):
            return 'bin/app find'

        def local(self, query, limit):
            return [dict(_mine('acme_ci_which', project / 'ci_/acme_ci_which.py'),
                         summary='Show which CI builds this repository')][:limit]

    tool_find_project_main(AcmeFind, ['which repository'])

    out = capsys.readouterr().out
    assert 'Search roots:' in out and 'acme_ci_which' in out
    assert calls['roots'] == [str(project)]


def test_doc_dirs_reach_shared_search_as_roots(project, tmp_path, monkeypatch):
    """`docs()` is one more root of the shared layer: its own topics are read by it, not a separate scanner."""
    docs = tmp_path / 'proj' / 'docs'
    docs.mkdir(parents=True)
    calls = _layer(monkeypatch, [])

    class WithDocs(_Finder):
        def docs(self):
            return [docs]

    WithDocs([project]).search('which repository')

    assert calls['roots'] == [str(project), str(docs)]


def test_shadowed_layer_modules_leave_the_answer(monkeypatch):
    """A layer module the project replaced with its own leaves the output; the rest — as it was."""
    import clacoto.tool_.tool_find_project as tfp

    hits = [{'where': 'project/project_db.py', 'name': 'project_db_query', 'summary': 'database'},
            {'where': 'mysql_/mysql_query.py', 'name': 'mysql_query_run', 'summary': 'database'}]
    monkeypatch.setattr(tfp, 'tool_find', lambda query, limit, roots: list(hits))

    class Find(tfp.ToolFindProject):
        def roots(self): return []
        def shadowed(self): return ['clacoto.project.project_db']

    mine, shared, failed = Find()._halves('database', 5)
    assert failed is None and mine == []
    assert [hit['where'] for hit in shared] == ['mysql_/mysql_query.py']


def test_shadowed_layer_modules_leave_the_answer_on_floors(monkeypatch):
    """A name in `shadowed()` knows no floors: a `tools/<topic>/…` record leaves the same way."""
    import clacoto.tool_.tool_find_project as tfp

    hits = [{'where': 'src/clacoto/project/project_logs.py', 'name': 'project_logs_search', 'summary': 'logs'},
            {'where': 'plugins/pp/harness/pp_/pp_wait.py', 'name': 'pp_wait', 'summary': 'logs'},
            {'where': 'src/clacoto/mysql_/mysql_query.py', 'name': 'mysql_query_run', 'summary': 'logs'}]
    monkeypatch.setattr(tfp, 'tool_find', lambda query, limit, roots: list(hits))

    class Find(tfp.ToolFindProject):
        def roots(self): return []
        def shadowed(self): return ['clacoto.project.project_logs', 'pp_.pp_wait']

    _, shared, failed = Find()._halves('logs', 5)
    assert failed is None
    assert [hit['where'] for hit in shared] == ['src/clacoto/mysql_/mysql_query.py']


def test_show_card_flag_matches_shared_cli(project, monkeypatch):
    """The project output follows the same law as the common CLI: without a flag a card, with `--all` a list."""
    shared = [_shared(f'db_q{n}', f'db_/db_{n}.py', weight=30.0 - n) for n in range(5)]
    _layer(monkeypatch, shared)
    finder = _Finder([project])

    card = finder.show(finder.search('one-off database query'), full=False)

    assert '2 more — `--all`' in card
    for hit in shared[:3]:
        assert f"🔧 {hit['where']}:{hit['name']}" in card
    assert f"🔧 {shared[4]['where']}" not in card

    whole = finder.show(finder.search('one-off database query'))          # by default — as it was

    assert 'more' not in whole
    assert all(f"🔧 {hit['where']}:{hit['name']}" in whole for hit in shared)
    assert tool_find_text(shared) in whole


def test_kin_containment_needs_substantial_length():
    """Containment is kinship only when the shorter word is a substantial part of the longer:
    an inflected form keeps most of the word, a mere substring does not. `board` sits inside
    `dashboard` and `pay` inside `payment`, but neither is a form of the other — no kinship."""
    from clacoto.tool_.tool_find_project import _local_kin

    assert _local_kin('board', 'dashboard') == 0.0
    assert _local_kin('pay', 'payment') == 0.0
    # an inflected form / a real compound keeps its kinship
    assert _local_kin('payment', 'payments') == 0.9
    assert _local_kin('login', 'relogin') == 0.5
    assert _local_kin('queue', 'queue') == 1.0


def test_group_generic_judges_by_first_english_form():
    """The concept classifier: an English word is its own judge; a Cyrillic group is judged by its
    first English translation; a content subject and an untranslated token are not generic."""
    from clacoto.tool_.tool_find_project import _local_group_generic

    assert _local_group_generic(('check',))
    assert _local_group_generic(('проверить', 'check', 'verify', 'validate'))  # cyrillic-key: RU verb group — judged by its first English form (data)
    assert _local_group_generic(('query',))
    assert not _local_group_generic(('database',))
    assert not _local_group_generic(('деплой', 'deploy', 'deployment'))  # cyrillic-key: RU subject group — content, not a generic action (data)
    assert not _local_group_generic(('circleci',))


def test_project_docs_search_and_closing_hint(tmp_path, capsys):
    """The base CLI searches the project docs with --docs and closes a tool search with the hint."""
    from clacoto.tool_.tool_find_project import ToolFindProject
    project = tmp_path / 'acme'
    src = project / 'src'
    src.mkdir(parents=True)
    page = project / 'docs' / 'rule' / 'acme_page.md'
    page.parent.mkdir(parents=True)
    page.write_text('# Acme rule — acme cache hint\n\n'
                    '> The acme main point.\n\n'
                    'Search: acme cache hint.\n\n'
                    '## 1 Acme cache hint\n', encoding='utf-8')

    class Find(ToolFindProject):
        def roots(self):
            return [src]

        def project_base(self):
            return project

    Find().main(['--docs', 'rule', 'acme cache hint'])
    out = capsys.readouterr().out
    assert 'acme  rule/acme_page.md § 1 Acme cache hint' in out
    assert 'The acme main point.' in out
    Find().main(['acme cache hint', '--flat'])
    out = capsys.readouterr().out
    assert out.rstrip().splitlines()[-1] == '📄 Docs: 1 page - cct find --docs "acme cache hint"'


def test_project_tool_documentation_line_is_shown(tmp_path, capsys):
    """A project tool's Documentation: line is printed by the project search output."""
    from clacoto.tool_.tool_find_project import ToolFindProject, tool_find_project_local_find
    project = tmp_path / 'acme'
    module = project / './ns_/ns_cache.py'
    module.parent.mkdir(parents=True)
    module.write_text('"""Cache answer.\n\nDocumentation: acme_cache\nSearch: cache answer\n"""\n\n'
                      'if __name__ == "__main__":\n    pass\n', encoding='utf-8')

    class Find(ToolFindProject):
        def roots(self):
            return [project]

        def local(self, query, limit):
            return tool_find_project_local_find(query, root=project, limit=limit)

        def project_base(self):
            return project

    Find().main(['cache answer', '--flat'])
    out = capsys.readouterr().out
    assert '📄 docs/tool/acme_cache.md' in out


# ————— private helpers —————

@pytest.fixture(autouse=True)
def _no_env_roots(monkeypatch):
    """A foreign machine's environment variable must not mix its roots into the tests."""
    monkeypatch.delenv(TOOL_FIND_ROOTS_ENV, raising=False)


@pytest.fixture(autouse=True)
def _no_cwd_project(tmp_path, monkeypatch):
    """The auto-root looks into cwd: the tests do not pick up the git toplevel they were launched from."""
    monkeypatch.chdir(tmp_path)


class _Finder(ToolFindProject):
    """A fake project: roots from the fixture, own hits — the list placed by the test.

    The base's fields (`limit`) the test changes by a named argument — spawning own subclasses
    for each threshold is costlier than one typo in setattr.
    """

    def __init__(self, roots, mine=(), **fields):
        self._roots = list(roots)
        self.mine = list(mine)
        for key, value in fields.items():
            setattr(self, key, value)

    def roots(self):
        return self._roots

    def entry(self):
        return 'bin/proj find'

    def local(self, query, limit):
        return self.mine[:limit]


def _write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body), encoding='utf-8')


def _shared(name, where, weight=3.0):
    """A shared-layer hit — the full record `tool_find()` returns (`kind` is required)."""
    return {'kind': 'func', 'where': where, 'name': name, 'summary': f'Tool {name}',
            'text': '', 'search': '', 'cli': False, 'line': 1,
            'score': weight, 'coverage': 1.0, 'weight': weight, 'confidence': 100.0}


def _mine(name, path, score=4.0):
    """An own hit of the local index: the project's module with its docstring, without `kind`."""
    return {'name': name, 'path': str(path), 'summary': 'What the module can do', 'score': score}


def _layer(monkeypatch, hits):
    """A substituted shared layer: returns a ready output and remembers what it was passed."""
    calls: dict = {}

    def fake(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        calls.update(query=query, limit=limit, roots=[str(item) for item in roots or []])
        return [dict(hit) for hit in hits]

    monkeypatch.setattr(base_module, 'tool_find', fake)
    return calls


def _layer_by(monkeypatch, by_query):
    """A substituted shared layer for the chain: output by the step's query, the query list — in order."""
    calls: list[str] = []

    def fake(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        calls.append(query)
        return [dict(hit) for hit in by_query.get(query, [])]

    monkeypatch.setattr(base_module, 'tool_find', fake)
    return calls


def _offline_affinity(monkeypatch):
    """Area affinity is `tool_find_steps`'s business, not the base's gluing: an empty table without a repository scan."""
    monkeypatch.setattr(steps_module, 'tool_find_affinity',
                        lambda roots=None, journal=None: {'pairs': {}})


def _journal(monkeypatch):
    """The `tool_usage` journal — a list in the test: what exactly the search logged (under pytest it is silent)."""
    events: list[dict] = []

    def fake(kind, project, path='', **fields):
        events.append(dict(kind=kind, source=project, **fields))
        return False

    monkeypatch.setattr(usage_module, 'tool_usage_log', fake)
    return events


@pytest.fixture(autouse=True)
def _semantic_offline(monkeypatch):
    """The top-up is stubbed: these tests check the gluing and the CLI, not the bge-m3 model.

    Without the stub a weak query warms the real encoder (~1 GB RSS, kept for the whole
    process). A test that exercises the top-up overrides the stub with its own monkeypatch.
    """
    monkeypatch.setattr(base_module, 'tool_find_semantic_hits', lambda *a, **k: [])
    monkeypatch.setattr(steps_module, 'tool_find_semantic_hits', lambda *a, **k: [])
