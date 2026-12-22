# Code Overengineering — wrapping that outlived its reason

> Parses Python with a tree and PHP with `nikic/php-parser`, then looks for exact signs
> edits left behind: renaming wrappers, options without a user, an abstraction over one case.

Search: overengineering signs in code, wrappers that outlived their reason, options nobody uses, class for one call, scaffolding audit

## 1. What it is for

New code is rarely written "for growth" — edits make it overcomplicated. Three
implementations become two, but the abstraction stays; the second mode is never enabled,
but the parameter and its branch live on; a function is renamed and the old name stays as
a wrapper. Each trace looks like part of the device.

The tool looks at the **whole file, not the diff**. It is useful two ways: an audit of a
legacy directory, and point 8 of the code-review gate, which calls it over the edited
files. The rule it guards is [code structure](../rule/code_structure.md), § 6.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.code_.code_overengineering .            # the whole tree
PYTHONPATH=src:. python3 -m clacoto.code_.code_overengineering a.py b.py   # a batch of files
PYTHONPATH=src:. python3 -m clacoto.code_.code_overengineering . --root .  # where to look for heirs
```

The exit code is the number of finds (0 — clean). PHP files in the tree are taken by
themselves; the PHP pass is `code_overengineering_php` and the parser is the project's
`nikic/php-parser` from its vendor directory.
`CODE_OVERENGINEERING_PHP_VENDOR` points at a vendor path when the autoloader cannot.

## 3. How it works

| Kind | What was found |
|------|----------------|
| `passthrough` | a function only passes its parameters to another, in order and with no value of its own |
| `fixed_param` | a **private** function's parameter with a default, and the calls in the file do not change it — or all pass one literal |
| `single_impl` | an abstract class (ABC / Protocol / methods of `...` and `raise NotImplementedError`) with at most one descendant under the root |
| `class_as_function` | a class with no bases, made of `__init__` and one method |

Deliberately **not** a find: dunder methods (a protocol, not a second name); a public
function handing its work to its private one (the module's door); the `None` default
(`_cli(argv=None)`, a substitution point for tests in another file); "all pass the same
one" by a variable (only a literal is judged); a class of nothing but `pass` (a deliberate
null object).

`fixed_param` looks only at private functions: their callers live in the same file. A
public function of the shared layer is called by projects, so "nobody passes it here"
means nothing.

For PHP, the facts are extracted by `code_overengineering_php_dump.php` in one `php` run
over all files and judged by the same dictionary of signs. `class_as_function` is off
there (a Symfony service is a constructor and one method). Methods of SPL protocols,
factory methods `createX(): new X(...)`, framework entries and PHP attributes are not
finds. Implementations are counted by "file + class" pairs, not by names: providers that each
have a class of the same name would collapse into one. An interface whose only implementation
is an abstract class with children of its own is not a find.

## 4. Known problems

- **Descendants are searched by text** (`class X(...Base...)`) across the root: a registry,
  `type()` or config can fool the search. In the shared layer projects inherit the
  abstraction — "no descendants" there means "none here".
- **The judging itself does not count**: "a redundant layer", "a flag nobody flips", a
  fallback kept for a mode that no longer exists. Without context there are more false finds than true ones,
  and a false "simplify" gets executed. The gate states this half in words.
- **PHP without `php` or without the parser** prints a `skipped` line, not a silent
  "clean".
- **A PHP interface with one implementation** is often kept for `createMock(X::class)`: a
  candidate, not a sentence.
- **`.py` and `.php` only.** For JS the signs are the same; the one who edited looks.
- If you deliberately keep a find (a foreign format, a known second case), put the reason
  into the docstring, or the next revisor removes it.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          520679a2
code_overengineering 59cb022a  unverified
code_overengineering_php 6e7417eb  unverified
-->
