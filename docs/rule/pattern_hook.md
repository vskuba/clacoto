# Hook pattern — the one shape of a Claude Code hook (`code_lint`, profile `hook`)

> A hook is one function of the event, named as its file, with a `HOOK` card saying where it hangs.
> One dispatcher process per event imports every hook and calls that function; the card and the
> dispatcher tables are read from the same registration.

Search: hook module shape, HOOK card keys, Claude Code hook rules, hook function name, hook registration check

The hook profile of `src/clacoto/code_/code_lint.py` judges this shape; the live `hooks` line of
`deploy_precheck` checks the wiring. The protocol itself — stdin JSON, exit codes, the transcript
tail — is `docs/tool/claude_hook_protocol.md`; the dispatcher and how to register a hook are on
[`docs/guide/hook_dispatcher.md`](../guide/hook_dispatcher.md); choosing `budget_ms` is on
[`docs/rule/pattern_hook_budget.md`](pattern_hook_budget.md).

## 1. What it is for

A hook is called dozens of times in one turn, so a fresh interpreter per hook is too expensive and
a module that reads stdin itself cannot be imported twice into one dispatcher. One shape fixes both:
the hook is an importable function and one process per event calls all of them. The `HOOK` card
says where the hook hangs, how long it may take and whether it can be muted, without importing it.

## 2. What counts as one

A hook is a module of a `hooks/` tree that the repo's `hooks/hooks.json` references, or that
carries a module-level `HOOK` card. A helper module under `hooks/` — the shared shim, plumbing, a
module the wiring does not reference and that has no card — is an ordinary tool and owes
`pattern_tool.md`. A `*_test.py` under `hooks/` is a test and gets `pattern_test.md`.

The card has four required keys — `event`, `matcher`, `kind`, `budget_ms` — plus `valve` for a gate
and `budget_why` when the budget is over 1 s. `event` is one of `PreToolUse`, `PostToolUse`,
`UserPromptSubmit`, `Notification`, `Stop`, `SubagentStop`, `SessionStart`, `SessionEnd`,
`PreCompact`; `kind` is `gate` or `show`. The file name says the kind: a gate is
`claude_hook_policy_*`; a show is `claude_hook_*`. An extension
uses its manifest's own subject `claude_<name>_` with the same grammar.

## 3. Where it lives

The layer's hooks are under `src/clacoto/hook_/claude_hook/**` (the old `gate/` alias lives beside them), an
extension's under its own `src/<package>/hook_/claude_<name>/**`. The next-door
test is `<stem>_test.py`. The dispatcher is in `src/clacoto/clacoto/clacoto_hook.py`; the
registration is `HOOKS` in `src/<package>/hook_/hook.py`, one place in every package — one `HookRecord` per `(name, event)`,
discovered through the `clacoto.hooks` entry point — and the dispatcher tables are derived from
it. `hooks/hooks.json` is generated from them and must not be edited by hand. The live check is
`python -m clacoto.deploy_.deploy_hooks .`; the page of the `deploy_precheck` `hooks` line is
`docs/tool/deploy_precheck.md` § 6; the live `hooks` rows of the shape are in § 6.

## 4. The shape

Complete sample — `src/clacoto/hook_/claude_hook/claude_hook_tool_usage.py` and its next-door test:

```python
"""`PostToolUse` hook on Bash: tool launches from the command — into the statistics journal.

Search: journal a bash tool run, record a tool from a command line, tool_usage hook event
"""
HOOK = {'event': 'PostToolUse', 'matcher': 'Bash', 'kind': 'show', 'budget_ms': 400}


def claude_hook_tool_usage(event: dict) -> dict:
    """Record the launches the command text holds; the answer is always silent.

    Search: write tool runs to the stats journal, answer of a record check, tool_usage hook event
    """
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_log

    tool_usage_bash_log(event)
    return {}


if __name__ == '__main__':
    import sys
    from pathlib import Path

    layer_root = str(Path(__file__).resolve().parents[2])
    sys.path.insert(0, layer_root)
    sys.path.insert(0, layer_root + '/src')
    sys.path.insert(0, layer_root + '/hooks')
    sys.path.insert(0, layer_root + '/scripts')
    import os
    os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)
    import clacoto_tools.path
    clacoto_tools.path.clacoto_path_demote(__file__)
    from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli

    raise SystemExit(claude_hook_cli(claude_hook_tool_usage, HOOK))
```

```python
"""Checks for claude_hook_tool_usage: a minimal event returns a silent answer."""

from claude_hook_tool_usage import claude_hook_tool_usage


def test_claude_hook_tool_usage_answers_silent(monkeypatch):
    """A minimal event returns an empty answer and never raises."""
    monkeypatch.setattr('clacoto.tool_.tool_usage_bash.tool_usage_bash_log', lambda event: True)
    assert claude_hook_tool_usage({'tool_input': {'command': 'ls'}}) == {}
```

- The entry function is the file stem, takes exactly one `event: dict` parameter and returns a
  `dict`. A `gate` returns the block object or `{}`; a `show` returns `{'systemMessage': …}` or `{}`.
- The `HOOK` card is written literally, not built by a call or comprehension — the validator and
  the live check read it statically. `matcher` is the tool-name pattern `hooks.json` writes.
- A gate carries `valve`: the `CLAUDE_HOOK_<WHAT>_PASS` variable that removes it (the old
  `CLAUDE_GATE_<WHAT>_PASS` spelling still answers). A `show` has no valve. Over 1 s a card
  carries `budget_why`, a non-empty sentence.
- The module top imports only the standard library. Layer imports, project tools and heavy
  libraries are imported inside the function, on the events that need them.
- The launcher lays the floors; the module body never finds the layer root (`__file__` walking,
  `sys.path`). The `__main__` shim is the one place that bootstrap stays, because a hook file is
  still run by path.
- The shim calls `claude_hook_cli(<stem function>, HOOK)`; the function holds no stdin, print or exit.
- The next-door test calls the function with a minimal event and with `{}` or a broken one; both
  answer without an exception. Patch the core's function, not a core name in the hook.
- The function writes only under its own `~/.cache` directory and reads probe and session flags
  through the core helpers. The live check runs it with a temporary `HOME`; own breakage is the
  shim's and dispatcher's `try`, and a traceback fails the live check.

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `public_after_private` | stop | lint | the entry function stands above private helpers | the hook's one function is the first thing a reader looks for; helpers follow (`rule/code_layout.md` §1) |
| `main_not_last` | stop | lint | the `__main__` guard is the very last block | a guard above a helper raises `NameError` when the hook runs by path (`rule/code_layout.md` §2) |
| `module_docstring` | stop | lint | the module docstring opens with a one-line summary | the first line is the title a search displays (`guide/project_tools.md`) |
| `search_line` | stop | lint | the module docstring and the entry function carry a `Search:` line | the catalog finds a hook by the same line as a tool |
| `cyrillic` | stop | lint | hook names and keys use Latin letters and English words | Cyrillic hook names break search and need a layout change (`rule/code_latin.md` §1) |
| `folder_word` | stop | lint | the stem continues the hook subject folder above it | the hook folder is the subject prefix, so the stem must carry it (`rule/code_folders.md` §1) |
| `function_prefix` | stop | lint | the public function starts with the file's namespace | the dispatcher calls `<stem>`, so the prefix and the name are the registration |
| `function_grammar` | stop | lint | objects come first and the action last | the object names the hook area and the verb names its action (`rule/code.md` §2.1) |
| `file_action` | stop | lint | a hook file names its subject; the action is the function | a file names its subject and its functions add their actions (`rule/code.md` §2.1) |
| `package_dir` | stop | lint | a hook folder is a subject (`claude_hook` or the manifest's own) or a role (`gate`, `hook`) | the underscore would break the path the launcher lays |
| `env_registry` | stop | lint | a hook env read names a variable declared in `config_.config_env` or the extension registry | a file, the linter and its generated page all read the same registry (`rule/env_config.md` §6) |
| `alias_use` | stop | lint | the same as for a tool | [`pattern_tool.md`](pattern_tool.md) § 5 |
| `alias_registration` | stop | lint | the same as for a tool | [`pattern_tool.md`](pattern_tool.md) § 5 |
| `test_file` | stop | lint | a `<stem>_test.py` stands next to the hook, with a minimal and a broken event | the hook's test travels beside it, proving the event contract |
| `hook_registry` | stop | lint | the module has a literal `HOOK` card with the required keys, known event and kind, valid matcher and positive `budget_ms` | the card is what the dispatcher and the live check read; a missing key makes registration lie |
| `hook_budget` | stop | lint | a `budget_ms` over 1 s carries a non-empty `budget_why` string | a hook runs on every tool call; over a second needs a reason in the card |
| `hook_valve` | stop | lint | a gate's card carries a `CLAUDE_HOOK_<WHAT>_PASS` valve | a broken gate without one blocks all work |
| `hook_name` | stop | lint | the name prefix says `gate` or `show` as the card's `kind` does | the prefix is the registration: `claude_hook_` or the plugin's own subject |
| `hook_func` | stop | lint | the file stem names a top-level `<stem>(event)` function of one parameter | the dispatcher imports `<stem>` and calls it; no such function means nothing to call |
| `hook_io` | stop | lint | no `print`, `sys.stdout`, `sys.stdin` or `sys.exit` outside the `__main__` shim | the shim owns the pipe and the exit code; a hook that prints or exits steps on it |
| `hook_import` | stop | lint | the module top imports only the standard library; layer and heavy imports sit inside the function | the dispatcher pays a module-top import on every event, even when the hook skips |
| `hook_root` | stop | lint | no `__file__` walk or `sys.path` in the module body; the `__main__` shim may bootstrap | the launcher lays the floors; finding the root again breaks in a plugin |
| `hooks` | stop | live | the registered path exists, the `HOOK` card's event matches the wiring, and every hook runs without a traceback, exit `1`, non-JSON answer, or a show exiting `2`; an overrun stops only when the fastest of five cold runs is past twice the budget on a quiet machine | the suite never asks whether the wiring still points at the hooks, and both breaks look like a working agent |
| `hooks` | look | live | an unregistered hook, a registered file with no card, a median over budget, a budget over 5x the median, or a busy machine's load | a hook nobody calls does nothing, and a budget that is too loose waves a regression through |

## 6. Exceptions

Every hook lint rule is `look` on a file the change did not touch and `stop` when the change touches
the card, the function or the quiet body; the live `hooks` rows run on the whole registry and carry
their own levels. A helper under `hooks/` that is not wired and has no card is
a tool, not a hook; a hook's `*_test.py` is a test. `cli_help` stands down for a hook because a
hook has no flags.

The live check is failure-soft by design: a hook that raises prints one line to `stderr` and lets
the call through. A gate's valve is the deliberate way to mute it, and `budget_why` is the way to
claim a budget over 1 s. A budget at or below 1 s needs no excuse.

## 7. Moving old ones

Old hooks outside this shape are debt at `look`, not a wall: every finding over an untouched file
is advisory. A hook is moved when someone opens it:

1. Rename the entry function to the file's stem, make it take exactly `event: dict` and return a
   `dict` (`''` becomes `{}`, a remark becomes `{'systemMessage': …}`, a refusal is the block object).
2. Add the literal `HOOK` card; make `event`, `matcher` and `kind` say what `hooks.json` says.
3. Move layer imports from the module top into the function; leave the standard library at the top.
4. Move the `sys.path` / `clacoto_tools.path` bootstrap into the `__main__` shim and call
   `claude_hook_cli(<stem>, HOOK)` there.
5. A gate: add the `valve` name it reads. A budget over 1 s: add the `budget_why` sentence.
6. Add the next-door test: a minimal event and `{}` or a broken one, both answers with no exception;
   patch the core function, not a name in the hook module.
7. Run `PYTHONPATH=src:. python -m clacoto.deploy_.deploy_hooks .` and the hook's test.

The registration moves with the hook: a `HookRecord` for its `(name, event)` lands in `HOOKS`
(`src/clacoto/hook_/hook.py`), the `clacoto.hooks` entry point names the module, and the
`CLACOTO_HOOK_EVENTS` row is derived from the records. How to register a new one is on
[`docs/guide/hook_dispatcher.md`](../guide/hook_dispatcher.md); how to choose its budget is on
[`pattern_hook_budget.md`](pattern_hook_budget.md).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f48c991e
-->
