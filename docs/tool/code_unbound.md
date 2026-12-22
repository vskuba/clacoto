# Code Unbound — a local read before its first assignment

> Parses function scopes, not lines: finds a name that is local in the function and is read
> before any branch proves it bound. Such code imports and passes review, then fails at run.

Search: variable read before assignment, name used before first binding, unboundlocalerror detection, local variable too early

## 1. What it is for

Python decides a name's fate across the whole function at once: assigned anywhere in the
body, the name is local **everywhere**, including the lines above the assignment.

```python
def collect(p):
    refs = pick(p, seed)          # UnboundLocalError: seed is not bound yet
    ...
    seed = p['seed'] or random()  # ...and it is bound a hundred lines below
```

`ast.parse`, `python3 -m py_compile` and importing the module are silent: the syntax is
whole. The free-name guard is silent too: `seed` is bound in the function, just lower in
the text. Tests are silent when the function goes outward and is not in the suite.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.code_.code_unbound .            # a file or a tree
PYTHONPATH=src:. python3 -m clacoto.code_.code_unbound . ; echo $?  # exit 1 — finds
```

Inside a project the layer lives under `.clacoto/core`, so point `PYTHONPATH` there.

## 3. How it works

What is parsed is not the text but the scopes. The tool stays silent where there is no
error: a comprehension has its own scope for its targets; a nested function or lambda runs
later; `global` lifts locality; function parameters are bound at entry; a `for` target is
bound by the loop itself. A name is bound by `=`, `for`, `with ... as`, `except ... as`,
`import`, `:=`, `def`, `class`, `match ... as` and augmented assignment — each form is
listed explicitly, because a missed form is a false alarm out of nothing.

Exact binding by branches: after an `if` without `else`, a name from the body is not
considered bound; after `if/else`, only what is bound in both branches. A branch that
always exits (`return`, `raise`, `continue`, `break`) requires nothing.

Five devices keep the parse silent on working code: `while chunk := f.read(...)` (the
condition runs at least once); the loop target lives in `st.target`; `try: x = ...
except: use(x)` (the name is usually raised before it falls); `while True: ... break`
(you can exit only through `break`, and before it they bind); and a name bound and read
under the same condition.

## 4. Known problems

- **A conditional binding inside a loop is not caught** — and that is the dearest case: a
  name bound in one branch inside the loop body. The body is walked with all its bindings
  at once, or a name bound at the body's end would read as an error on the next turn. A
  strict parse was tested and rejected by the number of false finds.
- **`del x` and reading after it** are not modelled.
- **One condition checked twice** is trusted if it did not change between the checks: a
  match of the condition's text counts as a sign of safety.
- **A read inside a comprehension is a real read.** It runs on the same line, so
  `[x for x in items if x > limit]` above `limit = 3` is a find. A comprehension has its
  own scope only for its **targets**.
- **A loop is not an exception; it is the most frequent case.** A read at the body's start
  and a binding at its end fails on the very first iteration. If the name is bound before
  the loop, there is no find.
- **A file that does not parse is reported as a `why` row on stderr and counts as a finding.**

<!-- docs_lint:synced — written by docs_lint, do not edit
page          01c87363
code_unbound  f838ea1d
-->
