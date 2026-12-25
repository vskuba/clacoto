# Code Change — moved lines and AST names as facts

> `code_change` tells which lines are really new or edited after a move, so the stop/look
> split does not punish a reorder. `code_dotted` reads an attribute chain as its dotted
> name. Both are libraries; the tools that use them have the commands.

Search: moved lines are not new, what actually changed after a reorder, dotted name of an ast node, ast attribute chain as text

## 1. What it is for

A `git diff` says a line is added wherever it appears on the `+` side, so a definition
that only changed place reads as a block of added lines. The stop/look split of the lint
and cyrillic checks needs a finer answer: which lines are really new or edited, and which
are the same text carried to a new spot.

`code_dotted` answers a smaller question both `code_lint` and the dependency walk needed:
what dotted name does an AST node spell (`sys.exit`, `self.store.save`).

## 2. Commands

Neither module has a CLI of its own. Run a tool that uses them:

```bash
PYTHONPATH=src:. python3 -m clacoto.code_.code_lint .        # stop/look by the move-aware map
PYTHONPATH=src:. python3 -m clacoto.code_.code_cyrillic .    # same split
PYTHONPATH=src:. python3 -m clacoto.clacoto.code_.code_deps . --layers  # boundary
PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_precheck .
```

From Python, `code_change_map(repo, base)` returns `{absolute file path: {'new',
'ranges', 'code_ranges'}}`; `code_change_stops(change, line)` says whether a finding at
that line owes the rule as `stop` — an absent change or a new file answers `stop`, and
`line` 0 asks whether the file has any changed range at all; `code_dotted_name(node)`
returns the dotted text.

## 3. How it works

A line passes as unchanged when either reading holds: **the line moved** — its exact text
was removed from the same file (a `SequenceMatcher` pairing between base and now); or
**the definition moved** — a function or class whose `ast.dump` with positions stripped is
identical to a same-named definition of the base revision. A definition that was edited
and moved fails both readings on its edited lines, and that edit is a change.

`ranges` keeps every edited line (the docstring rules judge by it); `code_ranges` also
drops docstring-only edits (the code rules judge by it). With `base` given, the map uses the same trio of
`git diff` calls as the departing-file selection: `base...HEAD`, `HEAD`, and the index;
without it, only `HEAD` and the index.
Untracked files are new: everything in them is a change. Without a single commit the
plans have nothing to compare, so every file in the index is new. Outside a repository the
map is `None`, and everything is fresh code.

`code_dotted_name` accepts a name-rooted attribute chain (`self.store.save`) or a bare
name; `f().x` and `a[0].b` end on a node that is not a name and answer empty.

## 4. Known problems

- **No CLI**: run `code_lint`, `code_cyrillic`, `code_deps` or `deploy_precheck`; the
  page of each tool says what its findings mean.
- **A file whose texts cannot be read** falls back to the raw hunk ranges.
- **`code_dotted_name` is a name walk, not an expression evaluator**: a call result or a
  subscript is not a name. A method chain rooted in a variable is a name; that is what
  callers match against.
- **Docstring-only edits are read differently by different rules** — use `ranges` or
  `code_ranges` deliberately, not interchangeably.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          bd03e3c6
code_change   8a888e1b
code_dotted   424cdb4e
-->
