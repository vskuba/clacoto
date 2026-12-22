"""
The screen measurement: what is visible now, is this a measurement of rest, and what
changed since the last time.

Search: screen measurement and rest detection, what is visible and what changed, measure the phone screen state
Documentation: adb_step

An action on the phone returns instantly, while the screen is drawn for seconds — hence
the rule «first measure, then the next step». Three things were missing for it.

**Rest.** `adb_ui_dump` gives the tree at any moment, including in the middle of
an animation: a measurement taken right after a tap shows the leaving screen.
`adb_state_settle` waits until two measurements in a row match.

**Comparison.** A miss near a button is outwardly indistinguishable from a hit — until
the screens before and after are compared. `adb_state_diff` answers directly: did not
stir, the application changed, labels appeared and disappeared, the content moved.

**Memory between processes.** Every shell command is its own process, and everything
it took dies with it; the intermediate file on the device is overwritten by the
next dump. The last measurement lies on its side (`adb_state_save`/`adb_state_last`),
and the next call has something to compare with.
"""
import argparse
import hashlib
import json
import os
import re
import tempfile
import time

from clacoto_tools.adb_.adb_app import adb_app_current
from clacoto_tools.adb_.adb_ui import adb_ui_nodes, adb_ui_text

# Waiting for rest: the ceiling and the pause between measurements. The measurement itself takes
# about a second, there is no way to poll more often; the ceiling is for a transition animation, not for
# a live load.
ADB_STATE_SETTLE_TIMEOUT = 8.0
ADB_STATE_SETTLE_STEP = 0.4


def adb_state_read(serial: str = '', nodes: list = None) -> dict:
    """
    Take the state of the screen: the application, the map of targets, and the fingerprint.

    Search: take the state of the screen, app targets and fingerprint, read the current screen state

    Args:
        serial: the device; empty — the only connected one.
        nodes: a ready list from `adb_ui_nodes`; empty — take your own. Worth passing
            when the dump is already taken: a second one costs another second.

    Returns:
        The dict `{'time', 'package', 'activity', 'map', 'labels', 'fingerprint',
        'settled'}`. `map` is the human-readable map (`adb_ui_text`), `labels` are
        the same strings without coordinates, for comparison; `fingerprint` is a short hash
        of all of the above: equal fingerprints mean the screen did not stir.

    Raises:
        RuntimeError: the dump was not taken — the screen is animating or the window is protected.
    """
    found = nodes if nodes is not None else adb_ui_nodes(serial=serial)
    screen = adb_ui_text(nodes=found)
    app = adb_app_current(serial=serial)
    state = {
        'time': time.time(),
        'package': app.get('package', ''),
        'activity': app.get('activity', ''),
        'map': screen,
        'labels': [_line_label(line) for line in screen.splitlines()[1:]],
        'settled': True,
    }
    state['fingerprint'] = _fingerprint(state)
    return state


def adb_state_settle(serial: str = '', timeout: float = ADB_STATE_SETTLE_TIMEOUT,
                     step: float = ADB_STATE_SETTLE_STEP) -> dict:
    """
    Wait until the screen freezes and return its state.

    Search: wait until the screen freezes, wait for the screen to settle, block until rest

    A measurement is considered rest when two in a row give the same fingerprint. The screen never
    froze (the spinner spins, the video plays) — the last one is returned with the mark
    `settled: False`: this is not an error, but an honest answer «taken on the fly».

    Args:
        serial: the device; empty — the only connected one.
        timeout: seconds for waiting for rest.
        step: the pause between measurements.

    Returns:
        The state dict (see `adb_state_read`).

    Raises:
        RuntimeError: no measurement succeeded — the dump is not there at all.
    """
    deadline = time.monotonic() + timeout
    previous, failure = {}, None
    while True:
        try:
            state = adb_state_read(serial=serial)
            if previous and previous['fingerprint'] == state['fingerprint']:
                return state
            previous, failure = state, None
        except RuntimeError as err:
            failure = err  # the dump fell on an animation — this is exactly «not frozen yet»
        if time.monotonic() >= deadline:
            break
        time.sleep(step)
    if failure is not None:
        raise RuntimeError(f'the screen did not give itself to measurement for {timeout:g} s: {failure}')
    previous['settled'] = False
    return previous


def adb_state_diff(before: dict, after: dict) -> dict:
    """
    Compare two measurements: what became of the screen between them.

    Search: compare two screen measurements, what changed between states, diff of screen states

    Args:
        before: the measurement before the action; empty — there is nothing to compare with.
        after: the measurement after the action.

    Returns:
        The dict `{'same', 'app_changed', 'appeared', 'gone', 'moved', 'from', 'to'}`.
        `same` — the fingerprint is the same, the screen did not stir (usually this is about a miss
        near the target). `moved` — the labels are the same, but the coordinates are different: the scroll
        worked, but showed nothing new — this is how the end of a list looks.
    """
    was = list((before or {}).get('labels') or [])
    now = list((after or {}).get('labels') or [])
    same = bool(before) and before.get('fingerprint') == after.get('fingerprint')
    appeared, gone = _labels_extra(now, was), _labels_extra(was, now)
    return {
        'same': same,
        'app_changed': bool(before) and _app_of(before) != _app_of(after),
        'appeared': appeared,
        'gone': gone,
        'moved': bool(before) and not same and not appeared and not gone,
        'from': _app_of(before),
        'to': _app_of(after),
    }


def adb_state_diff_text(diff: dict) -> str:
    """
    The comparison in words — the lines for a report about the step.

    Search: screen comparison in words, report lines about the step, render the state diff

    Args:
        diff: the dict from `adb_state_diff`.

    Returns:
        The multiline text; empty — there was nothing to compare with.
    """
    if diff.get('same'):
        return ('the screen did not change — a miss near the target, the element does not take taps '
                'or the screen has not redrawn yet')
    lines = []
    if diff.get('app_changed'):
        lines.append(f"application: {diff.get('from') or '—'} → {diff.get('to') or '—'}")
    if diff.get('appeared'):
        lines.append('appeared: ' + ' · '.join(diff['appeared'][:12]))
    if diff.get('gone'):
        lines.append('gone: ' + ' · '.join(diff['gone'][:12]))
    if diff.get('moved'):
        lines.append('the labels are the same, the coordinates are different — the content moved, nothing new')
    return '\n'.join(lines)


def adb_state_save(state: dict, serial: str = '') -> str:
    """
    Remember the measurement on disk — so the next process has something to compare with.

    Search: remember a measurement on disk, save the screen state for the next process, persist the state

    Args:
        state: the state dict.
        serial: the device; every one has its own file.

    Returns:
        The path of the file.
    """
    path = _state_path(serial)
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(state, fh, ensure_ascii=False)
    return path


def adb_state_last(serial: str = '') -> dict:
    """
    Read the last remembered measurement.

    Search: read the last remembered measurement, load the previous screen state, last saved state

    Args:
        serial: the device; empty — the only connected one.

    Returns:
        The state dict; empty — there were no measurements yet or the file is spoiled.
    """
    try:
        with open(_state_path(serial), encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _line_label(line: str) -> str:
    """The map line without coordinates: `[ 540, 413] Profile   tap` → `Profile tap`."""
    return ' '.join(line.partition(']')[2].split())


def _fingerprint(state: dict) -> str:
    """
    The short hash of the screen — by it you see that nothing changed.

    The map and the application both go into the fingerprint: the map is the same for two empty
    screens of different programs, and the difference between them is substantial.
    """
    raw = '{}|{}|{}'.format(state['package'], state['activity'], state['map'])
    return hashlib.sha1(raw.encode('utf-8')).hexdigest()[:12]


def _labels_extra(one: list, other: list) -> list:
    """The labels from `one` that are not in `other`; repeats are counted as pieces, not as sets."""
    rest, extra = list(other), []
    for label in one:
        if label in rest:
            rest.remove(label)
        elif label:
            extra.append(label)
    return extra


def _app_of(state: dict) -> str:
    """`package/activity` in one line; empty — there was no focus (the screen is off)."""
    package, activity = (state or {}).get('package', ''), (state or {}).get('activity', '')
    return f'{package}/{activity}'.strip('/')


def _state_path(serial: str) -> str:
    """The measurement file for the device; the serial is cleaned — it goes into the file name."""
    name = re.sub(r'[^A-Za-z0-9_.-]', '_', serial) or 'default'
    return os.path.join(tempfile.gettempdir(), f'adb_state_{name}.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='The screen measurement: the map, the rest, and what changed since the last measurement.',
        epilog='read — take and remember; settle — first wait for rest')
    parser.add_argument('command', choices=['read', 'settle', 'last'])
    parser.add_argument('--serial', default='', help='the device; by default the only one')
    parser.add_argument('--timeout', type=float, default=ADB_STATE_SETTLE_TIMEOUT,
                        help='the seconds of waiting for rest (settle)')
    ns = parser.parse_args()

    try:
        if ns.command == 'last':
            print(adb_state_last(serial=ns.serial).get('map') or 'there were no measurements yet')
            raise SystemExit(0)
        previous = adb_state_last(serial=ns.serial)
        current = (adb_state_settle(serial=ns.serial, timeout=ns.timeout)
                   if ns.command == 'settle' else adb_state_read(serial=ns.serial))
        adb_state_save(current, serial=ns.serial)
        if not current['settled']:
            print(f'the screen did not freeze for {ns.timeout:g} s — taken on the fly')
        print(adb_state_diff_text(adb_state_diff(previous, current)) or 'there is nothing to compare with')
        print(current['map'] or 'the screen has neither labels nor targets')
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')