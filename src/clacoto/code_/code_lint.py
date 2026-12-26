"""The tool pattern validator: every mechanical rule a module must obey.

The pattern is documented in `docs/rule/pattern_tool.md`; this file checks it. The rules
live in one place because the checks live in one place: what no tool enforces drifts,
and `docs/rule/code_checks.md` §1 said so outright — its recipes were always
meant to move into a checker. This is that checker: it grew out of `code_def_order`
(order of definitions, `__main__` last — those rules and the safe `--fix` stayed
exactly as they were) and added the naming-shape rules that until now were shell
recipes or prose only.

## What is checked

* `public_after_private` / `main_not_last` — privates below publics, the `__main__`
  hook as the very last line (`docs/rule/code_layout.md` §2);
* `module_docstring` — a module docstring with a non-empty first line (docs/rule/code_docstring.md §1);
* `search_line` — a `Search:` line in the module docstring and in every public
  function's docstring (marker spelling is verified through `tool_catalog_search_typos`);
* `cyrillic` — names and keys in Latin only, by the `tool_typo_cyrillic` lane;
* `folder_word` — the file name continues the folder's object word;
* `function_prefix` — a public function starts with its file's prefix;
* `function_grammar` — `object[_object][_action]`: an action only at the end;
* `file_action` — a file's name carries objects only, never an action (docs/rule/code.md §2.1 rule 4);
* `package_dir` — the trailing underscore by `docs/rule/naming.md`;
* `test_file` — a runnable tool has `<module>_test.py` next to it;
* `cli_help` — a runnable tool has argparse/`--help` or a documented argv contract;
* `env_registry` — an env read names a variable the one registry (`config_.config_env`)
  does not declare (a resolvable name only; run-time keys and `*` families are left alone).

## The test profile

A test file (`*_test.py`, `test_*.py`, `conftest.py`, or a file under a `tests/` suite dir)
is not a tool: the naming/Search/CLI rules above stand down, and the test rules apply
(`docs/rule/pattern_test.md`):

* `test_shape` (T1) — `<module>_test.py` beside the module it tests, or in a `tests/` dir;
* `test_name` (T2) — a public test is named `test_<what>`, in Latin letters; a
  `@pytest.fixture` is glue and keeps its public name;
* `module_docstring` (T3) — the file says what it covers (no Search line is asked of a test);
* `test_docstring` (T4) — every `test_` function says what it catches;
* `test_network` (T5) — a network import pairs with a stub/guard (advisory);
* `test_duplicate` (T7) — one helper body copied across ≥3 test files (advisory);
* `test_assert` (T8) — a test asserts, raises, delegates to a local asserting helper, or
  documents itself `no-assert`;
* `test_clock` (T10) — a test does not decide by comparing a clock difference with a number;
* the order rules read the same in a test (public tests above, private helpers below),
  but their debt is **look** there — `--fix` moves it when the file is touched.

T9 (`--coverage`) reports public functions no test references by name — a hint, never a check.

## The hook profile

A module of a `hooks/` tree is a **hook** when the repo's `hooks/hooks.json` references it
(the `${CLAUDE_PLUGIN_ROOT}`/args resolution of the `plugin` and `hooks` prechecks, dispatch
groups included) or it carries a module-level `HOOK` card. Every other module under `hooks/`
— a shared shim, a helper, the plumbing — is an ordinary tool: the folder word, the function
prefix, the Search lines, the test file. A hook answers an **event**, and the naming/CLI rules
above change into the hook rules of `docs/rule/pattern_hook.md` (the registration/card decides, and
`--profile hook` forces the hook folder grammar over a tree):

* `hook_registry` — the module carries the `HOOK` card (`event`, `matcher`, `kind`, `budget_ms`);
* `hook_valve` — a gate names the env that mutes it, `CLAUDE_HOOK_<WHAT>_PASS`;
* `hook_name` — the name prefix says the kind the card says;
* `hook_func` — the module exposes `<file stem>(event: dict) -> dict`, which is what a dispatcher
  of one process per event can import and call;
* `hook_io` — `print`, the pipes and `sys.exit` live in the three-line `__main__` shim only;
* `hook_import` — the module top keeps to the standard library: a layer import goes inside the
  function, where it is paid only on the events that need it;
* `hook_root` — no `__file__` walking and no `sys.path`: the launcher lays the floors;
* `hook_budget` — a `budget_ms` above 1 s needs a `budget_why` in the card: a hook runs on
  every tool call, and a budget that dwarfs the measured time is a blind check, not a safe one;
* `test_file` — the test sits next to it, as everywhere.

The subject word of a hook name is `claude_hook_` (the base) or the plugin
manifest's own `claude_<name>_` — an extension names its hooks after itself.

The registration itself (`hooks.json` against the files, the event against the card, and every
hook **run** on a sample event) is a live matter — the `hooks` line of `deploy_precheck`.

## Levels: stop and look

New and changed code must satisfy every rule; the accumulated debt is advisory. A
finding is `stop` when its definition was added or its body changed against git HEAD
(and the base branch, when the caller passes one), or when the file is new; otherwise
it is `look`. The order rules and the Cyrillic lane stay `stop` everywhere in **tool**
files — they were enforced before this file existed; in a **test** file the order debt is
`look`. `--full` lists the whole debt.

## ⚠⚠ Why a tool and not `grep`

The recipe in the rules searches like this:

    grep -nP '^(async )?def [a-z]' | tail -1     # last public
    grep -nP '^(async )?def _'     | head -1     # first private

It answers the question crudely and misses three things **forever**:

* **classes and constants** — `class Foo` and `SOME_CONST` it does not see at all, though
  the rule covers them too: a public class after a private function reads just as badly;
* **methods inside a class** — `    def _helper` does not start at the beginning of the
  line, and the whole class is invisible to it;
* **the `__main__` hook not last** — the rule exists, and the price of breaking it is
  named right there: the CLI falls with `NameError` because the lower privates are not
  there yet, while the tests in the same process pass. The rules say outright that a
  machine check of this "does not see"; here — it does.

⚠ The `ast` parse looks at **the module body and the class bodies**, and leaves nested
functions alone: a closure inside a function is part of its machinery, and the order rule
does not apply to it.

## ⚠ The safe automatic fix

Search: lint the tool pattern, check function order automatically, check Search lines
and naming rules, validate a module against the tool pattern, move private definitions
below public ones, reorder defs in a file, put the __main__ hook last, autofix the
deploy order gate, lint test files, check the test pattern, coverage by name.
Documentation: code_lint

`--fix` (or `code_lint_fix(path)`) moves the offending top-level private definitions
below the last public one and the `__main__` hook to the very end. Each block travels
whole — with its leading comments, decorators and blank-line separation; the relative
order inside the moved group is kept, section headers stay with what they introduce.
Private constants are not moved: the rule lets them live in the header (code_layout.md §1). The fix
repairs the order rules only; a naming finding is a rename, and a rename is a human
decision.

⚠⚠ A move is refused (`manual: <reason>`, the file stays untouched) when a private is
needed at **definition time** of something that stays above it: a decorator, a default
argument, a base class, a module-level statement executed at import, `__all__`, a type
alias evaluated at import. Calls from function bodies are safe — by call time the whole
module is assembled. After a rewrite the file must still parse and pass the check;
otherwise it is reverted and reported.

`--fix --dry` shows a unified diff and writes nothing; `--check` (the default) only reports.

Usage:

    cct code_.code_lint <file|dir> [--json] [--full] [--fix [--dry]] [--profile layer|project]
    cct code_.code_lint <dir> --coverage      # T9: public functions no test names (a hint)
"""
import argparse
import ast
import datetime
import difflib
import io
import json
import keyword
import os
import re
import shlex
import sys
import tokenize
from functools import lru_cache
from pathlib import Path

# The file is also run by path (`python3 clacoto/code_/code_lint.py`).
# Then the file's own directory is first on the path, and `import code_` would find the
# module next to it instead of the package. Remove our own directory, put the root first.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto.code_.code_change import code_change_map, code_change_stops
from clacoto_tools.code_.code_dotted import code_dotted_name
from clacoto_tools.file_.file_walk import FILE_WALK_SKIP, file_walk
from clacoto.tool_.tool_catalog import TOOL_CATALOG_SEARCH_ROW, tool_catalog_search_typos
from clacoto.tool_.tool_typo import tool_typo_cyrillic
from clacoto_tools.config_.config_env import config_env_known
from clacoto.clacoto.clacoto_alias import (clacoto_alias_of, clacoto_alias_rows,
                                           clacoto_alias_sites_tree)

# What counts as a violation. ⚠ The words are short: they go into `--json` and are read
# by calling code, not only by a human. One `kind` word per rule, as `docs/rule/pattern_tool.md`
# lists them.
CODE_LINT_PUBLIC_LATE = 'public_after_private'
CODE_LINT_MAIN_LATE = 'main_not_last'
CODE_LINT_DOCSTRING = 'module_docstring'
CODE_LINT_SEARCH = 'search_line'
CODE_LINT_CYRILLIC = 'cyrillic'
CODE_LINT_FOLDER_WORD = 'folder_word'
CODE_LINT_PREFIX = 'function_prefix'
CODE_LINT_GRAMMAR = 'function_grammar'
CODE_LINT_FILE_ACTION = 'file_action'
CODE_LINT_PACKAGE_DIR = 'package_dir'
CODE_LINT_TEST = 'test_file'
CODE_LINT_CLI = 'cli_help'
CODE_LINT_ENV = 'env_registry'
CODE_LINT_ALIAS_USE = 'alias_use'                  # a reference to a registered deprecated old name
CODE_LINT_ALIAS_REGISTRATION = 'alias_registration'  # an alias site with no registry row

# The alias-registration completeness check is the layer's own: only a file of the layer checkout
# can register into clacoto/clacoto_alias.py, so only there does an unregistered site stop. The
# layer root is the ancestor holding the registry file itself; a project or an extension has no
# such ancestor and the rule is silent there. `alias_use` — a USE of a registered old name — is
# not scoped: it stays everywhere.
CODE_LINT_ALIAS_LAYER_MARKER = ('src', 'clacoto', 'clacoto', 'clacoto_alias.py')

# The severity knob: a kind named here becomes `stop` in **every** file, touched or not —
# the old debt turns into a wall. `search_line` is the first candidate: a missing `Search:`
# line makes a tool unfindable. The five repos paid that debt on 18.12, so `search_line` is
# named here: every missing `Search:` line stops the deploy, in a touched file or not.
CODE_LINT_STOP_ALWAYS: frozenset = frozenset({CODE_LINT_SEARCH})

# The test profile: rules over `*_test.py` (and `conftest.py`, and a `tests/` suite dir).
# A test file is not a tool — the naming/Search/CLI rules above do not apply to it; these
# do (`docs/rule/pattern_test.md`). The order rules apply to tests too, but
# their debt is advisory there (see `_lint_file`).
CODE_LINT_TEST_SHAPE = 'test_shape'          # T1: <module>_test.py beside the module, or tests/
CODE_LINT_TEST_NAME = 'test_name'            # T2: a public test is named test_<what>, in Latin
CODE_LINT_TEST_DOCSTRING = 'test_docstring'  # T4: every test_ function says what it catches
CODE_LINT_TEST_NETWORK = 'test_network'      # T5: a network import pairs with a stub/guard
CODE_LINT_TEST_DUPLICATE = 'test_duplicate'  # T7: one helper body copied across >=3 test files
CODE_LINT_TEST_ASSERT = 'test_assert'        # T8: a test asserts, or raises, or is marked no-assert
CODE_LINT_TEST_MODEL = 'test_model_import'   # T6: a real-model lib import needs the opt-in marker
CODE_LINT_TEST_CLOCK = 'test_clock'          # T10: a test must not decide by a clock comparison

# The test-profile kinds (T3 reuses CODE_LINT_DOCSTRING; order reuses the two order kinds).
CODE_LINT_TEST_KINDS = (CODE_LINT_TEST_SHAPE, CODE_LINT_TEST_NAME, CODE_LINT_TEST_DOCSTRING,
                        CODE_LINT_TEST_NETWORK, CODE_LINT_TEST_DUPLICATE, CODE_LINT_TEST_ASSERT,
                        CODE_LINT_TEST_MODEL, CODE_LINT_TEST_CLOCK)

# The hook profile: rules over a hook module of a `hooks/` or `hook_/` tree — the layer's `claude_hook/` and
# a plugin's `claude_<name>/` (`docs/rule/pattern_hook.md`). A hook is not a tool: it answers an event,
# not a command line, so `cli_help` stands down there and these rules take its place. The shape
# is fixed now because the next step — one dispatcher process per event, importing every hook of
# that event — can only call a function.
CODE_LINT_HOOK_SHAPE = 'hook_registry'    # no `HOOK` card, or a card with a key nobody reads
CODE_LINT_HOOK_VALVE = 'hook_valve'       # a gate with no valve, or a valve named another way
CODE_LINT_HOOK_NAME = 'hook_name'         # the name prefix says another kind than the card does
CODE_LINT_HOOK_FUNC = 'hook_func'         # no `<stem>(event)` — nothing to import and call
CODE_LINT_HOOK_IO = 'hook_io'             # stdin/stdout/exit outside the `__main__` shim
CODE_LINT_HOOK_IMPORT = 'hook_import'     # a heavy import at module top — paid in every process
CODE_LINT_HOOK_ROOT = 'hook_root'         # the hook finds the layer or the project itself
CODE_LINT_HOOK_BUDGET = 'hook_budget'     # a `budget_ms` above a second with nothing to justify it

CODE_LINT_HOOK_KINDS = (CODE_LINT_HOOK_SHAPE, CODE_LINT_HOOK_VALVE, CODE_LINT_HOOK_NAME,
                        CODE_LINT_HOOK_FUNC, CODE_LINT_HOOK_IO, CODE_LINT_HOOK_IMPORT,
                        CODE_LINT_HOOK_ROOT, CODE_LINT_HOOK_BUDGET)

# The keys of the card: four of every hook, `valve` of a gate only, `budget_why` of a budget
# above CODE_LINT_HOOK_BUDGET_CEILING only. `budget_ms` is what the hook may take — the live
# check (`deploy_hooks`) runs the hook and measures it against the card.
CODE_LINT_HOOK_CARD = ('event', 'matcher', 'kind', 'budget_ms', 'valve', 'budget_why')

# The share of a turn's patience one hook may claim without a word of excuse: a hook is paid on
# every tool call, so a second is already a lot — past it the card owes a `budget_why`.
CODE_LINT_HOOK_BUDGET_CEILING = 1000
CODE_LINT_HOOK_WAYS = ('gate', 'show')    # may stop the call / only says something

# The events a hook may stand at — the same list `hooks.json` is written with.
CODE_LINT_HOOK_EVENTS = ('PreToolUse', 'PostToolUse', 'UserPromptSubmit', 'Notification',
                         'Stop', 'SubagentStop', 'SessionStart', 'SessionEnd', 'PreCompact')

# The role folders below a hook subject. `rule/naming.md` says nothing about these names on
# purpose: a hook folder is not an importable project package. The subject folders themselves
# come from the name prefixes (`_hook_prefixes`): the base ones and the plugin manifest's own.
CODE_LINT_HOOK_ROLES = ('gate', 'hook')
CODE_LINT_HOOK_HOME = 'hook_'              # the package folder every hook of a package stands in

# The hook-name prefixes every tree allows: the base layer's subject.
# An extension adds its own through the plugin manifest name (`_hook_prefixes`).
CODE_LINT_HOOK_BASE_PREFIXES = ('claude_hook_',)

# Files of a hook tree that are never hooks: the plumbing the hooks call. ⚠ A new plumbing file
# goes here, not under the shape rules — plumbing is allowed what a hook is not: to lay the path,
# to read the pipe, to choose the exit code. Every other helper qualifies on its own: a module
# the wiring does not reference and that carries no `HOOK` card is an ordinary tool.
# `claude_hook_dispatch.py` earns its place by standing retired: it is a notice for stale
# settings entries, not a check anyone may register.
CODE_LINT_HOOK_PLUMBING = ('claude_hook.py', 'claude_hook_dispatch.py', 'claude_hook_policy.py')

# What a hook module must not touch outside its `__main__` shim: the shim is one process's worth
# of CLI, and the dispatcher is going to own those moves later.
CODE_LINT_HOOK_IO_NAMES = ('print', 'exit', 'quit', 'sys.exit', 'sys.stdin', 'sys.stdout',
                           'sys.stderr', 'os._exit')

# The core dispatcher module: its tables are the registration of every event, read through
# `ast` — a registry argument like `Stop` names the dispatcher. The wiring readers below live
# here, on the `code_` floor: the hook profile judges by them, and the deploy checks import
# them (`deploy_` stands above `code_`, the arrow points down — `docs/rule/ecosystem.md` §1.1).
CODE_LINT_CORE_DISPATCH = ('src', 'clacoto', 'clacoto', 'clacoto_hook.py')
# The variable a hooks.json command substitutes with the plugin's own install directory.
CODE_LINT_PLUGIN_ROOT_VAR = '${CLAUDE_PLUGIN_ROOT}'
# File extensions a bare hook argument is treated as a path with (a bare group name is not a path).
CODE_LINT_PLUGIN_PATH_EXTS = ('.py', '.sh', '.js', '.mjs', '.ts')

# T5: libraries that reach outward. Importing one is fine when the file also stubs it;
# the finding is advisory — a lib imported only for its exception classes is legitimate.
CODE_LINT_NETWORK_LIBS = frozenset({
    'requests', 'httpx', 'urllib', 'urllib3', 'socket', 'paramiko', 'pymysql',
    'aiohttp', 'websockets',
})
# T6: libraries that load a real model. A test imports one directly only for an explicit quality
# bench, marked `clacoto_real_encoder`; otherwise it uses the `fake_encoder` fixture (the isolation
# plugin forbids a real model in tests). A top-level import without the marker is a stop.
CODE_LINT_MODEL_LIBS = frozenset({'onnxruntime', 'transformers', 'sentence_transformers'})
# A file that names any of these is taken to stub its outward calls (heuristic, LOOK only).
CODE_LINT_STUB_WORDS = ('monkeypatch', 'http_mock_guard', 'fixture', 'mock', 'stub',
                        'fake', 'patch')

# The rules whose findings keep the old, always-blocking behaviour. Everything else the
# validator added is `stop` only for new and changed code, `look` for the debt.
CODE_LINT_ORDER_KINDS = (CODE_LINT_PUBLIC_LATE, CODE_LINT_MAIN_LATE, CODE_LINT_CYRILLIC)
CODE_LINT_STOP = 'stop'
CODE_LINT_LOOK = 'look'

# Directories we never look into: foreign code and build traces. `tests/` is NOT skipped:
# the test profile lint its suite files (T1 blesses that placement); `_is_tool` keeps the
# tool rules off them, and `_package_checks` does not judge a suite dir as a package.
CODE_LINT_SKIP = ('__pycache__', '.venv', 'venv', 'node_modules', '.git',
                  'migrations')

# The branches the lint walk cuts: its own names above plus the shared service branches
# of `file_walk` (`build`, `dist`, the caches). A lint over a repository counts one tree —
# a build copy or a dot-directory checkout under the root would count the same files a
# second time, and the debt ratchet would hold the doubled numbers.
CODE_LINT_WALK_SKIP = CODE_LINT_SKIP + FILE_WALK_SKIP

# Names that are not tools however they are spelled: pytest's glue. The naming rules do
# not apply to them (the order rules do).
CODE_LINT_GLUE = ('conftest.py', 'sitecustomize.py', 'setup.py')

# Action words — verbs a name may carry only at the END of a function name, and never
# in a file name (`docs/rule/code.md` §2.1). ⚠ A heuristic list, deliberately narrow:
# words that read as a subject as often as a verb (`record`, `query`, `watch`, `mask`)
# are NOT here — the file-name rule would fire on `circleci_watch.py` (the recording of
# circleci) as loudly as on a real action, and a check that errs is a check that gets
# switched off. `rule/code.md` §2.1 rule 4 keeps those words a human decision.
CODE_LINT_ACTIONS = frozenset({
    'add', 'build', 'check', 'clean', 'close', 'collect', 'compare', 'convert',
    'copy', 'create', 'delete', 'dump', 'export', 'find', 'fix', 'get', 'import',
    'install', 'list', 'load', 'make', 'move', 'open', 'ping', 'print', 'probe',
    'pull', 'push', 'read', 'remove', 'rename', 'run', 'save', 'scan', 'search',
    'send', 'set', 'setup', 'show', 'strip', 'sync', 'tail', 'test', 'update',
    'upgrade', 'wait', 'write',
})

# A trailing word that qualifies the action instead of naming a new object (`docs/rule/code.md` §2.1 rule 6):
# `fact_collection_remove_by()` — `by` belongs to `remove`, it is not the next object.
CODE_LINT_QUALIFIERS = frozenset({'all', 'by', 'now', 'once', 'with'})

# One human sentence per `kind` — the report says what to do, not only what is named.
CODE_LINT_HINTS = {
    CODE_LINT_DOCSTRING: 'module docstring with a first-line summary is missing',
    CODE_LINT_SEARCH: 'a docstring needs a `Search:` line (the phrases people ask with)',
    CODE_LINT_CYRILLIC: 'Cyrillic in code — Latin only by docs/rule/code_latin.md §1',
    CODE_LINT_FOLDER_WORD: 'the file name must continue the folder word',
    CODE_LINT_PREFIX: 'a public function must start with the file prefix',
    CODE_LINT_GRAMMAR: 'an action stands before an object — objects first, the action '
                       'at the end',
    CODE_LINT_FILE_ACTION: 'a file name carries objects only — the action belongs to '
                           'the function name (rename it when you edit the file)',
    CODE_LINT_PACKAGE_DIR: 'package directory naming violates docs/rule/naming.md',
    CODE_LINT_TEST: 'no `<module>_test.py` next to the tool',
    CODE_LINT_CLI: 'a runnable module needs argparse (so `--help` works) or a '
                   'documented argv contract',
    CODE_LINT_ENV: 'the env variable is not declared in the registry — add it to '
                   'config_/config_env.py (name, purpose, default, secret, owner), or, for a '
                   'path-plugged extension repo, to its .clacoto/env.json (docs/rule/extension_declarations.md` §1)',
    CODE_LINT_ALIAS_USE: 'this names a deprecated alias — use the live name the registry points '
                         'to (clacoto/clacoto_alias.py, `--of <old>`); a row past its '
                         'remove_after is a wall',
    CODE_LINT_ALIAS_REGISTRATION: 'an alias site (old = new rebind, re-export shim, import … as '
                                  'old) has no registry row — register it in '
                                  'clacoto/clacoto_alias.py (or config_env.replaces for an env)',
    CODE_LINT_TEST_SHAPE: 'a test file is `<module>_test.py` beside the module it tests, '
                          'or lives in a `tests/` suite dir',
    CODE_LINT_TEST_NAME: 'a public test is named `test_<what>` in Latin letters; a helper '
                         'that is not a test becomes private `_`',
    CODE_LINT_TEST_DOCSTRING: 'a test function needs a one-line docstring saying what it catches',
    CODE_LINT_TEST_NETWORK: 'a network library is imported with no stub/guard in the file — '
                            'stub the outward call (docs/rule/testing_isolation.md §2)',
    CODE_LINT_TEST_MODEL: 'a real-model library is imported in a test — use the fake_encoder '
                          'fixture, or mark the file clacoto_real_encoder for an explicit quality '
                          'bench (docs/rule/testing_model.md §1)',
    CODE_LINT_TEST_DUPLICATE: 'this helper body is copied across several test files — a shared '
                              'fixture in the family conftest.py would hold it once',
    CODE_LINT_TEST_ASSERT: 'a test asserts something or uses pytest.raises; a documented '
                           'no-raise test carries a `no-assert` note in its docstring',
    CODE_LINT_TEST_CLOCK: 'a test comparison must not decide by the clock — one side is a '
                          'time difference and the other a number; assert the behaviour instead '
                          '(docs/rule/pattern_test.md §5)',
    CODE_LINT_HOOK_SHAPE: 'the module needs a `HOOK` card — `event`, `matcher`, `kind`, '
                          '`budget_ms` (docs/rule/pattern_hook.md)',
    CODE_LINT_HOOK_VALVE: 'a gate needs a `valve` in the card — the env that mutes this one '
                          'gate: `CLAUDE_HOOK_<WHAT>_PASS` (the old `CLAUDE_GATE_<WHAT>_PASS` '
                          'spelling still answers, for add-ons)',
    CODE_LINT_HOOK_NAME: 'the name prefix says another kind than the card does: '
                         'an extension `claude_<name>_gate_*` is a gate, '
                         'the card `kind` says the rest — a core hook carries no kind in its name',
    CODE_LINT_HOOK_FUNC: 'a hook is a function `<file stem>(event: dict) -> dict` — the '
                         'dispatcher imports it, it does not run it as a script',
    CODE_LINT_HOOK_IO: 'print/stdin/stdout/exit belong to the three-line `__main__` shim, '
                       'not to the hook — what the hook has to say goes into the object it returns',
    CODE_LINT_HOOK_IMPORT: 'a heavy import goes inside the function: at module top the '
                           'dispatcher pays it in every process it starts',
    CODE_LINT_HOOK_ROOT: 'a hook does not look for the layer itself — the launcher lays the '
                         'floors with `PYTHONPATH`, the project root is `clacoto_tools.config_.config_root`',
    CODE_LINT_HOOK_BUDGET: 'a hook runs on every tool call; justify a budget over 1 s in the '
                           '`HOOK` card with a `budget_why` key (docs/rule/pattern_hook.md)',
}

def code_lint(root: str, profile: str = None, cyrillic: bool = True,
              base: str = None) -> list:
    """
    Find tool-pattern violations in a file or a tree.

    Search: check a module against the tool pattern; validate tool naming and docstrings;
    lint a file before writing it; find which pattern rule this file breaks;
    lint findings severity stop, stop versus look findings of the linter.

    Args:
        root: a path to a `.py` or to a directory — then the tree is walked.
        profile: `layer` or `project`; empty — picked from the path. The profiles differ
            in the directory-naming rule only (`docs/rule/naming.md`); every other
            rule is the same in both trees. A test file (`*_test.py`, `test_*.py`,
            `conftest.py`, or under a `tests/` dir) is routed to the **test profile**
            regardless of this choice — the tool naming/Search/CLI rules do not apply
            to it (`docs/rule/pattern_test.md`).
        cyrillic: run the `tool_typo_cyrillic` lane; wiring points that already run it
            as their own check pass False, so a finding is not reported twice.
        base: git ref the changedness is measured against, in addition to HEAD
            (`origin/master` in deploy: committed-but-not-pushed is departing too).

    Returns:
        A list of findings `{'file', 'line', 'name', 'kind', 'level', 'what', 'scope'}`;
        the order rules keep their extra fields (`after`, `after_line`). `level` is
        `stop` (block) or `look` (advisory debt): a new-rule finding is `stop` only
        when its definition was added or changed, or the file is new.

    ⚠ An empty list means "no violations", not "the file was not read": an unreadable
    file gives `RuntimeError`, so a typo in the path does not look like cleanliness.
    Outside a git repository everything counts as new code — the findings are `stop`.

    Raises:
        RuntimeError: the path does not exist.
    """
    spot = Path(root)
    prof = profile or _profile_of(spot)
    changes = code_change_map(spot, base)

    out = []

    typos = {}

    for one in tool_catalog_search_typos(str(spot)):
        file = str(spot) if one['where'] in ('', '.') else str(spot / one['where'])
        typos.setdefault(str(Path(file).resolve()), set()).add(one['line'])
        out.append(_at(file, one['line'], one['text'][:40], CODE_LINT_SEARCH, changes,
                       CODE_LINT_HINTS[CODE_LINT_SEARCH]
                       + ' — the marker is misspelled, the search will not index it',
                       docstring=True))

    for one in _files_of(spot):
        out.extend(_lint_file(one, spot, changes, cyrillic,
                              typos.get(str(one.resolve()), set())))

    out.extend(_package_checks(spot, prof, changes))

    if spot.is_dir():
        out.extend(_test_duplicate_checks(spot))

    return out


def code_lint_format(found: list, full: bool = False) -> str:
    """
    A report in words. Empty findings — the pattern is respected.

    Search: print the lint report; format code_lint findings for a human.

    Args:
        found: findings from `code_lint`.
        full: list the whole debt too; otherwise advisory findings stay a count only.

    ⚠ By default **one order line per file**: a file usually has as many order
    violations as there are public definitions below a private one, and a list of twenty
    lines says exactly what the first of them says — "something to move here".
    """
    if not found:
        return 'pattern is correct'

    lines, seen, order_seen = [], set(), set()
    # ⚠ `level` is read with a default: hand-made finding rows (test fixtures, old
    # callers) predate levels, and a row without one is as old as the always-blocking
    # order rules — so `stop` is the honest default.
    debt = [one for one in found if one.get('level', CODE_LINT_STOP) == CODE_LINT_LOOK]
    blocked = [one for one in found if one.get('level', CODE_LINT_STOP) == CODE_LINT_STOP]
    real = blocked + (debt if full else [])

    # ⚠ Keep every finding of a file under that file's one header: `blocked + debt` puts
    # a file's look rows after all the stop rows, and without regrouping a look row would
    # print under whichever file's header was opened last (docs/rule/pattern_tool.md report).
    by_file = {}

    for item in real:
        by_file.setdefault(item['file'], []).append(item)

    real = [item for group in by_file.values() for item in group]

    for item in real:
        name = item['file']

        # ⚠ The header — one per file, even when there are many findings: it is about
        # the place, not about the finding, and repeated six times it hides the findings.
        if name not in seen:
            lines.append(f"\n── {name}")
            seen.add(name)

        if item['kind'] == CODE_LINT_MAIN_LATE:
            lines.append(f"   __main__ hook (line {item['line']}) is not last:"
                         f" {item['after']} still follows it")
            continue

        if item['kind'] == CODE_LINT_PUBLIC_LATE:
            # ⚠ By default **one line per file**: a file usually has as many findings
            # as there are public definitions below a private one, and a list of twenty
            # lines says exactly what the first of them says — "something to move here".
            if not full and name in order_seen:
                continue

            order_seen.add(name)
            where = '' if item['scope'] == 'module' else f" in class {item['scope']}"
            lines.append(f"   {item['name']} (line {item['line']}){where}"
                         f" — public after private {item['after']}"
                         f" (line {item['after_line']})")
            continue

        lines.append(f"   {item['kind']} (line {item['line']}) {item['name']}: "
                     f"{item.get('what', '')}")

    if debt and not full:
        lines.append(f"\npattern debt (advisory, --full to list): {len(debt)} findings")

    lines.append(f"\nfiles with findings: {len(seen)}"
                 + (f", stop findings: {len(blocked)}" if blocked else ''))

    return '\n'.join(lines).lstrip('\n')


def code_lint_fix(path: str, dry: bool = False) -> list:
    """
    Fix the order violations in a file or a tree: privates below publics, `__main__` last.

    Search: fix function order automatically, move private definitions below public ones.

    Args:
        path: a path to a `.py` or to a directory — then the tree is walked.
        dry: compute and report the unified diff, write nothing.

    Returns:
        A list of report lines: `"<file>: moved <names> below <public>"`,
        `"<file>: __main__ moved to the end"`, or `"<file>: manual: <reason>"` when the
        move is unsafe (a definition-time dependency) or the rewrite did not clear the
        findings — such a file is left unchanged. With `dry`, the unified diff of every
        rewrite follows its report line. Files without findings give no lines.

    ⚠ Only the order rules are fixed; a naming finding is a rename, and a rename is a
    human decision. Only top-level private **definitions** move (`def`, `class`);
    private constants stay in the header — the rule (code_layout.md §1) does not count them as the
    private section. Findings inside class bodies are reported as `manual`: a top-level
    move cannot fix them. Encoding, final newline and the two blank lines between
    top-level defs are preserved; a rewritten file must still parse and pass the order
    check, otherwise it is reverted.

    Raises:
        RuntimeError: the path does not exist.
    """
    out = []

    for one in _files_of(Path(path)):
        lines, diff = _fix_file(one, write=not dry)
        out.extend(lines)

        if dry and diff:
            out.append(diff)

    return out


def code_lint_coverage(root: str) -> list:
    """
    T9: public functions of non-test modules that no test file references by name.

    Search: coverage by name, which public functions no test mentions, untested tool
    functions, a coverage hint without running the suite.

    Args:
        root: a path to a `.py` or to a directory — then the tree is walked.

    Returns:
        Rows `{'file', 'names'}` for each non-test module with at least one public
        function whose name appears in no test file's text.

    ⚠ Report only, **never a check**: a function may be covered indirectly (called through
    another name), and a name search cannot see that. This is a hint for where to look,
    not a verdict — `--coverage` prints it and exits 0 whatever it says.

    Raises:
        RuntimeError: the path does not exist.
    """
    spot = Path(root)
    files = _files_of(spot)

    words = set()

    for one in files:
        if not _is_test(one):
            continue

        try:
            words.update(re.findall(r'[A-Za-z_][A-Za-z0-9_]*',
                                    one.read_text(encoding='utf-8')))
        except (OSError, UnicodeDecodeError):
            continue

    out = []

    for one in files:
        if not _is_tool(one):
            continue

        try:
            tree = ast.parse(one.read_text(encoding='utf-8'))
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue

        names = [node.name for node in tree.body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and not node.name.startswith('_')]
        missing = [name for name in names if name not in words]

        if missing:
            out.append({'file': str(one), 'names': missing})

    return out


def code_lint_is_hook(path) -> bool:
    """Is this file a hook — a module of a `hooks/` tree the wiring registers or that carries
    a `HOOK` card; the plumbing and the helpers the hooks call are not hooks.

    The live check (`deploy_hooks`) asks the same question the profile asks, so the answer lives
    here once: a file the wiring walks past on one side is a file it walks past on the other.

    Search: which files are hooks, hook plumbing exempt, hook files a check walks
    """
    return _is_hook_file(Path(path))


def code_lint_hook_card(path) -> dict:
    """The `HOOK` card of a hook file, as plain values; empty — no card, or one built another way.

    Read off the `ast`, never imported: the card is the file's own registration, and a check that
    imported it would run the hook's module top. A card built by anything but a literal dict, and
    a file that does not parse, answer empty too — whoever reads it says so by name.

    Search: read a hook HOOK card without importing, hook registration card values
    """
    try:
        card, _ = _hook_card_of(ast.parse(Path(path).read_text(encoding='utf-8')))
    except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
        return {}

    return {key: ast.literal_eval(value) for key, value in card.items()} if card else {}


def code_lint_hook_dispatcher(base) -> dict:
    """The core dispatcher's wiring: target `Event[:matcher]` → its checks' files, kinds, budgets.

    The tables are derived from `HOOKS` now, so they are read by loading the module by path,
    not by parsing literals: the module top is stdlib only and the records are data.

    Search: core dispatcher tables, event target registration, CLACOTO_HOOK_EVENTS
    """
    import importlib.util                                   # noqa: PLC0415 — one load per call

    spot = Path(base).joinpath(*CODE_LINT_CORE_DISPATCH)
    if not spot.is_file():
        return {}
    try:
        spec = importlib.util.spec_from_file_location('_clacoto_hook_tables', spot)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        rows = module.CLACOTO_HOOK_CHECKS
        events = module.CLACOTO_HOOK_EVENTS
    except Exception:                                       # noqa: BLE001 — a broken module: no wiring
        return {}
    if not isinstance(rows, dict) or not isinstance(events, dict):
        return {}

    out = {}
    for (event, matcher), names in events.items():
        entries = [rows[name] for name in names if isinstance(rows.get(name), dict)]
        if len(entries) != len(names):
            continue                          # a name the checks table does not know — said below
        out[f'{event}:{matcher}' if matcher else str(event)] = {
            'event': str(event), 'matcher': str(matcher),
            'files': [str(one.get('file') or '') for one in entries],
            'kinds': tuple(str((one.get('kind_by_event') or {}).get(event) or one.get('kind') or '')
                           for one in entries),
            'budget_ms': sum(float(one.get('budget_ms') or 0) for one in entries)}

    for one in list(out.values()):                # a whole event: `every:<Event>`, all its rows
        whole = out.setdefault(f'every:{one["event"]}', {
            'event': one['event'], 'matcher': '', 'files': [], 'kinds': (), 'budget_ms': 0.0})
        whole['files'] += [name for name in one['files'] if name not in whole['files']]
        whole['kinds'] += one['kinds']
        whole['budget_ms'] += one['budget_ms']

    return out


def code_lint_hook_command_tokens(command) -> list:
    """The path-like tokens of one hooks.json command or arg string, with the plugin root substituted.

    `${CLAUDE_PLUGIN_ROOT}/` goes away with its slash, so a root-anchored command reads as a
    repo-relative path the caller resolves; a bare `$CLAUDE_PLUGIN_ROOT` leaves no path token at all.

    Search: hooks.json command path tokens, plugin root substitution, command argument paths
    """
    substituted = command.replace(f'{CODE_LINT_PLUGIN_ROOT_VAR}/', '').replace('$CLAUDE_PLUGIN_ROOT', '')
    tokens = []
    try:
        parts = shlex.split(substituted)
    except ValueError:
        parts = substituted.split()
    for part in parts:
        if '/' in part or part.endswith(CODE_LINT_PLUGIN_PATH_EXTS):
            tokens.append(part)
    return tokens


def _is_nested_checkout(folder: Path) -> bool:
    """A directory holding a `.git` of its own — a linked worktree or a nested clone.

    Lint counts one repository: a second checkout under the root (`.claude/worktrees/…`,
    a nested clone) would count the same files a second time. The walk root itself never
    reaches the predicate — `file_walk` always walks it, so the repo being linted counts
    whatever `.git` it holds.
    """
    return (folder / '.git').exists()


def _files_of(path: Path) -> list:
    """The `.py` files of a file-or-tree path; the service branches are never walked."""
    if not path.exists():
        raise RuntimeError(f'no such path: {path}')

    if path.is_file():
        return [path]

    return file_walk(path, ('.py',), skip=CODE_LINT_WALK_SKIP, prune=_is_nested_checkout)


def _lint_file(path: Path, root: Path, changes, cyrillic: bool,
               typo_lines: set = frozenset()) -> list:
    """Every rule on one file: the order machinery, the lane, and the pattern rules."""
    try:
        text = path.read_text(encoding='utf-8')
    except (UnicodeDecodeError, OSError):
        # ⚠ We skip silently: in a tree there are files for another python and
        # templates with substitutions. Falling on them would mean not checking
        # the rest — and those are the ones we need.
        return []

    out = _text_check(text, str(path))
    change = _change_of(path, changes)

    if cyrillic:
        # A Cyrillic word on a line that only moved is not a new change: it keeps its old
        # debt at `look`; a new file owes the whole, an edited line owes its own.
        out.extend({'file': str(path), 'line': one['line'], 'name': one['word'],
                    'kind': CODE_LINT_CYRILLIC,
                    'level': (CODE_LINT_STOP if code_change_stops(change, one['line'])
                              else CODE_LINT_LOOK),
                    'scope': 'module', 'what': one['hint']}
                   for one in tool_typo_cyrillic(str(path)))

    if _is_test(path):
        # ⚠ In a test file the order rule reads the same (public tests above, private
        # helpers below), but its accumulated debt is advisory: 321 files grew helpers-first
        # and `--fix` moves them when someone touches the file. Only new/changed code stops.
        for one in out:
            if one['kind'] in (CODE_LINT_PUBLIC_LATE, CODE_LINT_MAIN_LATE):
                one['level'] = (CODE_LINT_STOP if _changed_uses(change)
                                else CODE_LINT_LOOK)

        try:
            tree = ast.parse(text)
        except SyntaxError:
            return out

        out.extend(_test_checks(tree, path, root, change, text))
        return out

    if not _is_tool(path):
        return out

    # The order rules block by inheritance, yet a docstring-only edit must not drag the
    # old private-above-public debt into a stop: such a change reads as `look`, while an
    # untouched file and a real code edit keep the inherited `stop` (code_change map).
    for one in out:
        if one['kind'] in (CODE_LINT_PUBLIC_LATE, CODE_LINT_MAIN_LATE):
            one['level'] = CODE_LINT_LOOK if _docstring_only(change) else CODE_LINT_STOP

    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out

    out.extend(_docstring_checks(tree, path, change, typo_lines))
    out.extend(_function_checks(tree, path, change, typo_lines))
    out.extend(_name_checks(path, root, change))

    if _is_hook_file(path, tree):
        # The hook rules stand in place of the CLI ones: a hook has no flags, its contract is
        # the `HOOK` card (`docs/rule/pattern_hook.md`).
        out.extend(_hook_checks(tree, path, change))
    else:
        out.extend(_runnable_checks(tree, path, text, change))
    out.extend(_env_checks(tree, path, change, str(root)))
    out.extend(_alias_checks(tree, path, change, str(root)))

    return out


def _is_test(path: Path) -> bool:
    """Is this file a test the test profile speaks about — a `*_test.py` / `test_*.py`
    module, pytest's `conftest.py` glue, or a file inside a `tests/` suite dir.

    ⚠ `tests_/e2e/` is harness code, not a suite dir: its part is `tests_`, not `tests`,
    and its files carry no `_test` suffix — they stay outside the test profile.
    """
    if path.name == 'conftest.py':
        return True

    if path.stem.endswith('_test') or path.name.startswith('test_'):
        return True

    return any(part == 'tests' for part in path.parts)


def _is_tool(path: Path) -> bool:
    """Is this file a tool the naming rules speak about — not a test, not pytest glue."""
    if path.name in CODE_LINT_GLUE or path.name == '__init__.py':
        return False

    if path.name.startswith('test_') or path.stem.endswith('_test'):
        return False

    return 'tests' not in path.parts


def _is_hook_file(path: Path, tree=None) -> bool:
    """Is this a hook the hook profile speaks about — a module of a `hooks/` tree that the
    repo's `hooks/hooks.json` references, or that carries a module-level `HOOK` card.

    ⚠ By the registration or the card, not by the name: a plugin's hooks package holds helpers
    too (the shared `__main__` shim, the plumbing), and a helper is an ordinary tool — the folder
    word, the function prefix, the Search lines. A hook that has no card yet is still a hook when
    the wiring names it: the missing card is exactly the debt this profile reports. A test of a
    hook is not a hook either — the test profile speaks about it.

    Search: which files the hook profile judges, hook plumbing exempt, hook helper tool profile
    """
    path = Path(path)

    if not {'hooks', 'hook_'} & set(path.parts) or path.name in CODE_LINT_HOOK_PLUMBING \
            or path.stem == path.parent.name:       # `claude_<name>/claude_<name>.py` — a subject's own plumbing
        return False

    if path.name in CODE_LINT_GLUE or path.name == '__init__.py' or _is_test(path):
        return False

    path = path.resolve()
    base = _hook_base_of(path)

    if base is not None and path in _hook_wired_files(base):
        return True

    if tree is None:
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (OSError, UnicodeDecodeError, SyntaxError):
            return False

    card, _ = _hook_card_of(tree)

    return card is not None


def _hook_base_of(path: Path):
    """The repository root a `hooks/` module belongs to; `None` — no repo markers above it.

    The nearest ancestor (or the path itself, a lint root) holding `hooks/hooks.json` or
    `.claude-plugin/plugin.json`: the wiring and the manifest both sit at the repo root, the
    same place for the layer and for a plugin.
    """
    path = Path(path).resolve()

    for spot in (path, *path.parents):
        if (spot / 'hooks' / 'hooks.json').is_file() \
                or (spot / '.claude-plugin' / 'plugin.json').is_file():
            return spot

    return None


def _hook_wired_files(base: Path) -> frozenset:
    """Every file the repo's `hooks/hooks.json` references, resolved to absolute paths.

    The same resolution the two prechecks use, reused not copied: the command tokens
    (`code_lint_hook_command_tokens` — `${CLAUDE_PLUGIN_ROOT}` substituted, command and
    args alike) and the core dispatcher targets (`code_lint_hook_dispatcher` — an event
    argument stands for the files its table lists). The readers live on this floor and the
    deploy checks import them from here — the arrow points down (`code_` < `deploy_`).
    A registry that does not read references nothing: the card side of `_is_hook_file`
    still answers for the files themselves.

    Search: hooks.json referenced files, plugin root resolution, event target hook files
    """
    registry = base / 'hooks' / 'hooks.json'

    try:
        data = json.loads(registry.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError):
        return frozenset()

    if not isinstance(data, dict):
        return frozenset()

    events = data.get('hooks')

    if not isinstance(events, dict):
        return frozenset()

    dispatch = code_lint_hook_dispatcher(base)
    out = set()

    def add(token: str) -> None:
        """One path token of a command or arg, as the plugin precheck resolves it."""
        expanded = os.path.expanduser(token)
        spot = Path(expanded)
        out.add((spot if spot.is_absolute() else base / expanded).resolve())

    for matchers in events.values():
        for matcher in matchers or []:
            if not isinstance(matcher, dict):
                continue

            for entry in matcher.get('hooks') or []:
                if not isinstance(entry, dict):
                    continue

                for token in code_lint_hook_command_tokens(str(entry.get('command') or '')):
                    add(token)

                args = entry.get('args') or []

                if isinstance(args, str):
                    args = [args]

                for arg in args:
                    arg = str(arg)

                    if arg in dispatch:
                        for rel in dispatch[arg]['files']:
                            add(rel)
                    else:
                        for token in code_lint_hook_command_tokens(arg):
                            add(token)

    return frozenset(out)


def _hook_prefixes(base) -> frozenset:
    """The hook-name prefixes this repo allows: the base ones, plus the plugin manifest's own.

    An extension names its hooks after itself: a manifest `name` of `clacoto-foo` allows
    `claude_foo_` (the layer brand stripped, dashes read as underscores). The base `claude_hook_`
    stays everywhere; a repo without a manifest keeps the base prefixes alone.

    Search: hook name prefixes, extension hook prefix, plugin manifest hook subject
    """
    prefixes = set(CODE_LINT_HOOK_BASE_PREFIXES)

    if base is None:
        return frozenset(prefixes)

    try:
        data = json.loads((base / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError):
        return frozenset(prefixes)

    if not isinstance(data, dict):
        return frozenset(prefixes)

    name = str(data.get('name') or '').strip().lower().replace('-', '_')

    if name.startswith('clacoto_'):
        name = name[len('clacoto_'):]

    if name:
        prefixes.add(f'claude_{name}_')

    return frozenset(prefixes)


def _test_checks(tree, path: Path, root: Path, change: dict, text: str) -> list:
    """The test profile on one file: shape, names, docstrings, network, asserts.

    `conftest.py` is glue: it gets the module-docstring and network checks (and the order
    rule, applied by the caller), but no shape/name/docstring/assert rule — it holds
    fixtures, not `test_` functions. A `@pytest.fixture` in a test file is glue too: T2
    leaves its public name alone, the order rule still owns its place.
    """
    out = []
    glue = path.name == 'conftest.py'

    # T3 — the module docstring says what is covered. No Search line: a test is not a tool
    # the catalog indexes, so only the summary is asked of it. A docstring rule: it judges
    # the head of the file, not a test function's docstring edit elsewhere.
    lit = _docstring_literal(tree)

    if lit is None or not lit.value.strip():
        level_file = (CODE_LINT_STOP if _docstring_region_changed(change, 1, 1)
                      else CODE_LINT_LOOK)
        out.append(_at(str(path), 1, path.name, CODE_LINT_DOCSTRING, None,
                       CODE_LINT_HINTS[CODE_LINT_DOCSTRING], level_file))

    # T5 — a network import with no stub/guard in the file (advisory).
    out.extend(_test_network_check(tree, path, text))

    # T6 — a real-model library import without the clacoto_real_encoder opt-in marker (stop).
    out.extend(_test_model_check(tree, path, text))

    # T10 — a comparison of a clock difference with a number decides by the wall clock.
    out.extend(_test_clock_checks(tree, path, change))

    if glue:
        return out

    # T1 — the file sits beside the module it tests, or in a `tests/` suite dir.
    out.extend(_test_shape_check(path, change))

    # Private helpers of this file that assert: a test may delegate its check to one.
    asserting = frozenset(
        node.name for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith('_') and _test_asserts(node))

    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        name = node.name

        if name.startswith('_'):
            continue                      # a private helper: the order rule owns its place

        if _is_fixture(node):
            continue                      # a pytest fixture is glue, not a test nor a helper

        level = CODE_LINT_STOP if _changed_uses(change, node) else CODE_LINT_LOOK

        # T2 — a public function of a test file is a test named `test_<what>`, in Latin.
        if not re.fullmatch(r'test_[A-Za-z0-9_]+', name):
            out.append(_at(str(path), node.lineno, name, CODE_LINT_TEST_NAME, None,
                           CODE_LINT_HINTS[CODE_LINT_TEST_NAME], level))
            continue

        # T4 — the test says what it catches. A docstring rule: it judges this test's own
        # docstring region, not a code edit elsewhere in the file.
        lit = _docstring_literal(node)

        if lit is None or not lit.value.strip():
            doc_level = (CODE_LINT_STOP
                         if _docstring_region_changed(change, node.lineno, node.lineno)
                         else CODE_LINT_LOOK)
            out.append(_at(str(path), node.lineno, name, CODE_LINT_TEST_DOCSTRING, None,
                           CODE_LINT_HINTS[CODE_LINT_TEST_DOCSTRING], doc_level))

        # T8 — the test asserts or raises, unless it documents itself as a no-raise test.
        doc = ast.get_docstring(node) or ''

        if 'no-assert' not in doc.lower() and not _test_asserts(node, asserting):
            out.append(_at(str(path), node.lineno, name, CODE_LINT_TEST_ASSERT, None,
                           CODE_LINT_HINTS[CODE_LINT_TEST_ASSERT], level))

    return out


def _is_fixture(node) -> bool:
    """A pytest fixture is glue: it keeps its public name because test parameters request it
    by that name, and pytest discovers it by the decorator, not by the `test_` convention.
    """
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec

        if isinstance(target, ast.Attribute) and target.attr == 'fixture':
            return True

        if isinstance(target, ast.Name) and target.id == 'fixture':
            return True

    return False


def _test_shape_check(path: Path, change: dict) -> list:
    """T1: `<module>_test.py` beside the module, or a file in a `tests/` suite dir.

    A name finding stops only when the file itself is new — an old misplaced test is
    debt, renamed when someone makes it a new file on purpose (as the tool name rule).
    A qualified test name (`<module>_<extra>_test.py` beside an existing `<module>.py`)
    is an accepted variant: it owes the exact-module rule as advice, never as a stop.
    """
    if any(part == 'tests' for part in path.parts):
        return []                          # a suite dir is a blessed placement

    level = CODE_LINT_STOP if change and change.get('new') else CODE_LINT_LOOK
    stem = path.stem

    if not stem.endswith('_test'):
        return [_at(str(path), 1, stem, CODE_LINT_TEST_SHAPE, None,
                    CODE_LINT_HINTS[CODE_LINT_TEST_SHAPE], level)]

    module = stem[:-len('_test')]

    if (path.parent / f'{module}.py').exists():
        return []

    if _qualified_test_variant(path.parent, module):
        level = CODE_LINT_LOOK             # a qualified variant is accepted, not a stop

    return [_at(str(path), 1, stem, CODE_LINT_TEST_SHAPE, None,
                CODE_LINT_HINTS[CODE_LINT_TEST_SHAPE] + f' — no `{module}.py` beside it',
                level)]


def _qualified_test_variant(folder: Path, module: str) -> bool:
    """True when `module` extends a module beside it — a qualified test name `<base>_<extra>`.

    The codebase names variant tests after the module they extend (`..._panel_perf_test.py`
    beside `..._panel.py`): an accepted placement, so it owes the exact-module rule as advice.
    """
    for sibling in folder.glob('*.py'):
        if sibling.stem.endswith('_test'):
            continue
        if module.startswith(sibling.stem + '_'):
            return True
    return False


def _test_network_check(tree, path: Path, text: str) -> list:
    """T5: a top-level network-library import with no stub/guard named in the file.

    Advisory always: importing a lib only for its exception classes is legitimate, and a
    heuristic must not fail a build over it — it reports, the human decides.
    """
    lowered = text.lower()

    if any(word in lowered for word in CODE_LINT_STUB_WORDS):
        return []

    out = []

    for node in tree.body:
        if isinstance(node, ast.Import):
            mods = [alias.name.split('.')[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods = [node.module.split('.')[0]]
        else:
            continue

        for mod in mods:
            if mod in CODE_LINT_NETWORK_LIBS:
                out.append(_at(str(path), node.lineno, mod, CODE_LINT_TEST_NETWORK, None,
                               CODE_LINT_HINTS[CODE_LINT_TEST_NETWORK], CODE_LINT_LOOK))

    return out


def _test_model_check(tree, path: Path, text: str) -> list:
    """T6: a top-level real-model library import in a test, without the opt-in marker — a stop.

    A test never runs a real model (docs/rule/testing_model.md §1): it takes the `fake_encoder`
    fixture. The one exception is an explicit quality bench, marked `clacoto_real_encoder` — a file
    carrying that marker may import the model library. The check reads the module top (like T5): a
    lazy import inside a guard test that verifies the refusal is not a module-top model import.
    """
    if re.search(r'mark\.clacoto_real_encoder', text):
        return []

    out = []

    for node in tree.body:
        if isinstance(node, ast.Import):
            mods = [alias.name.split('.')[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods = [node.module.split('.')[0]]
        else:
            continue

        for mod in mods:
            if mod in CODE_LINT_MODEL_LIBS:
                out.append(_at(str(path), node.lineno, mod, CODE_LINT_TEST_MODEL, None,
                               CODE_LINT_HINTS[CODE_LINT_TEST_MODEL], CODE_LINT_STOP))

    return out



_CLOCK_READ_NAMES = frozenset({
    'monotonic', 'perf_counter', 'time', 'process_time', 'thread_time',
    'monotonic_ns', 'perf_counter_ns', 'time_ns',
})


def _test_clock_checks(tree, path: Path, change: dict) -> list:
    """T10: stop a comparison of a clock difference against a number.

    The rule reads only syntax and simple single-name assignments inside one function:
    a clock reading is a point on the clock; subtracting clock-derived values produces a
    duration.  A comparison (an assert, or an if whose body fails) between such a duration
    and a number is a clock-decided test, because a slow machine changes the answer.
    A watchdog comparing two clock points (`time.monotonic() < deadline`) is not flagged.
    """
    out = []

    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        level = CODE_LINT_STOP if _changed_uses(change, node) else CODE_LINT_LOOK

        for line in _function_clock_lines(node):
            out.append(_at(str(path), line, node.name, CODE_LINT_TEST_CLOCK, None,
                           CODE_LINT_HINTS[CODE_LINT_TEST_CLOCK], level))

    return out


def _function_clock_lines(node) -> list:
    """The lines of clock-decided comparisons in one function, in source order."""
    env = {}
    events = []

    for child in _function_nodes(node):
        if isinstance(child, (ast.Assign, ast.AnnAssign)):
            events.append((child.lineno, child.col_offset, 'assign', child))
        elif isinstance(child, ast.Compare):
            events.append((child.lineno, child.col_offset, 'compare', child))

    events.sort(key=lambda one: (one[0], one[1]))

    for line, _col, kind, child in events:
        if kind == 'assign':
            _remember_clock_assignment(env, child)
            continue

        if not _clock_comparison(child, env):
            continue

        if not _clock_comparison_allowed(child, node):
            continue

        yield line


def _function_nodes(node):
    """Nodes of this function body, without descending into nested functions or classes."""
    stack = list(node.body)

    while stack:
        child = stack.pop(0)

        yield child

        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue

        for nested in ast.iter_child_nodes(child):
            stack.append(nested)


def _remember_clock_assignment(env: dict, node) -> None:
    """Remember a simple `name = ...` assignment's clock or number kind."""
    target = None

    if isinstance(node, ast.Assign):
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
        value = node.value
    elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        target = node.target.id
        value = node.value
    else:
        return

    if target is None or value is None:
        return

    kind = _clock_expr_kind(value, env)

    if kind is None and _number_expr(value, env):
        kind = 'number'

    if kind is None:
        env.pop(target, None)
    else:
        env[target] = kind


def _clock_expr_kind(node, env):
    """'clock', 'duration' or 'number' for an expression; None when unknown."""
    if isinstance(node, ast.Call):
        if _clock_read(node):
            return 'clock'

        name = _call_name(node)

        if name in ('abs', 'round') and node.args:
            return _clock_expr_kind(node.args[0], env)

        if name in ('max', 'min') and node.args:
            kinds = [_clock_expr_kind(one, env) for one in node.args]

            if all(one == 'duration' for one in kinds):
                return 'duration'

            if all(one in ('clock', 'duration') for one in kinds):
                return 'clock' if 'clock' in kinds else 'duration'

        if isinstance(node.func, ast.Attribute) and node.func.attr == 'total_seconds':
            if _clock_expr_kind(node.func.value, env) in ('clock', 'duration'):
                return 'duration'

        return None

    if isinstance(node, ast.Name):
        return env.get(node.id)

    if isinstance(node, ast.UnaryOp):
        return _clock_expr_kind(node.operand, env)

    if isinstance(node, ast.BinOp):
        left = _clock_expr_kind(node.left, env)
        right = _clock_expr_kind(node.right, env)
        left_num = _number_expr(node.left, env)
        right_num = _number_expr(node.right, env)

        if isinstance(node.op, ast.Sub):
            if left == 'clock' and right == 'clock':
                return 'duration'

            if left == 'duration' and right == 'duration':
                return 'duration'

            if left == 'clock' and right == 'duration':
                return 'clock'

            if left == 'clock' and (right_num or right == 'number'):
                return 'clock'

            if left == 'clock':
                return 'duration'

            if left == 'duration' and (right_num or right == 'number'):
                return 'duration'

            if right == 'clock' and left is None:
                return 'duration'

            if right == 'duration' and left is None:
                return 'duration'

            return None

        if isinstance(node.op, ast.Add):
            if left == 'clock' and right == 'clock':
                return None

            if left in ('clock', 'duration') and right in ('clock', 'duration'):
                return 'clock' if 'clock' in (left, right) else 'duration'

            if left in ('clock', 'duration') and (right_num or right is None):
                return left

            if right in ('clock', 'duration') and (left_num or left is None):
                return right

            return None

        if isinstance(node.op, (ast.Mult, ast.Div, ast.FloorDiv, ast.Mod)):
            if left == 'duration' and (right_num or right == 'number'):
                return 'duration'

            if right == 'duration' and (left_num or left == 'number'):
                return 'duration'

            return None

    return None


def _number_expr(node, env) -> bool:
    """A numeric literal or simple numeric arithmetic/name."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (int, float, complex)) and not isinstance(node.value, bool)

    if isinstance(node, ast.Name):
        return env.get(node.id) == 'number'

    if isinstance(node, ast.UnaryOp):
        return _number_expr(node.operand, env)

    if isinstance(node, ast.BinOp):
        return _number_expr(node.left, env) and _number_expr(node.right, env)

    return False


def _clock_read(node) -> bool:
    """A call of a time-clock reading, by name or attribute."""
    if isinstance(node.func, ast.Name):
        return node.func.id in _CLOCK_READ_NAMES

    return isinstance(node.func, ast.Attribute) and node.func.attr in _CLOCK_READ_NAMES


def _call_name(node) -> str:
    """The bare final name of a call's target."""
    if isinstance(node.func, ast.Name):
        return node.func.id

    if isinstance(node.func, ast.Attribute):
        return node.func.attr

    return ''


def _clock_comparison(node, env) -> bool:
    """Does any adjacent pair compare a duration with a number?"""
    left = node.left

    for op, right in zip(node.ops, node.comparators):
        left_kind = _clock_expr_kind(left, env)
        right_kind = _clock_expr_kind(right, env)
        left_num = _number_expr(left, env)
        right_num = _number_expr(right, env)

        if (left_kind == 'duration' and right_num) or (right_kind == 'duration' and left_num):
            return True

        left = right

    return False


def _clock_comparison_allowed(node, function) -> bool:
    """True when the comparison is an assert or guards a failure branch."""
    if _under_assert(node, function):
        return True

    return _under_failing_if(node, function)


def _under_assert(node, function) -> bool:
    """Is the comparison inside an assert's test?"""
    for child in _function_nodes(function):
        if isinstance(child, ast.Assert):
            for inner in ast.walk(child.test):
                if inner is node:
                    return True

    return False


def _under_failing_if(node, function) -> bool:
    """Is the comparison the test of an if whose body raises or fails?"""
    for child in _function_nodes(function):
        if not isinstance(child, ast.If):
            continue

        if not _leads_to_failure(child.body):
            continue

        for inner in ast.walk(child.test):
            if inner is node:
                return True

    return False


def _leads_to_failure(body) -> bool:
    """Does a statement body raise, assert, call fail, or exit non-zero?"""
    stack = list(body)

    while stack:
        child = stack.pop()
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue

        if isinstance(child, (ast.Raise, ast.Assert)):
            return True

        if isinstance(child, ast.Call):
            name = _call_name(child)

            if name == 'fail' or name == 'exit':
                return True

        stack.extend(ast.iter_child_nodes(child))

    return False

def _test_asserts(node, helpers: frozenset = frozenset()) -> bool:
    """Does the test body assert, call `raises`, or call a local helper that itself asserts.

    `helpers` names the private functions of the same file whose body asserts — a test that
    delegates its check to such a wrapper (`_refused(...)`) is a real test, not a silent one.
    """
    for one in ast.walk(node):
        if isinstance(one, ast.Assert):
            return True

        if isinstance(one, ast.Call):
            func = one.func

            if isinstance(func, ast.Attribute) and func.attr == 'raises':
                return True

            if isinstance(func, ast.Name):
                if func.id == 'raises' or func.id in helpers:
                    return True

    return False


def _test_duplicate_checks(spot: Path) -> list:
    """T7: one private helper body copied across >=3 test files — a shared fixture in the
    family's `conftest.py` would hold it once. Advisory; a helper whose docstring explains
    the deliberate duplicate (`rule/code_structure.md` §3) is left alone.
    """
    groups = {}

    for one in _files_of(spot):
        if not _is_test(one) or one.name == 'conftest.py':
            continue

        try:
            tree = ast.parse(one.read_text(encoding='utf-8'))
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue

        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue

            if not node.name.startswith('_') or node.name.startswith('__'):
                continue

            if 'duplicate' in (ast.get_docstring(node) or '').lower():
                continue

            key = (node.name, ast.dump(ast.Module(body=node.body, type_ignores=[])))
            groups.setdefault(key, []).append((str(one), node.lineno))

    out = []

    for (name, _), places in groups.items():
        files = {file for file, _ in places}

        if len(files) < 3:
            continue

        for file, line in places:
            out.append(_at(file, line, name, CODE_LINT_TEST_DUPLICATE, None,
                           CODE_LINT_HINTS[CODE_LINT_TEST_DUPLICATE]
                           + f' — `{name}` in {len(files)} test files', CODE_LINT_LOOK))

    return out


def _docstring_checks(tree, path: Path, change: dict, typo_lines: set) -> list:
    """The module docstring exists, its first line is a summary, and it carries Search."""
    lit = _docstring_literal(tree)

    if lit is None or not lit.value.strip():
        # A missing module docstring is judged at the head of the file: a function's
        # Search line elsewhere does not promote it — only a change right here does.
        level = (CODE_LINT_STOP if _docstring_region_changed(change, 1, 1)
                 else CODE_LINT_LOOK)
        return [_at(str(path), 1, path.name, CODE_LINT_DOCSTRING, None,
                    CODE_LINT_HINTS[CODE_LINT_DOCSTRING], level)]

    level = (CODE_LINT_STOP
             if _docstring_region_changed(change, lit.lineno, lit.end_lineno or lit.lineno)
             else CODE_LINT_LOOK)

    if not _has_search(lit.value) and not _typos_inside(typo_lines, lit):
        return [_at(str(path), 1, path.name, CODE_LINT_SEARCH, None,
                    'the module docstring has no `Search:` line', level)]

    return []


def _function_checks(tree, path: Path, change: dict, typo_lines: set) -> list:
    """The public functions of the module: prefix, action grammar, Search line."""
    prefix = path.stem.rstrip('_')
    out = []

    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        name = node.name

        if name.startswith('_'):
            continue

        # The name rules judge the code: a docstring-only edit does not promote them.
        level = CODE_LINT_STOP if _changed_uses(change, node) else CODE_LINT_LOOK

        # `clacoto_` is the layer's own namespace: a core function carrying it is namespaced
        # to the layer whatever module hosts it (clacoto_env_value, clacoto_tool_dirs), so it
        # conforms without the host file's prefix.
        if name not in (prefix, path.stem) and not name.startswith(prefix + '_') \
                and not name.startswith('clacoto_'):
            out.append(_at(str(path), node.lineno, name, CODE_LINT_PREFIX, None,
                           f"{CODE_LINT_HINTS[CODE_LINT_PREFIX]}: `{prefix}_...`",
                           level))

        if _grammar_breaks(name, prefix):
            out.append(_at(str(path), node.lineno, name, CODE_LINT_GRAMMAR, None,
                           CODE_LINT_HINTS[CODE_LINT_GRAMMAR], level))

        lit = _docstring_literal(node)

        # The Search rule judges the docstring itself: its own region's change decides.
        if lit is None or not lit.value.strip():
            doc_level = (CODE_LINT_STOP
                         if _docstring_region_changed(change, node.lineno, node.lineno)
                         else CODE_LINT_LOOK)
            out.append(_at(str(path), node.lineno, name, CODE_LINT_SEARCH, None,
                           f'a public function has no docstring; '
                           f'{CODE_LINT_HINTS[CODE_LINT_SEARCH]}', doc_level))
        elif not _has_search(lit.value) and not _typos_inside(typo_lines, lit):
            doc_level = (CODE_LINT_STOP
                         if _docstring_region_changed(change, lit.lineno,
                                                      lit.end_lineno or lit.lineno)
                         else CODE_LINT_LOOK)
            out.append(_at(str(path), node.lineno, name, CODE_LINT_SEARCH, None,
                           f'{CODE_LINT_HINTS[CODE_LINT_SEARCH]} of function `{name}`',
                           doc_level))

    return out


def _name_checks(path: Path, root: Path, change: dict) -> list:
    """The file name itself: the folder word continues, no action word inside."""
    stem = path.stem

    # ⚠ A name is judged as STOP only when the file itself is new or renamed in this
    # change. Demanding a rename from a docstring edit would drag every caller and
    # doc along; the old wrong name is advised, and renamed when someone makes it a
    # new file on purpose ("rename it when you edit it" means when you touch the name).
    level = CODE_LINT_STOP if change and change.get('new') else CODE_LINT_LOOK
    out = []

    words = stem.split('_')

    # ⚠ Only the ends are judged. A verb inside the name is usually a folder word of
    # the chain (`tool_find_affinity` under `tool_/find_/`) or a qualifier after the
    # deed (`dictionary_spell_check_ru`) — a false alarm there would teach people to
    # ignore the rule. A verb **first** (`log_save.py`) is exactly what §1 forbids.
    if words and (words[-1] in CODE_LINT_ACTIONS
                  or len(words) > 1 and words[0] in CODE_LINT_ACTIONS):
        out.append(_at(str(path), 1, stem, CODE_LINT_FILE_ACTION, None,
                       CODE_LINT_HINTS[CODE_LINT_FILE_ACTION], level))

    # ⚠ Chain-aware: the file may continue the word of **any** ancestor folder —
    # `mysql_/repository/repository_...py` is named by the nearer one, and the check
    # must not demand the outer one (`docs/rule/code_folders.md` §1). A file at the tree
    # root has no folder word to continue — the rule is silent there.
    # A module beside the `__init__.py` of the import package (`src/<package>/`) stands at the root too.
    folders = [] if _is_import_package(path.parent) else \
        [one.rstrip('_') for one in _under_root(path, root)[:-1] if not one.startswith('.')]

    if folders and not any(stem.startswith(one) for one in folders):
        out.append(_at(str(path), 1, stem, CODE_LINT_FOLDER_WORD, None,
                       f"{CODE_LINT_HINTS[CODE_LINT_FOLDER_WORD]}: one of "
                       f"{', '.join(sorted(set(folders)))}", level))

    return out


def _runnable_checks(tree, path: Path, text: str, change: dict) -> list:
    """A module with a CLI guard: the test lives next door, `--help` answers."""
    if not _has_main_guard(tree.body):
        return []

    level = CODE_LINT_STOP if _changed_uses(change) else CODE_LINT_LOOK
    out = []

    if not (path.parent / f'{path.stem}_test.py').exists():
        out.append(_at(str(path), 1, path.stem, CODE_LINT_TEST, None,
                       CODE_LINT_HINTS[CODE_LINT_TEST], level))

    doc = ast.get_docstring(tree) or ''

    if not re.search(r'argparse|ToolArgumentParser|sys\.argv', text) \
            and 'argv' not in doc and 'Usage' not in doc:
        out.append(_at(str(path), 1, path.stem, CODE_LINT_CLI, None,
                       CODE_LINT_HINTS[CODE_LINT_CLI], level))

    return out


def _env_checks(tree, path: Path, change: dict, root: str = '') -> list:
    """Env reads whose name is not declared in the one registry (`config_.config_env`).

    Only a statically resolvable name is judged: a literal, a module constant, a tuple
    index, `str(const)`, a constant concatenation. A read whose key is a run-time variable
    (a generic reader, a `$NAME` pass-through, a provider/profile derivation) cannot be
    named here and is left to the registry's families; a resolved name carrying `*` is a
    family and is skipped. The registry is the single source — `config_env_known` answers,
    with the root being linted passed along: a path-plugged extension declares its own
    variables in the repo file (`.clacoto/env.json`, docs/rule/extension_declarations.md` §1), and the lint
    of that repo must know them.

    The level follows the other rules: `stop` when the definition holding the read was added
    or changed (or the file is new), `look` for the accumulated debt.
    """
    consts = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                try:
                    consts[target.id] = ast.literal_eval(node.value)
                except (ValueError, SyntaxError, TypeError):
                    pass

    defs = [node for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]

    out = []
    for name, line, upper in _env_reads(tree, consts):
        if '*' in name:
            continue
        key = name.upper() if upper else name
        if config_env_known(key, root):
            continue
        holder = next((node for node in defs
                       if node.lineno <= line <= (node.end_lineno or node.lineno)), None)
        level = CODE_LINT_STOP if _changed_uses(change, holder) else CODE_LINT_LOOK
        out.append(_at(str(path), line, key, CODE_LINT_ENV, None,
                       CODE_LINT_HINTS[CODE_LINT_ENV], level))
    return out


def _alias_checks(tree, path: Path, change: dict, root: str = '') -> list:
    """The deprecated-alias rules on one module: a use of an old name, a site without a row.

    `alias_use` — an import, call or attribute naming a registered old function or module, or a
    run-line string (a direct call argument) naming an old module address. It stays everywhere.
    `alias_registration` — an alias site (`clacoto_alias_sites_tree`, the same parsed tree) the
    registry has no row for — is the layer's own completeness check: it runs only on files of the
    layer checkout (an ancestor holds `src/clacoto/clacoto/clacoto_alias.py`); a project or an
    extension cannot register into the layer's registry, so the rule is silent there. Inside the
    layer a `constant_reuse` site (an imported cross-prefix UPPER_CASE constant rebind) is advisory
    `look`, never a wall — a reuse, not a renamed old name. The registry and the env registry hold
    the old names on purpose and are exempt; test files are routed to the test profile before this.
    Level: `stop` on a new/changed line, `look` on the debt; a row past its `remove_after` is a
    wall — `stop` whatever the change.
    """
    if path.name in ('clacoto_alias.py', 'config_env.py'):
        return []

    func_rows, mod_rows = _alias_index()
    today = datetime.date.today().isoformat()
    out = []
    for line, old, row in _alias_uses(tree, func_rows, mod_rows):
        wall = bool(row.remove_after) and row.remove_after < today
        level = CODE_LINT_STOP if wall or code_change_stops(change, line) else CODE_LINT_LOOK
        what = CODE_LINT_HINTS[CODE_LINT_ALIAS_USE]
        if wall:
            what = f'`{old}` is past its remove_after ({row.remove_after}) — {what}'
        out.append(_at(str(path), line, old, CODE_LINT_ALIAS_USE, None, what, level))

    if _alias_layer_root(str(path.resolve().parent)) is None:
        return out                          # registration is the layer's own check, silent elsewhere

    for site in clacoto_alias_sites_tree(tree, path, root):
        if clacoto_alias_of(site['old']) is not None:
            continue
        if site['shape'] == 'constant_reuse':
            level = CODE_LINT_LOOK
            what = (CODE_LINT_HINTS[CODE_LINT_ALIAS_REGISTRATION]
                    + ' — an imported constant reused under another module prefix; advisory unless '
                      'git history shows the old name was a removed definition')
        else:
            level = (CODE_LINT_STOP if code_change_stops(change, site['line'])
                     else CODE_LINT_LOOK)
            what = CODE_LINT_HINTS[CODE_LINT_ALIAS_REGISTRATION]
        out.append(_at(str(path), site['line'], site['old'], CODE_LINT_ALIAS_REGISTRATION,
                       None, what, level))
    return out


@lru_cache(maxsize=512)
def _alias_layer_root(directory: str):
    """The layer checkout root above a directory, or None — walk up for the registry file.

    Search: is this file in the layer checkout, the alias-registration scope, layer root by marker

    The layer root is the nearest ancestor (or the directory itself) holding
    `src/clacoto/clacoto/clacoto_alias.py` — the registry an alias must be registered into. A
    project or extension file has no such ancestor and answers None. Cached per directory: a tree
    lint asks once per folder, not once per file.
    """
    spot = Path(directory)
    for cand in (spot, *spot.parents):
        if cand.joinpath(*CODE_LINT_ALIAS_LAYER_MARKER).is_file():
            return str(cand)
    return None


@lru_cache(maxsize=1)
def _alias_index() -> tuple:
    """The function-old and module-old rows, indexed by old name — built once per process.

    The registry derives its rows live, but a lint run reads a stable tree; the cache keeps the
    per-file check a dict lookup instead of a registry rebuild. Only function and module kinds
    name a code reference — an env or layout alias is not an import or a call.
    """
    rows = clacoto_alias_rows()
    func_rows = {row.old: row for row in rows if row.kind == 'function'}
    mod_rows = {row.old: row for row in rows if row.kind == 'module'}
    return func_rows, mod_rows


def _alias_uses(tree, func_rows: dict, mod_rows: dict):
    """Yield `(line, old, row)` for every reference to a registered old function or module name.

    Imports of an old module (whole or by its dotted head), an old function imported by name,
    a load or attribute of an old function name, and an old module address handed to a call as
    a literal (a run line / `import_module`). Bare data strings (a codemod rule table) are not
    call arguments and are left alone — they name the old address to rewrite it, not to use it.
    A literal counts for a module row only when it is dotted: every module row is a package
    address, while a bare word in a call is data — a git subcommand, a dict key, a column name.
    A module address is read with and without the `clacoto.` prefix (`_alias_module_row`):
    the path-rename rows are registered by reference as bare addresses, while layer code
    imports the prefixed spelling.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                row = _alias_module_row(alias.name, mod_rows)
                if row:
                    yield node.lineno, alias.name, row
        elif isinstance(node, ast.ImportFrom):
            row = _alias_module_row(node.module or '', mod_rows)
            if row:
                yield node.lineno, node.module, row
            for alias in node.names:
                frow = func_rows.get(alias.name)
                if frow:
                    yield node.lineno, alias.name, frow
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            row = func_rows.get(node.id)
            if row:
                yield node.lineno, node.id, row
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            row = func_rows.get(node.attr)
            if row:
                yield node.lineno, node.attr, row
        elif isinstance(node, ast.Call):
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) \
                        and '.' in arg.value:          # a dotted address; a bare word is data
                    row = _alias_module_row(arg.value, mod_rows)
                    if row:
                        yield node.lineno, arg.value, row


def _alias_module_row(module: str, mod_rows: dict):
    """The module-old row an import address names: exact, or by its dotted package head.

    Both spellings are tried — with and without the `clacoto.` prefix. The path-rename rows
    are derived by reference from `CLACOTO_PATH_RENAMED` and register the bare address
    (`sqllite3.sqllite3_`), while layer code imports the prefixed one
    (`clacoto.sqllite3.sqllite3_`); matching only the written form let exactly such an
    import slip past the rule.
    """
    forms = [module]
    if module.startswith('clacoto.'):
        forms.append(module[len('clacoto.'):])
    else:
        forms.append('clacoto.' + module)
    for form in forms:
        if form in mod_rows:
            return mod_rows[form]
        for old, row in mod_rows.items():
            if form.startswith(old + '.'):
                return row
    return None


def _hook_checks(tree, path: Path, change: dict) -> list:
    """The hook profile on one module: the card, the entry function, the quiet rules.

    Nothing is imported here — the card is read off the `ast` (`_hook_card_of`): a check must not
    run the code it checks, and the hook of a project may need a venv this machine has not.

    ⚠ Every rule is `look` on a file the change did not touch: hooks outside the shape are
    debt, and the new shape becomes a wall only for a hook someone is moving now.

    Search: hook profile on one module, hook card entry function quiet rules
    """
    out, stem = [], path.stem
    level = CODE_LINT_STOP if _changed_uses(change) else CODE_LINT_LOOK

    card, node = _hook_card_of(tree)

    if card is None:
        out.append(_at(str(path), 1, stem, CODE_LINT_HOOK_SHAPE, None,
                       CODE_LINT_HINTS[CODE_LINT_HOOK_SHAPE] + f' — the module has no `HOOK`',
                       level))
    else:
        out.extend(_hook_card_checks(tree, card, node, path, change))

    out.extend(_hook_func_checks(tree, path, change, level))
    out.extend(_hook_quiet_checks(tree, path, change))

    if not (path.parent / f'{stem}_test.py').exists():
        out.append(_at(str(path), 1, stem, CODE_LINT_TEST, None,
                       f'no `{stem}_test.py` next to the hook — a minimal event and a broken '
                       f'one, both answers with no exception', level))

    return out


def _env_reads(tree, consts):
    """Yield `(name, line, upper)` for every env read with a resolvable name.

    `upper` marks the readers that uppercase the key (`config_get`, `config_setting`,
    `config_local_get`), so the name is judged as the environment actually sees it.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            reader, upper = False, False
            if isinstance(func, ast.Attribute):
                base = ast.unparse(func.value)
                if base in ('os.environ', 'environ') and func.attr in ('get', 'setdefault', 'pop'):
                    reader = True
                elif base == 'os' and func.attr == 'getenv':
                    reader = True
            elif isinstance(func, ast.Name):
                if func.id == 'getenv':
                    reader = True
                elif func.id in ('config_local_get', 'config_get', 'config_setting'):
                    reader, upper = True, True
            if reader and node.args:
                name = _env_const(node.args[0], consts)
                if isinstance(name, str):
                    yield name, node.lineno, upper
                continue

        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            value = node.value
            if (isinstance(value, ast.Attribute) and ast.unparse(value) == 'os.environ') \
                    or (isinstance(value, ast.Name) and value.id == 'environ'):
                name = _env_const(node.slice, consts)
                if isinstance(name, str):
                    yield name, node.lineno, False

        if isinstance(node, ast.Compare) and len(node.ops) == 1 \
                and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            right = node.comparators[0]
            if (isinstance(right, ast.Attribute) and ast.unparse(right) == 'os.environ') \
                    or (isinstance(right, ast.Name) and right.id == 'environ'):
                name = _env_const(node.left, consts)
                if isinstance(name, str):
                    yield name, node.lineno, False


def _env_const(node, consts):
    """Resolve a read's key to a string (or a `*`-pattern for an f-string); None — run-time.

    A module constant may hold a tuple (`TOOL_USAGE_SESSION_ENV`), so a subscript of it
    resolves too; a bare non-string constant is returned as-is and the caller skips it.
    """
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id == 'str' and node.args:
        return _env_const(node.args[0], consts)
    if isinstance(node, ast.Subscript):
        base = _env_const(node.value, consts)
        idx = _env_const(node.slice, consts)
        if isinstance(base, (tuple, list)) and isinstance(idx, int) \
                and -len(base) <= idx < len(base):
            return base[idx]
        return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _env_const(node.left, consts), _env_const(node.right, consts)
        return left + right if isinstance(left, str) and isinstance(right, str) else None
    if isinstance(node, ast.JoinedStr):
        parts = []
        for piece in node.values:
            if isinstance(piece, ast.Constant):
                parts.append(str(piece.value))
            elif isinstance(piece, ast.FormattedValue):
                inner = _env_const(piece.value, consts)
                parts.append(inner if isinstance(inner, str) else '*')
            else:
                parts.append('*')
        return ''.join(parts)
    return None


def _hook_card_of(tree) -> tuple:
    """The module's `HOOK` card: (its keys to value nodes, the node); (None, None) — no card.

    A card built another way (`HOOK = dict(...)`, a comprehension) is reported as no card: the
    live check reads it the same static way, and what it cannot read it cannot run.
    """
    for one in tree.body:
        names = ([t.id for t in one.targets if isinstance(t, ast.Name)]
                 if isinstance(one, ast.Assign) else
                 ([one.target.id] if isinstance(one, ast.AnnAssign)
                  and isinstance(one.target, ast.Name) else []))

        if 'HOOK' in names and isinstance(getattr(one, 'value', None), ast.Dict):
            return {key.value: val for key, val in zip(one.value.keys, one.value.values)
                    if isinstance(key, ast.Constant) and isinstance(key.value, str)}, one

    return None, None


def _hook_const(tree, node):
    """The value of a card item: a literal, or a module constant it names; None — unreadable."""
    if isinstance(node, ast.Constant):
        return node.value

    if isinstance(node, ast.Name):
        for one in tree.body:
            if isinstance(one, ast.Assign) \
                    and any(isinstance(t, ast.Name) and t.id == node.id for t in one.targets) \
                    and isinstance(one.value, ast.Constant):
                return one.value.value

    return None


def _hook_card_checks(tree, card: dict, node, path: Path, change: dict) -> list:
    """The card against the registration it stands in: keys, values, name, valve, budget."""
    out = []
    level = CODE_LINT_STOP if _changed_uses(change, node) else CODE_LINT_LOOK
    line = node.lineno
    extra = sorted(set(card) - set(CODE_LINT_HOOK_CARD))

    if extra:
        out.append(_at(str(path), line, 'HOOK', CODE_LINT_HOOK_SHAPE, None,
                       CODE_LINT_HINTS[CODE_LINT_HOOK_SHAPE] + ' — nothing reads '
                       + ', '.join(f'`{one}`' for one in extra), level))

    for key in CODE_LINT_HOOK_CARD[:4]:
        if key not in card:
            out.append(_at(str(path), line, 'HOOK', CODE_LINT_HOOK_SHAPE, None,
                           CODE_LINT_HINTS[CODE_LINT_HOOK_SHAPE] + f' — `{key}` is missing',
                           level))

    way = _hook_const(tree, card.get('kind')) if 'kind' in card else None

    for key, allowed in (('event', CODE_LINT_HOOK_EVENTS), ('kind', CODE_LINT_HOOK_WAYS)):
        if key not in card:
            continue

        value = _hook_const(tree, card[key])

        if not isinstance(value, str) or value not in allowed:
            out.append(_at(str(path), card[key].lineno, 'HOOK', CODE_LINT_HOOK_SHAPE, None,
                           f'`HOOK[{key!r}]` is {value!r} — the card says what `hooks.json` '
                           f'says: one of {", ".join(allowed)}', level))

    if 'matcher' in card \
            and not isinstance(_hook_const(tree, card['matcher']), str):
        out.append(_at(str(path), card['matcher'].lineno, 'HOOK', CODE_LINT_HOOK_SHAPE, None,
                        "`HOOK['matcher']` is a tool-name pattern as `hooks.json` writes it — "
                        "`'Bash'`, `'Write|Edit'`, `''` where the event has no tool", level))

    budget = card.get('budget_ms')

    if budget is not None:
        value = _hook_const(tree, budget)

        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            out.append(_at(str(path), budget.lineno, 'HOOK', CODE_LINT_HOOK_SHAPE, None,
                           f'`HOOK[\'budget_ms\']` is {value!r} — what the hook may take, in '
                           f'milliseconds; the live check measures it against this', level))
        elif value > CODE_LINT_HOOK_BUDGET_CEILING:
            # ⚠ The excuse is a sentence, not a checkbox: an empty or non-string `budget_why`
            # says nothing and silences nothing.
            excuse = _hook_const(tree, card['budget_why']) if 'budget_why' in card else None

            if not (isinstance(excuse, str) and excuse.strip()):
                out.append(_at(str(path), budget.lineno, 'HOOK', CODE_LINT_HOOK_BUDGET, None,
                               CODE_LINT_HINTS[CODE_LINT_HOOK_BUDGET] +
                               f' — the card claims {value} ms', level))

    name = path.stem
    prefixes = _hook_prefixes(_hook_base_of(path))
    # Only an extension `*_gate_*` name still says a kind: the core hooks live
    # directly under `claude_hook/`, their kind is read from the card (`way`).
    said = 'gate' if any(name.startswith(one + 'gate_') for one in prefixes) else None

    if said is not None and way in CODE_LINT_HOOK_WAYS and way != said:
        out.append(_at(str(path), line, 'HOOK', CODE_LINT_HOOK_NAME, None,
                       CODE_LINT_HINTS[CODE_LINT_HOOK_NAME] + f' — the file reads as a {said}, '
                       f'the card says {way!r}', level))

    if way == 'gate':
        valve = card.get('valve')
        value = _hook_const(tree, valve) if valve is not None else None

        if value is None:
            out.append(_at(str(path), line, 'HOOK', CODE_LINT_HOOK_VALVE, None,
                           CODE_LINT_HINTS[CODE_LINT_HOOK_VALVE] + ' — the card has no `valve`',
                           level))
        elif not (isinstance(value, str) and (value.startswith('CLAUDE_HOOK_')
                  or value.startswith('CLAUDE_GATE_'))
                  and value.endswith('_PASS')):
            out.append(_at(str(path), valve.lineno, 'HOOK', CODE_LINT_HOOK_VALVE, None,
                           CODE_LINT_HINTS[CODE_LINT_HOOK_VALVE] + f' — the card says {value!r}',
                           level))

    return out


def _hook_func_checks(tree, path: Path, change: dict, level: str) -> list:
    """The entry function the dispatcher calls: named as the stem, of one `event` parameter."""
    stem = path.stem
    fn = next((one for one in tree.body
               if isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef))
               and one.name == stem), None)

    if fn is None:
        return [_at(str(path), 1, stem, CODE_LINT_HOOK_FUNC, None,
                    CODE_LINT_HINTS[CODE_LINT_HOOK_FUNC] + f' — the module has no `{stem}()`',
                    level)]

    args = [one.arg for one in fn.args.args]

    if args != ['event'] or fn.args.posonlyargs or fn.args.kwonlyargs \
            or fn.args.vararg or fn.args.kwarg:
        return [_at(str(path), fn.lineno, stem, CODE_LINT_HOOK_FUNC, None,
                    CODE_LINT_HINTS[CODE_LINT_HOOK_FUNC] + f' — here it is '
                    f'`{stem}({", ".join(args) or "no parameters"})`',
                    CODE_LINT_STOP if _changed_uses(change, fn) else CODE_LINT_LOOK)]

    return []


def _hook_quiet_checks(tree, path: Path, change: dict) -> list:
    """What a hook leaves to the launcher: the pipes, the exit code, the path, the heavy import.

    The `if __name__` guard is skipped whole — its three lines *are* the CLI, and it is the one
    place a hook is allowed to read stdin and answer with a code.
    """
    out, seen = [], set()
    taken = frozenset(getattr(sys, 'stdlib_module_names', ()))

    def place(node, kind, name, what):
        """One finding per line and rule: a chain of attributes is one fact, not three."""
        spot = (kind, node.lineno)

        if spot in seen:
            return

        seen.add(spot)
        level = CODE_LINT_STOP if _changed_uses(change, node) else CODE_LINT_LOOK
        out.append(_at(str(path), node.lineno, name, kind, None, what, level))

    for one in tree.body:
        if isinstance(one, ast.If) and _is_main_guard(one):
            continue

        if isinstance(one, (ast.Import, ast.ImportFrom)):
            # ⚠ Only the module top: an import inside the function is exactly where the rule
            # wants it — paid on the events that need it, not on every process start.
            top = ((one.names[0].name if isinstance(one, ast.Import)
                    else one.module or '')).split('.')[0]

            if top and top not in taken:
                place(one, CODE_LINT_HOOK_IMPORT, top,
                      CODE_LINT_HINTS[CODE_LINT_HOOK_IMPORT] + f' — `{top}` stands at module top')

        for node in ast.walk(one):
            said = code_dotted_name(node)

            if said in CODE_LINT_HOOK_IO_NAMES:
                place(node, CODE_LINT_HOOK_IO, said, CODE_LINT_HINTS[CODE_LINT_HOOK_IO])
            elif said == '__file__' or said.startswith('sys.path'):
                place(node, CODE_LINT_HOOK_ROOT, said, CODE_LINT_HINTS[CODE_LINT_HOOK_ROOT])

    return out


def _package_checks(root: Path, profile: str, changes) -> list:
    """The trailing underscore on package directories, exactly as `docs/rule/naming.md` states it.

    The project profile is the strict half: packages there **always** keep the trailing
    underscore (`docs/rule/naming.md`: they are top-level names that collide with libraries by
    design). The layer profile checks the collision guard, not the style: a bare layer
    directory must not be a Python keyword or a stdlib module name — where the bare name
    is taken, the underscore stays; where it is provably free, the bare name is correct
    (the 13 renamed packages), and a PyPI lookup a linter must not run decides the rest.
    The hook profile asks neither: under `hooks/` the folder names belong to the hook
    grammar (`docs/rule/pattern_hook.md`), not to the import layout.
    """
    if not root.is_dir():
        return []

    out, seen = [], set()
    taken = frozenset(getattr(sys, 'stdlib_module_names', ()))

    for one in file_walk(root, ('.py',), skip=CODE_LINT_WALK_SKIP, prune=_is_nested_checkout):
        if 'tests' in one.parts:
            continue                      # a suite dir is not a package the rule judges

        folder = one.parent

        if folder == root or folder in seen:
            continue

        seen.add(folder)
        name = folder.name

        if name.startswith('.') or name in CODE_LINT_SKIP:
            continue

        if _is_import_package(folder):
            continue                      # `src/<package>/` carries the name of the package

        if profile == 'hook' or profile == 'project' and CODE_LINT_HOOK_HOME in folder.parent.parts:
            # The hook tree's own grammar: a subject folder, and the role folders below it.
            # `rule/naming.md` keeps silent about these names on purpose — a hook folder is not
            # an importable project package, and a trailing underscore there would only break the
            # path the launcher lays. The subjects are the name prefixes' own words: the base
            # ones and the plugin manifest's (`_hook_prefixes`).
            subjects = {one.rstrip('_') for one in _hook_prefixes(_hook_base_of(root))}
            bad = name not in CODE_LINT_HOOK_ROLES and name not in subjects
            why = (f'`{name}/` — under `hooks/` and `hook_/` the folders are a subject (`claude_hook`, '
                   f'or the plugin manifest\'s own `claude_<name>`) or the role '
                   f'below it (`gate`, `hook`)') if bad else ''
        elif profile == 'project':
            bad = not name.endswith('_')
            why = f'`{name}/` — project packages always keep the trailing underscore'
        else:
            bare = name.rstrip('_')
            bad = name == bare and (bare in taken or keyword.iskeyword(bare))
            why = (f'`{name}/` — the bare name collides with '
                   f"{'a stdlib module' if bare in taken else 'a keyword'}, the "
                   f'underscore stays (rule 2 of docs/rule/naming.md)') if bad else ''

        if bad:
            fresh = changes is None or any(_change_of(one, changes)['new']
                                          for one in folder.glob('*.py'))
            out.append(_at(str(folder), 1, name, CODE_LINT_PACKAGE_DIR, None,
                           CODE_LINT_HINTS[CODE_LINT_PACKAGE_DIR] + ' — ' + why,
                           CODE_LINT_STOP if fresh else CODE_LINT_LOOK))

    return out


def _is_import_package(folder: Path) -> bool:
    """Whether the folder is the import package of a repository: `src/<package>/` with its initializer."""
    return folder.parent.name == 'src' and (folder / '__init__.py').is_file()


def _under_root(path: Path, root: Path) -> tuple:
    """The path parts of the file below the tree root; empty when there is no tree."""
    try:
        return path.relative_to(root if root.is_dir() else path.parent).parts
    except ValueError:
        return ()


def _has_search(doc: str) -> bool:
    """Does this docstring carry a well-typed `Search:` line (the catalog's own regex)."""
    return any(TOOL_CATALOG_SEARCH_ROW.match(one) for one in doc.splitlines())


def _docstring_literal(node):
    """The docstring literal of a module or a definition — with its line span; None if absent.

    ⚠ Not `ast.get_docstring`: the misspelled-marker lane speaks in **line numbers**, and
    to say "this docstring's Search line is broken, do not also call it missing" the
    check needs the span of the literal, which the value alone does not carry.
    """
    body = getattr(node, 'body', ())

    if body and isinstance(body[0], ast.Expr) \
            and isinstance(getattr(body[0], 'value', None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[0].value

    return None


def _typos_inside(typo_lines: set, lit) -> bool:
    """Does this docstring hold a misspelled marker — the typo lane has already reported it."""
    return any(lit.lineno <= one <= (lit.end_lineno or lit.lineno) for one in typo_lines)


def _grammar_breaks(name: str, prefix: str) -> bool:
    """Is an action word standing **before the end** of the function name."""
    tail = name[len(prefix):].lstrip('_') if name.startswith(prefix) else name
    words = [one for one in tail.split('_') if one]

    while words and words[-1] in CODE_LINT_QUALIFIERS:
        words.pop()

    # The action is allowed to be the last word; anywhere before it is the reverse
    # order §1 rule 2 forbids (`save_log` must read `log_save`).
    return any(one in CODE_LINT_ACTIONS for one in words[:-1])


def _has_main_guard(body: list) -> bool:
    """Does the module run as a CLI at all: a top-level `if __name__` check."""
    return any(isinstance(one, ast.If) and _is_main_guard(one) for one in body)


def _profile_of(path: Path) -> str:
    """Which tree this path belongs to: a hook tree, the layer's `src/clacoto`, a project's `.clacoto`."""
    parts = str(path.resolve()).split('/')

    below = parts[parts.index('hook_') + 1:] if 'hook_' in parts else []

    if 'hooks' in parts[1:] or len(below) > 1 or (below and path.is_dir()):
        # Anywhere under a `hooks/` tree — also when the spot is one of its folders — and under a
        # folder of `hook_/`, where the hooks stand beside their registration. The trailing
        # underscore of the project profile would ask for `claude_hook_/`, and the launcher path
        # that reads `claude_hook` would stop working with it.
        return 'hook'

    if {'src', 'clacoto'} <= {one.lower() for one in parts}:
        return 'layer'

    return 'project'


def _at(file: str, line: int, name: str, kind: str, changes, what: str,
        level: str = None, docstring: bool = False) -> dict:
    """A finding row — the same shape for every rule, so callers never special-case.

    A caller that already resolved the level (a definition-level rule, checked against
    the node's own lines) passes it; a line-level caller passes `changes` and the file's
    changedness decides. A docstring rule passes `docstring=True` to judge by the full
    ranges (the edited docstring counts), not the docstring-stripped code reading. The
    severity knob (`CODE_LINT_STOP_ALWAYS`) outranks both readings: a named kind is `stop`
    everywhere.
    """
    if level is None:
        level = (_level_of(_change_of(Path(file), changes), docstring=docstring)
                 if changes is not None else CODE_LINT_STOP)

    if kind in CODE_LINT_STOP_ALWAYS:
        level = CODE_LINT_STOP           # the knob: this rule is no longer debt, it is a wall

    return {'file': file, 'line': line, 'name': name, 'kind': kind, 'level': level,
            'what': what, 'scope': 'module'}


def _changed_uses(change: dict, node=None, docstring: bool = False) -> bool:
    """Was this definition (or, without a node, this file) added or changed.

    The ranges are move-aware (`code_change_map`): a line that only moved is not in them,
    so a definition that changed place alone owes nothing as new. The code rules read
    `code_ranges` — a docstring-only edit is not a code change, so a definition whose sole
    edit is its docstring owes nothing here. The docstring rules pass `docstring=True` to
    judge by the full `ranges`, where the edited docstring still counts.
    """
    if change.get('new'):
        return True

    ranges = change.get('ranges', ()) if docstring else change.get(
        'code_ranges', change.get('ranges', ()))

    if node is None:
        return bool(ranges)

    return any(node.lineno <= last and start <= (node.end_lineno or node.lineno)
               for start, last in ranges)


def _docstring_only(change: dict) -> bool:
    """Did the file change, but only in its docstrings — code lines untouched.

    The order rules block by inheritance, yet a docstring edit must not drag the old
    private-above-public debt into a stop: such a change reads as `look`, while an
    untouched file (no change at all) and a real code edit keep the inherited `stop`.
    """
    return (bool(change.get('ranges')) and not change.get('new')
            and not bool(change.get('code_ranges', change.get('ranges'))))


def _docstring_region_changed(change: dict, lo: int, hi: int) -> bool:
    """Did the change touch the docstring region `[lo, hi]` — the docstring rules' reading.

    A new file owes its docstring whole; otherwise the full (docstring-keeping) ranges
    must overlap the region. A docstring edit elsewhere in the file does not promote this
    one: the module docstring is not changed by a function's Search line.
    """
    if change.get('new'):
        return True

    return any(start <= hi and lo <= last for start, last in change.get('ranges', ()))


def _level_of(change: dict, docstring: bool = False) -> str:
    """The level of a file-level finding: `stop` when the file has changed lines, else `look`."""
    return CODE_LINT_STOP if _changed_uses(change, docstring=docstring) else CODE_LINT_LOOK


def _change_of(path, changes) -> dict:
    """How git sees this file: new, touched with added line ranges, or untouched."""
    if changes is None:
        return {'new': True, 'ranges': []}

    return changes.get(str(Path(path).resolve()), {'new': False, 'ranges': []})


def _file_check(path: Path) -> list:
    """Order violations of one file: the module body, the class bodies, the hook's place."""
    try:
        text = path.read_text(encoding='utf-8')
    except (UnicodeDecodeError, OSError):
        return []

    return _text_check(text, str(path))


def _text_check(text: str, path: str) -> list:
    """The order check over source text — the fix verifies its rewrite with it before writing."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []

    out = _body_check(tree.body, path, 'module')

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            out.extend(_body_check(node.body, path, node.name))

    out.extend(_main_check(tree.body, path))

    for one in out:
        one['level'] = CODE_LINT_STOP
        one['what'] = (f"public below private `{one['after']}` "
                       f"(line {one['after_line']})"
                       if one['kind'] == CODE_LINT_PUBLIC_LATE
                       else 'the `__main__` hook must be the very last line')

    return out


def _body_check(body: list, path: str, scope: str) -> list:
    """Public definitions standing below the first private one."""
    private = None
    out = []

    for node in body:
        name = _name_of(node)

        if not name:
            continue

        if name.startswith('_') and not name.startswith('__'):
            # ⚠⚠ The private section is opened by **a definition only**, not by a
            # constant. A private constant lives in the header next to the publics —
            # that is where its place is: it is declared before whoever reads it. If we
            # counted it as the start of the private part, the whole file below the header
            # would turn out to be a "violation": on the shared layer that gave 43 files,
            # almost all false.
            if private is None and isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                private = (name, node.lineno)

            continue

        # ⚠ Dunders (`__init__`, `__str__`) are not counted as private: their place is
        # set by another rule — they stand first among the methods, and the ban
        # "public after private" does not apply to them.
        if name.startswith('__'):
            continue

        if private is not None:
            out.append({'file': path, 'line': node.lineno, 'name': name,
                        'kind': CODE_LINT_PUBLIC_LATE,
                        'after': private[0], 'after_line': private[1],
                        'scope': scope})

    return out


def _main_check(body: list, path: str) -> list:
    """The `if __name__ == '__main__'` hook must be the last thing in the file.

    ⚠⚠ This is exactly what the recipe from the rules does not see. A hook in the middle
    gives a module that **imports** and passes in the tests, while a CLI run falls with
    `NameError`: the lower private definitions do not exist yet at the moment of the call.
    """
    place = None

    for index, node in enumerate(body):
        if isinstance(node, ast.If) and _is_main_guard(node):
            place = (index, node.lineno)

    if place is None or place[0] == len(body) - 1:
        return []

    tail = [_name_of(one) or type(one).__name__ for one in body[place[0] + 1:]]

    return [{'file': path, 'line': place[1], 'name': '__main__',
             'kind': CODE_LINT_MAIN_LATE,
             'after': ', '.join(one for one in tail if one)[:80],
             'after_line': 0, 'scope': 'module'}]


def _is_main_guard(node: ast.If) -> bool:
    """Is this the `if` the file is run through directly."""
    test = node.test

    if not isinstance(test, ast.Compare) or not isinstance(test.left, ast.Name):
        return False

    return test.left.id == '__name__'


def _name_of(node) -> str:
    """The name of a definition or a module constant. Empty — not a definition.

    ⚠ Constants are looked at on par with functions: the rule is about reading order, and
    `SOME_CONST` below a private function reads just as badly as a `def` would.
    """
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name

    if isinstance(node, ast.Assign):
        for target in node.targets:
            if isinstance(target, ast.Name):
                return target.id

    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return node.target.id

    return ''


def _fix_file(path: Path, write: bool) -> tuple:
    """One file: (report lines, unified diff). The diff is filled only when `write` is False.

    ⚠ The rewrite is verified (parses, no findings) BEFORE it is written — a bad move
    never lands on disk, so "revert" means "was never written".
    """
    found = _file_check(path)

    if not found:
        return [], ''

    try:
        raw = path.read_bytes()
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        text = raw.decode(encoding)
        tree = ast.parse(text)
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        return [f'{path}: manual: unreadable ({exc})'], ''

    nodes = tree.body
    lines = text.splitlines(keepends=True)
    eol = '\r\n' if '\r\n' in text else '\n'

    # Block i = the lines from the previous statement's end through this statement's
    # end: the leading blank lines and comments travel with the definition they introduce.
    spans, prev_end = [], 0

    for node in nodes:
        start = node.lineno - 1

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and node.decorator_list:
            start = min(start, node.decorator_list[0].lineno - 1)

        spans.append((start if not spans else prev_end, start, node.end_lineno))
        prev_end = node.end_lineno

    preamble = ''.join(lines[:spans[0][1]]) if spans else text
    tail = ''.join(lines[prev_end:])
    blocks = [''.join(lines[begin:end]) for begin, _, end in spans]

    # The anchor — the last public definition; the moved group lands right below it.
    anchor = None

    for index, node in enumerate(nodes):
        name = _name_of(node)

        if name and not name.startswith('_'):
            anchor = index

    moved = [index for index, node in enumerate(nodes)
             if anchor is not None and index < anchor
             and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
             and node.name.startswith('_') and not node.name.startswith('__')]

    guard = None

    for index, node in enumerate(nodes):
        if isinstance(node, ast.If) and _is_main_guard(node):
            guard = index

    move_guard = guard is not None and guard != len(nodes) - 1

    if not moved and not move_guard:
        return [f'{path}: manual: findings are inside class bodies, a top-level move '
                f'cannot fix them ({found[0]["name"]} in {found[0]["scope"]})'], ''

    # ⚠⚠ Safety: everything that stays ABOVE the moved group must not need a moved
    # name at definition time. Nodes below the anchor keep their place below the group;
    # the hook goes to the very end — both are safe by position.
    future_annotations = any(
        isinstance(node, ast.ImportFrom) and node.module == '__future__'
        and any(alias.name == 'annotations' for alias in node.names) for node in nodes)
    moved_names = {nodes[index].name for index in moved}
    moved_set = set(moved)

    for index, node in enumerate(nodes):
        if index in moved_set or (move_guard and index == guard):
            continue

        if anchor is not None and index > anchor:
            continue

        used = _def_time_names(node, future_annotations) & moved_names

        if used:
            name = sorted(used)[0]
            consumer = _name_of(node) or type(node).__name__
            return [f'{path}: manual: {name} is needed at definition time of '
                    f'{consumer} (line {node.lineno}) — move by hand'], ''

    order = []

    for index in range(len(nodes)):
        if index in moved_set or (move_guard and index == guard):
            continue

        order.append(index)

        if index == anchor:
            order.extend(moved)

    if move_guard:
        order.append(guard)

    new_text = _fix_join(preamble, blocks, order, nodes, tail, eol)

    if not new_text.endswith(('\n', '\r')) and text.endswith(('\n', '\r')):
        new_text += eol

    if new_text.endswith(('\n', '\r')) and not text.endswith(('\n', '\r')):
        new_text = new_text[:-len(eol)] if new_text.endswith(eol) else new_text[:-1]

    try:
        ast.parse(new_text)
    except SyntaxError as exc:
        return [f'{path}: manual: rewrite did not parse ({exc}) — left unchanged'], ''

    left = _text_check(new_text, str(path))

    if left:
        return [f'{path}: manual: rewrite left findings ({left[0]["name"]}) — '
                f'left unchanged'], ''

    report = []

    if moved:
        names = ', '.join(nodes[index].name for index in moved)
        report.append(f'{path}: moved {names} below {_name_of(nodes[anchor])}')

    if move_guard:
        report.append(f'{path}: __main__ moved to the end')

    diff = ''

    if write:
        path.write_bytes(new_text.encode(encoding))
    else:
        diff = ''.join(difflib.unified_diff(
            text.splitlines(keepends=True), new_text.splitlines(keepends=True),
            fromfile=str(path), tofile=str(path)))

    return report, diff


def _fix_join(preamble: str, blocks: list, order: list, nodes: list, tail: str,
              eol: str) -> str:
    """Assemble the blocks in the new order; two blank lines between top-level defs."""
    parts = [preamble]

    for place, index in enumerate(order):
        text = blocks[index]

        if not place and not preamble:
            # The old first block travelled down; the file must not open with blank lines.
            head = text.splitlines(keepends=True)
            skip = 0

            while skip < len(head) and not head[skip].strip():
                skip += 1

            text = ''.join(head[skip:])

        if place:
            prev = nodes[order[place - 1]]
            here = nodes[index]
            defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

            if isinstance(prev, defs) and isinstance(here, defs):
                head = text.splitlines(keepends=True)
                skip = 0

                while skip < len(head) and not head[skip].strip():
                    skip += 1

                if skip != 2:
                    text = eol * 2 + ''.join(head[skip:])

            if not parts[-1].endswith(('\n', '\r')):
                parts[-1] += eol

        parts.append(text)

    return ''.join(parts) + tail


def _def_time_names(node, future_annotations: bool) -> set:
    """Names the node evaluates at definition time — not inside function bodies.

    A function body runs at call time, when the whole module is assembled; decorators,
    default arguments, annotations (without `from __future__ import annotations`), base
    classes, class attributes and module-level statements run at import — a private
    name there pins the definition above its consumer.
    """
    names = set()

    def add(expr):
        if expr is None:
            return

        for one in ast.walk(expr):
            if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Load):
                names.add(one.id)

    def signature(func):
        for decorator in func.decorator_list:
            add(decorator)

        args = func.args

        for default in list(args.defaults) + [one for one in args.kw_defaults if one]:
            add(default)

        if not future_annotations:
            for arg in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs):
                add(arg.annotation)

            if args.vararg:
                add(args.vararg.annotation)

            if args.kwarg:
                add(args.kwarg.annotation)

            add(func.returns)

    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        signature(node)
    elif isinstance(node, ast.ClassDef):
        for decorator in node.decorator_list:
            add(decorator)

        for base in node.bases:
            add(base)

        for keyword in node.keywords:
            add(keyword.value)

        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                signature(stmt)
            elif isinstance(stmt, ast.ClassDef):
                names.update(_def_time_names(stmt, future_annotations))
            else:
                add(stmt)
    elif not isinstance(node, (ast.Import, ast.ImportFrom)):
        # A module-level statement executes at import: assignments (`__all__`, type
        # aliases), calls, `if`/`try` blocks — everything they name is needed then.
        add(node)

    return names


def _main(argv: list) -> int:
    """The CLI behind both names — the deprecated alias calls it, so parsing lives once."""
    parser = argparse.ArgumentParser(
        description='Check a file or a tree against the tool pattern: order, names, '
                    'docstrings, Search lines, tests, CLI — and the test profile over '
                    '*_test.py (docs/rule/pattern_test.md).')
    parser.add_argument('root', help='file or tree')
    parser.add_argument('--full', action='store_true',
                        help='list the whole debt, not only what must be fixed now')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--profile', choices=('layer', 'project', 'hook'),
                        help='which naming profile; empty — picked from the path (a `hooks/`'
                             ' tree takes the hook one)')
    parser.add_argument('--check', action='store_true',
                        help='only report, write nothing (the default behaviour)')
    parser.add_argument('--fix', action='store_true',
                        help='move private definitions below publics, __main__ to the end')
    parser.add_argument('--dry', action='store_true',
                        help='with --fix: show a unified diff, write nothing')
    parser.add_argument('--coverage', action='store_true',
                        help='report public functions no test references by name (T9); '
                             'a hint, never a check — exits 0')
    args = parser.parse_args(argv)

    if args.dry and not args.fix:
        print('error: --dry needs --fix', file=sys.stderr)
        return 2

    try:
        if args.coverage:
            rows = code_lint_coverage(args.root)

            if args.json:
                import json

                print(json.dumps(rows, ensure_ascii=False, indent=2))
            elif not rows:
                print('coverage by name: every public function is mentioned by a test')
            else:
                for row in rows:
                    print(f"{row['file']}: {', '.join(row['names'])}")

                print(f'\nmodules with unmentioned public functions: {len(rows)}')

            return 0                       # a hint, never a check

        if args.fix:
            got = code_lint_fix(args.root, dry=args.dry)
            print('\n'.join(got) if got else 'order is correct: nothing to move')
            # A refusal ("manual:") means the check still blocks — the exit code says so.
            return 1 if any(': manual:' in one for one in got
                            if not one.startswith('--- ')) else 0

        found = code_lint(args.root, profile=args.profile)
    except RuntimeError as err:
        print(f'error: {err}', file=sys.stderr)
        return 2

    got = [one for one in found if args.full or one['level'] == CODE_LINT_STOP]

    if args.json:
        import json

        print(json.dumps(got, ensure_ascii=False, indent=2))
    else:
        print(code_lint_format(found, args.full))

    # ⚠ The exit code — so the check can be put into a hook or CI:
    # "found" must differ from "not found" without parsing the text. Advisory debt alone
    # never fails the run: only `stop` findings hold the check.
    return 1 if any(one['level'] == CODE_LINT_STOP for one in found) else 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
