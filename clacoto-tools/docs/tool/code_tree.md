# Code tree — parse facts: functions, calls, keys, exceptions, branches

> Turns a folder into code facts in one shape for every language: functions, their calls and whether
> the result is dropped, data keys, throws, returns, conditions, constants and class heritage. One
> tree-sitter parse, no model, no network.

Search: parse code into facts, tree sitter code facts, functions and calls per language, code structure facts, dropped check result, data key access

## 1. Purpose

Everything that reads code structurally — the dependency map (`code_deps.md`), smell detection
(`code_smell.md`), pattern detection (`code_pattern.md`) and the code-map page in the patterns
plugin — stands on one parse. `code_tree_facts` walks files and directories through tree-sitter
and returns facts in a single shape, so a consumer never knows which language a file was. A fact
is a dict with `file` and `line`: a diagram draws an arrow only if there is a code line behind it.

## 2. Commands

```bash
python3 -m clacoto_tools.code_.code_tree processors/App
python3 -m clacoto_tools.code_.code_tree a/ b/
```

The CLI prints the facts as JSON (the default root is `.`). From Python:

```python
from clacoto_tools.code_.code_tree import code_tree_facts, code_tree_parse, code_tree_lang

facts = code_tree_facts(['src/'])   # {'funcs', 'consts', 'classes', 'files', 'paths', 'langs'}
lang = code_tree_lang('src/App/Service.php')   # 'php'; '' — not a supported extension
tree, source = code_tree_parse('src/App/Service.php', 'php')  # one file's tree and its bytes
```

## 3. How it works

### 3.1 One language line in `CODE_TREE_LANGS`

Parsing is tree-sitter (`tree_sitter_language_pack`, grammars for hundreds of languages); the
language only sets its `CODE_TREE_LANGS` line: which tree node types mean "function", "call",
"exception", "branch", "key access", "assignment", "fallback" (`??`, `or`, `||`) and "guard".
One language is one line in the table; a new language changes that line, and every consumer
above sees the same facts. The parse is lazy: the module imports without `tree_sitter`, the first
call to `code_tree_parse` imports the pack. `code_tree_parse` is the single parse entry for one
file — the tree and its source bytes, one grammar and no second parser; the dependency map walks
the same PHP tree for its edges.

### 3.2 The fact shape

`code_tree_facts(paths)` returns:

| Key | What it holds |
|---|---|
| `funcs` | functions: `id`, `name`, `cls` (enclosing class), `ns` (file namespace), `outer` (enclosing function, empty for top-level), `file`, `line`, `public`, `returns`, `params`, `events` |
| `events` | one entry per action inside a function: `kind` `call`/`new`/`key`/`throw`/`ret`/`catch`, `line`, `conds` (the conditions enclosing it) and kind-specific fields |
| `consts` | `{'Class::NAME' \| 'Class.NAME' \| 'NAME': value}` — class/module constant declarations |
| `classes` | `{class name: [parents, …]}` — heritage from `extends` / class-parent lists |
| `files` / `paths` | how many files were walked and their paths; unknown extensions are skipped |
| `langs` | the languages actually parsed |

The event rules are the ones the consumers rely on:

- **A dropped call.** An expression statement whose call result goes nowhere (`stmt`) marks the
  `drop` finding of the code map: a `bool`-returning check called as a statement is thrown away.
- **A key.** `x['k']` is a key access; `x.get('k')` is a protected read, but not for a client
  (`requests.get('https://…')` is a trip outward). A write `$x['a']['b'] = …` writes both keys
  and does not read `a`; an index variable (`x[i]`) is not a key.
- **Conditions.** `else`, `elif` and `case` are each their own condition, so an event's `conds`
  say exactly which branch it stands in.
- **Calls by name.** A call records the receiver name as written; resolution to a class happens in
  the consumer, by name and strictly (same file, then same namespace, then ancestors).

### 3.3 What does not live here

`code_tree` only parses. Whether a call is an entry point, whether a key read is `unsafe`
(input data without a guard), whether an exception `escapes` the framework — that is the
code-map model and checks in the patterns plugin. Pattern signs, smell thresholds and dependency
edges are likewise built on these facts, in their own modules. Nothing here calls a model.

## 4. Known problems

- **Call resolution is by name, without types.** A call through an interface or factory
  (`$factory->create()->x()`) is not resolved by the parse alone; a receiver that is itself a call
  likewise does not name a class. Consumers that resolve by name take the first match in the
  file, then the namespace, then ancestors.
- **No file per class.** The parse stores no file for a class name, so a duplicate class
  name resolves to the earliest declaration in walk order, and its region ends at the next
  declaration.
- **An unparsed file is silent.** Unknown extensions are skipped quietly; a file whose grammar
  fails to load raises at parse time, not at import time.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          52c4960f
code_tree     e8ecba7b  unverified
-->
