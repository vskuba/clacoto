"""The one common widget for every hook without a look of its own.

Search: common hook widget, hook_widget_common, one widget for every hook.
Documentation: clacoto_hook

A hook without its own approved look gets this widget, filled from its record:
the hook's name in capitals with spaces, the badge of its role, what the hook
does, and one line of what happened now. The three-line look is the shared
`widget_message`; only the badge and the tone are decided here, by the kind:

* `gate` — `STOPPED` (tone `bad`): the call was held.
* `show` — `TOLD AGENT` (tone `warn`): the agent was told something.
* `record` — `SAVED` (tone `good`): an entry was noted.

The widget modules are imported inside the function, not at the top, so a hook
run by path without PYTHONPATH imports no more than before.
"""
_BADGES = {
    'gate': ('STOPPED', 'bad'),
    'show': ('TOLD AGENT', 'warn'),
    'record': ('SAVED', 'good'),
}


def hook_widget_common(name: str, kind: str, does: str, happened: str,
                       state: str = '') -> 'Widget':
    """The common three-line widget of one hook, filled from its record.

    Search: common hook widget builder, widget for a hook without its own look

    Args:
        name: the hook's name, e.g. `find_first` — shown in capitals with spaces.
        kind: the hook's role — `gate`, `show` or `record` — deciding badge and tone.
        does: one short line of what the hook does (the record's `does`); an empty
            `does` shows the hook's name instead.
        happened: one line of what happened now; empty — no second line.

    Returns:
        Widget: the `widget_message` of the hook; an unknown kind falls back to
        the `record` badge.
    """
    from clacoto.widget_.widget_message import widget_message
    badge, tone = _BADGES.get(str(kind or ''), _BADGES['record'])
    shown_name = str(name or '').upper().replace('_', ' ').replace('-', ' ').strip() or '?'
    subject = str(does or '').strip() or shown_name
    return widget_message(shown_name, badge, tone, subject, str(happened or ''),
                          state=str(state or ''))
