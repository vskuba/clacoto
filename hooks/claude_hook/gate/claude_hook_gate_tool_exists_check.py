"""
Checkpoint before writing code: first look whether this is already in the common layer.

Works as a Claude Code hook on `Write`/`Edit`, shared by all projects. It sees the text
about to be written, looks for craft marks in it (`tool_instead`) and, if it found
some, **cancels the write once**, showing what this is already done with.

## ⚠⚠ Why a checkpoint, when there is a search

The intent-based search has existed for a long time, stands as the first rule in `CLAUDE.md`, and works
in one and a half seconds. And still, in a single session, five own wrappers were written on top of ready ones:
for the remote stack, for a one-off database query, for Cyrillic search in names, for migration rehearsal,
and for a page screenshot. Each was found by the search as the first line.

The rule did not fire once — not because it is unclear, but because **you have to remember to call
the search**, and the one writing code is busy with something else at that moment. A reminder
that depends on the memory of the one it is addressed to does not work by design.

Hence the checkpoint: it does not ask to remember, it **stands in the way**.

## ⚠⚠ It cancels once, it does not hold

The second write to the same file passes. This is the main thing in the design:

    first attempt   → cancel + a list of candidates
    second attempt  → pass

A checkpoint that cancels always is a checkpoint that gets removed: writing has to be done. Its
task is not to forbid the own, but not to let it be written **without looking**. Looked and
decided it is not the one (half of the "wrong ones" turn out to be the ones — but not all), — write.

⚠ The memory of what was shown lives a day and lies on disk (`CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SEEN`): a day
later the same write will show the candidates again. The file is lost — the memory is lost too, and one
extra cancellation. This is cheaper than the reverse. The memory's design — `claude_hook_gate`.

## What the checkpoint does not do

⚠⚠ It does not look at the common layer or at its own home. The reason for both is the same: there the marks are
listed **as a list of marks**, and the checkpoint would cancel its own fix. Verified
at a dear price — the very first write of this file in a new place was cancelled by it itself.

⚠ It does not look at prose — `.md`, `.txt`, `.json`, `.html`: a mark in a documentation
text means nothing, and the noise it gives is just as much.

⚠ It does not decide whether it is a duplication. `tool_instead` returns **candidates**; the one who looks
is the human or the agent. The checkpoint only ensures that someone looks.
"""
import sys
from pathlib import Path

# ⚠ Loading via `spec_from_file_location` (what the suite does) does not put the layer's root
# onto the search path itself, while running the file by path does, via sys.path[0].
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/, and src/ onto the path itself
from claude_hook.claude_hook import claude_hook_run                               # noqa: E402
from claude_hook.gate.claude_hook_gate import (claude_hook_gate_asked, claude_hook_gate_forget,  # noqa: E402
                                      claude_hook_gate_off, claude_hook_gate_remember,
                                      claude_hook_gate_spot)
from clacoto.tool_.tool_instead import tool_instead, tool_instead_format              # noqa: E402
from clacoto.project.project import (CLACOTO_SUBMODULE_DIR, CLACOTO_SUBMODULE_HOME,
                               PROJECT_LEGACY_SUBMODULE_DIR,  # noqa: E402
                               project_exec, project_find_cmd)

# Where the shown is remembered. ⚠ Not in the project: the checkpoint is common, and there are many projects.
CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SEEN = Path.home() / '.cache' / 'claude_hook_gate_tool_exists_check_seen.json'

# How many cancellations per file. One: see ⚠⚠ "cancels once" above.
CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_ASKS = 1

# The tools the checkpoint is placed on.
CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_TOOLS = ('Write', 'Edit', 'NotebookEdit')

# The environment variable releasing the checkpoint entirely. ⚠ The name is its own and long: the valve is
# a deal with the human, it is written in the documentation and is needed at three in the morning. A foreign
# short name from a foreign namespace gets lost in the `env` output next to dozens of foreign ones.
CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_PASS = 'CLAUDE_GATE_TOOL_EXISTS_CHECK_PASS'

# What the checkpoint looks at: code, and only it.
CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SUFFIXES = ('.py', '.sh', '.sql', '.js')

# Paths the checkpoint does not look at.
#
# ⚠⚠ The common layer and the checkpoints' own home first of all: in both the marks are
# listed as a list of marks. The home is taken from `__file__`, not a string: the checkpoint must be blind
# to itself, wherever it is put.
# The common layer's directories: blind by path SEGMENT — the substring 'clacoto/' would also blind
# the project's working folder '.clacoto/'.
CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_BLIND_DIRS = (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)
CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_BLIND = ('scratchpad/', '/.venv/',
                          'node_modules/', 'migrations/',
                          f'{CLACOTO_SUBMODULE_HOME}/',   # the layer in the container of the layout
                          f'{Path(__file__).resolve().parent}/')


def claude_hook_gate_tool_exists_check(path, code, seen_path=None, now=None) -> dict:
    """Whether to let this write through.

    Args:
        path: where the write goes.
        code: what is written — the whole text or the new piece of an edit.
        seen_path: where the memory lies; empty — `CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SEEN`.
        now: the epoch "now"; only for tests.

    Returns:
        dict: `{block, found, why}` — whether to cancel the write, the `tool_instead` findings, and
        a line about the decision. `block` is false on any of: no marks, a blind path,
        the candidates for this file were already shown, the checkpoint is released.

    ⚠⚠ The second call on the same file passes — see ⚠⚠ in the module docstring.
    The memory of what was shown is written **right here**, not by the caller: if it forgets to
    do that, the checkpoint would stand to the death.

    ⚠ The memory path is taken at the moment of the call, not at the moment of the declaration: a file
    bound by argument cannot be replaced in a test, and the check would bump into the owner's live
    memory.
    """
    where = str(path or '')
    seen = claude_hook_gate_spot(seen_path or CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SEEN)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_PASS):
        return {'block': False, 'found': [], 'why': f'released via {CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_PASS}'}

    if not where.endswith(CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SUFFIXES):
        return {'block': False, 'found': [], 'why': 'not code'}

    if any(one in where for one in CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_BLIND) or (
            set(where.split('/')) & set(CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_BLIND_DIRS)):
        return {'block': False, 'found': [], 'why': 'a blind path'}

    found = tool_instead(code)

    if not found:
        # ⚠ The episode is closed: there are no more marks in the file. If they come back tomorrow — the checkpoint will cancel
        # once again, instead of staying silent by yesterday's memory.
        claude_hook_gate_forget(where, seen)

        return {'block': False, 'found': [], 'why': 'no marks'}

    if claude_hook_gate_asked(where, seen, now=now) >= CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_ASKS:
        return {'block': False, 'found': found, 'why': 'the candidates were already shown'}

    claude_hook_gate_remember(where, seen, now=now)

    return {'block': True, 'found': found, 'why': 'the candidates are shown for the first time'}


def claude_hook_gate_tool_exists_check_format(verdict) -> str:
    """The remark for the agent: what the layer already knows and what to do now."""
    if not verdict.get('block'):
        return ''

    return '\n'.join((
        'The write is cancelled by the checkpoint of the common layer — one time only.',
        '',
        tool_instead_format(verdict['found']),
        '',
        'What to do: read the docstring of a fitting candidate in full (half of the',
        '"wrong ones" turn out to be the right ones) and either take it or repeat the write — the second',
        'attempt passes. Nothing fitting — ask in words:',
        f'    {project_find_cmd()} "<what you are doing>"',
        f'    {project_exec("clacoto.tool_.tool_find_steps")} "<step>, then <step>; otherwise <step>"',
    ))


def main() -> int:
    """The `PreToolUse` hook on `Write`/`Edit`: code 2 cancels the write, 0 lets it through.

    ⚠ Input parsing, return codes, and "pass on its own breakage" — in `claude_hook`;
    the valve, the budget, and the memory — in `claude_hook_gate`. Here only the question: what write it is and
    whether to hold it.
    """
    return claude_hook_run(CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_TOOLS, _look)


def _look(data: dict) -> str:
    """The remark for this write or empty. The check shape for `claude_hook_run`."""
    where, code = _written(data)

    return claude_hook_gate_tool_exists_check_format(claude_hook_gate_tool_exists_check(where, code))


def _written(data: dict) -> tuple:
    """Where and what is written — from the fields of `Write`, `Edit`, and `NotebookEdit`.

    ⚠ For `Edit` we look at the **new** piece, not the whole file: a mark from the old code
    would cancel an edit of any line in a file written long ago.
    """
    got = data.get('tool_input') or {}
    where = got.get('file_path') or got.get('notebook_path') or ''
    code = got.get('content') or got.get('new_string') or got.get('new_source') or ''

    return where, code


if __name__ == '__main__':
    sys.exit(main())