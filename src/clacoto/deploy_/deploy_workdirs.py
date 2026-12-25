"""The owner principle for the deploy tools' temp directories: nothing may accumulate in /tmp.

Search: land work dirs self-clean, temp volume full guard, keep newest land base dirs,
crashed land run cleanup next run, deploy temp root size report, run deploy gc.
Documentation: deploy_integrate

The land tools (`deploy_baseland`, `deploy_matrix`, `deploy_integrate`) build their caches and
scratch under the temp root `/tmp/<user>`: per base-sha base venvs and snapshots under
`<repo>-land/`, the dependency matrix under `<repo>-land/matrix/`, the stable integration
worktree `<repo>-integrate`. On 21.12 the per-user tmpfs quota filled to 25 GB with base venvs
of every base commit the machine ever landed — nothing ever removed an older one, and a run
killed mid-way left its scratch behind. This module owns the other half of that storage:

* **every run cleans after itself** — a scratch directory created through
  `deploy_workdirs_scratch` is removed when the run ends: success, failure or Ctrl-C
  (a `finally` inside the context manager, plus `atexit` and a signal handler for the exits
  that skip normal unwinding);
* **the next run of the same tool removes a crashed run's leftovers** — a scratch carries an
  owner marker with its pid; when that pid is dead the directory is stale and the next
  `deploy_workdirs_sweep` drops it (a scratch from before the marker era goes by its age);
* **the version-keyed cache stays small** — `deploy_workdirs_retain` keeps the newest
  `DEPLOY_WORKDIRS_KEEP` keys at every level of a `<repo>-land` tree (base shas, matrix locks,
  dependency versions) and drops the rest, at the start of the next run rather than on a
  timer. Every `*-land` tree of the temp root is trimmed, not only the tree of the repository
  that runs: the checks and the tests of a repository keep trees of their own;
* **a tree nobody uses goes whole** — the tree of a deleted worktree is never run again, so a
  tree untouched for `DEPLOY_WORKDIRS_IDLE_SECONDS` is removed with its last keys;
* **a heavy step does not start on a full volume** — `deploy_workdirs_guard` reads
  `os.statvfs` and writes a probe file (quota limits answer a write, not a stat), and stops
  with the report the operator needs: which directories hold the gigabytes and which `--gc`
  frees them.

⚠ What the retention never touches: the stable worktree `<repo>-integrate` (reused in place),
anything inside a live venv or a snapshot, a key used in the last
`DEPLOY_WORKDIRS_BUSY_SECONDS` (a parallel run may be reading it), and everything outside the
`*-land` trees this family creates. Periodic `--gc` is the safety net of the same rules, not
a second mechanism.

    cct deploy_.deploy_workdirs [<root>]            # the size report of the temp root
    cct deploy_.deploy_workdirs --gc                # the same report after the sweep applied
"""
import argparse
import atexit
import errno
import getpass
import json
import os
import re
import shutil
import signal
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

# How many version-keyed directories stay per level of a land root; older keys are rebuilt
# from the git history when a run ever needs them again, so the newest few are enough.
DEPLOY_WORKDIRS_KEEP = 2
# A directory used within this window is treated as busy: a parallel run may read it, and the
# retention leaves even an over-quota key alone until the window passes.
DEPLOY_WORKDIRS_BUSY_SECONDS = 7200.0
# A land tree nothing touched for this long belongs to a worktree or a repository that is gone.
DEPLOY_WORKDIRS_IDLE_SECONDS = 3 * 86400.0
# A scratch without an owner marker (created before the markers, or between mkdtemp and the
# marker write) is stale after this many seconds — the extraction it holds takes far fewer.
DEPLOY_WORKDIRS_GRACE_SECONDS = 60.0
# A heavy step wants at least this much free space on the temp volume before it starts.
DEPLOY_WORKDIRS_MIN_FREE_GB = 2.0
# The write probe's size: big enough to cross a quota boundary near its edge, small enough to
# cost nothing on a healthy volume.
DEPLOY_WORKDIRS_PROBE_BYTES = 4 * 1024 * 1024
# The files a scratch directory carries: the owner marker (who made it) and — inside a
# finished snapshot — the stamp that renames it into the cache.
DEPLOY_WORKDIRS_OWNER_FILE = '.deploy-workdirs-owner'
_DEPLOY_WORKDIRS_STAMPS = ('.baseland-sha', '.matrix-ref')
# mkdtemp appends exactly 8 characters after the prefix; the prefixes are the land tools'.
_DEPLOY_WORKDIRS_SCRATCH = re.compile(r'^(?:base|matrix)-[A-Za-z0-9_]{8}$')
# A cache-key directory name: a git sha or lock hash, a version (optionally v-prefixed), or a
# checkout name pinned to a sha12 (`<name>-<hex12>`, the downstream venv key).
_DEPLOY_WORKDIRS_KEY_NAME = re.compile(
    r'^(?:[0-9a-f]{7,64}|[vV]?\d+(?:\.\d+)*|[A-Za-z0-9._+-]+-[0-9a-f]{12})$')
# Directories that are leaves of the layout: a venv or an extracted snapshot — caches live in
# neither, and the walk does not descend into either.
_DEPLOY_WORKDIRS_LEAVES = ('venv', 'src', 'bin', 'lib')
# How deep the retention walk may cross plain (non-key) directories looking for the key
# levels: the matrix layout is five floors under the land root; deeper road is content.
_DEPLOY_WORKDIRS_LAYOUT_DEPTH = 6

# The scratch directories this process registered and has not seen moved away yet; the
# atexit/signal cleanup is exactly this set.
_SCRATCH: set = set()
_SIGNALS_INSTALLED = False


def deploy_workdirs_is_tmpfs(path, mounts=None) -> bool:
    """Whether `path` sits on a tmpfs mount (memory-backed, not disk).

    Search: tmpfs detection, is the path on tmpfs, mount type of a path.

    `mounts` is the `/proc/mounts` text; empty — read it now. The longest mountpoint that
    is a prefix of the path wins; unknown mounts answer False.
    """
    if mounts is None:
        try:
            mounts = Path('/proc/mounts').read_text(encoding='utf-8', errors='replace')
        except OSError:
            return False
    target = str(Path(path).resolve())
    best = ''
    fstype = ''
    for line in mounts.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        mountpoint = parts[1]
        if target == mountpoint or target.startswith(mountpoint.rstrip('/') + '/'):
            if len(mountpoint) > len(best):
                best = mountpoint
                fstype = parts[2]
    return fstype == 'tmpfs'


def deploy_workdirs_root(worktree_root='') -> Path:
    """The temp root of the deploy family: `worktree_root`, else a disk-backed per-user root.

    Search: deploy temp root resolution, worktree root override, fake temp root for tests.

    One resolution for all three tools (and for the tests, which pass a `tmp_path` here to
    keep every byte of the machinery off the real /tmp). The default is `/tmp/<user>` when
    `/tmp` is disk; when it is tmpfs the land root moves to `/var/tmp/<user>` — a memory
    mount fills with shmem and a `MemoryMax` scope reads the retained trees as memory. Never a
    folder under the home: the guard of the tests watches the home and stops a write there.
    `CLACOTO_DEPLOY_ROOT` overrides both.
    """
    if worktree_root:
        return Path(worktree_root)
    override = os.environ.get('CLACOTO_DEPLOY_ROOT')
    if override:
        return Path(override)
    tmp_root = Path('/tmp') / getpass.getuser()
    if deploy_workdirs_is_tmpfs(tmp_root):
        return Path('/var/tmp') / getpass.getuser()
    return tmp_root


def deploy_workdirs_land_roots(root) -> list:
    """The `<repo>-land` cache directories directly under `root`, oldest name first.

    Search: repo land directories list, land cache dirs under tmp, land children of a root.
    """
    root = Path(root)
    try:
        return sorted(one for one in root.glob('*-land') if one.is_dir())
    except OSError:
        return []


@contextmanager
def deploy_workdirs_scratch(parent, prefix='scratch-', tool=''):
    """A fresh scratch directory under `parent`, owned by this process, gone when the block ends.

    Search: land scratch self clean, temp dir removed on failure and ctrl-c, atexit cleanup
    temp directory, crashed run scratch leftover.

    The block uses the directory as a staging area and renames it into the cache on the way
    out (`os.replace`); whatever the exit looks like — an exception, a Ctrl-C, a `sys.exit` —
    the directory does not survive it, because the removal sits in the `finally` of this
    context manager and, for the exits that skip unwinding, in `atexit` and the signal
    handlers `deploy_workdirs_claim` installs. A directory the block moved away is a no-op.

    Returns:
        Path: the new scratch, marked with this process's pid and tool name.
    """
    parent = Path(parent)
    parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=prefix, dir=str(parent)))
    deploy_workdirs_claim(tmp, tool)
    try:
        yield tmp
    finally:
        _deploy_workdirs_forget(tmp)


def deploy_workdirs_claim(path, tool='') -> None:
    """Mark `path` as owned by this process, and arm the cleanup for the abnormal exits.

    Search: temp dir owner marker pid, who owns this land directory, signal handler temp
    cleanup, atexit register land scratch.
    """
    _deploy_workdirs_arm_signals()
    _SCRATCH.add(Path(path))
    try:
        (Path(path) / DEPLOY_WORKDIRS_OWNER_FILE).write_text(
            json.dumps({'pid': os.getpid(), 'tool': tool, 'started': time.time()}),
            encoding='utf-8')
    except OSError:
        pass                                 # the cleanup works from the registered set anyway


def deploy_workdirs_cleanup() -> list:
    """Remove every scratch this process still owns; the atexit/signal cleanup entry.

    Search: atexit land cleanup, ctrl-c leaves no temp dirs, SIGTERM scratch cleanup.
    """
    gone = []
    for one in sorted(_SCRATCH):
        if one.exists():
            gone.append(str(one))
        _deploy_workdirs_forget(one)
    return gone


def deploy_workdirs_sweep(root, tool='', apply=True, now=None) -> dict:
    """Drop the stale scratch of crashed runs under every `<repo>-land` tree at `root`.

    Search: next run removes crashed run leftovers, dead owner pid temp sweep, land scratch
    garbage collect.

    A scratch is stale when its owner marker names a pid that no longer lives, or (a scratch
    from before the markers) when it is older than `DEPLOY_WORKDIRS_GRACE_SECONDS` and holds
    no snapshot stamp — a live scratch is never touched. `root` may be the temp root (every
    land tree under it is swept) or one land directory itself.

    A whole tree idle for `DEPLOY_WORKDIRS_IDLE_SECONDS` is stale too: its worktree or repository
    is gone. Only a tree that holds cache keys at its top level is ours to drop.

    Returns:
        dict: `{'dropped', 'kept', 'freed'}` — paths of the removed and the alive scratch; with
        `apply=False` nothing is removed and `dropped` is the dry run.
    """
    now = time.time() if now is None else now
    dropped, kept, freed = [], [], 0
    for land in _deploy_workdirs_land_paths(root):
        if _deploy_workdirs_idle(land, now):
            dropped.append(str(land))
            if apply:
                freed += deploy_workdirs_dir_size(land)
                shutil.rmtree(land, ignore_errors=True)
            continue
        for one in _deploy_workdirs_walk_scratch(land):
            if _deploy_workdirs_stale_scratch(one, now):
                dropped.append(str(one))
                if apply:
                    freed += deploy_workdirs_dir_size(one)
                    shutil.rmtree(one, ignore_errors=True)
            else:
                kept.append(str(one))
    return {'dropped': dropped, 'kept': kept, 'freed': freed}


def deploy_workdirs_retain(land_root, keep=DEPLOY_WORKDIRS_KEEP, apply=True, now=None) -> dict:
    """Keep the newest `keep` version keys per level of one `<repo>-land` tree; drop the rest.

    Search: keep newest land base dirs, drop old base venvs, prune matrix version cache,
    land cache retention per repo.

    The rule of the incident: a base commit used to leave its snapshot and venv forever.
    Here every level whose children look like keys (sha, lock hash, version, `<name>-<sha12>`)
    keeps its newest `keep` by last use — the mtime of the directory and its first two floors,
    so a reused venv reads as used — and everything older is removed whole. A key busy in
    the last `DEPLOY_WORKDIRS_BUSY_SECONDS` stays even over the quota, a venv or a snapshot is
    never entered, and outside the keys the tree is untouched.

    Returns:
        dict: `{'dropped', 'kept', 'freed'}` — paths of the dropped keys and of the keys the
        level kept, newest first; `apply=False` answers the dry run.
    """
    now = time.time() if now is None else now
    report = {'dropped': [], 'kept': [], 'freed': 0}
    for land in _deploy_workdirs_land_paths(land_root):
        _deploy_workdirs_retain_level(land, keep, now, report, apply)
    return report


def deploy_workdirs_start(root, tool='', keep=DEPLOY_WORKDIRS_KEEP) -> dict:
    """What the start of every run does for the temp root: sweep the stale, retain the old.

    Search: run start temp hygiene, next run cleans previous crash, start of run prune land
    cache, deploy workdirs start.

    Failure-soft by contract: hygiene that cannot run (a permission, a vanished root) never
    stops the deploy it decorates — the failure goes into `error` and the run proceeds.
    Both halves cover every land tree of the root, whichever repository runs.

    Returns:
        dict: `{'dropped', 'kept', 'error'}` — the scratch and key paths removed.
    """
    dropped, kept, errors = [], [], []
    try:
        got = deploy_workdirs_sweep(root, tool=tool)
        dropped += got['dropped']
    except OSError as err:
        errors.append(f'sweep: {err}')
    for land in deploy_workdirs_land_roots(root):
        try:
            got = deploy_workdirs_retain(land, keep=keep)
            dropped += got['dropped']
            kept += got['kept']
        except OSError as err:
            errors.append(f'retain {land.name}: {err}')
    return {'dropped': dropped, 'kept': kept, 'error': '; '.join(errors)}


def deploy_workdirs_space(path, min_free_gb=DEPLOY_WORKDIRS_MIN_FREE_GB,
                         probe_bytes=DEPLOY_WORKDIRS_PROBE_BYTES) -> dict:
    """Whether the temp volume behind `path` can still take a heavy step: statvfs plus a probe.

    Search: temp volume free space check, disk quota exceeded write probe, statvfs tmpfs
    quota, before heavy step free space.

    `os.statvfs` answers the volume's own free space; a per-user quota answers only a write,
    so the probe allocates `probe_bytes` and fsyncs them. Either answer short — free below
    `min_free_gb` or a refused write — and `ok` is False with the reason in `error`.
    """
    path = Path(path)
    while not path.exists() and path.parent != path:      # a not-yet-created dir: ask the volume
        path = path.parent                                # under it — statvfs needs a real path
    out = {'ok': True, 'free': None, 'error': ''}
    try:
        info = os.statvfs(str(path))
        free = info.f_bavail * info.f_frsize
        out['free'] = free
        if free < min_free_gb * 1e9:
            out.update(ok=False, error=f'free space {free / 1e9:.1f} GB, '
                                       f'need {min_free_gb:.1f} GB')
    except OSError as err:
        out.update(ok=False, error=f'statvfs: {err}')
    if probe_bytes > 0:
        probe = path / f'.deploy-workdirs-probe-{os.getpid()}'
        try:
            with open(probe, 'wb') as handle:
                payload = bytes(min(probe_bytes, 64 * 1024))
                written = 0
                while written < probe_bytes:
                    handle.write(payload)
                    written += len(payload)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as err:
            names = {errno.ENOSPC: 'no space left on device', errno.EDQUOT: 'disk quota exceeded'}
            out.update(ok=False, error=names.get(err.errno, f'write probe: {err}'))
        finally:
            try:
                probe.unlink(missing_ok=True)
            except OSError:
                pass
    return out


def deploy_workdirs_guard(root, tool='', min_free_gb=DEPLOY_WORKDIRS_MIN_FREE_GB) -> None:
    """Stop before a heavy step when the temp volume is full; silent when it has room.

    Search: temp volume full stop message, refuse heavy step full tmp, disk quota deploy
    guard, run deploy gc message.

    The message names the money: how many gigabytes the deploy directories of this root hold,
    which of them are the biggest, and the exact `--gc` that frees them — plus, in
    parentheses, what the volume itself said.

    Raises:
        RuntimeError: the volume cannot take the step.
    """
    root = Path(root)
    base = root.parent if root.name.endswith('-land') else root
    got = deploy_workdirs_space(root, min_free_gb=min_free_gb)
    if got['ok']:
        return
    # The disk fact: one `machine.disk` row per stopped step, with the numbers the volume
    # itself gave — the Events page reads it as a warn. Repo is the `-land` name.
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        clacoto_journal_append('machine.disk', {
            'repo': root.name.removesuffix('-land'),
            'free_gb': round((got.get('free') or 0) / 1e9, 1),
            'need_gb': min_free_gb}, cwd=str(base))
    except Exception:                              # noqa: BLE001 — the guard answers even if the journal does not
        pass
    sizes = deploy_workdirs_sizes(base)
    top = sorted(sizes['rows'], key=lambda one: one['bytes'], reverse=True)[:3]
    names = ', '.join(one['name'] for one in top) + (
        f' (+{len(sizes["rows"]) - len(top)} more)' if len(sizes['rows']) > len(top) else '')
    raise RuntimeError(
        f'temp volume full: {sizes["bytes"] / 1e9:.1f} GB used by {names or base}; '
        f'run {tool or "deploy"} --gc ({got["error"]})')


def deploy_workdirs_sizes(root) -> dict:
    """What the deploy family occupies under the temp root: one row per directory and log.

    Search: temp root size report, land directories sizes, how big is repo-land, /tmp usage
    by deploy.

    Covers exactly the family's own entries at the top of `root`: `<repo>-land` and
    `<repo>-integrate` directories and `<repo>-integrate-*.log` files. Blocks, not apparent
    sizes — a sparse file is counted as the disk holds it.

    Returns:
        dict: `{'rows': [{'path', 'name', 'kind', 'bytes', 'mtime'}], 'bytes'}` — rows
        biggest first, `bytes` the total.
    """
    root = Path(root)
    inside = root.is_dir() and root.name.endswith('-land')   # listing a land tree itself
    rows = []
    try:
        entries = sorted(root.iterdir())
    except OSError:
        entries = []
    for one in entries:
        kind = ''
        if inside:
            if one.is_dir() and _DEPLOY_WORKDIRS_KEY_NAME.match(one.name):
                kind = 'cache'
        elif one.is_dir() and one.name.endswith('-land'):
            kind = 'land'
        elif one.is_dir() and one.name.endswith('-integrate'):
            kind = 'integrate'
        elif one.is_file() and one.name.endswith('.log') and '-integrate-' in one.name:
            kind = 'log'
        if not kind:
            continue
        try:
            mtime = one.stat().st_mtime
            rows.append({'path': str(one), 'name': one.name, 'kind': kind,
                         'bytes': deploy_workdirs_dir_size(one) if kind != 'log'
                         else one.stat().st_size,
                         'mtime': mtime})
        except OSError:
            continue
    rows.sort(key=lambda one: one['bytes'], reverse=True)
    return {'rows': rows, 'bytes': sum(one['bytes'] for one in rows)}


def deploy_workdirs_dir_size(path) -> int:
    """The disk blocks one directory occupies, in bytes; unreadable entries count as zero.

    Search: directory size bytes, disk usage of a dir, temp dir footprint.
    """
    total = 0
    for here, dirs, files in os.walk(path):
        for name in files:
            spot = os.path.join(here, name)
            try:
                info = os.lstat(spot)
            except OSError:
                continue
            total += max(info.st_size, info.st_blocks * 512)
    return total


def deploy_workdirs_gc(root='', keep=DEPLOY_WORKDIRS_KEEP) -> dict:
    """The full safety-net pass over the temp root: sweep the stale, retain the old, report.

    Search: deploy temp gc, clean land directories, gc size report freed, deploy workdirs gc.

    Same three rules the runs apply themselves, applied across every `<repo>-land` tree of the
    root; the report keeps the operator honest about what the volume holds either way.

    Returns:
        dict: `{'root', 'sweep', 'retained', 'sizes', 'freed', 'error'}` — the paths removed,
        the keys kept, the size report of what remains, the bytes freed.
    """
    root = deploy_workdirs_root(root)
    out = {'root': str(root), 'sweep': {'dropped': [], 'kept': [], 'freed': 0},
           'retained': {'dropped': [], 'kept': [], 'freed': 0},
           'sizes': {'rows': [], 'bytes': 0}, 'freed': 0, 'error': ''}
    try:
        out['sweep'] = deploy_workdirs_sweep(root)
        for land in _deploy_workdirs_land_paths(root):
            got = deploy_workdirs_retain(land, keep=keep)
            out['retained']['dropped'] += got['dropped']
            out['retained']['kept'] += got['kept']
            out['retained']['freed'] += got['freed']
    except OSError as err:
        out['error'] = str(err)
    out['freed'] = out['sweep'].get('freed', 0) + out['retained'].get('freed', 0)
    out['sizes'] = deploy_workdirs_sizes(root)
    return out


def deploy_workdirs_format(report: dict) -> str:
    """The gc/size report as text rows: bytes, name, kind — plus the sweep lines.

    Search: temp size report rows, gc report text, human readable temp usage.
    """
    lines = [f'temp root: {report["root"]}']
    for one in report['sizes']['rows']:
        lines.append(f'{one["bytes"] / 1e9:>8.2f} GB  {one["kind"]:<9} {one["name"]}')
    lines.append(f'{"":>8}    total {report["sizes"]["bytes"] / 1e9:.2f} GB in the deploy dirs')
    for label, half in (('scratch', report['sweep']), ('retention', report['retained'])):
        if half['dropped']:
            lines.append(f'{label}: dropped {len(half["dropped"])} — '
                         + '; '.join(Path(one).name for one in half['dropped'][:8])
                         + (' …' if len(half['dropped']) > 8 else ''))
        else:
            lines.append(f'{label}: nothing stale to drop')
    lines.append(f'freed {report["freed"] / 1e9:.2f} GB')
    if report['error']:
        lines.append(f'error: {report["error"]}')
    return '\n'.join(lines)


def deploy_workdirs_main(argv=None) -> int:
    """The public CLI: `cct deploy_.deploy_workdirs [<root>] [--gc] [--keep N]`.

    Search: temp root size report command line, deploy workdirs gc cli, land dirs --gc.
    """
    ap = argparse.ArgumentParser(
        prog='deploy_workdirs',
        description='Report and clean the deploy family\'s temp directories.')
    ap.add_argument('root', nargs='?', default='',
                    help='the temp root to inspect (default /tmp/<user>)')
    ap.add_argument('--gc', action='store_true',
                    help='apply the sweep and the retention before reporting; without it, a '
                         'size report only and nothing is removed')
    ap.add_argument('--keep', type=int, default=DEPLOY_WORKDIRS_KEEP,
                    help='version keys kept per level (default %(default)s)')
    ns = ap.parse_args(argv)
    print(deploy_workdirs_format(
        deploy_workdirs_gc(ns.root, keep=ns.keep) if ns.gc
        else {'root': str(deploy_workdirs_root(ns.root)),
              'sweep': {'dropped': [], 'kept': []}, 'retained': {'dropped': [], 'kept': []},
              'sizes': deploy_workdirs_sizes(deploy_workdirs_root(ns.root)), 'freed': 0,
              'error': ''}))
    return 0


# ----------------------------------------------------------------- private

def _deploy_workdirs_forget(path: Path) -> None:
    """Remove one registered scratch if it still stands, and unregister it."""
    _SCRATCH.discard(path)
    shutil.rmtree(path, ignore_errors=True)


def _deploy_workdirs_arm_signals() -> None:
    """Once per process: clean the owned scratch before dying from SIGTERM/SIGHUP.

    atexit already covers the orderly exits (return, exception, Ctrl-C unwinding); a signal
    that kills without unwinding would skip it, so the default handlers are replaced — only
    while they are still the defaults, never over a caller's own handler.
    """
    global _SIGNALS_INSTALLED
    if _SIGNALS_INSTALLED:
        return
    _SIGNALS_INSTALLED = True
    atexit.register(deploy_workdirs_cleanup)
    for signum in (getattr(signal, 'SIGTERM', None), getattr(signal, 'SIGHUP', None)):
        if signum is None:
            continue
        try:
            if signal.getsignal(signum) is signal.SIG_DFL:
                signal.signal(signum, _deploy_workdirs_dying)
        except (OSError, ValueError):           # a non-main thread cannot install handlers
            pass


def _deploy_workdirs_dying(signum, frame) -> None:
    """The signal handler: clean up, then die the death the signal asked for."""
    deploy_workdirs_cleanup()
    try:
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)
    except (OSError, ValueError):
        pass


def _deploy_workdirs_land_paths(root) -> list:
    """The land trees to act on: `root` itself when it is one, else the trees under it."""
    root = Path(root)
    if root.name.endswith('-land'):
        return [root] if root.is_dir() else []
    return deploy_workdirs_land_roots(root)


def _deploy_workdirs_walk_scratch(land: Path) -> list:
    """The scratch-shaped directories inside one land tree (never inside a venv)."""
    found = []
    for here, dirs, _files in os.walk(land):
        keep = []
        for name in dirs:
            spot = Path(here) / name
            if _DEPLOY_WORKDIRS_SCRATCH.match(name):
                found.append(spot)
            elif name not in _DEPLOY_WORKDIRS_LEAVES and not _deploy_workdirs_is_snapshot(spot):
                keep.append(name)
        dirs[:] = keep
    return found


def _deploy_workdirs_stale_scratch(path: Path, now: float) -> bool:
    """A scratch is stale when its owner died, or — without a marker — it outlived the grace."""
    owner = _deploy_workdirs_owner(path)
    if owner is not None:
        return not _deploy_workdirs_alive(owner.get('pid'), owner.get('started'))
    if any((path / one).exists() for one in _DEPLOY_WORKDIRS_STAMPS):
        return False                            # an older-era finished snapshot: a cache, not a scratch
    try:
        return path.stat().st_mtime < now - DEPLOY_WORKDIRS_GRACE_SECONDS
    except OSError:
        return False


def _deploy_workdirs_owner(path: Path):
    """The owner marker of a scratch as a dict; None when absent or unreadable."""
    try:
        raw = json.loads((path / DEPLOY_WORKDIRS_OWNER_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def _deploy_workdirs_alive(pid, started=None, proc_root='/proc') -> bool:
    """Whether a pid still lives: /proc answers, and pid reuse answers through its start.

    A proc entry that is not there means the process is gone. When it is there, a marker
    written by an OLDER holder of a recycled pid is caught by comparing the process's own
    start time with the marker's; unknowable cases (no /proc, a container) answer alive —
    the sweep would rather leave one stale directory for the next pass than cut the ground
    from under a live run.
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return True
    if pid <= 0 or pid == os.getpid():
        return True
    proc = Path(proc_root) / str(pid)
    if not proc.is_dir():
        return False
    birth = _deploy_workdirs_boot_time(proc_root)
    if birth is None or started is None:
        return True
    try:
        fields = (proc / 'stat').read_text(encoding='utf-8').rsplit(') ', 1)[-1].split()
        starttime = int(fields[19]) / os.sysconf('SC_CLK_TCK') + birth
    except (OSError, ValueError, IndexError):
        return True
    # A holder that started AFTER the marker was written is a different process wearing
    # the recycled pid.
    return starttime <= float(started) + 2.0


def _deploy_workdirs_boot_time(proc_root='/proc'):
    """The machine's boot instant, seconds since the epoch; None when unknowable."""
    try:
        for line in (Path(proc_root) / 'stat').read_text(encoding='utf-8').splitlines():
            if line.startswith('btime'):
                return float(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def _deploy_workdirs_is_snapshot(path: Path) -> bool:
    """Whether a directory is a finished snapshot (it carries one of the rename stamps)."""
    return any((path / one).is_file() for one in _DEPLOY_WORKDIRS_STAMPS)


def _deploy_workdirs_last_used(path: Path, now: float) -> float:
    """When a cache key last mattered: the newest mtime of the key and its first two floors.

    A reused venv rewrites nothing, so its creation time would go stale while the key is the
    current one; the floors around it (the `.pth` write, the pins marker, the venv itself)
    carry the real use, and `venv/bin/python` stands in for the venv directory itself.
    """
    best = 0.0
    seen = 0
    try:
        entries = sorted(path.iterdir())
    except OSError:
        return 0.0
    for one in entries:
        try:
            if one.is_dir():
                if one.name in _DEPLOY_WORKDIRS_LEAVES or _deploy_workdirs_is_snapshot(one):
                    best = max(best, one.stat().st_mtime)
                    inner = one / 'bin' / 'python'
                    if inner.exists():
                        best = max(best, inner.stat().st_mtime)
                    seen += 1
                    continue
                best = max(best, one.stat().st_mtime)
                for deeper in one.iterdir():
                    best = max(best, deeper.stat().st_mtime)
                    if deeper.is_dir() and deeper.name == 'venv':
                        inner = deeper / 'bin' / 'python'
                        if inner.exists():
                            best = max(best, inner.stat().st_mtime)
            else:
                best = max(best, one.stat().st_mtime)
        except OSError:
            continue
        seen += 1
    if not seen:
        try:
            best = path.stat().st_mtime
        except OSError:
            pass
    return best


def _deploy_workdirs_retain_level(parent: Path, keep: int, now: float, report: dict,
                                 apply: bool, depth: int = 0) -> None:
    """One level of the tree: newest `keep` keys stay, older unprotected ones go, then deeper.

    Keys are retained against their siblings; a directory that is not a key (the matrix
    layout dirs, a dist name, a branch name) is only road to a deeper key level, so the walk
    crosses it while the depth lasts — but never into a venv, a snapshot, or an extracted
    source `tree`, which hold no keys worth the price of the walk.
    """
    try:
        every = [one for one in parent.iterdir() if one.is_dir()]
    except OSError:
        return
    children = [one for one in every if _DEPLOY_WORKDIRS_KEY_NAME.match(one.name)]
    children.sort(key=lambda one: _deploy_workdirs_last_used(one, now), reverse=True)
    keepers, dropped = [], []
    for index, one in enumerate(children):
        if index < max(1, keep):
            keepers.append(one)
            continue
        if _deploy_workdirs_busy(one, now):
            keepers.append(one)
            continue
        owner = _deploy_workdirs_owner(one)
        if owner is not None and _deploy_workdirs_alive(owner.get('pid'), owner.get('started')):
            keepers.append(one)
            continue
        dropped.append(one)
    for one in dropped:
        report['dropped'].append(str(one))
        if apply:
            report['freed'] += deploy_workdirs_dir_size(one)
            shutil.rmtree(one, ignore_errors=True)
    report['kept'] += [str(one) for one in keepers]
    if depth >= _DEPLOY_WORKDIRS_LAYOUT_DEPTH:
        return
    for one in every:
        if one in dropped or one.name in _DEPLOY_WORKDIRS_LEAVES or one.name == 'tree':
            continue
        if _deploy_workdirs_is_snapshot(one) or (one / 'pyvenv.cfg').exists():
            continue
        _deploy_workdirs_retain_level(one, keep, now, report, apply, depth + 1)


def _deploy_workdirs_idle(land: Path, now: float) -> bool:
    """Whether a tree of this family was last used longer ago than the idle limit.

    The mtime of the tree itself counts: the space probe of every run writes into it, so a tree
    whose cached venv is old but reused never reads as idle.
    """
    try:
        touched = land.stat().st_mtime
        keys = [one for one in land.iterdir()
                if one.is_dir() and _DEPLOY_WORKDIRS_KEY_NAME.match(one.name)]
    except OSError:
        return False
    if not keys:
        return False
    used = max([touched] + [_deploy_workdirs_last_used(one, now) for one in [land, *keys]])
    return now - used > DEPLOY_WORKDIRS_IDLE_SECONDS


def _deploy_workdirs_busy(path: Path, now: float) -> bool:
    """Whether a key was used inside the busy window (a parallel run may hold it open)."""
    used = _deploy_workdirs_last_used(path, now)
    return bool(used) and now - used < DEPLOY_WORKDIRS_BUSY_SECONDS


atexit.register(deploy_workdirs_cleanup)
