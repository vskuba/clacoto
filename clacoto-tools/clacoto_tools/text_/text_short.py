"""One line of text within a limit — whitespace folded, the tail an ellipsis.

Search: shorten text to one line, truncate text with an ellipsis, fold whitespace into one line, bounded one-line label, cut a long value for a table row
Documentation: text_short

The same four lines lived in five places: core's `claude_hook_recipe_show._short`,
the session's public `claude_session_switch_short`, and three dsh files. This is
their canonical home: whitespace folds to single spaces, the text is cut at the
limit, and what was cut is replaced by an ellipsis.

## ⚠ Why folding comes before the cut

A table row or a status line that keeps a newline breaks the line it sits on, so
the fold runs first and the limit measures the single line the text becomes —
a limit too small for the multi-line source may be exactly right for its one-line
form.

## ⚠ The cut keeps `limit - len(ellipsis)` characters

So the result — kept text plus the mark — stays within the limit itself; trailing
whitespace would strand the mark away from the last word, so it is stripped
before the mark is appended.
"""


def text_short(text, limit, ellipsis='…') -> str:
    """Into one line and within the length: line breaks — space, tail — ellipsis.

    Search: shorten text to one line with an ellipsis, fold whitespace and truncate, bounded one-line label

    Args:
        text: source text; `None` is empty text, a number is its `str` as it stands.
        limit: the longest the answer may be, in characters, the mark counted in.
        ellipsis: the tail mark; copies hard-coded `'…'` — its length costs room
            out of the limit, so a longer mark shortens the kept text, not the answer.

    Returns:
        str: one line without surrounding whitespace — the text as it stands when it
        fits, else the first `limit - len(ellipsis)` characters, right-stripped, with
        the mark appended. Empty when the limit leaves no room for a single character.
    """
    said = ' '.join(('' if text is None else str(text)).split())
    wanted = int(limit)
    if len(said) <= wanted:
        return said
    if wanted <= 0:
        return ''

    room = wanted - len(ellipsis)
    return said[:room].rstrip() + ellipsis if room > 0 else ellipsis[:wanted]
