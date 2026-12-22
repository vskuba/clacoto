"""Trimming text to a limit — by whole lines, not by character.

Search: trim text to a limit by whole lines, drop the tail not the middle of a line, bounded text for the language model
Documentation: text_short

Text sent to a language model has to be bounded: not to save tokens but to
protect its attention — fifteen hundred characters is already a wall of text in
which the actual question drowns.

## ⚠ Why on a line boundary

A line cut off mid-word looks like a glitch, and the model starts "completing"
it — inventing what was never in the source. A whole line is smaller, but
honest.

## ⚠⚠ A first line longer than the limit yields emptiness

This is a deliberate property, not an oversight: half of the first line is
exactly that "cut off mid-word" thing the function guards against. The caller
must account for it: pass in a **list of lines**, not one paragraph, or trim
only the part of the text you can afford to lose.

Both current callers do exactly that: the companion's bio (`companion_bio`) is
"Field: value" lines, and the girl's bio (`agent_bio`) trims **only the
parameters block**, leaving the first-person prose untouched.
"""


def text_trim_lines(text, limit: int) -> str:
    """Text no longer than the limit: whole lines from the start, tail dropped.

    Search: text no longer than the limit, whole lines from the start with the tail dropped, cut text on a line boundary

    Args:
        text: source text; `None` and empty are legal input.
        limit: limit in characters, counting the newlines between what is kept.

    Returns:
        str: the trimmed text without surrounding whitespace. An empty string
        when not even the first line fits.
    """
    said = str(text or '').strip()
    if len(said) <= int(limit):
        return said

    kept, left = [], int(limit)
    for line in said.split('\n'):
        # +1 — the newline this line will be glued to the previous one with;
        # the first line has nothing to glue to, so its newline costs nothing.
        cost = len(line) + (1 if kept else 0)
        if cost > left:
            break

        kept.append(line)
        left -= cost

    return '\n'.join(kept).strip()
