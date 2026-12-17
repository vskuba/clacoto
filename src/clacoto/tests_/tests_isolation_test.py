"""The proof that a suite launched from inside a foreign project is isolated: a real child pytest.

Search: proof of session isolation, pytest launched from foreign project dir, caller env leak child.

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
from pathlib import Path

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
    from clacoto.project.project import clacoto_env_value
    assert clacoto_env_value('CLACOTO_NAME') == ''


def test_the_session_stands_away_from_the_launch_tree(foreign):
    assert not Path.cwd().is_relative_to(foreign)
'''

_CHILD_CONFTEST = '''
import pytest
from pathlib import Path

pytest_plugins = ['clacoto.tests_.tests_isolation']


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
    from clacoto.tests_ import tests_isolation as iso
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


def test_real_session_writes_one_tests_run_to_the_named_journal(tmp_path):
    """A real-home session with an explicit temp journal records exactly one `tests.run` event
    there (never the real journal): the counts, the partial suite kind and the integrate trigger.

    Search: tests run emission one event, suite run counts trigger journal write.
    """
    from clacoto.tests_ import tests_isolation as iso
    journal = tmp_path / 'events.jsonl'
    foreign = tmp_path / 'proj'
    foreign.mkdir()
    (foreign / 'conftest.py').write_text("pytest_plugins = ['clacoto.tests_.tests_isolation']\n",
                                         encoding='utf-8')
    (foreign / 'test_x.py').write_text('def test_a():\n    assert True\n', encoding='utf-8')
    env = {**os.environ, 'HOME': str(iso._REAL_HOME), 'PYTHONPATH': str(SRC),
           'PYTHONDONTWRITEBYTECODE': '1', 'CLACOTO_JOURNAL_FILE': str(journal),
           'CLACOTO_TESTS_TRIGGER': 'integrate'}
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
    assert payload['exitstatus'] == 0


def test_synthetic_home_detection(tmp_path):
    """A pytest temp tree (or any temp dir) is a synthetic launch home; a real home is not.

    Search: synthetic home detection, tests run child home skip.
    """
    from clacoto.tests_ import tests_isolation as iso
    assert iso._clacoto_tests_synthetic_home(tmp_path / 'home')
    assert iso._clacoto_tests_synthetic_home(Path('/tmp/pytest-of-x/pytest-1/test_0/home'))
    assert not iso._clacoto_tests_synthetic_home(Path('/home/someone'))


def test_suite_kind_and_workers_and_slowest():
    """The payload helpers: full vs partial selection, the xdist worker count, the slowest ids.

    Search: tests run suite kind workers slowest helpers.
    """
    from clacoto.tests_ import tests_isolation as iso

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


# ── implementation details ──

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
