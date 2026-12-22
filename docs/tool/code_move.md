# Code Move — move a definition whole and check the order of pieces

> `code_move` moves a top-level definition with its decorators, body and header comment,
> then shows the names the destination lacks. `code_order` answers where each piece first
> appears in a file and whether the pieces follow the required order.

Search: move a function to another file, reorder definitions in a file, where a piece first appears, check pieces follow a required order

## 1. What it is for

Moving a definition by hand is a cut by line index with a seam of empty lines; the site's
condition went out together with the docstring, the seams were fixed on the second pass.
`code_move` takes the definition whole — decorators, body, and the header comment above it
without a blank line — places it with exactly two blank lines between definitions, and
reports `needs`: names the moved block reads in the source but the destination lacks, so
they become parameters or travel along.

`code_order` is for places where line order is a subject truth, not taste: a queue the
worker takes top to bottom, a panel that shows views in the worker's order. It checks
appearance in the source, not the program's work.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.code_.code_move path.py name --to dest.py --before other
PYTHONPATH=src:. python3 -m clacoto.code_.code_move path.py name --after other --apply

PYTHONPATH=src:. python3 -m clacoto.code_.code_order page.py --then 'first literal' --then 'second'
```

`code_move` prints a diff by default; `--apply` writes. `--to` is optional (the same file
when empty); exactly one of `--before` and `--after` is required. `code_order` exits 2
when the order does not match or a piece is missing; otherwise it prints where each piece
stands.

## 3. How it works

`code_move` parses the file, takes the top-level `def`, class or constant with its
decorators and the continuous `#` comment block above it, cuts it out leaving exactly two
blank lines at the seam, and inserts it at the destination pointer. The destination header
is not cut apart. It reports `{name, origin, dest, needs, added_imports, before, files}`.

`code_order` seeks each piece as text and records the **first** occurrence, then checks
that the first occurrences go in the given order. `--then` is repeated for each piece in
"earlier — later" order.

## 4. Known problems

- **`code_move` does not decide whether to move.** A move changes reading order and
  sometimes behaviour; that is a human decision, like `code_lint --fix`. It also does not
  merge twins into a pattern — that is `code_twin`.
- **A missing name, no pointer, two pointers, or a missing destination pointer raise** a
  `RuntimeError`; the CLI reports the reason.
- **`code_order` seeks by text.** If the literal stands in a docstring above the assembly
  place, the first occurrence is the docstring, and the order is then checked by that
  place, not by the whole module.
- **`needs` are candidates, not an automatic fix**: pass them as parameters or carry them
  along.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          2811569c
code_move     970bee77  unverified
code_order    0e19f61c  unverified
-->
