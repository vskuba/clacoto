# Cyrillic in code names: find it without confusing it with comments and strings

> `code_cyrillic(tree)` answers the question that `grep` cannot ask:
> where is Cyrillic **in a name**, not in text. The tool —
> `.clacoto/core/code_/code_cyrillic.py`, CLI:
> `python3 -m clacoto.code_.code_cyrillic <path>`; exit code 1 — there are finds.
> The `--decls` flag adds declarations to the check — `def`, `class`, `import ... as`,
> `global`/`nonlocal`, `except ... as`, `case ... as` (§ 5).
> Nearby `code_cyrillic_taken(file, function, name)` — whether the name
> they are about to substitute with is taken.

## 1. Why `grep` does not fit

The rule is simple: names in Latin letters, Cyrillic only in comments and texts for
a human. Checking it by a search for `[а-яё]` is impossible — in these projects comments
and messages are Russian, and the output drowns in them from the first line.

```python
итог = row['ключ']  # a Russian comment, a Russian key, and a message below
```

Of the four Cyrillic words in such a line, one is a violation — `итог`. The rest
is legitimate. Only parsing can tell them apart: `ast` sees `Name` and `arg`, and does not
look inside strings and comments at all.

## 2. ⚠⚠ `col_offset` is bytes, not characters

The main trap, and it costs a ruined pass over all files at once.

`ast` gives `col_offset` as an offset in **UTF-8**, where a Cyrillic character takes two
bytes. On a line with a Russian comment or string the position slides exactly by
the number of such characters to the left:

```python
raw = line.encode('utf-8')
было = raw[col:col_end].decode('utf-8')   # correct
было = line[col:col_end]                  # this slides
```

Caught live while renaming 126 places in ExampleAi: the first pass fell on
`answer.py:227:101` — "waited for `чужое`, found emptiness". Column 101 was past the line's
end, because it was counted in bytes.

Therefore the find carries both offsets: `col` (bytes, as in `ast`) and `col_char` with
`end_char` (characters, as a line is sliced).

## 3. ⚠⚠ Before renaming — a takenness check

A name that seems free may be taken in the same scope. Python is silent
about it: a variable simply gets someone else's value, and the error surfaces where
nobody will connect it with the renaming.

Caught twice on the same work:

```python
def test_both_online_sends():
    ушло = []                      # ← renamed to `sent`
    ...
    sent = await round_._send(...)  # ← but `sent` was already here
    assert sent == 1 and ушло == ['текст']
```

After the substitution the assertion compared a number with a list. The test worked before the edit,
after it — fell, and the connection with the renaming is not seen right away.

The second case was in JS: `лица → faces` with an already taken `faces` parameter gave
`const faces = faces` — there at least the parser complained.

Both times the edit looked mechanical and safe. Hence
`code_cyrillic_taken`, rather than relying on attentiveness.

## 4. What the tool does NOT do

**Does not rename.** A human picks the name by meaning: one word in different
places means different things. In `profile.html` `куда` was both a link's address and a scroll
shift — a mechanical substitution would give one word for both cases, while out came `href`
and `delta`.

**Does not look into SQL inside strings.** `SELECT ... AS сутки` — that is also code, and it must be
fixed, but for `ast` it is an ordinary string. Searched separately:
`grep -rn 'AS [а-яё_]' --include=*.py`.

⚠ And it is fixed **in a pair**: the alias in the query and the row's reading (`row['сутки']`).
Should they diverge — the query returns a column the code will not find, and this is found out
only on live data. That is exactly what happened: `) AS ушло … WHERE ушло.sent_at`
became `AS sent … WHERE ушло.sent_at`, and five tests turned red.

**Looks at declarations only with `--decls`.** Without the flag the checked things are references and
parameters, and `def функция()` passed clean; with the flag the declaration is found, but
**not renamed**: behind a declaration's name change goes the whole file, and behind it —
the callers, and that is a separate work (§ 5).

## 5. What `--decls` adds

By default the module sees `ast.Name` and `ast.arg` — what is fixed in place.
Declarations were silent, and the report looked clean on a file whose whole upper half
was named in Russian:

```python
def перепиши(куда):        # only `куда` is found
    global счётчик         # not found at all
    try:
        ...
    except ValueError as ошибочка:   # not found at all
        ...


class Класс:               # not found at all
    ...
```

The flag adds to the walk `FunctionDef`/`AsyncFunctionDef`, `ClassDef`, `alias`
(`import ... as псевдоним`), `Global`/`nonlocal`, `ExceptHandler.name`,
`MatchAs`/`MatchStar`/`MatchMapping.rest`, and signs the find's kind in `kind`
(`def`, `class`, `import`, `global`, `except`, `match`).

⚠ **A declaration's `col_offset` points at the keyword, not at the name.**
`def`, `global`, `except` — all of them have the offset on the word, the name is to the right.
Therefore the name's position is searched in the line as a separate word (`err` inside
`ValueError` does not count) — otherwise the pointer slides left by the keyword's
length, and the rename cuts the wrong thing.

⚠ **An import alias is this file's name, the module path is not.** `import os как
осевое` binds a Russian name here and is caught; `import русский.модуль` — that is
naming a foreign file, and fixing it means fixing the file itself, not the import line.

## Pitfalls

⚠ **`ё` and `Ё` are not in the `а-я` range.** A regex without them misses
`приём`, `лёгкое`, `счёт` — and those are exactly frequent words.

⚠ **A name's scope is the nearest function.** One word in two functions means
different things and is renamed separately. But a closure (`ушло` in an outer function and
in a nested `_send`) must get **one** name — otherwise the inner one stops
seeing the outer.

⚠ **JS has its own units.** There positions are counted in UTF-16 code units, and
a character outside the basic plane (an emoji) takes two, while in Python — one. This
module does not parse JS; if needed, remember this separately.