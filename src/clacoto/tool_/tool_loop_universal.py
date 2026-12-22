"""Maintainer mode for universal tools: the checkout setting, its validation and the mode state.

Search: universal tools maintainer mode, universal checkout validation, universal tools marker.
Documentation: tool_loop

A public user has no maintainer mode: `loop.universal_checkout` is empty (the default), the create
classifiers collapse the scope to PROJECT and no universal candidate is offered anywhere. A
maintainer sets `loop.universal_checkout` to a writable checkout of the universal-tools repo; the
creation hook may then also ask about matured UNIVERSAL candidates. The path is checked to be a git
checkout that declares the universal-tools marker (`universal_tools.json` with a truthy `marker`
key); an invalid path warns and the mode stays project-only. An ABSENT path (a deleted card
worktree — the live case of 2026-12-21) is not an error: the mode reads as off, one warning line
names it per process, and no universal candidate is offered. The check names no repository and
no user: it accepts the base repo's universal packages today and the clacoto-tools checkout after
the split.
"""
import json
import sys
from pathlib import Path

from clacoto_tools.config_.config_setting import config_setting_get

# The declared marker a universal-tools checkout carries at its root; any truthy `marker` key is a
# declaration that the repository holds universal tools. Repo-name-agnostic on purpose.
UNIVERSAL_TOOLS_MARKER = 'universal_tools.json'
# The setting that turns maintainer mode on: a writable checkout of the universal-tools repo.
UNIVERSAL_CHECKOUT_SETTING = 'loop.universal_checkout'


def tool_loop_universal_checkout_error(path) -> str:
    """Why a universal-checkout path is refused, or '' when it is a valid checkout.

    Search: validate universal checkout path, universal tools checkout error, marker check.
    """
    text = str(path or '').strip()
    if not text:
        return ''
    target = Path(text).expanduser()
    if not target.is_dir():
        return 'not a directory'
    if not (target / '.git').exists():
        return 'not a git checkout (no .git)'
    marker = target / UNIVERSAL_TOOLS_MARKER
    if not marker.is_file():
        return f'no {UNIVERSAL_TOOLS_MARKER} marker at the repo root'
    try:
        data = json.loads(marker.read_text(encoding='utf-8'))
    except ValueError:
        return f'{UNIVERSAL_TOOLS_MARKER} is not valid JSON'
    except OSError:
        return f'{UNIVERSAL_TOOLS_MARKER} cannot be read'
    if not isinstance(data, dict) or not data.get('marker'):
        return f'{UNIVERSAL_TOOLS_MARKER} has no truthy marker key'
    return ''


# The absent-checkout warning is printed once per process per path: the hook reads the mode on
# every Stop, and a wallpaper warning for a deleted card worktree is noise, not information.
_WARNED_ABSENT: set = set()


def tool_loop_universal_mode() -> dict:
    """The maintainer-mode state: the checkout setting, its validity and the warning.

    A path that is ABSENT (a deleted card worktree — the live case of 2026-12-21) is not an
    error: the mode reads as OFF — enabled False, no universal candidates offered — and ONE
    warning line goes to stderr per process, so the stale setting is visible without becoming
    wallpaper. A path that exists but fails validation keeps the warning in the state for the
    nudge and report to surface, staying project-only. No filesystem fact, and no broken
    setting store, may raise through this reader: any stumble is mode off.

    Search: read universal tools mode, is maintainer mode on, universal checkout state,
    missing universal checkout treated off.
    """
    try:
        value = config_setting_get(UNIVERSAL_CHECKOUT_SETTING)
        checkout = str(value).strip() if value is not None else ''
    except Exception:  # noqa: BLE001 — a broken settings store reads as no maintainer mode
        return {'enabled': False, 'checkout': '', 'valid': False, 'warning': ''}
    if not checkout:
        return {'enabled': False, 'checkout': '', 'valid': False, 'warning': ''}
    try:
        absent = not Path(checkout).expanduser().exists()
    except OSError:
        absent = True                         # an unreadable probe location: as good as absent
    if absent:
        warning = (f'loop.universal_checkout={checkout!r} does not exist; treating maintainer '
                   'mode as off')
        if checkout not in _WARNED_ABSENT:
            _WARNED_ABSENT.add(checkout)
            print(f'clacoto loop: {warning}', file=sys.stderr)
        return {'enabled': False, 'checkout': checkout, 'valid': False, 'warning': warning}
    try:
        error = tool_loop_universal_checkout_error(checkout)
    except OSError as bad:                    # a hostile filesystem is a refusal, not a crash
        error = f'cannot be inspected ({type(bad).__name__})'
    warning = '' if not error else (
        f'loop.universal_checkout={checkout!r} is not a universal-tools checkout ({error}); '
        'staying project-only')
    return {'enabled': True, 'checkout': checkout, 'valid': not error, 'warning': warning}


def tool_loop_universal_active() -> bool:
    """Whether universal candidates are offered: maintainer mode with a valid checkout.

    Search: is universal mode active, should classifiers offer universal candidates.
    """
    mode = tool_loop_universal_mode()
    return bool(mode['enabled'] and mode['valid'])