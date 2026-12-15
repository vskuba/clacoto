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
"""
import importlib
import sys
from pathlib import Path

# ⚠ Loading via `spec_from_file_location` (what the suite does) does not put the layer root
# on the search path by itself, while running a file by path — does, through sys.path[0].
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — own directory below the floors: claude_hook.py does not shadow the package
from claude_hook.claude_hook import (CLAUDE_HOOK_BLOCK, CLAUDE_HOOK_PASS,   # noqa: E402
                                      claude_hook_input, claude_hook_wanted)

# Checks: the group name calls by the `file` string — by the same string the registration finds
# and replaces the old separate commands. `look` — the package visibility: the same `_look`
# is used by `main()` of its own module.
CLAUDE_HOOK_DISPATCH_CHECKS = {
    'find_first': {'file': 'hooks/claude_hook/gate/claude_hook_gate_find_first.py',
                   'module': 'claude_hook.gate.claude_hook_gate_find_first',
                   'look': '_look', 'tools': ('Write', 'Edit', 'NotebookEdit', 'Bash')},
    'tool_exists': {'file': 'hooks/claude_hook/gate/claude_hook_gate_tool_exists_check.py',
                    'module': 'claude_hook.gate.claude_hook_gate_tool_exists_check',
                    'look': '_look', 'tools': ('Write', 'Edit', 'NotebookEdit')},
    'tool_shadow': {'file': 'hooks/claude_hook/gate/claude_hook_gate_tool_shadow.py',
                    'module': 'claude_hook.gate.claude_hook_gate_tool_shadow',
                    'look': '_look', 'tools': ('Write', 'Edit', 'NotebookEdit')},
    'deploy': {'file': 'hooks/claude_hook/gate/claude_hook_gate_deploy.py',
               'module': 'claude_hook.gate.claude_hook_gate_deploy',
               'look': '_look', 'tools': ('Bash',)},
    'stray_file': {'file': 'hooks/claude_hook/gate/claude_hook_gate_stray_file.py',
                   'module': 'claude_hook.gate.claude_hook_gate_stray_file',
                   'look': '_look', 'tools': ('Bash',)},
    'recipe_show': {'file': 'hooks/claude_hook/claude_hook_recipe_show.py',
                    'module': 'claude_hook.claude_hook_recipe_show',
                    'look': 'claude_hook_recipe_show_say', 'tools': ('Bash', 'bash')},
    'tool_usage': {'file': 'hooks/claude_hook/claude_hook_tool_usage.py',
                   'module': 'claude_hook.claude_hook_tool_usage',
                   'look': 'claude_hook_tool_usage_check', 'tools': ('Bash', 'bash')},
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
    """
    if group not in CLAUDE_HOOK_DISPATCH_GROUPS:
        print(f'hook group "{group}" is unknown, call allowed', file=sys.stderr)
        return CLAUDE_HOOK_PASS

    for name in CLAUDE_HOOK_DISPATCH_GROUPS[group]:
        entry = CLAUDE_HOOK_DISPATCH_CHECKS[name]

        if not claude_hook_wanted(data, entry['tools']):
            continue

        try:                                        # the check in action — as in `claude_hook_run`
            said = getattr(importlib.import_module(entry['module']), entry['look'])(data)
        except Exception as bad:                    # noqa: BLE001 — one stumble does not silence the group
            print(f'gate "{name}" failed, call allowed: {bad}', file=sys.stderr)
            continue

        if said:
            print(said, file=sys.stderr)

            return CLAUDE_HOOK_BLOCK

    return CLAUDE_HOOK_PASS


def main(argv=None) -> int:
    """Hook: the group is the first argument, stdin is read once for the whole group."""
    args = [one for one in (sys.argv[1:] if argv is None else list(argv))
            if not one.startswith('-')]

    if not args or '-h' in (sys.argv[1:] if argv is None else list(argv)):
        print(f'usage: {Path(__file__).name} <'
              + '|'.join(sorted(CLAUDE_HOOK_DISPATCH_GROUPS)) + '>', file=sys.stderr)

        return CLAUDE_HOOK_PASS

    return claude_hook_dispatch_run(args[0], claude_hook_input())


if __name__ == '__main__':
    sys.exit(main())
