"""A widget: what to show, made of ready parts, without any colour.

Search: widget parts, two step view, logical widget before its look, widget state and parts.
Documentation: widget

Step 1 of the Two Step View: a hook says WHAT to show, as a `Widget` made of ready
parts. No part carries a colour — `tone` is a word of meaning (`good`, `warn`, `bad`,
`quiet`, `accent`), and step 2 (`widget_terminal`, `widget_plain`) decides HOW it looks.
A widget without parts prints nothing, whatever its state.
"""

from dataclasses import dataclass


WIDGET_TONES = ('good', 'warn', 'bad', 'quiet', 'accent')

# The closed list of badge colour names: a `Title` with a `colour` draws its
# badge in black letters on that colour; `widget_terminal` owns the numbers.
WIDGET_BADGE_COLOURS = ('pink', 'yellow', 'green', 'blue', 'violet', 'orange', 'gray')


@dataclass(frozen=True)
class Widget:
    """One widget: the name of its state and the parts that draw it."""

    state: str = ''
    parts: tuple = ()


@dataclass(frozen=True)
class Title:
    """A header line: the title text, an optional step marker, an optional label badge.

    `tone` colours the badge; `step` is the marker text (for example `step 1/3`) and
    `label` the badge word (for example `FOUND`). An empty `step` or `label` draws none.
    """

    text: str
    step: str = ''
    label: str = ''
    tone: str = ''
    colour: str = ''

    def __post_init__(self):
        if self.tone and self.tone not in WIDGET_TONES:
            raise ValueError(f'unknown tone {self.tone!r}')
        if self.colour and self.colour not in WIDGET_BADGE_COLOURS:
            raise ValueError(f'unknown badge colour {self.colour!r}')


@dataclass(frozen=True)
class Topic:
    """A quoted phrase joining the line before it — the search phrase, the query asked.

    Drawn in quotes, in the look of the line it joins: a header line prints it in bold
    white, a line of fragments prints it in the base colour. `times` above one is the number
    of equal blocks this one stands for, drawn as `×2` after the closing quote of a header.
    """

    text: str
    times: int = 1


@dataclass(frozen=True)
class Span:
    """One inline fragment of a line, with the tone of its meaning.

    Fragments of one line follow each other without a separator: the text carries its own
    spaces. The base colour is restored after every coloured fragment.
    """

    text: str
    tone: str = ''

    def __post_init__(self):
        if self.tone and self.tone not in WIDGET_TONES:
            raise ValueError(f'unknown tone {self.tone!r}')


@dataclass(frozen=True)
class Bar:
    """A candidate row: a confidence bar, a percent, a name, and a short note.

    `percent` is `None` when the candidate has no weight: the row then draws no bar and
    no percent, but the alignment of the block is kept. Consecutive `Bar` parts draw as
    one block, aligned the way the rows of one search block are. `group` is one word in
    brackets after the name, whose the candidate is, in its own `group_colour`.
    """

    percent: float | None = None
    name: str = ''
    note: str = ''
    tone: str = ''
    group: str = ''
    group_colour: str = ''

    def __post_init__(self):
        if self.tone and self.tone not in WIDGET_TONES:
            raise ValueError(f'unknown tone {self.tone!r}')
        if self.group_colour and self.group_colour not in WIDGET_BADGE_COLOURS:
            raise ValueError(f'unknown group colour {self.group_colour!r}')


@dataclass(frozen=True)
class Note:
    """A secondary line in the quiet tone: a saved recipe found, a `… N more` counter."""

    text: str


@dataclass(frozen=True)
class Command:
    """A standalone command line, indented by the look that draws it."""

    text: str


@dataclass(frozen=True)
class Text:
    """A plain text line, drawn as it stands, whatever the look."""

    text: str


@dataclass(frozen=True)
class Gap:
    """A blank line between blocks."""

    pass


@dataclass(frozen=True)
class Break:
    """A line break: the open line of fragments ends, no blank line follows."""

    pass
