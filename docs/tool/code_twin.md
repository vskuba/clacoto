# Code Twin — identical bodies named in different words

> Parses definition bodies, normalizes argument and local names into slots, and groups the
> bodies that match by tree. A hint for the rule of three, not a ban.

Search: twin functions to merge, duplicate bodies by ast shape, identical code with renamed variables, candidates for one pattern

## 1. What it is for

The rule of three says three places doing the same thing are one pattern with a point of
difference. The auto-check in the rules compares `ast.dump` and catches only a literal
copy: bodies with replaced variable names differ, and "similar with two other words"
passes. Here arguments, local names and foreign names (settings constants, keys) get slots
by order of appearance, so wrappers that differ only by settings keys and a log word match
as a tree.

The output is a **hint**, not a ban. A deliberate duplicate lives on if its docstring
explains it; whether two matches are one thing or two different things (a false
generalization costs more than a duplicate) is a human decision.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.code_.code_twin .           # a file or a tree
PYTHONPATH=src:. python3 -m clacoto.code_.code_twin . --min 8   # fewer nodes — noise
```

`--min` is the node count of the body without the docstring; the default is 5. The exit
code is 0; the report is the list of groups. A missing path exits with the error text.

## 3. How it works

For each definition the body is parsed without its docstring, then names are normalized:
parameters and locals get slots by order of appearance, foreign names get their own table.
Groups of definitions with the same normalized tree are printed with `{file, line, name}`.
Bodies are compared without docstrings: the docstring explains, but does not distinguish.

## 4. Known problems

- **It is a hint.** Do not merge twins mechanically; read the bodies and decide whether
  the difference is a point of variation or two different things.
- **A file with a syntax error or an unreadable encoding is skipped silently.**
- **The threshold is a named number**, not a feeling: below `--min` nodes the match is
  noise. The same threshold is inherited from the auto-check of the rule.
- **Only Python**; other languages are judged by the one who edited.
- A deliberate duplicate needs the reason in its docstring, or the next reader removes it.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0279b416
code_twin     e9672925  unverified
-->
