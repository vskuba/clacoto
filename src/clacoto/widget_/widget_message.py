"""The three-line hook message: one look for every core hook's person-facing line.

Search: three-line hook message, widget_message builder, one look for hook messages.
Documentation: widget

The look, at most three lines:

    NAME [BADGE] "subject"
    why, one line
    → command            (left out when there is no command)

Step 1 only: ready parts, no colour — `Title` + `Topic` for the header line,
`Note` for the why, a base-colour `Span` for the command line with its arrow.
The draw (`widget_terminal`) decides the colours: the NAME is bold 208, the
subject is bold white in quotes, the why is dim gray, the command line with its
arrow is base blue. No part was added for this: every line is a ready part.

The subject is cut to one terminal line, with an ellipsis, and never carries a
line break or an escape sequence from user data. The why and the command are
cut to one line the same way.
"""
from clacoto.widget_.widget import Note, Span, Title, Topic, Widget

# The header line (NAME + badge + quoted subject) stays within this many columns:
# the recipe hint's default width, the one width the repository already lives by.
WIDGET_MESSAGE_WIDTH = 100


def widget_message(name: str, badge: str, tone: str, subject: str, why: str = '',
                   command: str = '', *, state: str = '', colour: str = '') -> 'Widget':
    """The three-line message of one hook as a widget: header, why, command.

    Search: three-line hook message, widget_message builder, hook message look

    Args:
        name: the hook's NAME in capitals, e.g. `SEARCH FIRST`.
        badge: the short verdict in brackets, e.g. `STOPPED`.
        tone: the meaning word of the header — `bad`, `warn` or `good`.
        subject: the quoted subject of the line; user data is sanitized and cut
            to one terminal line with an ellipsis.
        why: the one-line why; left out of the widget when empty.
        command: the command line after the arrow; left out when empty.
        state: the widget state the sample proof checks against its file name.
        colour: a badge colour name (`pink`, `yellow`, `green`, `blue`,
            `violet`, `orange`, `gray`); when given, the badge draws in black
            letters on it instead of by `tone`.

    Returns:
        Widget: `Title` + `Topic`, then `Note` and `Span` as given.
    """
    parts = [Title(text=str(name or ''), label=str(badge or ''), tone=str(tone or ''),
                   colour=str(colour or '')),
             Topic(text=_widget_message_subject(subject, name, badge))]
    if why and _widget_message_one_line(why):
        parts.append(Note(text=_widget_message_one_line(why)))
    if command and _widget_message_one_line(command):
        parts.append(Span(text='→ ' + _widget_message_one_line(command), tone=''))
    return Widget(state=state, parts=tuple(parts))


def _widget_message_subject(subject, name: str, badge: str) -> str:
    """The subject on one terminal line: sanitized, cut with an ellipsis if long."""
    subject = _widget_message_one_line(subject)
    overhead = len(str(name or '')) + len(str(badge or '')) + 8   # `  [BADGE]  "..."`
    limit = max(8, WIDGET_MESSAGE_WIDTH - overhead)
    if len(subject) > limit:
        subject = subject[:max(1, limit - 1)].rstrip() + '…'
    return subject or '?'


def _widget_message_one_line(text) -> str:
    """The text on one line: control characters become spaces, runs collapse."""
    text = ''.join(' ' if ord(ch) < 32 or ord(ch) == 127 else ch for ch in str(text or ''))
    return ' '.join(text.split())
