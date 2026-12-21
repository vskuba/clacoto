"""Maintainer mode for universal tools: the checkout setting, its validation and the mode state.

Search: universal tools maintainer mode, universal checkout validation, universal tools marker.

A public user has no maintainer mode: `loop.universal_checkout` is empty (the default), the create
classifiers collapse the scope to PROJECT and no universal candidate is offered anywhere. A
maintainer sets `loop.universal_checkout` to a writable checkout of the universal-tools repo; the
creation hook may then also ask about matured UNIVERSAL candidates. The path is checked to be a git
checkout that declares the universal-tools marker (`universal_tools.json` with a truthy `marker`
key); an invalid path warns once and the mode stays project-only. The check names no repository and
no user: it accepts the base repo's universal packages today and the clacoto-tools checkout after
the split.
"""
import json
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
    if not isinstance(data, dict) or not data.get('marker'):
        return f'{UNIVERSAL_TOOLS_MARKER} has no truthy marker key'
    return ''


def tool_loop_universal_mode() -> dict:
    """The maintainer-mode state: the checkout setting, its validity and the warning.

    Search: read universal tools mode, is maintainer mode on, universal checkout state.
    """
    checkout = str(config_setting_get(UNIVERSAL_CHECKOUT_SETTING, default='') or '').strip()
    if not checkout:
        return {'enabled': False, 'checkout': '', 'valid': False, 'warning': ''}
    error = tool_loop_universal_checkout_error(checkout)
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