"""The one common widget for every hook without a look of its own.

Search: common hook widget, hook_widget_common, one widget for every hook.
Documentation: clacoto_hook

A hook without its own approved look gets this widget, filled from its record:
the hook's name in capitals with spaces, the badge of the outcome its answer
gives at the event, what the hook does, and one line of what happened now.
The three-line look is the shared `widget_message`; the badge comes from
`hook_event_outcome` and `hook_event_badge`, not from the kind. Without an event
and an answer (the approved neutral samples) the badge falls back to the
kind: `gate` — `STOPPED` pink, `show` — `TOLD AGENT` yellow,
`record` — `SAVED` green, exactly as before.

The widget modules are imported inside the function, not at the top, so a hook
run by path without PYTHONPATH imports no more than before.
"""
_BADGES = {
    'gate': ('STOPPED', 'pink'),
    'show': ('TOLD AGENT', 'yellow'),
    'record': ('SAVED', 'green'),
}


def hook_widget_common(name: str, kind: str, does: str, happened: str,
                       state: str = '', *, event: str = '', answer=None) -> 'Widget':
    """The common three-line widget of one hook, filled from its record.

    Search: common hook widget builder, widget for a hook without its own look

    Args:
        name: the hook's name, e.g. `find_first` — shown in capitals with spaces.
        kind: the hook's role — `gate`, `show` or `record` — the fallback badge
            when no event and answer are given.
        does: one short line of what the hook does (the record's `does`); an empty
            `does` shows the hook's name instead.
        happened: one line of what happened now; empty — no second line.
        event: the hook event the answer was given at; with `answer` it decides
            the badge through the outcome.
        answer: the hook's answer at `event`; read by `hook_event_outcome`.

    Returns:
        Widget: the `widget_message` of the hook; an unknown kind falls back to
        the `record` badge, and an answer without any outcome shows `no answer`.
    """
    from clacoto.widget_.widget_message import widget_message
    if event and isinstance(answer, dict):
        from clacoto.hook_.hook_event import hook_event_badge, hook_event_outcome
        badge = hook_event_badge(event, hook_event_outcome(event, answer))
        word, colour = str(badge.get('word') or ''), str(badge.get('colour') or '')
        if word and colour:
            shown_name = str(name or '').upper().replace('_', ' ').replace('-', ' ').strip() or '?'
            subject = str(does or '').strip() or shown_name
            return widget_message(shown_name, word, '', subject, str(happened or ''),
                                  state=str(state or ''), colour=colour)
    badge, colour = _BADGES.get(str(kind or ''), _BADGES['record'])
    shown_name = str(name or '').upper().replace('_', ' ').replace('-', ' ').strip() or '?'
    subject = str(does or '').strip() or shown_name
    return widget_message(shown_name, badge, '', subject, str(happened or ''),
                          state=str(state or ''), colour=colour)
