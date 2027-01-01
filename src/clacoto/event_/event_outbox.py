"""The event outbox: one JSON file per undelivered note, 0700 folder and 0600 files.

Search: event outbox, queue event when API is down, outbox folder, event file writer.

Documentation: event

`event_note` writes here when the API does not answer inside its time limit; the API service
drains the folder when it is up. A file is named after the SHA-256 of the event id, so writing
the same event twice replaces the same file; the id inside the JSON keeps the journal to one
row even when the live request and the outbox file both arrive.
"""
import hashlib
import json
from pathlib import Path

from clacoto_tools.file_.file_write_atomic import file_write_atomic

EVENT_OUTBOX_REL = '.local/state/clacoto/outbox'
EVENT_OUTBOX_DIR_MODE = 0o700
EVENT_OUTBOX_FILE_MODE = 0o600


def event_outbox_dir() -> Path:
    """The outbox folder in the current home (`~/.local/state/clacoto/outbox`).

    Search: event outbox path, where queued events live.
    """
    return Path.home() / EVENT_OUTBOX_REL


def event_outbox_write(fields: dict, source: str, folder=None) -> str:
    """Write one event note as a 0600 JSON file in the 0700 outbox folder; answers its path.

    Search: queue event note, write event to outbox, put event in outbox.

    Args:
        fields: the note body fields (`area`, `level`, `title`, `detail`, `project`, `t`, `id`,
            and optional `subject`, `closes`, `answered`).
        source: the token owner's name resolved by the client before the service was asked.
        folder: explicit outbox folder (tests); empty — `~/.local/state/clacoto/outbox`.

    Returns:
        str: the written file path.

    Raises:
        OSError: the folder or file could not be written.
        ValueError: the event has no id (an id is the file's identity).
    """
    event_id = str((fields or {}).get('id') or '')
    if not event_id:
        raise ValueError('an event id is required for the outbox')
    target = Path(folder) if folder else event_outbox_dir()
    target.mkdir(parents=True, exist_ok=True, mode=EVENT_OUTBOX_DIR_MODE)
    try:
        target.chmod(EVENT_OUTBOX_DIR_MODE)
    except OSError:
        pass
    data = {key: fields[key] for key in
            ('area', 'level', 'title', 'detail', 'project', 't', 'id', 'subject', 'closes',
             'answered')
            if key in fields}
    data['source'] = str(source or '')
    path = target / event_outbox_name(event_id)
    file_write_atomic(str(path), json.dumps(data, ensure_ascii=False), mode=EVENT_OUTBOX_FILE_MODE)
    return str(path)


def event_outbox_name(event_id: str) -> str:
    """The file name of one event id: its SHA-256 plus `.json` (never the raw id in a path).

    Search: outbox file name, event id to file name.
    """
    return hashlib.sha256(str(event_id).encode('utf-8')).hexdigest() + '.json'


def event_outbox_pending(folder=None) -> list:
    """The queued event files, oldest name order (one file per event id); empty when absent.

    Search: pending outbox files, read queued events, list event outbox.
    """
    target = Path(folder) if folder else event_outbox_dir()
    try:
        return sorted((path for path in target.glob('*.json')
                       if path.is_file() and not path.name.startswith('.')),
                      key=lambda path: path.name)
    except OSError:
        return []


def event_outbox_read(path) -> dict:
    """One outbox file as a dict; an unreadable or non-object file answers `{}`.

    Search: read queued event file, parse outbox event.
    """
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def event_outbox_remove(path) -> bool:
    """Remove one delivered outbox file; True when it is gone (also when it was already gone).

    Search: remove delivered event file, clear outbox event.
    """
    try:
        Path(path).unlink()
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False
