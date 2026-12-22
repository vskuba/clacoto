"""Record the owner's answer to a tool-loop nudge: yes, later or never.

Search: tool loop answer CLI, record human yes later never, suppress tool decision forever,
snooze a tool decision, loop.answer journal.
Documentation: tool_loop

The Stop nudge asks the agent to put a matured tool candidate to the owner. This module is the
one place that records the answer for a decision id:

* `yes` settles the decision as accepted and prints the ready task text for the agent to follow;
* `later` snoozes it for `loop.answer_later_days` days (default 7);
* `never` rejects it for good — the decision never returns.

Every answer writes one `loop.answer` journal event (machine facts only) and one entry in the
machine-wide decisions state. The layer CLI is `cct tool_.tool_loop_answer <id> yes|later|never`;
the nudge prints the plugin-root `cct-loop-answer` runner so a project's pinned `cct` cannot
shadow it.
"""
import os
import sys
import time
from pathlib import Path

from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions,
                                                tool_usage_decisions_inventory,
                                                tool_usage_decisions_signals,
                                                tool_usage_decisions_state_load,
                                                tool_usage_decisions_state_save,
                                                tool_usage_decisions_task)

TOOL_LOOP_ANSWER_KIND = 'loop.answer'
TOOL_LOOP_ANSWER_CHOICES = ('yes', 'later', 'never')
TOOL_LOOP_ANSWER_ACTIONS = {'yes': 'accept', 'later': 'snooze', 'never': 'reject'}
TOOL_LOOP_ANSWER_LATER_DAYS_SETTING = 'loop.answer_later_days'
TOOL_LOOP_ANSWER_LATER_DAYS_DEFAULT = 7
TOOL_LOOP_ANSWER_LATER_DAYS_FLOOR = 1
TOOL_LOOP_ANSWER_LATER_DAYS_CEILING = 365


def tool_loop_answer_later_days() -> int:
    """The `later` snooze length in days, clamped to the declared bounds (default 7).

    Search: loop answer later days setting, snooze days for a tool answer.
    """
    from clacoto_tools.config_.config_setting import config_setting_get
    try:
        number = int(config_setting_get(TOOL_LOOP_ANSWER_LATER_DAYS_SETTING,
                                        default=TOOL_LOOP_ANSWER_LATER_DAYS_DEFAULT))
    except (TypeError, ValueError):
        number = TOOL_LOOP_ANSWER_LATER_DAYS_DEFAULT
    return max(TOOL_LOOP_ANSWER_LATER_DAYS_FLOOR,
               min(TOOL_LOOP_ANSWER_LATER_DAYS_CEILING, number))


def tool_loop_answer_report(root='.') -> dict:
    """The project's current decisions report, so the CLI can find the decision by id.

    Search: current tool decisions for the answer CLI, find a decision by id.
    """
    root = Path(root)
    from clacoto.project.project_files import project_files_journal_labels
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_owner
    from clacoto.tool_.tool_usage_journal import tool_usage_journal_load
    project = tool_usage_bash_owner(root)
    labels = {str(one).lower() for one in project_files_journal_labels(project, root) if one}
    labels.add(str(project).lower())
    events = [event for event in tool_usage_journal_load('', 0)
              if _answer_event_mine(event, labels, root)]
    signals = [signal for signal in tool_usage_decisions_signals()
               if str(signal.get('project') or '').strip().lower() in labels]
    inventory = tool_usage_decisions_inventory(str(root))
    return tool_usage_decisions(events, inventory, signals,
                                tool_usage_decisions_state_load(), days=0,
                                scope='project', light=False, projects=labels)


def tool_loop_answer(decision_id: str, answer: str, report: dict | None = None,
                     path: str = '', now: float | None = None, cwd: str = '',
                     project: str = '') -> dict:
    """Record one owner answer for a decision id; returns the answer, action and task.

    Search: record a tool decision answer, apply yes later never to a decision id, loop answer
    journal event.

    Args:
        decision_id: the decision id the nudge printed.
        answer: `yes` / `later` / `never`.
        report: the current decisions report; None — built for `cwd`.
        path: decisions state file; empty — the machine-wide default.
        now: epoch seconds; empty — the current time.
        cwd: the project working directory; empty — the process cwd.
        project: the journal project label; empty — the cwd owner.

    Returns:
        dict: `{ok, id, answer, action, task, days, saved}`; `ok` is False on a bad answer or a
        failed state save, with `error` naming the cause.
    """
    answer = str(answer or '').strip().lower()
    decision_id = str(decision_id or '').strip()
    if answer not in TOOL_LOOP_ANSWER_CHOICES:
        return {'ok': False, 'error': f'answer must be one of {"|".join(TOOL_LOOP_ANSWER_CHOICES)}',
                'id': decision_id, 'answer': answer}
    if not decision_id:
        return {'ok': False, 'error': 'a decision id is required', 'id': decision_id,
                'answer': answer}
    cwd = cwd or os.getcwd()
    if report is None:
        report = tool_loop_answer_report(cwd)
    decision = next((row for row in report.get('decisions') or []
                     if row.get('id') == decision_id), None)
    state = tool_usage_decisions_state_load(path)
    prior = state.get(decision_id) if isinstance(state.get(decision_id), dict) else {}
    action = TOOL_LOOP_ANSWER_ACTIONS[answer]
    days = tool_loop_answer_later_days() if answer == 'later' else 0
    stamp = int(now if now is not None else time.time())
    state[decision_id] = {
        'action': action,
        'note': f'owner answer: {answer}',
        'ts': stamp,
        'weight': float((decision or {}).get('weight') or prior.get('weight') or 0.0),
        'name': str(((decision or {}).get('suggest') or {}).get('name')
                    or prior.get('name') or ''),
        'done': False,
    }
    saved = tool_usage_decisions_state_save(state, path)
    if not project:
        try:
            from clacoto.tool_.tool_usage_bash import tool_usage_bash_owner
            project = tool_usage_bash_owner(Path(cwd))
        except Exception:                    # noqa: BLE001 — a missing project label is fine
            project = ''
    payload = {'id': decision_id, 'choice': answer, 'action': action,
               'kind': str((decision or {}).get('kind') or ''),
               'key': str((decision or {}).get('key') or ''),
               'name': state[decision_id]['name'], 'days': days}
    journaled = False
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        journaled = clacoto_journal_append(TOOL_LOOP_ANSWER_KIND, payload, project=project,
                                           cwd=cwd, ts=float(now) if now is not None else None)
    except Exception:                        # noqa: BLE001 — journaling never cancels the answer
        journaled = False
    task = tool_usage_decisions_task(decision) if answer == 'yes' and decision else ''
    return {'ok': bool(saved), 'id': decision_id, 'answer': answer, 'action': action,
            'task': task, 'days': days, 'saved': saved, 'journaled': journaled}


def tool_loop_answer_settings_registration() -> dict:
    """The settings row for the `later` snooze length.

    Search: answer later days settings row, loop answer setting registration.
    """
    return {'contract': 1, 'settings': [{
        'key': TOOL_LOOP_ANSWER_LATER_DAYS_SETTING,
        'label': 'Snooze a tool answer for days',
        'kind': 'int',
        'default': TOOL_LOOP_ANSWER_LATER_DAYS_DEFAULT,
        'bounds': [TOOL_LOOP_ANSWER_LATER_DAYS_FLOOR, TOOL_LOOP_ANSWER_LATER_DAYS_CEILING],
        'unit': 'days',
        'help': 'How many days a human `later` answer hides the decision before the nudge may '
                'offer it again. `never` stays suppressed for good; `yes` proceeds at once.',
        'tab': 'retro',
        'group': 'creation',
        'order': 126,
        'owner': 'tool_/tool_loop_answer.py',
    }]}


def tool_loop_answer_main(argv=None) -> int:
    """The `cct tool_.tool_loop_answer <id> yes|later|never` CLI entry.

    Search: tool loop answer command, cct tool_.tool_loop_answer.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[1].lower() not in TOOL_LOOP_ANSWER_CHOICES:
        print('usage: cct tool_.tool_loop_answer <decision-id> yes|later|never',
              file=sys.stderr)
        return 2
    result = tool_loop_answer(args[0], args[1])
    if not result.get('ok'):
        print(result.get('error') or 'the answer was not saved', file=sys.stderr)
        return 2
    if result['answer'] == 'yes':
        if result['task']:
            print(result['task'])
        else:
            print(f"yes: recorded {result['id']} — proceed with the task from the nudge")
    elif result['answer'] == 'later':
        print(f"later: {result['id']} snoozed for {result['days']} day(s)")
    else:
        print(f"never: {result['id']} suppressed")
    return 0


def _answer_event_mine(event: dict, labels: set, root: Path) -> bool:
    """Whether a journal event belongs to the project the answer CLI runs in."""
    label = str(event.get('project') or '').strip().lower()
    if label and label in labels:
        return True
    cwd = str(event.get('cwd') or '')
    if not cwd:
        return False
    try:
        Path(cwd).resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return True


if __name__ == '__main__':
    raise SystemExit(tool_loop_answer_main())
