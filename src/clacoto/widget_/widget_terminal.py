"""Step 2 of the Two Step View: draw a widget in the terminal, with colours.

Search: draw widget in terminal, tone to colour table, widget terminal rendering, NO_COLOR.
Documentation: widget

This is the only file of the package with escape sequences and with the tone → colour
table: a `tone` is a word of meaning in the widget, and the colour is decided here, once.
Two looks live here, the two the painters used to keep: header and candidate lines wrap
every segment in a reset (the search-hint look), while lines of fragments restore the
base blue after every coloured fragment (the tool-loop look). `color=None` follows the
same rule the two painters followed: `CLAUDE_RECIPE_SHOW_COLOR=0` or a non-empty
`NO_COLOR` means no colours.
"""

import os
import re

from clacoto.widget_.widget import Bar, Break, Command, Gap, Note, Span, Text, Title, Topic, Widget


RESET = '\x1b[0m'
BASE = '\x1b[38;5;75m'
DIM_BLUE = '\x1b[2m\x1b[38;5;75m'
GRAY = '\x1b[38;5;245m'
EMPTY_COLOUR = '\x1b[38;5;240m'
BOLD_WHITE = '\x1b[1m\x1b[38;5;231m'
BOLD_208 = '\x1b[1m\x1b[38;5;208m'          # the NAME of a header line: bold 208

TONE_COLOURS = {
    'good': '\x1b[38;5;41m',
    'warn': '\x1b[38;5;220m',
    'bad': '\x1b[38;5;211m',
    'quiet': GRAY,
    'accent': '\x1b[38;5;208m',
}

BADGE_COLOURS = {
    'good': '\x1b[1m\x1b[38;5;16m\x1b[48;5;41m',
    'warn': '\x1b[1m\x1b[38;5;16m\x1b[48;5;220m',
    'bad': '\x1b[1m\x1b[38;5;16m\x1b[48;5;211m',
}

# The one terminal number of each badge colour name; letters are always
# black (38;5;16) on the colour, bold, as in BADGE_COLOURS.
BADGE_COLOUR_NUMBERS = {
    'pink': 211, 'yellow': 220, 'green': 41, 'blue': 75,
    'violet': 141, 'orange': 208, 'gray': 245,
}
BADGE_NAME_COLOURS = {
    name: f'\x1b[1m\x1b[38;5;16m\x1b[48;5;{number}m'
    for name, number in BADGE_COLOUR_NUMBERS.items()
}

BAR_FULL = '◼'
BAR_EMPTY = '◻'
BAR_CELLS = 10
COMMAND_INDENT = '    '

# The NAME a message opens with: the bold orange segment, or capitals in plain text.
# The colour is orange, or another one of `BADGE_COLOUR_NUMBERS` the owner chose for the hook.
_TITLE_COLOURED = re.compile('(?:' + re.escape(RESET) + r')?\x1b\[1m\x1b\[38;5;(?P<colour>'
                             + '|'.join(str(one) for one in BADGE_COLOUR_NUMBERS.values())
                             + r')m(?P<name>[^\x1b\n]+)' + re.escape(RESET))
_TITLE_PLAIN = re.compile(r'(?P<name>[A-Z0-9][A-Z0-9 _./:-]*?)(?=\s+\[[^\]\n]+\]|  )')


def widget_terminal_rebadge(text: str, word: str, colour: str) -> str:
    """Drawn text with the badge of its first line replaced by a new word and colour.

    Search: rebadge drawn text, replace badge in first line, widget_terminal_rebadge.

    Only the first line is touched, and only when it holds exactly one badge
    segment — a coloured ``[BADGE]`` or a plain one. Zero or more than one
    badge leaves the whole text unchanged, byte for byte. Coloured text keeps
    its colour codes on the new word; plain text stays plain. Nothing else
    of the text changes.
    """
    first, sep, rest = text.partition('\n')
    coloured = re.findall(
        r'\x1b\[0m\x1b\[1m\x1b\[38;5;16m\x1b\[48;5;\d+m\[[^\]\n]+\]\x1b\[0m', first)
    if len(coloured) == 1:
        new_prefix = BADGE_NAME_COLOURS.get(colour)
        if new_prefix is None:
            return text
        first = re.sub(
            r'\x1b\[0m\x1b\[1m\x1b\[38;5;16m\x1b\[48;5;\d+m\[[^\]\n]+\]\x1b\[0m',
            RESET + new_prefix + '[' + word + ']' + RESET, first, count=1)
        return first + sep + rest
    if len(coloured) > 1:
        return text
    plain = re.findall(r'\[[^\]\n]+\]', first)
    if len(plain) != 1:
        return text
    first = re.sub(r'\[[^\]\n]+\]', '[' + word + ']', first, count=1)
    return first + sep + rest


def widget_terminal_title(text: str) -> str:
    """The NAME a drawn message opens with; '' when it opens with none.

    Search: name of a drawn hook message, title of drawn text, widget_terminal_title.

    The name is the bold orange segment of the first line that is not empty, or, in
    plain text, the capitals before the badge or before the first double space.
    """
    first = str(text or '').lstrip('\n').partition('\n')[0]
    found = _TITLE_COLOURED.match(first) or _TITLE_PLAIN.match(first)
    return found.group('name') if found else ''


def widget_terminal_retitle(text: str, title: str, colour: str = '') -> str:
    """Drawn text with its NAME, and its colour, replaced on every line that opens with it.

    Search: rename drawn hook message, replace the name of a widget, widget_terminal_retitle.

    A message of several blocks opens each one with the same name, so all of them
    change together. An empty title keeps the name, an empty or unknown `colour` (a name of
    `BADGE_COLOUR_NUMBERS`) keeps the colour, and plain text stays plain; text without a
    name comes back unchanged. Badges and every other word stay byte for byte.
    """
    start = widget_terminal_title(text)
    number = BADGE_COLOUR_NUMBERS.get(colour)
    if not start or not (title or number):
        return text
    lines = text.split('\n')
    for index, line in enumerate(lines):
        found = _TITLE_COLOURED.match(line) or _TITLE_PLAIN.match(line)
        if found and found.group('name') == start:
            line = line[:found.start('name')] + (title or start) + line[found.end('name'):]
            if number and 'colour' in found.groupdict():
                line = line[:found.start('colour')] + str(number) + line[found.end('colour'):]
            lines[index] = line
    return '\n'.join(lines)


def widget_terminal_regroup(text: str, colours: dict) -> str:
    """Drawn text with the `[group]` of its tools in other colours; `colours` is word to colour name.

    Search: recolour tool groups in drawn text, group colour in force, widget_terminal_regroup.
    """
    def paint(found):
        number = BADGE_COLOUR_NUMBERS.get(colours.get(found.group(2)))
        return found.group(0) if number is None else f'\x1b[38;5;{number}m[{found.group(2)}]'
    return re.sub(r'\x1b\[38;5;(\d+)m\[([a-z]+)\]', paint, text)


def widget_terminal(widget: Widget, color: bool | None = None) -> str:
    """Draw a widget for a terminal: the words of its parts, coloured by tone.

    Search: draw widget in terminal, widget_terminal, colour by tone, NO_COLOR rule.

    Args:
        widget: the `Widget` of step 1; a widget without parts draws as ''.
        color: `True` or `False` for colours; `None` follows the environment rule the
            two painters followed (`CLAUDE_RECIPE_SHOW_COLOR=0`, non-empty `NO_COLOR`).

    Returns:
        str: the lines of the widget joined by `\\n`, with no trailing newline.
    """
    if color is None:
        color = _color_enabled()
    if not widget or not widget.parts:
        return ''
    lines: list[str] = []
    current: list | None = None
    parts = widget.parts
    index = 0
    while index < len(parts):
        part = parts[index]
        if isinstance(part, Gap):
            current = _flush(current, lines, color)
            lines.append('')
            index += 1
        elif isinstance(part, Break):
            current = _flush(current, lines, color)
            index += 1
        elif isinstance(part, Title):
            current = _flush(current, lines, color)
            current = ['header', [part]]
            index += 1
        elif isinstance(part, Topic):
            if current is not None:
                current[1].append(part)
            else:
                current = ['header', [part]]
            index += 1
        elif isinstance(part, Bar):
            current = _flush(current, lines, color)
            group = []
            while index < len(parts) and isinstance(parts[index], Bar):
                group.append(parts[index])
                index += 1
            lines.extend(_render_bars(group, color))
        elif isinstance(part, Span):
            if current is not None and current[0] == 'base':
                current[1].append(part)
            else:
                current = _flush(current, lines, color)
                current = ['base', [part]]
            index += 1
        elif isinstance(part, Note):
            current = _flush(current, lines, color)
            lines.append(_seg(GRAY, part.text) if color else part.text)
            index += 1
        elif isinstance(part, Command):
            current = _flush(current, lines, color)
            lines.append(COMMAND_INDENT + part.text)
            index += 1
        elif isinstance(part, Text):
            current = _flush(current, lines, color)
            lines.append(part.text)
            index += 1
        else:
            index += 1
    _flush(current, lines, color)
    return '\n'.join(lines)


def _flush(current: list | None, lines: list[str], color: bool) -> None:
    """Draw the open line of fragments into `lines` and close it."""
    if current is None:
        return None
    lines.append(_render_line(current[0], current[1], color))
    return None


def _color_enabled() -> bool:
    """The colour rule the two painters followed: off by env, on by default.

    Search: widget colour decision, NO_COLOR, CLAUDE_RECIPE_SHOW_COLOR.
    """
    if os.environ.get('CLAUDE_RECIPE_SHOW_COLOR', '1') == '0':
        return False
    return not os.environ.get('NO_COLOR')


def _seg(colour: str, text: str) -> str:
    """One segment of the reset-first look: reset, colour, text, reset."""
    return RESET + colour + text + RESET


def _render_line(kind: str, parts: list, color: bool) -> str:
    """Draw one open line: a header line, or a line of fragments."""
    if kind == 'header':
        return _render_header(parts, color)
    return _render_fragments(parts, color)


def _render_header(parts: list, color: bool) -> str:
    """Draw a Title line with its step marker, badge, and quoted topics.

    Search: header line rendering, badge by tone, quoted topic after title.
    """
    if not color:
        out = []
        for part in parts:
            if isinstance(part, Title):
                out.append(part.text)
                if part.step:
                    out.append('  ' + part.step)
                if part.label:
                    out.append('  [' + part.label + ']')
            elif isinstance(part, Topic):
                out.append('  "' + part.text + '"' + (f' ×{part.times}' if part.times > 1 else ''))
        return ''.join(out)
    out = []
    for part in parts:
        if isinstance(part, Title):
            out.append(_seg(BOLD_208, part.text))
            if part.step:
                out.append('  ' + _seg(GRAY, part.step))
            if part.label:
                badge = BADGE_NAME_COLOURS.get(part.colour) \
                    or BADGE_COLOURS.get(part.tone, BADGE_COLOURS['good'])
                out.append('  ' + _seg(badge, '[' + part.label + ']'))
        elif isinstance(part, Topic):
            out.append('  ' + _seg(BOLD_WHITE, '"' + part.text + '"'))
            if part.times > 1:
                out.append(' ' + _seg(GRAY, f'×{part.times}'))
    return ''.join(out)


def _render_fragments(parts: list, color: bool) -> str:
    """Draw a line of fragments, restoring the base colour after coloured ones.

    Search: fragment line rendering, base colour restore, quiet fragment.
    """
    if not color:
        out = []
        for part in parts:
            if isinstance(part, Topic):
                out.append('"' + part.text + '"')
            else:
                out.append(part.text)
        return ''.join(out)
    out: list[str] = []
    active_blue = False
    for part in parts:
        if isinstance(part, Topic):
            if not active_blue:
                out.append(BASE)
                active_blue = True
            out.append('"' + part.text + '"')
        elif part.tone == '':
            if not active_blue:
                out.append(BASE)
                active_blue = True
            out.append(part.text)
        elif part.tone == 'quiet':
            out.append(DIM_BLUE + part.text + RESET + BASE)
            active_blue = True
        else:
            out.append(TONE_COLOURS[part.tone] + part.text + BASE)
            active_blue = True
    out.append(RESET)
    return ''.join(out)


def _render_bars(bars: list[Bar], color: bool) -> list[str]:
    """Draw one block of candidate rows, aligned the way a search block is.

    Search: candidate block rendering, bar percent alignment, name padding.

    The percent column is right-justified to the longest percent text of the block,
    the name column is padded to the longest name, and a row without a percent keeps
    the blank slots of the bar and the percent of the rows that have them.
    """
    percent_texts = [f'{bar.percent:.0f}%' if bar.percent is not None else '' for bar in bars]
    has_any_percent = any(bar.percent is not None for bar in bars)
    percent_width = max((len(text) for text in percent_texts), default=0) if has_any_percent else 0
    tails = [f' [{bar.group}]' if bar.group else '' for bar in bars]
    name_width = max((len(bar.name + tail) for bar, tail in zip(bars, tails)), default=0)
    lines = []
    for bar, percent_text, tail in zip(bars, percent_texts, tails):
        pieces = ['  ']
        if has_any_percent:
            if bar.percent is not None:
                pieces.append(_bar(bar.percent, bar.tone, color))
                pieces.append('  ')
                painted = _seg(_bar_colour(bar.tone), percent_text.rjust(percent_width)) if color else percent_text.rjust(percent_width)
                pieces.append(painted)
                pieces.append('  ')
            else:
                pieces.append(' ' * BAR_CELLS)
                pieces.append('  ')
                pieces.append(' ' * percent_width)
                pieces.append('  ')
        if bar.name:
            pieces.append(_seg(TONE_COLOURS['good'], bar.name) if color else bar.name)
        if tail and color:
            number = BADGE_COLOUR_NUMBERS.get(bar.group_colour, BADGE_COLOUR_NUMBERS['gray'])
            pieces.append(' ' + _seg(f'\x1b[38;5;{number}m', tail.strip()))
        else:
            pieces.append(tail)
        pieces.append(' ' * max(0, name_width - len(bar.name + tail)))
        if bar.note:
            pieces.append('  ' + (_seg(GRAY, bar.note) if color else bar.note))
        lines.append(''.join(pieces))
    return lines


def _bar_colour(tone: str) -> str:
    """The colour of a bar and its percent: a bar without a tone is a good bar.

    Search: bar colour default tone, untinted bar look.
    """
    return TONE_COLOURS[tone] if tone else TONE_COLOURS['good']


def _bar(percent: float, tone: str, color: bool) -> str:
    """The ten-brick confidence bar of one candidate row.

    Search: ten brick bar, percent to bricks, empty brick colour.

    A percent of 0 or 100 fills the bar as it stands; a percent strictly between
    them keeps one to nine bricks, so a weak hit still draws a bar.
    """
    shown = int(f'{max(0.0, min(100.0, percent)):.0f}')
    full = int(shown * BAR_CELLS / 100 + 0.5)
    if 0 < shown < 100:
        full = max(1, min(9, full))
    empty = BAR_CELLS - full
    if not color:
        return BAR_FULL * full + BAR_EMPTY * empty
    out = ''
    if full:
        out += _seg(_bar_colour(tone), BAR_FULL * full)
    if empty:
        out += _seg(EMPTY_COLOUR, BAR_FULL * empty)
    return out


_ANSI_ESCAPE = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]')


def _widget_terminal_plain(text: str) -> str:
    """The visible text of a drawn line: every escape sequence removed."""
    return _ANSI_ESCAPE.sub('', str(text or ''))


def _widget_terminal_cut(text: str, width: int = 100) -> str:
    """The first `width` visible characters of a drawn line, escape sequences kept.

    A cut line ends with a reset when it carried colour, so the colour cannot leak
    into the next terminal output. A line that already fits is returned byte for byte.
    """
    text = str(text or '')
    out = []
    visible = 0
    pos = 0
    coloured = False
    cut = False
    while pos < len(text):
        match = _ANSI_ESCAPE.match(text, pos)
        if match:
            out.append(match.group(0))
            coloured = True
            pos = match.end()
            continue
        if visible >= width:
            cut = True
            break
        out.append(text[pos])
        visible += 1
        pos += 1
    if cut and coloured:
        out.append(RESET)
    return ''.join(out)
