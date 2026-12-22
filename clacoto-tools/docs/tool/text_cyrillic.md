# Text Cyrillic — does a string contain a Cyrillic character

> One boolean question: whether a string has at least one Cyrillic character, without positions or parsing.

Search: cyrillic in a string, is this text cyrillic, at least one cyrillic character, detect russian letters

`clacoto_tools/text_/text_cyrillic.py` — one check: whether there is at least one Cyrillic
character in a string. The answer is `True`/`False`, without positions or other parsing.

## 1. Purpose

Answer whether a string contains at least one Cyrillic character.

## 2. Commands

```python
from clacoto_tools.text_.text_cyrillic import text_cyrillic_has

text_cyrillic_has('a\u0430')   # True — the string mixes Latin and Cyrillic 'a'
```

## 3. How it works

`clacoto_tools/text_/text_cyrillic.py` — one check: whether there is at least one Cyrillic
character in a string. The answer is `True`/`False`, without positions or other parsing.

### 3.1 Why there are two Cyrillic tools here

There are two tools with this word, and confusing them is expensive — they look at different things:

| | What it finds | Why so |
|---|---|---|
| `src/clacoto/code_/code_cyrillic.py` | Cyrillic in code **names** | in code, Russian comments and strings are the norm, a text search over them drowns; only `ast` sees names |
| `clacoto_tools/text_/text_cyrillic.py` | Cyrillic in an **arbitrary string** | names are not needed at all: the very fact of a foreign alphabet in text matters |

### 3.2 How it is arranged

One precompiled regex over the whole `U+0400`–`U+04FF` block, a `.search()`
find. This is the single node where you can stub your toe, and people already
stubbed it more than once: `[а-яА-Я]` loses `ё`/`Ё` (they are at `U+0401`/`U+0451`, outside the range),
and along with them the Ukrainian `є і ї ґ`, the Belarusian `ў`, and all the Serbian small print. The whole
block at once covers Russian, Ukrainian, Belarusian and Serbian, both
layouts and `ё`; the supplement `U+0500`–`U+052F` (historical Komi and
Khanty-Mansi) is not taken — they do not happen in output and correspondence.

### 3.3 An alphabet mark is not a language

A Cyrillic character answers the question "is this not Latin", not "is this Russian": the block
is written both Ukrainian and Kazakh, and an English text can happen to hold a quote
(`Толстой` — a quoted surname). That is why the function is a flag for the caller: usually it is
used exactly so, to reject a string that ran away from the required language; the final
verdict belongs to whoever calls it.

### 3.4 Where to call it

At a border where a model's or a foreign service's output is obliged to be in the given language:
a string arrived — checked — not fit, we send it back. Inside your own
code, where text is originally written in Russian, a check has nothing to do.

## 4. Known problems

1. **`[а-яА-Я]` misses `ё`/`Ё` and Ukrainian `є`, `і`, `ї`, `ґ`.** The whole `U+0400`–`U+04FF`
   block covers them.
2. **An alphabet mark is not a language.** A Cyrillic quote in English text is still Cyrillic;
   the caller decides what that means.
3. **The supplement `U+0500`–`U+052F` is not checked**; it does not occur in ordinary output.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f529835e
text_cyrillic 92c4e9b0  unverified
-->
