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

Search: tool exists checkpoint write gate, layer candidates before writing code, one time cancel write
Documentation: claude_hook_gate_tool_exists_check
"""
from functools import lru_cache
from pathlib import Path

HOOK = {'event': 'PreToolUse', 'matcher': 'Write|Edit|MultiEdit|NotebookEdit', 'kind': 'gate',
        'budget_ms': 100, 'valve': 'CLAUDE_GATE_TOOL_EXISTS_CHECK_PASS'}

# Where the shown is remembered. ⚠ Not in the project: the checkpoint is common, and there are many projects.
CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SEEN = Path.home() / '.cache' / 'claude_hook_gate_tool_exists_check_seen.json'

# How many cancellations per file. One: see ⚠⚠ "cancels once" above.
CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_ASKS = 1

# The tools the checkpoint is placed on.
CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_TOOLS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')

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
CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_BLIND = ('scratchpad/', '/.venv/',
                          'node_modules/', 'migrations/')


def claude_hook_gate_tool_exists_check(event: dict) -> dict:
    """The checkpoint's answer on the write about to happen.

    Args:
        event: the hook input — `tool_name`, `tool_input` with where and what is written.

    Returns:
        dict: a `deny` answer with the candidates on the first find for the file; `{}` — pass.

    Search: write checkpoint hook answer, deny the write with candidates
    """
    where, code = _written(event or {})
    verdict = claude_hook_gate_tool_exists_check_verdict(where, code)
    if not verdict['block']:
        return {}

    from clacoto.project.project import project_exec, project_find_cmd    # the layer: at call time

    verdict = {**verdict, 'find_cmd': project_find_cmd(),
               'exec_cmd': project_exec('clacoto.tool_.tool_find_steps')}
    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
    from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer
    clacoto_hook_widgets_stage(__name__, verdict, claude_hook_gate_tool_exists_check_widget(verdict).state)
    return claude_hook_gate_answer('PreToolUse', claude_hook_gate_tool_exists_check_widget(verdict),
                                   claude_hook_gate_tool_exists_check_format(verdict))


def claude_hook_gate_tool_exists_check_verdict(path, code, seen_path=None, now=None) -> dict:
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

    Search: cancel write first time only, checkpoint memory of shown candidates
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate import (claude_hook_gate_asked, claude_hook_gate_forget,
                                                   claude_hook_gate_off, claude_hook_gate_remember,
                                                   claude_hook_gate_spot)         # the plumbing: at call time

    where = str(path or '')
    seen = claude_hook_gate_spot(seen_path or CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SEEN)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_PASS):
        return {'block': False, 'found': [], 'why': f'released via {CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_PASS}'}

    if not where.endswith(CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_SUFFIXES):
        return {'block': False, 'found': [], 'why': 'not code'}

    if any(one in where for one in _blind()) or set(where.split('/')) & set(_blind_dirs()):
        return {'block': False, 'found': [], 'why': 'a blind path'}

    found = (globals().get('tool_instead') or _tool_instead)(code)   # the seam: a test may have rewritten the name

    if not found:
        # ⚠ The episode is closed: there are no more marks in the file. If they come back tomorrow — the checkpoint will cancel
        # once again, instead of staying silent by yesterday's memory.
        claude_hook_gate_forget(where, seen)

        return {'block': False, 'found': [], 'why': 'no marks'}

    if claude_hook_gate_asked(where, seen, now=now) >= CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_ASKS:
        return {'block': False, 'found': found, 'why': 'the candidates were already shown'}

    claude_hook_gate_remember(where, seen, now=now)

    return {'block': True, 'found': found, 'why': 'the candidates are shown for the first time'}


def claude_hook_gate_tool_exists_check_widget(verdict) -> 'Widget':
    """The duplication remark as the three-line message: `TOOL EXISTS [STOPPED ONCE] "<tool>"`.

    Search: tool exists widget, three-line message, candidate note look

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
    found = verdict.get('found') or []
    name = ''
    if found and isinstance(found[0], dict):
        tools = found[0].get('tools') or []
        if tools and isinstance(tools[0], dict):
            name = str(tools[0].get('name') or '')
    return widget_message('TOOL EXISTS', 'STOPPED ONCE', 'bad', name or 'a ready tool',
                          'looks like this is already written',
                          'read it, or repeat the write', state='candidates')


def claude_hook_gate_tool_exists_check_format(verdict) -> str:
    """The remark for the agent: what the layer already knows and what to do now, drawn plain.

    Search: checkpoint note with candidates, what the layer already knows note
    """
    from clacoto.widget_.widget_plain import widget_plain    # the draw: at call time

    return widget_plain(_claude_hook_gate_tool_exists_check_agent_widget(verdict))


@lru_cache(maxsize=1)

def _claude_hook_gate_tool_exists_check_agent_widget(verdict) -> 'Widget':
    """The duplication remark as the agent's text: the candidate block and the what-to-do.

    The wording is the one the remark always carried — the candidate block is the
    one `tool_instead_format` draws in words, as parts now.
    """
    from clacoto.widget_.widget import Command, Gap, Text, Widget

    verdict = verdict or {}
    if verdict.get('func'):
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_failure_format
        return Widget(state='failure', parts=[Text(text=clacoto_hook_widgets_failure_format(verdict))])
    if not verdict.get('block'):
        return Widget(state='silent', parts=())
    from clacoto.project.project import project_exec, project_find_cmd            # the layer: at call time

    find_cmd = str(verdict.get('find_cmd') or project_find_cmd())
    exec_cmd = str(verdict.get('exec_cmd') or project_exec('clacoto.tool_.tool_find_steps'))
    parts = [
        Text(text='The write is cancelled by the checkpoint of the common layer — one time only.'),
        Gap(),
    ]
    found = verdict.get('found') or []
    if not found:
        parts += [
            Text(text='No marks found. ⚠ This does not mean "there is nothing ready" — it means the'),
            Text(text=f'mark is not in the list. Ask in words: {find_cmd} "<what you do>"'),
        ]
    else:
        parts.append(Text(text='Looks like this is already done:'))
        for one in found:
            parts.append(Gap())
            parts.append(Text(text=f"  {one['line']}"))
            for tool in one.get('tools') or []:
                parts.append(Command(text=f"→ {tool['where']}:{tool['name']}"))
                parts.append(Text(text=f"       {tool['summary']}"))
        parts += [Gap(),
                  Text(text='⚠ These are candidates, not a verdict: whether one fits is up to you.')]
    parts += [
        Gap(),
        Text(text='What to do: read the docstring of a fitting candidate in full (half of the'),
        Text(text='"wrong ones" turn out to be the right ones) and either take it or repeat the write — the second'),
        Text(text='attempt passes. Nothing fitting — ask in words:'),
        Command(text=f'{find_cmd} "<what you are doing>"'),
        Command(text=f'{exec_cmd} "<step>, then <step>; otherwise <step>"'),
    ]
    return Widget(state='candidates', parts=tuple(parts))


def _tool_instead(code: str, root=None) -> list:
    """The inventory of candidates, imported at call time — the pattern keeps the top of the module clean.

    Search: candidate inventory of the duplication gate, lazy layer import
    """
    from clacoto.tool_.tool_instead import tool_instead as core            # the layer: at call time

    return core(code, root=root)


def _blind() -> tuple:
    # Paths the checkpoint does not look at, with its own home last. The home — from the layer
    # root that serves this process: the checkpoint must be blind to itself wherever it stands;
    # a wheel install has no `hooks/` at all.
    from clacoto_tools.config_.config_root import config_root_layer_checkout             # the layer: at call time

    blind = list(CLAUDE_HOOK_GATE_TOOL_EXISTS_CHECK_BLIND)

    root = config_root_layer_checkout()

    if root:
        blind.append(f'{root / "src" / "clacoto" / "hook_" / "claude_hook" / "gate"}/')

    return tuple(blind)


@lru_cache(maxsize=1)
def _blind_dirs() -> tuple:
    # The common layer's directories of the layout: blind by path SEGMENT — the substring
    # 'clacoto/' would also blind the project's working folder '.clacoto/'.
    from clacoto.project.project import CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR

    return CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR


def _written(data: dict) -> tuple:
    """Where and what is written — from the fields of `Write`, `Edit`, `MultiEdit`, `NotebookEdit`.

    ⚠ For `Edit` we look at the **new** piece, not the whole file: a mark from the old code
    would cancel an edit of any line in a file written long ago.
    """
    got = data.get('tool_input') or {}
    where = got.get('file_path') or got.get('notebook_path') or ''
    code = got.get('content') or got.get('new_string') or got.get('new_source') or ''
    if not code and isinstance(got.get('edits'), list):    # MultiEdit: every piece of the batch
        code = '\n'.join(str(one.get('new_string') or '') for one in got['edits'] if isinstance(one, dict))

    return where, code


def __getattr__(name: str):
    """A trace of the old contract: the name `tool_instead` answers the seam, until a test rewrites it.

    Until the first appeal the name lives nowhere — and `monkeypatch` takes the old value
    through the same door, so the compatibility test sees the swap and the undo.

    Search: module attribute fallback, compatibility seam of the duplication gate
    """
    if name == 'tool_instead':
        return _tool_instead

    raise AttributeError(f'module {__name__} has no attribute {name!r}')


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

    raise SystemExit(claude_hook_cli(claude_hook_gate_tool_exists_check, HOOK))