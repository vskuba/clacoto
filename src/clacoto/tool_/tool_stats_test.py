"""Tests for the statistics engine: collection from synthetic journals, scopes, the report forms,
the per-day report model (buckets, intervals, summary deltas) and the CLI."""
import json
import os
import time

from clacoto.tool_.tool_stats import (_main, _tool_stats_aggregate, _tool_stats_anon_key,
                               _tool_stats_delta, _tool_stats_interval_days,
                               _tool_stats_previous_days, _tool_stats_quantile,
                               _tool_stats_sections, _tool_stats_top_words, _tool_stats_words,
                               tool_stats_collect, tool_stats_html, tool_stats_model,
                               tool_stats_report, tool_stats_summary)

# The tests' "now": fixed, so report dates do not depend on the minute of the run.
NOW = time.time()

CATALOG = [
    {'kind': 'func', 'where': 'src/clacoto/tool_/tool_stats.py', 'name': 'tool_stats_collect', 'summary': 'collect'},
    {'kind': 'func', 'where': 'src/clacoto/tool_/tool_usage.py', 'name': 'tool_usage_load', 'summary': 'read'},
    {'kind': 'func', 'where': 'src/clacoto/tool_/tool_stats_test.py', 'name': 'test_x', 'summary': 'test'},
    {'kind': 'topic', 'where': 't.md', 'name': 'x', 'summary': ''},
]


def test_collect_totals(tmp_path):
    data = _collect(tmp_path)
    totals = data['totals']
    # the foreign find/run pair (different cwd and label) does not get into scope
    assert totals['searches'] == 2 and totals['runs'] == 1 and totals['sessions'] == 2
    assert totals['catalog'] == 2 and totals['catalog_used'] == 1  # tool_stats launched, tool_usage — not
    assert totals['recipes_shown'] == 1 and totals['miss_events'] == 1 and totals['miss_groups'] == 1
    assert totals['searches_followed'] == 1  # after the search tool_.tool_stats was launched in the window


def test_collect_scoping_by_session(tmp_path):
    # a search event without cwd and without a session folder is attributed by label only; with a session — by the map
    data = _collect(tmp_path)
    assert data['project'] == 'proj'
    names = {r['name'] for r in data['tools']}
    assert 'tool_.tool_stats' in names and 'other_.thing' not in names


def test_collect_tools_shown_not_run(tmp_path):
    data = _collect(tmp_path)
    rows = {r['name']: r for r in data['tools']}
    assert rows['tool_.tool_stats']['shown_not_run'] is False
    assert rows['tool_.tool_usage']['shown_not_run'] is True  # shown in search, but not launched
    assert rows['tool_.tool_stats']['last']  # last-run date is set


def test_collect_weak_and_recipes_and_misses(tmp_path):
    data = _collect(tmp_path)
    assert any(r['query'] == 'no such module xyz' for r in data['weak'])
    recipe = data['recipes'][0]
    assert recipe['shown'] == 1 and recipe['saved'] == 1 and recipe['why'] == 'Tool report'
    miss = data['misses'][0]
    assert miss['count'] == 1 and miss['project'] == 'proj' and miss['sessions'] == 1
    assert len(data['daily']) == 7 and sum(d['searches'] for d in data['daily']) == 2


def test_report_headers(tmp_path):
    report = tool_stats_report(_collect(tmp_path))
    for header in ('## Statistics', '## Tools', '## Recipes', '## Not found', '## By day'):
        assert header in report, header
    assert 'Catalog: 2 functions' in report


def test_html_selfcontained(tmp_path):
    page = tool_stats_html(_collect(tmp_path))
    assert page.startswith('<!doctype html>') and 'prefers-color-scheme: dark' in page
    assert 'http://' not in page and 'https://' not in page  # no external libraries and CDN
    assert 'clacoto.tool_.tool_stats' in page


def test_html_layout_template(tmp_path):
    """Layout comes from the in-repository template: file in place, tokens filled, model embedded."""
    import os
    from clacoto.tool_ import tool_stats as module
    layout = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(module.__file__))),
                          'project', 'report', 'tool_report.html')
    assert os.path.isfile(layout), layout
    page = tool_stats_html(_collect(tmp_path))
    assert '{{' not in page  # there are no unfilled tokens
    assert 'Tool usage stats for the project' in page
    assert 'class="kpi"' in page and '@media print' in page and 'const MODEL =' in page
    for title in ('Statistics', 'Tools', 'By day'):  # the section titles ride in the embedded model
        assert title in page, title
    assert 'function renderMenu' in page  # the left menu is drawn from the sections
    import re
    assert re.search(r'\d{2}\.\d{2}\.\d{4} – \d{2}\.\d{2}\.\d{4}', page)  # window period in the title line


def test_html_escapes_queries(tmp_path):
    data = _collect(tmp_path)
    data['weak'].append({'count': 1, 'query': '<script>alert(1)</script>', 'offered': ''})
    page = tool_stats_html(data)
    # the query rides as JSON: a closing script tag from the data is neutralized so it cannot
    # end the script block; the renderer escapes the text node at draw time (browser acceptance)
    assert '<script>alert(1)</script>' not in page and '<\\/script>' in page


def test_main_json_and_files(tmp_path, monkeypatch, capsys):
    """--json prints the live model; --html writes a self-contained page to the given file."""
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_model',
                        lambda **kw: _model(tmp_path))
    assert _main(['7d', '--json']) == 0
    data = json.loads(capsys.readouterr().out)
    assert data['version'] == 2 and data['meta']['mode'] == 'live'
    assert any(s['id'] == 'overview' for s in data['sections'])
    html_path = str(tmp_path / 'out.html')
    assert _main(['--html', html_path]) == 0
    assert '<!doctype html>' in open(html_path, encoding='utf-8').read()


def test_main_pdf_prints(tmp_path, monkeypatch, capsys):
    """--pdf prints the HTML to PDF through the lazy pdf helper and reports the PDF path."""
    calls = []

    def fake_pdf(html_path, out_pdf, chrome=None, timeout_s=30):
        calls.append((html_path, out_pdf))
        with open(out_pdf, 'w') as out:
            out.write('%PDF-1.4 fake')

    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_model',
                        lambda **kw: _model(tmp_path))
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_pdf', fake_pdf)
    out_pdf = str(tmp_path / 'out.pdf')
    assert _main(['--pdf', out_pdf]) == 0
    printed = capsys.readouterr().out
    assert f'PDF: {out_pdf}' in printed and calls and os.path.isfile(out_pdf)


def test_main_default_writes_the_stable_cache(tmp_path, monkeypatch, capsys):
    """The default machine-wide run writes stats.html + stats.json and prints the stable path."""
    from clacoto.tool_.tool_stats import tool_stats_report_path
    calls = []
    home = _cache_home(tmp_path, monkeypatch, calls)
    assert _main([]) == 0
    out = capsys.readouterr().out
    report = home / '.cache' / 'clacoto' / 'report'
    assert (report / 'stats.html').is_file() and (report / 'stats.json').is_file()
    assert f'HTML: {report / "stats.html"}' in out
    assert tool_stats_report_path() == str(report / 'stats.html')
    assert len(calls) == 1                                   # collected once
    assert not (report / 'stats.lock').exists()              # the lock is released


def test_main_second_run_answers_from_the_cache(tmp_path, monkeypatch, capsys):
    """A fresh cache is read, not recollected: the second run does not call the collection."""
    calls = []
    _cache_home(tmp_path, monkeypatch, calls)
    assert _main([]) == 0
    capsys.readouterr()
    assert _main([]) == 0
    assert len(calls) == 1                                   # the second run read the cache


def test_main_refresh_forces_recompute(tmp_path, monkeypatch, capsys):
    """--refresh recollects even when the cache is fresh."""
    calls = []
    _cache_home(tmp_path, monkeypatch, calls)
    assert _main([]) == 0
    capsys.readouterr()
    assert _main(['--refresh']) == 0
    assert len(calls) == 2                                   # forced a second collection


def test_main_quiet_prints_nothing(tmp_path, monkeypatch, capsys):
    """--quiet (the background form) writes the cache but prints no summary or paths."""
    calls = []
    home = _cache_home(tmp_path, monkeypatch, calls)
    assert _main(['--refresh', '--quiet']) == 0
    assert capsys.readouterr().out == ''
    assert (home / '.cache' / 'clacoto' / 'report' / 'stats.json').is_file()


def test_main_stale_cache_recomputes(tmp_path, monkeypatch, capsys):
    """A cache older than the TTL is recollected on the next default run."""
    calls = []
    home = _cache_home(tmp_path, monkeypatch, calls)
    assert _main([]) == 0
    capsys.readouterr()
    model = home / '.cache' / 'clacoto' / 'report' / 'stats.json'
    os.utime(model, (0, 0))                                  # ancient — stale
    assert _main([]) == 0
    assert len(calls) == 2


def test_main_wrong_version_recomputes(tmp_path, monkeypatch, capsys):
    """A cache of another model version is not trusted — the run recollects."""
    calls = []
    home = _cache_home(tmp_path, monkeypatch, calls)
    assert _main([]) == 0
    capsys.readouterr()
    model = home / '.cache' / 'clacoto' / 'report' / 'stats.json'
    data = json.loads(model.read_text())
    data['version'] = 999
    model.write_text(json.dumps(data))
    assert _main([]) == 0
    assert len(calls) == 2


def test_main_out_writes_a_per_project_copy(tmp_path, monkeypatch, capsys):
    """--out writes a dated per-project copy beside the stable cache; bare — the reports dir."""
    calls = []
    home = _cache_home(tmp_path, monkeypatch, calls)
    monkeypatch.setenv('TOOL_STATS_REPORTS_DIR', str(tmp_path / 'reports'))
    assert _main(['--out']) == 0
    capsys.readouterr()
    reports = list((tmp_path / 'reports').glob('stats-*.html'))
    assert len(reports) == 1                                 # a dated copy in the reports dir
    assert (home / '.cache' / 'clacoto' / 'report' / 'stats.html').is_file()
    explicit = str(tmp_path / 'copy.html')
    assert _main(['--out', explicit]) == 0
    assert os.path.isfile(explicit)


def test_main_filtered_bypasses_the_cache(tmp_path, monkeypatch, capsys):
    """A --project request collects fresh and never writes the machine-wide cache."""
    calls = []
    home = _cache_home(tmp_path, monkeypatch, calls)
    monkeypatch.setenv('TOOL_STATS_REPORTS_DIR', str(tmp_path / 'reports'))
    assert _main(['--project', 'proj']) == 0
    assert len(calls) == 1
    assert not (home / '.cache' / 'clacoto' / 'report' / 'stats.json').exists()


def test_about_copy_absent_and_present(tmp_path, monkeypatch):
    """The about page lands from the checkout, from the packaged copy (a wheel), or not at all."""
    from clacoto.tool_.tool_stats import _tool_stats_about_copy
    folder = tmp_path / 'report'
    folder.mkdir()
    # No checkout AND no packaged copy — a truly bare install: graceful absence, the menu hides.
    monkeypatch.setattr('clacoto.config_.config_root.config_root_layer_checkout', lambda path=None: None)
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_about_packaged', lambda: None)
    assert _tool_stats_about_copy(str(folder)) is False
    assert not (folder / 'about.html').exists()
    # No checkout (a wheel) but the packaged copy ships — the page lands from package data.
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_about_packaged',
                        lambda: b'<h1>Wheel about</h1>')
    assert _tool_stats_about_copy(str(folder)) is True
    assert (folder / 'about.html').read_text() == '<h1>Wheel about</h1>'
    # The checkout page wins when present (the freshest source in a dev tree).
    (folder / 'about.html').unlink()
    checkout = tmp_path / 'checkout'
    (checkout / 'docs' / 'about').mkdir(parents=True)
    (checkout / 'docs' / 'about' / 'clacoto.html').write_text('<h1>About</h1>')
    monkeypatch.setattr('clacoto.config_.config_root.config_root_layer_checkout', lambda path=None: checkout)
    assert _tool_stats_about_copy(str(folder)) is True
    assert (folder / 'about.html').read_text() == '<h1>About</h1>'


def test_about_packaged_copy_resolves():
    """The packaged About copy ships in the tree and reads back via importlib.resources (wheel route)."""
    from clacoto.tool_.tool_stats import _tool_stats_about_packaged
    data = _tool_stats_about_packaged()
    assert data is not None and b'Clacoto' in data


def test_session_cwds_transcript_fallback(tmp_path, monkeypatch):
    # a session without a recipe-journal record is filled by transcript slugs
    monkeypatch.setattr('clacoto.tool_.tool_stats.claude_session_transcript_cwd',
                        lambda sid: str(tmp_path / 'proj') if sid == 'sX' else '')
    import clacoto.tool_.tool_stats as mod
    mod._tool_stats_session_cache.clear()
    cwds = mod._tool_stats_session_cwds({'session': 'sX', 'kind': 'run'}, str(tmp_path / 'r.jsonl'))
    assert cwds['sX'] == str(tmp_path / 'proj')
    mod._tool_stats_session_cache.clear()


def test_reports_dir_env_local_and_default(tmp_path, monkeypatch):
    # without the variable — .clacoto/report inside the root; .env.local and the environment override
    from clacoto.tool_.tool_stats import tool_stats_reports_dir
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('TOOL_STATS_REPORTS_DIR', raising=False)
    # a repository without `.clacoto` — goes to ~/.cache, no layout folder is created
    assert tool_stats_reports_dir().startswith(os.path.expanduser(f'~{os.sep}.cache'
                                                                  f'{os.sep}clacoto{os.sep}report'))
    assert not (tmp_path / '.clacoto').exists()
    (tmp_path / '.clacoto').mkdir()
    assert tool_stats_reports_dir() == os.path.join(str(tmp_path), '.clacoto', 'report')
    (tmp_path / '.env.local').write_text('TOOL_STATS_REPORTS_DIR="reports/hist"\n', encoding='utf-8')
    assert tool_stats_reports_dir() == os.path.join(str(tmp_path), 'reports', 'hist')
    monkeypatch.setenv('TOOL_STATS_REPORTS_DIR', str(tmp_path / 'envdir'))
    assert tool_stats_reports_dir() == str(tmp_path / 'envdir')


def test_recipes_chain_marks(tmp_path):
    """Tool chain next to the recipe: hook colors in HTML and marks in markdown."""
    data = _collect(tmp_path)
    data['recipes'][0]['chain'] = [{'text': 'step', 'lexical': 'aaa', 'reranker': 'bbb',
                                    'reranker_score': 0.9}]
    page = tool_stats_html(data)
    # the chain fragment rides as a JSON string (quotes escaped); the colour classes survive
    assert 'chain-line' in page and 'tool-y' in page and 'ck-y' in page and 'tool-g' in page
    report = tool_stats_report(data)
    assert 'Tool chain' in report and 'aaa ✓ → bbb ✓' in report


def test_model_shape_and_sections(tmp_path):
    """The model carries version, live meta, ordered days and the eight sections with widget specs."""
    model = _model(tmp_path)
    assert model['version'] == 2 and model['meta']['mode'] == 'live'
    assert model['meta']['title'] == 'Clacoto stats'
    ids = [s['id'] for s in model['sections']]
    assert ids == ['overview', 'tools', 'search', 'recipes', 'hooks', 'tokens', 'deploy', 'projects']
    assert model['days'] and model['days'] == sorted(model['days'])
    for section in model['sections']:
        assert {'id', 'title', 'group', 'order', 'data', 'items', 'widgets'} <= set(section)
        assert all('type' in w for w in section['widgets'])


def test_model_buckets_per_day_and_project(tmp_path):
    """Runs and searches bucket per day under their own project labels, in-scope and foreign alike."""
    model = _model(tmp_path)
    overview = next(s for s in model['sections'] if s['id'] == 'overview')
    # the in-scope run and the foreign run land on different days under their own project labels
    runs = sum(b.get('runs', 0) for day in overview['data'].values() for b in day.values())
    assert runs == 2
    searches = sum(b.get('searches', 0) for day in overview['data'].values() for b in day.values())
    assert searches == 2
    projects = {p for day in overview['data'].values() for p in day}
    assert 'proj' in projects and 'other' in projects


def test_model_tools_layer_and_failures(tmp_path):
    """The tools section merges run tuples and flags catalog modules as layer, foreign tools as project."""
    model = _model(tmp_path)
    tools = next(s for s in model['sections'] if s['id'] == 'tools')
    merged = _tool_stats_aggregate(model, 'tools', model['days'])
    assert merged['metrics']['runs'] == 2
    names = set(merged['items']['tools'])
    assert 'tool_.tool_stats' in names and 'other_.thing' in names
    # the layer flag: a catalog module name is layer, a foreign project tool is not
    meta = tools['items']['tools']
    assert meta['tool_.tool_stats']['layer'] is True
    assert meta['other_.thing']['layer'] is False


def test_model_search_followed_and_zero(tmp_path):
    """Search buckets count finds, the zero-result weak search, the followed hit and the new miss group."""
    model = _model(tmp_path)
    sea = _tool_stats_aggregate(model, 'search', model['days'])
    assert sea['metrics']['finds'] == 2
    assert sea['metrics']['zero'] == 1          # the weak empty search
    assert sea['metrics']['followed'] == 1      # tool_.tool_stats ran within the window after the hit
    assert sea['metrics']['miss_events'] == 1
    assert sea['metrics']['miss_new'] == 1      # first sight of the miss group


def test_model_privacy_no_context_no_bodies(tmp_path):
    """Default shows full query texts (the report is local); --hide-queries reduces to top words.
    The miss context (the last human message) is always dropped."""
    model = _model(tmp_path)                       # default: show_queries True
    blob = json.dumps(model, ensure_ascii=False)
    assert 'what is here?' not in blob             # the miss context is always dropped
    assert 'no such module xyz' in blob            # default: the full query rides in the search log
    assert model['meta']['show_queries'] is True
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    for key, meta in sea['items'].get('misses', {}).items():
        assert 'context' not in meta
    hidden = _model(tmp_path, show_queries=False)  # --hide-queries: the shareable page
    assert hidden['meta']['show_queries'] is False
    hblob = json.dumps(hidden, ensure_ascii=False)
    assert 'no such module xyz' not in hblob       # reduced to top words
    hsea = next(s for s in hidden['sections'] if s['id'] == 'search')
    for key, meta in hsea['items'].get('misses', {}).items():
        assert 'context' not in meta
        assert 'no such module' not in key.lower()   # the group key is anonymized


def test_model_median_p95_durations(tmp_path):
    """Run durations bucket per tool; the median/p95 quantile is nearest-rank and mirrors the JS."""
    model = _model(tmp_path)
    agg = _tool_stats_aggregate(model, 'tools', model['days'])
    assert agg['tool_durs']['tool_.tool_stats'] == [1.2]   # the in-scope run's sec
    assert agg['tool_durs']['other_.thing'] == [0.0]       # the foreign run carried no sec
    assert _tool_stats_quantile([1.2], 0.5) == 1.2
    assert _tool_stats_quantile([0.0, 1.2], 0.5) == 0.0    # nearest-rank median of two
    assert _tool_stats_quantile([0.0, 1.2], 0.95) == 1.2
    assert _tool_stats_quantile([], 0.5) == 0.0
    ids = {w['id'] for w in next(s for s in model['sections'] if s['id'] == 'tools')['widgets']
           if w['type'] == 'kpi'}
    assert 'median_sec' in ids and 'p95_sec' in ids and 'avg_sec' not in ids


def test_model_words_and_anon_key():
    """Words are letter tokens of length >= 4; the anon key is a stable hash, not the text."""
    assert _tool_stats_words('No such module XYZ') == ['such', 'module']
    assert _tool_stats_top_words('No such module XYZ') == 'such module'
    assert _tool_stats_top_words('hi') == ''
    a = _tool_stats_anon_key('no such module xyz')
    assert a == _tool_stats_anon_key('no such module xyz') and len(a) == 10
    assert 'module' not in a


def test_model_window_days_all(tmp_path):
    """An 'all' collection (days=0) reports the real span in window_days, not 0."""
    model = _model(tmp_path, days=0)
    assert model['meta']['window_days'] == len(model['days']) > 0


def test_sections_searchlog_and_recipelog_vocab():
    """Search uses the console searchlog widget (no zero-result list / miss table); Recipes uses
    recipelog over the real stores. The show_queries switch changes the data labels, not the specs."""
    for show in (False, True):
        secs = _tool_stats_sections(show)
        sea = next(s for s in secs if s['id'] == 'search')
        assert any(w['type'] == 'searchlog' for w in sea['widgets'])
        assert not any(w.get('items') in ('zero_words', 'zero_queries', 'misses')
                       for w in sea['widgets'])
        rec = next(s for s in secs if s['id'] == 'recipes')
        assert any(w['type'] == 'recipelog' for w in rec['widgets'])
        assert any(w.get('id') == 'total' for w in rec['widgets'])


def test_delta_zero_to_zero_is_flat():
    """A 0->0 metric still shows a flat delta so every KPI carries a chip; 0->N is 'new'."""
    assert _tool_stats_delta(0, 0) == '0%'
    assert _tool_stats_delta(5, 0) == 'new'
    assert _tool_stats_delta(0, 5) == '-100%'
    assert _tool_stats_delta(10, 10) == '0%'
    assert _tool_stats_delta(1.0, 0.0, pp=True) == '+1.0pp'
    assert _tool_stats_delta(5, None) == ''


def test_model_summary_deltas(tmp_path):
    """The terminal summary prints the KPI lines; 'all' has no previous interval so no delta chips."""
    model = _model(tmp_path)
    text = tool_stats_summary(model, 'all')
    assert text.startswith('Clacoto stats —')
    assert 'Runs: 2' in text and 'Searches (probes excluded): 2' in text
    assert 'Not found events: 1' in text
    # "all" has no previous interval — no delta chips
    assert 'vs previous' not in text


def test_model_interval_and_previous_days(tmp_path):
    """Interval selection picks today/Nd/all and the previous span is the equal-length slice before it."""
    model = _model(tmp_path)
    days = model['days']
    assert _tool_stats_interval_days(model, 'all') == days
    assert _tool_stats_interval_days(model, 'today') == days[-1:]
    assert _tool_stats_interval_days(model, '1d') == days[-1:]
    last2 = _tool_stats_interval_days(model, '2d')
    assert last2 == days[-2:]
    prev = _tool_stats_previous_days(model, last2)
    assert prev == days[-4:-2]                  # the equal-length span immediately before
    assert _tool_stats_previous_days(model, days) == []  # "all" has no previous


def test_model_custom_range(tmp_path):
    """A custom range keeps only the days between since and until, inclusive."""
    model = _model(tmp_path)
    days = model['days']
    picked = _tool_stats_interval_days(model, 'custom', since=days[1], until=days[2])
    assert picked == [d for d in days if days[1] <= d <= days[2]]


def test_model_project_filter_narrows(tmp_path):
    """Aggregating one project drops the foreign run from the totals."""
    model = _model(tmp_path)
    all_runs = _tool_stats_aggregate(model, 'overview', model['days'])['metrics']['runs']
    proj_runs = _tool_stats_aggregate(model, 'overview', model['days'], 'proj')['metrics']['runs']
    assert all_runs == 2 and proj_runs == 1     # the foreign 'other' run drops out


def test_main_bad_interval_and_dates(tmp_path, monkeypatch, capsys):
    """An unknown interval or a non-ISO date exits 2 with an explained stderr line."""
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_model', lambda **kw: _model(tmp_path))
    assert _main(['banana']) == 2
    assert 'unknown interval' in capsys.readouterr().err
    assert _main(['--since', '12/01/2026']) == 2
    assert 'YYYY-MM-DD' in capsys.readouterr().err


def test_main_summary_and_html_path(tmp_path, monkeypatch, capsys):
    """The default run prints the summary KPIs and the written HTML path."""
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_model', lambda **kw: _model(tmp_path))
    monkeypatch.setenv('TOOL_STATS_REPORTS_DIR', str(tmp_path / 'reports'))
    assert _main(['all']) == 0
    out = capsys.readouterr().out
    assert 'Clacoto stats —' in out and 'Runs: 2' in out
    assert 'HTML: ' in out and out.rstrip().endswith('.html')


def test_model_hooks_fires_overruns_cuts(tmp_path):
    """Hook timings bucket fires per event and per check, budget overruns and record-cap cuts."""
    model = _model_j(tmp_path)
    agg = _tool_stats_aggregate(model, 'hooks', model['days'])
    m = agg['metrics']
    assert m['hook_fires'] == 2 and m['overruns'] == 2 and m['cuts'] == 1
    assert m['hook_total_ms'] == 540.5
    assert agg['items']['events']['PreToolUse:Bash'][0] == 1
    assert agg['items']['checks']['find_first'][0] == 1
    # per-check and per-event duration lists ride in tool_durs for the p50/p95 columns
    assert agg['tool_durs']['find_first'] == [8.0]
    assert agg['tool_durs']['PreToolUse:Bash'] == [20.5]


def test_model_hooks_verdicts_and_valves(tmp_path):
    """Gate verdicts split into denies/asks/cancel-once/allows; a valve release counts and names."""
    model = _model_j(tmp_path)
    agg = _tool_stats_aggregate(model, 'hooks', model['days'])
    m = agg['metrics']
    assert m['denies'] == 3 and m['asks'] == 1 and m['cancel_once'] == 1 and m['valves'] == 1
    assert m['stray_events'] == 1
    assert agg['items']['gates']['deploy'] == [1, 0, 0, 1, 1]  # deny, ask, cancel, allow, valve
    assert agg['items']['valve_names']['CLAUDE_GATE_DEPLOY_PASS'] == [1]
    assert agg['items']['stray_facts']['reminder'] == [1]


def test_model_hooks_effectiveness_funnel(tmp_path):
    """A deny converted by a search then a passing run; a valve right after a deny is flagged."""
    model = _model_j(tmp_path)
    m = _tool_stats_aggregate(model, 'hooks', model['days'])['metrics']
    assert m['denies'] == 3
    assert m['searched'] == 1       # only the find_first deny is followed by a find.show in time
    assert m['converted'] == 1      # the searched tool ran rc=0 within the window
    assert m['valve_after_deny'] == 1  # the deploy allow released by a valve right after its deny
    funnel = next(w for w in next(s for s in model['sections'] if s['id'] == 'hooks')['widgets']
                  if w['type'] == 'funnel')
    assert [s['metric'] for s in funnel['steps']] == ['denies', 'searched', 'converted']


def test_model_deploy_runs_steps_held(tmp_path):
    """Deploy steps group into runs per repo; a failed step fails the run; an ok land is held."""
    model = _model_j(tmp_path)
    agg = _tool_stats_aggregate(model, 'deploy', model['days'])
    m = agg['metrics']
    assert m['runs'] == 2 and m['ok_runs'] == 1 and m['fail_runs'] == 1
    assert m['steps_ok'] == 4 and m['steps_fail'] == 1 and m['held_pushes'] == 1
    assert agg['items']['repos']['clacoto'] == [2, 1, 1]
    assert agg['items']['steps']['land'] == [1, 0, 0]
    assert agg['tool_durs']['clacoto'] == [43.0, 31.0]  # per-run seconds: 1+40+2 and 1+30


def test_model_summary_gains_three_lines(tmp_path):
    """The terminal summary adds gate denies, converted percent and tokens in/out."""
    text = tool_stats_summary(_model_j(tmp_path), 'all')
    assert 'Gate denies: 3' in text
    assert 'Converted: 33.3%' in text
    assert 'Tokens in/out: 0/0' in text


def test_model_journal_privacy_no_text(tmp_path):
    """The observability sections carry counts and reduced keys only — no query or command text."""
    model = _model_j(tmp_path)
    blob = json.dumps(model, ensure_ascii=False)
    assert 'deploy report' not in blob   # the find.show query text does not ride along
    assert '/tmp/x.log' not in blob      # the deploy log path does not ride along


def _write(tmp_path, name, rows):
    path = str(tmp_path / name)
    with open(path, 'w', encoding='utf-8') as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + '\n')
    return path


def _journal(tmp_path):
    """A unified event journal: hook timings, gate verdicts, a converted deny, a valve release,
    a stray fact and two deploy runs (one ok, one failed)."""
    cwd = str(tmp_path / 'proj')

    def ev(kind, payload, t, session='s1'):
        return {'v': 1, 't': t, 'kind': kind, 'session': session, 'project': 'proj',
                'cwd': cwd, 'payload': payload}

    rows = [
        ev('hook.timing', {'event': 'PreToolUse:Bash', 'timings': {'find_first': 8.0, 'deploy': 12.5},
                           'total_ms': 20.5, 'budget_ms': 15.0, 'skipped': {}}, NOW - 3600),
        ev('hook.timing', {'event': 'PreToolUse:Write', 'timings': {'stray_file': 3.0},
                           'total_ms': 520.0, 'budget_ms': 500.0,
                           'skipped': {'code_review': 'stopped over the 500 ms ceiling'}}, NOW - 3000),
        ev('gate.decision', {'gate': 'find_first', 'verdict': 'deny', 'event': 'PreToolUse',
                             'key': 'Write', 'valve_used': ''}, NOW - 2800),
        ev('find.show', {'kind': 'flat', 'query': 'deploy report',
                         'steps': [{'lexical': 'clacoto.deploy_.deploy_integrate',
                                    'reranker': 'clacoto.tool_.tool_stats'}]}, NOW - 2700),
        ev('tool.run', {'name': 'clacoto.tool_.tool_stats', 'rc': 0, 'sec': 1.2}, NOW - 2650),
        ev('gate.decision', {'gate': 'deploy', 'verdict': 'deny', 'event': 'PreToolUse',
                             'key': 'git', 'valve_used': ''}, NOW - 2000),
        ev('gate.decision', {'gate': 'deploy', 'verdict': 'allow', 'event': 'PreToolUse',
                             'key': 'git', 'valve_used': 'CLAUDE_GATE_DEPLOY_PASS'}, NOW - 1900),
        ev('gate.decision', {'gate': 'code_review', 'verdict': 'ask', 'event': 'PreToolUse',
                             'key': 'Edit', 'valve_used': ''}, NOW - 1500),
        ev('gate.decision', {'gate': 'tool_exists', 'verdict': 'cancel_once', 'event': 'PreToolUse',
                             'key': 'Bash', 'valve_used': ''}, NOW - 1400),
        ev('gate.stray_file', {'fact': 'reminder', 'key': 'x.py', 'n': 2, 'files': ['x.py'],
                               'root': cwd}, NOW - 1200),
        ev('deploy.integrate', {'repo': 'clacoto', 'step': 'worktree', 'result': 'ok',
                                'seconds': 1.0, 'ok': True, 'log': '/tmp/x.log'}, NOW - 5000),
        ev('deploy.integrate', {'repo': 'clacoto', 'step': 'test', 'result': 'ok',
                                'seconds': 40.0, 'ok': True, 'log': '/tmp/x.log'}, NOW - 4900),
        ev('deploy.integrate', {'repo': 'clacoto', 'step': 'land', 'result': 'ok',
                                'seconds': 2.0, 'ok': True, 'log': '/tmp/x.log'}, NOW - 4800),
        ev('deploy.integrate', {'repo': 'clacoto', 'step': 'worktree', 'result': 'ok',
                                'seconds': 1.0, 'ok': True, 'log': '/tmp/x.log'}, NOW - 900),
        ev('deploy.integrate', {'repo': 'clacoto', 'step': 'test', 'result': 'fail',
                                'seconds': 30.0, 'ok': False, 'log': '/tmp/x.log'}, NOW - 800),
    ]
    return _write(tmp_path, 'journal.jsonl', rows)


def _model_j(tmp_path, **kwargs):
    kwargs.setdefault('journal_path', _journal(tmp_path))
    return _model(tmp_path, **kwargs)


def _journals(tmp_path):
    """Three journals of one small project: two events in scope and two foreign ones."""
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 3600, 'kind': 'find', 'project': 'tool_find_steps', 'session': 's1',
         'cwd': '', 'query': 'tool statistics',
         'hits': ['clacoto.tool_.tool_stats', 'clacoto.tool_.tool_usage'], 'n': 2, 'weak': False},
        {'t': NOW - 3500, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'clacoto.tool_.tool_stats', 'rc': 0, 'sec': 1.2},
        {'t': NOW - 7200, 'kind': 'find', 'project': 'tool_find', 'session': 's2',
         'cwd': str(tmp_path / 'proj'), 'query': 'no such module xyz',
         'hits': [], 'n': 0, 'weak': True},
        {'t': NOW - 86400 * 3, 'kind': 'run', 'project': 'other', 'session': 's9',
         'cwd': '/home/x/other', 'name': 'other_.thing', 'rc': 0},
    ])
    recipes = _write(tmp_path, 'recipes.jsonl', [
        {'t': NOW - 3600, 'session': 's1', 'cwd': str(tmp_path / 'proj'), 'kind': 'chain',
         'query': 'tool statistics',
         'steps': [{'text': 'tool statistics', 'lexical': 'clacoto.tool_.tool_stats'}],
         'saved_recipe': {'title': 'Tool report', 'similarity': 0.9}},
    ])
    missing = _write(tmp_path, 'missing.jsonl', [
        {'t': NOW - 7200, 'session': 's2', 'project': 'proj', 'cwd': str(tmp_path / 'proj'),
         'query': 'no such module xyz', 'step': 'No such module XYZ',
         'lexical': 'clacoto.tool_.tool_find', 'reranker': None, 'reranker_score': None,
         'context': 'what is here?'},
    ])
    return usage, recipes, missing


def _collect(tmp_path, **kwargs):
    usage, recipes, missing = _journals(tmp_path)
    kwargs.setdefault('days', 7)
    kwargs.setdefault('root', str(tmp_path / 'proj'))
    kwargs.setdefault('now', NOW)
    kwargs.setdefault('usage_path', usage)
    kwargs.setdefault('recipes_path', recipes)
    kwargs.setdefault('missing_path', missing)
    kwargs.setdefault('catalog', CATALOG)
    return tool_stats_collect(**kwargs)


def _model(tmp_path, **kwargs):
    usage, recipes, missing = _journals(tmp_path)
    kwargs.setdefault('days', 7)
    kwargs.setdefault('root', str(tmp_path / 'proj'))
    kwargs.setdefault('now', NOW)
    kwargs.setdefault('usage_path', usage)
    kwargs.setdefault('recipes_path', recipes)
    kwargs.setdefault('missing_path', missing)
    kwargs.setdefault('catalog', CATALOG)
    return tool_stats_model(**kwargs)


def _cache_home(tmp_path, monkeypatch, calls):
    """Point HOME at a temp folder and stand in the collection with a call counter."""
    home = tmp_path / 'home'
    home.mkdir(exist_ok=True)
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_model',
                        lambda **kw: calls.append(kw) or _model(tmp_path))
    return home


