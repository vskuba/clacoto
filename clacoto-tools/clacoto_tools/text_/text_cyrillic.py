"""Cyrillic in a string: at least one character — True, none — False.

Search: cyrillic in a string, at least one cyrillic character means wrong language, is this text in cyrillic
Documentation: text_cyrillic

A Cyrillic character in text is a marker that the string ended up in the wrong
language: an English answer was requested, a Russian one came back, say. There
is no other cheap way to tell the two apart, and the tell itself — the presence
of a letter from the Cyrillic block — becomes a one-line check.

## ⚠⚠ `[а-яА-Я]` is the wrong tell — take the whole block

The familiar `[а-яА-Я]` works only for Russian, and even then not all of it:
the `а-я` range excludes `ё` and `Ё` (they moved to `U+0401`/`U+0451`), and
Ukrainian `є і ї ґ`, Belarusian `ў`, Serbian `ђ ћ ј љ њ џ` stay outside it too.
A check written with `а-я` misses half of what it was written for, out of
nowhere. Here the entire block `U+0400`–`U+04FF` is taken at once: Russian,
Ukrainian, Belarusian, Serbian — both layouts, and `ё` included.

The Cyrillic Supplement (`U+0500`–`U+052F`) is left out on purpose: those are
historic Zyrian and Khanty-Mansi letters, never seen in correspondence or in
model output.

## ⚠ An alphabet mark is not a language

Cyrillic in a string does not mean "Russian": Ukrainian, Bulgarian and Kazakh
use the same block. And the reverse: a person can drop a quote or a surname
(`Толстой`) into English text — Cyrillic present, language English. Whether a
single character is enough to reject a string is up to the caller.

## What the module does NOT do

**It does not look for Cyrillic in code names.** For that there is
`code_/code_cyrillic.py`: it parses with `ast`, because Russian comments in
code are normal and a textual search drowns in them.

**It does not fix or cut.** It answers yes/no; rewriting someone's text is not
its job.
"""
import re

# The Cyrillic tell is the whole U+0400–U+04FF block: see the module header for
# why not `[а-яА-Я]`.
TEXT_CYRILLIC_RE = re.compile('[\u0400-\u04FF]')


def text_cyrillic_has(text) -> bool:
    """Whether the string contains Cyrillic: even one character — True.

    Search: does the string contain cyrillic, even one cyrillic character is enough, language check of a string

    Args:
        text: any string. A non-string (`None`, `bytes`, number) — False: the
        character is searched in text, bytes have nothing to look at.

    Returns:
        bool: True — Cyrillic is present, False — it is not.

    ⚠ This is an alphabet mark, not a language: the block is shared by
    Russian, Ukrainian and Serbian. When one character suffices and when it
    does not — in the module header.

    >>> text_cyrillic_has('Спорю, ты сейчас улыбнулся')
    True
    >>> text_cyrillic_has('Привіт, друзі!')
    True
    >>> text_cyrillic_has("I'm writing first because you liked me")
    False
    >>> text_cyrillic_has('42!? — ok')
    False
    >>> text_cyrillic_has('')
    False
    >>> text_cyrillic_has(None)
    False
    """
    return isinstance(text, str) and TEXT_CYRILLIC_RE.search(text) is not None
