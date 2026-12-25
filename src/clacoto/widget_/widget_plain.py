"""Step 2 of the Two Step View: draw a widget as plain words, for the agent.

Search: draw widget plain, widget for agent, no colour widget rendering.
Documentation: widget

The same words `widget_terminal` draws, without any colour: the agent reads the words,
not the look. The plain draw is the terminal draw with colours off, so the two never
disagree about a word.
"""

from clacoto.widget_.widget import Widget
from clacoto.widget_.widget_terminal import widget_terminal


def widget_plain(widget: Widget) -> str:
    """Draw a widget without colours: the same words, for the agent.

    Search: plain widget words, widget_plain, no escape sequences widget.

    Args:
        widget: the `Widget` of step 1; a widget without parts draws as ''.

    Returns:
        str: the lines of the widget joined by `\\n`, with no escape sequences.
    """
    return widget_terminal(widget, color=False)
