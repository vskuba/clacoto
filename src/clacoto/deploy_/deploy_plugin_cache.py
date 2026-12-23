"""
Old plugin versions under the Claude home's plugin cache: keep the installed one and the newest
two others, and move the rest to the desktop trash — by a person's command only.

The Claude Code plugin install keeps a checkout per version, and nothing ever pruned them: one
plugin's cache grew to 64 copies and 1.1 GB. The directory is named by the manifest version when
the plugin declares one (a semver like `0.1.1`) and by the commit sha otherwise — so two lands
without a version bump SHARE one directory name (it is updated in place). The sweep therefore
never reads the directory name as a unique commit: it protects the installed `installPath` and
judges freshness by the directory's mtime, which moves on every land regardless of the name.

- `deploy_plugin_cache_sweep()` is the tool: it walks `<home>/plugins/cache/<market>/<plugin>/`,
  and per plugin keeps the version the registry names as installed, the versions touched within
  twenty-four hours (a running process may be in one), and the `keep` newest of the rest — the
  others it reports (and, with `apply`, moves to the trash). Read-only unless `apply` says
  otherwise. `deploy_integrate --gc` (and a successful `--land`, which ends in the same gc)
  runs it dry and only reports: nothing old is removed by itself any more.
- The trash is the desktop's: `gio trash` when it is there, else the freedesktop trash folder
  on the same disk as the version (`$XDG_DATA_HOME/Trash`, else a `.Trash-<uid>` at the root
  of the version's filesystem). No trash is available — the sweep stops with a fault and
  moves nothing. The trash is never emptied here: what went in can be put back.

The registry is the same `installed_plugins.json` the plugin consistency check reads, through
`deploy_plugin_registry_file` — one reader. A registry that exists but does not parse stops
the sweep from moving anything: with the installed version unknown, the protection promised
cannot be honoured.

Search: plugin cache cleanup, move old plugin versions to trash, keep installed plus newest two,
installed_plugins.json protection, fresh versions twenty-four hours, dry run apply flag,
gio trash freedesktop, orphan plugin versions.
Documentation: deploy_integrate
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from clacoto.deploy_.deploy_plugin import deploy_plugin_registry_file

# How many versions beyond the installed one stay by default: the newest of the rest.
DEPLOY_PLUGIN_CACHE_KEEP_OTHERS = 2

# A version touched more recently than this is never moved — a running process may be in it.
DEPLOY_PLUGIN_CACHE_FRESH_HOURS = 24.0


def deploy_plugin_cache_sweep(claude_home=None, apply=False, keep=DEPLOY_PLUGIN_CACHE_KEEP_OTHERS,
                              fresh_hours=DEPLOY_PLUGIN_CACHE_FRESH_HOURS, now=None, proc_root=None,
                              trash_dir=None):
    """Report (and, with `apply`, move to the trash) the old plugin versions under `<home>/plugins/cache/`.

    Search: plugin cache sweep dry run, move old plugin versions apply, keep installed plus newest.

    `claude_home` is the Claude home; `None` — `CLAUDE_CONFIG_DIR`, else `~/.claude`. Per plugin
    directory the survivors are the versions the registry lists as installed, the versions whose
    newest touch is younger than `fresh_hours` (a running process may be inside one — the
    directories a live process stands in count too, read off `proc_root`), and the `keep` newest
    of the rest; every other version directory is moved. Default is dry: nothing moves until
    `apply`. With `apply`, `trash_dir` names the freedesktop Trash directory to use (`None` —
    the desktop trash from the environment); `gio trash` carries the move when it is there,
    else the freedesktop folder on the same disk, and a trash that cannot be made is a fault
    with nothing moved. Returns the report dict: `home`, `cache`, per-plugin `rows`, the
    `dropped` (moved, or would-move) paths with their `bytes`, the counters, `error` and `notes`.
    """
    now = time.time() if now is None else now
    home = Path(claude_home) if claude_home else _deploy_plugin_cache_home()
    cache = home / 'plugins' / 'cache'
    report = {'home': str(home), 'cache': str(cache), 'applied': bool(apply), 'rows': [],
              'dropped': [], 'bytes': 0, 'plugins': 0, 'versions': 0, 'kept': 0,
              'error': '', 'trash': '', 'notes': []}
    if not cache.is_dir():
        report['notes'].append(f'no plugin cache under {home} — nothing to sweep')
        return report

    protected, note = deploy_plugin_cache_installed_paths(home)
    if note:
        report['notes'].append(note)
    if protected is None:
        return report                       # a registry that does not parse: nothing is protected
    in_use = _deploy_plugin_cache_processes(proc_root)

    plan = []                               # (row, doomed) per plugin, decided before any move
    for market in sorted(p for p in cache.iterdir() if p.is_dir()):
        for plugin in sorted(p for p in market.iterdir() if p.is_dir()):
            versions = [one for one in plugin.iterdir() if one.is_dir()]
            if not versions:
                continue
            report['plugins'] += 1
            report['versions'] += len(versions)
            rest = []
            touched = {one: _deploy_plugin_cache_mtime(one) for one in versions}
            for one in versions:
                if one.resolve() in protected or _deploy_plugin_cache_in_use(one, in_use):
                    continue                # installed or a live process stands in it
                if now - touched[one] < fresh_hours * 3600:
                    continue                # touched within the window — kept as in-use
                rest.append(one)
            rest.sort(key=lambda one: (-touched[one], one.name))
            doomed = rest[max(0, keep):]
            row = {'plugin': f'{market.name}/{plugin.name}', 'versions': len(versions),
                   'dropped': 0, 'bytes': 0}
            plan.append((row, versions, doomed))
    if not apply:
        for row, _versions, doomed in plan:
            gone = []
            for one in doomed:
                size = _deploy_plugin_cache_size(one)
                gone.append(one)
                row['dropped'] += 1
                row['bytes'] += size
                report['bytes'] += size
            report['dropped'] += [str(one) for one in gone]
            report['kept'] += len(_versions) - len(gone)
            report['rows'].append(row)
        return report
    doomed_all = [one for _row, _versions, doomed in plan for one in doomed]
    if not doomed_all:
        for row, versions, _doomed in plan:
            report['kept'] += len(versions)
            report['rows'].append(row)
        return report
    try:
        trash, use_gio = _deploy_plugin_cache_prepare_trash(trash_dir, doomed_all[0])
    except OSError as err:
        report['error'] = str(err)         # no trash: nothing moves, every version stays
        report['notes'].append(f'no trash available: {err}')
        for row, versions, _doomed in plan:
            report['kept'] += len(versions)
            report['rows'].append(row)
        return report
    report['trash'] = str(trash)
    for row, versions, doomed in plan:
        gone = []
        for one in doomed:
            size = _deploy_plugin_cache_size(one)  # measured before a possible move
            if not _deploy_plugin_cache_move_to_trash(one, trash, use_gio, now):
                continue                    # a move that failed stays put, uncounted
            gone.append(one)
            row['dropped'] += 1
            row['bytes'] += size
            report['bytes'] += size
        report['dropped'] += [str(one) for one in gone]
        report['kept'] += len(versions) - len(gone)
        report['rows'].append(row)
    return report


def deploy_plugin_cache_installed_paths(home):
    """The version directories the registry names as installed: `(set of paths, note)`; None set — unsafe.

    Search: installed plugin versions from registry, installed_plugins.json installPath protection.

    `(None, reason)` when a registry file exists but cannot be read or parsed: the installed
    version is then unknown and the sweep must move nothing. A missing registry is
    `({set()}, note)`: nothing is installed, the keep rule alone decides.
    """
    registry = deploy_plugin_registry_file(home)
    if registry is None:
        return set(), f'no installed_plugins.json under {home} — no version is registry-protected'
    try:
        with open(registry, encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError) as err:
        return None, f'{registry}: {err} — the sweep moves nothing while installed paths are unknown'
    plugins = data.get('plugins') if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        return None, f'{registry} has no `plugins` table — the sweep moves nothing'
    paths = set()
    for entries in plugins.values():
        for entry in entries if isinstance(entries, list) else []:
            install = str(entry.get('installPath') or '').strip() if isinstance(entry, dict) else ''
            if install:
                paths.add(Path(install).resolve())
    return paths, ''


def _deploy_plugin_cache_home():
    """The Claude home: `CLAUDE_CONFIG_DIR` when set, else `~/.claude` — the reader's own rule."""
    return Path(os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))


def _deploy_plugin_cache_device(path: Path):
    """The `st_dev` of `path` or of its nearest existing ancestor; None when none answers."""
    one = path
    while True:
        try:
            return one.stat().st_dev
        except OSError:
            if one.parent == one:
                return None
            one = one.parent


def _deploy_plugin_cache_volume_trash(source: Path) -> Path:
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


def _deploy_plugin_cache_prepare_trash(trash_dir, source: Path):
    """Resolve the Trash directory for `source` and make `files`/`info`; `(trash, use_gio)`.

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
    if not use_gio and not explicit and _deploy_plugin_cache_device(trash) != \
            _deploy_plugin_cache_device(source):
        trash = _deploy_plugin_cache_volume_trash(source)
    if not use_gio and _deploy_plugin_cache_device(trash) != _deploy_plugin_cache_device(source):
        raise OSError(f'trash {trash} is on another disk than {source}')
    (trash / 'files').mkdir(parents=True, exist_ok=True)
    (trash / 'info').mkdir(parents=True, exist_ok=True)
    return trash, use_gio


def _deploy_plugin_cache_move_to_trash(path: Path, trash: Path, use_gio: bool, now: float) -> bool:
    """Move one version into `trash`; True when it left its place, False when it stayed.

    `gio trash` first (its `XDG_DATA_HOME` points at `trash`'s parent, so a sandbox
    trash stays a sandbox trash); a `gio` that fails — an internal mount like the
    tmpfs `/tmp` — falls back to the freedesktop folder itself: `files/<name>` (a
    `.1`, `.2` … suffix when the name is taken) plus a `.trashinfo` naming the
    original path and the deletion time. Never an `rmtree`: the copy stays put-able.
    """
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
            f'Path={path}\n'
            f'DeletionDate={time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now))}\n',
            encoding='utf-8')
        return True
    except OSError:
        return False


def _deploy_plugin_cache_mtime(path: Path) -> float:
    """The newest touch of the directory: its own mtime or any direct entry's (a checkout's files)."""
    newest = path.stat().st_mtime
    try:
        for entry in path.iterdir():
            newest = max(newest, entry.stat().st_mtime)
    except OSError:
        pass
    return newest


def _deploy_plugin_cache_size(path: Path) -> int:
    """Total bytes of everything under the directory; unreadable files count as none."""
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def _deploy_plugin_cache_processes(proc_root):
    """The working directories of the live processes; `None` root — `/proc`, unreadable — empty."""
    root = Path(proc_root) if proc_root else Path('/proc')
    lives = set()
    try:
        pids = [one for one in root.iterdir() if one.name.isdigit()]
    except OSError:
        return lives
    for pid in pids:
        try:
            lives.add((pid / 'cwd').resolve())
        except OSError:
            continue                        # the process ended between the listing and the readlink
    return lives


def _deploy_plugin_cache_in_use(version: Path, lives) -> bool:
    """True when a live process stands in the version directory or below it."""
    resolved = version.resolve()
    return any(one == resolved or one.is_relative_to(resolved) for one in lives)


def _deploy_plugin_cache_format(report: dict) -> str:
    """The sweep report: one line per plugin that holds versions, totals, notes."""
    lines = [f'plugin cache: {report["cache"]}']
    for row in report['rows']:
        lines.append(f'  {row["plugin"]}: {row["versions"]} version(s)'
                     + (f', moving {row["dropped"]} to the trash ({row["bytes"] / 1048576:.1f} MiB)'
                        if row['dropped'] else ', nothing to move'))
    action = 'moved to the trash' if report.get('applied') else 'would move to the trash'
    lines.append(f'  total: {report["plugins"]} plugin(s), {report["versions"]} version(s), '
                 f'{action} {len(report["dropped"])} ({report["bytes"] / 1048576:.1f} MiB)')
    if report.get('error'):
        lines.append(f'  fault: {report["error"]}')
    lines += [f'  note: {one}' for one in report['notes']]
    return '\n'.join(lines)


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        prog='deploy_plugin_cache',
        description='Clean old plugin versions under the Claude plugin cache; dry run by default.')
    ap.add_argument('--home', default='', help='the Claude home; default — CLAUDE_CONFIG_DIR or ~/.claude')
    ap.add_argument('--apply', action='store_true',
                    help='move the reported versions to the desktop trash (default: report only)')
    ap.add_argument('--trash-dir', default='',
                    help='the freedesktop Trash directory to use; default — the desktop trash')
    ap.add_argument('--keep', type=int, default=DEPLOY_PLUGIN_CACHE_KEEP_OTHERS,
                    help='how many versions beyond the installed one stay')
    ap.add_argument('--fresh-hours', type=float, default=DEPLOY_PLUGIN_CACHE_FRESH_HOURS,
                    help='a version touched more recently than this is never moved')
    ns = ap.parse_args()
    report = deploy_plugin_cache_sweep(claude_home=ns.home or None, apply=ns.apply,
                                       keep=ns.keep, fresh_hours=ns.fresh_hours,
                                       trash_dir=ns.trash_dir or None)
    print(_deploy_plugin_cache_format(report))
    sys.exit(1 if report.get('error') else 0)
