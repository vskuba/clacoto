"""
The plugin's hooks.json — also the `PROJECT_SETUP_HOOKS` table: one source, two layouts.

`cct_setup --claude-hooks` writes the hooks into the project's settings.json, the plugin — into
`hooks/hooks.json`. Letting the two tables diverge means getting different sets of checkpoints
on "plugin" and "submodule" installs, so the table is one: the file is generated from here, and
`claude_plugin_hooks_test` compares the read `hooks/hooks.json` with the regenerated one
byte for byte. Edit the table — regenerate the file (`python3 -m claude_plugin.claude_plugin_hooks`).

The format difference is the command: instead of this machine's absolute paths (as in settings.json)
`${CLAUDE_PLUGIN_ROOT}` and the launcher `hooks/hook.sh`; the argument is a whole event,
`every:<Event>`: one process runs the checks of the core and of every add-on
(`clacoto_hook_event`). The paths in the plugin
change with every update — the path in the command lives only in this variable.

The entry form is exec (`args`), not shell: the hooks documentation recommends `args`
always when the hook references a path placeholder — the path to the launcher may
contain spaces, and a shell string with them breaks. In the exec form `command` is
only the executable file, the arguments are separate; quotes and `sh` are not needed.

Plus to the table — the hook that setup does not have: `SessionStart` (a hint into the context and
a background venv build) — `setup` does not write it into settings.json.

argv: none. `python3 -m claude_plugin.claude_plugin_hooks` takes no arguments; it regenerates
`hooks/hooks.json` and prints the path it wrote.

The same generator serves an **extension**: `claude_plugin_hooks_build_from` (with `_text_from`
and `_write_from`) takes the extension's own `(event, matcher) → checks` table and its own
command template, and emits the very entry shape — one entry per row, the target
`Event[:matcher]` (`docs/guide/hook_dispatcher.md`). The base's build never names
an extension table; the extension's file stays the extension's own.

Search: generate hooks.json, plugin hook commands of the table, one table two layouts,
extension hooks.json from own table
Documentation: claude_plugin_runtime
"""
import json
import sys
from pathlib import Path

from claude_plugin.claude_plugin_launcher import CLAUDE_PLUGIN_LAUNCHER_EVERY
from clacoto.project.project_setup import PROJECT_SETUP_HOOKS

# Where the file is written (from the layer root) and how the launcher is named in commands.
CLAUDE_PLUGIN_HOOKS_FILE = Path('hooks/hooks.json')
CLAUDE_PLUGIN_HOOKS_LAUNCHER = 'hooks/hook.sh'

# The default `command` of an entry; an extension's generator names its own template instead.
CLAUDE_PLUGIN_HOOKS_COMMAND = '${CLAUDE_PLUGIN_ROOT}/' + CLAUDE_PLUGIN_HOOKS_LAUNCHER

# Seconds Claude Code waits for a whole event: the checks of the core and of every add-on.
CLAUDE_PLUGIN_HOOKS_TIMEOUT = 30


def claude_plugin_hooks_build() -> dict:
    """A snapshot of hooks.json from the table: the very JSON that lies in the repository.

    Search: build hooks.json from the table, glue one event's matchers, hooks.json entries order

    One line per event and no matcher: one process answers for the core and for every add-on
    (`clacoto_hook_event`), and which tools the add-ons watch is their own business. SessionStart
    has no checks of the core — its line carries the session hint.

    Returns:
        dict: {'hooks': {event: [{hooks: [{type, command, args, timeout}]}]}}.
    """
    events = dict.fromkeys([one['event'] for one in PROJECT_SETUP_HOOKS] + ['SessionStart'])
    return _claude_plugin_hooks_entries([
        {'event': one, 'matcher': '', 'target': f'{CLAUDE_PLUGIN_LAUNCHER_EVERY}{one}',
         'timeout': CLAUDE_PLUGIN_HOOKS_TIMEOUT} for one in events])


def claude_plugin_hooks_build_from(events: dict, command: str = '', timeouts=None) -> dict:
    """The hooks.json of an **extension**: its own wiring table, its own command template.

    Args:
        events: the extension's `(event, matcher) → checks` table — the same shape as
            `CLACOTO_HOOK_EVENTS`; the table is the only registration, as in the base.
        command: the command template for the entries, e.g.
            `'${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh'`; empty — the base's launcher.
        timeouts: optional `{(event, matcher): seconds}` — how long the host waits per row.

    Returns:
        dict: the same entry shape as `claude_plugin_hooks_build` — one entry per row of
            the table, in the table's order, the argument `Event[:matcher]`.
        Search: extension hooks.json from own table, reusable generator command template
    """
    return _claude_plugin_hooks_entries(_claude_plugin_hooks_table_specs(events, timeouts),
                                        command)


def claude_plugin_hooks_text_from(events: dict, command: str = '', timeouts=None) -> str:
    """The hooks.json text of an extension's table — stable indentation, for a compare test.

    Search: extension hooks.json text for compare test, render hooks table to stable JSON string
    """
    return json.dumps(claude_plugin_hooks_build_from(events, command, timeouts),
                      indent=2, ensure_ascii=False) + '\n'


def claude_plugin_hooks_write_from(events: dict, command: str, root, timeouts=None) -> Path:
    """Write the extension's hooks.json under its own root: the manual entry after a table edit.

    Search: write an extension hooks.json file, manual entry after a table edit for extensions

    Args:
        events: the extension's `(event, matcher) → checks` table.
        command: the command template, e.g. `'${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh'`.
        root: the extension's repository root — the file lands at `root/hooks/hooks.json`;
            required on purpose: this generator must never land on the base's file.
        timeouts: optional `{(event, matcher): seconds}` per row.

    Returns:
        Path: the written file.
    """
    file = Path(root) / CLAUDE_PLUGIN_HOOKS_FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(claude_plugin_hooks_text_from(events, command, timeouts), encoding='utf-8')
    return file


def claude_plugin_hooks_text() -> str:
    """The hooks.json text — stable indentation, without Cyrillic escaping.

    Search: hooks.json text stable indentation, render base hooks table to JSON string
    """
    return json.dumps(claude_plugin_hooks_build(), indent=2, ensure_ascii=False) + '\n'


def claude_plugin_hooks_write(root=None) -> Path:
    """Regenerate hooks.json in the checkout (the manual entry after editing the table).

    Search: regenerate hooks.json in the checkout, write hooks file after editing the table

    Args:
        root: the layer root; empty — from this module.

    Returns:
        Path: the written file.
    """
    file = Path(root or Path(__file__).resolve().parents[2]) / CLAUDE_PLUGIN_HOOKS_FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(claude_plugin_hooks_text(), encoding='utf-8')
    return file


# ————— internals —————

def _claude_plugin_hooks_entries(specs: list, command: str = '') -> dict:
    """The shared emission core: spec rows (event, matcher, target/arg/file, timeout) to JSON.

    `command` — the entry template; empty — the base's `${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh`.
    The rows of one event and matcher go into one group, each row its own entry; an empty matcher is not
    written (events without a tool filter).
    """
    events: dict = {}
    for spec in specs:
        groups = events.setdefault(spec['event'], [])
        group = next((g for g in groups if g.get('matcher', '') == spec['matcher']), None)
        if group is None:
            group = ({'matcher': spec['matcher'], 'hooks': []} if spec['matcher']
                     else {'hooks': []})
            groups.append(group)
        # Exec form: `command` — the launcher path (placeholder), the argument — in `args`.
        # A spec of the dispatcher is wired by its event target, not by a hook file path.
        target = spec.get('target') or spec.get('arg') or spec['file']
        hook = {'type': 'command', 'command': command or CLAUDE_PLUGIN_HOOKS_COMMAND,
                'args': [target]}
        if spec.get('timeout'):
            hook['timeout'] = spec['timeout']       # the owner waits for exactly these ceilings
        if hook not in group['hooks']:
            group['hooks'].append(hook)
    return {'hooks': events}


def _claude_plugin_hooks_table_specs(events: dict, timeouts) -> list:
    """The rows of an extension's `(event, matcher) → checks` table as build specs."""
    out = []
    for (event, matcher) in events:
        spec = {'event': event, 'matcher': matcher,
                'target': f'{event}:{matcher}' if matcher else event}
        timeout = (timeouts or {}).get((event, matcher))
        if timeout:
            spec['timeout'] = timeout
        out.append(spec)
    return out


if __name__ == '__main__':
    print(claude_plugin_hooks_write())
    sys.exit(0)
