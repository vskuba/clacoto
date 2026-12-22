#!/usr/bin/env python3
"""Checkpoint for review after an edit: the code is cut into three files — compare it with the rules.

The code rules it guards start at `clacoto/docs/rule/code.md`: the same functionality does not live in two files,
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
        "command": "/usr/bin/python3 clacoto/hooks/claude_hook/gate/claude_hook_gate_code_review.py",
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

## What the checkpoint counts itself and what the agent decides

Items with a machine formulation it counts **itself** — the ready `tool_typo_cyrillic` (`code_latin.md` §1), `code_lint` (`code_layout.md` §1, `docs/rule/pattern_tool.md` §5), `code_deps_layers` (the core/tools boundary, `docs/guide/clacoto.md`), and
`code_overengineering` (`code_structure.md` §6) over the batch files, and puts the findings in the remark:
the price is one `ast`
per file, and without them the agent spends a round on what is already counted.

## ⚠⚠ Overengineering is judged by the whole file, not by the edit

New code is rarely overcomplicated — it becomes that way through the old: an abstraction outlived
two of its three implementations, an option is no longer passed by anyone, an old name stayed as a wrapper.
So `code_overengineering` looks at the **whole** batch file: entered legacy for one line — you will see the wrapping
of past edits around it. Heirs of abstractions it searches by the git repository root of each file — a batch
can be in two projects at once.

The judge items — whether the functionality is smeared, whether the domain is in place, whether the
left code is alive, whether the docs of the removed do not promise — the checkpoint **does not decide**: it has no
context of the edit, and a false verdict "smeared" costs more than silence. It lists the files and the
checks; the one who edited looks.

## ⚠⚠ Spelling is named as a command, not counted, and for two reasons

`dictionary_spell_check_ru` catches typos in docstrings and comments — exactly the layer
that is edited by these same calls. But it cannot be run here:

1. **It works by the corpus, not by the file.** A typo is told from a term by a substitution
   that occurs often in the repository; on a single file there are no frequencies, and the check
   goes blind — it does not err, it stays silent. So calling it "per batch file", like
   `tool_typo_cyrillic`, is pointless by design.
2. **A full run costs 5.7 s** against fractions of a second for the `ast` checks, and the checkpoint
   fires on every batch of edits.

So the item stands in the same row as "is the functionality smeared" and "is the dead removed":
the command is named, the one who edited looks.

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
CLAUDE_HOOK_GATE_CODE_REVIEW_FOUND = 5                      # mechanical findings per check
CLAUDE_HOOK_GATE_CODE_REVIEW_PASS = 'CLAUDE_GATE_CODE_REVIEW_PASS'
# Where to read the rules from: cwd — the project root; the layer lies either in the layout container
# ('.clacoto/core/docs/…') or as a submodule ('clacoto/…'), for the not-yet-migrated — a checkout
# ('docs/…') or 'py_modules/…'. The twin names join the row at call time, see `_rules_dirs`.
CLAUDE_HOOK_GATE_CODE_REVIEW_RULES_DIRS = ('docs',)
# The edit tools — they are also the matcher in `settings.json` and the cut-off in the hook's wrapping.
CLAUDE_HOOK_GATE_CODE_REVIEW_TOOLS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')
# What counts as code, and not as prose and not as markup. ⚠ `.md`, `.json`, `.html` are absent here
# deliberately: a text edit and a page edit are not a functionality edit, they have their own checkpoints
# (`claude_hook_gate_tool_exists_check` guards the prose, `claude_hook_gate_design_review_live` — the markup).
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
    from claude_hook.claude_hook import claude_hook_wanted                        # the plumbing: at call time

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
    from claude_hook.claude_hook_widget_states import claude_hook_widget_code_review_state
    clacoto_hook_widgets_stage(__name__, verdict, claude_hook_widget_code_review_state(verdict))
    return {'decision': 'block',
            'reason': claude_hook_gate_code_review_format(verdict)}


def claude_hook_gate_code_review_journal(data: dict) -> str:
    """Where the batch is counted over: the transcript of the call, with the journal behind it.

    Search: transcript path journal behind post-tool input
    """
    from claude_hook.claude_hook import claude_hook_journal_path                  # the plumbing: at call time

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
        dict: {'block': bool, 'found': [batch files], 'lint': {…}, 'why': str}.
            `found` — the files not yet spoken about; `lint` — the mechanical findings
            on them, and only when we hold the question.

    ⚠⚠ The memory is written **right here**, where the hold decision is: if it fails to reach the disk,
    every next call would ask the same question again — and that is shouting at every
    edit till the end of the day.

    Search: review batch verdict budget of questions memory writes here
    """
    from claude_hook.gate.claude_hook_gate import (claude_hook_gate_asked,          # the plumbing: at call time
                                      claude_hook_gate_forget, claude_hook_gate_note,
                                      claude_hook_gate_noted, claude_hook_gate_off,
                                      claude_hook_gate_spot)

    seen = claude_hook_gate_spot(seen_path or CLAUDE_HOOK_GATE_CODE_REVIEW_SEEN)

    if claude_hook_gate_off(CLAUDE_HOOK_GATE_CODE_REVIEW_PASS):
        return {'block': False, 'found': [], 'lint': {},
                'why': f'released via {CLAUDE_HOOK_GATE_CODE_REVIEW_PASS}'}

    touched = claude_hook_gate_code_review_edits(transcript_path)

    # The current edit need not be in the transcript yet — we append it ourselves.
    if _is_code(path) and path not in touched:
        touched.append(path)

    if not touched:
        # No episode: no code was touched in this session. When it appears — the checkpoint will remember again.
        claude_hook_gate_forget(session_id, seen)

        return {'block': False, 'found': [], 'lint': {}, 'why': 'no code edits'}

    covered = {str(one) for one in (claude_hook_gate_noted(session_id, seen).get('seen') or [])}
    pending = [one for one in touched if one not in covered]

    if len(pending) < CLAUDE_HOOK_GATE_CODE_REVIEW_MIN_FILES:
        return {'block': False, 'found': pending, 'lint': {},
                'why': f'{len(pending)} new files, threshold '
                       f'{CLAUDE_HOOK_GATE_CODE_REVIEW_MIN_FILES}'}

    asked = claude_hook_gate_asked(session_id, seen, now=now)

    if asked >= CLAUDE_HOOK_GATE_CODE_REVIEW_ASKS:
        return {'block': False, 'found': pending, 'lint': {},
                'why': f'{asked} of {CLAUDE_HOOK_GATE_CODE_REVIEW_ASKS} questions — '
                       'the budget is exhausted'}

    claude_hook_gate_note(session_id, seen,
                     {'asks': asked + 1, 'seen': sorted(covered | set(pending))}, now=now)

    if claude_hook_gate_asked(session_id, seen, now=now) <= asked:
        # ⚠ The memory did not write — the directory turned out to be closed for writing, and `spot` did not
        # help it. Without the counter this question would repeat on every edit till the end
        # of the day; silence here is more honest than shouting, and it can be noticed by `why`.
        return {'block': False, 'found': pending, 'lint': {},
                'why': 'the memory did not write — the checkpoint releases itself'}

    return {'block': True, 'found': pending, 'lint': claude_hook_gate_code_review_lint(pending),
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
    from claude_hook.claude_hook import (claude_hook_is_tool, claude_hook_tool_calls,     # the plumbing: at call time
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


def claude_hook_gate_code_review_lint(paths) -> dict:
    """The mechanical half of the checks — per batch file, without judging the meaning.

    Search: lint batch files, cyrillic findings, overengineering findings.

    Args:
        paths: the batch file paths; non-`.py` and unreadable are skipped.

    Returns:
        dict: {'cyrillic': the `tool_typo_cyrillic` findings, 'lint': the findings
            of `code_lint`, 'over': the findings of `code_overengineering`, 'layers':
            the boundary findings of `code_deps_layers` — per `.py` and
            `.php`}. All fields empty — the mechanics are clean. The findings have
            `file` substituted — the path of the file they are from. The judge items
            (whether the functionality is smeared, whether the code is alive, whether the docs are up to date) are **not**
            counted here: the checkpoint has no context of the edit.

    ⚠ Cyrillic is judged by `tool_typo_cyrillic`, not by `code_cyrillic`: the former sees
    **the name itself** of a function or a dictionary key, while the latter looks at names inside the body — that
    is, a file with `def ai_face()` and a latin body would pass by. Only `.py` are parsed — `ast`; for `.js`, `.php`,
    and others the grep templates of `code_latin.md` §1 remain. `code_lint` is called with `cyrillic=False`:
    its Cyrillic lane would report the very same findings twice.

    ⚠ A break on one file does not cancel the findings from the others: that file is silently
    skipped. The checkpoint is obliged to release the call on its own breakage
    anyway (`tool/claude_hook_protocol.md`), but better not to let it reach the wrapping: there the whole list goes silent.
    """
    cyr, lint_findings, over, layers = [], [], [], []

    from clacoto.code_.code_lint import code_lint                                   # the layer: at call time
    from clacoto.code_.code_overengineering import code_overengineering
    from clacoto.clacoto.code_.code_deps import code_deps_layers
    from clacoto.tool_.tool_typo import tool_typo_cyrillic

    for spot in paths or []:
        if str(spot).lower().endswith('.php'):
            try:
                # PHP: overengineering only — Cyrillic and order are not visible by `ast` in it.
                over.extend(one for one in code_overengineering([spot], root=_repo_root(spot))
                            if one['kind'] != 'skipped')
            except Exception:  # noqa: BLE001 — the file is silently skipped, see ⚠ above
                pass
            continue

        if not str(spot).lower().endswith('.py'):
            continue

        try:
            if not Path(spot).is_file():
                continue

            # The `where` field of the findings is a path relative to the root, and the root here is the file
            # itself: in the remark only a bare name without a directory would remain.
            cyr.extend(dict(one, file=str(spot)) for one in tool_typo_cyrillic(Path(spot)))
            lint_findings.extend(code_lint(str(spot), cyrillic=False))
            over.extend(code_overengineering([spot], root=_repo_root(spot)))
            layers.extend(code_deps_layers(spot))
        except Exception:      # noqa: BLE001 — the file is silently skipped, see ⚠ above
            continue

    return {'cyrillic': cyr, 'lint': lint_findings, 'over': over, 'layers': layers}


def claude_hook_gate_code_review_format(verdict) -> str:
    """Gather the remark the agent will read instead of continuing the work.

    Search: code review remark text, gate note format.
    """
    if not verdict.get('block'):
        return ''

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
    typo_cmd = str(commands.get('typo')
                   or project_exec('clacoto.tool_.tool_typo', '--cyrillic'))
    over_cmd = str(commands.get('overengineering')
                   or project_exec('clacoto.code_.code_overengineering', '<files>'))
    rules = str(verdict.get('rules') or _rules_rel())

    found = verdict['found']
    files = [f'  {one}' for one in found[:CLAUDE_HOOK_GATE_CODE_REVIEW_SHOWN]]

    if len(found) > CLAUDE_HOOK_GATE_CODE_REVIEW_SHOWN:
        files.append(f'  … and {len(found) - CLAUDE_HOOK_GATE_CODE_REVIEW_SHOWN} more')

    lint = verdict.get('lint') or {}

    return '\n'.join((
        f'CHECKPOINT (code review): the edit touched {len(found)} code files — one file',
        'is seen together with the edit, three no longer read as a whole',
        f'({rules}). Do not cancel the edit — it succeeded,',
        'it must be looked at:',
        *files,
        '',
        'What to check for the touched functionality (the boundary is this edit and what',
        'reads it, not the whole repository):',
        '1. Whether the same functionality is smeared across files: one logic is answered by',
        '   one pattern, a second similar place is already a point of difference in it, not a second',
        f'   function (`code_structure.md` §3, §5). `{impact}` — who else',
        f'   does this; `{find_cmd} "<what you are doing>"` — whether this is not in the common layer.',
        '2. DDD / SOLID / GRASP: the name — a chain of objects from general to specific, the action',
        '   only at the end, a verb first is forbidden (`log_save`, not `save_log`); the name of a',
        '   FILE has no actions ever (`mysql_seed.py` → `mysql_seed_up()`); a public',
        '   function is named by the prefix of its file (`code.md` §2.2); a folder — an object, a subfolder at three',
        '   objects in the chain and more than two final neighbours, the file name in it holds the whole',
        '   chain (`http/log/http_log_json.py`, `code_folders.md` §1); a file stands in its domain',
        '   (`code_folders.md` §1, `code_structure.md` §2), project knowledge has not leaked into the common layer (`code_structure.md` §7).',
        *_cyrillic_lines(lint, commands),
        *_lint_lines(lint),
        *_layers_lines(lint),
        f'6. The dead left by this edit is removed: `{import_cmd}`',
        f'   — imports not read by it, `{dead_cmd}`',
        '   — names nobody calls.',
        '7. The documentation is up to date: the new functionality is described in detail, the removed',
        '   is no longer mentioned — a line per touched module in `docs/` or in',
        f'   the project\'s `.claude/docs/` (`{scope_cmd}` will show the holes).',
        f'8. No typos in the written prose: `{spell_cmd}` —',
        '   a word unfamiliar to the dictionary whose one-letter substitution is frequent in the repository.',
        '   ⚠ The corpus needs the whole root, per a single file the check goes blind; your own craft word —',
        '   into `.spell-allow`.',
        *_over_lines(lint),
        '',
        'We do not continue until the list is walked: name a verdict on each item — or',
        'say aloud why the item is not about this. The question is one per batch of edits;',
        f'release: {CLAUDE_HOOK_GATE_CODE_REVIEW_PASS}=1.',
    ))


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


def _repo_root(spot) -> Path:
    """The git repository root of the file — the heirs of abstractions are searched there; none — the file's directory."""
    here = Path(spot).resolve().parent

    for one in (here, *here.parents):
        if (one / '.git').exists():
            return one

    return here


def _over_lines(lint, commands: dict = None) -> list:
    """Item 9 of the remark: the wrapping that outlived its reason (`code_structure.md` §6) — the findings and the judge part.

    Search: overengineering item nine remark judge part
    """
    from clacoto.project.project import project_exec                          # the layer: at call time

    commands = commands if isinstance(commands, dict) else {}
    found = lint.get('over') or []
    head = ['9. Overengineering (`code_structure.md` §6) — look at the batch files WHOLE, not only your edit:',
            '   an abstraction with one implementation, an option nobody passes, a wrapper-',
            '   rename, a fallback for a removed mode, a flag that is never changed anywhere.',
            '   Left deliberately (a foreign format, a known second case) — put the reason in the docstring.']

    if not found:
        return [*head, '   The mechanics checked the `.py`/`.php` of the batch — no marks; JS and the rest — by the eyes.']

    lines = [*head, '   The checkpoint found itself:',
             *[f"   {one.get('file', '')}:{one.get('line', 0)} {one.get('kind', '')} "
               f"{one.get('name', '')} — {one.get('hint', '')}"
               for one in found[:CLAUDE_HOOK_GATE_CODE_REVIEW_FOUND]]]

    if len(found) > CLAUDE_HOOK_GATE_CODE_REVIEW_FOUND:
        lines.append(f'   … and {len(found) - CLAUDE_HOOK_GATE_CODE_REVIEW_FOUND} more'
                     f' — `{commands.get("overengineering") or project_exec("clacoto.code_.code_overengineering", "<files>")}`')

    return lines


def _cyrillic_lines(lint, commands: dict = None) -> list:
    """Item 3 of the remark: the Cyrillic findings in names or "checked, clean"."""
    from clacoto.project.project import project_exec                        # the layer: at call time

    commands = commands if isinstance(commands, dict) else {}
    found = lint.get('cyrillic') or []

    if not found:
        return ['3. Cyrillic in names and keys (`code_latin.md` §1): checked per the batch files — clean;',
                f'   in the rest of the repository and in non-`.py`: `{commands.get("typo") or project_exec("clacoto.tool_.tool_typo", "--cyrillic")}`.']

    lines = ['3. Cyrillic in names and keys (`code_latin.md` §1) — the checkpoint found itself:',
             *[f"   {one.get('file', '')}:{one.get('line', 0)} {one.get('word', '')}"
               f" — {one.get('hint', '')}" for one in found[:CLAUDE_HOOK_GATE_CODE_REVIEW_FOUND]]]

    if len(found) > CLAUDE_HOOK_GATE_CODE_REVIEW_FOUND:
        lines.append(f'   … and {len(found) - CLAUDE_HOOK_GATE_CODE_REVIEW_FOUND} more')

    return lines


def _lint_lines(lint) -> list:
    """Item 4 of the remark: the tool pattern in the batch files, the `code_lint` report.

    ⚠ Only `stop` findings are named: the pattern rules block new and changed code, and
    in a touched file the old, untouched lines carry `look` debt — listing it would
    drown the line the edit actually owes.

    Search: lint report item four tool pattern remark
    """
    from clacoto.code_.code_lint import code_lint_format                        # the layer: at call time

    found = [one for one in (lint.get('lint') or []) if one.get('level', 'stop') == 'stop']

    if not found:
        return ['4. Order and tool pattern in the file (`code_layout.md` §1, `docs/rule/pattern_tool.md` §5):',
                '   checked per the batch files — privates below publics, `__main__` last,',
                '   names, docstrings and Search lines of the touched code in order.']

    return ['4. Order and tool pattern in the file (`code_layout.md` §1, `docs/rule/pattern_tool.md` §5) —',
            '   the checkpoint found itself:',
            # Empty report lines are cut: here they would turn into a line of spaces.
            *[f'   {one.strip()}' for one in code_lint_format(found).splitlines() if one.strip()]]


def _layers_lines(lint) -> list:
    """Item 5 of the remark: the core/tools boundary in the batch files, the `code_deps` report.

    ⚠ Both levels are named, unlike item 4: here `look` is not noise but the debt of
    the touched file itself — a tool reaching into the core line by line — and the
    split says which of those lines this edit rewrote (`stop`).
    """
    found = lint.get('layers') or []

    if not found:
        return ['5. The layer boundary (docs/guide/clacoto.md): checked per the batch files —',
                '   no new reference from a tool into the core.']

    return ['5. The layer boundary (docs/guide/clacoto.md) — the checkpoint found itself:',
            *[f"   {one['file']}:{one['line']} {one['level']} → core `{one['to']}` — {one['what']}"
              for one in found[:CLAUDE_HOOK_GATE_CODE_REVIEW_FOUND]],
            *(f'   … and {len(found) - CLAUDE_HOOK_GATE_CODE_REVIEW_FOUND} more'
              if len(found) > CLAUDE_HOOK_GATE_CODE_REVIEW_FOUND else [])]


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
        'typo': project_exec('clacoto.tool_.tool_typo', '--cyrillic'),
        'overengineering': project_exec('clacoto.code_.code_overengineering', '<files>'),
    }


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    layer_root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, layer_root)    # the layer root, when no launcher laid it
    sys.path.insert(0, layer_root + '/src')    # the core package floor
    sys.path.insert(0, layer_root + '/hooks')    # the hook package floor
    sys.path.insert(0, layer_root + '/scripts')    # the plugin package floor
    import os                                                      # noqa: E402 — stdlib, and only for the shim
    os.environ.setdefault('CLACOTO_PATH_ROOT', layer_root)         # the base root around the installed tools
    import clacoto_tools.path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_tools.path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_gate_code_review, HOOK))