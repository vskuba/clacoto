# Text Emoji — emoji into one form after a foreign parse

> An emoji in escaped form takes **five** hex digits, while `\uXXXX`
> in JavaScript, JSON, and template engines reads exactly **four**. The fifth stays in the text
> as a letter, and 😉 turns into `ὠ9`. The text meanwhile does not break and is not
> highlighted as an error — it simply becomes a different one. `text_emoji_same` returns it back.

Search: fix emoji broken by escaping, canonical emoji form, emoji from a mangled surrogate pair, restore a smiley after parsing

## 1. Purpose

Repair emoji that a foreign parser split into an escaped surrogate pair.

## 2. Commands

```python
from clacoto_tools.text_.text_emoji import text_emoji_same
```

## 3. How it works

### 3.1 What exactly happens

| Was | Number | Became | Why |
|------|-------|-------|--------|
| 😉 | `U+1F609` | `ὠ9` | `1F60` was taken, the digit `9` stayed a letter |
| 👍 | `U+1F44D` | `ὄD` | `1F44` was taken, the digit `D` stayed a letter |

The first half lands in Greek Extended (`U+1F00`–`U+1FFF`) — polytonic
Ancient Greek. Hence the sign by which the distortion is recognized unambiguously: in
correspondence in English, Russian, or Ukrainian this block does not happen at all, and a
hex digit right after it — all the more so.

The find is a live one: our own reply, returned from a third-party site's journal,
stopped matching the one sent.

### 3.2 How to call it

```python
from clacoto_tools.text_.text_emoji import text_emoji_same

text = text_emoji_same(text)     # at the border: from a page, from a script, from a foreign API
```

| Function | When |
|---------|-------|
| `text_emoji_same(text)` | **the default door**: bring the text to canonical form |
| `text_emoji_fix(text)` | exactly the repair of parsed pairs, without "whatever is found tomorrow" |

Today the second simply calls the first. They differ not for symmetry: the call site
is written for `_same` and does not change when another kind of
distortion appears behind this door.

**They call it at the border, where text comes from outside.** Inside your own code calling it is
no longer needed and harmful: the "just in case" habit hides the place where the distortion arose.

The module has no CLI — it is called from code at the data's entry, not by hand.

### 3.3 The parse's boundaries

| What | Value | Why so |
|-----|----------|------------|
| the pair's head | `U+1F00`–`U+1FAF` | the expanded number lands exactly in `U+1F000`–`U+1FAFF` — all emoji blocks and nothing beyond |
| the pair's tail | `0-9 a-f A-F` | the number could have been written in any layout |
| above `U+1FAF` | untouched | it would expand into "symbols of old computers", which do not happen in correspondence |

Verified on the boundaries: `U+1F00`+`0` → `U+1F000`, `U+1FAF`+`F` → `U+1FAFF`, while
`U+1FB0` is already untouched.

### 3.4 What the module deliberately does not do

- **It does not expand `\uXXXX` out of the text.** A message's text is what a person wrote:
  they wanted to pass `ὠ9` literally — we are obliged to keep it. The parse is fixed, not the
  content.
- **It does not throw out emoji.** Bringing to one form is a repair, not a cleanup.
- **It does not fix surrogate halves** (`U+D800`–`U+DFFF`): from `utf8mb4` and from `json`
  they cannot come — the first does not encode them, the second glues the pair itself.

## 4. Known problems

1. **The distortion does not look like an error** — the text stays valid, just a different one. It is caught
   only by comparing "what was sent against what returned", and therefore the fix belongs at the entry,
   not when the divergence was already noticed.
2. **Real Greek with a digit right next to it gets spoiled.** The sign is rare, but not
   impossible: `'κείμενο ὄ7'` turns into `'κείμενο 👇'`. A space between the letter and
   the digit saves (`'ὠδή 4 odes'` stays whole), while right next to it — does not. For correspondence in
   English, Russian, and Ukrainian the risk is zero; for a text where Greek
   occurs on business, this function is not hung at the border.
3. **Not a string and a string shorter than two characters are returned as is** — `None`, a number,
   a list pass straight through without an exception. Convenient at the border, but it means that
   a typo in the type will not surface here.
4. **When there is nothing to fix — no candidate head, or a head without a valid hex tail — the
   very object is returned**, not a copy; `fixed is text` is the sign of that fast path.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e7cf9bbb
text_emoji    d03dd20f
-->
