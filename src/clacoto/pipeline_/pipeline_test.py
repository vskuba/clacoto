"""Tests for the pipeline: branches side by side, every failure at once, a stop only in its own branch."""
import threading

from clacoto.pipeline_.pipeline import PipelineStep, PipelineStop, pipeline_run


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


def _stop(_run):
    raise PipelineStop('does not fit', 'line one')
