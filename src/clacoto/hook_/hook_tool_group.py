"""The group of a found tool in the terminal, `[project]`, and the colour of each group.

Search: group of a found tool, tool origin word in the terminal, hooks.group_colours, colour of a tool group.

A search names the tool and, in brackets, whose it is: `project`, `universal`, `plugin` or
`package`. The words are fixed; the owner chooses the colour of each in `hooks.group_colours`
(group to colour name, one of the badge colours).

Documentation: widget
"""

# origin of a tool (the words of the statistics) → (the word a person reads, its start colour)
HOOK_TOOL_GROUPS = {'project': ('project', 'blue'), 'layer': ('universal', 'violet'),
                    'extension': ('plugin', 'orange'), 'package': ('package', 'yellow')}


def hook_tool_group(row: dict) -> str:
    """The group word of a search candidate; '' when the record does not say whose the tool is.

    Search: group word of a search candidate, whose tool is this.

    An older record has no `origin`; a tool of the core and of the universal package is still
    known by its address.
    """
    origin = str((row or {}).get('origin') or '')
    if not origin and str((row or {}).get('tool') or '').startswith(('clacoto.', 'clacoto_tools.')):
        origin = 'layer'
    return HOOK_TOOL_GROUPS.get(origin, ('', ''))[0]


def hook_tool_group_colours() -> dict:
    """The colour in force of every group, `{word: colour name}`.

    Search: colours of the tool groups in force, hooks.group_colours reader.
    """
    colours = dict(HOOK_TOOL_GROUPS.values())
    try:
        from clacoto.widget_.widget_terminal import BADGE_COLOUR_NUMBERS
        from clacoto_tools.config_.config_setting import config_setting_get
        value = config_setting_get('hooks.group_colours')
    except Exception:                                         # noqa: BLE001 — the start colours stand
        return colours
    for word, colour in (value if isinstance(value, dict) else {}).items():
        if word in colours and isinstance(colour, str) and colour in BADGE_COLOUR_NUMBERS:
            colours[word] = colour
    return colours


def hook_tool_group_error(value, all_values=None) -> str:
    """Why a `hooks.group_colours` value is refused, or '' when every entry is well formed.

    Search: validate hooks.group_colours, tool group colour validation.
    """
    from clacoto.widget_.widget_terminal import BADGE_COLOUR_NUMBERS
    if isinstance(value, str):
        import json
        try:
            value = json.loads(value)
        except ValueError:
            return 'hooks.group_colours must be a JSON object'
    if not isinstance(value, dict):
        return 'hooks.group_colours must be a JSON object of group to colour'
    words = dict(HOOK_TOOL_GROUPS.values())
    for word, colour in value.items():
        if word not in words:
            return f'{word!r}: the group must be one of {", ".join(words)}'
        if not isinstance(colour, str) or colour not in BADGE_COLOUR_NUMBERS:
            return f'{word}: the colour must be one of {", ".join(BADGE_COLOUR_NUMBERS)}, got {colour!r}'
    return ''
