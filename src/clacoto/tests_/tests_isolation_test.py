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
    env = {**{key: os.environ[key] for key in ('PATH',) if key in os.environ},
           'HOME': str(home), 'PYTHONPATH': str(SRC), 'PYTHONDONTWRITEBYTECODE': '1',
           # what a project runner injects into every command it launches:
           'CLACOTO_NAME': 'cai', 'PROJECT_AI_NAME': 'cai-legacy',
           'OPENSEARCH_STRATEGY': 'launcher-strategy'}
    return subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                           str(foreign / 'test_isolated.py')],
                          cwd=str(foreign), env=env, capture_output=True, text=True, timeout=300)
