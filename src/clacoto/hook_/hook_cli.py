"""The `clacoto-hook` console script: one event for this project, or the hook registry.

Search: clacoto-hook command, run one hook event from the terminal, list hook records registry.

    echo '<event json>' | clacoto-hook PreToolUse [--host NAME]
    clacoto-hook --list [--json]

Event mode reads the event JSON from stdin, runs `clacoto_hook_event` for this project and
prints one answer object. In a non-Clacoto project it is silent and exits 0 — the same rule
and the same code as the plugin launcher (`clacoto_hook_project` below, moved from
`claude_plugin_launcher`). The exit code is always 0: a plugin hook has no right to break the
session, and neither does this one — its own breakage is one line in stderr.

`--list` prints the registry `hook_record_discover()` reads: package, name, events, tools,
kind, hosts, budget, valve and the errors; the exit code is 1 when a package has errors.

Documentation: hook_records
"""
import json
import os
import subprocess
import sys
from pathlib import Path

# Marks of a Clacoto project: the current layout, the former one, and both submodule names.
CLACOTO_HOOK_MARKS = ('.clacoto', 'project_ai', 'clacoto', 'py_modules')
# The manifest that makes a plugin package a project of its own.
CLACOTO_HOOK_PLUGIN_MANIFEST = '.claude-plugin/plugin.json'

# The userConfig option `everywhere` and the former env it replaces: truthful values
# of a boolean option (Claude Code exports them as strings — "1", "true", "yes", "on").
CLACOTO_HOOK_EVERYWHERE_ENVS = ('CLAUDE_PLUGIN_OPTION_EVERYWHERE',
                                'CLACOTO_PLUGIN_EVERYWHERE')
CLACOTO_HOOK_OPTION_TRUE = ('1', 'true', 'yes', 'on')


def clacoto_hook_project(cwd=None) -> Path:
    """The Clacoto project root by cwd: cwd, else the git repository root; none — None.

    Search: clacoto project root by cwd, detect the project from the git root, project root for the hook

    Args:
        cwd: the session start directory (the `cwd` field from the hook input); empty — the current one.

    Returns:
        Path|None: the root where one of the `CLACOTO_HOOK_MARKS` is present.

    ⚠ A different question than `clacoto.project.project.project_is_clacoto`, and the two must not be
    merged: this one asks whether the layer is **reachable from here** — should a checkpoint
    wake at all — from folder names alone, because the launcher runs on bare python3 per hook
    and must not import the core to answer. The other asks whether a repository **owes the
    layer's house rules**, reads dependency files and the profile's `clacoto_conventions` key,
    and is stricter: a folder named `clacoto` or a bare `.clacoto/` holding only a profile does
    not make a repository one of ours.
    """
    here = Path(cwd or Path.cwd())
    for base in _clacoto_hook_bases(here):
        if any((base / mark).is_dir() for mark in CLACOTO_HOOK_MARKS):
            return base
        if (base / CLACOTO_HOOK_PLUGIN_MANIFEST).is_file():
            return base
    return None


def clacoto_hook_everywhere() -> bool:
    """Whether the checkpoints are on in all folders: the userConfig answer or the deprecated env.

    Search: checkpoints on in all folders, plugin works everywhere not only projects, userConfig answer for all folders
    """
    for name in CLACOTO_HOOK_EVERYWHERE_ENVS:
        if os.environ.get(name, '').strip().lower() in CLACOTO_HOOK_OPTION_TRUE:
            return True
    return False


def hook_cli_main(argv=None) -> int:
    """`clacoto-hook`: one event, or the registry. The exit code is 0, 1 with registry errors.

    Search: clacoto-hook main, hook event command line, hook registry list command
    """
    args = list(sys.argv[1:] if argv is None else argv)
    host = ''
    if '--host' in args:
        spot = args.index('--host')
        if spot + 1 < len(args):
            host = args.pop(spot + 1)
        args.pop(spot)
    if '--list' in args:
        return _hook_cli_list(json_only='--json' in args)
    events = [one for one in args if not one.startswith('-')]
    if not events:
        print('usage: clacoto-hook <Event> [--host NAME] | clacoto-hook --list [--json]',
              file=sys.stderr)
        return 0
    return _hook_cli_event(events[0], host)


def _hook_cli_event(event: str, host: str) -> int:
    """One event for this project: stdin JSON in, one answer object out, always exit 0."""
    try:
        raw = sys.stdin.buffer.read()
        data = json.loads(raw.decode('utf-8', errors='replace') or '{}')
    except (OSError, ValueError):
        return 0
    if not isinstance(data, dict):
        return 0
    # The session's own directory names the project. A card host sets it to its sandbox root,
    # which is no project: only then the directory of the call answers, from
    # `tool_input.workdir` or from a `cd` inside the command.
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_candidates      # noqa: PLC0415
    cwd = str(data.get('cwd') or '')
    candidates = list(dict.fromkeys(([cwd] if cwd else []) + tool_usage_bash_candidates(data)))
    root = next((found for found in (clacoto_hook_project(one) for one in candidates)
                 if found is not None), None)
    if root is None and clacoto_hook_everywhere():
        root = Path(candidates[0] if candidates else Path.cwd())
    if root is None:
        return 0                                  # a foreign project — the checkpoints stay silent
    try:
        from clacoto.clacoto.clacoto_hook_event import clacoto_hook_event_run      # noqa: PLC0415
        answer = clacoto_hook_event_run(event, data, project=str(root), host=host)
    except Exception as bad:                                  # noqa: BLE001 — the session goes on
        print(f'clacoto-hook skipped due to its own breakage: {bad}', file=sys.stderr)
        return 0
    if answer:
        print(json.dumps(answer, ensure_ascii=False))
    return 0


def _hook_cli_list(json_only: bool) -> int:
    """The discovered registry, human or JSON; exit 1 when a package has errors."""
    from clacoto.hook_.hook_record import hook_record_discover                # noqa: PLC0415
    discovered = hook_record_discover()
    records = discovered.get('records') or []
    errors = discovered.get('errors') or []
    if json_only:
        print(json.dumps({'records': [_hook_cli_record_row(one) for one in records],
                          'errors': errors}, ensure_ascii=False, indent=2))
        return 1 if errors else 0
    for record in records:
        row = _hook_cli_record_row(record)
        print(f"{row['package']}: {row['name']} events={','.join(row['events'])} "
              f"kind={row['kind']} tools={','.join(row['tools']) or '-'} "
              f"hosts={','.join(row['hosts']) or '-'} budget_ms={row['budget_ms']} "
              f"valve={row['valve'] or '-'}")
    for problem in errors:
        print(f"{problem.get('package') or '?'}: error — {problem.get('reason') or 'its declaration does not read'}")
    return 1 if errors else 0


def _hook_cli_record_row(record) -> dict:
    """One record as the `--list` rows print it: package, name, events, tools, kind, hosts, budget, valve."""
    return {'package': record.package, 'name': record.name, 'events': list(record.events),
            'tools': list(record.tools), 'kind': record.kind, 'hosts': list(record.hosts),
            'budget_ms': record.budget_ms, 'valve': record.valve}


def _clacoto_hook_bases(here: Path) -> list:
    """Candidate directories for "this is a Clacoto project": the cwd and its project root."""
    bases = [here]
    try:
        from clacoto_tools.config_.config_root import config_root_project  # noqa: PLC0415
        place = config_root_project(here)
        project = Path(place['project_root']) if place['project_root'] is not None else None
        if project is not None and project != here:
            bases.append(project)
    except Exception:                    # noqa: BLE001 — the hook must not break on a missing layer
        try:
            top = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=str(here),
                                 capture_output=True, text=True, timeout=2).stdout.strip()
            if top and Path(top) != here:
                bases.append(Path(top))
        except (OSError, subprocess.TimeoutExpired):
            pass
    return bases


if __name__ == '__main__':
    sys.exit(hook_cli_main())
