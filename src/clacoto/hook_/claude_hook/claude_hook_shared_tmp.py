"""
The gate before deleting from the shared temp roots: `rm -rf /tmp/...` that sweeps other sessions' live roots is refused, and the session's own scratch is shown.

Runs as a Claude Code hook, common to all projects, and by the same command — by hand:

    echo '{"tool_name":"Bash","tool_input":{"command":"rm -rf /tmp/*"}}' \\
      | python3 src/clacoto/hook_/claude_hook/gate/claude_hook_gate_shared_tmp.py

## ⚠⚠ Why: the shared temp roots are shared

The incident of 19.12 (~17:26): a card ran

    rm -rf /tmp/clacoto-tests-sandbox-* /var/tmp/clacoto-tests-sandbox-*

to "clean before the run" and deleted the live run roots of three cards whose tests were running
at the same minute — their suites died mid-flight with no idea why. `/tmp` and `/var/tmp` are one
and the same directory for every session on the machine: what one session calls "my temp files"
is another session's running test sandbox.

## Which deletes are refused

Three things must meet: a delete is happening, its target is a path, and that path lies in the
shared temp family.

The delete programs, as argv words and not as substrings — the command is read by
`clacoto.hook_.claude_hook.claude_hook_argv`, the same reading as the test-sandbox gate: `rm`, `rmdir`,
`unlink`; `find … -delete` and `find … -exec rm …`; python code carried by `-c` that calls
`shutil.rmtree`, `os.remove`, `os.unlink` or `os.rmdir`. A shell's `-c` text is read like the
command itself.

The shared temp family, under each shared root (`/tmp`, `/var/tmp`, and the machine's temp root):

    the root itself           — `rm -rf /tmp`
    a family name anywhere    — `clacoto-tests-sandbox-…`, `pytest-of-…`: the directories the
                                test runners build in the temp root; deleting one kills runs
                                that are not the deleter's
    a top-level glob          — `/tmp/*`, `/var/tmp/clacoto*`: a pattern one level under a
                                shared root reaches other sessions' directories by design

Not refused: a literal path under a shared root that is neither family nor the root
(`rm -rf /tmp/my-build`); anything under the session's own scratch, at any depth and under any
family name there; a file of the session's own scratchpad under `/tmp/claude-<uid>/…` — while
deleting the scratchpad root itself sweeps every session's scratchpads and is refused.

## Whose scratch is "own"

`TMPDIR`, `TEMP`, `TMP` of the hook environment, plus what the `temp_scratch` extension point of
the `claude_hook_ext_*` modules contributes for the `session_id` of the hook payload. A harness
that gives every card a private temp directory names it through that seam; the gate itself
stays universal and knows no harness paths. The scratch may itself live under a shared root —
a harness may name it `/tmp/c-72fb158a/` to keep sandboxed paths short — and the own check runs
first, so cleaning one's own scratch, down to its family-named run dirs, is that card's business,
while `/tmp/c-*` sweeps every sibling's and stays refused.

⚠ `$TMPDIR`, `${TMPDIR}`, `$HOME` and `~` are expanded in a target before matching, so
`rm -rf "$TMPDIR"/*` is a delete inside the scratch, not a sweep of `/tmp`.

## How it answers

| Outcome | Code | What the agent sees |
|-------|-----|-----------------|
| no shared-family delete | 0 | nothing |
| a delete inside the session's own scratch | 0 | nothing |
| a delete, released by the valve | 0 | the transcript shows the bypass |
| a delete of the shared temp family | 2 | a report in stderr — and **the command does not run** |

Code `2` is the Claude Code contract: the call is cancelled, and stderr goes to the agent as a
note. Not `1`: a one for a hook means "the hook itself broke", and the call goes through.

## ⚠⚠ The gate can be bypassed, and this is deliberate

`CLAUDE_GATE_SHARED_TMP_PASS` lifts the check, in either of its two forms: set in the environment
of the session, or carried by the command itself as a leading `CLAUDE_GATE_SHARED_TMP_PASS=1`.
A delete may be legitimate — the machine's own maintenance — but the bypass is **visible**: it is
written down here, it must be named explicitly, and it does not happen by itself.

## What the gate does not do

It does not see what arrives by stdin (`xargs rm` gets its targets from a pipe), does not read
script files (`bash cleanup.sh` is opaque — only the `-c` text is read), and cannot know where a
variable the session exported points (`$WORK_DIR` is expanded from the hook environment only).
The misses are known and cheap next to the incident; the valve covers the legitimate sweep.

Search: shared tmp delete gate, refuse rm -rf /tmp glob, delete other sessions test sandbox roots
Documentation: claude_hook_gate_shared_tmp
"""
import os
import re
import tempfile

HOOK = {'event': 'PreToolUse', 'matcher': 'Bash', 'kind': 'gate', 'budget_ms': 100,
        'valve': 'CLAUDE_GATE_SHARED_TMP_PASS'}

# The gate's own valve. ⚠ Long and its own: a short one will someday be set in the common
# environment, and the gate will go quiet forever, with no way to notice it.
CLAUDE_GATE_SHARED_TMP_PASS = 'CLAUDE_GATE_SHARED_TMP_PASS'

# The shared temp roots: one directory for every session on the machine. The machine's own temp
# root (the one `tempfile.gettempdir()` answers) joins them at call time.
CLAUDE_GATE_SHARED_TMP_ROOTS = ('/tmp', '/var/tmp')

# The family directories: names the test runners create under a temp root. Deleting one of them
# at a shared root kills runs that are not the deleter's — the incident of 19.12 named the first,
# `pytest-of-*` is pytest's own basetemp family (`-p no:cacheprovider` does not lift it).
CLAUDE_GATE_SHARED_TMP_FAMILIES = ('clacoto-tests-sandbox-', 'pytest-of-')

# Claude Code's own scratchpad root under /tmp: `claude-<uid>`. A file under it belongs to the
# sessions of that uid; the root itself sweeps all of them.
CLAUDE_GATE_SHARED_TMP_SCRATCHPAD_RE = re.compile(r'^claude-\d+$')

# The programs that delete, as argv words. `find` is its own case (`-delete`, `-exec`), and
# python code is a third; everything else that could delete (a `git clean`) needs a path
# argument the rule judges the same way, so it needs no word of its own.
_TMP_DELETE_PROGRAMS = frozenset({'rm', 'rmdir', 'unlink'})

# The deleting calls in python code carried by `-c`, and the path-looking string literals of code.
_TMP_PY_DELETE_RE = re.compile(r'\b(?:shutil\.rmtree|os\.(?:remove|unlink|rmdir))\s*\(')
_TMP_CODE_PATH_RE = re.compile(r'''(['"])([/~$][^'"\n]{1,}?)\1''')

# `$VAR` and `${VAR}` of a target, expanded from the environment the check was given.
_TMP_ENV_RE = re.compile(r'\$\{(\w+)\}|\$(\w+)')

_TMP_GLOB_CHARS = frozenset('*?[')

# `find` flags that take a value word after them, and the flags that delete.
_TMP_FIND_VALUE_FLAGS = frozenset({
    '-name', '-iname', '-path', '-ipath', '-lname', '-regex', '-iregex', '-inum', '-user',
    '-group', '-links', '-size', '-newer', '-anewer', '-cnewer', '-perm', '-maxdepth',
    '-mindepth', '-printf', '-fprintf', '-fid', '-samefile', '-newermt', '-newerct', '-newermt'})
_TMP_FIND_DELETE_FLAGS = frozenset({'-delete'})
_TMP_FIND_RUN_FLAGS = frozenset({'-exec', '-execdir', '-ok', '-okdir'})

# Words of an argv that stand for "the arguments" rather than for a path: `{}` of `-exec`, the
# `;` and `+` that end it.
_TMP_ARGV_NOISE = frozenset({'{}', ';', '+', '{ };'})


def claude_hook_gate_shared_tmp(event: dict) -> dict:
    """The gate's answer on the command about to run.

    Args:
        event: the hook input — `tool_input.command` is the command text, `session_id` names the
            session whose scratch the extension point may add to the own roots.

    Returns:
        dict: a `deny` answer on a shared-family delete; `{}` — silent pass.

    Search: shared tmp gate hook answer deny, refuse a shared temp delete
    """
    data = event or {}
    command = (data.get('tool_input') or {}).get('command', '')
    verdict = claude_hook_gate_shared_tmp_check(command, session_id=str(data.get('session_id') or ''))

    if verdict['block']:
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_stage
        from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer
        clacoto_hook_widgets_stage(__name__, verdict, claude_hook_gate_shared_tmp_widget(verdict).state)
        return claude_hook_gate_answer('PreToolUse', claude_hook_gate_shared_tmp_widget(verdict),
                                       claude_hook_gate_shared_tmp_format(verdict))

    return {}


def claude_hook_gate_shared_tmp_check(command, session_id='', own=None, env=None) -> dict:
    """Whether this command deletes the shared temp family.

    Args:
        command: the command text about to be run.
        session_id: the id the hook payload carries, for the `temp_scratch` extension seam.
        own: the session's own scratch roots; None — `claude_hook_gate_shared_tmp_scratch`.
        env: the environment to expand `$TMPDIR` and friends from; None — the hook's own.

    Returns:
        dict: `{block, why, paths, scratch}` — whether to refuse, the one-line reason, the
        offending targets, the own roots the session may clean.

    ⚠ The valve is read on the whole command only when the command actually deletes the family:
    `claude_hook_gate_off` reads the environment and the command position
    (`CLAUDE_GATE_SHARED_TMP_PASS=1 rm -rf /tmp/*`) — see the plumbing.

    Search: shared tmp check verdict block why, refuse a shared temp delete verdict
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate import claude_hook_gate_off    # the plumbing: at call time

    text = str(command or '')
    roots = (claude_hook_gate_shared_tmp_scratch(session_id, env=env) if own is None
             else [one for one in own if one])
    hits = claude_hook_gate_shared_tmp_deletes(text, own=roots, env=env)

    if not hits:
        return {'block': False, 'why': 'no delete of the shared temp family'}

    if claude_hook_gate_off(CLAUDE_GATE_SHARED_TMP_PASS, command=text):
        return {'block': False, 'why': f'released by {CLAUDE_GATE_SHARED_TMP_PASS}', 'paths': hits}

    return {'block': True, 'why': 'a delete of shared temp dirs of other sessions',
            'paths': hits, 'scratch': roots}


def claude_hook_gate_shared_tmp_deletes(command, own=(), env=None) -> list:
    """The targets the command deletes that lie in the shared temp family — argv words, not substrings.

    Args:
        command: the command text.
        own: the session's own scratch roots — a target under any of them is not reported.
        env: the environment for `$TMPDIR` expansion; None — the hook's own.

    Returns:
        list: the offending targets, in the order the command names them, duplicates dropped.

    Search: shared tmp deletes targets of a command, rm rmdir find -delete detection
    """
    from clacoto.hook_.claude_hook.claude_hook_argv import claude_hook_argv_split    # shared argv reading: at call time

    environ = os.environ if env is None else env
    found = []

    for segment in claude_hook_argv_split(command):
        for one in _tmp_segment_found(segment, [one for one in own if one], environ):
            if one not in found:
                found.append(one)

    return found


def claude_hook_gate_shared_tmp_dangerous(target, own=(), env=None) -> bool:
    """Whether this single path is a shared-temp-family target (not under an own root).

    Search: is this path a shared temp family delete target
    """
    environ = os.environ if env is None else env

    return _tmp_kind(target, [one for one in own if one], environ) == 'shared'


def claude_hook_gate_shared_tmp_scratch(session_id='', env=None) -> list:
    """The session's own scratch roots: the temp trio of the environment plus the extension seam.

    Args:
        session_id: the id the hook payload carries; the seam is asked with it.
        env: the environment to read `TMPDIR`, `TEMP`, `TMP` from; None — the hook's own.

    Returns:
        list: expanded scratch roots, the environment ones first; empty — nothing is known.

    ⚠ The seam is the `temp_scratch` function of the `claude_hook_ext_*` modules: the gate stays
    universal and knows no harness's scratch layout — the harness that has one names it there.
    No module, a module that fell — the environment roots alone, the check keeps working.

    Search: session own scratch roots tempdir env, temp_scratch extension point scratch
    """
    environ = os.environ if env is None else env
    own = [os.path.normpath(os.path.expanduser(environ[key]))
           for key in ('TMPDIR', 'TEMP', 'TMP') if environ.get(key)]

    try:
        from clacoto.claude_ import claude_plugin_ext
    except ImportError:
        return own                        # no harness plugin package — the environment roots only

    for batch in claude_plugin_ext.claude_plugin_ext_call(
            claude_plugin_ext.CLAUDE_PLUGIN_EXT_HOOK, 'temp_scratch', session_id):
        roots = batch if isinstance(batch, (list, tuple)) else [batch]

        own += [os.path.normpath(os.path.expanduser(one))
                for one in roots if isinstance(one, str) and one]

    return own


def claude_hook_gate_shared_tmp_widget(verdict) -> 'Widget':
    """The scratch note as the three-line message: `SHARED TMP [STOPPED] "<first path>"`.

    Search: shared tmp widget, three-line message, scratch note look

    The person sees the three lines; the full note for the agent is the
    `_agent_widget` below. The widget modules are imported here, not at the
    top, so a silent gate imports no more than before.
    """
    from clacoto.hook_.claude_hook.gate.claude_hook_gate_answer import claude_hook_gate_answer_failure_widget
    from clacoto.widget_.widget import Widget
    from clacoto.widget_.widget_message import widget_message

    verdict = verdict or {}
    if verdict.get('func'):
        return claude_hook_gate_answer_failure_widget(verdict)
    if not verdict.get('block'):
        return Widget(state='silent', parts=())
    paths = verdict.get('paths') or []
    subject = str(paths[0]) if paths else 'shared temp'
    scratch = [one for one in verdict.get('scratch') or [] if one]
    return widget_message('SHARED TMP', 'STOPPED', 'bad', subject,
                          'other sessions may be using this folder',
                          'delete only your own folder',
                          state='scratch' if scratch else 'default')


def claude_hook_gate_shared_tmp_format(verdict) -> str:
    """The note for the agent: what was refused, why, and where temp files belong, drawn plain.

    Search: shared tmp format deny reason, the scratch note for the agent
    """
    from clacoto.widget_.widget_plain import widget_plain    # the draw: at call time

    return widget_plain(_claude_hook_gate_shared_tmp_agent_widget(verdict))


def _claude_hook_gate_shared_tmp_agent_widget(verdict) -> 'Widget':
    """The scratch note as the agent's text: the one-line warning as a Text part.

    The wording is the one the note always carried, drawn plain by `*_format`.
    """
    from clacoto.widget_.widget import Text, Widget

    verdict = verdict or {}
    if verdict.get('func'):
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_failure_format
        return Widget(state='failure', parts=[Text(text=clacoto_hook_widgets_failure_format(verdict))])
    if not verdict.get('block'):
        return Widget(state='silent', parts=())
    paths = ' '.join(str(one) for one in verdict['paths'][:3])
    scratch = [one for one in verdict.get('scratch') or [] if one]
    where = (f'clean only inside your own scratch — {scratch[0]}' if scratch else
             'give the run its own scratch first (`TMPDIR=$(mktemp -d)`), write temp files '
             'there, and clean only there')
    text = (f'{verdict["why"]}: {paths}. The shared temp roots are one directory for every '
            'session on the machine, and their top level holds the live run roots of test '
            'sandboxes (`clacoto-tests-sandbox-*`, `pytest-of-*`); sweeping them deletes runs '
            'that are not yours — the incident of 19.12: '
            '`rm -rf /tmp/clacoto-tests-sandbox-*` killed three concurrent cards. Instead, '
            f'{where}. To run the command once anyway, prefix it with '
            f'{CLAUDE_GATE_SHARED_TMP_PASS}=1.')
    return Widget(state='scratch' if scratch else 'default', parts=[Text(text=text)])


def _tmp_segment_found(segment, own, env) -> list:
    """One command segment: the shared-family paths it deletes, as its own argv words are read."""
    from clacoto.hook_.claude_hook.claude_hook_argv import (  # shared argv reading: at call time
        claude_hook_argv_c_texts, claude_hook_argv_is_interpreter, claude_hook_argv_is_shell,
        claude_hook_argv_program, claude_hook_argv_words)

    words = claude_hook_argv_words(segment)
    program = claude_hook_argv_program(words)

    if not program:
        return []
    base = program.rsplit('/', 1)[-1]

    if base in _TMP_DELETE_PROGRAMS:
        return [one for one in _tmp_path_args(words, words.index(program))
                if _tmp_kind(one, own, env) == 'shared']

    if claude_hook_argv_is_shell(base):
        return [hit for text in claude_hook_argv_c_texts(words)
                for hit in claude_hook_gate_shared_tmp_deletes(text, own=own, env=env)]

    if claude_hook_argv_is_interpreter(base):
        return [hit for text in claude_hook_argv_c_texts(words)
                for hit in _tmp_code_found(text, own, env)]

    if base == 'find':
        return _tmp_find_found(words, own, env)

    return []


def _tmp_path_args(words, program_at) -> list:
    """The path arguments of a delete command: what stands after the program word, options aside."""
    args = []
    after = words[program_at + 1:]

    if '--' in after:
        # A bare `--` ends the options: everything behind it is a path, whatever it looks like.
        args += after[after.index('--') + 1:]
        after = after[:after.index('--')]

    return args + [one for one in after
                   if not one.startswith('-') and one not in _TMP_ARGV_NOISE]


def _tmp_find_found(words, own, env) -> list:
    """`find` deleting: `-delete` over roots, family name patterns at a shared root, `-exec rm`."""
    roots = []
    patterns = []
    deletes = False
    found = []
    i = 1

    while i < len(words):
        word = words[i]

        if word in _TMP_FIND_VALUE_FLAGS:
            if word in ('-name', '-iname', '-path', '-ipath') and i + 1 < len(words):
                patterns.append(words[i + 1])
            i += 2
            continue

        if word in _TMP_FIND_RUN_FLAGS:
            rest = words[i + 1:]
            stop = rest.index(';') if ';' in rest else len(rest)

            found += [one for one in _tmp_path_args(['x'] + rest[:stop], 0)
                      if _tmp_kind(one, own, env) == 'shared']
            i += stop + 2
            continue

        if word in _TMP_FIND_DELETE_FLAGS:
            deletes = True
        elif not word.startswith('-'):
            roots.append(word)
        i += 1

    if not deletes:
        return found

    hits = [one for one in roots if _tmp_kind(one, own, env) == 'shared']

    if not hits and any(not _tmp_kind(one, own, env) and _tmp_under_shared(one, env)
                        for one in roots):
        # A family pattern sweeping under a shared root: `find /tmp -name 'clacoto-tests-sandbox-*' -delete`.
        # A root inside the session's own scratch stays out of it: family names are free there.
        hits += [f'{one.rstrip("/")}/{pattern}' for one in roots
                 if not _tmp_kind(one, own, env) and _tmp_under_shared(one, env)
                 for pattern in patterns if _tmp_family_hit(pattern)]

    return found + hits


def _tmp_code_found(code, own, env) -> list:
    """Python code of a `-c`: the shared-family targets of its `shutil.rmtree`/`os.remove` calls."""
    if not _TMP_PY_DELETE_RE.search(code):
        return []

    found = []

    for _quote, literal in _TMP_CODE_PATH_RE.findall(code):
        if _tmp_kind(literal, own, env) == 'shared' and literal not in found:
            found.append(literal)

    for literal in re.findall(r'''['"]([^'"\n/]{2,})['"]''', code):
        # A family name without a slash — `shutil.rmtree(Path(tempfile.gettempdir()) / name)`:
        # where it lands is the machine's temp root of the environment the check was given.
        if _tmp_family_hit(literal) and _tmp_kind(
                os.path.join(_tmp_machine_temp(env), literal), own, env) == 'shared':
            if literal not in found:
                found.append(literal)

    return found


def _tmp_kind(target, own, env) -> str:
    """Where a delete target lies: `'own'` scratch, `'shared'` family, or `''` — not our business."""
    path = _tmp_expand(target, env)

    if not path.startswith('/'):
        return ''

    for root in (_tmp_expand(one, env).rstrip('/') for one in own):
        if root and (path == root or path.startswith(root + '/')):
            return 'own'                  # a scratch root of `/` would make everything own — it is skipped

    for shared in _tmp_shared_roots(env):
        if path == shared:
            return 'shared'
        if not path.startswith(shared + '/'):
            continue
        parts = path[len(shared) + 1:].split('/')

        if any(_tmp_family_hit(one) for one in parts):
            return 'shared'
        if _TMP_GLOB_CHARS & set(parts[0]):
            return 'shared'                # a glob one level under a shared root sweeps by design
        if CLAUDE_GATE_SHARED_TMP_SCRATCHPAD_RE.match(parts[0]):
            return 'own' if len(parts) > 1 else 'shared'

    return ''


def _tmp_under_shared(target, env) -> bool:
    """Whether the target lies under a shared temp root, itself a root included."""
    path = _tmp_expand(target, env)

    return path.startswith('/') and any(
        path == shared or path.startswith(shared + '/') for shared in _tmp_shared_roots(env))


def _tmp_shared_roots(env) -> list:
    """The shared temp roots: `/tmp`, `/var/tmp`, and the machine's temp root of this environment."""
    roots = [os.path.normpath(one) for one in CLAUDE_GATE_SHARED_TMP_ROOTS]
    machine = _tmp_machine_temp(env)

    if len(machine) > 1 and machine not in roots:
        roots.append(machine)             # a temp root of `/` would declare the whole disk shared

    return roots


def _tmp_machine_temp(env) -> str:
    """The machine's temp root as `tempfile.gettempdir()` would answer it for this environment."""
    for key in ('TMPDIR', 'TEMP', 'TMP'):
        if env.get(key):
            return _tmp_expand(env[key], env).rstrip('/')

    return os.path.normpath(tempfile.gettempdir())


def _tmp_family_hit(name) -> str:
    """Whether a path component or a `find -name` pattern names the test-root family.

    ⚠ The stems drop the trailing dash: the family dirs grow a suffix the speller does not know
    (`clacoto-tests-sandbox-9a1b`, `pytest-of-alice`), and a glob hangs on the end of it.
    """
    text = str(name or '')

    for stem in (one.rstrip('-') for one in CLAUDE_GATE_SHARED_TMP_FAMILIES):
        if text.startswith(stem) or ('*' in text and stem in text):
            return stem

    return ''


def _tmp_expand(target, env) -> str:
    """A target with `$VAR` and `~` resolved — lexically, the way the shell would spell it."""
    text = _TMP_ENV_RE.sub(lambda m: env.get(m.group(1) or m.group(2), m.group(0)), str(target or ''))
    text = os.path.expanduser(text)

    return os.path.normpath(text) if text else ''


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

    sys.exit(claude_hook_cli(claude_hook_gate_shared_tmp, HOOK))
