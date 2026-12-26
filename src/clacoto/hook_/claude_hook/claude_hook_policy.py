"""
When to let the checkpoint stay quiet: the memory of nits and the release valve — one place for all checkpoints.

A checkpoint stands on every turn of the agent, and the question "what to check" is its own.
The question common to all checkpoints is another one: **whether to nit at all right now**. The answer
to it comes from three things, and all three are the same for any checkpoint:

    released by the valve → stay quiet, a deploy can be urgent
    budget exhausted      → stay quiet, the same thing is not said twice
    episode closed        → forget, so tomorrow it can say it again

The subject of this module is the **interruption policy**, not the check: what exactly is looked at,
`tool_instead`, `deploy_precheck`, and the layout rules know, each in its own place. Parsing the hook
input and the return codes is a floor below, in `src/clacoto/hook_/claude_hook/claude_hook.py`.

## ⚠⚠ The memory shape is one for all checkpoints

`claude_hook_tool_exists_check` once remembered `{path: epoch}` — a bare number. Because of the
number the nit counter did not fit at all, and the rotting cleanup read one shape while the write
used another. The record is taken here: a counter without a timestamp never fades, and an episode
once released would stay forgiven forever — even after new edits the next day.

The clock as a parameter (`now`) — from there too: without it you cannot check "the nit came back the
next day" except by waiting a whole day.

## The valve has two forms

    the environment of the hook process carries the variable   — the human set it for the session
    the command itself leads a segment with `NAME=value`       — the agent asks for one pass

⚠⚠ The second form exists because the first is unreachable from a command prefix: the hook
process inherits the environment of the Claude Code process, not of the command about to run,
so an agent's `CLAUDE_HOOK_DEPLOY_PASS=1 git push` never reaches `os.environ`. A gate standing
on `Bash` therefore hands the command text (or the one segment it woke on) to
`claude_hook_policy_off(name, command=…)`, and the assignment is read from the text. A gate on
`Write`/`Edit` has no command — for it only the environment form exists.

## How it is used

    if claude_hook_policy_off(CLAUDE_HOOK_TOOL_EXISTS_CHECK_PASS):
        return ''

    if claude_hook_policy_off(CLAUDE_HOOK_DEPLOY_PASS, command=segment):
        return ''

    if claude_hook_policy_asked(path, CLAUDE_HOOK_TOOL_EXISTS_CHECK_SEEN) >= 1:
        return ''

    said = <the checkpoint's own check>

    if not said:
        claude_hook_policy_forget(path, CLAUDE_HOOK_TOOL_EXISTS_CHECK_SEEN)      # nothing left to nit about

        return ''

    claude_hook_policy_remember(path, CLAUDE_HOOK_TOOL_EXISTS_CHECK_SEEN)

    return said

The key is what the checkpoint counts as one episode: for one it is a file path, for another a
session id. The nit budget it also chooses itself: once per file, twice per episode.

## Remembering is not only a counter

Under the counter lies a common pair, and the checkpoint may call it directly:

    claude_hook_policy_note(root, memory, {'web': True})      # remember for a day
    claude_hook_policy_noted(root, memory).get('web')         # recall

So the design checkpoint remembers the verdict "is this a web project": walking the tree on every
end of turn costs more than the check itself, and the project composition does not change within a day.
Rotting, cleanup, and the swallowed write error are common to both — that is the point.

⚠ The timestamp is set by the memory, not by the checkpoint: the field `at` is taken, the rest of the fields are its.
Search: gate memory plumbing valve day, where the gate remembers
Documentation: claude_hook_policy
"""
import json
import os
import re
import time
from functools import lru_cache
from pathlib import Path

# How long the memory of a nit lives. ⚠ A day: within a session the checkpoint must not interfere twice,
# but after a day it is worth saying again — the material has changed since then.
CLAUDE_HOOK_POLICY_SEEN_FOR = 24 * 60 * 60


def claude_hook_policy_valve_names(name) -> tuple[str, ...]:
    """Both spellings of a switch, the new `CLAUDE_HOOK_<X>` first.

    The switch was `CLAUDE_GATE_<X>_PASS` in step 1 and is `CLAUDE_HOOK_<X>_PASS` now; an
    add-on may still declare either, and a person may still set either. Whichever spelling
    is passed in, both come back, so a reader checks both and never has to know which one
    the writer picked. A name with neither prefix has only itself.

        Search: valve spellings, hook and gate valve names, old and new switch name
    """
    text = str(name or '')
    if not text:
        return ()
    if text.startswith('CLAUDE_HOOK_'):
        return (text, 'CLAUDE_GATE_' + text[len('CLAUDE_HOOK_'):])
    if text.startswith('CLAUDE_GATE_'):
        return ('CLAUDE_HOOK_' + text[len('CLAUDE_GATE_'):], text)
    return (text,)


def claude_hook_policy_off(name, command=None) -> bool:
    """Whether the checkpoint is released by its valve — in either of the valve's two forms.

    Args:
        name: the variable name, e.g. `CLAUDE_HOOK_TOOL_EXISTS_CHECK_PASS`; the old
            `CLAUDE_GATE_<X>_PASS` spelling answers the same, in either form.
        command: the Bash command text about to run, or the one segment the gate woke on;
            empty — only the environment form is read (a `Write`/`Edit` gate has no command).

    ⚠ The variable name each checkpoint names **its own and long**: a short one will someday
    turn out to be set in the common environment, and the checkpoint will go quiet forever, and there is
    no way to notice it — a quiet checkpoint looks like a missing one.

    ⚠⚠ The command form is not a convenience but the only reachable one for an agent: the hook
    process inherits the Claude Code process environment, so a `NAME=1 cmd` prefix never arrives
    through `os.environ` — it is read from the command text (`claude_hook_policy_command_valve`).
        Search: gate valve pass env, the gate muted by its variable, command prefix valve
    """
    return any(os.environ.get(one) for one in claude_hook_policy_valve_names(name)) \
        or claude_hook_policy_command_valve(name, command)


def claude_hook_policy_command_valve(name, command) -> bool:
    """Whether the command text itself carries the valve: a leading `NAME=value` on a segment.

    Args:
        name: the variable name — matched exactly, environment names are case-sensitive;
            the old `CLAUDE_GATE_<X>` spelling of a `CLAUDE_HOOK_<X>` switch answers too.
        command: the command text, or one segment of it; the assignment must lead a segment.

    The assignment counts only in the command position: at the head of a segment, before the
    command word, possibly after other leading assignments (`FOO=1 NAME=1 git push`). An
    assignment in an argument position (`echo NAME=1`, `git push NAME=1`) is data, not a valve.
    Quotes around the value are stripped, as the shell would.

    ⚠ Any non-empty value releases, exactly as the environment form does (`NAME=0` included):
    the two forms must not disagree on what "set" means. An empty value (`NAME=`) does not.
        Search: command valve leading assignment, valve read from the command text
    """
    text = str(command or '')
    if not text:
        return False

    return any(_claude_hook_policy_command_valve_one(one, text)
               for one in claude_hook_policy_valve_names(name))


def _claude_hook_policy_command_valve_one(name, text) -> bool:
    """One spelling of the valve in the command text: a leading `NAME=value` on a segment."""
    assign = r'[A-Za-z_][A-Za-z0-9_]*=(?:[^\s&;|\'"]|\'[^\']*\'|"[^"]*")*'
    head = r'(?:^|\n|;|&&|\|\||\|)\s*(?:' + assign + r'\s+)*'
    got = re.search(head + re.escape(str(name)) + r'=(\S+)', text)

    return bool(got and got.group(1).strip('\'"'))


# Its own directory for the memory: a place where the checkpoint may write when the usual one is closed.
# The name is long and explicit — like the valves, see `claude_hook_policy_off`.
CLAUDE_HOOK_POLICY_SPOT_DIR = 'CLAUDE_HOOK_SPOT_DIR'


def claude_hook_policy_spot(spot):
    """Where the checkpoint's memory actually lies — the first writable place of three.

    Args:
        spot: where the checkpoint's author put it, usually `~/.cache/claude_hook_gate_*_seen.json`.

    Order: the directory from `CLAUDE_HOOK_POLICY_SPOT_DIR` (the old `CLAUDE_GATE_SPOT_DIR`
    spelling answers too), if named; the author's place; the checkpoints directory inside
    the git repository. They differ silently — ⚠ under the harness sandbox a write to
    the home directory fails with `Errno 30`, `_dump` swallows it, the ask counter does not grow, and
    the checkpoint asks on every call. The file itself is checked by a trial open: `os.access` trusts a
    directory, but a file in a closed sandbox — it does not.
        Search: where the gate memory lives, gate file writable fallback
    """
    spot = Path(spot)
    named = next((os.environ.get(one) for one in claude_hook_policy_valve_names(CLAUDE_HOOK_POLICY_SPOT_DIR)
                  if os.environ.get(one)), '')
    gitdir = _git_gate_dir()

    for place in ((Path(named) / spot.name) if named else None, spot,
                  (gitdir / spot.name) if gitdir else None):
        if place is not None and _writable(place):
            return place

    return spot


def claude_hook_policy_noted(key, seen_path, now=None) -> dict:
    """What the checkpoint has remembered about this key for the past day.

    Args:
        key: what the checkpoint counts as one episode — a file path, a session id, a project root.
        seen_path: the memory file; every checkpoint has its own.
        now: a timestamp instead of the current one — for tests.

    Returns:
        dict: what was remembered; an empty dict — not remembered or the record has rotted. The field
            `at` is set by the memory itself, the rest of the fields are the checkpoint's business.
        Search: gate episode read, noted today per key
    """
    return dict(_load(seen_path, now=now).get(str(key)) or {})


def claude_hook_policy_note(key, seen_path, value, now=None) -> None:
    """Remember about this key for a day.

    Args:
        key: the episode — the same as in `claude_hook_policy_noted`.
        seen_path: the memory file; every checkpoint has its own.
        value: what to remember — the checkpoint's dict of fields (the nit counter, the walking verdict).
        now: a timestamp instead of the current one — for tests.

    ⚠⚠ The write error is swallowed: not being able to remember means nitting one extra
    time, and falling over here means cancelling someone else's work without explanation. The first is
    an inconvenience, the second is a breakage.

    ⚠ The timestamp (`at`) is set by the memory, not by the caller: if it forgets to do that —
    and the record will never rot, that is, the episode will stay forgiven forever.
        Search: gate memory write, keep the episode fields
    """
    record = dict(value or {})
    record['at'] = float(time.time() if now is None else now)
    seen = _load(seen_path, now=now)
    seen[str(key)] = record

    _dump(seen_path, seen)


def claude_hook_policy_asked(key, seen_path, now=None) -> int:
    """How many times the checkpoint has already nitted about this episode within the day.

    Args:
        key: the episode — the same as in `claude_hook_policy_noted`.
        seen_path: the memory file; every checkpoint has its own.
        now: a timestamp instead of the current one — for tests.

    Returns:
        int: zero if it did not nit or the nit has rotted.
        Search: asked counter today, how often the gate asked
    """
    return int(claude_hook_policy_noted(key, seen_path, now=now).get('asks') or 0)


def claude_hook_policy_remember(key, seen_path, now=None) -> None:
    """Remember that the checkpoint nitted about this episode: the counter up by one.

    Args:
        key: the episode — the same as in `claude_hook_policy_noted`.
        seen_path: the memory file; every checkpoint has its own.
        now: a timestamp instead of the current one — for tests.

    ⚠ The other fields of the record are kept: the nit counter and the walking verdict live under
    one key, and raising the first must not erase the second.
        Search: remember the asked counter, increment the day
    """
    record = claude_hook_policy_noted(key, seen_path, now=now)
    record['asks'] = int(record.get('asks') or 0) + 1

    claude_hook_policy_note(key, seen_path, record, now=now)


def claude_hook_policy_forget(key, seen_path) -> None:
    """Forget the episode: there is nothing left to nit about, the counter is reset.

    Args:
        key: the episode — the same as in `claude_hook_policy_asked`.
        seen_path: the memory file; every checkpoint has its own.

    ⚠ Called when **the check found nothing**, not when the checkpoint stayed quiet by
    budget: otherwise an exhausted budget would reset itself and the checkpoint would nit
    without end.
        Search: forget the gate episode, drop the memory entry
    """
    seen = _load(seen_path)

    if seen.pop(str(key), None) is not None:
        _dump(seen_path, seen)


# Old names for released add-ons, until the next release: the alias finder answers the
# old `gate.claude_hook_gate` address with this module, and the old function names
# live here as rebinds of the current ones.
claude_hook_gate_valve_names = claude_hook_policy_valve_names
claude_hook_gate_off = claude_hook_policy_off
claude_hook_gate_command_valve = claude_hook_policy_command_valve
claude_hook_gate_spot = claude_hook_policy_spot
claude_hook_gate_noted = claude_hook_policy_noted
claude_hook_gate_note = claude_hook_policy_note
claude_hook_gate_asked = claude_hook_policy_asked
claude_hook_gate_remember = claude_hook_policy_remember
claude_hook_gate_forget = claude_hook_policy_forget


def claude_hook_policy_once(where, seen_path, *, valve, suffixes, extra_blind, find,
                            asks=1, now=None) -> tuple[str, list]:
    """The whole "says it once" pass of a write hook: valve, suffix, blind, find, memory.

    Search: write hook once pass, valve blind suffix first time, shared write checkpoint

    The shared part of `claude_hook_tool_exists_check` and `claude_hook_tool_shadow`: the
    hook keeps only what is its own — the suffixes it looks at, its extra blind entries,
    the `find` that looks for the problem, and the words for the verdict. The state
    comes back as one of `released`, `not_code`, `blind`, `none`, `again`, `first`, with
    the findings (empty unless the state is `again` or `first`). The memory is written
    right here: `remember` on `first`, `forget` on `none`, so the next write decides
    afresh. Blindness is the hook's `extra_blind` plus the hooks' own home and the
    common layer's directories, by path segment.

    Args:
        where: the path of the write about to happen.
        seen_path: the hook's own memory file.
        valve: the hook's `*_PASS` environment name.
        suffixes: the file suffixes the hook looks at.
        extra_blind: the hook's blind substrings (and its own home entries).
        find: zero-argument callable returning the findings for `where`.
        asks: how many times the finding may be shown per episode.
        now: the epoch "now"; only for tests.
    """
    seen = claude_hook_policy_spot(seen_path)
    if claude_hook_policy_off(valve):
        return 'released', []
    if not str(where or '').endswith(suffixes):
        return 'not_code', []
    if _claude_hook_policy_blind(where, extra_blind) or \
            set(str(where).split('/')) & set(_claude_hook_policy_blind_dirs()):
        return 'blind', []
    findings = find() or []
    if not findings:
        claude_hook_policy_forget(where, seen)
        return 'none', []
    if claude_hook_policy_asked(where, seen, now=now) >= asks:
        return 'again', findings
    claude_hook_policy_remember(where, seen, now=now)
    return 'first', findings


def _claude_hook_policy_blind(where: str, extra_blind) -> bool:
    """Whether `where` is blind: the hook's `extra_blind` or the hooks' own home.

    Search: hook blind path, hooks own home blind, write checkpoint blind
    """
    from clacoto_tools.config_.config_root import config_root_layer_checkout             # the layer: at call time

    blind = list(extra_blind or ())
    root = config_root_layer_checkout()
    if root:
        blind.append(f'{root / "src" / "clacoto" / "hook_" / "claude_hook"}/')
    return any(one in str(where or '') for one in blind)


@lru_cache(maxsize=1)
def _claude_hook_policy_blind_dirs() -> tuple:
    """The common layer's directories of the layout, blind by path segment."""
    from clacoto.project.project import CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR

    return CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR


def _read_seen(spot):
    """The memory from the file; `None` — the file is absent or could not be read: the memory counts as empty."""
    try:
        return json.loads(Path(spot).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def _seen_legacy(spot):
    """One release: the old memory name `claude_gate_*_seen.json` for the new `claude_hook_gate_*`."""
    path = Path(spot)
    if not path.name.startswith('claude_hook_gate_'):
        return None
    return path.with_name(path.name.replace('claude_hook_gate_', 'claude_gate_', 1))


def _load(seen_path, now=None) -> dict:
    """The memory of nits: `{episode: {'asks': N, 'at': epoch}}`, the rotted ones thrown out.

    ⚠ No file, a broken file, a foreign shape — an empty memory, not an exception: the checkpoint
    stands on every turn, and if it falls on its own memory — the work stands entirely.

    One release for the rename: under the new name `claude_hook_gate_*` there is no memory —
    the old `claude_gate_*` is read, so the day-long memory of the rename does not lose; the write
    already goes under the new name.
    """
    moment = float(time.time() if now is None else now)

    got = _read_seen(seen_path)
    if got is None:
        legacy = _seen_legacy(seen_path)
        if legacy is not None:
            got = _read_seen(legacy)

    if got is None or not isinstance(got, dict):
        return {}

    fresh = {}

    for key, value in got.items():
        if not isinstance(value, dict):
            continue

        try:
            if (moment - float(value.get('at') or 0)) < CLAUDE_HOOK_POLICY_SEEN_FOR:
                fresh[key] = value
        except (TypeError, ValueError):
            continue

    return fresh


def _dump(seen_path, seen) -> None:
    """Write the memory. ⚠ The error is swallowed — see the ⚠⚠ in `claude_hook_policy_remember`.

    The place for it is chosen by `claude_hook_policy_spot`, not by the checkpoint's author: the swallowed
    error here is safe because the place written to is checked in advance.
    """
    spot = Path(seen_path)

    try:
        spot.parent.mkdir(parents=True, exist_ok=True)
        spot.write_text(json.dumps(seen), encoding='utf-8')
    except OSError:
        pass


def _writable(spot) -> bool:
    """Whether this file can be written to — by a trial open, without touching the content.

    ⚠ `os.access` and a trial new file in the directory do not solve where the file system itself
    is closed: the sandbox creates a new file more readily than it lets an existing one be rewritten.
    An append-mode open does not change the file, and an empty memory is read as empty anyway.
    """
    try:
        Path(spot).parent.mkdir(parents=True, exist_ok=True)
        with open(spot, 'a'):
            pass
        return True
    except OSError:
        return False


def _git_gate_dir():
    """The checkpoints directory inside the git repository of the current directory; not a repository — None.

    `.git` survives both a reboot and the sandbox's private `/tmp` (every hook call has its own),
    and it does not land in `git status`. A worktree points to the real directory by the line
    `gitdir:` — that is what is read.
    """
    here = Path(os.getcwd())
    head = here / '.git'

    if head.is_dir():
        return head / 'claude_gate'
    try:
        raw = head.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    if not raw.startswith('gitdir:'):
        return None

    return (here / raw.split(':', 1)[1].strip()).resolve() / 'claude_gate'
