"""Tests for the pipeline: branches side by side, every failure at once, a stop only in its own branch."""
import threading
import pytest

from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStep, PipelineStop, pipeline_run


def test_a_failed_branch_ends_and_the_other_goes_on():
    """Both failures are in one report, and only the steps behind a failure are skipped."""
    def crash(_run):
        raise ValueError('broken')
    seen = []
    steps = [PipelineStep('merge', 'one', _stop), PipelineStep('tests', 'one', seen.append),
             PipelineStep('build', 'two', lambda run: f'built {run}'), PipelineStep('data', 'two', crash)]
    rows = {one['step']: one for one in pipeline_run(steps, 'x')}
    assert list(rows) == ['merge', 'tests', 'build', 'data'], 'the order of the list'
    assert (rows['merge']['result'], rows['merge']['error'], rows['merge']['tail']) == ('failed', 'does not fit', 'line one')
    assert (rows['tests']['result'], rows['tests']['reason'], seen) == ('skipped', 'after merge', [])
    assert (rows['build']['result'], rows['build']['detail']) == ('ok', 'built x')
    assert (rows['data']['result'], rows['data']['error']) == ('failed', 'ValueError: broken')


def test_the_branches_run_at_the_same_time():
    """Each branch waits for the other one, so a run one after another would never end well."""
    meet = threading.Barrier(2, timeout=20)
    rows = pipeline_run([PipelineStep('left', 'one', lambda _run: meet.wait() * 0),
                         PipelineStep('right', 'two', lambda _run: meet.wait() * 0)], None)
    assert [one['result'] for one in rows] == ['ok', 'ok']


def test_a_stop_carries_its_reason_code():
    """A failed step keeps its text and tail and also names the code of the row."""
    def refuse(_run):
        raise PipelineStop('does not fit', 'line one', reason='no_room')
    rows = pipeline_run([PipelineStep('merge', 'one', refuse),
                         PipelineStep('tests', 'one', lambda _run: 'tests')], 'x')
    assert (rows[0]['result'], rows[0]['reason'], rows[0]['error'], rows[0]['tail']) == (
        'failed', 'no_room', 'does not fit', 'line one')
    assert (rows[1]['result'], rows[1]['reason']) == ('skipped', 'after merge')


def test_a_step_may_skip_with_a_reason_and_the_branch_goes_on():
    """A skipped answer keeps the branch running, names its reason and leaves no error."""
    seen = []
    def skip(_run):
        raise PipelineSkip('dry-run', 'commands only')
    rows = pipeline_run([PipelineStep('build', 'one', skip),
                         PipelineStep('check', 'one', seen.append)], 'x')
    assert (rows[0]['result'], rows[0]['reason'], rows[0]['detail'], rows[0]['error']) == (
        'skipped', 'dry-run', 'commands only', '')
    assert seen == ['x']
    assert rows[1]['result'] == 'ok'


def test_a_single_branch_runs_in_the_calling_thread():
    """One branch has no pool: its action sees the thread that called `pipeline_run`."""
    seen = []
    def act(_run):
        seen.append(threading.current_thread())
        return 'done'
    rows = pipeline_run([PipelineStep('only', 'one', act)], 'x')
    assert rows[0]['result'] == 'ok'
    assert seen == [threading.current_thread()]


def test_a_single_branch_keyboard_interrupt_leaves_at_once():
    """Ctrl-C in one branch ends the run at once; the steps behind it never run."""
    seen = []
    def interrupt(_run):
        raise KeyboardInterrupt
    steps = [PipelineStep('first', 'one', interrupt),
             PipelineStep('second', 'one', seen.append)]
    with pytest.raises(KeyboardInterrupt):
        pipeline_run(steps, 'x')
    assert seen == []


def test_several_branches_keep_the_pool():
    """With several branches the pool is still there: each branch waits for the other."""
    meet = threading.Barrier(2, timeout=20)
    rows = pipeline_run([PipelineStep('left', 'one', lambda _run: meet.wait() * 0),
                         PipelineStep('right', 'two', lambda _run: meet.wait() * 0)], None)
    assert [one['result'] for one in rows] == ['ok', 'ok']


def _stop(_run):
    raise PipelineStop('does not fit', 'line one')
