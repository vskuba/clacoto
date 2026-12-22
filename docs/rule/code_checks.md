# Code Checks — the machine checks over the code rules

> One machine check covers the naming, order, Cyrillic, docstring and CLI rules — `code_lint`.
> `tool_typo` catches traces of a failed edit, and a whole-repo test guards Cyrillic in prose.
> The checks' output is empty except two hints; no list of "agreed exceptions" exists.

Search: automatic code checks, which check runs on code rules, code_lint fixes order, cyrillic prose allowlist

## 1. One machine check — `code_lint`

One machine check covers everything in the code rules — `code_lint`,
`cct code_.code_lint <dir>`; the validator's contract is [tool pattern](pattern_tool.md). The shell recipes in
[code checks shell](code_checks_shell.md) stay for a tree without the layer at hand.

`code_lint` checks the order of definitions and the `__main__` hook, the module docstring
and the `Search:` lines, Cyrillic in names and keys, the file and folder name grammar, the
public-function prefix, the trailing underscore on packages, the test file next to a
runnable tool, CLI `--help`, and env names against the one registry. A finding is `stop`
on new or changed code and `look` on existing debt. `--fix` moves privates below publics
and the hook to the end; a move that would break a definition-time reference is refused
with `manual: <reason>`.

## 2. Traces of a failed edit — `tool_typo`

A letter substituted from another alphabet, glued-together words, a repetition. It goes
before a commit together with the other checks:

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo
```

⚠ This does not check spelling and cannot: there is no dictionary. A clean output means "no
mechanical traces" — the boundaries and proofreading by a model are described in
[tool typo](../tool/tool_typo.md).

## 3. Cyrillic in prose — a whole-repo test

The same Cyrillic in **prose** — docstrings, comments, strings — is guarded not by a grep
but by the test `src/clacoto/tool_/tool_find_cyrillic_test.py`: a whole-repo scan against
the allowlist `tool_find_cyrillic_allow.txt`, where Cyrillic stays on purpose as data. The
test does not look at names — `tool_typo --cyrillic` above stays the name check.

## 4. Reading the output

**The checks' output must be empty** — except the two hinted ones: file groups for a
subfolder ([code folders](code_folders.md) §1.1) and functions with matching bodies
([code structure](code_structure.md) §3); there a line means "look here". What is found is
fixed as those files are edited ([code structure](code_structure.md) §8) — **no list of
"agreed exceptions" exists.**

## 5. Why

A rule that no machine checks drifts; one checker keeps the rules and the findings in one place.

## 6. Example

❌ A new public helper below private helpers and no `Search:` line.
✅ Run `cct code_.code_lint src`; fix the order with `--fix` and add the `Search:` line.
