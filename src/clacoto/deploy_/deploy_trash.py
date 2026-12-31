"""Move an old directory or environment into the desktop trash, with restore information.
Search: move plugin cache to trash, move old environment to trash, gio trash freedesktop,
trash on another volume, trashinfo restore, one shared trash move, keep old copies restorable.
Documentation: deploy_env
argv contract: none — it is a shared helper; run `deploy_env` or `deploy_plugin_cache` instead.
"""
import os
import shutil
import subprocess
import time
from pathlib import Path


def deploy_trash_prepare(trash_dir, source: Path):
    """Resolve the Trash directory for `source` and make `files`/`info`; `(trash, use_gio)`.

    Search: prepare trash directory, desktop trash location, volume trash, gio availability.

    An explicit `trash_dir` stands as named. Otherwise the desktop trash
    (`$XDG_DATA_HOME/Trash`, else `~/.local/share/Trash`) is used when `gio` carries the
    move, and — without `gio` — only when it sits on the source's disk, else the
    `.Trash-<uid>` at the root of that disk. A manual trash on another disk than the
    source, or a directory that will not open, is an OSError: the caller moves nothing.
    """
    explicit = trash_dir is not None
    trash = Path(trash_dir) if explicit else \
        Path(os.environ.get('XDG_DATA_HOME') or (Path.home() / '.local' / 'share')) / 'Trash'
    use_gio = shutil.which('gio') is not None
    if not use_gio and not explicit and _deploy_trash_device(trash) != \
            _deploy_trash_device(source):
        trash = _deploy_trash_volume_trash(source)
    if not use_gio and _deploy_trash_device(trash) != _deploy_trash_device(source):
        raise OSError(f'trash {trash} is on another disk than {source}')
    (trash / 'files').mkdir(parents=True, exist_ok=True)
    (trash / 'info').mkdir(parents=True, exist_ok=True)
    return trash, use_gio


def deploy_trash_move(path: Path, trash: Path, use_gio: bool, now: float) -> bool:
    """Move one path into `trash`; True when it left its place, False when it stayed.

    Search: move to trash, gio trash fallback, freedesktop trash files info, restore trashed
    directory, deletion date trashinfo, collision suffix, move files to the trash bin instead of
    deleting.

    `gio trash` first (its `XDG_DATA_HOME` points at `trash`'s parent, so a sandbox
    trash stays a sandbox trash); a `gio` that fails — an internal mount like the
    tmpfs `/tmp` — falls back to the freedesktop folder itself: `files/<name>` (a
    `.1`, `.2` … suffix when the name is taken) plus a `.trashinfo` naming the
    original path and the deletion time. Never an `rmtree`: the copy stays put-able.
    """
    path = Path(path)
    original = path.absolute()
    if use_gio:
        env = dict(os.environ)
        env['XDG_DATA_HOME'] = str(trash.parent)
        try:
            done = subprocess.run(['gio', 'trash', str(path)], capture_output=True, text=True,
                                  check=False, env=env)
        except OSError:
            done = None
        if done is not None and done.returncode == 0 and not path.exists():
            return True
    try:
        files, info = trash / 'files', trash / 'info'
        files.mkdir(parents=True, exist_ok=True)
        info.mkdir(parents=True, exist_ok=True)
        target, suffix = files / path.name, 0
        while target.exists():
            suffix += 1
            target = files / f'{path.name}.{suffix}'
        shutil.move(str(path), str(target))
        if path.exists():
            return False                       # a move that copied and left the source is no move
        (info / f'{target.name}.trashinfo').write_text(
            '[Trash Info]\n'
            f'Path={original}\n'
            f'DeletionDate={time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now))}\n',
            encoding='utf-8')
        return True
    except OSError:
        return False


def _deploy_trash_device(path: Path):
    """The `st_dev` of `path` or of its nearest existing ancestor; None when none answers."""
    one = Path(path)
    while True:
        try:
            return one.stat().st_dev
        except OSError:
            if one.parent == one:
                return None
            one = one.parent


def _deploy_trash_volume_trash(source: Path) -> Path:
    """The freedesktop trash at the root of `source`'s filesystem: `.Trash-<uid>` there."""
    root = source
    while True:
        try:
            if root.parent.stat().st_dev != root.stat().st_dev:
                break
        except OSError:
            break
        if root.parent == root:
            break
        root = root.parent
    return root / f'.Trash-{os.getuid()}'


if __name__ == '__main__':
    raise SystemExit('deploy_trash is a shared helper; run deploy_.deploy_env or '
                     'deploy_.deploy_plugin_cache')
