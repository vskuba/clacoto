"""
The run file: every outward call is its own timestamped file that is never overwritten.

Search: every outward call as its own run file, timestamped artifacts never overwritten, where the run files live
Documentation: project_run

The tools that reach into live environments (a partner API, a payment page, a webhook) leave behind
the question "what actually went out and came back". An answer written into a single
`last_run.json` is worn away by the next run — and by the ticket that exact answer is already gone.
Here every run is its own file `<YYYYmmdd-HHMMSS>-<cmd>-<uuid8>.json`: the name itself separates
the same-named runs, and `O_EXCL` does not let you hit an existing file even when names collide.

The rights are 0600 for the file, 0700 for the directory: a run holds the answers of a live
environment with tokens and patient fields, such files are not carried outward.

    from clacoto.project.project_run_artifact import project_run_save
    project_run_save({'status': 200, 'sent': {...}}, cmd='deposit')
"""
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from clacoto.project.project_keys import project_keys_root
from clacoto.project.project_tools import project_tools_project

# How many names in a row we try before admitting the directory is taken. A uuid8 collision within
# one second is orders of magnitude less likely than reasonable, but the loop is short without it:
# five attempts are better than a silent overwrite.
PROJECT_RUN_TRIES = 5


def project_run_save(payload, cmd: str = 'run', runs_dir: str = '') -> Path:
    """
    Save the run as a timestamped 0600 file and return the path — it never overwrites.

    Search: record what went out and came back; save the environment answer by ticket; the run
    artifact.

    Args:
        payload: a dict (`saved_at` is appended) or any value — then it goes under the `payload`
            key; datetime values serialize as strings.
        cmd: the signature of the command in the file name; non-letter characters fold into `-`.
        runs_dir: where to write; empty — `~/.cache/<project name>/runs`.

    Returns:
        The path of the created file.

    Raises:
        RuntimeError: five names in a row are taken (it practically never happens).
    """
    folder = Path(runs_dir) if runs_dir else project_run_dir()
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    record = dict(payload) if isinstance(payload, dict) else {'payload': payload}
    record.setdefault('saved_at', datetime.now(timezone.utc).isoformat())
    raw = json.dumps(record, ensure_ascii=False, indent=2, default=str)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    safe = ''.join(ch if ch.isalnum() or ch in '-_.' else '-' for ch in str(cmd)) or 'run'
    for _ in range(PROJECT_RUN_TRIES):
        path = folder / f'{stamp}-{safe}-{uuid.uuid4().hex[:8]}.json'
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(fd, 'w') as handle:
            handle.write(raw)
        return path
    raise RuntimeError(f'failed to create the run file in {folder}: the names are taken')


def project_run_dir() -> Path:
    """The default directory of runs: `~/.cache/<project name>/runs`, the name as in the journal.

    Search: default directory of run artifacts, cache runs folder of the project, where to drop run files
    """
    # The name is the one of the run journal; the main checkout is passed as the root so that from a
    # worktree the cache directory is not named after the checkout.
    name = project_tools_project(str(project_keys_root()))
    safe = ''.join(ch if ch.isalnum() or ch in '-_.' else '-' for ch in name).strip('-')
    return Path.home() / '.cache' / (safe or 'project') / 'runs'
