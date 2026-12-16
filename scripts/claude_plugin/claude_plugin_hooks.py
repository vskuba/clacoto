"""
The plugin's hooks.json — also the `PROJECT_SETUP_HOOKS` table: one source, two layouts.

`cct_setup --claude-hooks` writes the hooks into the project's settings.json, the plugin — into
`hooks/hooks.json`. Letting the two tables diverge means getting different sets of checkpoints
on "plugin" and "submodule" installs, so the table is one: the file is generated from here, and
`claude_plugin_hooks_test` compares the read `hooks/hooks.json` with the regenerated one
byte for byte. Edit the table — regenerate the file (`python3 -m claude_plugin.claude_plugin_hooks`).

The format difference is the command: instead of this machine's absolute paths (as in settings.json)
`${CLAUDE_PLUGIN_ROOT}` and the launcher `hooks/hook.sh`; the argument is the core
dispatcher's event target (`Stop`, `PostToolUse:Write|Edit|MultiEdit`) or `session` — since M3
every hook of the table is an event of that dispatcher. The paths in the plugin
change with every update — the path in the command lives only in this variable.

The entry form is exec (`args`), not shell: the hooks documentation recommends `args`
always when the hook references a path placeholder — the path to the launcher may
contain spaces, and a shell string with them breaks. In the exec form `command` is
only the executable file, the arguments are separate; quotes and `sh` are not needed.

Plus to the table — the hook that setup does not have: `SessionStart` (a hint into the context and
a background venv build) — `setup` does not write it into settings.json.

argv: none. `python3 -m claude_plugin.claude_plugin_hooks` takes no arguments; it regenerates
`hooks/hooks.json` and prints the path it wrote.

Search: generate hooks.json, plugin hook commands of the table, one table two layouts
"""
import json
import sys
from pathlib import Path

from clacoto.project.project_setup import PROJECT_SETUP_HOOKS

# Where the file is written (from the layer root) and how the launcher is named in commands.
CLAUDE_PLUGIN_HOOKS_FILE = Path('hooks/hooks.json')
CLAUDE_PLUGIN_HOOKS_LAUNCHER = 'hooks/hook.sh'

# The plugin hook that is not in the setup table: the session start.
CLAUDE_PLUGIN_HOOKS_SESSION = {'event': 'SessionStart', 'matcher': '', 'arg': 'session',
                               'label': 'a hint at the start of the session'}

def claude_plugin_hooks_build() -> dict:
    """A snapshot of hooks.json from the table: the very JSON that lies in the repository.

    Search: build hooks.json from the table, glue one event's matchers, hooks.json entries order

    The order of entries — the order of the table (the checks of one event follow it), the groups
    of one event and matcher are glued into one command, an empty matcher is not written
    (events without a tool filter).

    Returns:
        dict: {'hooks': {event: [{matcher?, hooks:[{type, command}]}]}}.
    """
    events: dict = {}
    for spec in list(PROJECT_SETUP_HOOKS) + [CLAUDE_PLUGIN_HOOKS_SESSION]:
        groups = events.setdefault(spec['event'], [])
        group = next((g for g in groups if g.get('matcher', '') == spec['matcher']), None)
        if group is None:
            group = ({'matcher': spec['matcher'], 'hooks': []} if spec['matcher']
                     else {'hooks': []})
            groups.append(group)
        # Exec form: `command` — the launcher path (placeholder), the argument — in `args`.
        # A spec of the dispatcher is wired by its event target, not by a hook file path.
        target = spec.get('target') or spec.get('arg') or spec['file']
        hook = {'type': 'command',
                'command': '${CLAUDE_PLUGIN_ROOT}/' + CLAUDE_PLUGIN_HOOKS_LAUNCHER,
                'args': [target]}
        if spec.get('timeout'):
            hook['timeout'] = spec['timeout']       # the owner waits for exactly these ceilings
        if hook not in group['hooks']:
            group['hooks'].append(hook)
    return {'hooks': events}


def claude_plugin_hooks_text() -> str:
    """The hooks.json text — stable indentation, without Cyrillic escaping."""
    return json.dumps(claude_plugin_hooks_build(), indent=2, ensure_ascii=False) + '\n'


def claude_plugin_hooks_write(root=None) -> Path:
    """Regenerate hooks.json in the checkout (the manual entry after editing the table).

    Args:
        root: the layer root; empty — from this module.

    Returns:
        Path: the written file.
    """
    file = Path(root or Path(__file__).resolve().parents[2]) / CLAUDE_PLUGIN_HOOKS_FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(claude_plugin_hooks_text(), encoding='utf-8')
    return file


if __name__ == '__main__':
    print(claude_plugin_hooks_write())
    sys.exit(0)
