"""Move a Claude Code session to another project — in two clicks, with its history.

The first click on "⚑" **arms** the move (the glyph turns red), a second one within
`CLAUDE_SESSION_PIN_WINDOW` seconds performs it; with no second click the arming goes out on its own
(the same order as closing, `claude_session_close`). The destination folder is supplied by the status line
of the window that holds the glyph: the window looks at project X — so the move goes into X.

The move is three steps, and each must succeed, otherwise the session stayed as it was:

* the session process ends as it does for the ✖ button (`claude_session_close_stop`) and we wait until the
  pid really disappears — a living process would append the transcript to the old folder after the move;
* the transcript `<sessionId>.jsonl` and the neighbouring folder `<sessionId>/` (the subagent journals) move
  from `~/.claude/projects/<slug(old)>/` to `<slug(new)>/` — nothing is overwritten: the target exists — a refusal;
* the session is raised in the new folder with `--resume <sessionId>` by the same order as raising after a
  reboot (`claude_session_restore`): a tmux session plus an IDE tab where the new project is open.

⚠ Failing to raise it gives the reason, but the files are already in place: a human raises it by hand,
`claude --resume <sessionId>` in the new project. Half transcripts do not happen: the move is the last
irreversible action, everything before it is reversible.
"""
import json
import os
import re
import shlex
import shutil
import time

from clacoto.claude_.session.claude_session_close import claude_session_close_stop
from clacoto.claude_.session.claude_session_goal import claude_session_goal_get
from clacoto.claude_.session.claude_session_live import claude_session_live_find
from clacoto.claude_.session.claude_session_transcript import CLAUDE_SESSION_TRANSCRIPT_ROOT, \
    claude_session_transcript_path
from clacoto.jetbrains_.jetbrains_tab import jetbrains_tab_attach
from clacoto.tmux_.tmux_ import tmux_session_new

# How many seconds the arming waits for the second click.
CLAUDE_SESSION_PIN_WINDOW = 10

# The armed moves: {sessionId: when they were armed}.
CLAUDE_SESSION_PIN_ARMED = '~/.cache/claude-session-pin.json'

# How long to wait until the session process really dies after stopping: a living pid would append the
# transcript to the old folder after the file had already moved.
CLAUDE_SESSION_PIN_WAIT = 10.0


def claude_session_pin_click(session_id: str, cwd: str) -> str:
    """A click on "⚑": the first arms, the second within the window moves the session into the project `cwd`.

    Args:
        cwd: the project folder of the window that holds the glyph — the status line supplies it.

    Returns:
        "armed" is raised, waiting for the second click; "pinned" means it moved; otherwise the reason for the refusal.
    """
    row = claude_session_live_find(session_id)
    if not row:
        return f'there is no session {session_id} among the living'
    if not cwd or not os.path.isdir(cwd):
        return f'the destination folder "{cwd}" is not on disk — there is nowhere to move'
    if os.path.realpath(row['cwd']) == os.path.realpath(cwd):
        return 'the session is already in this project'
    if row.get('status') == 'busy':
        return 'the session is working now — move it after the turn ends'
    if _target_taken(session_id, cwd):
        return 'the destination project already holds the files of this session — the move was cancelled'
    armed = claude_session_pin_armed()
    if row['sessionId'] not in armed:
        armed[row['sessionId']] = time.time()
        _armed_save(armed)
        return 'armed'
    armed.pop(row['sessionId'], None)
    _armed_save(armed)
    return _session_move(row, cwd)


def claude_session_pin_armed() -> dict:
    """The armed moves that have not gone out yet: `{sessionId: when they were armed}`."""
    try:
        with open(os.path.expanduser(CLAUDE_SESSION_PIN_ARMED), encoding='utf-8') as handle:
            armed = json.load(handle)
    except (OSError, ValueError):
        return {}
    now = time.time()
    return {sid: at for sid, at in armed.items() if now - float(at) < CLAUDE_SESSION_PIN_WINDOW}


def _session_move(row: dict, cwd: str) -> str:
    """Stop the session, wait for the process to die, move the transcript, raise it in the new project."""
    reason = claude_session_close_stop(row)
    if reason:
        return reason
    if not _pid_wait(row['pid']):
        return f'the process {row["pid"]} did not finish within {int(CLAUDE_SESSION_PIN_WAIT)} s — too early to move'
    reason = _transcript_move(row['sessionId'], row['cwd'], cwd)
    if reason:
        return reason
    reason = _session_reopen(row['sessionId'], cwd, row['pid'])
    return 'pinned' if not reason else reason


def _target_taken(session_id: str, new_cwd: str) -> bool:
    # whether the destination folder holds a file or a neighbouring folder of this id — never overwrite;
    # the same check is repeated right before the move (in case of a race).
    folder = _projects_dir(new_cwd)
    return (os.path.exists(os.path.join(folder, f'{session_id}.jsonl'))
            or os.path.isdir(os.path.join(folder, session_id)))


def _transcript_move(session_id: str, old_cwd: str, new_cwd: str) -> str:
    """The move of the transcript and the neighbouring subagent folder into the destination project folder."""
    src = claude_session_transcript_path(session_id, old_cwd)
    old_dir = os.path.dirname(src) if src else _projects_dir(old_cwd)
    src_sibling = os.path.join(old_dir, session_id)
    if not src and not os.path.isdir(src_sibling):
        return f'the transcript of session {session_id} was not found — there is nothing to move'
    if _target_taken(session_id, new_cwd):
        return 'the destination project already holds the files of this session — the move was cancelled'
    new_dir = _projects_dir(new_cwd)
    dst = os.path.join(new_dir, f'{session_id}.jsonl')
    dst_sibling = os.path.join(new_dir, session_id)
    try:
        os.makedirs(new_dir, exist_ok=True)
        if src:
            shutil.move(src, dst)
        if os.path.isdir(src_sibling):
            shutil.move(src_sibling, dst_sibling)
    except OSError as error:
        return f'the session file was not moved: {error}'
    return ''


def _session_reopen(session_id: str, cwd: str, pid: int) -> str:
    """Raise the session in the new folder with `--resume` — by the order of raising after a reboot.

    The `--` flag before the flags of `claude` is mandatory (otherwise claude-shell answers "unrecognized
    arguments" and the tmux session closes in silence); the tmux session name carries the pid of the old
    one — so that a repeated move does not collide with a session still living.
    """
    # the goal survives the move in its own file, the rounds (`/loop`) do not: the first line of the raised
    # session is `g +` (a goal on pause is not woken), as in claude_session_restore_run.
    stored = claude_session_goal_get(session_id)
    resume = " 'g +'" if stored and not stored.get('held_at') else ''
    name = f'cc-pin-{pid}'
    command = ['bash', '-ic', f"exec claude-shell -- --resume {shlex.quote(session_id)}{resume}"]
    if not tmux_session_new(name, cwd, command):
        return (f'tmux did not open the session "{name}" — raise it yourself: '
                f'claude --resume {session_id} in the new project')
    # a tab appears only in the IDE holding the new project; without it the session is "hidden", a click brings it out.
    jetbrains_tab_attach(cwd, name, strict_only=True)
    return ''


def _projects_dir(cwd: str) -> str:
    # the project folder in `~/.claude/projects`: a path where everything but latin letters and digits is `-`
    # (the same rule as in `claude_session_transcript_path`).
    return os.path.join(os.path.expanduser(CLAUDE_SESSION_TRANSCRIPT_ROOT),
                        re.sub(r'[^A-Za-z0-9]', '-', cwd))


def _pid_wait(pid: int, limit: float = CLAUDE_SESSION_PIN_WAIT) -> bool:
    """Whether the process was waited out: `/proc/<pid>` is gone — it died; the time ran out — False."""
    until = time.time() + limit
    while os.path.exists(f'/proc/{pid}'):
        if time.time() >= until:
            return False
        time.sleep(0.2)
    return True


def _armed_save(armed: dict) -> None:
    path = os.path.expanduser(CLAUDE_SESSION_PIN_ARMED)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(armed, handle)
        os.replace(tmp, path)
    except OSError:
        pass
