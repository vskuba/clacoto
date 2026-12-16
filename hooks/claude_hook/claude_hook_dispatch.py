"""One hook process per event: all checks of the event go through one parsed stdin.

Instead of a list of commands in settings.json — one dispatcher command with the group name:

    python3 hooks/claude_hook/claude_hook_dispatch.py pre-bash

The idea: every hook is a freshly started python, its own stdin and its own JSON parsing, while
the event is **one** JSON on the pipe. The dispatcher parses it once and walks the group's
checks, without starting a spare interpreter for each. Nothing changes for the agent: the first
find — into stderr, code `2` as before, on own breakage — pass.

## Groups

| Group       | Event + tool         | Checks, in order                    |
|-------------|----------------------|-------------------------------------|
| `pre-write` | PreToolUse, edit     | search-first, tool-exists, shadow gate |
| `pre-bash`  | PreToolUse, Bash     | search-first, deploy gate, stray-file gate |
| `post-bash` | PostToolUse, Bash    | recipe hint, journal                |

⚠ Checks are not imported all up front: each — in its turn and only when
its tool is called. On `pre-write` the deploy gate module need not load, on
`pre-bash` — the "tool exists" module.

## The rules — the same as for any hook (`claude_hook`)

* not this tool, unparseable input → pass silently (`claude_hook_wanted`);
* a check broke → a line in stderr, **the rest of the group's checks go on**:
  one stumble must not silence half the event;
* the first non-empty find → stderr and code `2`, the remaining checks do not run: the call
  is already cancelled, Claude Code does not listen for second remarks.

⚠ The order of checks in the table — the order of their answers, as if the hooks were
registered by separate commands: "search first" must have time to speak
before the deploy gate.

## How it is used

`project_setup --claude-hooks` writes the dispatcher commands instead of the separate commands
of the same group's gates; foreign commands in settings.json are not touched. A check into a group —
a string in `CLAUDE_HOOK_DISPATCH_GROUPS` and a record in `CLAUDE_HOOK_DISPATCH_CHECKS`;
the table sets both the order and the files the registration replaces.

Two shapes live in this table during the migration (`docs/hook_pattern.md`): a check of the old
one answers with a string of the reason, a hook of the new one — with the answer object. The
table says which is which by its key: `look` for the old shape, `func` for the new one.

Search: hook dispatch one process per event, group of checks order, answer of both hook shapes
"""
import importlib
import json
import sys
from pathlib import Path

# ⚠ Loading via `spec_from_file_location` (what the suite does) does not put the layer root
# on the search path by itself, while running a file by path — does, through sys.path[0].
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — own directory below the floors: claude_hook.py does not shadow the package
from claude_hook.claude_hook import (CLAUDE_HOOK_BLOCK, CLAUDE_HOOK_PASS,   # noqa: E402
                                      claude_hook_input, claude_hook_said, claude_hook_wanted)
# One merged JSON per call is the core dispatcher's rule (docs/hook_pattern.md) — the same
# merge, so the two dispatchers never diverge in the shape they print (#31658: one output form).
from clacoto.clacoto.clacoto_hook import clacoto_hook_answer_merge          # noqa: E402

# Checks: the group name calls by the `file` string — by the same string the registration finds
# and replaces the old separate commands. `look` — the check of the old shape, the string answer,
# the same `_look` that `main()` of its own module uses; `func` — the hook of the new shape,
# named as its file's stem and answering with a dict (`docs/hook_pattern.md`).
CLAUDE_HOOK_DISPATCH_CHECKS = {
    # The `tools` mirror the matcher the group is registered under: the pre-write matcher says
    # `MultiEdit`, and all three gates answer it — they read `tool_input.file_path`, and
    # `tool_exists` reads the batch pieces of `edits` too.
    'find_first': {'file': 'hooks/claude_hook/gate/claude_hook_gate_find_first.py',
                   'module': 'claude_hook.gate.claude_hook_gate_find_first',
                   'func': 'claude_hook_gate_find_first',
                   'tools': ('Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Bash')},
    'tool_exists': {'file': 'hooks/claude_hook/gate/claude_hook_gate_tool_exists_check.py',
                    'module': 'claude_hook.gate.claude_hook_gate_tool_exists_check',
                    'func': 'claude_hook_gate_tool_exists_check',
                    'tools': ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')},
    'tool_shadow': {'file': 'hooks/claude_hook/gate/claude_hook_gate_tool_shadow.py',
                    'module': 'claude_hook.gate.claude_hook_gate_tool_shadow',
                    'func': 'claude_hook_gate_tool_shadow',
                    'tools': ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')},
    'deploy': {'file': 'hooks/claude_hook/gate/claude_hook_gate_deploy.py',
               'module': 'claude_hook.gate.claude_hook_gate_deploy',
               'func': 'claude_hook_gate_deploy', 'tools': ('Bash',)},
    'stray_file': {'file': 'hooks/claude_hook/gate/claude_hook_gate_stray_file.py',
                   'module': 'claude_hook.gate.claude_hook_gate_stray_file',
                   'func': 'claude_hook_gate_stray_file', 'tools': ('Bash',)},
    'recipe_show': {'file': 'hooks/claude_hook/claude_hook_recipe_show.py',
                    'module': 'claude_hook.claude_hook_recipe_show',
                    'func': 'claude_hook_recipe_show', 'tools': ('Bash', 'bash')},
    'tool_usage': {'file': 'hooks/claude_hook/claude_hook_tool_usage.py',
                   'module': 'claude_hook.claude_hook_tool_usage',
                   'func': 'claude_hook_tool_usage', 'tools': ('Bash', 'bash')},
}

# Order of checks for one event. The group names are written to settings.json by project_setup.
CLAUDE_HOOK_DISPATCH_GROUPS = {
    'pre-write': ('find_first', 'tool_exists', 'tool_shadow'),
    'pre-bash': ('find_first', 'deploy', 'stray_file'),
    'post-bash': ('recipe_show', 'tool_usage'),
}


def claude_hook_dispatch_run(group: str, data: dict) -> int:
    """Run a group of checks over the already parsed hook input.

    Args:
        group: the group name from `CLAUDE_HOOK_DISPATCH_GROUPS`.
        data: the parsed hook input — one for the whole group.

    Returns:
        int: `CLAUDE_HOOK_PASS` or `CLAUDE_HOOK_BLOCK` — like `claude_hook_run`.

    An unknown group — pass with a line in stderr: a wrongly written command must
    neither cancel calls nor stay silent.

    Search: run a group of hook checks, block of the first find, answer of both hook shapes
    """
    if group not in CLAUDE_HOOK_DISPATCH_GROUPS:
        print(f'hook group "{group}" is unknown, call allowed', file=sys.stderr)
        return CLAUDE_HOOK_PASS

    hints = []                                  # what the group's shows have to say, in order

    for name in CLAUDE_HOOK_DISPATCH_GROUPS[group]:
        entry = CLAUDE_HOOK_DISPATCH_CHECKS[name]

        if not claude_hook_wanted(data, entry['tools']):
            continue

        try:                                        # the check in action — as in `claude_hook_run`
            answer = getattr(importlib.import_module(entry['module']),
                             entry.get('func') or entry['look'])(data)
            # Two shapes answer here during the migration: the old check — with the reason itself,
            # the new hook — with the answer object, whose keys `claude_hook_said` reads.
            new_shape = 'func' in entry
            said = claude_hook_said(answer) if new_shape else answer
            hint = str((answer or {}).get('systemMessage') or '') if new_shape else ''
        except Exception as bad:                    # noqa: BLE001 — one stumble does not silence the group
            print(f'gate "{name}" failed, call allowed: {bad}', file=sys.stderr)
            continue

        if hint:                                    # a show's remark: said, but nothing stopped
            hints.append(hint)

        if said:
            _print_hints(hints)                     # one JSON on stdout, then the stop line
            print(said, file=sys.stderr)

            return CLAUDE_HOOK_BLOCK

    _print_hints(hints)

    return CLAUDE_HOOK_PASS


def _print_hints(hints: list) -> None:
    """The shows' remarks of one call as ONE JSON on stdout.

    A separate JSON line per show is what separate processes do; one process owes one
    answer — the merge is the core dispatcher's, so both print the same shape (#31658).

    Search: one merged json per hook call, systemMessage joined
    """
    merged = clacoto_hook_answer_merge('', [{'systemMessage': one} for one in hints])

    if merged:
        print(json.dumps(merged, ensure_ascii=False))


def _main(argv=None) -> int:
    """Hook: the group is the first argument, stdin is read once for the whole group."""
    args = [one for one in (sys.argv[1:] if argv is None else list(argv))
            if not one.startswith('-')]

    if not args or '-h' in (sys.argv[1:] if argv is None else list(argv)):
        print(f'usage: {Path(__file__).name} <'
              + '|'.join(sorted(CLAUDE_HOOK_DISPATCH_GROUPS)) + '>', file=sys.stderr)

        return CLAUDE_HOOK_PASS

    return claude_hook_dispatch_run(args[0], claude_hook_input())


if __name__ == '__main__':
    sys.exit(_main())
