#!/usr/bin/env python3
"""Checkpoint for review after an edit: the code is cut into three files — compare it with the rules.

The code rules it guards start at `docs/rule/code.md`: the same functionality does not live in two files,
DDD / SOLID / GRASP and names by the prefix rule, latin in names, privates below publics, dead code removed,
no wrapping that outlived its reason (overengineering, `code_structure.md` §6), documentation is up to date. While an edit lies in one file,
it is seen by the eyes together with the edit; at three files the change stops reading as a whole — and exactly at
that size "I'll look later" never arrives.

Search: code review checkpoint, three files batch, rules after an edit.
Documentation: claude_hook_gate_code_review

Usage: run by Claude Code as a `PostToolUse` hook; the call's JSON arrives on stdin.

## ⚠⚠ This is a `PostToolUse`: it does not cancel the edit, and cannot

The point stands **after** the write has happened (`PreToolUse` on these same tools
is already taken by `claude_hook_gate_tool_exists_check`). Hence two rules the cancelling checkpoints do not have:

* the remark comes to the agent as an answer to a **successful** call, so the text says plainly:
  do not cancel the edit — it must be reviewed;
* the checkpoint is called on **every** edit, that is, dozens of times per session. The threshold and the memory
  are arranged so that from a dozen calls the voice sounds once per batch of edits.

It is hung in `~/.claude/settings.json`:

    "PostToolUse": [{"matcher": "Write|Edit|MultiEdit|NotebookEdit",
      "hooks": [{"type": "command",
        "command": "/usr/bin/python3 clacoto/src/clacoto/hook_/claude_hook/gate/claude_hook_gate_code_review.py",
        "timeout": 60}]}]

## Batch = three files not yet spoken about

The count is by **files, not by key presses**: ten edits in one file are one edit in the eyes,
three files are already a change. The checkpoint gathers the set of code files
touched since the beginning of the transcript, plus the file of the current call (before the transcript lines it has not
arrived yet), and subtracts from it those it has already spoken about. Fewer than three — it stays silent;
enough gathered — it asks the question and appends the batch to the memory, so the next call asks
about new files, not chews over this one.

The episode key is the session id. Without the subtraction the checkpoint would shout at every edit after
the third; with a nit counter alone it would stay silent till the end of the day after the first
question.

## ⚠⚠ The hook runs no checks, it only asks

Every mechanical rule (lekalo14, names, layers, Cyrillic) is checked once, before the tests of a
landing (`docs/guide/deploy_ship.md`). A hook that repeated them would slow every edit down and
answer twice about the same line. What is left here is what a machine does not decide: whether the
functionality is smeared, whether the domain is in place, whether the left code is alive, whether an
abstraction outlived its reason. The checkpoint lists the files and the questions; the one who edited looks.

## How to step aside

    CLAUDE_GATE_CODE_REVIEW_PASS=1                     # one call, without editing the config
"""
from pathlib import Path

HOOK = {'event': 'PostToolUse', 'matcher': 'Write|Edit|MultiEdit',
        'kind': 'gate', 'budget_ms': 100, 'valve': 'CLAUDE_GATE_CODE_REVIEW_PASS'}


# The memory: `{session: {'asks': N, 'seen': [batch files], 'at': epoch}}`, a day (`tool/claude_hook_gate.md`).
CLAUDE_HOOK_GATE_CODE_REVIEW_SEEN = Path.home() / '.cache' / 'claude_hook_gate_code_review_seen.json'
CLAUDE_HOOK_GATE_CODE_REVIEW_MIN_FILES = 3                  # code files in the batch from which we speak
CLAUDE_HOOK_GATE_CODE_REVIEW_ASKS = 3                       # questions per day, then — silence
CLAUDE_HOOK_GATE_CODE_REVIEW_ROWS = 800                     # transcript records to parse
CLAUDE_HOOK_GATE_CODE_REVIEW_SHOWN = 6                      # files in the remark, then "and N more"
CLAUDE_HOOK_GATE_CODE_REVIEW_PASS = 'CLAUDE_GATE_CODE_REVIEW_PASS'
# Where to read the rules from: cwd — the project root; the layer lies either in the layout container
# ('.clacoto/core/docs/…') or as a submodule ('clacoto/…'), for the not-yet-migrated — a checkout
# ('docs/…') or 'py_modules/…'. The twin names join the row at call time, see `_rules_dirs`.
CLAUDE_HOOK_GATE_CODE_REVIEW_RULES_DIRS = ('docs',)
# The edit tools — they are also the matcher in `settings.json` and the cut-off in the hook's wrapping.
CLAUDE_HOOK_GATE_CODE_REVIEW_TOOLS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')
# What counts as code, and not as prose and not as markup. ⚠ `.md`, `.json`, `.html` are absent here
# deliberately: a text edit and a page edit are not a functionality edit; the prose has its own
# checkpoint (`claude_hook_gate_tool_exists_check`), the markup has no gate here.
CLAUDE_HOOK_GATE_CODE_REVIEW_SUFFIXES = ('.py', '.pyi', '.ipynb', '.js', '.mjs', '.cjs', '.jsx',
                                    '.tsx', '.ts', '.vue', '.svelte', '.php', '.sql', '.sh')
# Foreign and built: the agent's hand does not reach there, and there is no one to review.
CLAUDE_HOOK_GATE_CODE_REVIEW_SKIP = ('node_modules', '.git', 'dist', 'build', '.next', 'vendor',
                                '.venv', 'venv', '__pycache__', '.mypy_cache')


def claude_hook_gate_code_review(event: dict) -> dict:
    """The checkpoint's answer on an edit that just succeeded.

    Args:
        event: the hook input — the edited file in `tool_input`, the session transcript
            behind it, and the session id.

    Returns:
        dict: a `block` answer with the review question once a batch of three unseen
            code files has gathered; `{}` — say nothing.

    Search: code review hook answer batch of edits three files question
    """
    from clacoto.hook_.claude_hook.claude_hook import claude_hook_wanted                        # the plumbing: at call time

    data = event or {}

    if not claude_hook_wanted(data, CLAUDE_HOOK_GATE_CODE_REVIEW_TOOLS):
        return {}

    transcript = claude_hook_gate_code_review_journal(data)
    session = str(data.get('session_id') or '')
    tool_input = data.get('tool_input') or {}
    where = str(tool_input.get('file_path') or tool_input.get('notebook_path') or '')

    if not transcript or not session or not where:
        return {}

    verdict = claude_hook_gate_code_review_verdict(where, transcript, session)
    if not verdict['block']:
        return {}

    verdict = {**verdict, 'commands': _commands(), 'rules': _rules_rel()}
    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
    from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer
    clacoto_hook_widgets_stage(__name__, verdict, claude_hook_gate_code_review_widget(verdict).state)
    return claude_hook_gate_answer('PostToolUse', claude_hook_gate_code_review_widget(verdict),
                                   claude_hook_gate_code_review_format(verdict))


def claude_hook_gate_code_review_journal(data: dict) -> str:
    """Where the batch is counted over: the transcript of the call, with the journal behind it.

    Search: transcript path journal behind post-tool input
    """
    from clacoto.hook_.claude_hook.claude_hook import claude_hook_journal_path                  # the plumbing: at call time

    return claude_hook_journal_path(data)


def claude_hook_gate_code_review_verdict(path, transcript_path, session_id, seen_path=None,
                            now=None) -> dict:
    """Take the verdict on this edit: a batch of three files the review has not seen yet.

    Args:
        path: the file of the current call — from `tool_input`; it is not in the transcript yet.
        transcript_path: the session `.jsonl` from the hook input — everything edited before this.
        session_id: the session id; by it live the nit counter and the composition of the batches.
        seen_path: where the memory lies; empty — `CLAUDE_HOOK_GATE_CODE_REVIEW_SEEN`.
        now: a timestamp instead of the current one — for tests.

    ⚠ The default path is taken **at the moment of the call**, not at the moment of the declaration:
    a file bound by argument cannot be replaced in a test, and the check would bump into the owner's live
    memory.

    Returns:
        dict: {'block': bool, 'found': [batch files], 'why': str}.
            `found` — the files not yet spoken about.

    ⚠⚠ The memory is written **right here**, where the hold decision is: if it fails to reach the disk,
    every next call would ask the same question again — and that is shouting at every
    edit till the end of the day.

    Search: review batch verdict budget of questions memory writes here
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate import (claude_hook_gate_asked,          # the plumbing: at call time
                                      claude_hook_gate_forget, claude_hook_gate_note,
                                      claude_hook_gate_noted, claude_hook_gate_off,
                                      claude_hook_gate_spot)

    seen = claude_hook_gate_spot(seen_path or CLAUDE_HOOK_GATE_CODE_REVIEW_SEEN)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_CODE_REVIEW_PASS):
        return {'block': False, 'found': [],
                'why': f'released via {CLAUDE_HOOK_GATE_CODE_REVIEW_PASS}'}

    touched = claude_hook_gate_code_review_edits(transcript_path)

    # The current edit need not be in the transcript yet — we append it ourselves.
    if _is_code(path) and path not in touched:
        touched.append(path)

    if not touched:
        # No episode: no code was touched in this session. When it appears — the checkpoint will remember again.
        claude_hook_gate_forget(session_id, seen)

        return {'block': False, 'found': [], 'why': 'no code edits'}

    covered = {str(one) for one in (claude_hook_gate_noted(session_id, seen).get('seen') or [])}
    pending = [one for one in touched if one not in covered]

    if len(pending) < CLAUDE_HOOK_GATE_CODE_REVIEW_MIN_FILES:
        return {'block': False, 'found': pending,
                'why': f'{len(pending)} new files, threshold '
                       f'{CLAUDE_HOOK_GATE_CODE_REVIEW_MIN_FILES}'}

    asked = claude_hook_gate_asked(session_id, seen, now=now)

    if asked >= CLAUDE_HOOK_GATE_CODE_REVIEW_ASKS:
        return {'block': False, 'found': pending,
                'why': f'{asked} of {CLAUDE_HOOK_GATE_CODE_REVIEW_ASKS} questions — '
                       'the budget is exhausted'}

    claude_hook_gate_note(session_id, seen,
                     {'asks': asked + 1, 'seen': sorted(covered | set(pending))}, now=now)

    if claude_hook_gate_asked(session_id, seen, now=now) <= asked:
        # ⚠ The memory did not write — the directory turned out to be closed for writing, and `spot` did not
        # help it. Without the counter this question would repeat on every edit till the end
        # of the day; silence here is more honest than shouting, and it can be noticed by `why`.
        return {'block': False, 'found': pending,
                'why': 'the memory did not write — the checkpoint releases itself'}

    return {'block': True, 'found': pending,
            'why': f'code files in the batch: {len(pending)}'}


def claude_hook_gate_code_review_edits(transcript_path, rows=None) -> list:
    """Code files edited in the transcript — one per file, in the order of the edits.

    Args:
        transcript_path: the session `.jsonl`.
        rows: ready records instead of reading the file; for tests.

    Returns:
        list: paths of code files in the order of the first edit. Non-code (prose, markup) and
            service directories do not land here at all — they are not judged by this checkpoint.

    ⚠ The threshold counts **files**, not edits: ten key presses in one file
    remain one edit in the eyes, three files are already a change that must be seen
    whole.

    Search: transcript edited code files order of edits
    """
    from clacoto.hook_.claude_hook.claude_hook import (claude_hook_is_tool, claude_hook_tool_calls,     # the plumbing: at call time
                                        claude_hook_transcript_rows)

    rows = claude_hook_transcript_rows(transcript_path, CLAUDE_HOOK_GATE_CODE_REVIEW_ROWS) if rows is None else rows
    out = []

    for call in claude_hook_tool_calls(rows):
        if not claude_hook_is_tool(call['name'], CLAUDE_HOOK_GATE_CODE_REVIEW_TOOLS):
            continue

        tool_input = call['input'] or {}
        where = str(tool_input.get('file_path') or tool_input.get('notebook_path') or '')

        if where and _is_code(where) and where not in out:
            out.append(where)

    return out


def claude_hook_gate_code_review_widget(verdict) -> 'Widget':
    """The checkpoint remark as the three-line message: `CODE REVIEW [N FILES] "<names>"`.

    Search: code review widget, three-line message, checkpoint remark look

    The person sees the three lines; the full checklist for the agent is the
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
    found = list(verdict.get('found') or [])
    names = ', '.join(_code_review_short_name(one) for one in found[:3])
    count = {1: 'one', 2: 'two', 3: 'three'}.get(len(found), str(len(found)))
    return widget_message('CODE REVIEW', f'{len(found)} FILES', 'warn', names,
                          f'one edit touched {count} code files',
                          'look at them together', state='batch')


def claude_hook_gate_code_review_format(verdict) -> str:
    """Gather the remark the agent will read instead of continuing the work, drawn plain.

    Search: code review remark text, gate note format.
    """
    from clacoto.widget_.widget_plain import widget_plain    # the draw: at call time

    return widget_plain(_claude_hook_gate_code_review_agent_widget(verdict))


def _code_review_short_name(path: str) -> str:
    """The short name of a touched file: basename, `code_.` prefix and extension stripped."""
    name = str(path or '').rsplit('/', 1)[-1]
    if name.startswith('code_.'):
        name = name[len('code_.'):]
    if '.' in name:
        name = name.rsplit('.', 1)[0]
    return name


def _claude_hook_gate_code_review_agent_widget(verdict) -> 'Widget':
    """The checkpoint remark as the agent's text: the checklist wording as parts.

    The wording is the one the remark always carried, drawn plain by `*_format`.
    """
    from clacoto.widget_.widget import Gap, Text, Widget

    verdict = verdict or {}
    if verdict.get('func'):
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_failure_format
        return Widget(state='failure', parts=[Text(text=clacoto_hook_widgets_failure_format(verdict))])
    if not verdict.get('block'):
        return Widget(state='silent', parts=())

    from clacoto.project.project import project_exec, project_find_cmd         # the layer: at call time

    commands = verdict.get('commands') if isinstance(verdict.get('commands'), dict) else {}
    find_cmd = str(commands.get('find') or project_find_cmd())
    impact = str(commands.get('impact')
                 or project_exec('clacoto.code_.code_impact', '<name>'))
    import_cmd = str(commands.get('import')
                     or project_exec('clacoto.code_.code_import', '<file>'))
    dead_cmd = str(commands.get('dead')
                   or project_exec('clacoto.code_.code_dead', '<directory>', '--private'))
    scope_cmd = str(commands.get('scope') or project_exec('clacoto.commit_.commit_scope'))
    spell_cmd = str(commands.get('spell')
                    or project_exec('clacoto_tools.dictionary_.dictionary_spell_check_ru'))
    rules = str(verdict.get('rules') or _rules_rel())

    found = verdict['found']
    parts = [
        Text(text=f'CHECKPOINT (code review): the edit touched {len(found)} code files — one file'),
        Text(text='is seen together with the edit, three no longer read as a whole'),
        Text(text=f'({rules}). Do not cancel the edit — it succeeded,'),
        Text(text='it must be looked at:'),
    ]
    for one in found[:CLAUDE_HOOK_GATE_CODE_REVIEW_SHOWN]:
        parts.append(Text(text=f'  {one}'))
    if len(found) > CLAUDE_HOOK_GATE_CODE_REVIEW_SHOWN:
        parts.append(Text(text=f'  … and {len(found) - CLAUDE_HOOK_GATE_CODE_REVIEW_SHOWN} more'))
    parts += [
        Gap(),
        Text(text='What to check for the touched functionality (the boundary is this edit and what'),
        Text(text='reads it, not the whole repository):'),
        Text(text='1. Whether the same functionality is smeared across files: one logic is answered by'),
        Text(text='   one pattern, a second similar place is already a point of difference in it, not a second'),
        Text(text=f'   function (`code_structure.md` §3, §5). `{impact}` — who else'),
        Text(text=f'   does this; `{find_cmd} "<what you are doing>"` — whether this is not in the common layer.'),
        Text(text='2. DDD / SOLID / GRASP: the name — a chain of objects from general to specific, the action'),
        Text(text='   only at the end, a verb first is forbidden (`log_save`, not `save_log`); the name of a'),
        Text(text='   FILE has no actions ever (`mysql_seed.py` → `mysql_seed_up()`); a public'),
        Text(text='   function is named by the prefix of its file (`code.md` §2.2); a folder — an object, a subfolder at three'),
        Text(text='   objects in the chain and more than two final neighbours, the file name in it holds the whole'),
        Text(text='   chain (`http/log/http_log_json.py`, `code_folders.md` §1); a file stands in its domain'),
        Text(text='   (`code_folders.md` §1, `code_structure.md` §2), project knowledge has not leaked into the common layer (`code_structure.md` §7).'),
        Text(text=f'3. The dead left by this edit is removed: `{import_cmd}`'),
        Text(text=f'   — imports not read by it, `{dead_cmd}`'),
        Text(text='   — names nobody calls.'),
        Text(text='4. The documentation is up to date: the new functionality is described in detail, the removed'),
        Text(text='   is no longer mentioned — a line per touched module in `docs/` or in'),
        Text(text=f'   the project\'s `.claude/docs/` (`{scope_cmd}` will show the holes).'),
        Text(text=f'5. No typos in the written prose: `{spell_cmd}` —'),
        Text(text='   a word unfamiliar to the dictionary whose one-letter substitution is frequent in the repository.'),
        Text(text='   ⚠ The corpus needs the whole root, per a single file the check goes blind; your own craft word —'),
        Text(text='   into `.spell-allow`.'),
        Text(text='6. Overengineering (`code_structure.md` §6) — look at the files WHOLE, not only your edit:'),
        Text(text='   an abstraction with one implementation, an option nobody passes, a wrapper-'),
        Text(text='   rename, a fallback for a removed mode, a flag that is never changed anywhere.'),
        Text(text='   Left deliberately (a foreign format, a known second case) — put the reason in the docstring.'),
        Gap(),
        Text(text='We do not continue until the list is walked: name a verdict on each item — or'),
        Text(text='say aloud why the item is not about this. The question is one per batch of edits;'),
        Text(text=f'release: {CLAUDE_HOOK_GATE_CODE_REVIEW_PASS}=1.'),
    ]
    return Widget(state='batch', parts=tuple(parts))


def _rules_dirs() -> tuple:
    """The rule folders, the layer twins included — by name, so the layer import stays lazy."""
    from clacoto.project.project import (CLACOTO_SUBMODULE_DIR,       # the layer: at call time
                                         CLACOTO_SUBMODULE_HOME, PROJECT_LEGACY_SUBMODULE_DIR)

    return (*CLAUDE_HOOK_GATE_CODE_REVIEW_RULES_DIRS,
            f'{CLACOTO_SUBMODULE_HOME}/docs', f'{CLACOTO_SUBMODULE_DIR}/docs',
            f'{PROJECT_LEGACY_SUBMODULE_DIR}/docs')


def _rules_rel() -> str:
    """The path to the rules from the current directory — whichever layer is around, that one is named."""
    from clacoto_tools.config_.config_root import config_root_layer_checkout            # the layer: at call time

    for folder in _rules_dirs():
        if (Path(folder) / 'rule' / 'code.md').exists():
            return f'{folder}/rule/code.md'

    root = config_root_layer_checkout()                                            # the layer of this file itself

    return str(Path(root) / 'docs' / 'rule' / 'code.md') if root else 'docs/rule/code.md'   # no layer around


def _is_code(where) -> bool:
    """Whether it is code — not prose, not markup, not foreign built.

    ⚠ The service directories are checked by **names in the path**, not by a prefix: an edit
    lies in a repository, and the repository can stand anywhere.
    """
    spot = str(where)

    if not spot.lower().endswith(CLAUDE_HOOK_GATE_CODE_REVIEW_SUFFIXES):
        return False

    return not any(part in CLAUDE_HOOK_GATE_CODE_REVIEW_SKIP for part in Path(spot).parts[:-1])


def _commands() -> dict:
    """The runnable layer commands the review names — captured once for the recorded input."""
    from clacoto.project.project import project_exec, project_find_cmd    # the layer: at call time

    return {
        'find': project_find_cmd(),
        'impact': project_exec('clacoto.code_.code_impact', '<name>'),
        'import': project_exec('clacoto.code_.code_import', '<file>'),
        'dead': project_exec('clacoto.code_.code_dead', '<directory>', '--private'),
        'scope': project_exec('clacoto.commit_.commit_scope'),
        'spell': project_exec('clacoto_tools.dictionary_.dictionary_spell_check_ru'),
    }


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

    raise SystemExit(claude_hook_cli(claude_hook_gate_code_review, HOOK))