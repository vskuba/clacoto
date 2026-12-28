"""The name a hook shows in the terminal, chosen by the owner.

Search: rename a hook in the terminal, hook title setting, hooks.titles, hook display name.

Every hook message opens with a NAME in orange, for example `TOOL SEARCH`. The hook writes
its own; the setting `hooks.titles` (package/hook to name) puts another one in its place when
the message is dispatched. The hook's real name in the code, the settings and the statistics
stays the same.

Documentation: widget
"""

import re

HOOK_TITLE_MAX = 24
_TITLE_RE = re.compile(r'^[A-Z0-9 ]{1,%d}$' % HOOK_TITLE_MAX)


def hook_title(hook: str) -> str:
    """The name chosen for `package/hook`; '' when the hook keeps its own.

    Search: chosen hook name, hooks.titles reader, name of a hook in the terminal.
    """
    try:
        from clacoto_tools.config_.config_setting import config_setting_get
        value = config_setting_get('hooks.titles')
    except Exception:                                         # noqa: BLE001 — the hook keeps its own name
        return ''
    title = value.get(hook) if isinstance(value, dict) else ''
    return title.strip() if _hook_title_ok(title) else ''


def hook_title_error(value, all_values=None) -> str:
    """Why a `hooks.titles` value is refused, or '' when every entry is well formed.

    Search: validate hooks.titles, hook name validation.
    """
    if isinstance(value, str):
        import json
        try:
            value = json.loads(value)
        except ValueError:
            return 'hooks.titles must be a JSON object'
    if not isinstance(value, dict):
        return 'hooks.titles must be a JSON object of package/hook to name'
    for hook, title in value.items():
        if not re.match(r'^[a-z0-9-]+/[a-z0-9_-]+$', str(hook)):
            return f'{hook!r}: expected package/hook'
        if not _hook_title_ok(title):
            return (f'{hook}: the name must be 1-{HOOK_TITLE_MAX} capital letters, digits or '
                    f'spaces, got {title!r}')
    return ''


def _hook_title_ok(title) -> bool:
    """Whether a name may be shown: capitals, digits, spaces, not blank, not too long."""
    return isinstance(title, str) and bool(_TITLE_RE.match(title)) and bool(title.strip())
