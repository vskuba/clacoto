"""JS text without noise: strings, comments and regexes are dimmed, positions stay intact.

    Search: js text without strings and comments, mask a js keeping positions, search signs in code not in prose
    Documentation: js_mask

    PYTHONPATH=.clacoto/core python -c "from js_.js_mask import js_mask_text; \\
        print(js_mask_text(open('a.spec.js').read())[0])"

This is needed to search the code without bumping into text: `.skip` in a string (a test
title, data), in a comment (a call switched off a year ago), and in a regex — is not a
marker, it is noise. The dimmer returns the same text by length, with spaces in place of
the noise, plus a separate list of comments: what was switched off and where.

## ⚠⚠ Our own, because the foreign one eats strings

`tests_guard_text` crosses out comments with no JS lexicon: a `//` inside a string
(`url: 'https://…'`) is the start of a comment for it, and the rest of the file vanishes
along with the "comment". `sql_split_masked` covers quotes, but it is SQL: no template
strings, no regex literals, no `/* */`. Hence this file: one responsibility — develop JS
text so that brackets and words can be counted over it.

## ⚠ Length and line numbers are preserved

The contents are dimmed, not the range: characters are replaced with spaces (newlines
stay newlines). So a finding's position in the dimmed text is the same position in the
source, and the `file:line:column` address comes from the source, not from a recount.

## ⚠ A regex is recognized by its neighbor, not by syntax

Is `/…/` a division or the start of a literal — the last meaningful character to the left
decides: after a value it is division, after an operator or at line start — a literal.
Being wrong here is safe: a regex mistaken for a literal is simply dimmed, and division
is a pair `a / b`, it carries no markers.
"""

# Quotes of string literals; a template string is read the same way, `${}` is not entered.
JS_MASK_QUOTES = ('"', "'", '`')
# After these characters `/` starts a regex; after the rest it is division.
JS_MASK_BEFORE_REGEX = frozenset('(,=:[!&|?{};+-*%<>~^')


# ── public API of the module ──

def js_mask_text(text: str) -> tuple:
    """Dim strings, comments and regexes; positions and text length stay intact.

    Search: dim strings comments and regexes in js, masked js with positions intact, js skeleton for scanning

    Args:
        text: the contents of a JS file.

    Returns:
        tuple: (text of the same length where noise is spaces; the list of comments
        `[{'at': position, 'text': contents}]` in order of appearance).
    """
    out = list(text)
    comments = []
    i, n = 0, len(text)
    last = ''

    while i < n:
        ch = text[i]
        if ch == '/' and text[i + 1:i + 2] in ('/', '*'):
            block = text[i + 1] == '*'
            stop = text.find('*/' if block else '\n', i + 2)
            stop = n if stop < 0 else stop + (2 if block else 0)
            comments.append({'at': i, 'text': text[i + 2:stop].strip('*/ \t\r')})
            _blank(out, i, stop)
            i = stop
            continue
        if ch in JS_MASK_QUOTES:
            stop = _literal_end(text, i)
            # A closing quote stays: the blank is the content. An unterminated quote swallows
            # everything to the end — including the last character, which is not a quote.
            end = stop - 1 if stop > i + 1 and text[stop - 1] == ch else stop
            _blank(out, i + 1, end)
            last = '"'
            i = stop
            continue
        if ch == '/' and _regex_here(last):
            stop = _regex_end(text, i)
            _blank(out, i + 1, stop)
            i = stop
            continue
        if not ch.isspace():
            last = ch
        i += 1

    return ''.join(out), comments


# ── implementation details ──

def _literal_end(text, i):
    """The end of the literal opened at `i`; the closing quote is inside the range."""
    quote, j, n = text[i], i + 1, len(text)
    while j < n:
        if text[j] == '\\':
            j += 2
            continue
        if text[j] == quote:
            return j + 1
        if text[j] == '\n' and quote != '`':
            return j
        j += 1
    return n


def _regex_here(last):
    """A slash after a value is division; after an operator or at the start — a regex begins."""
    return not last or last in JS_MASK_BEFORE_REGEX


def _regex_end(text, i):
    """The end of a regex literal: `/` outside a `[...]` class, within one line."""
    stop = text.find('\n', i)
    stop = len(text) if stop < 0 else stop
    j, klass = i + 1, False
    while j < stop:
        ch = text[j]
        if ch == '\\':
            j += 2
            continue
        if klass and ch == ']':
            klass = False
        elif not klass and ch == '[':
            klass = True
        elif not klass and ch == '/':
            return j + 1
        j += 1
    return i + 1


def _blank(out, i, stop):
    """Switch off the range, keeping the newlines: length and line numbers must stay."""
    for j in range(i, stop):
        if out[j] != '\n':
            out[j] = ' '
