# Tool Typo — traces of a botched edit in prose, before a commit

> An error in a docstring lives longer than an error in code: code falls, but text silently lies
> to the reader and spoils the search corpus (`tool/tool_find.md`). The check costs a second and goes
> **before** a `git commit`, together with the other machine checks. The prose — docstrings
> and comments of `*.py`, comments of `*.js`/`*.mjs`/`*.cjs`, the text of `*.md`, and the visible
> text of `*.html` (a page's scripts and styles are cut out, entities are removed; in
> HTML prose a typo can live unnoticed until it is proofread by eye).

Search: find typos, glued words, mixed alphabet letters, repeated word, mechanical text traces, typo check

<!-- pattern_lint: allow cyrillic — Russian examples are data for the typo check -->

## 1. Purpose and commands

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo             # before a commit; the output is obliged to be clean
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo --kind mixed
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo --prose     # all the prose — for a model's proofread
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo --cyrillic  # Cyrillic in function names and dictionary keys
```

A clean output looks like this:

```
no mechanical edit traces (spelling is not checked — see --prose)
```

(the code's literal output line) The exit code is the number of findings, capped at 125
(0 — clean), so a commit hook can read the code instead of the output.

## 2. What is caught and what is not

| Check | Example | Reliability |
|----------|--------|------------|
| `mixed` — letters from two alphabets in a word | `косину` + a Latin `c` (a Cyrillic word with a Latin letter glued in) | high |
| `mixed` — words glued on a paste | `вcwd`, `иTokenizer` | high |
| `doubled` — a word repeated in a row | `слово слово` ("word word") | high |
| `cjk` — ideographs in prose | `状态 answering`, `房东` | high |
| spelling, agreement, meaning | «полевом пояснем» (a misspelled Russian phrase) | **not caught** |

`cjk` is a model's separate luck, not a keyboard typo: an ideograph or a CJK sign
of punctuation (`、`) in prose — a trace of an insert from someone else's source,
what `mixed` does not see (in CJK there is no "own" Latin neighbor in a word).
The symbol itself and the context around it from both sides are caught.

A repeat is searched **inside a paragraph**: a line wrap is allowed, an empty line is not.
A heading "…when there is a suite" and an paragraph's first word "The suite checks" are a document's
norm, not a trace of an edit.

The last line is not an underwork but a boundary. There is no Russian dictionary in the system, and
**a clean output means "there are no mechanical traces", not "the text is without errors"**.

## 3. Why there is no "by similarity" check

A lonely form one edit away from a frequent word is not a reliable signal. A search over
508 records gave 1932 candidates and failed the main test:

| Pair | Similarity | What it really is |
|------|-----------|----------------------|
| `сериалу` ↔ `сериал` (dative vs nominative of "series") | 0.92 | legitimate forms |
| `сохранять` ↔ `сохранить` (imperfective vs perfective of "to save") | 0.89 | legitimate forms |
| `пояснем` ↔ `пояснение` ("let's explain" vs "explanation") | 0.75 | **a real typo** |

In an inflective language legitimate forms resemble **more strongly** than a typo into a correct word:
a heuristic ranks inversely and drowns in noise. No threshold separates these two cases, so the
check is absent rather than softened.

## 4. A real proofread

`--prose` gives all the repository's prose as lines `file:line<TAB>text` — ready for
sending to a model:

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo --prose | head -400 \
  | local -s 'corrector: only spelling and agreement, do not touch terms and code' \
         'find errors, answer format: file:line|word|how correct'
```

⚠ The volume is about 96 thousand lines (11 MB) on this checkout. It will not fit into a prompt whole: cut it into parts
or narrow it by a root through `text_prose_lines(root=...)` (`clacoto_tools.text_.text_prose`).

## 5. JS comments: prose without a tree

The plugins and web shells hold no less Cyrillic prose in `.js`/`.mjs` than docstrings do, but
stdlib has no syntax tree for JS.
Comments are cut out by a heuristic: a `/* ... */` block entirely (with the JSDoc gutter
`*` and the real line numbers), a `//` line — if all three quote
types (`"`, `'`, `` ` ``) are balanced to its left and there is no sign of an address (a `:` before a slash).

## 6. Names and keys — not a typo but a rule (`--cyrillic`)

Here the tool is already not about prose but about code: a `*.py` is parsed by a syntax
tree, and function, class, variable and parameter names and dictionary keys on Cyrillic are
shown — what the
`rule/code_latin.md` §1 rule does not tolerate. Unlike grep templates, a tree does not
guess by layout and catches even mixed names (`test_metadata_строкой`).

A key counts as a key in three forms: a dictionary literal (`{'ключ': 1}`), an index
(`row['ключ']`), and a read by method — `get`, `pop`, `setdefault`.

⚠ A tree does not see SQL and markup — grep templates in `code_latin.md` §1 remain for them. The tool
does not replace them, but closes the upper half of the same acceptance.

### 6.1 ⚠⚠ The deployment gate calls this check

The `deploy_precheck`'s `cyrillic` check also covers dictionary keys. A key is a string literal,
not a name, so a names-only check would miss it: `{'текст': '', 'ссылка': ''}` could stand with a
green gate while the rule says no.

### 6.2 Someone else's key: a mark with a reason

A field's name is sometimes set **not by us** — by an `extract` step in a scenario, by a schema or
a protocol on the other side — and renaming it alone means drifting apart from
them silently. Such a place is marked:

```python
link = row.get('ссылка')  # cyrillic-key: a neighbor scenario's extract step
```

For a dictionary a mark covers the whole dictionary if it stands on the opening bracket's line
or **above** it: for a transliteration table of thirty keys there is one reason for all, and
repeated thirty times it would have turned into noise.

⚠⚠ **A reason is mandatory.** A `# cyrillic-key:` without words stays a find: that is
"be quiet", not "here is the name's owner", and after half a year you cannot tell it from a forgotten one.

### 6.3 ⚠ What the check does not catch: `in`

`'ключ' in row` is also a key's read, but the same `in` checks a **substring**
(`'отказ' in str(error)`). For a tree these are the same node, and there is nothing to tell them
apart: the right argument's type is statically unknown. In these projects substring
checks are many times more numerous than keys — catching `in` would give a check that
is wrong more often than it finds, and such a one is taken down within a week together with the real
finds.

## 7. Known problems

1. **A letter's substitution is not visible by eye.** A `косинуc` with a Latin `c` reads as `косинус`
   and survives any proofread by a human — exactly for this reason the check is machine.
2. **A clean output ≠ a text without errors.** The tool does not check spelling; a «полевом
   пояснем» it will pass and must pass.
3. **An English word with a Russian ending is the repository's device**, not an error: `JOINы`,
   `switchать` are filtered. A new such turn in the output means it did not fit
   the template — check, do not edit blindly.
4. **Code in backquotes is cut out.** A typo inside a `` `function_name` `` is not
   caught: there is its own spelling there, and an import checks it, not a corrector.
5. **The JS heuristic is rough — and deliberately.** A `//` inside a string with an unbalanced
   quote is not a comment; a regex with an escaped slash —
   will not tell itself apart either. A missed comment is cheaper than a false one.
6. **A repeat across an empty line is not caught** — see §2: the price of this decision is
   not seeing things glued across a paragraph, but the headings do not howl on each run.

## 8. Check

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo --prose | head
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_typo_test.py -q
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c4f12eba
tool_typo     052a7c94
-->
