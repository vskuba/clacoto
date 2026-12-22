"""Emoji to one canonical form: fixing characters mis-parsed by foreign code.

Search: emoji to one canonical form, emoji broken by foreign parsing fixed, smiley back from a mangled pair
Documentation: text_emoji

## ⚠⚠ What gets fixed

Emoji live above the Basic Multilingual Plane (`U+1F300`–`U+1FAFF`), and in
escaped form their code point takes **five** hex digits: `\\u1F609` is 😉. A
parser that reads exactly four digits (as `\\uXXXX` works in JavaScript, JSON
and many templaters) takes `1F60` and leaves the fifth digit in the text as a
letter.

The result is a pair "Greek Extended character plus digit":

    😉  U+1F609        →  ὠ9      U+1F60 + '9'
    👍  U+1F44D        →  ὄD      U+1F44 + 'D'

The text does not break and is not flagged as an error — it simply becomes
different. Two records of the same message stop matching, and the person sees
a Greek letter in the conversation.

## ⚠ Why this unescapes unambiguously

The first half of the corruption lands in the Greek Extended block
(`U+1F00`–`U+1FFF`) — polytonic Ancient Greek. In English, Russian or
Ukrainian correspondence it never appears at all, and a hex digit right after
it even less so. The tell is rare enough that a false positive is nearly
impossible.

Narrowing further: we take `U+1F00`–`U+1FAF`, because exactly those yield the
code points `U+1F000`–`U+1FAFF` — all emoji blocks and nothing beyond them.
The Greek tail (`U+1FB0`+) would unescape into "symbols for legacy computing"
of a kind that cannot appear in correspondence.

## ⚠ What is deliberately absent here

**Unescaping `\\uXXXX` from text.** Tempting, but a message's text is what the
person wrote: if they meant to pass `\\u1F609` literally, we must preserve
that. The fix repairs parsing, not content.

**Dropping emoji.** Canonicalizing is a repair, not a scrub: 😉 stays 😉.
"""

# First halves of the corrupted pairs. The lower bound is the start of Greek
# Extended; the upper one is chosen so the rebuilt code point does not leave
# the last emoji block (`U+1FAFF`): anything above is not an emoji and must not
# be touched.
TEXT_EMOJI_HEAD_FIRST = 0x1F00
TEXT_EMOJI_HEAD_LAST = 0x1FAF

# The tail of the pair — that very fifth digit of the code point left in the
# text as a letter. Both cases: the point may have been written lowercase
# (`ὠ9`) or uppercase.
TEXT_EMOJI_TAIL = '0123456789abcdefABCDEF'


def text_emoji_fix(text: str) -> str:
    """Fix emoji mis-parsed by foreign code: `ὠ9` becomes 😉 again.

    Search: fix emoji mis parsed by foreign code, mangled emoji pair back to the character, repair the broken smiley

    Args:
        text: any string. A non-string and an empty one come back as they are.

    Returns:
        str: text with the characters restored. If there is nothing to fix —
        the **same object**, no rebuild: calling it on every message is cheap.

    ⚠ **Call it at the boundary**, where text arrives from outside: a page, a
    script, a foreign API. Inside our own code calling it is pointless — and
    harmful: a "just in case" habit hides the place where the corruption
    happened.

    >>> text_emoji_fix('talking? \\u1f60' + '9')
    'talking? 😉'
    >>> text_emoji_fix('ok')
    'ok'
    """
    if not isinstance(text, str) or len(text) < 2:
        return text

    # Fast check: no head at all — leave without building anything. That is
    # what the overwhelming majority of messages look like.
    if not any(TEXT_EMOJI_HEAD_FIRST <= ord(ch) <= TEXT_EMOJI_HEAD_LAST
               for ch in text):
        return text

    out, i, size, changed = [], 0, len(text), False

    while i < size:
        ch = text[i]

        if TEXT_EMOJI_HEAD_FIRST <= ord(ch) <= TEXT_EMOJI_HEAD_LAST \
                and i + 1 < size and text[i + 1] in TEXT_EMOJI_TAIL:
            # The code point is rebuilt: the head is the high digits, the tail the low one.
            out.append(chr(ord(ch) * 16 + int(text[i + 1], 16)))
            i += 2
            changed = True

            continue

        out.append(ch)
        i += 1

    return ''.join(out) if changed else text


def text_emoji_same(text: str) -> str:
    """Text canonicalized to one form: emoji as real characters.

    Search: text canonicalized to one form, emoji as real characters before comparing, compare text ignoring emoji corruption

    One door for the caller: today behind it is the repair of corrupted pairs,
    tomorrow — whatever else turns up. Call sites stay put either way.

    Args:
        text: a string from anywhere outside.

    Returns:
        str: the same text in canonical form.

    ⚠ Surrogate halves (`U+D800`–`U+DFFF`) do not get here and are not fixed:
    they cannot come from `utf8mb4` or from `json` — the former does not encode
    them, the latter joins the pair itself. If they ever appear, this is their
    place.
    """
    return text_emoji_fix(text)
