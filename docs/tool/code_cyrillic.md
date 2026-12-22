# Code Cyrillic — Cyrillic in names, not in comments and strings

> A search for Cyrillic letters drowns in Russian comments, so this tool parses the tree and
> reports Cyrillic identifiers only. Run it before a rename and check a replacement name
> with its `code_cyrillic_taken` helper.

Search: cyrillic in identifiers, latin letters in names, lookalike letters in a function name, check names for cyrillic

## 1. What it is for

The rule is names in Latin letters, Cyrillic only in comments and human text. A plain
search for `[а-яё]` cannot tell a name from a comment: in one line four words may be
Cyrillic and only one of them a violation. `ast` sees `Name` and `arg` and never looks
inside strings or comments.

The tool does not rename: a human picks the name by meaning. One word in different places
means different things — in a page template the same word was both a link address and a
scroll shift, and the replacement had to be two words, not one.

It also does not look into SQL inside strings: `SELECT ... AS сутки` is code for a human,
not for `ast`. Search for those separately with `grep -rn 'AS [а-яё_]' --include=*.py`.
Fix the alias and the row read (`row['сутки']`) as a pair, or the query returns a column the
code cannot find.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.code_.code_cyrillic .            # a tree or a file
PYTHONPATH=src:. python3 -m clacoto.code_.code_cyrillic src --decls  # declarations too
PYTHONPATH=src:. python3 -m clacoto.code_.code_cyrillic . ; echo $?  # exit 1 — finds
```

From a project the layer sits at `.clacoto/core`; the `PYTHONPATH` is then `.clacoto/core`.
The exit code is 1 when there are finds and 0 when clean.

## 3. How it works

By default the walk checks `ast.Name` and `ast.arg` — what can be fixed in place.
`--decls` adds `FunctionDef`/`AsyncFunctionDef`, `ClassDef`, `alias`
(`import ... as псевдоним`), `Global`/`nonlocal`, `ExceptHandler.name`,
`MatchAs`/`MatchStar`/`MatchMapping.rest`; the find's `kind` says `def`, `class`,
`import`, `global`, `except` or `match`.

`code_cyrillic_taken(file, function, name)` answers whether a replacement name is already
taken in the same scope. The function's own scope and each enclosing function's scope are
checked too; a nested function's own locals are not names of the outer function. Python does
not complain about a collision: the variable silently gets someone else's value, and the
error surfaces far from the rename. The same check was needed in JS, where `лица → faces`
produced `const faces = faces`.

## 4. Known problems

- **`col_offset` is in bytes, not characters.** A Cyrillic character takes two bytes in
  UTF-8, so on a line with Russian text the offset slides. The find carries both `col`
  (bytes, as in `ast`) and `col_char`/`end_char` (characters, for slicing a line).
- **`ё` and `Ё` are not in the `а-я` range.** A regex without them misses `приём`, `счёт`.
- **A name's scope is the nearest function.** The same word in two functions is renamed
  separately; a closure read in a nested function needs one name, or the inner one stops
  seeing the outer.
- **A declaration's `col_offset` points at the keyword**, not at the name. The name's
  position is found as a separate word on the line; otherwise the pointer slides by the
  keyword's length.
- **An import alias is this file's name; the module path is not.** `import os as осевое`
  binds a name here and is caught; `import русский.модуль` names a foreign file and fixing
  it means fixing that file, not the import line.
- **JS has its own units.** Positions there are UTF-16 code units; an emoji takes two.
  This module parses Python only.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          54de8940
code_cyrillic 8e793a16
-->
