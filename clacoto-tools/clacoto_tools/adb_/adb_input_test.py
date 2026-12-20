"""Tests for `adb_input`: gestures by screen fractions, text escaping, the wake ritual — offline.

The `adb shell input …` commands are not executed: `adb_run` records the arguments, `adb_screen_size`
hands out a fixed screen, `dumpsys` answers with pre-written text, and the time runs on a stand-in clock.
What is checked is what decides the outcome of a check: where the finger goes on a foreign screen,
what gets sent to the shell, and whether the screen counts as woken.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto_tools.adb_.adb_input as input_mod
from clacoto_tools.adb_.adb_input import (ADB_INPUT_EDGE, adb_input_key, adb_input_scroll, adb_input_stayon,
                            adb_input_tap, adb_input_tap_on, adb_input_text, adb_input_wake,
                            adb_input_wake_full)

REPO = Path(__file__).resolve().parents[2]

SCREEN = (1080, 2400)


# ————— taps and gestures —————

def test_adb_input_tap_sends_whole_pixels(monkeypatch):
    """Fractional coordinates from `adb_ui` are cut to pixels — `input tap` waits for whole ones."""
    calls = _fake_run(monkeypatch)
    adb_input_tap(540.7, 1200.9, serial='S1')
    assert calls == [(('shell', 'input', 'tap', '540', '1200'), 'S1')]


def test_adb_input_tap_on_presses_found_element(monkeypatch):
    """A tap on a label returns the element itself — by it you can see what was hit."""
    calls = _fake_run(monkeypatch)
    node = {'text': 'Next', 'tap': (540, 2200), 'bounds': (400, 2150, 680, 2250)}
    seen = _fake_ui_wait(monkeypatch, node)
    assert adb_input_tap_on('Next', serial='S9', exact=True) == node
    assert seen == [('Next', 'S9', True)]
    assert calls[-1] == (('shell', 'input', 'tap', '540', '2200'), 'S9')


@pytest.mark.parametrize('direction, args', [
    # swipe goes against the movement of the content: to look lower — the finger goes up
    ('down', ('540', '1800', '540', '600')),
    ('up', ('540', '600', '540', '1800')),
    ('right', ('810', '1200', '270', '1200')),
    ('left', ('270', '1200', '810', '1200')),
])
def test_adb_input_scroll_uses_screen_shares(direction, args, monkeypatch):
    """The scroll is computed from the actual screen size, not from hardcoded pixels."""
    calls = _fake_run(monkeypatch)
    _fake_size(monkeypatch)
    adb_input_scroll(direction, serial='S1')
    assert calls == [(('shell', 'input', 'swipe', *args, '400'), 'S1')]


def test_adb_input_scroll_unknown_direction_lists_four(monkeypatch):
    """There are exactly four directions — a typo is named, not silently spinning the screen."""
    _fake_run(monkeypatch)
    _fake_size(monkeypatch)
    with pytest.raises(ValueError, match='sideways'):
        adb_input_scroll('sideways')


@pytest.mark.parametrize('size, part, sign, expected', [
    (2400, 0.5, 1, (1800, 600)),    # down: start below the middle, end above
    (2400, 0.5, -1, (600, 1800)),   # up — mirrored
    (2400, 1.0, 1, (2160, 240)),    # whole screen — but with a margin from the edges
])
def test_adb_scroll_span_stays_inside_screen(size, part, sign, expected):
    """The gesture is entirely inside the screen with the `ADB_INPUT_EDGE` margin: the edge is taken by the system."""
    assert input_mod._scroll_span(size, part, sign) == expected
    low, high = int(size * ADB_INPUT_EDGE), int(size * (1 - ADB_INPUT_EDGE))
    assert all(low <= value <= high for value in expected)


def test_adb_key_code_accepts_short_names(monkeypatch):
    """`KEYCODE_` can be left out, the name can be typed with a space and in lowercase."""
    calls = _fake_run(monkeypatch)
    for name, code in [('back', 'KEYCODE_BACK'), ('KEYCODE_HOME', 'KEYCODE_HOME'),
                       ('app switch', 'KEYCODE_APP_SWITCH'), (' menu ', 'KEYCODE_MENU'),
                       ('158', '158')]:
        adb_input_key(name, serial='S1')
    assert [args[-1] for args, _ in calls] == \
        ['KEYCODE_BACK', 'KEYCODE_HOME', 'KEYCODE_APP_SWITCH', 'KEYCODE_MENU', '158']


def test_adb_input_wake_uses_wakeup_not_power(monkeypatch):
    """Waking — `WAKEUP`: `POWER` on a lit screen would switch it right back off."""
    calls = _fake_run(monkeypatch)
    adb_input_wake(serial='S1')
    assert calls == [(('shell', 'input', 'keyevent', 'KEYCODE_WAKEUP'), 'S1')]


def test_adb_input_stayon_returns_power_to_timer(monkeypatch):
    """`stayon` is turned on and off by the same call: an always-lit screen heats up."""
    calls = _fake_run(monkeypatch)
    adb_input_stayon(True)
    adb_input_stayon(False)
    assert [args[-1] for args, _ in calls] == ['true', 'false']


# ————— text input —————

@pytest.mark.parametrize('value, quoted', [
    ('hello', "'hello'"),
    ('a b', "'a b'"),                      # the space lives in single quotes
    ('$HOME/x', "'$HOME/x'"),              # `$` inside singles is not expanded
    ("it's", "'it'\\''s'"),                # a quote inside — a join via an escaped one
])
def test_adb_input_text_survives_device_shell(value, quoted, monkeypatch):
    """The arguments are glued into one `sh` line on the phone — the text arrives whole, without losses."""
    calls = _fake_run(monkeypatch)
    adb_input_text(value)
    assert calls == [(('shell', 'input', 'text', quoted), '')]


def test_adb_input_text_refuses_non_ascii_and_names_it(monkeypatch):
    """Cyrillic in `input text` — a refusal with the character list, not garbage on the screen."""
    calls = _fake_run(monkeypatch)
    with pytest.raises(RuntimeError, match='IME') as err:
        adb_input_text('пароль aбв')  # cyrillic-key: non-ASCII input rejection under test (adb_input isascii)
    assert 'абв' in str(err.value) and 'п' in str(err.value)  # cyrillic-key: non-ASCII input rejection under test (adb_input isascii)
    assert calls == []


def test_adb_input_text_dedupes_reported_symbols(monkeypatch):
    """The same symbol appears in the message once: the list is a set, not the text whole."""
    with pytest.raises(RuntimeError) as err:
        adb_input_text('ыыы')  # cyrillic-key: non-ASCII input rejection under test (adb_input isascii)
    assert str(err.value).partition('(')[2].partition(')')[0] == 'ы'  # cyrillic-key: non-ASCII input rejection under test (adb_input isascii)


# ————— screen focus —————

@pytest.mark.parametrize('focus, stuck', [
    ('', True),                                          # no focus — too early to touch
    ('Window{1 u0 com.android.systemui.NotificationShade}', True),
    ('Window{2 u0 com.miui.screenreader/.AOD}', True),
    ('Window{3 u0 com.example/.MainActivity}', False),
])
def test_adb_stuck_focus_recognizes_stealer_windows(focus, stuck):
    """The shade and AOD hold the focus even when the app is already on screen."""
    assert input_mod._stuck_focus(focus) is stuck


def test_adb_current_focus_reads_mcurrentfocus_only(monkeypatch):
    """`mCurrentFocus` is taken, not the neighbouring `mFocusedApp`: the latter lies about the app."""
    _fake_run(monkeypatch, answers={('shell', 'dumpsys', 'window'): """
      mCurrentFocus=Window{7f9e u0 com.android.systemui.NotificationShade}
      mFocusedApp=Window{1a2b u0 com.example/.MainActivity}"""})
    assert input_mod._current_focus('').endswith('NotificationShade}')


def test_adb_current_focus_without_line_is_empty(monkeypatch):
    """No line — an empty string, not `None`: `_stuck_focus` waits for a string."""
    _fake_run(monkeypatch, answers={('shell', 'dumpsys', 'window'): 'no windows'})
    assert input_mod._current_focus('') == ''


# ————— the full wake ritual —————

def test_adb_input_wake_full_on_awake_screen_presses_nothing(monkeypatch):
    """The screen is already lit — `POWER` is not pressed at all: with one press it would go right off."""
    calls = _wake_screen(monkeypatch, awake=True, focus='Window{1 u0 com.example/.Main}')
    assert adb_input_wake_full(serial='S1') == {'awake': True,
                                                'focus': 'Window{1 u0 com.example/.Main}',
                                                'shade': False}
    assert ('shell', 'input', 'keyevent', 'KEYCODE_POWER') not in [args for args, _ in calls]


def test_adb_input_wake_full_powers_until_awake(monkeypatch):
    """AOD (`Dozing`) does not rise from one signal: we press POWER until `mWakefulness` is Awake."""
    calls = _wake_screen(monkeypatch, awake_after=3, focus='Window{1 u0 com.example/.Main}')
    assert adb_input_wake_full(tries=5, serial='S1')['awake'] is True
    assert [args for args, _ in calls].count(('shell', 'input', 'keyevent', 'KEYCODE_POWER')) == 3


def test_adb_input_wake_full_gives_up_with_reason(monkeypatch):
    """The screen did not rise within `tries` presses — an error, not work on a black frame further on."""
    calls = _wake_screen(monkeypatch, awake_after=99)
    with pytest.raises(RuntimeError, match='not woken in 2'):
        adb_input_wake_full(tries=2)
    assert [args for args, _ in calls].count(('shell', 'input', 'keyevent', 'KEYCODE_POWER')) == 2


def test_adb_input_wake_full_order_of_actions(monkeypatch):
    """The order is fixed: wake → stayon → collapse the shade → dismiss keyguard → HOME."""
    calls = _wake_screen(monkeypatch, awake=True, focus='Window{1 u0 com.example/.Main}')
    adb_input_wake_full(serial='S1')
    kinds = [args for args, _ in calls if args[:2] != ('shell', 'dumpsys')]
    assert kinds == [('shell', 'svc', 'power', 'stayon', 'true'),
                     ('shell', 'cmd', 'statusbar', 'collapse'),
                     ('shell', 'wm', 'dismiss-keyguard'),
                     ('shell', 'input', 'keyevent', 'KEYCODE_HOME')]


def test_adb_input_wake_full_flags_skip_their_commands(monkeypatch):
    """`no-unlock`/`no-home`/`no-stayon` remove exactly their commands, the rest stays."""
    calls = _wake_screen(monkeypatch, awake=True, focus='Window{1 u0 com.example/.Main}')
    adb_input_wake_full(unlock=False, home=False, stayon=False)
    kinds = [args for args, _ in calls if args[:2] != ('shell', 'dumpsys')]
    assert kinds == [('shell', 'cmd', 'statusbar', 'collapse')]


def test_adb_input_wake_full_clears_stolen_focus_with_gesture(monkeypatch):
    """The shade held the focus after collapse — we repeat with an upward gesture, the way a human does it."""
    calls = _wake_screen(monkeypatch, awake=True, focus='NotificationShade',
                         then='com.example/.Main')
    report = adb_input_wake_full(serial='S1')
    assert report['shade'] is False, 'the shade is open — it is too early to read the screen'
    assert report['focus'] == 'com.example/.Main'
    assert ('shell', 'input', 'swipe', '540', '1920', '540', '720', '400') in \
        [args for args, _ in calls], 'AOD is dismissed by a swipe up along the bottom third'


def test_adb_input_wake_full_reports_focus_that_stayed_stuck(monkeypatch):
    """The repeat did not help — `shade=True`: the check reads the cause, not presses blindly."""
    shade = 'Window{9 u0 com.android.systemui.NotificationShade}'
    _wake_screen(monkeypatch, awake=True, focus=shade)
    assert adb_input_wake_full()['shade'] is True


# ————— CLI —————

def test_adb_input_cli_without_key_exits_with_arg_error():
    """`key` without a name — code 1 and «error in the arguments», without a stack and without an adb call."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.adb_.adb_input', 'key'], cwd=str(REPO),
                          env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)}, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 1 and 'error in the arguments' in proc.stderr


def test_adb_input_cli_refuses_non_ascii_text():
    """The refusal to type non-ASCII reaches the operator, adb is not called."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.adb_.adb_input', 'text', 'привет'],  # cyrillic-key: non-ASCII input rejection under test (adb_input isascii)
                          cwd=str(REPO), env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 1 and 'error:' in proc.stderr and 'cannot be typed' in proc.stderr


# ————— stand-ins —————


class _Clock:
    """The test clock: `sleep` moves the hand, `monotonic` shows it."""

    def __init__(self, start: float = 1_000.0):
        self.now = start

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _fake_run(monkeypatch, answers: dict | None = None) -> list:
    """The journal of adb calls; the answers are by the command start, the rest is empty output."""
    calls: list = []
    table = answers or {}

    def run(*args, serial: str = '', **kwargs):
        calls.append((args, serial))
        for prefix, value in table.items():
            if args[:len(prefix)] == prefix:
                return value() if callable(value) else value
        return ''

    monkeypatch.setattr(input_mod, 'adb_run', run)
    return calls


def _fake_size(monkeypatch, size=SCREEN):
    monkeypatch.setattr(input_mod, 'adb_screen_size', lambda serial='', **kwargs: size)


def _fake_ui_wait(monkeypatch, node: dict) -> list:
    seen: list = []

    def wait(query, serial='', timeout=0.0, exact=False):
        seen.append((query, serial, exact))
        return node

    monkeypatch.setattr(input_mod, 'adb_ui_wait', wait)
    return seen


def _wake_screen(monkeypatch, awake: bool = False, awake_after: int = 0,
                 focus: str = '', then: str = '') -> list:
    """The screen is either already lit, or rises after N POWER presses; the focus is by the call list."""
    monkeypatch.setattr(input_mod, 'time', _Clock())
    _fake_size(monkeypatch)
    reads = []

    def power_state():
        # every call to `dumpsys power` is one loop round; after N rounds the screen rises
        if awake or len(reads) > awake_after:
            return '  mWakefulness=Awake'
        return '  mWakefulness=Dozing'

    def answers():
        reads.append(1)
        return power_state()

    calls = _fake_run(monkeypatch, answers={('shell', 'dumpsys', 'power'): answers})
    focuses = [focus, then] if then else [focus]
    picked = []

    def settled(serial=''):
        value = focuses[min(len(picked), len(focuses) - 1)]
        picked.append(1)
        return value

    monkeypatch.setattr(input_mod, '_settled_focus', settled)
    return calls