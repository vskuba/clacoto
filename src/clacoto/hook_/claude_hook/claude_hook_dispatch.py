"""
The retired group dispatcher: a notice, not a route. `docs/rule/pattern_hook.md` tells the story.

    python3 src/clacoto/hook_/claude_hook/claude_hook_dispatch.py pre-bash   → a line in stderr, code 0

The group route (`pre-write`, `pre-bash`, `post-bash`) answered these events until M3; the core
dispatcher (`src/clacoto/clacoto/clacoto_hook.py`) answers them now, from its
`CLACOTO_HOOK_EVENTS` table and with an event target as the argument.

Nothing here imports a check, and nothing here decides: the file exists only because a project
that has not re-run `cct setup --claude-hooks` yet still calls this path from its
settings.json. A hook that failed to start answers with code `2`, and code `2` at `PreToolUse`
*forbids* the call — so the address of a retired route stays alive and quiet, says once where
the checks went, and lets the call through. `project_setup` sweeps such entries on the next
setup; `claude_plugin_launcher` does not count them as a registration, so the plugin route
runs the checks in their place.

Search: retired group dispatcher notice, stale settings json group entry, group route moved to core
Documentation: claude_hook_plumbing

    PYTHONPATH=src:. python3 src/clacoto/hook_/claude_hook/claude_hook_dispatch.py pre-bash   # the notice
"""
import sys

# The three names the old route knew; a stale entry calls this file with one of them.
CLAUDE_HOOK_DISPATCH_RETIRED = ('pre-write', 'pre-bash', 'post-bash')


def claude_hook_dispatch_notice(group: str) -> str:
    """One line telling where the checks of `group` went; an unknown argument — the same line.

    Search: retired group route where did the checks go
    """
    said = ('the clacoto group dispatcher is retired — the core dispatcher answers '
            'these events now')
    if group and group not in CLAUDE_HOOK_DISPATCH_RETIRED:
        said += f' (and "{group}" was never a group)'
    return said + '; `cct setup --claude-hooks` rewrites this hook entry'


def claude_hook_dispatch_main(argv=None) -> int:
    """Hook entry: read the pipe, say the notice, pass — the checks are not this file's business.

    Returns:
        int: `0` always. A retired route has no right to forbid a call it does not even check.

    Search: retired dispatcher exit code pass, hook reads stdin anyway
    """
    args = [one for one in (sys.argv[1:] if argv is None else list(argv))
            if not one.startswith('-')]
    sys.stdin.buffer.read()                       # the pipe is read, whatever is decided
    print(claude_hook_dispatch_notice(args[0] if args else ''), file=sys.stderr)

    return 0


if __name__ == '__main__':
    sys.exit(claude_hook_dispatch_main())
