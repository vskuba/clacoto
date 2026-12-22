"""
The step as a whole: the action, the waiting for rest, and the report about what
changed because of it.

Search: a step as action wait and report, do something and report what changed, phone step with a report
Documentation: adb_step

One check «what is on the screen now» consists of four calls in a row — tap,
wait, take the dump, read the map. Apart they add up into long one-liners, and a
forgotten waiting turns the next measurement into a measurement of the past
screen. Here these four are collected into one call.

The main thing the step answers itself to is **did the screen stir**. A miss near
a button is outwardly indistinguishable from a hit: the command returns successfully
in both cases. Until nobody compares the screens before and after, the misses
repeat blindly, and ten in a row stand for ten rounds.

The target is named by a label, not by a coordinate: a coordinate from the dump is correct exactly until
the next scroll, while a label is found anew on every step. A coordinate is taken
where there is no label at all (`adb_step_tap((540, 1200))`), — but then nobody will notice a miss
except the comparison.
"""
import argparse

from clacoto_tools.adb_.adb_ import adb_capture_save
from clacoto_tools.adb_.adb_input import adb_input_key, adb_input_scroll, adb_input_tap, adb_input_text
from clacoto_tools.adb_.adb_state import (adb_state_diff, adb_state_diff_text, adb_state_last,
                            adb_state_read, adb_state_save, adb_state_settle)
from clacoto_tools.adb_.adb_ui import adb_ui_find, adb_ui_nodes


def adb_step_tap(target, serial: str = '', exact: bool = False, shot: str = '') -> dict:
    """
    Tap the target and return the report about the step.

    Search: tap a target and report the step, tap with a change report, tap and describe the result

    Args:
        target: the label of the element (or its part) or a coordinate — a tuple
            `(x, y)` or a string `'540 1200'`.
        serial: the device; empty — the only connected one.
        exact: only a full match of the label.
        shot: the path for the screen shot after the step; empty — do not take a shot.

    Returns:
        The step dict (see `adb_step_look`).

    Raises:
        RuntimeError: the label is not on the screen — the error text carries the map of what
            is there. Guessing a coordinate from the shot is not needed: the target is either in the dump, or
            it is not on the screen at all.
    """
    nodes = adb_ui_nodes(serial=serial)
    before = adb_state_read(serial=serial, nodes=nodes)
    point, label = _target_point(target, nodes, exact, before)
    adb_input_tap(point[0], point[1], serial=serial)
    action = f'tap {label} → [{point[0]},{point[1]}]' if label else f'tap [{point[0]},{point[1]}]'
    return _step_after(action, before, serial, shot)


def adb_step_scroll(direction: str = 'down', serial: str = '', shot: str = '') -> dict:
    """
    Scroll the screen and return the report about the step.

    Search: scroll and report the step, scroll with a change report, scroll and describe the result

    A gesture with a side effect: a long drag scrolls not the list but the whole screen,
    and this is visible only by comparison. `moved` in the comparison means the end of the list —
    the labels are the same, the coordinates are different.

    Args:
        direction: `down`, `up`, `left` or `right` — where to look next.
        serial: the device; empty — the only connected one.
        shot: the path for the screen shot after the step; empty — do not take a shot.

    Returns:
        The step dict (see `adb_step_look`).
    """
    before = adb_state_read(serial=serial)
    adb_input_scroll(direction, serial=serial)
    return _step_after(f'scroll {direction}', before, serial, shot)


def adb_step_key(name: str, serial: str = '', shot: str = '') -> dict:
    """
    Press a system key and return the report about the step.

    Search: press a key and report the step, key press with a change report, press and describe the result

    Args:
        name: the key name — `BACK`, `HOME`, `ENTER`, `APP_SWITCH`.
        serial: the device; empty — the only connected one.
        shot: the path for the screen shot after the step; empty — do not take a shot.

    Returns:
        The step dict (see `adb_step_look`).
    """
    before = adb_state_read(serial=serial)
    adb_input_key(name, serial=serial)
    return _step_after(f'key {name.upper()}', before, serial, shot)


def adb_step_text(value: str, serial: str = '', shot: str = '') -> dict:
    """
    Type text into the field under the cursor and return the report about the step.

    Search: type text and report the step, input text with a change report, type and describe the result

    The field is chosen beforehand (`adb_step_tap`) — without a cursor the text goes nowhere, and
    the comparison will show it: the screen did not change.

    Args:
        value: the text; ASCII only (see `adb_input_text`).
        serial: the device; empty — the only connected one.
        shot: the path for the screen shot after the step; empty — do not take a shot.

    Returns:
        The step dict (see `adb_step_look`).
    """
    before = adb_state_read(serial=serial)
    adb_input_text(value, serial=serial)
    return _step_after(f'input «{value}»', before, serial, shot)


def adb_step_look(serial: str = '', shot: str = '') -> dict:
    """
    Just look: wait for rest and compare with the previous measurement.

    Search: just look wait for rest and compare, observe without acting, look at the screen change

    A step without an action — by it work is started and by it the same thing is checked,
    what ended what was done by hand or by another program.

    Args:
        serial: the device; empty — the only connected one.
        shot: the path for the screen shot; empty — do not take a shot.

    Returns:
        The dict `{'action', 'before', 'after', 'diff', 'shot', 'note'}`. `after` is the
        screen measurement (`adb_state_read`), it is also saved to disk for the next
        step; `diff` is the comparison (`adb_state_diff`); `note` is why the
        shot did not work, if it was asked for. All of this is more convenient to read through
        `adb_step_report`.
    """
    return _step_after('measurement', adb_state_last(serial=serial), serial, shot)


def adb_step_report(step: dict) -> str:
    """
    The report about the step in words: what was done, what changed, and what is on the screen now.

    Search: step report in words, what was done and what changed, render the step report

    Args:
        step: the step dict.

    Returns:
        The multiline text — the map of the screen comes last.
    """
    lines = [step['action']]
    if not step['after'].get('settled', True):
        lines.append('the screen did not freeze — taken on the fly, the map could be outdated')
    lines.append(adb_state_diff_text(step['diff']) or 'there is nothing to compare with — there was no previous measurement')
    if step['shot']:
        lines.append(f"shot: {step['shot']}")
    if step['note']:
        lines.append(step['note'])
    lines.append(step['after'].get('map') or 'the screen has neither labels nor targets')
    return '\n'.join(lines)


def _step_after(action: str, before: dict, serial: str, shot: str) -> dict:
    """The common tail of any step: wait for rest, remember the measurement, compare with the former."""
    after = adb_state_settle(serial=serial)
    adb_state_save(after, serial=serial)
    path, note = _shot_take(shot, serial) if shot else ('', '')
    return {
        'action': action,
        'before': before,
        'after': after,
        'diff': adb_state_diff(before, after),
        'shot': path,
        'note': note,
    }


def _target_point(target, nodes: list, exact: bool, state: dict) -> tuple:
    """The tap point and the target label: a coordinate — as named, a label — through the search in the dump."""
    point = _point_parse(target)
    if point:
        return point, ''
    node = adb_ui_find(str(target), nodes=nodes, exact=exact)
    if not node:
        raise RuntimeError(f'the label «{target}» is not on the screen — here is what there is:\n'
                           f'{state["map"] or "neither labels nor targets"}')
    return node['tap'], f'«{target}»'


def _point_parse(target) -> tuple:
    """`(540, 1200)` or `'540 1200'` into a pair of numbers; an empty tuple — this is a label, not a coordinate."""
    parts = target if isinstance(target, (tuple, list)) else str(target).replace(',', ' ').split()
    if len(parts) != 2:
        return ()
    try:
        return int(parts[0]), int(parts[1])
    except (TypeError, ValueError):
        return ()


def _shot_take(path: str, serial: str) -> tuple:
    """
    The screen shot for the report; a refusal does not drop the step.

    The action has already happened, and there is no point in losing the whole report
    because of a shot — the reason rides in `note` and is printed as a line. The refusal is usually one: in a lean
    environment `adb_capture` pulls `ai_vision`, and with it the whole stack of models.
    """
    try:
        return adb_capture_save(path, serial=serial), ''
    except (RuntimeError, ImportError, OSError) as err:
        return '', f'the shot was not taken: {err}'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='A step on the device: the action, the waiting for rest, the report about changes.',
        epilog="tap 'Menu' | tap 540 1200 | scroll down | key BACK | text hello | look")
    parser.add_argument('command', choices=['tap', 'scroll', 'key', 'text', 'look'])
    parser.add_argument('--serial', default='', help='the device; by default the only one')
    parser.add_argument('--shot', default='', help='where to save the screen shot after the step')
    parser.add_argument('--exact', action='store_true', help='only a full match of the label (tap)')
    parser.add_argument('args', nargs='*', help='the target, the direction, the key or the text')
    ns = parser.parse_args()

    try:
        value = ' '.join(ns.args)
        if ns.command == 'tap':
            done = adb_step_tap(value, serial=ns.serial, exact=ns.exact, shot=ns.shot)
        elif ns.command == 'scroll':
            done = adb_step_scroll(value or 'down', serial=ns.serial, shot=ns.shot)
        elif ns.command == 'key':
            done = adb_step_key(value, serial=ns.serial, shot=ns.shot)
        elif ns.command == 'text':
            done = adb_step_text(value, serial=ns.serial, shot=ns.shot)
        else:
            done = adb_step_look(serial=ns.serial, shot=ns.shot)
        print(adb_step_report(done))
    except (RuntimeError, TimeoutError, ValueError) as err:
        raise SystemExit(f'error: {err}')