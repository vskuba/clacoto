"""
Hands: taps, gestures, text input and hardware keys.

Search: hands on the phone, taps gestures text and keys, input events on the android device
Documentation: adb_control

The coordinates come here from `adb_ui` — guessing them from the screen shot is not allowed,
a miss into the neighbouring button is outwardly indistinguishable from a hit. Hence the main entrance
of the package: `adb_input_tap_on('label')` — find, wait and tap.

Screen fractions instead of pixels everywhere the gesture is not tied to an element: phones
have different screens, and a hardcoded coordinate means a gesture to the wrong place on the first other
device.
"""
import argparse
import time

from clacoto_tools.adb_.adb_ import adb_run, adb_screen_size
from clacoto_tools.adb_.adb_ui import ADB_UI_WAIT_TIMEOUT, adb_ui_wait

# Gesture durations, milliseconds. The tap is short; the drag must be
# longer than the recognition threshold, otherwise the system takes it for a throw and the screen
# flies several pages instead of one.
ADB_INPUT_SWIPE_MS = 400

# What fraction of the screen one scroll takes and how much to back off from the edges: a gesture
# started at the very edge is caught by the system gestures «back» and «curtain».
ADB_INPUT_SCROLL_PART = 0.5
ADB_INPUT_EDGE = 0.1


def adb_input_tap(x: int, y: int, serial: str = '') -> None:
    """
    Tap at a point of the screen.

    Search: tap a point on the screen, touch a screen coordinate, tap at x y

    Args:
        x: the horizontal coordinate, pixels.
        y: the vertical coordinate, pixels.
        serial: the device; empty — the only connected one.
    """
    adb_run('shell', 'input', 'tap', str(int(x)), str(int(y)), serial=serial)


def adb_input_tap_on(query: str, serial: str = '', exact: bool = False,
                     timeout: float = ADB_UI_WAIT_TIMEOUT) -> dict:
    """
    Tap an element by its label — waiting for it to appear.

    Search: tap an element by its label, wait for the element then tap, tap by text

    Args:
        query: the element label or its part.
        serial: the device; empty — the only connected one.
        exact: full match of the label only.
        timeout: seconds to wait for the element.

    Returns:
        The dict of the tapped element (see `adb_ui_nodes`) — it shows what
        was actually hit.

    Raises:
        TimeoutError: the element did not appear within `timeout`.
    """
    node = adb_ui_wait(query, serial=serial, timeout=timeout, exact=exact)
    adb_input_tap(node['tap'][0], node['tap'][1], serial=serial)
    return node


def adb_input_swipe(x1: int, y1: int, x2: int, y2: int, ms: int = ADB_INPUT_SWIPE_MS,
                    serial: str = '') -> None:
    """
    Drag a finger from point to point.

    Search: drag a finger from point to point, swipe between coordinates, gesture drag on the screen

    Args:
        x1: the start horizontally.
        y1: the start vertically.
        x2: the end horizontally.
        y2: the end vertically.
        ms: the gesture duration; hundreds of milliseconds — a scroll, more than a second —
            a drag (a long press and a move).
        serial: the device; empty — the only connected one.
    """
    adb_run('shell', 'input', 'swipe', str(int(x1)), str(int(y1)),
            str(int(x2)), str(int(y2)), str(int(ms)), serial=serial)


def adb_input_scroll(direction: str = 'down', serial: str = '',
                     part: float = ADB_INPUT_SCROLL_PART, ms: int = ADB_INPUT_SWIPE_MS) -> None:
    """
    Scroll the screen by a fraction of its height (or width).

    Search: scroll the screen by a fraction, scroll down or up by height, swipe to scroll

    Args:
        direction: where the content goes in the reader's eyes — `down` (look lower),
            `up`, `left`, `right`.
        serial: the device; empty — the only connected one.
        part: the fraction of the screen per one gesture, 0..1.
        ms: the gesture duration.

    Raises:
        ValueError: the direction is not one of the four.
    """
    width, height = adb_screen_size(serial=serial)
    if direction in ('down', 'up'):
        sign = 1 if direction == 'down' else -1
        start, end = _scroll_span(height, part, sign)
        adb_input_swipe(width // 2, start, width // 2, end, ms=ms, serial=serial)
    elif direction in ('left', 'right'):
        sign = 1 if direction == 'right' else -1
        start, end = _scroll_span(width, part, sign)
        adb_input_swipe(start, height // 2, end, height // 2, ms=ms, serial=serial)
    else:
        raise ValueError(f'direction «{direction}»: down, up, left or right is expected')


def adb_input_text(value: str, serial: str = '') -> None:
    """
    Type text into the field that is now in focus.

    Search: type text into the focused field, input text on the phone, enter text into the field

    The field must be selected beforehand (`adb_input_tap_on`) — the command types there,
    where the cursor stands, and silently loses the text if the cursor is nowhere.

    Args:
        value: the text; ASCII only — see `Raises`.
        serial: the device; empty — the only connected one.

    Raises:
        RuntimeError: the text has characters outside ASCII. `input text` sends the keys of
            the current layout, and there is no Cyrillic or emoji in it: the device
            will receive either gaps or garbage. Non-ASCII input is done by a separate
            receiver keyboard (an IME like ADBKeyBoard) — silently typing
            the spoiled is worse than refusing.
    """
    if not value.isascii():
        bad = ''.join(sorted({ch for ch in value if not ch.isascii()}))[:20]
        raise RuntimeError(f'input text: non-ASCII characters ({bad}) cannot be typed — '
                           f'an IME keyboard is needed on the device')
    adb_run('shell', 'input', 'text', _text_quote(value), serial=serial)


def adb_input_key(name: str, serial: str = '') -> None:
    """
    Press a hardware or system key.

    Search: press a hardware or system key, send a keycode, press back or home

    Args:
        name: the key name — `BACK`, `HOME`, `ENTER`, `TAB`, `DEL`, `APP_SWITCH`,
            `WAKEUP`; the `KEYCODE_` prefix may be omitted. A numeric code is also accepted.
        serial: the device; empty — the only connected one.
    """
    adb_run('shell', 'input', 'keyevent', _key_code(name), serial=serial)


def adb_input_wake(serial: str = '') -> None:
    """
    Wake the screen if it is off.

    Search: turn on the screen; wake the device.

    It does not unlock: the pin and the pattern are not typed from here. A repeated
    call is harmless — `WAKEUP` on an already on screen does nothing (unlike
    `POWER`, which turns it off).

    Args:
        serial: the device; empty — the only connected one.
    """
    adb_input_key('WAKEUP', serial=serial)


def adb_input_stayon(on: bool = True, serial: str = '') -> None:
    """
    Do not turn the screen off while the device is charging (`svc power stayon`).

    Search: keep the screen on while charging, svc power stayon, do not let the screen sleep

    For series and measurements: without this the screen goes to sleep between actions, and
    half the series takes the lock screen. When done — `on=False`: a phone with
    a forever burning screen drains and heats up by itself, and with it
    the trust in the measurements.

    Args:
        on: True — do not turn off on charge, False — the regular timer (put back).
        serial: the device; empty — the only connected one.
    """
    adb_run('shell', 'svc', 'power', 'stayon', 'true' if on else 'false',
            serial=serial)


def adb_input_wake_full(unlock: bool = True, home: bool = True,
                        stayon: bool = True, tries: int = 5,
                        serial: str = '') -> dict:
    """
    The full wake ritual: screen → lock → curtain → home screen, with
    a focus check. `adb_input_wake` wakes only the screen; this one brings it to
    the «can tap and take» state on HyperOS/MIUI, where the ritual by hand
    repeats three times per session.

    Search: unlock the phone and go home, lift the keyguard and reach the launcher, the full unlock and home ritual

    Three HyperOS whims for which one command does not work. The first —
    the AOD (`Dozing`) does not react to a single signal: we press `POWER` in a loop,
    until `mWakefulness` becomes `Awake` (on an already woken screen we do not press `POWER`
    — it turns it off). The second — the `AOD`/`NotificationShade` window holds
    `mCurrentFocus` even when `mFocusedApp` is already the launcher, and then the taps go
    to the system, not to the application: `cmd statusbar collapse` helps not
    always, `HOME` with the AOD does not release it at all — hence the repeat with a pause and a swipe
    up (the gesture with which a live human drops the AOD to the launcher). The third —
    sleep between actions: `svc power stayon true` for the duration of the work (put it back
    yourself, see `adb_input_stayon`).

    Args:
        unlock: release the lock (`wm dismiss-keyguard`); the pin is not released by anything.
        home: go to the home screen after waking.
        stayon: turn on «do not turn off on charge» (back — `adb_input_stayon(False)`).
        tries: how many times to press `POWER`, waiting for `Awake`.
        serial: the device; empty — the only connected one.

    Returns:
        {'awake': bool, 'focus': str, 'shade': bool} — `focus` is the
        `mCurrentFocus` string, `shade=True` — the curtain stole the focus even after
        the repeat (then it is too early to touch the screen, read the reason).

    Raises:
        RuntimeError: the screen was not woken in `tries` POWER presses.
    """
    awake = False
    for _ in range(max(1, tries)):
        if 'mWakefulness=Awake' in adb_run('shell', 'dumpsys', 'power',
                                           serial=serial, timeout=15):
            awake = True
            break
        adb_input_key('POWER', serial=serial)  # on Dozing/Waking exactly POWER
        time.sleep(1.0)
    if not awake:
        raise RuntimeError(f'the screen was not woken in {tries} POWER presses — '
                           f'the device sleeps deeper or adb is not there')
    if stayon:
        adb_input_stayon(True, serial=serial)
    adb_run('shell', 'cmd', 'statusbar', 'collapse', serial=serial, timeout=15)
    if unlock:
        adb_run('shell', 'wm', 'dismiss-keyguard', serial=serial, timeout=15)
        # dismiss-keyguard is asynchronous: the keyguard falls for ~1.5 s; the taps
        # inside the animation are eaten by it and do not reach the application.
        time.sleep(1.2)
    if home:
        adb_input_key('HOME', serial=serial)
    focus = _settled_focus(serial)
    for _ in range(2):
        if not _stuck_focus(focus):
            break
        # The first collapse may have landed on an animation and not lifted the focus from
        # the curtain. On AOD devices the focus stays on the `AOD`/
        # `NotificationShade` window and HOME with the AOD does not cope — then the swipe
        # up, what a human does: takes the AOD from the keyguard to the launcher.
        # The gestures go strictly after the focus settles, otherwise the previous animation
        # will eat this one too.
        adb_run('shell', 'cmd', 'statusbar', 'collapse', serial=serial, timeout=15)
        if home:
            adb_input_swipe(*_wake_swipe(serial), serial=serial)
            adb_input_key('HOME', serial=serial)
        time.sleep(0.5)
        focus = _settled_focus(serial)
    return {'awake': True, 'focus': focus, 'shade': 'NotificationShade' in focus}


def _wake_swipe(serial: str) -> tuple:
    """The lower third of the screen, up: the «wake and home» gesture for the AOD window."""
    w, h = adb_screen_size(serial)
    return (w // 2, int(h * 0.8), w // 2, int(h * 0.3))


def _stuck_focus(focus: str) -> bool:
    """The focus is on the curtain/AOD or not yet released: the screen burns, it is too early to touch."""
    return not focus or 'NotificationShade' in focus or 'AOD' in focus


def _settled_focus(serial: str, wait: float = 2.5) -> str:
    """Reads `mCurrentFocus`, waiting up to `wait` s while it settles on a no-window."""
    focus = _current_focus(serial)
    deadline = time.monotonic() + wait
    while _stuck_focus(focus) and time.monotonic() < deadline:
        time.sleep(0.5)
        focus = _current_focus(serial)
    return focus


def _current_focus(serial: str) -> str:
    """The mCurrentFocus string from the window service; empty — there is no focus at all."""
    for line in adb_run('shell', 'dumpsys', 'window', serial=serial,
                        timeout=15).splitlines():
        if 'mCurrentFocus' in line:
            return line.split(':', 1)[-1].strip()
    return ''


def _scroll_span(size: int, part: float, sign: int) -> tuple[int, int]:
    """
    The start and the end of the gesture along one side of the screen, backed off from the edges.

    The back-off is not cosmetic: a gesture started flush against the edge is taken by the system —
    from below «back» and «home», from above the curtain — and it does not reach the application at all.
    Therefore the big fraction is trimmed by the edges, not goes past them.
    """
    middle, step = size / 2, size * part / 2
    low, high = size * ADB_INPUT_EDGE, size * (1 - ADB_INPUT_EDGE)
    return (int(min(max(middle + step * sign, low), high)),
            int(min(max(middle - step * sign, low), high)))


def _key_code(name: str) -> str:
    """The key name in the form `input keyevent` expects it."""
    code = name.strip().upper().replace(' ', '_')
    if code.isdigit() or code.startswith('KEYCODE_'):
        return code
    return f'KEYCODE_{code}'


def _text_quote(value: str) -> str:
    """
    The text in the form that will survive the device shell.

    adb glues the arguments into one line and hands them to `sh` **on the phone**, so
    the spaces, quotes and `$` are parsed there anew — like in any command line.
    Single quotes settle the question entirely; the single quote itself inside
    closes the string, so it has to be glued through an escaped one.
    """
    return "'" + value.replace("'", "'\\''") + "'"


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Taps, gestures and input on the device.',
        epilog="tap-on 'label' | tap 540 1200 | scroll down | text hello | key BACK | "
               "wake-full [no-unlock no-home no-stayon] | stayon on|off")
    parser.add_argument('command', choices=['tap', 'tap-on', 'swipe', 'scroll', 'text',
                                            'key', 'wake', 'wake-full', 'stayon'])
    parser.add_argument('--serial', default='', help='the device; by default the only one')
    parser.add_argument('--ms', type=int, default=ADB_INPUT_SWIPE_MS, help='the gesture duration')
    parser.add_argument('args', nargs='*', help='the command arguments')
    ns = parser.parse_args()

    try:
        if ns.command == 'tap':
            adb_input_tap(int(ns.args[0]), int(ns.args[1]), serial=ns.serial)
        elif ns.command == 'tap-on':
            print(adb_input_tap_on(' '.join(ns.args), serial=ns.serial)['tap'])
        elif ns.command == 'swipe':
            adb_input_swipe(*[int(value) for value in ns.args[:4]], ms=ns.ms, serial=ns.serial)
        elif ns.command == 'scroll':
            adb_input_scroll(ns.args[0] if ns.args else 'down', serial=ns.serial, ms=ns.ms)
        elif ns.command == 'text':
            adb_input_text(' '.join(ns.args), serial=ns.serial)
        elif ns.command == 'key':
            adb_input_key(ns.args[0], serial=ns.serial)
        elif ns.command == 'wake-full':
            print(adb_input_wake_full(
                unlock='no-unlock' not in ns.args, home='no-home' not in ns.args,
                stayon='no-stayon' not in ns.args, serial=ns.serial))
        elif ns.command == 'stayon':
            adb_input_stayon(ns.args[0] not in ('off', 'false', '0'), serial=ns.serial)
        else:
            adb_input_wake(serial=ns.serial)
    except (IndexError, ValueError) as err:
        raise SystemExit(f'error in the arguments: {err}')
    except (RuntimeError, TimeoutError) as err:
        raise SystemExit(f'error: {err}')
