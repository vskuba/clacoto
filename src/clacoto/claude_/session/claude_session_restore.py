"""Claude Code sessions after a reboot or closing the IDE: a snapshot of the tabs and bringing them back.

A reboot of the machine kills all sessions at once, and they had to be raised by hand — `claude
--resume` one at a time; closing the IDE does not kill them (they live in tmux), but the tabs
disappear, and each had to be brought out by a click. Now:

* **Snapshot** — the assembly of the session table (once per ~2 s, `claude_session_switch_table`) marks
  the sessions opened **in tabs** (`visible`): the conversation id, the folder, the name, when it was
  seen last (`claude_session_restore_snapshot`). Hidden copies are not marked — they are not brought back into tabs.
* **Raising** — the wrapper at start asks: are there no other live sessions? Then this is the first
  launch after a break — all the sessions of the snapshot are raised (`claude_session_restore_run`):
  each one as its own tmux session with `<wrapper> --resume <id>` in its own folder; if an IDE holds
  the project of this folder it comes out as its tab, otherwise it shows in the table as "hidden", a click brings it out.
* **Tabs** — every start of the wrapper: the sessions that were in tabs at the moment of the break or
  of closing the IDE, are alive but without a tab — they open as tabs where their project is open
  (`claude_session_restore_attach`). Closed and opened the IDE — the tabs came back; two IDEs — each
  takes its own when a terminal is opened in it.

"Were in tabs at the moment of the break" — marks no earlier than `CLAUDE_SESSION_RESTORE_WINDOW`
before the freshest mark among the sessions that are **not in tabs right now** (otherwise a new tab
opened after the IDE start would shift the window and the old set would fall out). At a break all go
out at once and land in the window; one closed by hand (✖) drops out on its own: the others keep
getting marked, its mark ages.

```bash
PYTHONPATH=. python3 -m claude_.session.claude_session_restore list   # what would be raised
PYTHONPATH=. python3 -m claude_.session.claude_session_restore run    # raise them (if it is the first launch)
PYTHONPATH=. python3 -m claude_.session.claude_session_restore attach # give the tabs back to the living
```
"""
import fcntl
import json
import os
import sys
import time

from clacoto.claude_.session.claude_session_backend import claude_session_backend_resume
from clacoto.claude_.session.claude_session_goal import claude_session_goal_get
from clacoto.claude_.session.claude_session_live import claude_session_live_list
from clacoto.claude_.session.claude_session_name import claude_session_name_get
from clacoto.jetbrains.jetbrains_tab import jetbrains_tab_attach
from clacoto.tmux.tmux import tmux_clients, tmux_session_new

# The snapshot of open sessions: {sessionId: {cwd, title, project, seen}}.
CLAUDE_SESSION_RESTORE_FILE = '~/.cache/claude-session-snapshot.json'
# A session "was open at the moment of the break" if it was seen no earlier than this many seconds
# before the freshest mark of the snapshot (the table assembles once per 2 s, rarer under load).
CLAUDE_SESSION_RESTORE_WINDOW = 120
# Older — out of the snapshot: a session closed this long is no longer "at the moment of the break".
CLAUDE_SESSION_RESTORE_KEEP = 7 * 86400
# Raising once per break: a second terminal opened right after does not raise the same sessions again.
CLAUDE_SESSION_RESTORE_STAMP = '~/.cache/claude-session-restore.stamp'
CLAUDE_SESSION_RESTORE_COOLDOWN = 300


def claude_session_restore_snapshot(rows: list) -> None:
    """Mark the sessions open in tabs in the snapshot. Called by the table assembly with the list of the living.

    Only the visible (`visible`) sessions of a human — in tmux or in an IDE tab. Hidden copies, background
    (`bg`) ones and nested launches do not count: they are not brought back into tabs.
    """
    now = time.time()
    with _claude_session_restore_locked() as snapshot:
        for row in rows:
            if (row.get('kind') == 'bg' or not row.get('visible') or not (row.get('pane') or row.get('host'))
                    or not row.get('sessionId')):
                continue
            # The IDE that held the session (`host`: PyCharm, PhpStorm…) — for the journal and for a human:
            # the tab is chosen by the folder of the project (`strict_only`), not by the name of the IDE.
            snapshot[row['sessionId']] = {'cwd': row.get('cwd') or '', 'title': row.get('title') or '',
                                          'project': os.path.basename((row.get('cwd') or '').rstrip('/')),
                                          'host': row.get('host') or '', 'seen': now}
        for key in [key for key, item in snapshot.items() if now - item.get('seen', 0) > CLAUDE_SESSION_RESTORE_KEEP]:
            del snapshot[key]


def claude_session_restore_pending(rows: list = None) -> list:
    """The sessions open at the moment of the break and not living now: `[{sessionId, cwd, title, project}]`."""
    rows = claude_session_live_list() if rows is None else rows
    alive = {row['sessionId'] for row in rows}
    pending = [item for item in _claude_session_restore_last_open(rows)
               if item['sessionId'] not in alive and item.get('cwd') and os.path.isdir(item['cwd'])]
    return sorted(pending, key=lambda item: (item['project'], item['title']))


def claude_session_restore_run(force: bool = False) -> list:
    """The first launch after a break — raise the sessions of the snapshot. Not the first — nothing.

    The first one — when there are no live sessions of a human except the calling one (the wrapper calls
    before its own `claude` starts, so usually there are none). Raising happens once per break (`…restore.stamp`).

    Args:
        force: raise even when there are living ones and the mark is fresh (by hand, `run --force`).

    Returns:
        The raised ones: `[{sessionId, title, project, tmux, tab}]`; `tab` is the IDE project holding an
        open tab, empty — the session is "hidden" (a click in the table brings it out).
    """
    rows = claude_session_live_list()
    human = [row for row in rows if row.get('kind') != 'bg' and (row.get('pane') or row.get('host'))]
    if not force and (len(human) > 1 or _claude_session_restore_recent()):
        claude_session_restore_attach()
        return []
    pending = claude_session_restore_pending(rows)
    if not pending:
        return []
    _claude_session_restore_stamp()
    restored = []
    for number, item in enumerate(pending, 1):
        session = f"cc-restore-{number}"
        # The PATH of a human comes through an interactive bash: a service and a bare wrapper background have none.
        # ⚠ The flags of claude itself go after `--` (see `claude_session_backend_resume`).
        # The goal of a session (`g …`) survives a reboot in a file, its rounds (`/loop`) do not: `g +` goes as
        # the first message of the raised session — the goal hook raises the rounds anew.
        # A goal on a human pause (`g =`) is not woken: it is raised by hand only.
        stored = claude_session_goal_get(item['sessionId'])
        resume = " 'g +'" if stored and not stored.get('held_at') else ''
        command = claude_session_backend_resume(item['sessionId'], resume)
        if not tmux_session_new(session, item['cwd'], command):
            continue
        # A tab appears only in the IDE that has the project of this folder open: in a foreign IDE it is redundant.
        tab = jetbrains_tab_attach(item['cwd'], session, strict_only=True)
        restored.append({'sessionId': item['sessionId'], 'project': item['project'],
                         'title': claude_session_name_get(item['sessionId']) or item['title'],
                         'host': item.get('host') or '', 'cwd': item['cwd'], 'tmux': session, 'tab': tab})
    return restored


def claude_session_restore_attach() -> list:
    """Give tabs back to the sessions that were in tabs at the moment of the break or of closing the IDE.

    Called at every start of the wrapper (except the first one after a reboot — that one raises): a
    living session of the snapshot set that no terminal shows opens as a tab in the IDE holding its
    project (`strict_only`). A tab covers a whole tmux session: one tmux session may hold several
    window-sessions, the tab shows them all.

    Returns:
        The opened ones: `[{tmux, project, tab}]`; there is no IDE with the project yet — the session waits for the next start.
    """
    rows = claude_session_live_list()
    wanted = {item['sessionId'] for item in _claude_session_restore_last_open(rows)}
    shown = {row['session'] for row in tmux_clients()}
    opened, seen = [], set()
    for row in rows:
        tmux_session = (row.get('pane') or '').split(':', 1)[0]
        if (row['sessionId'] not in wanted or not row.get('hidden') or not tmux_session
                or tmux_session in shown or tmux_session in seen):
            continue
        seen.add(tmux_session)
        tab = jetbrains_tab_attach(row.get('cwd') or '', tmux_session, strict_only=True)
        if tab:
            opened.append({'tmux': tmux_session, 'project': os.path.basename((row.get('cwd') or '').rstrip('/')),
                           'tab': tab})
    return opened


def _claude_session_restore_read() -> dict:
    try:
        with open(os.path.expanduser(CLAUDE_SESSION_RESTORE_FILE), encoding='utf-8') as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class _claude_session_restore_locked:
    # The snapshot goes under a lock: the table assembly is called by several windows at once — without a
    # lock one would overwrite the marks of another.
    def __enter__(self):
        path = os.path.expanduser(CLAUDE_SESSION_RESTORE_FILE)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._lock = open(f'{path}.lock', 'w')
        fcntl.flock(self._lock, fcntl.LOCK_EX)
        self._path = path
        self._data = _claude_session_restore_read()
        return self._data

    def __exit__(self, *exc):
        try:
            if exc[0] is None:
                tmp = f'{self._path}.{os.getpid()}.tmp'
                with open(tmp, 'w', encoding='utf-8') as handle:
                    json.dump(self._data, handle, ensure_ascii=False)
                os.replace(tmp, self._path)
        finally:
            self._lock.close()
        return False


def _claude_session_restore_last_open(rows: list) -> list:
    # The set "in tabs at the moment of the break": a window back from the freshest mark among those not
    # in tabs right now — a new tab after the IDE start does not shift the window.
    snapshot = _claude_session_restore_read()
    visible = {row['sessionId'] for row in rows if row.get('visible')}
    away = [item.get('seen', 0) for key, item in snapshot.items() if key not in visible]
    if not away:
        return []
    newest = max(away)
    return [{'sessionId': key, **item} for key, item in snapshot.items()
            if key not in visible and item.get('seen', 0) >= newest - CLAUDE_SESSION_RESTORE_WINDOW]


def _claude_session_restore_recent() -> bool:
    try:
        return time.time() - os.path.getmtime(os.path.expanduser(CLAUDE_SESSION_RESTORE_STAMP)) < CLAUDE_SESSION_RESTORE_COOLDOWN
    except OSError:
        return False


def _claude_session_restore_stamp() -> None:
    path = os.path.expanduser(CLAUDE_SESSION_RESTORE_STAMP)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(str(time.time()))


if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else 'list'
    if command == 'list':
        for item in claude_session_restore_pending():
            print(f"{item['sessionId']}  {item['project']}: {item['title']}")
    elif command == 'attach':
        for item in claude_session_restore_attach():
            print(f"{item['tmux']}  {item['project']}  → {item['tab']}")
    elif command == 'run':
        for item in claude_session_restore_run(force='--force' in sys.argv):
            print(f"{item['tmux']}  {item['project']}: {item['title']}  → {item['tab'] or 'hidden'}")
    else:
        print(__doc__)
        sys.exit(2)
