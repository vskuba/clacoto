"""The proof that a suite launched from inside a foreign project is isolated: a real child pytest.

Search: proof of session isolation, pytest launched from foreign project dir, caller env leak
child, strict tmp_path retention proof, basetemp under the run home.

The isolation the plugin promises is checked the way a person would break it: a child `pytest`
starts with `cwd` inside a stranger's project dir, its environment carrying what a project
runner injects (the `CLACOTO_NAME` label, a legacy twin, a service strategy), and the wiring the
child sees is the wiring a consumer project has — a conftest loading the plugin. Inside the child
the assertions are the ones a leaked run would fail: no foreign label in the environment or in
`clacoto_env_value`, and the session not standing in the stranger's tree.

The child runs with the same checkout (`PYTHONPATH` over `src/`), so it proves the law, not an
installed copy of it.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from clacoto_tools.git_.git_test_helpers import _commit, _git, _real_repo

SRC = Path(__file__).resolve().parents[2]

# What the child asserts about itself — the shape of a run that leaked would fail these.
_CHILD_TEST = '''
import os
from pathlib import Path


def test_no_foreign_label_in_the_environment():
    assert 'CLACOTO_NAME' not in os.environ
    assert 'PROJECT_AI_NAME' not in os.environ
    assert 'OPENSEARCH_STRATEGY' not in os.environ


def test_the_tree_under_test_answers_the_name(foreign):
    assert os.environ.get('CLACOTO_NAME', '') == ''
    assert os.environ.get('PROJECT_AI_NAME', '') == ''


def test_the_session_stands_away_from_the_launch_tree(foreign):
    assert not Path.cwd().is_relative_to(foreign)
'''

_CHILD_CONFTEST = '''
import pytest
from pathlib import Path

pytest_plugins = ['clacoto_tools.tests_.tests_isolation']


@pytest.fixture(scope='session')
def foreign():
    return Path({foreign!r})
'''


def test_suite_launched_from_a_foreign_project_is_isolated(tmp_path):
    """The child run started in a stranger's tree: the plugin's law holds there too.

    Search: launched from foreign project dir isolation proof, three passed child pytest.
    """
    done = _child_run(tmp_path)
    assert done.returncode == 0, (done.stdout[-4000:] + done.stderr[-2000:])
    assert '3 passed' in done.stdout


# ── the suite-run event (`tests.run`) ──

def test_temp_home_child_writes_nothing_real(tmp_path):
    """The proof the card asks for: a child pytest under a temporary HOME writes no `tests.run`
    event into the real home journal — the run is synthetic and skipped before any write.

    Search: temp home child writes nothing real, tests run synthetic child proof.
    """
    from clacoto_tools.tests_ import tests_isolation as iso
    real_journal = Path(iso._REAL_HOME) / '.cache' / 'clacoto' / 'journal' / 'events.jsonl'

    def child_attributable():
        out = []
        if not real_journal.is_file():
            return out
        for line in real_journal.read_text(encoding='utf-8').splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get('kind') != 'tests.run':
                continue
            cwd = str(event.get('cwd') or '')
            repo = str((event.get('payload') or {}).get('repo') or '')
            if cwd.startswith(str(tmp_path)) or repo == 'cai-service':
                out.append(event)
        return out

    before = child_attributable()
    done = _child_run(tmp_path)
    assert done.returncode == 0, (done.stdout[-4000:] + done.stderr[-2000:])
    assert child_attributable() == before      # the temp-home child left the real journal untouched


@pytest.mark.clacoto_real_env
def test_real_session_writes_one_tests_run_to_the_named_journal(tmp_path):
    """A real-home session with an explicit temp journal records exactly one `tests.run` event
    there (never the real journal): the counts, the partial suite kind, the integrate trigger, the
    fast marker and the slot wait — the `--fast` selection and the wrapper's waited seconds
    recorded at their source.

    Search: tests run emission one event, suite run counts trigger journal write, fast marker,
    slot wait marker child env.
    """
    from clacoto_tools.tests_ import tests_isolation as iso
    from clacoto_tools.tests_ import tests_seam
    if not tests_seam.tests_seam_discover():
        pytest.skip('the journal subscriber is core-side; a tools-only run has none')
    journal = tmp_path / 'events.jsonl'
    foreign = tmp_path / 'proj'
    foreign.mkdir()
    (foreign / 'conftest.py').write_text("pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n",
                                         encoding='utf-8')
    (foreign / 'test_x.py').write_text('def test_a():\n    assert True\n', encoding='utf-8')
    # the child finds the subscriber where this run found it: the same import paths, made absolute
    paths = os.pathsep.join([str(SRC), *(os.path.abspath(one) for one in sys.path if one)])
    env = {**os.environ, 'HOME': str(iso._REAL_HOME), 'PYTHONPATH': paths,
           'PYTHONDONTWRITEBYTECODE': '1', 'CLACOTO_JOURNAL_FILE': str(journal),
           'CLACOTO_TESTS_TRIGGER': 'integrate', 'CLACOTO_TESTS_FAST': '1',
           'CLACOTO_TESTS_SLOT_WAIT': '42.3'}
    done = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                           str(foreign / 'test_x.py')],
                          cwd=str(foreign), env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, (done.stdout[-4000:] + done.stderr[-2000:])
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines() if one.strip()]
    runs = [e for e in events if e.get('kind') == 'tests.run']
    assert len(runs) == 1
    payload = runs[0]['payload']
    assert payload['collected'] == 1 and payload['passed'] == 1 and payload['failed'] == 0
    assert payload['suite'] == 'partial'       # an explicit file argument narrows the run
    assert payload['trigger'] == 'integrate'   # the launcher's marker reached the plugin
    assert payload['fast'] is True             # the selected-run marker reached the event too
    assert payload['slot_wait_s'] == 42.3      # and so did the wrapper's waited seconds
    assert payload['exitstatus'] == 0


def test_slot_wait_marker_parses_junk_and_absence_to_zero(monkeypatch):
    """The wrapper writes plain decimal seconds; a stray value or no marker reads 0.0. A run that
    took its slot at once reports no `slot_wait_s` — the page counts waited runs, not a quiet pool.

    Search: slot wait env parse fallback, run payload slot wait omission zero.
    """
    from clacoto_tools.tests_ import tests_isolation as iso
    monkeypatch.delenv(iso.TESTS_SLOT_WAIT_ENV, raising=False)
    assert iso._clacoto_tests_env_seconds(iso.TESTS_SLOT_WAIT_ENV) == 0.0
    monkeypatch.setenv(iso.TESTS_SLOT_WAIT_ENV, 'soon')
    assert iso._clacoto_tests_env_seconds(iso.TESTS_SLOT_WAIT_ENV) == 0.0
    monkeypatch.setenv(iso.TESTS_SLOT_WAIT_ENV, '15.4')
    assert iso._clacoto_tests_env_seconds(iso.TESTS_SLOT_WAIT_ENV) == 15.4

    class Opt:
        file_or_dir = []
        keyword = ''
        markexpr = ''
        numprocesses = 0

    class Pm:
        def get_plugin(self, name):
            return type('T', (), {'stats': {'passed': [0]}})()

    class Cfg:
        rootpath = Path.cwd()
        option = Opt()
        pluginmanager = Pm()
        _clacoto_tests_cwd = ''
        _clacoto_tests_start = time.time() - 5
        _clacoto_tests_slot_wait = 0.0

    def payload():
        return iso._clacoto_tests_run_payload(type('S', (), {'config': Cfg(),
                                                             'testscollected': 1})(), 0)

    assert 'slot_wait_s' not in payload()
    Cfg._clacoto_tests_slot_wait = 41.7
    assert payload()['slot_wait_s'] == 41.7


def test_synthetic_home_detection(tmp_path):
    """A pytest temp tree (or any temp dir) is a synthetic launch home; a real home is not.

    Search: synthetic home detection, tests run child home skip.
    """
    from clacoto_tools.tests_ import tests_isolation as iso
    assert iso._clacoto_tests_synthetic_home(tmp_path / 'home')
    assert iso._clacoto_tests_synthetic_home(Path('/tmp/pytest-of-x/pytest-1/test_0/home'))
    assert not iso._clacoto_tests_synthetic_home(Path('/home/someone'))


def test_suite_kind_and_workers_and_slowest():
    """The payload helpers: full vs partial selection, the xdist worker count, the slowest ids.

    Search: tests run suite kind workers slowest helpers.
    """
    from clacoto_tools.tests_ import tests_isolation as iso

    class Opt:
        file_or_dir = []
        keyword = ''
        markexpr = ''
        numprocesses = 8

    class Cfg:
        option = Opt()

    assert iso._clacoto_tests_suite_kind(Cfg()) == 'full'
    Opt.file_or_dir = ['test_x.py']
    assert iso._clacoto_tests_suite_kind(Cfg()) == 'partial'
    Opt.file_or_dir = []
    Opt.keyword = 'test_a'
    assert iso._clacoto_tests_suite_kind(Cfg()) == 'partial'
    assert iso._clacoto_tests_workers(Cfg()) == 8
    Opt.numprocesses = 'auto'
    assert iso._clacoto_tests_workers(Cfg()) >= 0

    class Rep:
        def __init__(self, nodeid, duration, when='call'):
            self.nodeid, self.duration, self.when = nodeid, duration, when

    stats = {'passed': [Rep('a::t1', 1.0), Rep('a::t2', 5.0)],
             '': [Rep('a::t2', 2.0, 'setup')],
             'failed': [Rep('a::t3', 3.0)]}
    slowest = iso._clacoto_tests_slowest(stats)
    assert slowest[0] == {'id': 'a::t2', 'sec': 7.0}   # setup+call summed, slowest first
    assert [s['id'] for s in slowest] == ['a::t2', 'a::t3', 'a::t1']
    stats['error'] = [Rep('a::t3', 0.1, 'teardown'), Rep('a::t4', 0.1, 'setup')]
    assert iso._clacoto_tests_failing(stats) == [{'id': 'a::t3'}, {'id': 'a::t4'}]   # each once
    many = {'failed': [Rep(f'a::t{n}', 0.1) for n in range(iso.TESTS_RUN_FAILING + 50)]}
    assert len(iso._clacoto_tests_failing(many)) == iso.TESTS_RUN_FAILING


def test_peak_sampler_tree_counts_descendants_by_own_memory():
    """The tree total sums (resident - shared) of the process and its descendants; vanished skipped."""
    import threading
    from clacoto_tools.tests_ import tests_isolation as iso

    tree = {1: ([2, 3], 10.0), 2: ([4], 20.0), 3: ((), 5.0), 4: ((), 7.5)}
    assert iso._tests_isolation_tree_mib(1, lambda pid: tree.get(pid)) == 42.5
    assert iso._tests_isolation_tree_mib(1, lambda pid: {1: ([9], 10.0), 9: None}.get(pid)) == 10.0
    assert iso._tests_isolation_tree_mib(1, lambda pid: None) == 0.0
    # a cycle is counted once, never looped
    assert iso._tests_isolation_tree_mib(1, lambda pid: {1: ([2], 1.0), 2: ([1], 2.0)}.get(pid)) == 3.0

    # the peak is the largest excess over the start baseline, driven by injected tick/stop:
    # scripted levels are baseline 10, then 40, then 22, then 10
    script = [{1: ([], 10.0)}, {1: ([2], 10.0), 2: ([], 30.0)},
              {1: ([2], 10.0), 2: ([], 12.0)}, {1: ([], 10.0)}]
    calls = {'n': 0}
    ticks = []
    stop = threading.Event()

    def scripted(pid):
        return script[min(calls['n'], len(script) - 1)].get(pid)

    def counting_tick(seconds):
        ticks.append(seconds)
        calls['n'] += 1
        if calls['n'] >= 3:
            stop.set()

    assert iso._tests_isolation_peak_track(1, scripted, counting_tick, stop) == 30.0
    assert ticks and all(one == iso.TESTS_HEAVY_SAMPLE_S for one in ticks)


def test_heavy_selection_time_or_peak_and_below(monkeypatch):
    """Heavy is time >= slow or peak >= memory, largest excess first; previous heavy below now leaves."""
    from clacoto_tools.tests_ import tests_isolation as iso

    class Rep:
        def __init__(self, nodeid, duration, when='call'):
            self.nodeid, self.duration, self.when = nodeid, duration, when

    stats = {'passed': [Rep('a::slow', 12.0), Rep('a::fast', 1.0), Rep('a::big', 2.0),
                        Rep('a::gone', 0.5), Rep('a::still', 15.0)]}
    peaks = {'a::big': 250.0, 'a::gone': 10.0, 'a::still': 0.0, 'a::fast': 199.0}
    heavy, below = iso._clacoto_tests_heavy(
        stats, peaks, 10.0, 200.0, previous_ids=('a::gone', 'a::still', 'a::absent'))
    assert heavy[0]['id'] == 'a::still' and heavy[0]['sec'] == 15.0
    assert {'id': 'a::slow', 'sec': 12.0, 'peak_mib': 0.0} in heavy
    assert {'id': 'a::big', 'sec': 2.0, 'peak_mib': 250.0} in heavy
    assert all(row['id'] != 'a::fast' for row in heavy)          # 199 MiB is below 200
    assert below == [{'id': 'a::gone', 'sec': 0.5, 'peak_mib': 10.0}]  # absent never ran
    # limits come from the settings rows, defaults 10 and 200
    assert iso._clacoto_tests_heavy_limits()[0] >= 1.0
    assert iso.TESTS_SLOW_SECONDS_DEFAULT == 10.0
    assert iso.TESTS_MEMORY_MIB_DEFAULT == 200.0


def test_previous_heavy_reads_the_last_run_of_this_repo(tmp_path, monkeypatch):
    """The last tests.run of this repo names the previous heavy ids; slowest is the old-row fallback."""
    from clacoto_tools.tests_ import tests_isolation as iso

    journal = tmp_path / 'events.jsonl'
    journal.write_text('\n'.join([
        json.dumps({'kind': 'tests.run', 'payload': {'repo': 'other', 'heavy': [{'id': 'x::o'}]}}),
        json.dumps({'kind': 'tests.run', 'payload': {'repo': 'mine', 'slowest': [{'id': 'x::old'}]}}),
        json.dumps({'kind': 'other', 'payload': {}}),
    ]) + '\n')
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))

    class Cfg:
        _clacoto_tests_home = tmp_path

    assert iso._clacoto_tests_previous_heavy(Cfg(), 'mine') == ('x::old',)
    assert iso._clacoto_tests_previous_heavy(Cfg(), 'missing') == ()


def test_previous_heavy_outlives_a_partial_run_and_keeps_the_repaired(tmp_path, monkeypatch):
    """A partial run with no heavy test hides nobody, and a test below the limits is still followed."""
    from clacoto_tools.tests_ import tests_isolation as iso

    def run(**payload):
        return json.dumps({'kind': 'tests.run', 'payload': {'repo': 'mine', **payload}})

    journal = tmp_path / 'events.jsonl'
    journal.write_text('\n'.join([
        run(heavy=[{'id': 'x::big'}]), run(heavy=[], heavy_below=[{'id': 'x::repaired'}]),
        'x' * 100_000, run(heavy=[])]) + '\n')
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))

    class Cfg:
        _clacoto_tests_home = tmp_path

    assert set(iso._clacoto_tests_previous_heavy(Cfg(), 'mine')) == {'x::big', 'x::repaired'}


def test_the_end_of_a_test_wakes_the_sampler(monkeypatch):
    """The sampler waits on the stop event itself: a sleep would add up to half a second to every test."""
    from clacoto_tools.tests_ import tests_isolation as iso

    seen = {}

    def track(root_pid, reader, tick, stop):
        seen['same'] = tick == stop.wait
        return 7.0

    monkeypatch.delenv('CLACOTO_TESTS_HEAVY_OFF', raising=False)
    monkeypatch.setattr(iso, '_tests_isolation_peak_track', track)
    monkeypatch.setattr(iso, '_TESTS_PEAKS', {})

    class Request:
        class node:
            nodeid = 'x::one'

    guard = iso._clacoto_tests_heavy_guard.__wrapped__(Request)
    next(guard)
    assert list(guard) == []
    assert seen == {'same': True} and iso._TESTS_PEAKS == {'x::one': 7.0}


# ── the per-worker memory watch ──

def test_memory_watch_keeps_the_biggest_growths_bounded(monkeypatch):
    """The watch keeps only the top-N retained RSS growths, biggest first; a shrink is not growth."""
    from clacoto_tools.tests_ import tests_isolation as iso
    monkeypatch.setattr(iso, '_TESTS_MEM_TOP', [])
    for i in range(12):
        iso._tests_isolation_mem_record(f'a::t{i}', float(i))
    iso._tests_isolation_mem_record('a::neg', -5.0)     # a shrink — not recorded
    iso._tests_isolation_mem_record('a::zero', 0.0)     # no growth — not recorded
    top = iso._TESTS_MEM_TOP
    assert len(top) == iso.TESTS_MEM_TOP_N
    assert top[0] == [11.0, 'a::t11']
    assert top == sorted(top, key=lambda row: -row[0])
    assert all(delta > 0 for delta, _ in top)


def test_memory_watch_rss_ignores_a_test_sysconf_stub(monkeypatch):
    """The watch reads the page size captured at import: a test that stands `os.sysconf` in for the
    code under test (the proc_ page-size tests do, returning a 4x page) must not inflate the RSS it
    reports — otherwise a stub, not a leak, tops the growth list.

    The assertion is against a fixed page count, not a second live sample: live RSS shifts between
    two reads under an xdist load (background threads, heap churn, page reclaim), and a comparison
    of two samples flakes under `-n` while passing alone.
    """
    from clacoto_tools.tests_ import tests_isolation as iso
    monkeypatch.setattr(iso, '_tests_isolation_rss_pages', lambda: 4096)   # 16 MiB of real pages
    monkeypatch.setattr(os, 'sysconf', lambda name: 16384)   # 4x the real page size, standing idle
    assert iso._tests_isolation_rss_mib() == 4096 * iso._TESTS_MEM_PAGE_SIZE / 1048576.0


def test_memory_payload_is_the_flat_record_the_report_reads(tmp_path):
    """The `tests.memory` payload: run id, repo, suite kind, timestamp, per-worker peak MiB, the
    worker sum, the fast marker, the run's cap, top tests."""
    from clacoto_tools.tests_ import tests_isolation as iso
    from types import SimpleNamespace

    class Cfg:
        rootpath = tmp_path
        option = SimpleNamespace(file_or_dir=[], keyword='', markexpr='')
        _clacoto_mem_peaks = {'gw0': 200 * 1024, 'gw1': 300 * 1024}
        _clacoto_mem_top = [[12.3, 'a::t1', 'gw0'], [5.0, 'b::t2', 'gw1']]
        _clacoto_tests_cwd = str(tmp_path)
        _clacoto_tests_start = 1000.0
        _clacoto_tests_fast = True

    class Sess:
        config = Cfg()

    payload = iso._clacoto_tests_memory_payload(Sess())
    assert payload['workers'] == {'gw0': 200.0, 'gw1': 300.0}
    assert payload['peak'] == 300.0                     # the highest single worker
    assert payload['total_mib'] == 500.0                # the sum the memory ceiling is judged against
    assert payload['suite'] == 'full'
    assert payload['repo'] == tmp_path.name
    assert payload['fast'] is True                      # the launcher's selection mark rides too
    assert isinstance(payload['cap_mib'], float) and payload['cap_mib'] >= 0.0
    assert payload['run'].startswith('1000-')
    assert isinstance(payload['ts'], float)
    assert payload['top'][0] == {'id': 'a::t1', 'grow_mib': 12.3, 'worker': 'gw0'}
    assert iso._clacoto_tests_memory_payload(type('S', (), {'config': type('C', (), {})})()) is None


def test_mem_cap_reads_the_run_cgroup(tmp_path):
    """The cap is the run's own cgroup2 `memory.max` — bytes to MiB; `max`, a foreign hierarchy
    line, a missing file or a junk value all answer 0: no line, never a guessed one.

    Search: cgroup memory cap read, memory max mib conversion, no cap sentinel zero.
    """
    from clacoto_tools.tests_ import tests_isolation as iso
    proc = tmp_path / 'cgroup'
    scope = tmp_path / 'cg' / 'user.slice' / 'run-x.scope'
    scope.mkdir(parents=True)
    proc.write_text('0::/user.slice/run-x.scope\n', encoding='utf-8')
    (scope / 'memory.max').write_text('3221225472\n', encoding='utf-8')      # 3 GiB
    assert iso._tests_isolation_mem_cap_mib(str(proc), str(tmp_path / 'cg')) == 3072.0
    (scope / 'memory.max').write_text('max\n', encoding='utf-8')
    assert iso._tests_isolation_mem_cap_mib(str(proc), str(tmp_path / 'cg')) == 0.0
    (scope / 'memory.max').write_text('junk\n', encoding='utf-8')
    assert iso._tests_isolation_mem_cap_mib(str(proc), str(tmp_path / 'cg')) == 0.0
    proc.write_text('1:name=systemd:/x\n', encoding='utf-8')                 # not v2 unified
    assert iso._tests_isolation_mem_cap_mib(str(proc), str(tmp_path / 'cg')) == 0.0
    assert iso._tests_isolation_mem_cap_mib(str(tmp_path / 'gone'),
                                            str(tmp_path / 'cg')) == 0.0


# ── the tmp_path discipline ──

_RETENTION_CHILD_TEST = '''
def test_retention_and_basetemp(pytestconfig, tmp_path, tmp_path_factory):
    base = tmp_path_factory.getbasetemp()
    print('RETENTION', pytestconfig.getini('tmp_path_retention_count'),
          pytestconfig.getini('tmp_path_retention_policy'))
    print('BASETEMP', base)
    print('TMPPATH', tmp_path)
'''


def test_retention_defaults_are_strict_and_the_basetemp_sits_under_the_run_home(tmp_path):
    """The plugin's defaults reach a real pytest: one session kept, only the failed tests' dirs,
    and under the sandbox the whole tmp tree lives in one basetemp inside the run home.

    Search: strict retention defaults child proof, basetemp under the run home, one tree cleanup.
    """
    run = _retention_child(tmp_path)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
    printed = _retention_printed(run)
    assert printed['RETENTION'] == '1 failed'                  # count 1, policy failed
    # The basetemp sits under the run home's one basetemp dir (a per-process dir inside
    # it): everything the run makes — homes, worker dirs, the test's own dir — is inside it.
    run_tree = tmp_path / 'home' / 'basetemp'
    assert Path(printed['BASETEMP']).is_relative_to(run_tree)
    assert Path(printed['TMPPATH']).is_relative_to(printed['BASETEMP'])  # the test's dir inside it


def test_a_suite_ini_overrides_still_win(tmp_path):
    """A suite that names its own retention keeps it: the ini beats the plugin's registered
    default — the plugin never writes the ini.

    Search: ini override beats plugin default retention, suite own retention policy wins.
    """
    run = _retention_child(tmp_path, args=('-o', 'tmp_path_retention_policy=all',
                                           '-o', 'tmp_path_retention_count=3'))
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
    printed = _retention_printed(run)
    assert printed['RETENTION'] == '3 all'                     # the suite's own values stand


def test_xdist_workers_live_under_the_run_basetemp(tmp_path):
    """An xdist run leaves its worker dirs — and each worker's per-test home — inside the run's
    basetemp, so the one tree the wrapper cleans up holds the whole parallel run.

    Search: xdist worker dirs under the run basetemp, parallel run one tree proof.
    """
    foreign = tmp_path / 'xdist-service'
    foreign.mkdir()
    home = tmp_path / 'home'
    home.mkdir()
    (foreign / 'conftest.py').write_text(
        "pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n", encoding='utf-8')
    (foreign / 'test_w.py').write_text('def test_w0():\n    assert True\n'
                                       'def test_w1():\n    assert True\n', encoding='utf-8')
    env = {key: os.environ[key] for key in ('PATH', 'CLACOTO_TESTS_SANDBOX',
                                            'CLACOTO_TESTS_SANDBOX_REAL_HOME',
                                            'CLACOTO_TESTS_SANDBOX_OFF') if key in os.environ}
    env.update(HOME=str(home), PYTHONPATH=str(SRC), PYTHONDONTWRITEBYTECODE='1')
    run = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                          '-n', '2', str(foreign / 'test_w.py')],
                         cwd=str(foreign), env=env, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
    base = home / 'basetemp'
    assert any(base.rglob('popen-gw*'))          # the xdist worker dirs are inside the tree
    assert any(base.rglob('clacoto-home*'))      # each worker's per-test home too


# ── the module cache ──

_MODULE_CACHE_CHILD_TEST = '''
import sys

import clacoto_tools.config_.config_root as cr


def test_a_fakes_the_installed_layout_on_the_layer_module(tmp_path, monkeypatch):
    # the suite's own trick: report the module file as living in a temp site-packages
    monkeypatch.setattr(cr, '__file__', str(tmp_path / 'site-packages' / 'clacoto' / 'x.py'))


def test_b_the_layer_module_is_still_the_one_the_suite_imported():
    assert sys.modules.get('clacoto_tools.config_.config_root') is cr
'''


def test_a_patched_module_file_does_not_evict_the_layer_module(tmp_path):
    """The cache sweep keys on where a module was really loaded from, not on its `__file__`:
    a test faking an installed layout on a layer module leaves that module in `sys.modules`
    for the tests that come after it in the same process.

    Search: module cache sweep keeps layer module, monkeypatched __file__ must not evict entry.
    """
    foreign = tmp_path / 'cache-service'
    foreign.mkdir()
    home = tmp_path / 'home'
    home.mkdir()
    (foreign / 'conftest.py').write_text(
        "pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n", encoding='utf-8')
    (foreign / 'test_cache.py').write_text(_MODULE_CACHE_CHILD_TEST, encoding='utf-8')
    env = {key: os.environ[key] for key in ('PATH', 'CLACOTO_TESTS_SANDBOX',
                                            'CLACOTO_TESTS_SANDBOX_REAL_HOME',
                                            'CLACOTO_TESTS_SANDBOX_OFF') if key in os.environ}
    env.update(HOME=str(home), PYTHONPATH=str(SRC), PYTHONDONTWRITEBYTECODE='1')
    run = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                          str(foreign / 'test_cache.py')],
                         cwd=str(foreign), env=env, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]


# ── the bench level ──

_BENCH_CHILD_TEST = '''
import pytest


def test_plain_runs_in_the_default_suite():
    assert True


@pytest.mark.clacoto_bench
def test_heavy_runs_only_on_demand():
    assert True
'''


def test_bench_level_sits_out_and_comes_back_on_demand(tmp_path):
    """Default: the bench item skips with the level named, the plain one passes. `-m clacoto_bench`:
    the bench runs, the plain one is deselected. `CLACOTO_TESTS_BENCH=1` without `-m`: both run.

    Search: bench skipped by default child proof, bench on demand marker env.
    """
    quiet = _bench_child(tmp_path / 'q', args=('-rs',))
    assert quiet.returncode == 0, quiet.stdout[-4000:] + quiet.stderr[-2000:]
    assert '1 passed, 1 skipped' in quiet.stdout
    assert 'bench level' in quiet.stdout                     # the skip reason names the way back

    marked = _bench_child(tmp_path / 'm', args=('-m', 'clacoto_bench'))
    assert marked.returncode == 0, marked.stdout[-4000:] + marked.stderr[-2000:]
    assert '1 passed, 1 deselected' in marked.stdout

    switched = _bench_child(tmp_path / 's', env_extra={'CLACOTO_TESTS_BENCH': '1'})
    assert switched.returncode == 0, switched.stdout[-4000:] + switched.stderr[-2000:]
    assert '2 passed' in switched.stdout


# ── the per-test environment reset ──

def test_a_plain_env_write_is_the_test_s_own_business():
    """A plain `os.environ` write during a test is the test's own business — it is visible during
    the test and belongs to the test's run, the way the dispatcher's label belongs to its own run.

    Search: plain env write visible during test, os.environ assignment test business.
    """
    os.environ['CLACOTO_NAME'] = 'cai'          # a plain assignment, like the dispatcher's label
    assert os.environ['CLACOTO_NAME'] == 'cai'


def test_the_plain_env_write_is_gone_for_the_next_test():
    """The suite's env reset drops what the code under test wrote with a plain assignment: the next
    test must not greet it — a stranger's label would answer its journal.

    Search: env reset between tests, os.environ leak dispatcher label, journal identity leak suite.
    """
    assert 'CLACOTO_NAME' not in os.environ


# ── the scoped cache reset ──

def test_scoped_dict_cache_purges_only_the_run_tree(monkeypatch):
    """`('module', 'attr', 'basetemp')` — the keys under the run's temp tree go out, the rest stays:

    a self-verifying cache of the static checkout is the per-worker payload, an entry of a dead
    `tmp_path` root must not accumulate. Only a plain `(module, attr)` entry is cleared whole.

    Search: basetemp scoped purge, static inventory survives reset.
    """
    from clacoto_tools.tests_ import tests_isolation
    from clacoto_tools.tests_ import tests_seam
    _seed_fake_caches(monkeypatch, tests_seam,
                      (('fake.scoped.caches', 'scoped', 'basetemp'),
                       ('fake.scoped.caches', 'plain')))

    cleared = tests_isolation.tests_isolation_cache_reset(basetemp='/run/basetemp/p0')
    assert '/run/basetemp/p0/test0' not in _CacheHost.scoped
    assert '/checkout/tree' in _CacheHost.scoped           # the static tree survives the reset
    assert ('not', 'a path') in _CacheHost.scoped          # non-path keys are not the temp tree
    assert not _CacheHost.plain                            # an ordinary entry clears whole as before
    assert cleared == ['fake.scoped.caches.scoped', 'fake.scoped.caches.plain']


def test_scoped_dict_cache_clears_whole_without_basetemp(monkeypatch):
    """No basetemp known — the strict answer: a scoped cache clears like any other.

    Search: reset without basetemp clears scoped cache, doubt is the reason to clear.
    """
    from clacoto_tools.tests_ import tests_isolation
    from clacoto_tools.tests_ import tests_seam
    _seed_fake_caches(monkeypatch, tests_seam, (('fake.scoped.caches', 'scoped', 'basetemp'),))

    cleared = tests_isolation.tests_isolation_cache_reset()
    assert not _CacheHost.scoped
    assert cleared == ['fake.scoped.caches.scoped']


def test_grammar_cache_is_the_accounts_own_and_only_when_it_exists(monkeypatch, tmp_path):
    """No download per test: the parsers of the machine are read in place, HOME is not asked."""
    import pwd
    from types import SimpleNamespace
    from clacoto_tools.tests_ import tests_isolation
    monkeypatch.setattr(pwd, 'getpwuid', lambda uid: SimpleNamespace(pw_dir=str(tmp_path)))
    assert tests_isolation._tests_isolation_grammar_cache() == ''
    (tmp_path / '.cache' / 'tree-sitter-language-pack').mkdir(parents=True)
    assert tests_isolation._tests_isolation_grammar_cache() == str(tmp_path / '.cache')


def test_contextvar_caches_reset_to_the_declared_value(monkeypatch):
    """A process-wide ContextVar is the suite's invisible shared state: the worker thread keeps
    ONE context, so the per-test reset must put the declared value back — an entry without a
    value resets to None, one with a value (a var whose default is not None) to its default.

    Search: contextvar reset between tests, process-wide search rank leak, reset declared value.
    """
    import contextvars
    from clacoto_tools.tests_ import tests_isolation
    from clacoto_tools.tests_ import tests_seam
    rank = contextvars.ContextVar('fake_last_rank')
    status = contextvars.ContextVar('fake_cache_status', default='miss')
    monkeypatch.setattr(_CacheHost, '_LAST', rank, raising=False)
    monkeypatch.setattr(_CacheHost, '_STATUS', status, raising=False)
    monkeypatch.setitem(sys.modules, 'fake.ctx.caches', _CacheHost)
    rank.set(['stale merged ranking of the previous test'])
    status.set('hit')
    monkeypatch.setattr(tests_seam, 'tests_seam_caches',
                        lambda: ((), (), (), (('fake.ctx.caches', '_LAST'),
                                              ('fake.ctx.caches', '_STATUS', 'miss'))))
    # the universal tables stay out: a neighbour's settings rows must not join the exact list
    monkeypatch.setattr(tests_isolation, '_CLACOTO_TEST_DICT_CACHES', ())
    monkeypatch.setattr(tests_isolation, '_CLACOTO_TEST_LRU_CACHES', ())
    monkeypatch.setattr(tests_isolation, '_CLACOTO_TEST_SINGLETON_CACHES', ())

    cleared = tests_isolation.tests_isolation_cache_reset()

    assert rank.get() is None and status.get() == 'miss'
    assert cleared == ['fake.ctx.caches._LAST', 'fake.ctx.caches._STATUS']


def test_the_module_sweep_and_the_reset_share_the_basetemp(request, tmp_path):
    """One owner of "what the run owns on disk": the helper answers the basetemp with a separator.

    Search: run basetemp helper trailing separator, module sweep and cache purge one root.
    """
    from clacoto_tools.tests_ import tests_isolation
    root = tests_isolation.tests_isolation_basetemp(request)
    assert root and root.endswith(os.sep)
    assert str(tmp_path).startswith(root)          # the test's own tree lives under it


# ── the real-home journal tripwire (the D1 rule) ──

def test_the_real_journal_is_watched_per_test_and_out_of_the_session_sweep(tmp_path):
    """The D1 guard: a test that appends to the real journal fails; the session finish does not.

    Search: test fails if any test appends to the real journal, journal watched per test,
    session sweep skips the journal, setting set journal tripwire.

    The journal sits in the watched set the per-test tripwire fails on and in the state snapshot,
    but not in the set the session-end sweep compares — the session finish writes its own
    `tests.run` line there at the very end, after every per-test window has closed.
    """
    import pytest
    from clacoto_tools.tests_.tests_isolation import (
        CLACOTO_HOME_GUARD_FILES, CLACOTO_HOME_JOURNAL_FILE, CLACOTO_HOME_SESSION_FILES,
        CLACOTO_HOME_STRICT_FILES, tests_isolation_home_check, tests_isolation_home_diff,
        tests_isolation_home_state)
    assert CLACOTO_HOME_JOURNAL_FILE in CLACOTO_HOME_GUARD_FILES
    assert CLACOTO_HOME_JOURNAL_FILE in CLACOTO_HOME_STRICT_FILES
    assert CLACOTO_HOME_JOURNAL_FILE not in CLACOTO_HOME_SESSION_FILES

    home = tmp_path / 'home'
    journal = home / CLACOTO_HOME_JOURNAL_FILE
    journal.parent.mkdir(parents=True)
    journal.write_text('{"kind": "tool.run"}\n', encoding='utf-8')

    # untouched: the per-test check is silent.
    assert tests_isolation_home_check(home, tests_isolation_home_state(home)) == []

    # an append (the D1 bug shape): the per-test tripwire fails and names the journal.
    before = tests_isolation_home_state(home)
    journal.write_text('{"kind": "tool.run"}\n{"kind": "setting.set", "payload": {}}\n',
                       encoding='utf-8')
    with pytest.raises(AssertionError) as raised:
        tests_isolation_home_check(home, before)
    assert CLACOTO_HOME_JOURNAL_FILE in str(raised.value)

    # the session sweep, comparing the same change by content, never names the journal.
    deep_before = tests_isolation_home_state(home, deep=True)
    journal.write_text(journal.read_text(encoding='utf-8') + '{"kind": "hook.timing"}\n',
                       encoding='utf-8')
    deep_after = tests_isolation_home_state(home, deep=True)
    assert tests_isolation_home_diff(deep_before, deep_after, files=CLACOTO_HOME_STRICT_FILES)
    assert tests_isolation_home_diff(deep_before, deep_after,
                                     files=CLACOTO_HOME_SESSION_FILES) == []


def test_home_write_emit_carries_count_first_paths_caller_and_repo(monkeypatch, tmp_path):
    """One `tests.home_write` row for a run that wrote the real home: the total, the first
    `~`-relative paths, the run's caller (its trigger) and its repository."""
    from clacoto_tools.tests_ import tests_isolation, tests_live_home_guard
    home = tmp_path / 'fakehome'
    with tests_live_home_guard._lock:
        tests_live_home_guard._state['real_home'] = str(home)
        tests_live_home_guard._state['violations'] = [
            f"deco: open('w') {home}/.cache/first.log",
            f"deco: open('w') {home}/.local/second.log"]
        tests_live_home_guard._state['overflow'] = 3
    seen = []
    monkeypatch.setattr(tests_isolation, '_clacoto_tests_emit',
                        lambda session, kind, payload: seen.append((kind, payload)))
    config = type('Config', (), {'_clacoto_tests_cwd': str(Path(__file__).resolve().parents[2]),
                                  '_clacoto_tests_trigger': 'precheck',
                                  'rootpath': Path(__file__).resolve().parents[2]})()
    try:
        tests_isolation._clacoto_tests_home_write_emit(type('Session', (), {'config': config})())
    finally:
        with tests_live_home_guard._lock:
            tests_live_home_guard._state['violations'] = []
            tests_live_home_guard._state['overflow'] = 0
    assert seen == [('tests.home_write', {'repo': 'clacoto', 'caller': 'precheck', 'count': 5,
                                          'paths': ['~/.cache/first.log', '~/.local/second.log']})]


def test_home_write_emit_is_silent_for_a_clean_run(monkeypatch):
    """No violations: the session writes no `tests.home_write` row at all."""
    from clacoto_tools.tests_ import tests_isolation, tests_live_home_guard
    tests_live_home_guard.tests_live_home_guard_reset()
    seen = []
    monkeypatch.setattr(tests_isolation, '_clacoto_tests_emit',
                        lambda session, kind, payload: seen.append((kind, payload)))
    config = type('Config', (), {'_clacoto_tests_cwd': str(Path(__file__).resolve().parents[2]),
                                  '_clacoto_tests_trigger': 'manual',
                                  'rootpath': Path(__file__).resolve().parents[2]})()
    tests_isolation._clacoto_tests_home_write_emit(type('Session', (), {'config': config})())
    assert seen == []


# ── the suite's own events do not become a home-write report ──

_HOME_GUARD_CHILD_CONFTEST = '''
import atexit
import json
import os
from pathlib import Path

from clacoto_tools.tests_ import tests_live_home_guard as _guard

_DECOY = Path(os.environ['DECOY_REAL_HOME'])
_REPORT = Path(os.environ['GUARD_EVENT_REPORT'])
_guard.tests_live_home_guard_real_home = lambda: str(_DECOY)

pytest_plugins = ['clacoto_tools.tests_.tests_isolation']

from clacoto_tools.tests_ import tests_isolation as _iso  # noqa: E402

# The decoy stands for a real launch home, not a temporary one.
_iso._clacoto_tests_synthetic_home = lambda home: False
# The child demonstrates a real home write; the run's own verdict has its own tests.
_iso._clacoto_live_home_foreign_guard = lambda: True
_seen = []
_emit = _iso._clacoto_tests_emit


def _spy(session, kind, payload):
    _seen.append({'kind': kind, 'payload': payload})
    if kind != 'tests.home_write':
        _emit(session, kind, payload)


_iso._clacoto_tests_emit = _spy


def _store():
    _REPORT.write_text(json.dumps(_seen), encoding='utf-8')


atexit.register(_store)
'''

_HOME_GUARD_CLEAN_CHILD_TEST = '''
def test_the_run_writes_nothing():
    assert True
'''

_HOME_GUARD_WRITING_CHILD_TEST = '''
import os
from pathlib import Path


def test_a_write_into_the_real_home():
    (Path(os.environ['DECOY_REAL_HOME']) / '.cache' / 'leak-from-test.log').write_text(
        'leak', encoding='utf-8')
'''


def _home_guard_child(tmp_path, test_source):
    """Run a child suite under a decoy real home; give back the run, the decoy and its report."""
    foreign = tmp_path / 'guard-service'
    foreign.mkdir()
    decoy = tmp_path / 'decoy-real-home'
    (decoy / '.cache' / 'clacoto' / 'journal').mkdir(parents=True)
    report = tmp_path / 'guard-events.json'
    (foreign / 'conftest.py').write_text(_HOME_GUARD_CHILD_CONFTEST, encoding='utf-8')
    (foreign / 'test_guard_run.py').write_text(test_source, encoding='utf-8')
    env = {key: os.environ[key] for key in ('PATH', 'CLACOTO_TESTS_SANDBOX',
           'CLACOTO_TESTS_SANDBOX_REAL_HOME', 'CLACOTO_TESTS_SANDBOX_OFF') if key in os.environ}
    paths = os.pathsep.join([str(SRC), *(os.path.abspath(one) for one in sys.path if one)])
    env.update(HOME=str(decoy), PYTHONPATH=paths, PYTHONDONTWRITEBYTECODE='1',
               DECOY_REAL_HOME=str(decoy), GUARD_EVENT_REPORT=str(report))
    env.setdefault('CLACOTO_TESTS_SANDBOX', '1')
    done = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                           str(foreign / 'test_guard_run.py')],
                          cwd=str(foreign), env=env, capture_output=True, text=True, timeout=300)
    return done, decoy, report


def test_a_clean_run_emits_tests_run_without_a_home_write_event(tmp_path):
    """A child suite under a decoy real home emits `tests.run` and no `tests.home_write`:
    the plugin's own journal write lands after the home-write summary is taken."""
    done, decoy, report = _home_guard_child(tmp_path, _HOME_GUARD_CLEAN_CHILD_TEST)
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]
    kinds = [event['kind'] for event in json.loads(report.read_text(encoding='utf-8'))]
    assert 'tests.run' in kinds
    assert 'tests.home_write' not in kinds
    journal = decoy / '.cache' / 'clacoto' / 'journal' / 'events.jsonl'
    events = [json.loads(one) for one in journal.read_text(encoding='utf-8').splitlines()
              if one.strip()]
    assert any(event.get('kind') == 'tests.run' for event in events)


def test_a_write_during_the_run_is_still_reported_as_a_home_write(tmp_path):
    """A write a test makes under the decoy real home is reported: the run emits `tests.home_write`
    with its `~`-relative path even though the summary is captured before the plugin's own events."""
    done, _decoy, report = _home_guard_child(tmp_path, _HOME_GUARD_WRITING_CHILD_TEST)
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]
    events = json.loads(report.read_text(encoding='utf-8'))
    home_writes = [event for event in events if event['kind'] == 'tests.home_write']
    assert len(home_writes) == 1
    payload = home_writes[0]['payload']
    assert payload['count'] >= 1
    assert '~/.cache/leak-from-test.log' in payload['paths']


# ── the plugin switches itself on nowhere: the project declares it, or it is absent ──

def test_the_distribution_ships_no_pytest11_entry_point():
    """The manifest declares no `pytest11` entry: installing the package loads no plugin anywhere.

    Search: no pytest11 entry point in the manifest, isolation loads only by declaration

    The entry point used to make this distribution a pytest plugin of every project on the machine —
    a side effect no one asked for, and the dangerous kind: a suite that quietly loses the isolation
    starts writing into the real home. The law here is mechanical: the manifest section is gone, and
    with it the only channel that could load the plugin without the project saying so.
    """
    if sys.version_info < (3, 11):
        pytest.skip('reading pyproject.toml needs tomllib (python 3.11+)')
    import tomllib
    data = tomllib.loads((SRC / 'pyproject.toml').read_text(encoding='utf-8'))
    points = data['project'].get('entry-points', {})
    assert 'pytest11' not in points, f'the manifest ships a pytest11 plugin: {points["pytest11"]}'
    assert all('tests_isolation' not in str(value) for value in points.values()), points


_SILENT_CHILD_TEST = '''
import os
from pathlib import Path


def test_the_plain_test_runs(tmp_path):
    assert Path.home() == Path(os.environ['HOME'])
'''


def test_an_installed_copy_switches_nothing_on(tmp_path):
    """A foreign project that only INSTALLS the package sees none of our plugins in `--trace-config`.

    Search: foreign project sees no clacoto plugin, pytest trace-config plugin absence, install is
    not adoption

    The project has no conftest, no `-p`, nothing of ours in its own manifest — and it must not
    inherit our session isolation from the interpreter alone. The child runs over the same checkout
    (`PYTHONPATH`), which is how a person's service has the package: importable and installed.
    """
    if _installed_ships_the_entry_point():
        pytest.skip('this interpreter still carries clacoto-tools metadata built while the package '
                    'shipped a pytest11 entry point — the live absence holds from the next install on')
    project = tmp_path / 'service'
    project.mkdir()
    (project / 'test_plain.py').write_text(_SILENT_CHILD_TEST, encoding='utf-8')
    env = {key: os.environ[key] for key in ('PATH',) if key in os.environ}
    env.update(HOME=str(tmp_path / 'home'), PYTHONPATH=str(SRC), PYTHONDONTWRITEBYTECODE='1',
               CLACOTO_TESTS_SANDBOX_OFF='1')
    done = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                           '--trace-config', str(project / 'test_plain.py')],
                          cwd=str(project), env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]
    assert '1 passed' in done.stdout
    ours = [line for line in done.stdout.splitlines()
            if 'PLUGIN registered' in line and 'clacoto_tools.tests_' in line]
    assert not ours, f'the install switched our plugin on: {ours}'


def test_the_own_declaration_switches_it_on(tmp_path):
    """The other half: the project that NAMES the plugin gets it — that is the only switch.

    Search: conftest declaration loads the plugin, pytest trace-config plugin presence
    """
    project = tmp_path / 'service'
    project.mkdir()
    (project / 'conftest.py').write_text(
        "pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n", encoding='utf-8')
    (project / 'test_plain.py').write_text(_SILENT_CHILD_TEST, encoding='utf-8')
    env = {key: os.environ[key] for key in ('PATH',) if key in os.environ}
    env.update(HOME=str(tmp_path / 'home'), PYTHONPATH=str(SRC), PYTHONDONTWRITEBYTECODE='1',
               CLACOTO_TESTS_SANDBOX_OFF='1')
    done = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                           '--trace-config', str(project / 'test_plain.py')],
                          cwd=str(project), env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]
    assert any('clacoto_tools.tests_.tests_isolation' in line
               for line in done.stdout.splitlines() if 'PLUGIN registered' in line), \
        'a project that declares the plugin did not get it'


def test_a_run_from_the_repository_root_belongs_to_the_package_pytest_took_as_root(tmp_path):
    """`pytest alpha/tests/x.py` at the root is alpha's run; a launch folder that is not above
    pytest's root stays the place."""
    from clacoto_tools.tests_ import tests_isolation
    class Config:
        """A config with the two folders the rule looks at."""
        rootpath = tmp_path / 'alpha'
        _clacoto_tests_cwd = str(tmp_path)
    config = Config()
    assert tests_isolation._clacoto_tests_place(config) == str(tmp_path / 'alpha')
    config._clacoto_tests_cwd = str(tmp_path / 'alpha' / 'src')
    assert tests_isolation._clacoto_tests_place(config) == str(tmp_path / 'alpha' / 'src')
    config._clacoto_tests_cwd = ''
    assert tests_isolation._clacoto_tests_place(config) == str(tmp_path / 'alpha')


def test_main_root_follows_project_ownership_on_real_checkouts(tmp_path):
    """Nested pyproject is not a boundary; .clacoto and plugin manifests are; main checkout is the subject."""
    from clacoto_tools.tests_ import tests_isolation
    repo = _real_repo(tmp_path, 'repo')
    (repo / '.clacoto').mkdir()
    (repo / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (repo / 'backend').mkdir()
    (repo / 'backend' / 'pyproject.toml').write_text('[project]\nname = "backend"\n', encoding='utf-8')
    _commit(repo)

    assert tests_isolation._clacoto_tests_main_root(str(repo / 'backend')) == repo.resolve()
    worktree = tmp_path / 'worktree'
    _git(repo, 'worktree', 'add', '-q', '--detach', str(worktree))
    assert tests_isolation._clacoto_tests_main_root(str(worktree / 'backend')) == repo.resolve()

    plugins = _real_repo(tmp_path, 'plugins')
    alpha = plugins / 'alpha'
    (alpha / 'src').mkdir(parents=True)
    (alpha / '.claude-plugin').mkdir()
    (alpha / '.claude-plugin' / 'plugin.json').write_text(
        '{"name": "alpha", "version": "0.1.0"}\n', encoding='utf-8')
    (alpha / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    beta = plugins / 'beta'
    (beta / 'src').mkdir(parents=True)
    (beta / '.clacoto').mkdir()
    (beta / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (beta / 'pyproject.toml').write_text('[project]\nname = "beta"\n', encoding='utf-8')
    _commit(plugins)

    assert tests_isolation._clacoto_tests_main_root(str(alpha / 'src')) == alpha.resolve()
    assert tests_isolation._clacoto_tests_main_root(str(beta / 'src')) == beta.resolve()
    worktree = tmp_path / 'plugins-worktree'
    _git(plugins, 'worktree', 'add', '-q', '--detach', str(worktree))
    assert tests_isolation._clacoto_tests_main_root(str(worktree / 'alpha' / 'src')) == alpha.resolve()

    outside = tmp_path / 'outside'
    outside.mkdir()
    assert tests_isolation._clacoto_tests_main_root(str(outside)) == outside


# ── implementation details ──

class _CacheHost:
    """A stand-in for an imported module: the reset walks `sys.modules` by name, never imports."""
    scoped = None
    plain = None


def _seed_fake_caches(monkeypatch, tests_seam, entries):
    """Put a fake subscriber table and a fake module into the process for one reset call.

    Search: fake cache tables for reset, universal tables pinned out of the reset test.

    The universal tables are pinned empty too: a neighbour that registered settings rows
    (`config_setting._MANUAL`) would otherwise join the `cleared` list of a test that
    asserts on the fake tables alone — the exact-list assertion is about the seam tables.
    """
    from clacoto_tools.tests_ import tests_isolation
    _CacheHost.scoped = {'/checkout/tree': ['inventory'],
                         '/run/basetemp/p0/test0': ['dead root'],
                         ('not', 'a path'): ['kept anyway']}
    _CacheHost.plain = {'anything': ['goes out']}
    monkeypatch.setitem(sys.modules, 'fake.scoped.caches', _CacheHost)
    monkeypatch.setattr(tests_seam, 'tests_seam_caches',
                        lambda: (entries, (), ()))
    monkeypatch.setattr(tests_isolation, '_CLACOTO_TEST_DICT_CACHES', ())
    monkeypatch.setattr(tests_isolation, '_CLACOTO_TEST_LRU_CACHES', ())
    monkeypatch.setattr(tests_isolation, '_CLACOTO_TEST_SINGLETON_CACHES', ())


def _child_run(tmp_path) -> subprocess.CompletedProcess:
    """Launch the child pytest from inside the foreign project dir; give back the whole run."""
    foreign = tmp_path / 'cai-service'      # a stranger's checkout the child launches from
    foreign.mkdir()
    home = tmp_path / 'home'
    home.mkdir()
    (foreign / 'conftest.py').write_text(_CHILD_CONFTEST.format(foreign=str(foreign)),
                                         encoding='utf-8')
    (foreign / 'test_isolated.py').write_text(_CHILD_TEST.format(foreign=str(foreign)),
                                              encoding='utf-8')
    # The sandbox marker keys are carried so the child pytest sees the run is already sandboxed and
    # does not re-exec under a nested bwrap (which an AppArmor profile may refuse). The child still
    # gets its own fresh home below, so the isolation law holds either way.
    env = {**{key: os.environ[key] for key in ('PATH', 'CLACOTO_TESTS_SANDBOX',
           'CLACOTO_TESTS_SANDBOX_REAL_HOME', 'CLACOTO_TESTS_SANDBOX_OFF') if key in os.environ},
           'HOME': str(home), 'PYTHONPATH': str(SRC), 'PYTHONDONTWRITEBYTECODE': '1',
           # what a project runner injects into every command it launches:
           'CLACOTO_NAME': 'cai', 'PROJECT_AI_NAME': 'cai-legacy',
           'OPENSEARCH_STRATEGY': 'launcher-strategy'}
    return subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                           str(foreign / 'test_isolated.py')],
                          cwd=str(foreign), env=env, capture_output=True, text=True, timeout=300)


def _bench_child(tmp_path, args=(), env_extra=None):
    """A child suite of two tests, one of them bench level; give back the whole run.

    The child shares the shape of the isolation child: a fresh home, the same checkout on
    `PYTHONPATH`, the sandbox marker keys carried so no nested bwrap is attempted.
    """
    foreign = tmp_path / 'cai-service'      # a stranger's checkout the child launches from
    foreign.mkdir(parents=True)             # the per-run parent (`tmp_path / 'q'`) is not there yet
    home = tmp_path / 'home'
    home.mkdir()
    (foreign / 'conftest.py').write_text(_CHILD_CONFTEST.format(foreign=str(foreign)),
                                         encoding='utf-8')
    (foreign / 'test_bench_level.py').write_text(_BENCH_CHILD_TEST, encoding='utf-8')
    env = {**{key: os.environ[key] for key in ('PATH', 'CLACOTO_TESTS_SANDBOX',
           'CLACOTO_TESTS_SANDBOX_REAL_HOME', 'CLACOTO_TESTS_SANDBOX_OFF') if key in os.environ},
           'HOME': str(home), 'PYTHONPATH': str(SRC), 'PYTHONDONTWRITEBYTECODE': '1',
           **(env_extra or {})}
    return subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *args,
                           str(foreign / 'test_bench_level.py')],
                          cwd=str(foreign), env=env, capture_output=True, text=True, timeout=300)


def _retention_child(tmp_path, args=()):
    """A child pytest that prints its retention values and basetemp; the run is the answer.

    Search: child pytest retention proof, basetemp under the run home child run.
    """
    foreign = tmp_path / 'retention-service'
    foreign.mkdir()
    home = tmp_path / 'home'
    home.mkdir()
    (foreign / 'conftest.py').write_text(
        "pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n", encoding='utf-8')
    (foreign / 'test_retention.py').write_text(_RETENTION_CHILD_TEST, encoding='utf-8')
    env = {key: os.environ[key] for key in ('PATH', 'CLACOTO_TESTS_SANDBOX',
                                            'CLACOTO_TESTS_SANDBOX_REAL_HOME',
                                            'CLACOTO_TESTS_SANDBOX_OFF') if key in os.environ}
    env.update(HOME=str(home), PYTHONPATH=str(SRC), PYTHONDONTWRITEBYTECODE='1')
    return subprocess.run([sys.executable, '-m', 'pytest', '-q', '-s', '-p', 'no:cacheprovider',
                           *args, str(foreign / 'test_retention.py')],
                          cwd=str(foreign), env=env, capture_output=True, text=True, timeout=300)


def _retention_printed(run):
    """The child's printed values as a dict: RETENTION, BASETEMP, TMPPATH.

    Search: parse child pytest printed proof values.
    """
    return {word: rest for word, _, rest in
            (line.partition(' ') for line in run.stdout.splitlines())
            if word in ('RETENTION', 'BASETEMP', 'TMPPATH')}


def _installed_ships_the_entry_point() -> bool:
    """Whether the clacoto-tools installed for THIS interpreter still declares the plugin.

    A venv built before the entry point was dropped keeps declaring it in its metadata; only the
    source of truth — the manifest above — changed. The live proof below is honest about that: it
    runs where the installed copy matches the source, and says so where the environment is older.
    """
    import importlib.metadata as md
    return any(one.group == 'pytest11'
               for dist in md.distributions()
               if (dist.metadata['Name'] or '').lower() == 'clacoto-tools'
               for one in dist.entry_points)
