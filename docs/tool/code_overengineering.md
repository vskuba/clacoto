# Tool overengineering — wrapping that outlived its reason

> `src/clacoto/code_/code_overengineering.py` (+ `code_overengineering_php.py` for PHP): parses
> `.py` with a tree, `.php` — nikic/php-parser from the project's vendor, and looks for exact signs
> of overcomplication that edits left behind: renaming wrappers, options without
> a user, abstractions over a single case, a class for one call.

    PYTHONPATH=.clacoto/core python3 -m clacoto.code_.code_overengineering .clacoto      # the whole tools directory
    PYTHONPATH=.clacoto/core python3 -m clacoto.code_.code_overengineering a.py b.py     # a batch of files
    PYTHONPATH=.clacoto/core python3 -m clacoto.code_.code_overengineering .clacoto --root .  # where to look for descendants

The exit code — the number of finds (0 — clean). The rule it guards — `code_rules.md` §4.5.

## 1. Why

New code is rarely written "for growth" — **edits** make it overcomplicated. There were three
implementations, two were removed, and the abstraction stayed; nobody turns on the second mode anymore, but the
parameter and the branch under it live on; a function was renamed, and the old name stayed as a wrapper.
Each such trace looks part of the device, and a reader builds a reasoning on it.

Therefore the tool looks at the **whole file, not the diff**, and is useful two ways:
an audit of a legacy directory and point 8 of the revision gate (`claude_hook_gate_code_review`), which
calls it over the batch's edited files.

## 2. Signs

| kind | what was found |
|------|-------------|
| `passthrough` | a function only passes its parameters to another, in order and with no value of its own |
| `fixed_param` | a **private** function's parameter with a default, and the calls in the file do not change it — or all pass one literal |
| `single_impl` | an abstract class (ABC / Protocol / methods of `...` and `raise NotImplementedError`) with ≤1 descendant under the root |
| `class_as_function` | a class with no bases, made of `__init__` and one method |

Measurement over all of `clacoto`: 28 candidates in 1.5 s.

## 3. ⚠⚠ What is deliberately **not** a find

Each exception — a false find from the first pass over the layer:

* **dunder methods** (`__aexit__` → the nested object) — a protocol, not a second name;
* **a public function handing its work to its private one** — the module's door per §4.3;
* **the `None` default** (`_cli(argv=None)`) — a substitution point for tests, and the tests are in another
  file, and "calls in the file" do not see them;
* **"all pass the same one" by a variable** (`_face(det_size)` three times) — one name, different
  values; only a literal is judged;
* **a class of nothing but `pass`** — a deliberate null-object (a silent logger), not an abstraction.

## 4. ⚠⚠ Public parameters are not judged

`fixed_param` looks only at private functions: their callers live in the same file, and
the conclusion is exact. A public function of the common layer is called by projects — "nobody passes it here"
means nothing (the same reason as `code_dead --private`).

## 5. PHP

The facts are extracted by `code_overengineering_php_dump.php` in one `php` run over all files,
the rules are judged by Python — one dictionary of signs for two languages.

* **The parser is from the project's vendor** (`nikic/php-parser` is installed by psalm/phpunit), without the
  composer autoloader: the project's autoload checks the platform and falls on the host's
  PHP of another version. To hint the path — `CODE_OVERENGINEERING_PHP_VENDOR`. No `php` or
  no parser — a `skipped` line in the report, not a silent "clean".
* **`class_as_function` is off**: in Symfony any service is a constructor and one method.
* **Not a find** (the noise of the first pass over acme-payment-gateway, 226 → 147): methods
  of the SPL protocols (`current`, `offsetGet`, …), factory methods `createX(): new X(...)`,
  framework entries — PHP attributes and `@Rest\Route`/`@Route` in the docblock.
* **⚠⚠ Implementations are counted by "file + class" pairs, not by names**: each provider has
  its own `ApiManager`, and by names 95 implementations of `AbstractApiManager` collapsed into one.
  An interface whose only implementation is an abstract class with its own children is not
  a find (counted transitively).
* An interface with one implementation in Symfony is often kept for `createMock(XInterface::class)` —
  a candidate, not a sentence; if you keep it — the reason into the docblock.

Measurement on acme-payment-gateway (2828 files): 3.6 s.

## 6. Pitfalls

1. **Descendants are searched by text** (`class X(...Base...)`) across the root: registration through
   a registry, `type()` or a config will fool the search. In the common layer projects inherit the
   abstraction — "no descendants" there means "none here".
2. **The judging itself does not count**: "an extra layer", "a flag that never changes",
   a fallback for a removed mode — without context there are more false finds than true ones, and a
   false "simplify" gets executed. The gate's point 8 states this half in words.
3. **`.py` and `.php`**: for JS the signs are the same (§4.5), the one who edited looks.
4. If you deliberately leave a find (a foreign format, a known second case) — the reason into the
   docstring, otherwise the next revisor will remove it.