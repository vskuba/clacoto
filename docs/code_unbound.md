# A variable read before assignment: `UnboundLocalError` before a run

> `code_unbound(tree)` answers the question no other parse asks: a name in a function is
> bound — but is it bound **by the moment** it is read. Such code parses, imports, passes
> review and falls only when execution reaches the line. The tool —
> `.clacoto/core/code_/code_unbound.py`, CLI:
> `python3 -m clacoto.code_.code_unbound <path>`; exit code 1 — there are finds.

## 1. Why nothing else sees it

Python decides a name's fate across the whole function at once: assigned anywhere in the body — the
name is local **everywhere**, including the lines above the assignment.

```python
def collect(p):
    refs = pick(p, seed)          # UnboundLocalError: seed is not bound yet
    ...
    seed = p['seed'] or random()  # ...and it gets bound a hundred lines below
```

- `ast.parse`, `python3 -m py_compile`, importing the module — silent: the syntax is whole;
- the free-name guard is silent: `seed` in the function **is bound**, just lower in
  the text, and it looks for names bound nowhere;
- tests are silent if the function goes outward (the farm, the network, the database) and is not in
  the suite.

The price in PersonaAI — run №745: the edit looked working, the slot caught fire, the farm
stood a while, the work fell with zero frames.

## 2. What it pays for exactness: scopes, not line numbers

⚠ **The tool must be silent where there is no error.** A false alarm is dearer than
a miss: it gets scrolled past together with a real find. Therefore what is parsed is not
the text, but the scopes:

| Case | Why it is not an alarm |
|--------|-------------------|
| `{k: v for k, v in x.items()}` | a comprehension has **its own scope**; `k` does not exist outside |
| `[max(t.height for t in r) for r in rows]` | the **nested** comprehension's target — also its own; a flat sieve here already lied |
| `def inner(): return later` above `later = 1` | the nested function will run **later** |
| `f = lambda: later` | the same |
| `global counter` | locality is lifted by the declaration |
| function parameters | bound by the entry, before any line |
| `for i in items: total += i` after `total = 0` | the first binding is above the first read |

Name is bound not only by `=`, and each form is listed explicitly: `for`,
`with ... as`, `except ... as`, `import`, `:=`, `def`, `class`, `match ... as`,
augmented assignment. A missed form is a false alarm out of
nothing.

A class body is a separate case: it runs **right away**, so reads from it are counted, and assignments in
it do not bind the outer function.

## 3. The second parse: exact binding by branches

`if c: x = 1` … `print(x)` is not caught by line order — the binding stands above
the read, you simply may not reach it. So "exact binding" is computed: after an `if` without `else` a name from the body is not
considered bound, after `if/else` — only what is bound in both branches. A branch that always
exits (`return`, `raise`, `continue`, `break`) requires nothing.

So that the parse stays silent on working code, four devices are accounted for — each gave
a false alarm on live files:

| device | why it is not an alarm |
|---|---|
| `while chunk := f.read(...)` | the loop condition runs at least once |
| `for i in items:` | the loop target lives in `st.target`, not in the body |
| `try: x = … except: use(x)` | the name is usually raised before where it falls |
| `while True:` … `break` | you can exit only through `break`, and before it they bind |
| `if ok: x = … ` … `… if ok else …` | bound and read under the SAME condition (`_under`) |

## 4. What the tool does NOT catch

- ⚠ **conditional binding INSIDE a loop** — and that is the dearest case: that is how
  run №805 fell (`cos_mid` bound in one branch inside the frame loop). The loop body is walked with all
  its bindings at once, otherwise a name bound at the body's end would read as an error on the next turn.
  A strict parse was tested and rejected by the number: **420 finds in `clacoto`, 186 in
  `src`**, almost all false;
- **`del x`** and rereading after it;
- **one condition checked twice**, if it changed between the checks:
  a match of the condition's text counts as a sign of safety.

## Pitfalls

- **A read inside a comprehension is a real read.** It runs the same
  line, so `[x for x in items if x > limit]` above `limit = 3` is a find, and a correct one. A comprehension has its own
  scope only for its **targets**.
- **A loop is not an exception, it is the most frequent case.** A read at the body's start and
  a binding at its end — `UnboundLocalError` on the very first iteration. If the name is raised before the loop,
  there is no find: the first binding is higher.