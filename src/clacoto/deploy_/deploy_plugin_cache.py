"""
Old plugin versions under the Claude home's plugin cache: keep the installed one and the newest
two others, drop the rest — dry-run by default, `--apply` removes, the housekeeping half runs
itself once a day from the integrate gc.

The Claude Code plugin install keeps a checkout per version, and nothing ever pruned them: one
plugin's cache grew to 64 copies and 1.1 GB. The directory is named by the manifest version when
the plugin declares one (a semver like `0.1.1`) and by the commit sha otherwise — so two lands
without a version bump SHARE one directory name (it is updated in place). The sweep therefore
never reads the directory name as a unique commit: it protects the installed `installPath` and
judges freshness by the directory's mtime, which moves on every land regardless of the name. Two
halves:

- `deploy_plugin_cache_sweep()` is the tool: it walks `<home>/plugins/cache/<market>/<plugin>/`,
  and per plugin keeps the version the registry names as installed, the versions touched within
   twenty-four hours (a running process may be in one), and the `keep` newest of the rest — the
  others it reports (and, with `apply`, removes). Read-only unless `apply` says otherwise.
- `deploy_plugin_cache_housekeep()` is the automatic half: the sweep with `apply`, at most once
  per throttle window, remembered by a marker under the user's cache dir; `deploy_integrate --gc`
  (and a successful `--land`, which ends in the same gc) calls it and folds the counts into its
  gc row. Failure-soft there: cleaning must never break an integration.

The registry is the same `installed_plugins.json` the plugin consistency check reads, through
`deploy_plugin_registry_file` — one reader for both halves. A registry that exists but does not
parse stops the sweep from removing anything: with the installed version unknown, the protection
the card promises cannot be honoured.

Search: plugin cache cleanup, delete old plugin versions, keep installed plus newest two,
installed_plugins.json protection, fresh versions twenty-four hours, dry run apply flag,
daily throttled housekeeping from integrate gc, orphan plugin versions.
Documentation: deploy_integrate
"""
import json
import os
import shutil
import time
from pathlib import Path

from clacoto.deploy_.deploy_plugin import deploy_plugin_registry_file

# How many versions beyond the installed one stay by default: the newest of the rest.
DEPLOY_PLUGIN_CACHE_KEEP_OTHERS = 2

# A version touched more recently than this is never removed — a running process may be in it.
DEPLOY_PLUGIN_CACHE_FRESH_HOURS = 24.0

# The automatic half runs at most once per window; the marker under the cache dir remembers when.
DEPLOY_PLUGIN_CACHE_THROTTLE_HOURS = 24.0


def deploy_plugin_cache_sweep(claude_home=None, apply=False, keep=DEPLOY_PLUGIN_CACHE_KEEP_OTHERS,
                              fresh_hours=DEPLOY_PLUGIN_CACHE_FRESH_HOURS, now=None, proc_root=None):
    """Report (and, with `apply`, remove) the old plugin versions under `<home>/plugins/cache/`.

    Search: plugin cache sweep dry run, delete old plugin versions apply, keep installed plus newest.

    `claude_home` is the Claude home; `None` — `CLAUDE_CONFIG_DIR`, else `~/.claude`. Per plugin
    directory the survivors are the versions the registry lists as installed, the versions whose
    newest touch is younger than `fresh_hours` (a running process may be inside one — the
    directories a live process stands in count too, read off `proc_root`), and the `keep` newest
    of the rest; every other version directory is dropped. Default is dry: nothing is deleted
    until `apply`. Returns the report dict: `home`, `cache`, per-plugin `rows`, the `dropped`
    paths with their `bytes`, the counters and the `notes`.
    """
    now = time.time() if now is None else now
    home = Path(claude_home) if claude_home else _deploy_plugin_cache_home()
    cache = home / 'plugins' / 'cache'
    report = {'home': str(home), 'cache': str(cache), 'applied': bool(apply), 'rows': [],
              'dropped': [], 'bytes': 0, 'plugins': 0, 'versions': 0, 'kept': 0, 'notes': []}
    if not cache.is_dir():
        report['notes'].append(f'no plugin cache under {home} — nothing to sweep')
        return report

    protected, note = deploy_plugin_cache_installed_paths(home)
    if note:
        report['notes'].append(note)
    if protected is None:
        return report                       # a registry that does not parse: nothing is protected
    in_use = _deploy_plugin_cache_processes(proc_root)

    for market in sorted(p for p in cache.iterdir() if p.is_dir()):
        for plugin in sorted(p for p in market.iterdir() if p.is_dir()):
            versions = [one for one in plugin.iterdir() if one.is_dir()]
            if not versions:
                continue
            report['plugins'] += 1
            report['versions'] += len(versions)
            rest, doomed = [], []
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
            gone = []
            for one in doomed:
                size = _deploy_plugin_cache_size(one)  # measured before a possible delete
                if apply:
                    try:
                        shutil.rmtree(one)
                    except OSError as err:
                        report['notes'].append(f'{one}: {err}')
                        continue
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
    version is then unknown and the sweep must remove nothing. A missing registry is
    `({set()}, note)`: nothing is installed, the keep rule alone decides.
    """
    registry = deploy_plugin_registry_file(home)
    if registry is None:
        return set(), f'no installed_plugins.json under {home} — no version is registry-protected'
    try:
        with open(registry, encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError) as err:
        return None, f'{registry}: {err} — the sweep removes nothing while installed paths are unknown'
    plugins = data.get('plugins') if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        return None, f'{registry} has no `plugins` table — the sweep removes nothing'
    paths = set()
    for entries in plugins.values():
        for entry in entries if isinstance(entries, list) else []:
            install = str(entry.get('installPath') or '').strip() if isinstance(entry, dict) else ''
            if install:
                paths.add(Path(install).resolve())
    return paths, ''


def deploy_plugin_cache_housekeep(now=None, marker=None, claude_home=None, apply=True, proc_root=None):
    """The automatic half: the sweep, at most once per throttle window; failure-soft by contract.

    Search: daily plugin cache housekeeping, throttled sweep marker file, gc cache cleanup row.

    The marker (default `~/.cache/clacoto/plugin_cache_gc.json`) remembers the last attempt —
    written even when the cache was empty, so the next gc does not re-walk nothing. The caller
    wraps it failure-soft: housekeeping must never break the run that calls it. Returns
    `{'ran', 'reason', 'report'}`.
    """
    now = time.time() if now is None else now
    marker = Path(marker) if marker else Path.home() / '.cache' / 'clacoto' / 'plugin_cache_gc.json'
    last = 0.0
    try:
        with open(marker, encoding='utf-8') as handle:
            last = float(json.load(handle).get('last_run', 0) or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    if now - last < DEPLOY_PLUGIN_CACHE_THROTTLE_HOURS * 3600:
        return {'ran': False, 'reason': f'last run {int((now - last) / 3600)} h ago', 'report': None}
    report = deploy_plugin_cache_sweep(claude_home=claude_home, apply=apply, proc_root=proc_root,
                                       now=now)
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        with open(marker, 'w', encoding='utf-8') as handle:
            json.dump({'last_run': now, 'dropped': len(report['dropped']),
                       'bytes': report['bytes']}, handle)
    except OSError:
        pass                                # a marker that cannot be written costs one extra sweep
    return {'ran': True, 'reason': '', 'report': report}


def _deploy_plugin_cache_home():
    """The Claude home: `CLAUDE_CONFIG_DIR` when set, else `~/.claude` — the reader's own rule."""
    return Path(os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))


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
                     + (f', dropping {row["dropped"]} ({row["bytes"] / 1048576:.1f} MiB)'
                        if row['dropped'] else ', nothing to drop'))
    action = 'removed' if report.get('applied') else 'would remove'
    lines.append(f'  total: {report["plugins"]} plugin(s), {report["versions"]} version(s), '
                 f'{action} {len(report["dropped"])} ({report["bytes"] / 1048576:.1f} MiB)')
    lines += [f'  note: {one}' for one in report['notes']]
    return '\n'.join(lines)


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        prog='deploy_plugin_cache',
        description='Clean old plugin versions under the Claude plugin cache; dry run by default.')
    ap.add_argument('--home', default='', help='the Claude home; default — CLAUDE_CONFIG_DIR or ~/.claude')
    ap.add_argument('--apply', action='store_true', help='remove the reported versions (default: report only)')
    ap.add_argument('--keep', type=int, default=DEPLOY_PLUGIN_CACHE_KEEP_OTHERS,
                    help='how many versions beyond the installed one stay')
    ap.add_argument('--fresh-hours', type=float, default=DEPLOY_PLUGIN_CACHE_FRESH_HOURS,
                    help='a version touched more recently than this is never removed')
    ns = ap.parse_args()
    print(_deploy_plugin_cache_format(deploy_plugin_cache_sweep(
        claude_home=ns.home or None, apply=ns.apply, keep=ns.keep, fresh_hours=ns.fresh_hours)))
