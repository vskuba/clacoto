"""`tool_usage_weak_test`: the missing-tool candidates — normalization, clustering, ranking, the contract.

The journals are synthetic: generic phrases invented for the check, no real queries. The
time is fixed (`NOW`) so the recency boost and the day counts are deterministic.
"""
import json

from clacoto.tool_.tool_usage import tool_usage_format, tool_usage_stats
from clacoto.tool_.tool_usage_weak import (TOOL_USAGE_WEAK_NO_TOOL, TOOL_USAGE_WEAK_REWORD,
                                    TOOL_USAGE_WEAK_VERSION, tool_usage_weak_clusters,
                                    tool_usage_weak_contract, tool_usage_weak_table,
                                    tool_usage_weak_tokens, tool_usage_weak_under_roots)

NOW = 1_900_000_000
DAY = 86400


def test_bench_label_names_no_project_of_the_cluster():
    """A cluster seen in one project plus a bench find ('tool_find_steps') counts ONE project.

    The fake second project inflated `projects` (weight bonus) and the marks: the Retro buckets
    gained a project nobody works in. The marks carry '' for the bench row instead.
    """
    rows = tool_usage_weak_clusters([
        _find(1000.0, 'rotate a scanned pdf page', project='acme', cwd='/srv/acme'),
        {'t': 900.0, 'kind': 'find', 'project': 'tool_find_steps', 'session': '',
         'query': 'rotate a scanned pdf', 'hits': [], 'n': 0, 'weak': True}],
        runs_at=[], now=1001.0)
    assert len(rows) == 1
    assert rows[0]['projects'] == ['acme']
    assert sorted(one[1] for one in rows[0]['marks']) == ['', 'acme']


def test_tokens_drop_case_punctuation_and_stop_words():
    got = tool_usage_weak_tokens('How do I get the Report?!')
    assert 'how' not in got and 'the' not in got
    assert got == tool_usage_weak_tokens('get report')     # the concepts survive, folded as the search folds it
    assert tool_usage_weak_tokens('как получить этот отчет') == tool_usage_weak_tokens('отчет')
    assert not tool_usage_weak_tokens('the and of')          # only filler — no concepts


def test_tokens_stem_forms_and_fold_synonyms():
    assert tool_usage_weak_tokens('screenshots') == tool_usage_weak_tokens('screenshot')
    assert tool_usage_weak_tokens('chrome') == tool_usage_weak_tokens('browser')
    assert tool_usage_weak_tokens('браузер') == tool_usage_weak_tokens('browser')


def test_tokens_merge_russian_and_english_wording():
    assert tool_usage_weak_tokens('скриншот') == tool_usage_weak_tokens('screenshot')


def test_clusters_count_days_sessions_projects_and_examples():
    events = [_find(NOW - 3 * DAY, 'take a screenshot of the page', session='s1'),
              _find(NOW - 2 * DAY, 'screenshot page', session='s2'),
              _find(NOW - DAY, 'скриншот страницы', project='beta', session='s3', cwd='/tmp/beta'),
              _find(NOW - DAY, 'screenshot page', session='s2')]
    clusters = tool_usage_weak_clusters(events, now=NOW)
    assert len(clusters) == 1
    row = clusters[0]
    assert row['count'] == 4 and row['days'] == 3 and row['sessions'] == 3
    assert row['projects'] == ['alpha', 'beta']
    assert row['first_t'] == NOW - 3 * DAY and row['last_t'] == NOW - DAY
    assert len(row['examples']) <= 3 and 'screenshot page' in row['examples']
    assert row['first'] < row['last']                        # ISO dates, ordered


def test_jaccard_threshold_is_configurable():
    events = [_find(NOW - DAY, 'take a screenshot of the page'),
              _find(NOW, 'screenshot page')]
    assert len(tool_usage_weak_clusters(events, jaccard=0.6, now=NOW)) == 1   # overlap 2/3
    assert len(tool_usage_weak_clusters(events, jaccard=0.9, now=NOW)) == 2   # 2/3 < 0.9
    assert len(tool_usage_weak_clusters(events, jaccard=0.5, now=NOW)) == 1


def test_distinct_intents_stay_apart():
    events = [_find(NOW - DAY, 'send a fax to email'), _find(NOW, 'rotate the pdf pages')]
    assert len(tool_usage_weak_clusters(events, now=NOW)) == 2


def test_class_no_tool_vs_described_with_other_words():
    events = [_find(NOW, 'send a fax to email', hits=[], best=0.0),
              _find(NOW, 'rotate the pdf pages', hits=[], best=0.1),
              _find(NOW, 'screenshot page', hits=['web_.web_shot'], best=0.42)]
    rows = {r['examples'][0]: r for r in tool_usage_weak_clusters(events, now=NOW)}
    assert rows['send a fax to email']['class'] == TOOL_USAGE_WEAK_NO_TOOL
    assert rows['rotate the pdf pages']['class'] == TOOL_USAGE_WEAK_NO_TOOL
    reword = rows['screenshot page']
    assert reword['class'] == TOOL_USAGE_WEAK_REWORD
    assert reword['best'] == {'score': 0.42, 'hit': 'web_.web_shot'}


def test_best_hit_comes_from_the_best_covered_search():
    events = [_find(NOW - DAY, 'screenshot page', hits=['a_.a_low'], best=0.2),
              _find(NOW, 'take a screenshot of the page', hits=['b_.b_high'], best=0.45)]
    row = tool_usage_weak_clusters(events, now=NOW)[0]
    assert row['best'] == {'score': 0.45, 'hit': 'b_.b_high'}


def test_rank_prefers_repeated_and_recent():
    events = [_find(NOW - 4 * DAY, 'send a fax', session='s1'),
              _find(NOW - 3 * DAY, 'fax sending', session='s2'),
              _find(NOW - 2 * DAY, 'send fax', session='s3'),
              _find(NOW - DAY, 'rotate pdf', session='s1'),
              _find(NOW, 'pdf rotate', session='s2')]
    rows = tool_usage_weak_clusters(events, now=NOW)
    assert rows[0]['count'] == 3                           # the repeated one stands first
    assert rows[0]['rank'] > rows[1]['rank']
    older = tool_usage_weak_clusters([_find(NOW - 30 * DAY, 'send a fax', session='s1'),
                                      _find(NOW - 29 * DAY, 'fax sending', session='s2')], now=NOW)
    newer = tool_usage_weak_clusters([_find(NOW - DAY, 'send a fax', session='s1'),
                                      _find(NOW, 'fax sending', session='s2')], now=NOW)
    assert newer[0]['rank'] > older[0]['rank']             # same counts — the fresher wins


def test_followed_when_a_shown_hit_was_run_within_the_window():
    events = [_find(NOW - 100, 'screenshot page', hits=['web_.web_shot'], best=0.4)]
    runs = [(NOW - 50, 'web_.web_shot')]
    assert tool_usage_weak_clusters(events, runs, now=NOW)[0]['followed'] is True
    far = [(NOW + 3600, 'web_.web_shot')]                  # an hour later — outside the window
    assert tool_usage_weak_clusters(events, far, now=NOW)[0]['followed'] is False
    assert tool_usage_weak_clusters(events, [(NOW - 50, 'other_.tool')], now=NOW)[0]['followed'] is False


def test_stopword_only_queries_group_by_text_and_empty_passes():
    events = [_find(NOW - DAY, 'как сделать это'), _find(NOW, 'как сделать это'),
              _find(NOW, 'что это'), _find(NOW, '   ')]
    rows = tool_usage_weak_clusters(events, now=NOW)
    assert sorted(r['count'] for r in rows) == [1, 2]
    assert all(r['key'].startswith('raw:') for r in rows)


def test_contract_is_versioned_and_json_safe():
    events = [_find(NOW - 100, 'screenshot page', hits=['web_.web_shot'], best=0.4),
              {'t': NOW - 50, 'kind': 'run', 'project': 'alpha', 'name': 'web_.web_shot', 'rc': 0},
              {'t': NOW, 'kind': 'find', 'project': 'alpha', 'query': 'strong one',
               'hits': ['x_.x'], 'best': 1.0, 'weak': False}]
    contract = tool_usage_weak_contract(events, days=7, scope='all-projects', now=NOW)
    assert contract['version'] == TOOL_USAGE_WEAK_VERSION
    assert contract['scope'] == 'all-projects' and contract['days'] == 7
    assert contract['finds'] == {'total': 2, 'weak': 1, 'zero': 0}
    assert contract['projects'] == ['alpha']
    assert contract['clusters'][0]['followed'] is True
    assert json.loads(json.dumps(contract, ensure_ascii=False)) == contract


def test_table_shows_counts_class_and_caps_the_top():
    events = [_find(NOW, 'send a fax to email'), _find(NOW, 'rotate the pdf pages')]
    rows = tool_usage_weak_clusters(events, now=NOW)
    text = tool_usage_weak_table(rows, top=1)
    assert 'Missing tools — candidates: 2 clusters, top 1' in text
    assert 'no tool' in text and 'Times | Days | Sessions' in text
    full = tool_usage_weak_table(rows, top=None, all_projects=True)
    assert 'Projects' in full and 'top' not in full.split('\n')[0]
    assert tool_usage_weak_table([]).startswith('Missing tools — candidates: none')


def test_under_roots_places_events_by_cwd(tmp_path):
    inside = tmp_path / 'alpha'
    inside.mkdir()
    assert tool_usage_weak_under_roots({'cwd': str(inside)}, [str(tmp_path)]) is True
    assert tool_usage_weak_under_roots({'cwd': str(inside)}, [str(inside)]) is True
    assert tool_usage_weak_under_roots({'cwd': str(tmp_path / 'other')}, [str(inside)]) is False
    assert tool_usage_weak_under_roots({'cwd': str(tmp_path)}, [str(tmp_path)]) is True
    assert tool_usage_weak_under_roots({}, [str(tmp_path)]) is False   # an old record without cwd


def test_format_prints_the_candidates_table_instead_of_the_raw_list():
    events = [_find(NOW - DAY, 'send a fax to email'), _find(NOW, 'fax to email'),
              {'t': NOW, 'kind': 'find', 'project': 'alpha', 'query': 'strong one',
               'hits': ['x_.x'], 'best': 1.0, 'weak': False}]
    text = tool_usage_format(tool_usage_stats(events))
    assert 'Missing tools — candidates' in text
    assert 'Weak queries — no tool or the description uses the wrong words' not in text
    assert 'no tool' in text and '\n  2 |' in text


def _find(t, query, project='alpha', session='s1', hits=(), best=0.0, cwd='/tmp/alpha'):
    """One weak search event of the synthetic journal."""
    return {'t': t, 'kind': 'find', 'project': project, 'session': session, 'cwd': cwd,
            'query': query, 'hits': list(hits), 'n': len(hits), 'best': best, 'weak': True}


def test_weak_canon_reads_the_synonym_table_once(monkeypatch):
    """The stats refresh folds millions of words; the table is parsed once per unchanged file pair.

    `_weak_canon_map` is keyed by the (mtime, size) of both table files: the second fold
    over an unchanged table must not call `tool_find_synonym_lines` again.
    """
    from clacoto.tool_ import tool_find, tool_usage_weak

    tool_usage_weak._WEAK_CANON_CACHE.clear()
    calls = []
    real = tool_find.tool_find_synonym_lines

    def counting():
        calls.append(1)
        return real()

    monkeypatch.setattr(tool_find, 'tool_find_synonym_lines', counting)
    assert tool_usage_weak._weak_canon('chrome') == tool_usage_weak._weak_canon('browser')
    assert tool_usage_weak._weak_canon('chrome') == tool_usage_weak._weak_canon('browser')
    assert len(calls) == 1
