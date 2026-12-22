"""Write a text file atomically: a temp sibling in the same dir, then `os.replace` over the target.

Search: write a text file atomically, atomic file write keep mode, replace file without half writes,
Documentation: file_replace
atomic write tmp sibling os rename

Every writer that may be read while it writes needs the same three moves: write a temporary
file beside the target (same filesystem, so the rename cannot fail halfway), then
`os.replace` — atomic on POSIX — over it. The same discipline lived twice in the layer:
`file_replace._text_write_atomic` (keeping the mode of the file being edited) and
`tool_stats._tool_stats_atomic_write` (writing the cache fresh). This is their one home:
the mode of an existing file is kept, a new file lands with the default one, and a reader —
a browser on a meta refresh, another process — never sees a half-written file.

⚠ The temp file is created in the target's own directory: a rename across filesystems is
not atomic, and `/tmp` may well be another one.
"""
import os
import stat
import uuid


def file_write_atomic(path: str, text: str, *, mode: int | None = None) -> None:
    """Write `text` to `path` atomically: temp sibling, mode kept, `os.replace` over the target.

    Search: atomic text write to a file, write file atomically keep mode, public atomic write helper

    Args:
        path: the target file; an existing one keeps its mode (owner bits included), a new one
            takes the default one from `umask`. An explicit `mode` overrides both: the temp is
            created with it and chmodded to it, so a secret never has a wider moment.
        text: the whole content, written as UTF-8 with newlines untouched (`newline=''`).
        mode: optional exact permissions (e.g. 0o600 for a file that may hold a secret).

    Raises:
        OSError: the write or the replace stumbled; the temp file is removed either way.

    ⚠ The text is written in one `write` of the whole string — a multi-megabyte model may
    block this call; it is a disk write, not a copy, so callers pay disk speed only.
    """
    existing = None
    try:
        existing = stat.S_IMODE(os.stat(path).st_mode)
    except FileNotFoundError:
        pass
    target_mode = mode if mode is not None else existing
    folder = os.path.dirname(os.path.abspath(path))
    tmp = ''
    try:
        for _ in range(100):
            tmp = os.path.join(folder, f'.file_write-{uuid.uuid4().hex}.tmp')
            try:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                             0o666 if target_mode is None else target_mode)
                break
            except FileExistsError:
                tmp = ''
        else:
            raise FileExistsError('could not create a unique temp file')
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)
        if target_mode is not None:
            os.chmod(tmp, target_mode)
        os.replace(tmp, path)
    except BaseException:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
        raise
