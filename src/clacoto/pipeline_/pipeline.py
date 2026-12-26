"""A pipeline: named steps in branches that run side by side, and one answer for all of them.

Search: run steps of a pipeline, parallel branches of checks, every failure at once, step record.
Documentation: pipeline

A branch goes step by step and ends at its first stop: the next step needs what this one made. The
other branch goes on to its own end, so one run names the failures of all branches.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable


class PipelineStop(Exception):
    """A step says no: the text is for a person, `tail` holds the lines of the program behind it."""

    def __init__(self, text: str, tail: str = '', reason: str = ''):
        super().__init__(text)
        self.tail = tail
        self.reason = reason


class PipelineSkip(Exception):
    """A step says the branch does not need it: `reason` is the row code, `text` is its line."""

    def __init__(self, reason: str, text: str = ''):
        super().__init__(text or reason)
        self.reason = reason


@dataclass(frozen=True)
class PipelineStep:
    """One step: its name in the report, its branch, and the action that gets the run and returns a line."""

    name: str
    branch: str
    action: Callable


def pipeline_run(steps, run) -> list:
    """Run every branch of `steps` over the same `run`; return the rows in the order of the steps.

    Search: run pipeline steps, branches in parallel, stop a branch at its first failure.

    Args:
        steps: `PipelineStep` records; the steps of one branch keep their order.
        run: the object the steps read and fill in; a branch writes only its own fields.

    Returns:
        list: rows `{'step', 'result', 'sec', 'detail', 'reason', 'error', 'tail'}`; `result` is `ok`,
        `failed`, `skipped` for a step that raised `PipelineSkip`, or `skipped` with the reason of the
        failed step for a step behind it.
    """
    steps = list(steps)
    branches: dict = {}
    for step in steps:
        branches.setdefault(step.branch, []).append(step)
    if len(branches) == 1:
        # One branch is the calling thread: a Ctrl-C lands at once, with no pool
        # worker still running the steps behind it.
        rows = _branch_run(next(iter(branches.values())), run)
        return [rows[step.name] for step in steps]
    rows: dict = {}
    with ThreadPoolExecutor(max_workers=max(1, len(branches))) as pool:
        for done in pool.map(lambda own: _branch_run(own, run), branches.values()):
            rows.update(done)
    return [rows[step.name] for step in steps]


def _branch_run(steps, run) -> dict:
    rows, stopped = {}, ''
    for step in steps:
        row = {'step': step.name, 'result': 'ok', 'sec': 0.0, 'detail': '', 'reason': '', 'error': ''}
        rows[step.name] = row
        if stopped:
            row.update(result='skipped', reason=f'after {stopped}')
            continue
        started = time.monotonic()
        try:
            row['detail'] = str(step.action(run) or '')
        except PipelineSkip as skip:
            row.update(result='skipped', detail=str(skip), reason=skip.reason)
        except PipelineStop as stop:
            row.update(result='failed', error=str(stop), detail=str(stop), tail=stop.tail)
            if stop.reason:
                row['reason'] = stop.reason
        except Exception as bad:                         # noqa: BLE001 — a crash of a step is its answer
            row.update(result='failed', error=f'{type(bad).__name__}: {bad}', detail=f'{type(bad).__name__}: {bad}')
        row['sec'] = round(time.monotonic() - started, 3)
        stopped = step.name if row['result'] == 'failed' else ''
    return rows
