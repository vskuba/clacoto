"""Tests for the statistics engine: collection from synthetic journals, scopes, the report forms,
the per-day report model (buckets, intervals, summary deltas), the CLI and the renderer seam.

The HTML page itself left the base for a renderer extension discovered through the
`clacoto.stats_renderer` entry-point group (module `clacoto_stats_renderer`); its rendering tests
live there. Here the page is stood in by a fake discovered renderer so the base's delegation,
cache and summary behavior are pinned without any renderer installed."""
import json
import os
import subprocess
import sys
import time
import types
from datetime import datetime
from pathlib import Path

import pytest

from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.tool_stats import (TOOL_STATS_MODEL_VERSION,
                               TOOL_STATS_ORIGIN_LABELS, _main,
                               _tool_stats_aggregate, _tool_stats_anon_key,
                               _tool_stats_delta, _tool_stats_family_days,
                               _tool_stats_interval_days,
                               _tool_stats_interval_label, _tool_stats_origin_resolver,
                               _tool_stats_previous_days, _tool_stats_project_for_cwd,
                               _tool_stats_quantile, _tool_stats_sections,
                               _tool_stats_tool_label, _tool_stats_top_words, _tool_stats_words,
                               tool_stats_collect, tool_stats_base_day_key, tool_stats_base_hour_key,
                               tool_stats_base_hour_slots, tool_stats_base_is_hour_key,
                               tool_stats_base_window, tool_stats_event_checks_count,
                               tool_stats_kpi_value,
                               tool_stats_model, tool_stats_report, tool_stats_reports_dir,
                               tool_stats_summary, tool_stats_refresh)

# The tests' "now": the shared stable clock (local noon of the run day), so report dates do not
# depend on the minute of the run and the day buckets never straddle midnight.
NOW = tool_stable_test_clock_now()


def test_event_check_counts_tally_marks_and_kinds():
    """The counts tally ok, mismatch, undeclared and pre-check rows, naming bad kinds."""
    counts = tool_stats_event_checks_count([
        {'kind': 'tool.run', 'check': 'ok'},
        {'kind': 'tool.run', 'check': 'mismatch'},
        {'kind': 'future.kind', 'check': 'undeclared'},
        {'kind': 'tool.find'}])
    assert counts == {'ok': 1, 'mismatch': 1, 'undeclared': 1, 'unmarked': 1,
                      'by_kind': {'tool.run': 1, 'future.kind': 1}}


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


def test_renderer_absent(monkeypatch):
    """When the group discovery finds nothing, the renderer seam is None."""
    from clacoto.tool_.tool_stats import tool_stats_renderer
    _no_renderer(monkeypatch)
    assert tool_stats_renderer() is None


def test_renderer_discovered_through_the_group(monkeypatch):
    """A registration discovered through the entry-point group stands in as the page writer."""
    from clacoto.tool_.tool_stats import tool_stats_renderer
    write = lambda model, path='': path
    monkeypatch.setattr('clacoto.tool_.tool_stats.clacoto_stats_renderer',
                        lambda: {'contract': 1, 'name': 'fake-renderer', 'page': write,
                                 'legacy': None, 'cli': ''})
    monkeypatch.setattr('clacoto.tool_.tool_stats.clacoto_stats_renderer_page', write)
    assert callable(tool_stats_renderer())


def test_renderer_console_only_registration(monkeypatch):
    """A registration that only names a console script is still a renderer (the CLI protocol)."""
    from clacoto.tool_.tool_stats import tool_stats_renderer
    monkeypatch.setattr('clacoto.tool_.tool_stats.clacoto_stats_renderer',
                        lambda: {'contract': 1, 'name': 'fake', 'page': None,
                                 'legacy': None, 'cli': 'fake-renderer'})
    monkeypatch.setattr('clacoto.tool_.tool_stats.clacoto_stats_renderer_page',
                        lambda model, path='': path)
    assert callable(tool_stats_renderer())


def test_render_page_seam(monkeypatch, tmp_path):
    """tool_stats_render_page forwards to the discovered writer; '' when no renderer is there."""
    from clacoto.tool_.tool_stats import tool_stats_render_page
    _no_renderer(monkeypatch)
    assert tool_stats_render_page(_model(tmp_path), str(tmp_path / 'x.html')) == ''
    _fake_renderer(monkeypatch)
    out = str(tmp_path / 'x.html')
    assert tool_stats_render_page(_model(tmp_path), out) == out
    assert open(out, encoding='utf-8').read().startswith('<!doctype html>')


def test_render_legacy_html_absent(monkeypatch, tmp_path):
    """The legacy collect-dict seam returns '' when no renderer is discovered."""
    from clacoto.tool_.tool_stats import tool_stats_render_legacy_html
    _no_renderer(monkeypatch)
    assert tool_stats_render_legacy_html(_collect(tmp_path)) == ''


def test_main_html_without_renderer_hints(monkeypatch, tmp_path, capsys):
    """An explicit --html with no renderer discovered exits 2 with one plain hint on stderr."""
    _no_renderer(monkeypatch)
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_model', lambda **kw: _model(tmp_path))
    assert _main(['--html', str(tmp_path / 'out.html')]) == 2
    err = capsys.readouterr().err
    assert 'clacoto.stats_renderer' in err and 'renderer' in err
    assert not (tmp_path / 'out.html').exists()


def test_main_default_without_renderer_shows_summary_and_hint(monkeypatch, tmp_path, capsys):
    """The default run with no renderer still caches the model and prints summary + hint."""
    calls = []
    home = _cache_home(tmp_path, monkeypatch, calls)
    _no_renderer(monkeypatch)
    assert _main([]) == 0
    out = capsys.readouterr().out
    report = home / '.cache' / 'clacoto' / 'report'
    assert (report / 'stats.json').is_file()                   # the model cache stays the base's
    assert not (report / 'stats.html').exists()                # the page is the renderer's
    assert 'Clacoto dashboard —' in out and 'clacoto.stats_renderer' in out


def test_main_json_and_files(tmp_path, monkeypatch, capsys):
    """--json prints the live model; --html delegates the page to the discovered renderer writer."""
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_model',
                        lambda **kw: _model(tmp_path))
    assert _main(['7d', '--json']) == 0
    data = json.loads(capsys.readouterr().out)
    assert data['version'] == TOOL_STATS_MODEL_VERSION and data['meta']['mode'] == 'live'
    assert any(s['id'] == 'overview' for s in data['sections'])
    _fake_renderer(monkeypatch)
    html_path = str(tmp_path / 'out.html')
    assert _main(['--html', html_path]) == 0
    assert '<!doctype html>' in open(html_path, encoding='utf-8').read()


def test_main_pdf_prints(tmp_path, monkeypatch, capsys):
    """--pdf prints the rendered page to PDF through the lazy pdf helper and reports the PDF path."""
    calls = []

    def fake_pdf(html_path, out_pdf, chrome=None, timeout_s=30):
        calls.append((html_path, out_pdf))
        with open(out_pdf, 'w') as out:
            out.write('%PDF-1.4 fake')

    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_model',
                        lambda **kw: _model(tmp_path))
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_pdf', fake_pdf)
    _fake_renderer(monkeypatch)
    out_pdf = str(tmp_path / 'out.pdf')
    assert _main(['--pdf', out_pdf]) == 0
    printed = capsys.readouterr().out
    assert f'PDF: {out_pdf}' in printed and calls and os.path.isfile(out_pdf)


def test_main_default_writes_the_stable_cache(tmp_path, monkeypatch, capsys):
    """The default machine-wide run caches stats.json and (via a renderer) stats.html, printing the path."""
    from clacoto.tool_.tool_stats import tool_stats_report_path
    calls = []
    home = _cache_home(tmp_path, monkeypatch, calls)
    _fake_renderer(monkeypatch)
    assert _main([]) == 0
    out = capsys.readouterr().out
    report = home / '.cache' / 'clacoto' / 'report'
    assert (report / 'stats.html').is_file() and (report / 'stats.json').is_file()
    # model 19: About no longer rides in the model — the cache meta keeps the `about` flag alone
    # (it controls the report's sidebar item); the page itself is the sibling copy, never embedded
    meta = json.loads((report / 'stats.json').read_text())['meta']
    assert meta['about'] is True and (report / 'about.html').is_file()
    assert 'about_html' not in meta and 'about_description' not in meta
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


def test_refresh_collects_for_the_machine_from_any_folder(tmp_path, monkeypatch):
    """A refresh started inside a project builds the model of the home, so every reader accepts it."""
    from clacoto.tool_ import tool_stats as S
    home, project = tmp_path / 'home', tmp_path / 'project'
    home.mkdir()
    (project / '.git').mkdir(parents=True)
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('CLACOTO_STATS_CACHE_DIR', str(tmp_path / 'report'))
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    monkeypatch.chdir(project)
    roots = []
    monkeypatch.setattr(S, 'tool_stats_model', lambda **_kw: roots.append(S._tool_stats_root()) or {'meta': {}})
    monkeypatch.setattr(S, '_tool_stats_cache_write', lambda model: model)
    S.tool_stats_refresh()
    assert roots == [str(home.resolve())]
    assert 'CLACOTO_PROJECT_ROOT' not in os.environ
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(project))
    S.tool_stats_refresh()
    assert roots[-1] == str(project.resolve())


def test_refresh_reuses_another_refreshers_model(tmp_path, monkeypatch):
    """A held refresh lock waits for the other refresher's cache instead of collecting a second time."""
    calls = []
    _cache_home(tmp_path, monkeypatch, calls)
    from clacoto.tool_ import tool_stats as stats
    monkeypatch.setattr(stats, 'clacoto_stats_cache_lock_acquire', lambda *a, **k: False)
    fresh = [True, False]
    monkeypatch.setattr(stats, 'clacoto_stats_cache_lock_fresh',
                        lambda *a, **k: fresh.pop(0) if fresh else False)
    model = _model(tmp_path)
    monkeypatch.setattr(stats, 'tool_stats_cached_model', lambda *a, **k: model)
    monkeypatch.setattr(stats.time, 'sleep', lambda _seconds: None)
    assert tool_stats_refresh() is model
    assert calls == []                                      # no second collection ran


def test_refresh_does_not_reuse_the_model_of_another_release(tmp_path, monkeypatch):
    """A refresh that began before a release ends after it: the new release waits for the lock and collects itself."""
    calls = []
    _cache_home(tmp_path, monkeypatch, calls)
    from clacoto.tool_ import tool_stats as stats
    locks = iter([False, True])
    monkeypatch.setattr(stats, 'clacoto_stats_cache_lock_acquire', lambda *a, **k: next(locks))
    monkeypatch.setattr(stats, 'clacoto_stats_cache_lock_fresh', lambda *a, **k: False)
    old = {**_model(tmp_path), 'built_by': '0.0.1'}
    monkeypatch.setattr(stats, 'tool_stats_cached_model', lambda *a, **k: old)
    assert tool_stats_refresh() is not old
    assert len(calls) == 1


@pytest.mark.parametrize('late', [False, True])
def test_a_spawned_refresh_does_not_wait_for_itself(tmp_path, monkeypatch, late):
    """The spawn hands the child a lock with the child's own pid, at once or a moment later: it collects."""
    from clacoto.clacoto.clacoto_stats_cache import clacoto_stats_cache_paths
    from clacoto.tool_ import tool_stats as stats
    calls = []
    _cache_home(tmp_path, monkeypatch, calls)
    lock = Path(clacoto_stats_cache_paths()[2])
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(f'{1 if late else os.getpid()} 0\n')
    naps = []

    def nap(_seconds):
        """The parent writes the pid of the child while the child waits."""
        naps.append(1)
        assert len(naps) < 3, 'it waits for itself'
        lock.write_text(f'{os.getpid()} 0\n')

    # only the clock of this module: other threads of the process sleep on the shared one
    monkeypatch.setattr(stats, 'time', types.SimpleNamespace(**{**vars(time), 'sleep': nap}))
    assert tool_stats_refresh()
    assert len(calls) == 1 and len(naps) == int(late) and not lock.exists()


def test_main_out_writes_a_per_project_copy(tmp_path, monkeypatch, capsys):
    """--out writes a dated per-project copy beside the stable cache; bare — the reports dir."""
    calls = []
    home = _cache_home(tmp_path, monkeypatch, calls)
    _fake_renderer(monkeypatch)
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
    monkeypatch.setattr('clacoto_tools.config_.config_root.config_root_layer_checkout', lambda path=None: None)
    monkeypatch.setattr('clacoto.tool_.tool_stats.docs_about_packaged', lambda: None)
    assert _tool_stats_about_copy(str(folder)) is False
    assert not (folder / 'about.html').exists()
    # No checkout (a wheel) but the packaged copy ships — the page lands from package data.
    monkeypatch.setattr('clacoto.tool_.tool_stats.docs_about_packaged',
                        lambda: b'<h1>Wheel about</h1>')
    assert _tool_stats_about_copy(str(folder)) is True
    assert (folder / 'about.html').read_text() == '<h1>Wheel about</h1>'
    # The checkout page wins when present (the freshest source in a dev tree).
    (folder / 'about.html').unlink()
    checkout = tmp_path / 'checkout'
    (checkout / 'docs' / 'reference').mkdir(parents=True)
    (checkout / 'docs' / 'reference' / 'clacoto_about.html').write_text('<h1>About</h1>')
    monkeypatch.setattr('clacoto_tools.config_.config_root.config_root_layer_checkout', lambda path=None: checkout)
    assert _tool_stats_about_copy(str(folder)) is True
    assert (folder / 'about.html').read_text() == '<h1>About</h1>'


def test_about_packaged_copy_resolves():
    """The packaged About copy ships in the tree and reads back via the public reader (wheel route)."""
    from clacoto.docs_.docs_about import docs_about_packaged
    data = docs_about_packaged()
    assert data is not None and b'Clacoto' in data


def test_about_html_public_reader_embeds_package_data(tmp_path, monkeypatch):
    """The public about reader embeds the About HTML so a report opens self-contained (wheel route).

    The page rendering itself belongs to the renderer extension; here the base's public reader is pinned: with no
    checkout it falls back to the packaged copy, and a sibling about.html is the last resort.
    """
    from clacoto.docs_.docs_about import docs_about_html
    monkeypatch.setattr('clacoto_tools.config_.config_root.config_root_layer_checkout', lambda path=None: None)
    monkeypatch.setattr('clacoto.docs_.docs_about.docs_about_packaged',
                        lambda: b'<html><body><h1>ABOUT-EMBED</h1></body></html>')
    assert 'ABOUT-EMBED' in docs_about_html('')              # the wheel route embeds package data
    # a sibling copy beside the report is the last resort when no checkout and no package copy
    monkeypatch.setattr('clacoto.docs_.docs_about.docs_about_packaged', lambda: None)
    (tmp_path / 'about.html').write_text('<h1>SIBLING</h1>', encoding='utf-8')
    assert 'SIBLING' in docs_about_html(str(tmp_path))
    assert docs_about_html(str(tmp_path / 'empty')) == ''    # nothing available — graceful empty


def test_session_cwds_transcript_fallback(tmp_path, monkeypatch):
    # a session without a recipe-journal record is filled by transcript slugs
    # (the session map lives in the `tool_stats_base` leaf; the hub keeps the re-export)
    monkeypatch.setattr('clacoto.tool_.tool_stats_base.claude_session_transcript_cwd',
                        lambda sid: str(tmp_path / 'proj') if sid == 'sX' else '')
    import clacoto.tool_.tool_stats_base as mod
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
    """Tool chain next to the recipe in the markdown report: the choice marks without colour.

    The coloured HTML chain belongs to the renderer extension now (its report tests pin it); the base keeps the
    plain markdown chain for the terminal report.
    """
    data = _collect(tmp_path)
    data['recipes'][0]['chain'] = [{'text': 'step', 'lexical': 'aaa'}]
    report = tool_stats_report(data)
    assert 'Tool chain' in report and 'aaa ✓' in report and 'bbb' not in report


def test_model_shape_and_sections(tmp_path):
    """The model carries version, live meta, ordered days and the nine sections with widget specs.

    Search: stats model shape, section specs, one-line page descriptions
    """
    model = _model(tmp_path)
    assert model['version'] == TOOL_STATS_MODEL_VERSION and model['meta']['mode'] == 'live'
    assert model['meta']['title'] == 'Clacoto dashboard'
    ids = [s['id'] for s in model['sections']]
    assert ids == ['overview', 'tools', 'search', 'recipes', 'time', 'retro', 'clacoto',
                   'code_lint', 'lekalo14', 'hooks', 'events', 'deploy']  # Events right after Hooks
    # the transcript-token feed rides outside the sections: no page draws it, the summary reads it
    assert set(model['feeds']) == {'tokens'}
    assert {'data', 'items'} <= set(model['feeds']['tokens'])
    assert model['days'] and model['days'] == sorted(model['days'])
    for section in model['sections']:
        assert ({'id', 'title', 'description', 'group', 'order', 'data', 'items',
                 'widgets'} <= set(section))
        assert all('type' in w for w in section['widgets'])
        # model 17 (owner 19.12): every page ships the one-line description the dashboard reads
        # next to the title — one short sentence fragment, no trailing period
        desc = section['description']
        assert desc and desc[0].isupper(), section['id']
        assert len(desc) <= 60 and not desc.endswith('.'), (section['id'], len(desc))


def test_model_meta_carries_project_roots(tmp_path, monkeypatch):
    """`meta.project_roots` maps each registered name to its root; empty when none is registered."""
    from clacoto.project import project_registry as reg
    import subprocess
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    root = tmp_path / 'acme'
    root.mkdir()
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    for rel in reg.PROJECT_REGISTRY_REQUIRED_FILES:
        file = root / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('', encoding='utf-8')
    reg.project_registry_register(root)
    model = _model(tmp_path)
    assert model['meta']['project_roots'] == {'acme': str(root.resolve())}


def test_model_meta_carries_the_tools_row(tmp_path):
    """Model 33: the universal tools row rides in meta — pages show it without reading the core."""
    tools = _model(tmp_path)['meta']['tools']
    assert tools['name'] == 'clacoto-tools'
    assert tools['source'] in ('missing', 'installed')
    assert bool(tools['problem']) == (not tools['fits'])


def test_model_time_section_ships_the_category_split(tmp_path):
    """Model 31: the Time page answers "where does the session time go" with the approved blocks.

    One volume + four share tiles, the ranked hbars with the previous tick, the stacked window,
    the projects table, the heat map, the ops table and the background loops; the cut-next verdict
    and flags and the threshold table are gone, as are the donut and the old notes.
    """
    section = next(s for s in _tool_stats_sections() if s['id'] == 'time')
    widgets = {w['id']: w for w in section['widgets']}
    assert section['group'] == 'Usage' and section['order'] == 6
    assert 'time_verdict' not in widgets and 'time_flags' not in widgets
    tiles = {w['id']: w for w in section['widgets'] if w['type'] == 'kpi'}
    assert set(tiles) == {'counted_hours', 'time_poll', 'time_subagent', 'time_human',
                          'time_land'}
    assert tiles['counted_hours']['metric'] == 'hr_total'
    assert tiles['time_poll']['num'] == 'hr_poll' and tiles['time_poll']['den'] == 'hr_total'
    assert tiles['time_land']['dur_tip'] == 'land'
    assert not any('goal' in w for w in tiles.values())
    from clacoto.tool_.tool_stats_time import (TOOL_STATS_TIME_ORDER,
                                               TOOL_STATS_TIME_SERIES)
    hbars = widgets['time_cats']
    assert hbars['type'] == 'hbars' and hbars['den'] == 'hr_total'
    assert [m['metric'] for m in hbars['metrics']] == ['hr_' + c for c in TOOL_STATS_TIME_ORDER]
    day = widgets['time_day']
    assert day['style'] == 'stack' and day['compare'] is True
    assert len(day['series']) == 6                  # five groups + Rest
    assert day['series'][-1]['metrics'] and 'metric' not in day['series'][-1]
    projects = widgets['time_projects']
    assert projects['type'] == 'table' and projects['items'] == 'projects'
    assert projects['metric_mode'] and projects['groups'] and projects['idle_line']
    assert projects['columns'][-1]['spark'] == 'hr_total'
    heat = widgets['time_heat']
    assert heat['type'] == 'heatmap' and heat['items'] == 'profile'
    assert heat['category'] == 'first' and heat['den'] == 'hr_total'
    assert not any('goal' in c for c in heat['categories'])
    assert heat['category'] == 'first' and len(heat['categories']) == len(TOOL_STATS_TIME_ORDER)
    assert widgets['time_ops']['tabs']['order'] == list(TOOL_STATS_TIME_ORDER)
    assert 'time_knobs' not in widgets and 'time_flags' not in widgets
    assert widgets['time_loops']['items'] == 'loops_map'
    layout = section['layout']
    slots = [layout['left']] + list(layout.get('right') or []) + list(layout.get('below') or [])
    assert set(slots) <= set(widgets), slots
    assert not [w for w in section['widgets'] if w['type'] in ('donut', 'hourbars')]
    assert 'time_note' not in widgets
    # the day chart stacks the same rows
    assert [m['metric'] for m in TOOL_STATS_TIME_SERIES][0] == 'hr_model'
    # Retro stands before Time
    retro = next(s for s in _tool_stats_sections() if s['id'] == 'retro')
    assert retro['order'] == 5


def test_model_time_buckets_from_a_transcript(tmp_path, monkeypatch):
    """The model carries the Time section end to end: day buckets, the hour profile, the ops rows."""
    from clacoto.tool_ import tool_stats_time as TT
    _iso = lambda moment: time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(moment)) + '.000Z'
    moment = NOW - 7200
    rows = [
        {'type': 'user', 'timestamp': _iso(moment), 'turnOrigin': 'human', 'promptSource': 'typed',
         'cwd': str(tmp_path / 'proj'), 'message': {'content': 'go on'}},
        {'type': 'assistant', 'timestamp': _iso(moment + 60), 'cwd': str(tmp_path / 'proj'),
         'message': {'content': [{'type': 'tool_use', 'id': 'c1', 'name': 'Bash',
                                  'input': {'command': 'pytest -q'}}]}},
        {'type': 'user', 'timestamp': _iso(moment + 660), 'cwd': str(tmp_path / 'proj'),
         'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'c1'}]}},
    ]
    folder = tmp_path / 'transcripts' / '-tmp-proj'
    folder.mkdir(parents=True)
    (folder / 's1.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n',
                                     encoding='utf-8')
    monkeypatch.setattr('clacoto.claude_.session.claude_session_transcript'
                        '.CLAUDE_SESSION_TRANSCRIPT_ROOT', str(tmp_path / 'transcripts'))
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=str(tmp_path / 'usage.jsonl'),
                             recipes_path=str(tmp_path / 'recipes.jsonl'),
                             missing_path=str(tmp_path / 'missing.jsonl'),
                             journal_path=str(tmp_path / 'journal.jsonl'),
                             tokens_cache_path=str(tmp_path / 'tok.json'),
                             outcome_cache_path=str(tmp_path / 'out.json'),
                             time_cache_path=str(tmp_path / 'time.json'))
    section = next(s for s in model['sections'] if s['id'] == 'time')
    day = time.strftime('%Y-%m-%d', time.localtime(moment))
    bucket = section['data'][day]['proj']
    assert abs(bucket['hr_tests'] - 600.0 / 3600.0) < 0.01
    assert bucket['profile'] and len(next(iter(bucket['profile'].values()))) == len(TT.TOOL_STATS_TIME_ORDER)
    assert list(section['items']['ops'].values())[0]['cat'] == 'Tests'
    assert section['data'][day]['proj']['tool_durs']['tests'] == [600.0]
    # the model embeds no conversation
    assert 'go on' not in json.dumps(section)


    """A section layout names widget ids per slot; every slot resolves to a real widget of that section."""
    model = _model(tmp_path)
    laid = {s['id'] for s in model['sections'] if s.get('layout')}
    assert {'tools', 'clacoto'} <= laid  # the reusable pattern is applied to Tools and Clacoto
    for section in model['sections']:
        # every section with a time-series chart adopts the compact layout — never a full-width giant chart
        if any(w['type'] == 'timeseries' for w in section['widgets']):
            assert section.get('layout'), section['id']
    for section in model['sections']:
        layout = section.get('layout')
        if not layout:
            continue
        assert layout['kind'] == 'chart-left-stack-right'
        ids = {w['id'] for w in section['widgets']}
        slots = ([layout['left']] + list(layout.get('left_below', []))
                 + list(layout.get('right', [])) + list(layout.get('below', [])))
        assert all(slot in ids for slot in slots)
        assert len(slots) == len(set(slots))  # a widget sits in one slot only


def test_sections_declare_default_containers_that_cover_every_block_once():
    """The base ships today's areas as the spec's default containers: every widget is in exactly
    one container (hidden ones too, so Show returns them to their default home), the Overview
    keeps the paired charts/detail widths and titleless frames, and the layout order is the
    dashboard's previous area order."""
    sections = {s['id']: s for s in _tool_stats_sections()}
    for sid, section in sections.items():
        blocks = [block for container in section['containers']
                  for block in container['blocks']]
        ids = [w['id'] for w in section['widgets']]
        assert set(blocks) == set(ids), sid
        assert len(blocks) == len(set(blocks)), sid
        assert all(container['id'] and 1 <= container['w'] <= 12
                   for container in section['containers']), sid
        assert all(container['title'] == '' for container in section['containers']), sid
    overview = sections['overview']['containers']
    assert [container['id'] for container in overview] == ['kpis', 'charts', 'side', 'wide']
    assert {container['id']: container['w'] for container in overview} == {
        'kpis': 12, 'charts': 6, 'side': 6, 'wide': 12}
    assert 'fast_cmp' in [b for c in sections['clacoto']['containers'] for b in c['blocks']]
    assert 'stop_look' in [b for c in sections['code_lint']['containers'] for b in c['blocks']]


def test_overview_activity_chart_splits_runs_into_work_kinds():
    """The redesign (20.12): the load chart answers "is the load changing?" — the day's work split
    by TOOL ORIGIN, the previous window drawn faded beside the current one.

    Three stacked series — the project's own tools, the layer's universal tools, plugin tools, in
    the owner's search order (project first), each on its own palette kind. Recipes/Searches/Misses
    left the series: recipes always read zero, searches became a total and a tile, the misses a
    tile and a flag. Six health tiles stand where the old KPI row was.
    """
    chart = next(w for w in next(s for s in _tool_stats_sections()
                                 if s['id'] == 'overview')['widgets'] if w['id'] == 'activity')
    assert [s['label'] for s in chart['series']] == ['Project tools', 'Universal tools',
                                                     'Plugin tools', 'Package tools']
    assert [s['metric'] for s in chart['series']] == ['project_runs', 'layer_runs',
                                                      'extension_runs', 'package_runs']
    kinds = [s['kind'] for s in chart['series']]
    assert len(set(kinds)) == len(kinds), kinds      # three lines — three distinct palette steps
    assert chart.get('compare') is True and chart.get('style') == 'stack'
    assert chart.get('cap') == 60 and chart.get('tip_extra', {}).get('metric') == 'failures'
    assert {t['label'] for t in chart['totals']} == {'This window', 'Project tools share',
                                                     'Searches'}
    tiles = {w['id']: w for w in next(s for s in _tool_stats_sections() if s['id'] == 'overview')
             ['widgets'] if w['type'] == 'kpi'}
    assert set(tiles) == {'integrate_ok', 'denies_converted', 'tests_full_ok', 'tool_fails',
                          'not_found', 'human_wait'}
    assert all(w.get('page') and 'goal' not in w for w in tiles.values())


def test_overview_activity_series_read_per_day_buckets(tmp_path):
    """Every activity metric is a per-day Overview bucket the chart can draw day by day.

    The origin split and the recipe runs ride in the same day×project buckets as the searches and
    the misses, so the chart's legend totals equal the aggregated KPI numbers (`_tool_stats_aggregate`
    mirrors the page's JS aggregator)."""
    day_a, day_b = NOW - 3600, NOW - 86400 - 3600
    label = lambda t: time.strftime('%Y-%m-%d', time.localtime(t))
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': day_a, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'clacoto.tool_.tool_stats', 'rc': 0, 'sec': 1.0},
        {'t': day_a, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'proj_.own_tool', 'rc': 0, 'sec': 0.5},
        {'t': day_a, 'kind': 'recipe', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'recipe': 'shot-check'},
        {'t': day_a, 'kind': 'find', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'query': 'screenshot a page',
         'hits': ['clacoto_tools.web_.web_shot'], 'n': 1, 'weak': False},
        {'t': day_b, 'kind': 'run', 'project': 'proj', 'session': 's2',
         'cwd': str(tmp_path / 'proj'), 'name': 'clacoto.tool_.tool_usage', 'rc': 0, 'sec': 0.5}])
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', [
                                 {'t': day_b, 'session': 's2', 'project': 'proj',
                                  'cwd': str(tmp_path / 'proj'), 'query': 'no such thing',
                                  'step': 'No such thing'}]),
                             journal_path=_write(tmp_path, 'j.jsonl', []),
                             tokens_cache_path=str(tmp_path / 't.json'))
    buckets = next(s for s in model['sections'] if s['id'] == 'overview')['data']
    assert {k: v for k, v in buckets[label(day_a)]['proj'].items()
            if k in ('layer_runs', 'project_runs', 'recipes_run')} == {
                'layer_runs': 1, 'project_runs': 1, 'recipes_run': 1}
    assert buckets[label(day_b)]['proj']['layer_runs'] == 1
    assert buckets[label(day_b)]['proj']['miss_events'] == 1
    metrics = _tool_stats_aggregate(model, 'overview', model['days'])['metrics']
    assert metrics['layer_runs'] == 2 and metrics['project_runs'] == 1
    assert metrics['recipes_run'] == 1 and metrics['runs'] == 3
    # the chart names no metric the Overview cannot write: the origin triple, day by day (an
    # absent key reads as a quiet day — extension_runs stands only when a plugin ran)
    chart = next(w for w in next(s for s in model['sections'] if s['id'] == 'overview')['widgets']
                 if w['id'] == 'activity')
    assert {s['metric'] for s in chart['series']} == {'project_runs', 'layer_runs',
                                                      'extension_runs', 'package_runs'}
    assert metrics['project_runs'] == 1 and metrics['layer_runs'] == 2
    assert metrics.get('extension_runs', 0) == 0


def test_model_tools_changes_widget_and_meta(tmp_path):
    """Tools page (owner 19.12 + the 20.12 redesign): the runs bar is replaced by the change
    roster, and every tool meta knows its birth run and (model 30) its repository + commit ids."""
    model = _model(tmp_path)
    tools = next(s for s in model['sections'] if s['id'] == 'tools')
    ids = [w['id'] for w in tools['widgets']]
    assert 'top_tools' not in ids and 'changes' in ids
    assert tools['layout']['below'][0] == 'changes'
    widget = next(w for w in tools['widgets'] if w['id'] == 'changes')
    assert widget['items'] == 'tools'
    assert [L['key'] for L in widget['legend']] == ['all', 'new', 'updated', 'norun', 'failing']
    assert [c['label'] for c in widget['roster']['columns']] == [
        'Tool', 'Where', 'Repo', 'Born', 'Last change', 'Commits', 'Runs', 'Failed', '']
    meta = tools['items']['tools']
    assert meta and all('run_first' in row for row in meta.values())


def test_model_buckets_per_day_and_project(tmp_path):
    """Runs and searches bucket per day under their own project labels, in-scope and foreign
    alike; the hour family (model 23) carries the last 48 h of the same rows by their own hour.

    Owner 19.12: a record whose folder is no repository the machine knows is not a project — it rides
    the leftover bucket, and its numbers still count inside "All projects" (the sums are unchanged).
    """
    model = _model(tmp_path)
    overview = next(s for s in model['sections'] if s['id'] == 'overview')
    # the in-scope run and the foreign run land on different days under their own project labels
    days = {k: day for k, day in overview['data'].items() if not tool_stats_base_is_hour_key(k)}
    runs = sum(b.get('runs', 0) for day in days.values() for b in day.values())
    assert runs == 2
    searches = sum(b.get('searches', 0) for day in days.values() for b in day.values())
    assert searches == 2
    projects = {p for day in days.values() for p in day}
    assert 'proj' in projects and 'Other' in projects
    assert 'other' not in projects          # '/home/x/other' is nobody's checkout on this machine
    foreign = sum(b.get('runs', 0) for day in days.values()
                  for p, b in day.items() if p == 'Other')
    assert foreign == 1                     # the foreign run is counted, just not as a project
    # the hour family: the recent events re-bucketed by their own hour (the 3-days-old run is
    # outside the hour slots) — the same events on a finer grid, never a double count, because
    # a selection is always one family of keys.
    hours = {k: day for k, day in overview['data'].items() if tool_stats_base_is_hour_key(k)}
    assert hours and all(k in model['hours'] for k in hours)
    assert sum(b.get('runs', 0) for day in hours.values() for b in day.values()) == 1
    assert sum(b.get('searches', 0) for day in hours.values() for b in day.values()) == 2


def test_model_tools_origin_and_failures(tmp_path):
    """The tools section merges run tuples and classifies origin: catalog modules layer, foreign project."""
    model = _model(tmp_path)
    tools = next(s for s in model['sections'] if s['id'] == 'tools')
    merged = _tool_stats_aggregate(model, 'tools', model['days'])
    assert merged['metrics']['runs'] == 2
    names = set(merged['items']['tools'])
    assert 'tool_.tool_stats' in names and 'other_.thing' in names
    # the origin: a catalog module name is layer, a foreign project tool is project (three-valued)
    meta = tools['items']['tools']
    assert meta['tool_.tool_stats']['origin'] == 'layer'
    assert meta['other_.thing']['origin'] == 'project'
    assert merged['metrics']['layer_runs'] == 1 and merged['metrics']['project_runs'] == 1


def test_model_tools_table_declares_origin_tabs():
    """The All tools table declares declarative tabs over the origin column — data, no rendering.

    The owner's Tools-page ask (18.12): All tools | Universal | Project | Extension above the
    table. The option rides in the widget spec; the base never renders it (the renderer draws
    the strip).
    """
    table = next(w for w in _tool_stats_sections()[1]['widgets'] if w['id'] == 'tools_table')
    tabs = table['tabs']
    assert tabs['key'] == 'origin' and tabs['all'] == 'All tools'
    assert tabs['order'] == ['layer', 'project', 'extension', 'package']
    assert tabs['labels'] == TOOL_STATS_ORIGIN_LABELS
    # the tab key names a real column of the table (the renderer reads the cell it shows)
    assert any(c.get('key') == tabs['key'] for c in table['columns'])


def test_tool_origin_reads_from_one_display_map(tmp_path):
    """Owner 18.12 (second ask): the origin "layer" reads "Universal" everywhere, from ONE map.

    The display word lives in `TOOL_STATS_ORIGIN_LABELS` only — the Tools origin bar legend, the
    All-tools table tabs, the table's Origin column and the Overview activity series all read it —
    while the STORED value stays `layer`: the item meta, the tab `key`/`order` and the bucket metric
    are journal and model addresses, not prose."""
    assert TOOL_STATS_ORIGIN_LABELS == {'layer': 'Universal', 'project': 'Project',
                                        'extension': 'Extension', 'package': 'Package'}
    secs = {s['id']: s for w in () for s in ()} or {s['id']: s for s in _tool_stats_sections()}
    widgets = {w['id']: w for w in secs['tools']['widgets']}
    chart = {s['metric']: s['label'] for s in widgets['runs_day']['series']}
    assert chart['layer_runs'] == TOOL_STATS_ORIGIN_LABELS['layer'] + ' tools'
    table = widgets['tools_table']
    assert table['tabs']['labels'] == TOOL_STATS_ORIGIN_LABELS
    assert table['tabs']['order'] == ['layer', 'project', 'extension', 'package']   # the order is by value
    column = next(c for c in table['columns'] if c.get('key') == 'origin')
    assert column['labels'] == TOOL_STATS_ORIGIN_LABELS
    activity = next(w for w in secs['overview']['widgets'] if w['id'] == 'activity')
    assert ([s['label'] for s in activity['series']]
            == ['Project tools', TOOL_STATS_ORIGIN_LABELS['layer'] + ' tools', 'Plugin tools',
                'Package tools'])
    # no widget spec spells the origin word for itself any more
    assert 'Layer' not in json.dumps(_tool_stats_sections())
    # and the data half still carries the stored value
    model = _model(tmp_path)
    meta = next(s for s in model['sections'] if s['id'] == 'tools')['items']['tools']
    assert any(one.get('origin') == 'layer' for one in meta.values()), meta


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
    assert 'other_.thing' not in agg['tool_durs']          # unmeasured (sec 0) stays out of the quantiles
    assert _tool_stats_quantile([1.2], 0.5) == 1.2
    assert _tool_stats_quantile([0.0, 1.2], 0.5) == 0.0    # nearest-rank median of two
    assert _tool_stats_quantile([0.0, 1.2], 0.95) == 1.2
    assert _tool_stats_quantile([], 0.5) == 0.0
    tiles = {w['id']: w for w in next(s for s in model['sections'] if s['id'] == 'tools')['widgets']
             if w['type'] == 'kpi'}
    # model 30: the run-time tile answers median in the value and p95 under it (one tile, not two)
    assert 't_time' in tiles and tiles['t_time']['stat'] == 'median' \
        and tiles['t_time']['sub_stat'] == 'p95' and 'avg_sec' not in tiles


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
        # model 30: the needs table reads the misses item map as a GROUP, never as a raw widget
        assert not any(w.get('items') in ('zero_words', 'zero_queries', 'misses')
                       for w in sea['widgets'] if w['type'] != 'needs')
        rec = next(s for s in secs if s['id'] == 'recipes')
        # the redesign dropped the saved-recipes raw log (memory records were recipes, bug 6); the
        # saved count rides a tile, and the decide-now + assembled blocks carry the chains
        assert any(w.get('metric') == 'total' for w in rec['widgets'])
        assert any(w['type'] == 'candidates' and w.get('decide') for w in rec['widgets'])
        assert any(w['type'] == 'assembled' for w in rec['widgets'])


def test_delta_zero_to_zero_is_flat():
    """A 0->0 metric still shows a flat delta so every KPI carries a chip; 0->N is 'new'."""
    assert _tool_stats_delta(0, 0) == '0%'
    assert _tool_stats_delta(5, 0) == 'new'
    assert _tool_stats_delta(0, 5) == '-100%'
    assert _tool_stats_delta(10, 10) == '0%'
    assert _tool_stats_delta(1.0, 0.0, pp=True) == '+1.0pp'
    assert _tool_stats_delta(5, None) == ''


def test_delta_tiny_baseline_floor_audit_figures():
    """Item 12: the three audited near-zero baselines show n/a, not 11,473% / 719,900% / 2,450%."""
    assert _tool_stats_delta(188.95, 1.6327) == 'n/a'      # poll total
    assert _tool_stats_delta(5.04, 0.0007) == 'n/a'        # gateway poll
    assert _tool_stats_delta(230.75, 9.0487) == 'n/a'      # gateway total
    assert _tool_stats_delta(50, 5) == '+900%'             # baseline at the floor, below 1000%
    assert _tool_stats_delta(200, 10) == 'n/a'             # 1900% hits the relative cap
    assert _tool_stats_delta(0.2, 0.0, pp=True) == '+0.2pp'    # absolute pp is not floored


def test_model_summary_deltas(tmp_path):
    """The terminal summary prints the KPI lines; 'all' has no previous interval so no delta chips."""
    model = _model(tmp_path)
    text = tool_stats_summary(model, 'all')
    assert text.startswith('Clacoto dashboard —')
    assert 'Runs: 2' in text and 'Searches (probes excluded): 2' in text
    assert 'Miss registry events: 1' in text and 'Non-zero exits:' in text and 'Failures (crashes):' in text
    # "all" has no previous interval — no delta chips
    assert 'vs previous' not in text


def test_model_interval_and_previous_days(tmp_path):
    """Interval selection picks 24h (rolling, the hour family)/Nd/all through the shared window
    helper: an Nd span is N dates with today, its previous span the N dates before them."""
    model = _model(tmp_path)
    days = model['days']
    hours = model['hours']
    assert _tool_stats_interval_days(model, 'all') == days
    assert _tool_stats_interval_days(model, '24h') == hours[-24:]
    assert _tool_stats_interval_days(model, 'today') == hours[-24:]   # the legacy name rides 24h
    assert _tool_stats_interval_days(model, '1d') == days[-1:]
    last2 = _tool_stats_interval_days(model, '2d')
    assert last2 == days[-2:]
    prev = _tool_stats_previous_days(model, last2, '2d')
    assert prev == days[-4:-2]                  # the same number of days right before it
    assert _tool_stats_previous_days(model, days, 'all') == []  # "all" has no previous
    sel = _tool_stats_interval_days(model, '24h')
    assert _tool_stats_previous_days(model, sel, '24h') == hours[-48:-24]
    # the same window answer is published for the page, without a second window formula
    wins = model['meta']['windows']
    assert wins['24h']['current'] == hours[-24:]
    assert wins['7d']['current'][0] == days[-7] and wins['7d']['current'][-1] == days[-1]


def test_shared_rolling_window_helper_boundaries():
    """The shared helper's spans at 00:30 local: 7d/1d hold exactly that many dates with today,
    the previous span is the same number of dates right before them, 24h is the hour family,
    custom is the exact chosen range and all has no previous interval."""
    now = datetime(2026, 12, 21, 0, 30, 0).timestamp()
    days = [tool_stats_base_day_key(now - i * 86400) for i in range(40, -1, -1)]
    hours = tool_stats_base_hour_slots(now)
    week = tool_stats_base_window(days, hours, now, '7d')
    assert week['family'] == 'day'
    assert week['current'][0] == '2026-12-15' and week['current'][-1] == '2026-12-21'
    assert len(week['current']) == len(week['previous']) == 7
    assert not set(week['current']) & set(week['previous'])     # no day is counted twice
    assert week['previous'][0] == '2026-12-08' and week['previous'][-1] == '2026-12-14'
    one = tool_stats_base_window(days, hours, now, '1d')
    assert one['current'] == ['2026-12-21']
    assert one['previous'] == ['2026-12-20']
    day = tool_stats_base_window(days, hours, now, '24h')
    assert day['family'] == 'hour'
    assert day['current'] == hours[-24:] and day['previous'] == hours[-48:-24]
    whole = tool_stats_base_window(days, hours, now, 'all')
    assert whole['current'] == days and whole['previous'] == []
    custom = tool_stats_base_window(days, hours, now, 'custom',
                                    '2026-12-15', '2026-12-17')
    assert custom['current'] == ['2026-12-15', '2026-12-16', '2026-12-17']
    assert custom['previous'] == ['2026-12-12', '2026-12-13', '2026-12-14']


def test_model_hour_slots_and_rolling_24h(tmp_path):
    """Model 18: `hours` lists the hour slots of the last 48 h sorted, the rolling `24h` picks
    the last 24 of them, an old saved model without hours honestly falls back to the last day."""
    model = _model(tmp_path)
    hours = model['hours']
    assert hours == sorted(hours) and hours[-1] == tool_stats_base_hour_key(NOW)
    assert tool_stats_base_hour_slots(NOW) == hours
    assert 47 <= len(hours) <= 48               # a DST day repeats one hour — dedup stands it once
    assert all(tool_stats_base_is_hour_key(k) for k in hours)
    sel = _tool_stats_interval_days(model, '24h')
    assert sel == hours[-24:]
    assert _tool_stats_interval_label(model, sel, '24h') == '24h'
    # an old saved model (no hours): the rolling window narrows to what it can show — the last day
    old = dict(model)
    old.pop('hours')
    assert _tool_stats_interval_days(old, '24h') == model['days'][-1:]
    assert _tool_stats_interval_days(old, 'today') == model['days'][-1:]
    old['meta'] = dict(model['meta'], interval='today')
    assert _tool_stats_interval_label(old, model['days'][-1:], '') == '24h'


def test_model_family_days_fallback(tmp_path):
    """The 24 h hour-key selection over a source without hour buckets (a plugin section, an old
    model) reads its touched calendar days — the terminal mirror of the page's `forSource`."""
    model = _model(tmp_path)
    sel = model['hours'][-24:]
    day_only = {'id': 'plugin', 'title': 'Plugin', 'data':
                {d: {'proj': {'runs': 1}} for d in model['days']}}
    model = dict(model, sections=model['sections'] + [day_only])
    assert _tool_stats_family_days(model, 'overview', sel) == sel   # hours stay hours
    touched = sorted({str(h)[:10] for h in sel})
    assert _tool_stats_family_days(model, 'plugin', sel) == touched
    assert _tool_stats_aggregate(model, 'plugin', sel)['metrics']['runs'] == len(touched)
    assert tool_stats_kpi_value(model, 'plugin', {'metric': 'runs'}, sel) == len(touched)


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
    _fake_renderer(monkeypatch)
    assert _main(['all']) == 0
    out = capsys.readouterr().out
    assert 'Clacoto dashboard —' in out and 'Runs: 2' in out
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
    # the pair says which hook ran on which event, so the runs and the time of one hook add up
    assert agg['items']['event_checks']['PreToolUse:Bash|find_first'] == [1, 8.0, 0]
    # per-check and per-event duration lists ride in tool_durs for the p50/p95 columns
    assert agg['tool_durs']['find_first'] == [8.0]
    assert agg['tool_durs']['PreToolUse:Bash'] == [20.5]


def test_model_hooks_verdicts_and_valves(tmp_path):
    """Hook verdicts split into denies/asks/cancel-once/allows; a valve release counts and names."""
    model = _model_j(tmp_path)
    agg = _tool_stats_aggregate(model, 'hooks', model['days'])
    m = agg['metrics']
    assert m['denies'] == 2 and m['asks'] == 1 and m['cancel_once'] == 1 and m['valves'] == 1
    # row: deny, ask, cancel, allow, valve, searched, converted, followed (data bug 7 widened it)
    assert agg['items']['hooks']['deploy'] == [1, 0, 0, 1, 1, 0, 0, 0, 0]
    assert agg['items']['valve_names']['CLAUDE_HOOK_DEPLOY_PASS'] == [1]
    assert 'stray_events' not in m and 'stray_facts' not in agg['items']


def test_model_hooks_effectiveness_funnel(tmp_path):
    """A deny converted by a search then a passing run; a valve right after a deny is flagged."""
    model = _model_j(tmp_path)
    m = _tool_stats_aggregate(model, 'hooks', model['days'])['metrics']
    assert m['denies'] == 2
    assert m['searched'] == 1       # only the find_first deny is followed by a find.show in time
    assert m['converted'] == 1      # the searched tool ran rc=0 within the window
    assert m['valve_after_deny'] == 1  # the deploy allow released by a valve right after its deny
    deny_pipe = next(w for w in next(s for s in model['sections'] if s['id'] == 'hooks')['widgets']
                     if w['id'] == 'deny_pipe')
    assert [s['metric'] for s in deny_pipe['stages'] if 'metric' in s] == \
        ['denies', 'searched', 'followed', 'second_try']
    # Data bug 7 (owner 20.12): the funnel counts stand on the HOOK row, and every base hook
    # declares what it asks for; the same hook's denies that were searched/converted/paid-for
    # by its own ask no longer hide inside a day-only number.
    g = _tool_stats_aggregate(model, 'hooks', model['days'])['items']['hooks']
    assert g['find_first'] == [1, 0, 0, 0, 0, 1, 1, 1, 0]  # the search hook: searched and answered
    assert g['deploy'] == [1, 0, 0, 1, 1, 0, 0, 0, 0]      # redirect: its tool never ran after the deny
    assert g['tool_exists'] == [0, 0, 1, 0, 0, 0, 0, 0, 0] # cancel-once is its own slot, not a deny
    meta = next(s for s in model['sections'] if s['id'] == 'hooks')['items']['hooks']
    assert meta['find_first'] == {'asks': 'ask the search before acting', 'follow': 'search',
                                  'owner': 'clacoto', 'kind': 'search', 'budget_ms': 100,
                                  'cancel_once': False}
    assert meta['deploy']['follow'] == 'deploy_integrate' and meta['deploy']['kind'] == 'redirect'


def test_hooks_page_names_hook_asks_and_puts_a_hook_block_under_denies(tmp_path):
    """The ask column counts hook decisions with verdict=ask only — the creation hook's block is
    journaled deny/cancel-once and stands in the loop row's Denies / Cancel-once, never as an
    ask; the column label, the table info and the notes say so."""
    model = _model_j(tmp_path)
    hooks = next(s for s in model['sections'] if s['id'] == 'hooks')
    table = next(w for w in hooks['widgets'] if w.get('id') == 'hooks_table')
    assert {'label': 'Hook asks', 'key': 1} in table['columns']
    assert not any(c.get('label') == 'Asks' for c in table['columns'])
    assert 'verdict=ask' in table['info'] and 'loop' in table['info']
    assert 'cancel-once' in table['info'] and 'Denies' in table['info']
    notes = next(w for w in hooks['widgets'] if w.get('id') == 'hooks_notes')
    assert any('verdict=ask' in line and 'loop' in line for line in notes['lines'])

    def decision(name, verdict, t):
        return {'v': 1, 't': t, 'kind': 'gate.decision', 'session': 's1', 'project': 'proj',
                'cwd': str(tmp_path / 'proj'),
                'payload': {'gate': name, 'verdict': verdict, 'event': 'Stop', 'key': '',
                            'valve_used': ''}}

    journal = _write(tmp_path, 'loop_journal.jsonl', [
        decision('loop', 'deny', NOW - 300),
        decision('loop', 'cancel_once', NOW - 200),
        decision('loop', 'second_try', NOW - 100)])
    model = _model_j(tmp_path, journal_path=journal)
    agg = _tool_stats_aggregate(model, 'hooks', model['days'])
    # model 34: a cancel-once is the hook's one cancel, not a deny — it never joins slot 0.
    assert agg['items']['hooks']['loop'][:3] == [1, 0, 1]     # deny, ask, cancel-once
    assert agg['items']['hooks']['loop'][8] == 1              # the second try, its own slot
    assert agg['metrics'].get('asks', 0) == 0
    assert agg['metrics']['second_try'] == 1


def test_hooks_last_slow_above_budget_not_at_budget(tmp_path):
    """hook_last.slow records only a run strictly above the check's model budget."""
    journal = _write(tmp_path, 'hook-last-budget.jsonl', [
        _hook_event(tmp_path, 'hook.timing',
                    {'event': 'PreToolUse:Bash', 'timings': {'find_first': 100.1},
                     'total_ms': 100.1, 'budget_ms': 1000.0, 'skipped': {}}, NOW - 300),
        _hook_event(tmp_path, 'hook.timing',
                    {'event': 'PreToolUse:Bash', 'timings': {'find_first': 100.0},
                     'total_ms': 100.0, 'budget_ms': 1000.0, 'skipped': {}}, NOW - 200)])
    model = _model_j(tmp_path, journal_path=journal)
    hooks = next(s for s in model['sections'] if s['id'] == 'hooks')
    assert hooks['items']['checks']['find_first']['budget_ms'] == 100
    cell = hooks['data'][tool_stats_base_day_key(NOW - 300)]['proj']
    assert cell['hook_last']['find_first']['slow'] == NOW - 300


def test_hooks_last_slow_keeps_newest_run(tmp_path):
    """Two slow runs of one hook keep the newest time, not the last row read."""
    journal = _write(tmp_path, 'hook-last-newest.jsonl', [
        _hook_event(tmp_path, 'hook.timing',
                    {'event': 'PreToolUse:Bash', 'timings': {'find_first': 130.0},
                     'total_ms': 130.0, 'budget_ms': 1000.0, 'skipped': {}}, NOW - 200),
        _hook_event(tmp_path, 'hook.timing',
                    {'event': 'PreToolUse:Bash', 'timings': {'find_first': 120.0},
                     'total_ms': 120.0, 'budget_ms': 1000.0, 'skipped': {}}, NOW - 300)])
    model = _model_j(tmp_path, journal_path=journal)
    hooks = next(s for s in model['sections'] if s['id'] == 'hooks')
    cell = hooks['data'][tool_stats_base_day_key(NOW - 200)]['proj']
    assert cell['hook_last']['find_first']['slow'] == NOW - 200


def test_hooks_last_followed_deny_has_no_not_followed(tmp_path):
    """A deny the follow rule obeys carries no not_followed; an unfollowed deny keeps its time."""
    journal = _write(tmp_path, 'hook-last-follow.jsonl', [
        _hook_event(tmp_path, 'hook.decision',
                    {'hook': 'find_first', 'verdict': 'deny', 'event': 'PreToolUse',
                     'key': 'Write', 'valve_used': ''}, NOW - 300),
        _hook_event(tmp_path, 'find.show',
                    {'kind': 'flat', 'query': 'deploy report',
                     'steps': [{'lexical': 'clacoto.tool_.tool_stats'}]}, NOW - 200),
        _hook_event(tmp_path, 'hook.decision',
                    {'hook': 'deploy', 'verdict': 'deny', 'event': 'PreToolUse',
                     'key': 'git', 'valve_used': ''}, NOW - 100)])
    model = _model_j(tmp_path, journal_path=journal)
    hooks = next(s for s in model['sections'] if s['id'] == 'hooks')
    cell = hooks['data'][tool_stats_base_day_key(NOW - 100)]['proj']
    assert 'find_first' not in cell.get('hook_last', {})
    assert cell['hook_last']['deploy'] == {'not_followed': NOW - 100}
    rows = _tool_stats_aggregate(model, 'hooks', model['days'])['items']['hooks']
    assert rows['find_first'][7] == 1 and rows['deploy'][7] == 0


def test_hooks_last_ignores_hook_without_budget(tmp_path):
    """A hook with no registered or event budget has no slow time, however long it ran."""
    journal = _write(tmp_path, 'hook-last-nobudget.jsonl', [
        _hook_event(tmp_path, 'hook.timing',
                    {'event': 'PreToolUse:Bash', 'timings': {'plugin_check': 999.0},
                     'total_ms': 999.0, 'budget_ms': 0.0, 'skipped': {}}, NOW - 300)])
    model = _model_j(tmp_path, journal_path=journal)
    hooks = next(s for s in model['sections'] if s['id'] == 'hooks')
    cell = hooks['data'][tool_stats_base_day_key(NOW - 300)]['proj']
    assert 'plugin_check' in cell['tool_durs']
    assert 'hook_last' not in cell


def test_hooks_last_absent_when_nothing_qualified(tmp_path):
    """A cell without a slow run or an unfollowed deny carries no hook_last key."""
    empty = _model_j(tmp_path, journal_path=_write(tmp_path, 'hook-last-empty.jsonl', []))
    hooks = next(s for s in empty['sections'] if s['id'] == 'hooks')
    assert not any('hook_last' in bucket
                   for by_proj in hooks['data'].values() for bucket in by_proj.values())
    journal = _write(tmp_path, 'hook-last-below.jsonl', [
        _hook_event(tmp_path, 'hook.timing',
                    {'event': 'PreToolUse:Bash', 'timings': {'find_first': 50.0},
                     'total_ms': 50.0, 'budget_ms': 1000.0, 'skipped': {}}, NOW - 300)])
    model = _model_j(tmp_path, journal_path=journal)
    hooks = next(s for s in model['sections'] if s['id'] == 'hooks')
    cell = hooks['data'][tool_stats_base_day_key(NOW - 300)]['proj']
    assert 'hook_last' not in cell


def test_hooks_last_merge_keeps_newest_across_days_and_projects(tmp_path):
    """Aggregating days or projects keeps the newest hook timestamp, never their sum."""
    model = {'days': ['2026-12-15', '2026-12-16'], 'meta': {},
             'sections': [{'id': 'hooks', 'data': {
                 '2026-12-15': {
                     'alpha': {'hook_last': {'find_first': {'slow': 100.0, 'not_followed': 40.0}}},
                     'beta': {'hook_last': {'find_first': {'slow': 300.0}}}},
                 '2026-12-16': {
                     'alpha': {'hook_last': {'find_first': {'slow': 210.0, 'not_followed': 60.0}}},
                     'beta': {'hook_last': {'find_first': {'not_followed': 500.0}}}}}}]}
    agg = _tool_stats_aggregate(model, 'hooks', model['days'])
    assert agg['items']['hook_last']['find_first'] == {'slow': 300.0, 'not_followed': 500.0}
    one = _tool_stats_aggregate(model, 'hooks', model['days'], 'alpha')
    assert one['items']['hook_last']['find_first'] == {'slow': 210.0, 'not_followed': 60.0}


def test_model_deploy_run_ids_split_back_to_back_runs(tmp_path):
    """Data bug 9: steps sharing a `run` id group as one integration; two ids are two runs —
    even a minute apart. The legacy rows (no id) keep the old gap rule untouched."""
    def rows(run, t0):
        return [{'v': 1, 't': t, 'kind': 'deploy.integrate', 'session': 's1',
                 'project': 'proj', 'cwd': str(tmp_path / 'proj'), 'payload': payload}
                for t, payload in (
                    (t0, {'repo': 'proj', 'run': run, 'step': 'worktree', 'result': 'ok',
                          'seconds': 1.0, 'ok': True, 'log': ''}),
                    (t0 + 60, {'repo': 'proj', 'run': run, 'step': 'test', 'result': 'ok',
                               'seconds': 40.0, 'ok': True, 'log': ''}),
                    (t0 + 120, {'repo': 'proj', 'run': run, 'step': 'land', 'result': 'ok',
                                'seconds': 2.0, 'ok': True, 'log': ''}))]
    first = rows('20261220-120000-1-1', NOW - 180)          # two calls of one repo, three minutes
    second = rows('20261220-120300-1-2', NOW - 30)          # apart — the old gap rule saw ONE run
    journal = _write(tmp_path, 'j-ids.jsonl', [*first, *second])
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=_write(tmp_path, 'u.jsonl', []),
                             recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=journal, roster=[],
                             tokens_cache_path=str(tmp_path / 't.json'))
    m = _tool_stats_aggregate(model, 'deploy', model['days'])['metrics']
    assert m['runs'] == 2 and m['lands'] == 2 and m['ok_runs'] == 2
    # the same stream without ids is the legacy shape: the gap rule merges it into one run
    legacy = [{**one, 'payload': {k: v for k, v in one['payload'].items() if k != 'run'}}
              for one in [*first, *second]]
    model_l = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                               usage_path=_write(tmp_path, 'u2.jsonl', []),
                               recipes_path=_write(tmp_path, 'r2.jsonl', []),
                               missing_path=_write(tmp_path, 'm2.jsonl', []),
                               journal_path=_write(tmp_path, 'j-legacy.jsonl', legacy), roster=[],
                               tokens_cache_path=str(tmp_path / 't2.json'))
    ml = _tool_stats_aggregate(model_l, 'deploy', model_l['days'])['metrics']
    assert ml['runs'] == 1 and ml['lands'] == 2            # the merged-run contradiction, kept for history


def test_model_keeps_every_release_with_its_steps(tmp_path):
    """One row per release: its steps in their order, and the installation that followed it."""
    def step(t, run, name, seconds, result='ok'):
        return {'v': 1, 't': t, 'kind': 'deploy.integrate', 'session': 's1', 'project': 'proj',
                'cwd': str(tmp_path / 'proj'),
                'payload': {'repo': 'proj', 'run': run, 'step': name, 'result': result, 'seconds': seconds,
                            'ok': result == 'ok', 'log': ''}}

    def switch(t, package, **more):
        return {'v': 1, 't': t, 'kind': 'deploy.release', 'session': 's1', 'project': 'proj',
                'cwd': str(tmp_path / 'proj'),
                'payload': {'repo': 'proj', 'action': 'switch', 'package': package, 'version_from': '1',
                            'version_to': '2', 'result': 'live', **more}}

    rows = [step(NOW - 900, 'a', 'precheck', 30.0), step(NOW - 900, 'a', 'test', 60.0, 'fail'),
            step(NOW - 900, 'a', 'land', 0.0, 'skip'),
            step(NOW - 600, 'b', 'precheck', 30.0), step(NOW - 600, 'b', 'test', 90.0),
            switch(NOW - 500, 'core', seconds=40.0), switch(NOW - 500 + 0.1, 'tools', seconds=40.0),
            step(NOW - 300, 'c', 'test', 80.0), switch(NOW - 200, 'core')]
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=_write(tmp_path, 'u-l.jsonl', []),
                             recipes_path=_write(tmp_path, 'r-l.jsonl', []),
                             missing_path=_write(tmp_path, 'm-l.jsonl', []),
                             journal_path=_write(tmp_path, 'j-l.jsonl', rows), roster=[],
                             tokens_cache_path=str(tmp_path / 't-l.json'))
    log = next(s for s in model['sections'] if s['id'] == 'deploy')['items']['release_log']
    assert [(one['ok'], one['steps']) for one in log.values()] == [
        (False, {'precheck': 30.0, 'test': 60.0}), (True, {'precheck': 30.0, 'test': 90.0, 'install': 40.0}),
        (True, {'test': 80.0})]
    assert next(iter(log.values()))['start'] == round(NOW - 990, 1)


def test_model_ranking_miss_carries_its_day(tmp_path):
    """A ranking miss (found X, ran a different Y in the same namespace) lands in its day bucket
    and its item meta names the day it first appeared and the last day it appeared."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    usage = _write(tmp_path, 'usage-rank.jsonl', [
        {'t': NOW - 7200, 'kind': 'find', 'project': 'proj', 'session': 's1',
         'cwd': str(proj), 'query': 'ranking miss query',
         'hits': ['clacoto.tool_.alpha'], 'shown': ['clacoto.tool_.alpha'], 'n': 1,
         'weak': False},
        {'t': NOW - 7100, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(proj), 'name': 'clacoto.tool_.beta', 'rc': 0, 'sec': 1.0},
    ])
    model = _model(tmp_path, usage_path=usage, root=str(proj))
    search = next(s for s in model['sections'] if s['id'] == 'search')
    day = tool_stats_base_day_key(NOW - 7200)
    buckets = search['data'][day]
    assert any(b.get('ranking_misses') == 1 for b in buckets.values())
    rows = search['items']['ranking']
    assert len(rows) == 1
    meta = next(iter(rows.values()))
    assert meta['day'] == day and meta['last_day'] == day
    assert meta['found'] == 'tool_.alpha' and meta['used'] == 'tool_.beta'


def test_model_deploy_run_carries_commits_and_first_failure(tmp_path):
    """A run with `commits` and a failed step names its first failure and its first
    error line. Old rows without the fields read
    the same way minus the facts — no invented commit count."""
    rows = [
        {'v': 1, 't': NOW - 600, 'kind': 'deploy.integrate', 'session': 's1', 'project': 'proj',
         'cwd': str(tmp_path / 'proj'),
         'payload': {'repo': 'proj', 'run': 'r1', 'step': 'pick', 'result': 'ok', 'seconds': 1.0,
                     'ok': True, 'log': '', 'commits': 3, 'reason': '', 'error': ''}},
        {'v': 1, 't': NOW - 590, 'kind': 'deploy.integrate', 'session': 's1', 'project': 'proj',
         'cwd': str(tmp_path / 'proj'),
         'payload': {'repo': 'proj', 'run': 'r1', 'step': 'test', 'result': 'fail', 'seconds': 40.0,
                     'ok': False, 'log': '', 'commits': 3, 'reason': 'suite',
                     'error': 'FAILED tests_x.py::test_it - boom\nsecond line'}},
        {'v': 1, 't': NOW - 580, 'kind': 'deploy.integrate', 'session': 's1', 'project': 'proj',
         'cwd': str(tmp_path / 'proj'),
         'payload': {'repo': 'proj', 'run': 'r1', 'step': 'land', 'result': 'skip', 'seconds': 0.0,
                     'ok': False, 'log': '', 'commits': 3, 'reason': '', 'error': ''}},
    ]
    journal = _write(tmp_path, 'j-commits.jsonl', rows)
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=_write(tmp_path, 'u-c.jsonl', []),
                             recipes_path=_write(tmp_path, 'r-c.jsonl', []),
                             missing_path=_write(tmp_path, 'm-c.jsonl', []),
                             journal_path=journal, roster=[],
                             tokens_cache_path=str(tmp_path / 't-c.json'))
    agg = _tool_stats_aggregate(model, 'deploy', model['days'])
    assert agg['metrics']['commits'] == 3
    assert agg['items']['fail_steps']['test|proj'][0] == 1
    deploy = next(s for s in model['sections'] if s['id'] == 'deploy')
    assert deploy['items']['fail_steps']['test|proj']['error'] == 'FAILED tests_x.py::test_it - boom'


def test_model_deploy_runs_steps_lands(tmp_path):
    """Deploy steps group into runs per repo; a failed step fails the run; an ok land counts as a land."""
    model = _model_j(tmp_path)
    agg = _tool_stats_aggregate(model, 'deploy', model['days'])
    m = agg['metrics']
    assert m['runs'] == 2 and m['ok_runs'] == 1 and m['fail_runs'] == 1
    assert m['steps_ok'] == 4 and m['steps_fail'] == 1 and m['lands'] == 1
    assert 'held_pushes' not in m   # the journal carries no pushed flag — pushed/held is not claimed
    assert agg['items']['repos']['clacoto'] == [2, 1, 1]
    assert agg['items']['steps']['land'] == [1, 0, 0]
    assert agg['tool_durs']['clacoto'] == [43.0, 31.0]  # per-run seconds: 1+40+2 and 1+30
    assert 'branches' not in agg['items']  # rows written before the branch fields render as-is
    deploy = next(s for s in model['sections'] if s['id'] == 'deploy')
    assert deploy['items']['repos']['clacoto'] == {}
    # the run-p95 tile reads the repo-named durations only — step durations stay out of it
    run_p95 = next(w for w in deploy['widgets'] if w.get('id') == 'run_p95')
    assert run_p95['dur_keys_of'] == 'repos'
    assert tool_stats_kpi_value(model, 'deploy', run_p95, model['days']) == 43.0


def test_model_deploy_branches(tmp_path):
    """The model carries the raw source branch in the branches map and table data."""
    cwd = str(tmp_path / 'proj')

    def ev(run, branch, step, result, seconds, t):
        return {'v': 1, 't': t, 'kind': 'deploy.integrate', 'session': 's1', 'project': 'proj',
                'cwd': cwd, 'payload': {
                    'repo': 'clacoto', 'run': run, 'step': step, 'result': result,
                    'seconds': seconds, 'ok': result == 'ok', 'log': '',
                    'branch': branch, 'branches': [branch]}}

    journal = _write(tmp_path, 'journal.jsonl', [
        ev('run-1', 'dsh/card-7', 'worktree', 'ok', 1.0, NOW - 5000),
        ev('run-1', 'dsh/card-7', 'test', 'ok', 40.0, NOW - 4900),
        ev('run-1', 'dsh/card-7', 'land', 'ok', 2.0, NOW - 4800),
        ev('run-2', 'feature', 'worktree', 'ok', 1.0, NOW - 1000),
        ev('run-2', 'feature', 'test', 'fail', 30.0, NOW - 900)])
    model = _model(tmp_path, journal_path=journal)
    deploy = next(s for s in model['sections'] if s['id'] == 'deploy')
    table = next(w for w in deploy['widgets'] if w.get('id') == 'branches_table')
    assert table['items'] == 'branches' and {'key': 'key', 'label': 'Branch'} in table['columns']
    assert all(one.get('key') != 'card' for one in table['columns'])
    assert deploy['items']['branches'] == {'dsh/card-7': {}, 'feature': {}}
    assert deploy['items']['repos']['clacoto']['branches'] == ['dsh/card-7', 'feature']
    assert 'cards' not in deploy['items']['repos']['clacoto']
    agg = _tool_stats_aggregate(model, 'deploy', model['days'])
    assert agg['items']['branches']['dsh/card-7'] == [1, 1, 0]
    assert agg['items']['branches']['feature'] == [1, 0, 1]
    assert agg['metrics']['lands'] == 1
    # the landed-branches tile counts the distinct branch names carried by OK runs — `agg: 'keys'`
    # reads slot 1 (`ok`) of the `branches` rows, not their `runs` slot — while the raw `lands`
    # stay every OK land step; the labels name land steps, never "landed heads"
    kpi = next(w for w in deploy['widgets'] if w.get('id') == 'landed_branches')
    assert kpi['items'] == 'branches' and kpi['agg'] == 'keys' and kpi['slot'] == 1
    assert tool_stats_kpi_value(model, 'deploy', kpi, model['days']) == 1
    runs_tile = next(w for w in deploy['widgets'] if w.get('id') == 'runs')
    assert runs_tile['sub'] == {'and': 'lands', 'and_label': 'land steps'}
    runs_day = next(w for w in deploy['widgets'] if w.get('id') == 'runs_day')
    assert runs_day['tip_extra'] == {'metric': 'lands', 'label': 'land steps'}
    notes = next(w for w in deploy['widgets'] if w.get('id') == 'deploy_notes')
    assert any('land steps' in line for line in notes['lines'])
    assert not any('landed heads' in line for line in notes['lines'])


def test_model_deploy_landed_branches_are_unique_and_ignore_failed_runs(tmp_path):
    """The landed-branches metric is the distinct branch names carried by OK runs: one branch on
    two landed runs counts once, a branch a failed run named never counts, and the raw land
    steps still count every OK land-step row (two here against two branches)."""
    cwd = str(tmp_path / 'proj')

    def ev(run, branches, step, result, seconds, t):
        return {'v': 1, 't': t, 'kind': 'deploy.integrate', 'session': 's1', 'project': 'proj',
                'cwd': cwd, 'payload': {
                    'repo': 'clacoto', 'run': run, 'step': step, 'result': result,
                    'seconds': seconds, 'ok': result == 'ok', 'log': '',
                    'branches': branches}}

    journal = _write(tmp_path, 'journal.jsonl', [
        ev('run-1', ['dsh/card-7'], 'worktree', 'ok', 1.0, NOW - 5001),
        ev('run-1', ['dsh/card-7'], 'land', 'ok', 2.0, NOW - 5000),
        ev('run-2', ['dsh/card-7', 'dsh/card-8'], 'worktree', 'ok', 1.0, NOW - 1001),
        ev('run-2', ['dsh/card-7', 'dsh/card-8'], 'land', 'ok', 2.0, NOW - 1000),
        ev('run-3', ['feature'], 'worktree', 'ok', 1.0, NOW - 501),
        ev('run-3', ['feature'], 'test', 'fail', 30.0, NOW - 500)])
    model = _model(tmp_path, journal_path=journal)
    deploy = next(s for s in model['sections'] if s['id'] == 'deploy')
    kpi = next(w for w in deploy['widgets'] if w.get('id') == 'landed_branches')
    agg = _tool_stats_aggregate(model, 'deploy', model['days'])
    assert agg['items']['branches']['dsh/card-7'] == [2, 2, 0]
    assert agg['items']['branches']['dsh/card-8'] == [1, 1, 0]
    assert agg['items']['branches']['feature'] == [1, 0, 1]
    assert agg['metrics']['lands'] == 2
    assert tool_stats_kpi_value(model, 'deploy', kpi, model['days']) == 2
    # a sole repo bucket answers the same union as the Branches table
    assert tool_stats_kpi_value(model, 'deploy', kpi, model['days'], project='clacoto') == 2
    # the land-step count itself stays the raw OK land rows — the uniqueness lives in the tile
    assert tool_stats_kpi_value(model, 'deploy', {'metric': 'lands'}, model['days']) == 2


def test_model_summary_gains_three_lines(tmp_path):
    """The terminal summary adds hook denies, converted percent and tokens in/out."""
    text = tool_stats_summary(_model_j(tmp_path), 'all')
    assert 'Hook denies: 2' in text
    assert 'Converted: 50.0%' in text
    assert 'Tokens in/out: 0/0' in text


def test_model_journal_privacy_no_text(tmp_path):
    """The observability sections carry counts and reduced keys only — no query or command text."""
    model = _model_j(tmp_path)
    blob = json.dumps(model, ensure_ascii=False)
    assert 'deploy report' not in blob   # the find.show query text does not ride along
    assert '/tmp/x.log' not in blob      # the deploy log path does not ride along


# --- the review fixes: origin, labels, project resolution, overview KPIs, deltas, deploy -------

def test_tool_label_dedups_repeated_segments():
    """A repeated module path segment collapses for display; the full id stays the item key."""
    assert _tool_stats_tool_label('logs_.logs_') == 'logs_'
    assert _tool_stats_tool_label('rabbit_.rabbit_') == 'rabbit_'
    assert _tool_stats_tool_label('code_.map.code_map') == 'code_.map.code_map'
    assert _tool_stats_tool_label('toy-board') == 'toy-board'


def test_model_tool_short_label_and_tooltip_key(tmp_path):
    """A run named logs_.logs_ gets the readable short label; the full id stays the item key."""
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 3600, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'logs_.logs_', 'rc': 0, 'sec': 1.0}])
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []),
                             tokens_cache_path=str(tmp_path / 't.json'))
    meta = next(s for s in model['sections'] if s['id'] == 'tools')['items']['tools']
    assert 'logs_.logs_' in meta
    assert meta['logs_.logs_']['short'] == 'logs_'


def test_an_extension_section_is_handed_the_rule_that_names_a_project(tmp_path, monkeypatch):
    """The window carries `project_of`: an extension files its rows under the same project names
    as the report and imports nothing private of the core."""
    seen = {}
    monkeypatch.setattr('clacoto.tool_.tool_stats.clacoto_stats_sections_collect',
                        lambda window: seen.update(window) or [])
    _model(tmp_path)
    folder = tmp_path / 'shop'
    folder.mkdir()
    subprocess.run(['git', 'init', '-q', str(folder)], check=True)
    assert seen['project_of'](str(folder)) == _tool_stats_project_for_cwd(str(folder), seen['root'])


def test_model_origin_three_valued(tmp_path, monkeypatch):
    """Origin is layer / project / extension: a graduated prefix and a dotless shim are extension."""
    root = tmp_path / 'extroot'
    (root / 'session').mkdir(parents=True)
    (root / 'session' / 'claude_session_goal.py').write_text('def goal():\n    pass\n', encoding='utf-8')
    (root / 'toy_').mkdir()
    (root / 'toy_' / 'toy_board_cli.py').write_text('def cli():\n    pass\n', encoding='utf-8')
    install = tmp_path / 'install'
    (install / 'bin').mkdir(parents=True)
    (install / 'bin' / 'toy-board').write_text('#!/bin/sh\n', encoding='utf-8')
    monkeypatch.setattr('clacoto.clacoto.clacoto_extensions.clacoto_extensions', lambda: [])
    monkeypatch.setattr('clacoto.clacoto.clacoto_stats_sections.clacoto_stats_plugin_tool_root_rows',
                        lambda: [(root, 'fake-ext')])
    monkeypatch.setattr('clacoto.clacoto.clacoto_stats_sections._plugin_sidecars',
                        lambda: [('fake-ext', str(install), {})])
    names = ['claude_.session.claude_session_goal', 'toy_.toy_board_cli', 'toy-board',
             'clacoto.tool_.tool_stats', 'proj_.my_tool']
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 3600, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': n, 'rc': 0, 'sec': 1.0} for n in names])
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []),
                             tokens_cache_path=str(tmp_path / 't.json'))
    meta = next(s for s in model['sections'] if s['id'] == 'tools')['items']['tools']
    assert meta['claude_.session.claude_session_goal']['origin'] == 'extension'
    assert meta['toy_.toy_board_cli']['origin'] == 'extension'
    assert meta['toy-board']['origin'] == 'extension'
    assert meta['tool_.tool_stats']['origin'] == 'layer'
    assert meta['proj_.my_tool']['origin'] == 'project'
    m = _tool_stats_aggregate(model, 'tools', model['days'])['metrics']
    assert m['extension_runs'] == 3 and m['layer_runs'] == 1 and m['project_runs'] == 1


def test_model_tools_carry_per_tool_use_days_and_band(tmp_path):
    """B6: every tool row in the item meta states its run days and use band from the same daily
    rows the Use bands count, so the table can read the 188/720-style split per tool."""
    now = tool_stable_test_clock_now()
    days = [now - i * 86400 for i in range(7)]
    names = ['tool_.daily_tool', 'tool_.most_tool', 'tool_.rare_tool']
    rows = []
    for i in range(7):
        rows.append({'t': days[i], 'kind': 'run', 'project': 'proj', 'session': f's{i}',
                     'cwd': str(tmp_path / 'proj'), 'name': names[0], 'rc': 0, 'sec': 1.0})
    for i in range(3):
        rows.append({'t': days[i], 'kind': 'run', 'project': 'proj', 'session': f'm{i}',
                     'cwd': str(tmp_path / 'proj'), 'name': names[1], 'rc': 0, 'sec': 1.0})
    rows.append({'t': days[0], 'kind': 'run', 'project': 'proj', 'session': 'r0',
                 'cwd': str(tmp_path / 'proj'), 'name': names[2], 'rc': 0, 'sec': 1.0})
    usage = _write(tmp_path, 'usage.jsonl', rows)
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=now, catalog=[],
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []), roster=[],
                             tokens_cache_path=str(tmp_path / 't.json'))
    sec = next(s for s in model['sections'] if s['id'] == 'tools')
    meta = sec['items']['tools']
    assert meta[names[0]]['use_days'] == 7 and meta[names[0]]['use_band'] == 'daily'
    assert meta[names[1]]['use_days'] == 3 and meta[names[1]]['use_band'] == 'most'
    assert meta[names[2]]['use_days'] == 1 and meta[names[2]]['use_band'] == 'rare'
    assert meta[names[0]]['last_run_day'] == time.strftime('%Y-%m-%d', time.localtime(now))
    assert sum(1 for m in meta.values() if m.get('use_days')) == 3


def test_model_origin_declared_console_script_names_the_plugin(tmp_path, monkeypatch):
    """Data bug (20.12): a plugin's console entry has no inventory module, no venv, sometimes no
    installed bin listing — the DECLARATION at the extension point is what owns the tool. A
    dotless run of a declared `console_scripts` name reads as Plugin (model 39); a plugin module
    run through `cct <module>` splits there too; universal and project tools keep their buckets."""
    root = tmp_path / 'extroot'
    (root / 'toy_').mkdir(parents=True)
    (root / 'toy_' / 'toy_board.py').write_text('def board():\n    pass\n', encoding='utf-8')
    monkeypatch.setattr('clacoto.clacoto.clacoto_extensions.clacoto_extensions', lambda: [{
        'name': 'fake-plugin', 'tool_roots': [], 'console_scripts': ['toy-board']}])
    monkeypatch.setattr('clacoto.clacoto.clacoto_stats_sections.clacoto_stats_plugin_console_scripts',
                        lambda: [])
    monkeypatch.setattr('clacoto.clacoto.clacoto_stats_sections.clacoto_stats_plugin_tool_root_rows',
                        lambda: [(root, 'fake-plugin')])
    monkeypatch.setattr('clacoto.clacoto.clacoto_stats_sections._plugin_sidecars',
                        lambda: [('fake-plugin', str(tmp_path / 'install'), {})])
    names = ['toy-board', 'toy_.toy_board', 'clacoto.tool_.tool_stats', 'proj_.own_tool']
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 3600, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': n, 'rc': 0, 'sec': 1.0} for n in names])
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []),
                             tokens_cache_path=str(tmp_path / 't.json'))
    meta = next(s for s in model['sections'] if s['id'] == 'tools')['items']['tools']
    assert meta['toy-board']['origin'] == 'extension'
    assert meta['toy_.toy_board']['origin'] == 'extension'
    assert meta['tool_.tool_stats']['origin'] == 'layer'
    assert meta['proj_.own_tool']['origin'] == 'project'
    m = _tool_stats_aggregate(model, 'tools', model['days'])['metrics']
    assert m['extension_runs'] == 2 and m['layer_runs'] == 1 and m['project_runs'] == 1

def test_model_origin_reads_the_current_floor_for_bare_run_names(tmp_path):
    """Data bug 2: a bare journal key of a layer module reads Universal, not a frozen Project.

    The dispatcher and the Bash hook write the same tool two ways (`clacoto.tool_.tool_stats`
    and `tool_.tool_stats`); the inventory folds the src layout WITH the `clacoto.` prefix, the
    journal key strips it — before the two spaces were folded to one, the bare form resolved to
    no module at all and froze the layer tool as a project tool at its first run seen."""
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 7200, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'tool_.tool_stats', 'rc': 0, 'sec': 1.0},
        {'t': NOW - 3600, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'clacoto.tool_.tool_stats', 'rc': 0, 'sec': 1.0}])
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []), roster=[],
                             tokens_cache_path=str(tmp_path / 't.json'))
    meta = next(s for s in model['sections'] if s['id'] == 'tools')['items']['tools']
    assert meta['tool_.tool_stats']['origin'] == 'layer'
    assert meta['tool_.tool_stats']['run_first'] == NOW - 7200     # the birth run stays the first
    m = _tool_stats_aggregate(model, 'tools', model['days'])['metrics']
    assert m['runs'] == 2 and m['layer_runs'] == 2 and m.get('project_runs', 0) == 0


def test_model_core_hooks_run_apart_from_tools(tmp_path):
    """Data bug 5: a module address that runs through a `gate` package is hook machinery.

    The waiter and the shadow processes of the hook chain are not tools a person picks: their
    runs bucket in a separate `hooks_run` day map and item meta, and stand out of the tool
    totals, the rates and the roster the change bar and the All-tools table read."""
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 7200, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'claude_toy.gate.claude_toy_gate_waiter',
         'rc': 0, 'sec': 1.0},
        {'t': NOW - 3600, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'claude_hook.gate.claude_hook_tool_shadow',
         'rc': 1, 'sec': 0.5},
        {'t': NOW - 1800, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'tool_.tool_stats', 'rc': 0, 'sec': 1.0}])
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []), roster=[],
                             tokens_cache_path=str(tmp_path / 't.json'))
    tools = next(s for s in model['sections'] if s['id'] == 'tools')
    agg = _tool_stats_aggregate(model, 'tools', model['days'])
    assert agg['metrics']['runs'] == 1 and agg['metrics']['failures'] == 0     # the tool count
    # rc 1 is an expected hook answer, not a crash (model 34): failures 0, non-zero exits 1.
    assert agg['metrics']['hook_runs'] == 2 and agg['metrics']['hook_failures'] == 0
    assert agg['metrics']['hook_nonzero_exits'] == 1
    assert set(agg['items']['tools']) == {'tool_.tool_stats'}                  # the roster
    shadow = 'claude_hook.gate.claude_hook_tool_shadow'
    assert agg['items']['hooks_run'][shadow] == [1, 0, 1]
    assert agg['items']['hooks_run']['claude_toy.gate.claude_toy_gate_waiter'] == [1, 0, 0]
    hmeta = tools['items']['hooks_run']
    assert set(hmeta) == {shadow, 'claude_toy.gate.claude_toy_gate_waiter'}
    assert all('origin' in one and 'run_first' in one for one in hmeta.values())
    # Item 10: even the legacy addresses are core hook machinery, never a project tool.
    assert all(one['origin'] == 'layer' for one in hmeta.values())
    # the Overview tool counts read the same exclusion
    ov = _tool_stats_aggregate(model, 'overview', model['days'])['metrics']
    assert ov['runs'] == 1 and ov['failures'] == 0
    # the page has a declared place for the collapsed group
    widget = next(w for w in tools['widgets'] if w['id'] == 'core_hooks')
    assert widget['type'] == 'table' and widget['items'] == 'hooks_run'
    assert 'core_hooks' in tools['layout']['below']


def test_model_bench_burst_is_marked_synthetic(tmp_path):
    """Data bug 6: the 6–7 Dec bench burst — the search machinery's own module label, with no
    cwd and no session — joins the synthetic family: excluded like the rows the writer has
    marked since 15.12, so the queries of a week no longer drown under a thousand repeats."""
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 7200, 'kind': 'find', 'project': 'tool_find_steps',
         'query': 'bench question one', 'hits': ['clacoto.tool_.tool_stats'], 'n': 1,
         'weak': False},
        {'t': NOW - 7100, 'kind': 'find', 'project': 'tool_find',
         'query': 'bench question two', 'hits': [], 'n': 0, 'weak': True},
        {'t': NOW - 3600, 'kind': 'find', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'query': 'a human question',
         'hits': ['clacoto.tool_.tool_stats'], 'n': 1, 'weak': False}])
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []), roster=[],
                             tokens_cache_path=str(tmp_path / 't.json'))
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    m = _tool_stats_aggregate(model, 'search', model['days'])['metrics']
    assert m['finds'] == 1 and m.get('weak', 0) == 0
    blob = json.dumps(sea['items'].get('searchlog', {}), ensure_ascii=False)
    assert 'bench question' not in blob and 'a human question' in blob
    ov = _tool_stats_aggregate(model, 'overview', model['days'])['metrics']
    assert ov['searches'] == 1


def test_model_item_cap_is_per_day_not_per_horizon(tmp_path, monkeypatch):
    """Data bug 1: the top-N cap trims EACH day bucket — an old burst cannot evict the
    selected window's items any more (the horizon-wide cap left 4 of 154 week queries)."""
    monkeypatch.setattr('clacoto.tool_.tool_stats.TOOL_STATS_ITEMS_CAP', 3)
    old = NOW - 86400 * 6
    rows = []
    for n in range(4):                      # the old day: four queries, one of them loud
        for _ in range(5 if n == 0 else 1):
            rows.append({'t': old, 'kind': 'find', 'project': 'proj', 'session': 'old',
                         'cwd': str(tmp_path / 'proj'), 'query': f'old query {n}',
                         'hits': [], 'n': 0, 'weak': True})
    for n in range(3):                      # the recent day: three quiet queries — they all stay
        rows.append({'t': NOW - 3600, 'kind': 'find', 'project': 'proj', 'session': 'new',
                     'cwd': str(tmp_path / 'proj'), 'query': f'new query {n}',
                     'hits': [], 'n': 0, 'weak': True})
    usage = _write(tmp_path, 'usage.jsonl', rows)
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []), roster=[],
                             tokens_cache_path=str(tmp_path / 't.json'))
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    day_of = lambda t: time.strftime('%Y-%m-%d', time.localtime(t))
    held = lambda d: {k for b in sea['data'][d].values() for k in (b.get('searchlog') or {})}
    assert len(held(day_of(old))) == 3          # the loud burst day is trimmed to its own top-3
    assert len(held(day_of(NOW - 3600))) == 3   # the quiet recent week keeps every query
    labels = {one['query'] for one in sea['items']['searchlog'].values()}
    assert all(f'new query {n}' in labels for n in range(3))


def test_model_roster_adds_born_but_never_run_tools(tmp_path):
    """Data bug 3: the roster knows more than the runs — a tool file git born inside the
    window joins the Tools item meta with provenance and 0 runs; nothing else moves."""
    repo = tmp_path / 'repo'
    (repo / 'src' / 'fresh_').mkdir(parents=True)
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    fresh = repo / 'src' / 'fresh_' / 'fresh_board.py'
    fresh.write_text('def fresh_board():\n    pass\n', encoding='utf-8')
    env = {**os.environ, 'GIT_AUTHOR_DATE': f'@{int(NOW - 2 * 86400)}',
           'GIT_COMMITTER_DATE': f'@{int(NOW - 2 * 86400)}'}
    subprocess.run(['git', 'add', '.'], cwd=str(repo), env=env, check=True)
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'born'],
                   cwd=str(repo), env=env, check=True)
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 3600, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'tool_.tool_stats', 'rc': 0, 'sec': 1.0}])
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []),
                             roster=[('fresh_.fresh_board', str(fresh), 'project')],
                             tokens_cache_path=str(tmp_path / 't.json'))
    tools = next(s for s in model['sections'] if s['id'] == 'tools')
    row = tools['items']['tools']['fresh_.fresh_board']
    assert row['never_run'] is True and row['git'] is True and row['origin'] == 'project'
    assert row['added'] == int(NOW - 2 * 86400) and row['commits'] == [int(NOW - 2 * 86400)]
    agg = _tool_stats_aggregate(model, 'tools', model['days'])
    assert agg['metrics']['runs'] == 1                  # a roster row measures no run
    assert set(agg['items']['tools']) == {'tool_.tool_stats'}


def test_project_for_cwd_maps_worktree_and_subfolder_to_main_repo(tmp_path):
    """A linked worktree and a repo subfolder both resolve to the main repository's name."""
    main = tmp_path / 'myproj'
    main.mkdir()
    subprocess.run(['git', 'init', '-q', str(main)], check=True)
    (main / 'f.txt').write_text('x', encoding='utf-8')
    (main / 'src').mkdir()
    subprocess.run(['git', '-C', str(main), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(main), '-c', 'user.name=t', '-c', 'user.email=t@t',
                    'commit', '-qm', 'init'], check=True)
    wt = main / '.claude' / 'worktrees' / 'card-x'
    subprocess.run(['git', '-C', str(main), 'worktree', 'add', '-q', str(wt), '-b', 'card-x'],
                   check=True)
    # the worktree lives under the collection root (a pytest tmp tree): inside root it is not synthetic
    assert _tool_stats_project_for_cwd(str(wt), root=str(main)) == 'myproj'
    assert _tool_stats_project_for_cwd(str(main / 'src'), root=str(main)) == 'myproj'
    assert _tool_stats_project_for_cwd(str(main), root=str(main)) == 'myproj'


def test_project_for_cwd_drops_synthetic_temp_paths(tmp_path):
    """/tmp and pytest temp folders are synthetic — None (drop); inside the collection root they stay."""
    assert _tool_stats_project_for_cwd('/tmp/clacoto-perf/empty') is None
    assert _tool_stats_project_for_cwd('/tmp/pytest-of-x/pytest-12/foo0') is None
    assert _tool_stats_project_for_cwd('/tmp') is None
    root = str(tmp_path / 'proj')
    assert _tool_stats_project_for_cwd(root, root=root) == 'proj'   # the report's own subject


def test_overview_summarizes_every_section_and_mirror(tmp_path):
    """The six health tiles read the sections they judge; tool_stats_kpi_value mirrors the page.

    The redesign (20.12) replaced the 19-number list with six health tiles: integrate
    lands, hook denies convert, full tests pass, tools fail, searches miss, the human waits.
    Every tile links to its `page`, carries value and change without a target threshold, and its
    value mirrors from the source section's buckets — the terminal, the acceptance and the page.
    """
    model = _model_j(tmp_path)
    days = model['days']
    ov = next(s for s in model['sections'] if s['id'] == 'overview')
    kpis = {w['id']: w for w in ov['widgets'] if w['type'] == 'kpi'}
    assert set(kpis) == {'integrate_ok', 'denies_converted', 'tests_full_ok', 'tool_fails',
                          'not_found', 'human_wait'}
    # the fold is gone: no per-section KPIs ride the Overview any more
    assert not [w for w in ov['widgets'] if w['type'] == 'kpilist']
    assert not [w for w in ov['widgets'] if str(w.get('id', '')).startswith('ext_')]
    # no tile carries a target threshold; each states only value and change
    assert all('goal' not in kpi for kpi in kpis.values())
    assert kpis['tool_fails']['invert']
    # every tile links to a section the model actually carries
    ids = {s['id'] for s in model['sections']}
    assert all(kpis[k]['page'] in ids for k in kpis)
    # the mirror: one integrate run of two lands, as the deploy buckets say
    dep = _tool_stats_aggregate(model, 'deploy', days)['metrics']
    assert tool_stats_kpi_value(model, 'overview', kpis['integrate_ok'], days) \
        == 100 * dep['ok_runs'] / dep['runs'] == 50.0
    hooks = _tool_stats_aggregate(model, 'hooks', days)['metrics']
    assert tool_stats_kpi_value(model, 'overview', kpis['denies_converted'], days) \
        == 100 * (hooks['converted'] / hooks['denies'])          # same float path as the mirror
    # the duration stat mirror: measured → the quantile; nothing measured → None (the page shows n/a)
    tools = next(s for s in model['sections'] if s['id'] == 'tools')
    med = next(w for w in tools['widgets'] if w.get('id') == 't_time')
    assert tool_stats_kpi_value(model, 'tools', med, days) == 1.2


def test_kpi_median_none_when_nothing_measured(tmp_path):
    """A section whose runs all carry sec 0 has no measured median — None, never a fake 0."""
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 3600, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'clacoto.tool_.tool_stats', 'rc': 0}])
    model = tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []),
                             tokens_cache_path=str(tmp_path / 't.json'))
    tools = next(s for s in model['sections'] if s['id'] == 'tools')
    med = next(w for w in tools['widgets'] if w.get('id') == 't_time')
    assert tool_stats_kpi_value(model, 'tools', med, model['days']) is None


def test_summary_dash_when_previous_interval_empty(tmp_path):
    """Data only in the last days: the previous 7d interval is empty → the delta is '—', not 'new'."""
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 86400, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'clacoto.tool_.tool_stats', 'rc': 0, 'sec': 1.0}])
    model = tool_stats_model(days=30, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []),
                             tokens_cache_path=str(tmp_path / 't.json'))
    text = tool_stats_summary(model, '7d')
    assert 'Runs: 1 (—)' in text


def test_summary_prints_value_and_change_without_a_goal_verdict(tmp_path):
    """The terminal summary stays to `name: value (delta)`; it lights no status by a target."""
    text = tool_stats_summary(_model_j(tmp_path), 'all')
    lines = text.splitlines()
    assert lines[0].startswith('Clacoto dashboard —')
    assert lines[1:]
    for line in lines[1:]:
        assert ': ' in line, line
        assert 'goal' not in line.lower(), line


def test_summary_new_when_metric_new_but_section_had_data(tmp_path):
    """A metric that is itself new reads 'new' while the section did carry other data before."""
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 86400 * 10, 'kind': 'run', 'project': 'proj', 'session': 's0',
         'cwd': str(tmp_path / 'proj'), 'name': 'clacoto.tool_.tool_stats', 'rc': 0, 'sec': 1.0},
        {'t': NOW - 86400, 'kind': 'find', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'query': 'tool statistics',
         'hits': ['clacoto.tool_.tool_stats'], 'n': 1, 'weak': False}])
    model = tool_stats_model(days=30, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []),
                             tokens_cache_path=str(tmp_path / 't.json'))
    text = tool_stats_summary(model, '7d')
    assert 'Searches (probes excluded): 1 (new)' in text


def test_deploy_skip_only_step_hidden_and_unmeasured(tmp_path):
    """A step that only ever skipped carries no duration; the step line measures what ran."""
    cwd = str(tmp_path / 'proj')

    def ev(step, result, seconds, t):
        return {'v': 1, 't': t, 'kind': 'deploy.integrate', 'session': 's1', 'project': 'proj',
                'cwd': cwd, 'payload': {'repo': 'clacoto', 'step': step, 'result': result,
                                        'seconds': seconds, 'ok': result == 'ok', 'log': ''}}
    journal = _write(tmp_path, 'journal.jsonl', [
        ev('lint', 'skip', 0.0, NOW - 5000),
        ev('test', 'ok', 40.0, NOW - 4900),
        ev('land', 'ok', 2.0, NOW - 4800)])
    model = _model(tmp_path, journal_path=journal)
    deploy = next(s for s in model['sections'] if s['id'] == 'deploy')
    steps_pipe = next(w for w in deploy['widgets'] if w.get('id') == 'steps_pipe')
    assert steps_pipe.get('durs') is True and steps_pipe.get('items') == 'steps'
    agg = _tool_stats_aggregate(model, 'deploy', model['days'])
    assert agg['items']['steps']['lint'] == [0, 0, 1]      # the skip is counted...
    assert 'lint' not in agg['tool_durs']                  # ...but carries no measured duration
    assert agg['tool_durs']['test'] == [40.0]
    assert agg['metrics']['lands'] == 1


def test_confident_metric_is_the_single_journal_verdict_count(tmp_path):
    """One confident metric: the journal find.show verdict count; the Overview reads the same number."""
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 3600, 'kind': 'find', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'query': 'a query', 'hits': ['clacoto.tool_.tool_stats'],
         'n': 1, 'best': 0.95}])
    journal = _write(tmp_path, 'journal.jsonl', [
        {'v': 1, 't': NOW - 3500, 'kind': 'find.show', 'session': 's1', 'project': 'proj',
         'cwd': str(tmp_path / 'proj'),
         'payload': {'kind': 'flat', 'query': 'a query',
                     'steps': [{'lexical': 'clacoto.tool_.tool_stats', 'verdict': 'confident'}]}}])
    model = _model(tmp_path, usage_path=usage, journal_path=journal,
                   recipes_path=_write(tmp_path, 'r.jsonl', []),
                   missing_path=_write(tmp_path, 'm.jsonl', []))
    days = model['days']
    sea = _tool_stats_aggregate(model, 'search', days)['metrics']
    assert sea['shown_confident'] == 1 and sea['shown'] == 1
    assert 'confident' not in sea                       # the duplicate usage-find count is gone
    search = next(s for s in model['sections'] if s['id'] == 'search')
    ids = [w.get('id') for w in search['widgets']]
    # model 30: the confident rate is no longer a top tile — the pipeline's Ranking stage reads it;
    # the metric is still the journal's own single count (the duplicate usage-find count stays gone)
    assert 'confident_rate' not in ids and 'confident' not in ids
    stage = next(s for s in next(w for w in search['widgets'] if w['type'] == 'pipeline')['stages']
                 if s.get('step', '').endswith('Ranking'))
    confident = next(r for r in stage['rows'] if r.get('num') == 'shown_confident')
    assert confident['den'] == 'shown_verdict'
    assert 100 * sea['shown_confident'] / sea['shown_verdict'] == 100.0


def test_agent_choice_outcomes_count_on_the_search_page(tmp_path):
    """find.choice events land in the Search page chosen/none_fit metrics and per-search map."""
    journal = _write(tmp_path, 'journal.jsonl', [
        {'v': 1, 't': NOW - 3500, 'kind': 'find.choice', 'session': 's1', 'project': 'proj',
         'cwd': str(tmp_path / 'proj'),
         'payload': {'search_id': 'sid-chosen', 'query': 'paint fence',
                     'outcome': 'chosen:acme_.paint', 'tool': 'acme_.paint', 'name': 'paint',
                     'run': 'cct acme_.paint', 'cwd': str(tmp_path / 'proj')}},
        {'v': 1, 't': NOW - 3400, 'kind': 'find.choice', 'session': 's1', 'project': 'proj',
         'cwd': str(tmp_path / 'proj'),
         'payload': {'search_id': 'sid-none', 'query': 'send a fax', 'outcome': 'none_fit',
                     'tool': '', 'name': '', 'run': '', 'cwd': str(tmp_path / 'proj')}}])
    model = _model(tmp_path, journal_path=journal,
                   usage_path=_write(tmp_path, 'u.jsonl', []),
                   recipes_path=_write(tmp_path, 'r.jsonl', []),
                   missing_path=_write(tmp_path, 'm.jsonl', []))
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    metrics = _tool_stats_aggregate(model, 'search', model['days'])['metrics']
    assert metrics.get('chosen') == 1 and metrics.get('none_fit') == 1
    choices = sea['items']['choices']
    assert choices['sid-chosen']['tool'] == 'acme_.paint'
    assert choices['sid-chosen']['outcome'] == 'chosen:acme_.paint'
    assert choices['sid-none']['outcome'] == 'none_fit'


def test_used_after_pick_overrides_none_fit_once_in_stats(tmp_path):
    """A later offered run links inside the window; stats count one effective outcome and its rank."""
    root = tmp_path / 'proj'
    journal = _write(tmp_path, 'journal.jsonl', [
        {'v': 1, 't': NOW - 3500, 'kind': 'find.show', 'session': 's1', 'project': 'proj',
         'cwd': str(root),
         'payload': {'kind': 'flat', 'query': 'screenshot of a web page', 'search_id': 'sid-link',
                     'choices': [
                         {'tool': 'acme_.first', 'label': 'first', 'summary': 'First.',
                          'run': 'cct acme_.first'},
                         {'tool': 'acme_.paint', 'label': 'paint', 'summary': 'Paint.',
                          'run': 'cct acme_.paint'}]}},
        {'v': 1, 't': NOW - 3400, 'kind': 'find.choice', 'session': 's1', 'project': 'proj',
         'cwd': str(root),
         'payload': {'search_id': 'sid-link', 'query': 'screenshot of a web page',
                     'outcome': 'none_fit', 'cwd': str(root)}},
        {'v': 1, 't': NOW - 3450, 'kind': 'find.choice', 'session': 's2', 'project': 'proj',
         'cwd': str(root),
         'payload': {'search_id': 'sid-miss', 'query': 'another miss',
                     'outcome': 'none_fit', 'cwd': str(root)}},
        {'v': 1, 't': NOW - 3300, 'kind': 'tool.run', 'session': 's1', 'project': 'proj',
         'cwd': str(root), 'payload': {'name': 'acme_.paint', 'rc': 0}}])
    model = _model(tmp_path, journal_path=journal,
                   usage_path=_write(tmp_path, 'u.jsonl', []),
                   recipes_path=_write(tmp_path, 'r.jsonl', []),
                   missing_path=_write(tmp_path, 'm.jsonl', []))
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    metrics = _tool_stats_aggregate(model, 'search', model['days'])['metrics']
    assert metrics.get('used_after_pick') == 1
    assert metrics.get('none_fit', 0) == 1 and metrics.get('chosen', 0) == 0
    assert metrics.get('choice_total') == 2 and metrics.get('choice_picked') == 1
    assert metrics.get('choice_ranked') == 1 and metrics.get('choice_rank1', 0) == 0
    row = sea['items']['choices']['sid-link']
    assert row['outcome'] == 'used_after_pick' and row['rank'] == 2
    assert row['picked_from_list'] is True and row['rank_1'] is False
    assert 'none_fit' in row['note'] and row['overrides'] == 'none_fit'


def test_confident_rate_denominator_is_verdict_carrying_shows_only(tmp_path):
    """The confident rate divides by verdict-carrying shows, not every show: a verdict-less old
    search cannot say confident and must not drag the rate toward zero."""
    journal = _write(tmp_path, 'journal.jsonl', [
        {'v': 1, 't': NOW - 3500, 'kind': 'find.show', 'session': 's1', 'project': 'proj',
         'cwd': str(tmp_path / 'proj'),
         'payload': {'kind': 'flat', 'query': 'new',
                     'steps': [{'lexical': 'clacoto.tool_.tool_stats', 'verdict': 'confident'}]}},
        {'v': 1, 't': NOW - 7200, 'kind': 'find.show', 'session': 's1', 'project': 'proj',
         'cwd': str(tmp_path / 'proj'),
         'payload': {'kind': 'flat', 'query': 'old',
                     'steps': [{'lexical': 'clacoto.tool_.tool_stats'}]}}])
    model = _model(tmp_path, journal_path=journal,
                   recipes_path=_write(tmp_path, 'r.jsonl', []),
                   missing_path=_write(tmp_path, 'm.jsonl', []))
    days = model['days']
    sea = _tool_stats_aggregate(model, 'search', days)['metrics']
    assert sea['shown'] == 2 and sea['shown_verdict'] == 1 and sea['shown_confident'] == 1
    search = next(s for s in model['sections'] if s['id'] == 'search')
    # model 30: the confident rate is a pipeline row; its honest denominator is the verdict-carrying
    # shows, not every show. The row declares den=shown_verdict; the rate mirror divides by it.
    stage = next(s for s in next(w for w in search['widgets'] if w['type'] == 'pipeline')['stages']
                 if s.get('step', '').endswith('Ranking'))
    row = next(r for r in stage['rows'] if r.get('num') == 'shown_confident')
    assert row['den'] == 'shown_verdict'
    assert tool_stats_kpi_value(model, 'search', {'num': 'shown_confident', 'den': 'shown_verdict',
                                                  'format': 'pct'}, days) == 100.0  # 1 of 1, not 1 of 2


def test_learned_alias_maps_legacy_label_to_the_session_project(tmp_path):
    """A legacy label ('old-label') with no cwd joins the project another record of its session resolved to."""
    acme = tmp_path / 'acme-service-ai'
    _installed_project(acme)                                       # a current owned project
    usage = _write(tmp_path, 'usage.jsonl', [
        # a modern record of session s1 carries a cwd that resolves to acme-service-ai
        {'t': NOW - 3600, 'kind': 'run', 'project': 'acme-service-ai', 'session': 's1',
         'cwd': str(acme), 'name': 'clacoto.tool_.tool_stats', 'rc': 0},
        # a legacy record of the SAME session: no cwd, only the old label 'old-label'
        {'t': NOW - 7200, 'kind': 'run', 'project': 'old-label', 'session': 's1',
         'cwd': '', 'name': 'clacoto.tool_.tool_usage', 'rc': 0}])
    model = tool_stats_model(days=7, root=str(tmp_path), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []),
                             tokens_cache_path=str(tmp_path / 't.json'))
    projects = model['meta']['projects']
    assert 'acme-service-ai' in projects
    assert 'old-label' not in projects                  # the legacy label was aliased, not kept
    ov = _tool_stats_aggregate(model, 'overview', model['days'], 'acme-service-ai')['metrics']
    assert ov['runs'] == 2                              # both records counted under the one project


def test_legacy_label_the_machine_does_not_know_is_other(tmp_path):
    """A label with no folder and no session alias names no project: it goes to the leftover bucket.

    The selector lists projects, not whatever a journal wrote. 'old-label' is not a checkout
    anywhere on this machine (no hard-coded mapping rescues it), so its run counts inside
    "All projects" but is never offered — and the label of a real project on disk still resolves.
    """
    shop = tmp_path / 'shop-api'               # a connected owned project: the label answers itself
    _installed_project(shop)
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 3600, 'kind': 'run', 'project': 'shop-api', 'session': 's9',
         'cwd': '', 'name': 'clacoto.tool_.tool_stats', 'rc': 0},
        {'t': NOW - 3500, 'kind': 'run', 'project': 'no-such-project-xyz', 'session': 's8',
         'cwd': '', 'name': 'clacoto.tool_.tool_usage', 'rc': 0}])
    model = tool_stats_model(days=7, root=str(tmp_path), now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=_write(tmp_path, 'r.jsonl', []),
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=_write(tmp_path, 'j.jsonl', []),
                             tokens_cache_path=str(tmp_path / 't.json'))
    assert 'shop-api' in model['meta']['projects']
    assert 'no-such-project-xyz' not in model['meta']['project_keys']
    assert 'Other' in model['meta']['project_keys']       # the unresolvable record, kept in the sums
    ov = _tool_stats_aggregate(model, 'overview', model['days'], '')['metrics']
    assert ov['runs'] == 2                                # and its work still counts


def test_find_show_synthetic_cwd_kept_under_other(tmp_path):
    """A find.show from a temp cwd of a session no project knows is under 'Other', never a None key."""
    journal = _write(tmp_path, 'journal.jsonl', [
        {'v': 1, 't': NOW - 3500, 'kind': 'find.show', 'session': 'nowhere', 'project': 'proj',
         'cwd': '/tmp/clacoto-synthetic/empty',
         'payload': {'kind': 'flat', 'query': 'q',
                     'steps': [{'lexical': 'clacoto.tool_.tool_stats', 'verdict': 'confident'}]}}])
    model = _model(tmp_path, journal_path=journal)
    assert None not in model['meta']['project_keys']
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    day = next(iter(sea['data']))
    assert 'Other' in sea['data'][day]                     # the leftover bucket, never a None key
    assert sea['data'][day]['Other']['shown_confident'] == 1
    assert 'Other' not in model['meta']['projects']        # and it is never offered as a project


def test_search_counts_real_finds_and_shows_each_once(tmp_path):
    """Regression on a synthetic journal with known counts: Searches counts both actors — the
    agent's real finds and the cards' (subagents') — while probes and smoke stay out of both
    halves; Cards shown counts each live find.show exactly once — the dual-write lands the same
    show in both the recipes stream and the journal, so it must not be counted twice, and a
    legacy recipe whose journal twin is marked synthetic must not slip through. Known: 5 agent
    searches (4 real + 1 `dsh-*` worktree, the agent's own work), 2 subagent searches, 4 live
    shows (3 dual-written + 1 journal-only)."""
    cwd = str(tmp_path / 'proj')
    hit = ['clacoto.tool_.tool_stats']
    usage = _write(tmp_path, 'usage.jsonl', [
        {'t': NOW - 3600, 'kind': 'find', 'project': 'proj', 'session': 's1', 'cwd': cwd,
         'query': 'alpha tool', 'hits': hit, 'n': 1, 'best': 0.9},
        {'t': NOW - 3500, 'kind': 'find', 'project': 'proj', 'session': 's1', 'cwd': cwd,
         'query': 'beta tool', 'hits': hit, 'n': 1, 'best': 0.8},
        {'t': NOW - 3400, 'kind': 'find', 'project': 'proj', 'session': 's1', 'cwd': cwd,
         'query': 'gamma tool', 'hits': hit, 'n': 1, 'best': 0.7},
        {'t': NOW - 3300, 'kind': 'find', 'project': 'proj', 'session': 's1', 'cwd': cwd,
         'query': 'delta tool', 'hits': hit, 'n': 1, 'best': 0.6},
        # synthetic finds the page must not count: probe, subagent, board card, smoke, worktree
        {'t': NOW - 3200, 'kind': 'find', 'project': 'proj', 'session': 's1', 'cwd': cwd,
         'query': 'probe q', 'hits': hit, 'n': 1, 'synthetic': True, 'origin': 'probe'},
        {'t': NOW - 3100, 'kind': 'find', 'project': 'proj', 'session': 's1', 'cwd': cwd,
         'query': 'sub q', 'hits': hit, 'n': 1, 'synthetic': True, 'origin': 'dsh-subagent'},
        {'t': NOW - 3000, 'kind': 'find', 'project': 'proj', 'session': 'continuous-abc',
         'cwd': cwd, 'query': 'board q', 'hits': hit, 'n': 1},
        {'t': NOW - 2900, 'kind': 'find', 'project': 'proj', 'session': 's1',
         'cwd': '/tmp/deploy_smoke_x', 'query': 'smoke q', 'hits': hit, 'n': 1},
        {'t': NOW - 2800, 'kind': 'find', 'project': 'proj', 'session': 's1',
         'cwd': '/home/x/.claude/worktrees/dsh-foo', 'query': 'wt q', 'hits': hit, 'n': 1},
    ])
    conf = [{'lexical': 'clacoto.tool_.tool_stats', 'verdict': 'confident'}]
    weak = [{'lexical': 'clacoto.tool_.tool_stats', 'verdict': 'weak'}]
    nover = [{'lexical': 'clacoto.tool_.tool_stats'}]

    def show(t, query, steps, **flags):
        return {'v': 1, 't': t, 'kind': 'find.show', 'session': 's1', 'project': 'proj',
                'cwd': cwd, 'payload': {'kind': 'flat', 'query': query, 'steps': steps, **flags}}

    journal = _write(tmp_path, 'journal.jsonl', [
        show(NOW - 3590, 'alpha tool', conf, memory='trusted', cache='hit'),
        show(NOW - 3490, 'beta tool', weak, memory='none', cache='miss'),
        show(NOW - 3390, 'gamma tool', nover),
        show(NOW - 3290, 'delta tool', conf),                     # journal-only, no recipe twin
        {**show(NOW - 3190, 'probe leak q', conf), 'synthetic': True, 'origin': 'probe'},
    ])
    recipes = _write(tmp_path, 'recipes.jsonl', [
        {'t': NOW - 3590, 'session': 's1', 'cwd': cwd, 'kind': 'flat', 'query': 'alpha tool',
         'steps': conf},
        {'t': NOW - 3490, 'session': 's1', 'cwd': cwd, 'kind': 'flat', 'query': 'beta tool',
         'steps': weak},
        {'t': NOW - 3390, 'session': 's1', 'cwd': cwd, 'kind': 'flat', 'query': 'gamma tool',
         'steps': nover},
        # probe-leak: the legacy record carries no flag, but its journal twin is synthetic
        {'t': NOW - 3190, 'session': 's1', 'cwd': cwd, 'kind': 'flat', 'query': 'probe leak q',
         'steps': conf},
        # board-card show: a continuous- session is synthetic
        {'t': NOW - 3090, 'session': 'continuous-abc', 'cwd': cwd, 'kind': 'flat',
         'query': 'board show q', 'steps': conf},
    ])
    model = tool_stats_model(days=7, root=cwd, now=NOW, catalog=CATALOG,
                             usage_path=usage, recipes_path=recipes,
                             missing_path=_write(tmp_path, 'm.jsonl', []),
                             journal_path=journal, tokens_cache_path=str(tmp_path / 't.json'))
    days = model['days']
    sea = _tool_stats_aggregate(model, 'search', days)['metrics']
    assert sea['finds'] == 7 and sea['finds_subagent'] == 2   # both actors; probes and smoke out
    assert sea['shown'] == 4                       # 3 dual-written + 1 journal-only, each once
    assert sea['shown_verdict'] == 3 and sea['shown_confident'] == 2
    assert sea['memory_total'] == 2 and sea['memory_trusted'] == 1 and sea['memory_similar'] == 0
    assert sea['cache_total'] == 2 and sea['cache_hits'] == 1
    # Model 30: the exclusions are said where the count lives — the pipeline's Need stage foot.
    search = next(s for s in model['sections'] if s['id'] == 'search')
    pipe = next(w for w in search['widgets'] if w['type'] == 'pipeline')
    assert any('card sessions' in (st.get('who') or '') for st in pipe['stages'])


def test_memory_flags_bucket_from_the_merged_show_stream(tmp_path):
    """Recon 19.12 fix 2 (model 18): the memory/cache denominators ride the merged show stream —
    a flag-carrying show whose journal trail rotated away still joins the count from the never-
    rotating legacy file, and a dual-written pair (one `(t, session, query)` in both streams)
    enters exactly once."""
    cwd = str(tmp_path / 'proj')
    step = [{'lexical': 'clacoto.tool_.tool_stats', 'verdict': 'confident'}]

    def rec(t, query, memory, cache):
        return {'t': t, 'session': 's1', 'cwd': cwd, 'kind': 'flat', 'query': query,
                'steps': [dict(step)], 'cache': cache, 'memory': memory}

    rotated = rec(NOW - 86400 * 20, 'old learned', 'trusted', 'hit')   # only the legacy file knows it
    kept = rec(NOW - 3600, 'fresh learned', 'similar', 'miss')         # dual-written: both streams
    recipes = _write(tmp_path, 'recipes_merged.jsonl', [rotated, kept])
    journal = _write(tmp_path, 'journal_merged.jsonl', [
        {'v': 1, 't': kept['t'], 'kind': 'find.show', 'session': 's1', 'project': 'proj',
         'cwd': cwd, 'payload': {'kind': 'flat', 'query': kept['query'], 'steps': [dict(step)],
                                 'cache': 'miss', 'memory': 'similar'}}])
    model = _model(tmp_path, days=30, recipes_path=recipes, journal_path=journal)
    sea = _tool_stats_aggregate(model, 'search', model['days'])['metrics']
    assert sea['memory_total'] == 2 and sea['memory_trusted'] == 1 and sea['memory_similar'] == 1
    assert sea['cache_total'] == 2 and sea['cache_hits'] == 1          # one per stream, neither doubled
    assert sea['shown'] == 2                                          # and still one shown per show


def test_memory_tiles_are_honest_over_their_denominator(tmp_path):
    """Recon 19.12 fix 1 (model 18): the three Search memory rates declare `since` (the first flag-
    carrying day), `tip` (the raw "N of M") and `na` (the dash). A counted denominator whose numerator
    is empty is a real, honest zero — the tile shows 0.0 % beside its counts. An EMPTY denominator is
    silence, not a measurement: `tool_stats_kpi_value` answers None (the page renders the dash), and
    the terminal summary prints '—' instead of a fabricated 0.0 %."""
    cwd = str(tmp_path / 'proj')
    step = [{'lexical': 'clacoto.tool_.tool_stats', 'verdict': 'weak'}]

    def rec(t, query, memory, cache):
        return {'t': t, 'session': 's1', 'cwd': cwd, 'kind': 'flat', 'query': query,
                'steps': [dict(step)], 'cache': cache, 'memory': memory}

    recipes = _write(tmp_path, 'recipes_honest.jsonl',
                     [rec(NOW - 3500, 'q none', 'none', 'miss'),
                      rec(NOW - 3400, 'q similar', 'similar', 'miss')])
    journal = _write(tmp_path, 'journal_honest.jsonl', [])
    model = _model(tmp_path, recipes_path=recipes, journal_path=journal)
    search = next(s for s in model['sections'] if s['id'] == 'search')
    kpis = {w['id']: w for w in search['widgets'] if w.get('type') == 'kpi'}
    # model 30: the exact/similar/cache rates left the top row for the pipeline (Memory stage) and
    # one honest `s_mem` tile (answered / total). The tile keeps since/tip/na; the metric honesty is
    # checked through a hand-built spec so a zero denominator is silence, never a fabricated 0.0 %.
    mem = kpis['s_mem']
    assert mem['since'] == 'memory_total' and mem['tip']['den'] == 'memory_total' \
        and mem['tip']['num'] == 'memory_answered' and mem['na'] == '—'
    RATES = {'memory_hit_rate_exact': ('memory_trusted', 'memory_total'),
             'memory_hit_rate_similar': ('memory_similar', 'memory_total'),
             'cache_hit_rate': ('cache_hits', 'cache_total')}
    specs = {k: {'num': n, 'den': d, 'format': 'pct', 'since': d, 'na': '—'}
             for k, (n, d) in RATES.items()}
    days = model['days']
    assert tool_stats_kpi_value(model, 'search', specs['memory_hit_rate_exact'], days) == 0.0
    assert tool_stats_kpi_value(model, 'search', specs['memory_hit_rate_similar'], days) == 50.0
    assert 'Memory hit rate (exact): 0.0%' in tool_stats_summary(model, 'all')
    # The same shows WITHOUT the flags (a pre-M3 history): no denominator at all → None, never 0.
    quiet = _model(tmp_path, recipes_path=_write(tmp_path, 'r_quiet.jsonl', [
        {k: v for k, v in rec(NOW - 3500, 'old show', '', '').items()
         if k not in ('cache', 'memory')}]), journal_path=journal)
    for kid in RATES:
        assert tool_stats_kpi_value(quiet, 'search', specs[kid], quiet['days']) is None
    quiet_text = tool_stats_summary(quiet, 'all')
    assert 'Memory hit rate (exact): —' in quiet_text and 'Result cache hit rate: —' in quiet_text


def test_search_row_drops_not_found_events_tile(tmp_path):
    """The "Not found events" KPI tile left the Search row — the Overview owns the "Not found" tile
    and the miss flags. Only the Search tile is gone: the miss_events metric is still bucketed
    (the summary, the tile and the flags read it from the Search buckets)."""
    model = _model(tmp_path)
    search = next(s for s in model['sections'] if s['id'] == 'search')
    assert not any(w.get('id') == 'miss_events' for w in search['widgets'])
    overview = next(s for s in model['sections'] if s['id'] == 'overview')
    tile = next(w for w in overview['widgets'] if w.get('id') == 'not_found')
    assert tile['metric'] == 'zero' and tile['source'] == 'search'
    assert tile['label'] == 'Zero-hit searches'
    sea = _tool_stats_aggregate(model, 'search', model['days'])['metrics']
    assert sea.get('miss_events') == 1              # the default journal's one miss still buckets
    miss_tile = next(w for w in search['widgets'] if w.get('id') == 's_miss')
    assert miss_tile['label'] == 'Miss registry events' and miss_tile['metric'] == 'miss_events'
    assert miss_tile['sub'] == {'and': 'miss_new', 'and_label': 'distinct queries'}


def test_tool_stats_writer_is_the_public_one(tmp_path, monkeypatch):
    """`_tool_stats_atomic_write` goes through the public `file_write_atomic`, not a private copy.

    Search: atomic text write rename, write a file atomically
    """
    from clacoto.tool_ import tool_stats

    target = tmp_path / 'stats.json'
    calls = []
    monkeypatch.setattr(tool_stats, 'file_write_atomic',
                        lambda path, text, **kw: calls.append((path, text, kw)))
    tool_stats._tool_stats_atomic_write(str(target), '{"version": 39}')
    assert calls == [(str(target), '{"version": 39}', {'mode': 0o600})]     # it holds queries
    assert not target.exists()          # the fake wrote nothing; the real mechanics are file_'s


# --- the Overview redesign (20.12): the default window and the spec data --------------------------

def test_overview_spec_carries_the_redesign_data(tmp_path):
    """Tiles, flags, verdict-fed dots, the compare chart and the grouped table are all in the spec.

    Search: overview redesign spec, flags rules data, projects table columns

    The renderer draws what the spec says: six health tiles linking to their pages, a flags rule
    list naming its target pages and culprits, the activity chart with the previous window, and
    the projects table with per-column sources, the spark/status columns and the group/idle flags.
    """
    secs = {s['id']: s for s in _tool_stats_sections()}
    ov = secs['overview']
    assert ov.get('no_area_titles') and 'kpi_list' not in json.dumps(ov)
    widgets = {w['id']: w for w in ov['widgets']}
    assert set(widgets) == {'verdict', 'integrate_ok', 'denies_converted', 'tests_full_ok',
                            'tool_fails', 'not_found', 'human_wait', 'flags', 'activity',
                            'proj_table'}
    section_ids = set(secs)
    for kid in ('integrate_ok', 'denies_converted', 'tests_full_ok', 'tool_fails', 'not_found',
                'human_wait'):
        tile = widgets[kid]
        assert tile['page'] in section_ids and tile['page_label']
        assert 'goal' not in tile, kid
    verdict = widgets['verdict']
    assert verdict['type'] == 'verdict' and verdict['flags'] == 'flags'
    assert widgets['human_wait']['source'] == 'time'
    flags = widgets['flags']
    assert flags['type'] == 'flags' and len(flags['rules']) == 8
    for rule in flags['rules']:
        assert rule['page'] in section_ids, rule['id']
        assert rule.get('text') and rule.get('clear'), rule['id']
        if 'tile' in rule:
            assert rule['tile'] in widgets, rule['id']
        assert rule.get('source') or rule.get('check')
    chart = widgets['activity']
    assert chart.get('compare') and chart.get('style') == 'stack' and chart.get('cap') == 60
    assert {s['metric'] for s in chart['series']} == {'project_runs', 'layer_runs',
                                                      'extension_runs', 'package_runs'}
    table = widgets['proj_table']
    cols = {c['label']: c for c in table['columns']}
    assert cols['Project'].get('status') and cols['Runs per day'].get('spark') == 'runs'
    used = cols['Tool used after search']
    assert used['source'] == 'search' and used['key'] == 'outcome_used' and used['per'] == 'finds'
    assert cols['Failing']['better'] == 'down' and cols['Tool used after search']['better'] == 'up'
    assert table.get('groups') and table.get('idle_line')
    assert not any('Hit rate' == c for c in cols), 'hit rate left the page (owner decision 3)'


def test_model_default_interval_and_meta_fields(tmp_path, monkeypatch):
    """A young journal opens the page on 7d; meta names the buckets and the first data day.

    Search: overview default window seven days, data_first meta, meta buckets projects table
    """
    from clacoto.tool_ import tool_stats
    # the time section reads the machine's transcript cache; the interval must answer to the
    # fixture journals only, so the cache is silenced for this test
    monkeypatch.setattr(tool_stats, 'tool_stats_time_collect', lambda **kw: {})
    short = _model(tmp_path)                       # the default fixture lives in the last week
    assert short['meta']['interval'] == '7d'       # data from <2×30d ago: 30d has no previous window
    assert short['meta']['data_first'] >= short['days'][0]
    assert short['meta']['buckets'] == ['Clacoto (layer & plugins)', 'Legacy (old core)',
                                         'External / other', 'Other']
    # an explicit interval always answers as asked
    asked = _model(tmp_path, interval='30d')
    assert asked['meta']['interval'] == '30d'
    # a journal older than two windows gets the 30d default back
    (tmp_path / 'old').mkdir(exist_ok=True)
    usage = _write(tmp_path / 'old', 'usage.jsonl', [
        {'t': NOW - 86400 * 80, 'kind': 'run', 'project': 'proj', 'session': 's1',
         'cwd': str(tmp_path / 'proj'), 'name': 'clacoto.tool_.tool_stats', 'rc': 0, 'sec': 1.0}])
    old = tool_stats_model(days=90, root=str(tmp_path / 'proj'), now=NOW, catalog=CATALOG,
                           usage_path=usage, recipes_path=_write(tmp_path / 'old', 'r.jsonl', []),
                           missing_path=_write(tmp_path / 'old', 'm.jsonl', []),
                           journal_path=_write(tmp_path / 'old', 'j.jsonl', []),
                           tokens_cache_path=str(tmp_path / 'old' / 't.json'))
    assert old['meta']['data_first'] <= time.strftime('%Y-%m-%d', time.localtime(NOW - 86400 * 79))
    assert old['meta']['interval'] == '30d'


def test_events_model_marks_a_closed_job_alert_and_keeps_the_closing_row(tmp_path):
    """The Events section carries fixed_at for a closed bad row and the closing row as info."""
    def note(t, level, title, subject='', closes=False):
        payload = {'area': 'Jobs', 'level': level, 'title': title, 'detail': '',
                   'project': 'proj'}
        if subject:
            payload['subject'] = subject
        if closes:
            payload['closes'] = True
        return {'v': 1, 't': t, 'kind': 'event.note', 'session': 's1', 'project': 'proj',
                'cwd': str(tmp_path / 'proj'), 'payload': payload}

    journal = _write(tmp_path, 'j-events.jsonl', [
        note(NOW - 3000, 'bad', 'job nightly failed', 'job:acme-addon/nightly'),
        note(NOW - 2000, 'warn', 'job other warn', 'job:acme-addon/other'),
        note(NOW - 1000, 'info', 'job nightly works again', 'job:acme-addon/nightly', True),
    ])
    model = _model(tmp_path, journal_path=journal)
    section = next(s for s in model['sections'] if s['id'] == 'events')
    rows = {row['title']: row for row in section['items']['events'].values()}
    assert rows['job nightly failed']['fixed_at'] == NOW - 1000
    assert 'fixed_at' not in rows['job other warn']
    assert rows['job nightly works again']['level'] == 'info'
    assert 'fixed_at' not in rows['job nightly works again']


def test_events_page_sits_after_hooks_in_quality():
    """The Events page: title Events, Quality group, order right after Hooks, with the
    area-stacked chart and the newest-first items list."""
    from clacoto.tool_.tool_stats import _tool_stats_sections
    sections = _tool_stats_sections()
    section = next(s for s in sections if s['id'] == 'events')
    assert section['title'] == 'Events' and section['group'] == 'Quality'
    hooks = next(s for s in sections if s['id'] == 'hooks')
    assert section['order'] == hooks['order'] + 1
    assert [s['id'] for s in sections].index('events') == \
        [s['id'] for s in sections].index('hooks') + 1
    widgets = {w['id']: w for w in section['widgets']}
    assert [s['metric'] for s in widgets['events_day']['series']] == [
        'area_Tests', 'area_Memory', 'area_Disk', 'area_Services', 'area_Releases',
        'area_Settings']
    assert widgets['events_list']['map'] == 'events' and widgets['events_list']['key'] == 'title'
    assert widgets['events_list']['value'] == 'detail'
    assert 'events_notes' in widgets and 'events_goals' not in widgets
    assert section['layout']['below'] == ['events_list', 'events_notes']


def test_machine_events_sync_only_on_the_machine_wide_refresh(tmp_path, monkeypatch):
    """A filtered read never writes: the machine journal sync runs only when the machine-wide
    refresh turns `record_coverage` on."""
    calls = []
    monkeypatch.setattr('clacoto.tool_.tool_stats.event_machine_sync',
                        lambda **kw: calls.append(kw) or [])
    _model(tmp_path, journal_path=_write(tmp_path, 'j.jsonl', []))
    assert calls == []
    _model(tmp_path, journal_path=_write(tmp_path, 'j2.jsonl', []), record_coverage=True,
           roster=[])
    assert len(calls) == 1


def test_host_machine_events_stay_when_a_project_is_selected(tmp_path):
    """`(host)` is a parenthesised sentinel: its machine events stay with every project choice;
    rows of another non-project bucket are filtered like any foreign project."""
    rows = [
        {'v': 1, 't': NOW - 30, 'kind': 'machine.oom', 'session': '', 'project': '(host)',
         'cwd': '', 'payload': {'name': 'node', 'pid': 55, 'limit': 'group', 'unit': '',
                                'key': 'host-key'}},
        {'v': 1, 't': NOW - 20, 'kind': 'machine.oom', 'session': '', 'project': 'Other',
         'cwd': '', 'payload': {'name': 'bash', 'pid': 56, 'limit': 'group', 'unit': '',
                                'key': 'other-key'}},
    ]
    model = _model(tmp_path, journal_path=_write(tmp_path, 'j-host.jsonl', rows),
                   project='proj', roster=[])
    section = next(s for s in model['sections'] if s['id'] == 'events')
    titles = [row['title'] for row in section['items']['events'].values()]
    assert titles == ['node was killed: the machine reached the memory limit']


def test_a_universal_tool_is_universal_in_every_environment():
    """A run named by the universal package is a layer tool even when the inventory lacks it."""
    classify = _tool_stats_origin_resolver(set())
    assert classify('clacoto_tools.web_.web_shot', 'clacoto_tools.web_.web_shot') == 'layer'
    assert classify('acme_.acme_report', 'acme_.acme_report') == 'project'


def test_a_project_tool_lies_in_a_project():
    """With the tools of the projects known, only they are project tools; a foreign module is nobody's."""
    classify = _tool_stats_origin_resolver(set(), {'acme_.acme_report', 'acme_.deep.acme_map'})
    found = {name: classify(name, name) for name in (
        'acme_.acme_report', 'acme_', 'acme_.deep', 'acme_.acme_gone', 'web_.web_shot', 'pytest.main',
        'lekalo14.kinds', 'lekalo14_analyzer.scan_py')}
    assert found == {'acme_.acme_report': 'project', 'acme_': 'project', 'acme_.deep': 'project',
                     'acme_.acme_gone': '', 'web_.web_shot': 'layer', 'pytest.main': '',
                     'lekalo14.kinds': 'package', 'lekalo14_analyzer.scan_py': 'package'}


def test_a_search_carries_the_tools_it_offered_with_their_percents(tmp_path):
    """The percents of the show record join the search of the same words and the same minute."""
    def step(words, percent):
        return {'text': words, 'choices': [{'name': 'web_shot', 'tool': 'clacoto_tools.web_.web_shot',
                                            'confidence': percent, 'weight': 9}] * 4}

    def show(t, *steps):
        return {'v': 1, 't': t, 'kind': 'find.show', 'session': 's1', 'project': 'proj',
                'cwd': str(tmp_path / 'proj'), 'payload': {'query': 'both steps', 'steps': list(steps)}}

    journal = _write(tmp_path, 'shows.jsonl', [
        show(NOW - 3600, step('Tool statistics', 64.66), step('another step', 12)),
        show(NOW - 600, step('tool statistics', 99))])
    items = next(s for s in _model(tmp_path, journal_path=journal)['sections'] if s['id'] == 'search')['items']
    offered = {key.split('|')[1]: row.get('offered') for key, row in items['searchlog'].items()}
    assert offered['tool statistics'] == [
        {'name': 'web_shot', 'tool': 'clacoto_tools.web_.web_shot', 'percent': 64.7}] * 3
    assert not offered['no such module xyz']


def test_a_project_tool_names_its_repository_without_the_folder_of_the_run(tmp_path):
    """An old run says nothing about its folder: the repository comes from where the tool lies."""
    shop = tmp_path / 'shop'
    tool = shop / '.clacoto' / 'tools' / 'acme_' / 'acme_report.py'
    tool.parent.mkdir(parents=True)
    tool.write_text('"""Report."""\n', encoding='utf-8')
    for args in (['init', '-q'], ['add', '-A'],
                 ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'tool']):
        subprocess.run(['git', '-C', str(shop), *args], check=True, capture_output=True)
    usage = _write(tmp_path, 'old.jsonl', [
        {'t': NOW - 3600, 'kind': 'run', 'project': 'shop', 'name': 'acme_.acme_report', 'rc': 0, 'sec': 1}])
    model = _model(tmp_path, usage_path=usage, project_tools={'acme_.acme_report': str(shop)})
    meta = next(s for s in model['sections'] if s['id'] == 'tools')['items']['tools']
    assert meta['acme_.acme_report']['repo'] == 'shop'


def test_a_run_of_a_foreign_module_is_not_in_the_report(tmp_path):
    """The model leaves out a run no project, layer or extension owns; the counts follow."""
    kept = _model(tmp_path, project_tools={'other_.thing': str(tmp_path)})
    left = _model(tmp_path, project_tools={'acme_.acme_report': str(tmp_path)})
    counts = [_tool_stats_aggregate(one, 'tools', one['days'])['metrics'] for one in (kept, left)]
    assert [(one['runs'], one.get('project_runs', 0)) for one in counts] == [(2, 1), (1, 0)]


def test_old_and_new_journal_words_give_an_equal_model(tmp_path):
    """The same journal in old words and in new words builds equal hooks and retro sections."""
    old_model = _model(tmp_path, journal_path=_journal(tmp_path))
    new_model = _model(tmp_path, journal_path=_journal_new_words(tmp_path))
    for section_id in ('hooks', 'retro'):
        old_sec = next(s for s in old_model['sections'] if s['id'] == section_id)
        new_sec = next(s for s in new_model['sections'] if s['id'] == section_id)
        assert old_sec['data'] == new_sec['data']
        assert old_sec['items'] == new_sec['items']
        assert old_sec['widgets'] == new_sec['widgets']


def test_a_mixed_journal_adds_up_old_and_new_words(tmp_path):
    """One deny in old words and one in new words count together, like two in new words."""
    cwd = str(tmp_path / 'proj')

    def decision(kind, field, verdict, t):
        return {'v': 1, 't': t, 'kind': kind, 'session': 's1', 'project': 'proj',
                'cwd': cwd, 'payload': {field: 'loop', 'verdict': verdict,
                                        'event': 'Stop', 'key': '', 'valve_used': ''}}

    mixed = _write(tmp_path, 'mixed.jsonl', [
        decision('gate.decision', 'gate', 'deny', NOW - 300),
        decision('hook.decision', 'hook', 'deny', NOW - 200)])
    both_new = _write(tmp_path, 'both_new.jsonl', [
        decision('hook.decision', 'hook', 'deny', NOW - 300),
        decision('hook.decision', 'hook', 'deny', NOW - 200)])
    mixed_model = _model(tmp_path, journal_path=mixed)
    new_model = _model(tmp_path, journal_path=both_new)
    mixed_agg = _tool_stats_aggregate(mixed_model, 'hooks', mixed_model['days'])
    new_agg = _tool_stats_aggregate(new_model, 'hooks', new_model['days'])
    assert mixed_agg['items']['hooks'] == new_agg['items']['hooks']
    assert mixed_agg['metrics']['denies'] == new_agg['metrics']['denies'] == 2
    assert 'gates' not in mixed_agg['items']                   # one word leaves, whatever came in


def _hook_event(tmp_path, kind, payload, t, project='proj', session='s1'):
    """One unified journal event for the hooks-section fixtures."""
    return {'v': 1, 't': t, 'kind': kind, 'session': session, 'project': project,
            'cwd': str(tmp_path / project), 'payload': payload}


def _journal(tmp_path):
    """A unified event journal: hook timings, hook verdicts, a converted deny, a valve release,
    an old stray-file fact and two deploy runs (one ok, one failed)."""
    cwd = str(tmp_path / 'proj')

    def ev(kind, payload, t, session='s1'):
        return {'v': 1, 't': t, 'kind': kind, 'session': session, 'project': 'proj',
                'cwd': cwd, 'payload': payload}

    rows = [
        ev('hook.timing', {'event': 'PreToolUse:Bash', 'timings': {'find_first': 8.0, 'deploy': 12.5},
                           'total_ms': 20.5, 'budget_ms': 15.0, 'skipped': {}}, NOW - 3600),
        ev('hook.timing', {'event': 'PreToolUse:Write', 'timings': {'tool_shadow': 3.0},
                           'total_ms': 520.0, 'budget_ms': 500.0,
                           'skipped': {'code_review': 'stopped over the 500 ms ceiling'}}, NOW - 3000),
        ev('gate.decision', {'gate': 'find_first', 'verdict': 'deny', 'event': 'PreToolUse',
                             'key': 'Write', 'valve_used': ''}, NOW - 2800),
        ev('find.show', {'kind': 'flat', 'query': 'deploy report',
                         'steps': [{'lexical': 'clacoto.deploy_.deploy_integrate',
                                    'lexical': 'clacoto.tool_.tool_stats'}]}, NOW - 2700),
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
         'lexical': 'clacoto.tool_.tool_find',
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


def _write(tmp_path, name, rows):
    path = str(tmp_path / name)
    with open(path, 'w', encoding='utf-8') as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + '\n')
    return path


def _journal_new_words(tmp_path):
    """The `_journal` rows rewritten in the new hook words — the same facts, new kind names."""
    path = _journal(tmp_path)
    with open(path, encoding='utf-8') as handle:
        rows = [json.loads(line) for line in handle]
    converted = []
    for row in rows:
        row = {**row}
        if row.get('kind') == 'gate.decision':
            row['kind'] = 'hook.decision'
            payload = {**row.get('payload', {})}
            if 'gate' in payload:
                payload['hook'] = payload.pop('gate')
            row['payload'] = payload
        elif row.get('kind') == 'gate.stray_file':
            row['kind'] = 'hook.stray_file'
        converted.append(row)
    return _write(tmp_path, 'journal_new_words.jsonl', converted)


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


def _fake_renderer(monkeypatch):
    """Stand in for a discovered renderer: a writer laying down a minimal page.

    The base discovers the page through the `clacoto.stats_renderer` group; these tests pin the
    delegation, not the layout. The fake writes a doctype page and returns the path. Since model
    19 the model carries no About content to echo — the About page is the sibling `about.html`
    copy the cache write lays down, and the dashboard's page server serves it at its own route.
    """
    def write(model, path=''):
        if not path:
            stamp = time.strftime('%Y%m%d-%H%M')
            path = os.path.join(tool_stats_reports_dir(), f'stats-{stamp}.html')
        path = os.path.abspath(os.path.expanduser(path))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as out:
            out.write('<!doctype html><html><body>page</body></html>')
        return path
    registration = {'contract': 1, 'name': 'fake-renderer', 'page': write, 'legacy': None, 'cli': ''}
    monkeypatch.setattr('clacoto.tool_.tool_stats.clacoto_stats_renderer', lambda: registration)
    monkeypatch.setattr('clacoto.tool_.tool_stats.clacoto_stats_renderer_page',
                        lambda model, path='': write(model, path))
    return write


def _no_renderer(monkeypatch):
    """Force no renderer discovered: the seam answers as if nothing is installed."""
    monkeypatch.setattr('clacoto.tool_.tool_stats.clacoto_stats_renderer', lambda: None)
    monkeypatch.setattr('clacoto.tool_.tool_stats.clacoto_stats_renderer_page',
                        lambda model, path='': '')
    monkeypatch.setattr('clacoto.tool_.tool_stats.clacoto_stats_renderer_legacy', lambda data: '')


def _installed_project(root):
    """A real git checkout with the files that prove Clacoto is installed in it."""
    from clacoto.project.project_registry import PROJECT_REGISTRY_REQUIRED_FILES
    for rel in PROJECT_REGISTRY_REQUIRED_FILES:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text('', encoding='utf-8')
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
