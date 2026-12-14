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
one line into a twin's package already hides the twin. `Edit` of an existing twin is not asked
about either: only the moment of creation matters.
"""
import sys
from pathlib import Path

# ⚠ Loading via `spec_from_file_location` (what the dispatcher does) does not put the layer's root
# onto the search path itself, while running the file by path does, via sys.path[0].
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/, and src/ onto the path itself
from claude_hook.claude_hook import claude_hook_run                    # noqa: E402
from claude_hook.gate.claude_hook_gate import (claude_hook_gate_asked, claude_hook_gate_forget,  # noqa: E402
                                               claude_hook_gate_off, claude_hook_gate_remember,
                                               claude_hook_gate_spot)
from clacoto.project_.project_ import (CLACOTO_SUBMODULE_DIR, CLACOTO_SUBMODULE_HOME,  # noqa: E402
                               PROJECT_LEGACY_SUBMODULE_DIR, clacoto_tool_dirs)

# Where the shown is remembered. ⚠ Not in the project: the checkpoint is common, and there are many projects.
CLAUDE_HOOK_GATE_TOOL_SHADOW_SEEN = Path.home() / '.cache' / 'claude_hook_gate_tool_shadow_seen.json'

# How many cancellations per file. One: see ⚠⚠ "cancels once" above.
CLAUDE_HOOK_GATE_TOOL_SHADOW_ASKS = 1

# The tools the checkpoint is placed on.
CLAUDE_HOOK_GATE_TOOL_SHADOW_TOOLS = ('Write', 'Edit', 'NotebookEdit')

# The environment variable releasing the checkpoint entirely. ⚠ The name is its own and long —
# the same law as in the siblings.
CLAUDE_HOOK_GATE_TOOL_SHADOW_PASS = 'CLAUDE_GATE_TOOL_SHADOW_PASS'

# What the checkpoint looks at: python packages only — the merge law lives there.
CLAUDE_HOOK_GATE_TOOL_SHADOW_SUFFIXES = ('.py',)

# Paths the checkpoint does not look at — the same blindness as in `claude_hook_gate_tool_exists_check`:
# there the merge is the design, and the gate on every layer edit is noise.
CLAUDE_HOOK_GATE_TOOL_SHADOW_BLIND_DIRS = (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)
CLAUDE_HOOK_GATE_TOOL_SHADOW_BLIND = ('scratchpad/', '/.venv/', 'node_modules/',
                                      f'{CLACOTO_SUBMODULE_HOME}/',
                                      f'{Path(__file__).resolve().parent}/')


def claude_hook_gate_tool_shadow(path, roots=None, seen_path=None, now=None) -> dict:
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
        `clacoto_path.clacoto_path_shadowing`, and a line about the decision. `block` is false
        on any of: not a `.py`, a blind path, no shadow, the file was already shown, released.

    ⚠⚠ The second call on the same file passes; the memory is written **right here** — see the
    module docstring and `claude_hook_gate`.
    """
    where = str(path or '')
    seen = claude_hook_gate_spot(seen_path or CLAUDE_HOOK_GATE_TOOL_SHADOW_SEEN)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_TOOL_SHADOW_PASS):
        return {'block': False, 'rows': [], 'why': f'released via {CLAUDE_HOOK_GATE_TOOL_SHADOW_PASS}'}

    if not where.endswith(CLAUDE_HOOK_GATE_TOOL_SHADOW_SUFFIXES):
        return {'block': False, 'rows': [], 'why': 'not a package file'}

    if any(one in where for one in CLAUDE_HOOK_GATE_TOOL_SHADOW_BLIND) or (
            set(where.split('/')) & set(CLAUDE_HOOK_GATE_TOOL_SHADOW_BLIND_DIRS)):
        return {'block': False, 'rows': [], 'why': 'a blind path'}

    rows = clacoto_path.clacoto_path_shadowing(where, _shadow_roots(where, roots))

    if not rows:
        # ⚠ The episode is closed: the twin moved away — tomorrow's write is shown again.
        claude_hook_gate_forget(where, seen)

        return {'block': False, 'rows': [], 'why': 'no shadow'}

    if claude_hook_gate_asked(where, seen, now=now) >= CLAUDE_HOOK_GATE_TOOL_SHADOW_ASKS:
        return {'block': False, 'rows': rows, 'why': 'the twins were already shown'}

    claude_hook_gate_remember(where, seen, now=now)

    return {'block': True, 'rows': rows, 'why': 'the twins are shown for the first time'}


def claude_hook_gate_tool_shadow_format(verdict) -> str:
    """The remark for the agent: where the twin lives and what to do now."""
    if not verdict.get('block'):
        return ''

    lines = ['The write is cancelled by the checkpoint of the common layer — one time only.',
             'A same-named package lives on several floors; the same-named file inside it is',
             'imported from the earlier floor only. The twin here:',
             '']
    for one in verdict['rows']:
        lines.append(f"* {one['kind']} `{one['package']}`: `{one['hidden']}` — never imported, "
                     f'`{one["winner"]}` wins')
    lines += ['',
              'What to do: open the hidden copy — often the right move is to extend it, not to',
              'repeat it; or rename yours; or move the package into a namespace of its own.',
              'Looked and decided — repeat the write, the second attempt passes.']

    return '\n'.join(lines)


def main() -> int:
    """The `PreToolUse` hook on `Write`/`Edit`: code 2 cancels the write, 0 lets it through.

    ⚠ Input parsing, return codes, and "pass on its own breakage" — in `claude_hook`;
    the valve, the budget, and the memory — in `claude_hook_gate`. Here only the question:
    does this file have a same-named twin on another floor.
    """
    return claude_hook_run(CLAUDE_HOOK_GATE_TOOL_SHADOW_TOOLS, _look)


def _look(data: dict) -> str:
    """The remark for this write or empty. The check shape for `claude_hook_run`."""
    got = data.get('tool_input') or {}
    where = got.get('file_path') or got.get('notebook_path') or ''

    return claude_hook_gate_tool_shadow_format(claude_hook_gate_tool_shadow(where))


def _shadow_roots(where: str, roots) -> list:
    """Path directories in priority order: the project's floors first, the layer's after."""
    if roots:
        return [str(one) for one in roots]
    got = [str(one) for one in clacoto_tool_dirs(Path.cwd())]
    got.append(str(clacoto_path.clacoto_path_layer_root()))
    got += clacoto_path.clacoto_path_topic_dirs()
    return got


if __name__ == '__main__':
    sys.exit(main())
