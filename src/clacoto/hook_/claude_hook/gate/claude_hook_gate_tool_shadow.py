"""
Checkpoint on the same-named files: what a merge of packages cannot decide.

Same-named packages of the project and the common layer merge into one — the modules of both
floors become visible. But the merge never decides **which copy of the same-named file wins**:
the earlier floor simply wins, and the second copy is never imported. The checkpoint stands in
front of the write of exactly such a file, shows the hidden twin, and **cancels the write
once** — like its siblings, `claude_hook_gate_tool_exists_check` above all.

Two facts it reports, and only these:
  * the same-named `.py` already lives in a same-named package of another floor — one of the
    two copies will never run;
  * the package's `__init__.py` is being created where another floor has a **living**
    `__init__.py` with code — after this write that code never runs again.

## ⚠⚠ It cancels once, it does not hold

Same law as everywhere: the first attempt is cancelled with the twins shown, the second passes.
The check often has a right answer (rename, fold the code into the visible copy, move the
package into its own namespace), but the one writing sees more than the file tree — and the
checkpoint that stops a deliberate person forever gets switched off by the deliberate person.

## What the checkpoint does not do

⚠ It does not look at prose (`.md`, `.json`): a same-named file there shadows nothing.

⚠⚠ It is blind to the common layer's own directories (the `clacoto`/`py_modules` segments, the
layer home in the layout) — same as the siblings: there the merge is by design, and a gate on
every layer edit is noise. The project floors and the project's own `.clacoto/tools` are not
blind — this is exactly where the checkpoint is meant to stand.

⚠ It does not look at the file's content — the fact is the file tree, not the text: a write of
one line into a twin's package already hides the twin. `Edit` of an existing twin is asked about too, once: the edit would go
into a copy that is never imported.

Search: tool shadow checkpoint write gate, same-named package floors hidden twin
Documentation: claude_hook_gate_tool_shadow
"""
from functools import lru_cache
from pathlib import Path

HOOK = {'event': 'PreToolUse', 'matcher': 'Write|Edit|MultiEdit|NotebookEdit', 'kind': 'gate',
        'budget_ms': 100, 'valve': 'CLAUDE_GATE_TOOL_SHADOW_PASS'}

# Where the shown is remembered. ⚠ Not in the project: the checkpoint is common, and there are many projects.
CLAUDE_HOOK_GATE_TOOL_SHADOW_SEEN = Path.home() / '.cache' / 'claude_hook_gate_tool_shadow_seen.json'

# How many cancellations per file. One: see ⚠⚠ "cancels once" above.
CLAUDE_HOOK_GATE_TOOL_SHADOW_ASKS = 1

# The tools the checkpoint is placed on.
CLAUDE_HOOK_GATE_TOOL_SHADOW_TOOLS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')

# The environment variable releasing the checkpoint entirely. ⚠ The name is its own and long —
# the same law as in the siblings.
CLAUDE_HOOK_GATE_TOOL_SHADOW_PASS = 'CLAUDE_GATE_TOOL_SHADOW_PASS'

# What the checkpoint looks at: python packages only — the merge law lives there.
CLAUDE_HOOK_GATE_TOOL_SHADOW_SUFFIXES = ('.py',)

# Paths the checkpoint does not look at — the same blindness as in `claude_hook_gate_tool_exists_check`:
# there the merge is the design, and the gate on every layer edit is noise.
CLAUDE_HOOK_GATE_TOOL_SHADOW_BLIND = ('scratchpad/', '/.venv/', 'node_modules/')


def claude_hook_gate_tool_shadow(event: dict) -> dict:
    """The checkpoint's answer on the write about to happen.

    Args:
        event: the hook input — `tool_input` with where the write goes.

    Returns:
        dict: a `deny` answer with the shadowing twins shown for the first time; `{}` — pass.

    Search: shadow checkpoint hook answer, deny the write with twins
    """
    got = (event or {}).get('tool_input') or {}
    verdict = claude_hook_gate_tool_shadow_verdict(got.get('file_path') or got.get('notebook_path') or '')

    if not verdict['block']:
        return {}

    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
    from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer
    clacoto_hook_widgets_stage(__name__, verdict, claude_hook_gate_tool_shadow_widget(verdict).state)
    return claude_hook_gate_answer('PreToolUse', claude_hook_gate_tool_shadow_widget(verdict),
                                   claude_hook_gate_tool_shadow_format(verdict))


def claude_hook_gate_tool_shadow_verdict(path, roots=None, seen_path=None, now=None) -> dict:
    """Whether to let this write through.

    Args:
        path: where the write goes.
        roots: the path directories in priority order; empty — the project's floors first and
            the layer's floors after, as the import machinery sees them (not `sys.path`: the
            hook process has the layer laid out but not necessarily the project's floors).
        seen_path: where the memory lies; empty — `CLAUDE_HOOK_GATE_TOOL_SHADOW_SEEN`.
        now: the epoch "now"; only for tests.

    Returns:
        dict: `{block, rows, why}` — whether to cancel the write, the shadowing rows of
        `clacoto_tools.path.clacoto_path_shadowing`, and a line about the decision. `block` is false
        on any of: not a `.py`, a blind path, no shadow, the file was already shown, released.

    ⚠⚠ The second call on the same file passes; the memory is written **right here** — see the
    module docstring and `claude_hook_gate`.

    Search: cancel write twin once, checkpoint memory of shown twins
    """
    import clacoto_tools.path                                                          # the layer: at call time
    from clacoto.hook_.claude_hook.gate.claude_hook_gate import (claude_hook_gate_asked, claude_hook_gate_forget,
                                                   claude_hook_gate_off, claude_hook_gate_remember,
                                                   claude_hook_gate_spot)         # the plumbing: at call time

    where = str(path or '')
    seen = claude_hook_gate_spot(seen_path or CLAUDE_HOOK_GATE_TOOL_SHADOW_SEEN)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_TOOL_SHADOW_PASS):
        return {'block': False, 'rows': [], 'why': f'released via {CLAUDE_HOOK_GATE_TOOL_SHADOW_PASS}'}

    if not where.endswith(CLAUDE_HOOK_GATE_TOOL_SHADOW_SUFFIXES):
        return {'block': False, 'rows': [], 'why': 'not a package file'}

    if any(one in where for one in _blind()) or set(where.split('/')) & set(_blind_dirs()):
        return {'block': False, 'rows': [], 'why': 'a blind path'}

    rows = clacoto_tools.path.clacoto_path_shadowing(where, _shadow_roots(where, roots))

    if not rows:
        # ⚠ The episode is closed: the twin moved away — tomorrow's write is shown again.
        claude_hook_gate_forget(where, seen)

        return {'block': False, 'rows': [], 'why': 'no shadow'}

    if claude_hook_gate_asked(where, seen, now=now) >= CLAUDE_HOOK_GATE_TOOL_SHADOW_ASKS:
        return {'block': False, 'rows': rows, 'why': 'the twins were already shown'}

    claude_hook_gate_remember(where, seen, now=now)

    return {'block': True, 'rows': rows, 'why': 'the twins are shown for the first time'}


def claude_hook_gate_tool_shadow_widget(verdict) -> 'Widget':
    """The twin remark as the three-line message: `SAME NAME [STOPPED ONCE] "<hidden>"`.

    Search: tool shadow widget, three-line message, twin note look

    The person sees the three lines; the full note for the agent is the
    `_agent_widget` below. The widget modules are imported here, not at the
    top, so a silent checkpoint imports no more than before.
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer_failure_widget
    from clacoto.widget_.widget import Widget
    from clacoto.widget_.widget_message import widget_message

    verdict = verdict or {}
    if verdict.get('func'):
        return claude_hook_gate_answer_failure_widget(verdict)
    if not verdict.get('block'):
        return Widget(state='silent', parts=())
    rows = verdict.get('rows') or []
    hidden = str(rows[0].get('hidden') or '') if rows and isinstance(rows[0], dict) else ''
    return widget_message('SAME NAME', 'STOPPED ONCE', 'bad',
                          hidden.rsplit('/', 1)[-1] if hidden else 'same-named file',
                          'another file with this name wins on import',
                          'extend that file, or rename yours', state='twins')


def claude_hook_gate_tool_shadow_format(verdict) -> str:
    """The remark for the agent: where the twin lives and what to do now, drawn plain.

    Search: twin note never imported, hidden copy what to do
    """
    from clacoto.widget_.widget_plain import widget_plain    # the draw: at call time

    return widget_plain(_claude_hook_gate_tool_shadow_agent_widget(verdict))


@lru_cache(maxsize=1)
def _claude_hook_gate_tool_shadow_agent_widget(verdict) -> 'Widget':
    """The twin remark as the agent's text: the twin rows and the what-to-do as Text parts.

    The wording is the one the remark always carried, drawn plain by `*_format`.
    """
    from clacoto.widget_.widget import Gap, Text, Widget

    verdict = verdict or {}
    if verdict.get('func'):
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_failure_format
        return Widget(state='failure', parts=[Text(text=clacoto_hook_widgets_failure_format(verdict))])
    if not verdict.get('block'):
        return Widget(state='silent', parts=())
    parts = [
        Text(text='The write is cancelled by the checkpoint of the common layer — one time only.'),
        Text(text='A same-named package lives on several floors; the same-named file inside it is'),
        Text(text='imported from the earlier floor only. The twin here:'),
        Gap(),
    ]
    for one in verdict.get('rows') or []:
        parts.append(Text(text=f"* {one['kind']} `{one['package']}`: `{one['hidden']}` — never imported, "
                               f'`{one["winner"]}` wins'))
    parts += [
        Gap(),
        Text(text='What to do: open the hidden copy — often the right move is to extend it, not to'),
        Text(text='repeat it; or rename yours; or move the package into a namespace of its own.'),
        Text(text='Looked and decided — repeat the write, the second attempt passes.'),
    ]
    return Widget(state='twins', parts=tuple(parts))


def _blind() -> tuple:
    # Paths the checkpoint does not look at, with its own home last — from the layer root that
    # serves this process; a wheel install has no `hooks/` at all.
    from clacoto_tools.config_.config_root import config_root_layer_checkout            # the layer: at call time
    from clacoto.project.project import CLACOTO_SUBMODULE_HOME                    # the layer: at call time

    blind = list(CLAUDE_HOOK_GATE_TOOL_SHADOW_BLIND) + [f'{CLACOTO_SUBMODULE_HOME}/']

    root = config_root_layer_checkout()

    if root:
        blind.append(f'{root / "src" / "clacoto" / "hook_" / "claude_hook" / "gate"}/')

    return tuple(blind)


@lru_cache(maxsize=1)
def _blind_dirs() -> tuple:
    # The common layer's directories of the layout: the merge there is by design.
    from clacoto.project.project import CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR

    return CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR


def _shadow_roots(where: str, roots) -> list:
    """Path directories in priority order: the project's floors first, the layer's after."""
    import clacoto_tools.path                                                           # the layer: at call time
    from clacoto.project.project import clacoto_tool_dirs                         # the layer: at call time

    if roots:
        return [str(one) for one in roots]
    got = [str(one) for one in clacoto_tool_dirs(Path.cwd())]
    got.append(str(clacoto_tools.path.clacoto_path_layer_root()))
    got += clacoto_tools.path.clacoto_path_topic_dirs()
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_plugin_floor_dirs
        got += clacoto_plugin_floor_dirs()
    except ImportError:
        pass
    return got


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    import os                                                      # noqa: E402 — stdlib, and only for the shim
    if __package__ in (None, ''):         # started by its path: lay the floors of the checkout
        layer_root = str(Path(__file__).resolve().parents[5])
        sys.path.insert(0, layer_root)    # the layer root, when no launcher laid it
        sys.path.insert(0, layer_root + '/src')    # the core package floor
        sys.path.insert(0, layer_root + '/scripts')    # the plugin package floor
        os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)         # the base root around the installed tools
    import clacoto_tools.path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_tools.path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_gate_tool_shadow, HOOK))
