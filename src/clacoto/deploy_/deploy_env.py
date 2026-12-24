"""List the versioned plugin environments and move old ones to the trash by a person's command.

Search: list plugin environments, old release environments, move old environments to trash,
keep current previous newest two, live process uses environment, remove old plugin venv.
Documentation: deploy_env

`deploy_env_sweep` is the tool. Without `--apply` it only reports every directory under
`<data>/venvs/` with its version, state, size and date. With `--apply` it moves the old
environments to the desktop trash, never current, previous, the two newest older listed
environments or one a live process uses. A directory without a release list is listed as
`unknown` and moves only when it is named on the command line. A build lock held, an unreadable
current link or an unavailable process table moves nothing. The move is shared with the plugin
cache (`deploy_trash`) and keeps the freedesktop restore information.
"""
import argparse
import json
import os
import time
from pathlib import Path

try:
    from claude_plugin import claude_plugin_venv
except ImportError:                                  # a checkout without the scripts floor on sys.path
    import sys
    from clacoto_tools.config_.config_root import config_root_layer_checkout
    _checkout = config_root_layer_checkout(__file__)
    _scripts = _checkout / 'scripts' if _checkout else None
    if _scripts is not None and _scripts.is_dir() and str(_scripts) not in sys.path:
        sys.path.insert(0, str(_scripts))
    from claude_plugin import claude_plugin_venv
from clacoto.deploy_.deploy_ship_release import _ship_data_dir
from clacoto.deploy_.deploy_trash import deploy_trash_move, deploy_trash_prepare


def deploy_env_sweep(data_dir='', claude_home=None, apply=False, names=(), now=None,
                     trash_dir=None) -> dict:
    """Report every versioned environment, and with `apply` move the old ones to the trash.

    Search: list old plugin environments, move old environments apply, keep current previous
    newest two, unknown environment named move, never move live environment.

    Current is the target of `venvs/current`; previous is the current release list's
    `previous`; a live environment is one named by a process in the live process table. The
    two newest older complete release generations stay. A directory without a release list is
    `unknown` and moves only when its name is passed in `names`. With `names`, only those
    environments are considered; without them `apply` chooses the old ones. Right before each
    move the process table is read again, and a generation that became live stays. `trash_dir`
    names a freedesktop Trash directory for tests or a custom desktop; `None` uses the desktop
    trash. Nothing moves when the current link is unreadable, the process table is unavailable
    or the build lock is held.
    """
    now = time.time() if now is None else now
    data = Path(_ship_data_dir(data_dir, claude_home))
    venvs = data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_VENVS_DIR
    report = {'data_dir': str(data), 'venvs': str(venvs), 'applied': bool(apply), 'rows': [],
              'old': [], 'would_move': [], 'moved': [], 'bytes': 0, 'error': '', 'trash': '',
              'notes': []}
    if not venvs.is_dir():
        report['notes'].append(f'no versioned environments under {venvs}')
        return report
    current = ''
    try:
        current = Path(os.readlink(venvs / claude_plugin_venv.CLAUDE_PLUGIN_VENV_CURRENT_LINK)).name
    except OSError:
        report['error'] = 'current link is unreadable; moving nothing'
    previous = _deploy_env_previous(data, venvs)
    lock = claude_plugin_venv._venv_lock_file(data)
    lock_busy = claude_plugin_venv._venv_lock_busy(lock)
    if lock_busy:
        report['error'] = 'another plugin venv build holds the build lock; moving nothing'
    live = claude_plugin_venv._venv_live_generations(data)
    if live is None:
        report['error'] = 'live process table is unavailable; moving nothing'
    try:
        entries = sorted(venvs.iterdir(), key=lambda one: one.name)
    except OSError as bad:
        report['error'] = f'cannot list environments: {bad}'
        return report
    rows = []
    listed = []
    for entry in entries:
        if entry.name == claude_plugin_venv.CLAUDE_PLUGIN_VENV_CURRENT_LINK:
            continue
        try:
            if entry.is_symlink() or not entry.is_dir():
                continue
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        stamp = claude_plugin_venv._venv_release_stamp(entry)
        version = (stamp.split('@', 1)[0] if stamp and '@' in stamp else
                   entry.name.split('@', 1)[0])
        row = {'name': entry.name, 'path': str(entry), 'version': version,
               'state': 'unknown', 'bytes': claude_plugin_venv._venv_directory_size(entry),
               'mtime': mtime, 'date': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mtime)),
               'listed': bool(stamp), 'stamp': stamp, 'move': False, 'moved': False}
        rows.append(row)
        if stamp and entry.name != current and (live is None or entry.name not in live):
            listed.append((mtime, row))
    listed.sort(key=lambda one: (-one[0], one[1]['name']))
    newest_old = {row['name'] for _mtime, row in listed[:2]}
    want_names = [str(one) for one in names if str(one)]
    if want_names:
        missing = [name for name in want_names if not any(row['name'] == name for row in rows)]
        for name in missing:
            report['notes'].append(f'no environment named {name}')
        rows = [row for row in rows if row['name'] in want_names]
    previous_names = {str(previous)} if previous else set()
    if previous:
        previous_names.add(claude_plugin_venv._venv_dir_name(str(previous)))
    previous_stamp = str(previous) if '@' in str(previous) else ''
    for row in rows:
        name = row['name']
        if name == current:
            row['state'] = 'current'
        elif name in previous_names or (previous_stamp and row['stamp'] == previous_stamp):
            row['state'] = 'previous'
        elif live is not None and name in live:
            row['state'] = 'used by a process'
        elif not row['listed']:
            row['state'] = 'unknown'
        else:
            row['state'] = 'old'
        row['protected'] = (row['state'] in ('current', 'previous', 'used by a process')
                            or (name in newest_old and not want_names))
        if row['state'] == 'old':
            report['old'].append(name)
    if want_names:
        candidates = [row for row in rows
                      if not row['protected'] and (row['state'] == 'old' or
                                                   row['state'] == 'unknown')]
    else:
        candidates = [row for row in rows
                      if row['state'] == 'old' and not row['protected']]
    report['would_move'] = [row['name'] for row in candidates]
    report['bytes'] = sum(row['bytes'] for row in candidates)
    if report['error']:
        report['would_move'] = []
        report['bytes'] = 0
        report['rows'] = rows
        return report
    if not apply:
        for row in candidates:
            row['move'] = True
        report['rows'] = rows
        return report
    if not candidates:
        report['rows'] = rows
        return report
    if not claude_plugin_venv._venv_lock_acquire(lock, 0):
        report['error'] = 'another plugin venv build holds the build lock; moving nothing'
        report['rows'] = rows
        return report
    try:
        try:
            trash, use_gio = deploy_trash_prepare(trash_dir, Path(candidates[0]['path']))
        except OSError as bad:
            report['error'] = str(bad)
            report['notes'].append(f'no trash available: {bad}')
            report['rows'] = rows
            return report
        report['trash'] = str(trash)
        for row in candidates:
            live_now = claude_plugin_venv._venv_live_generations(data)
            if live_now is None:
                report['error'] = 'live process table is unavailable; stopping the moves'
                break
            if row['name'] in live_now:
                row['state'] = 'used by a process'
                row['protected'] = True
                report['notes'].append(f'{row["name"]} became live; left in place')
                continue
            if not Path(row['path']).is_dir():
                report['notes'].append(f'{row["name"]} is already gone')
                continue
            if deploy_trash_move(Path(row['path']), trash, use_gio, now):
                row['move'] = True
                row['moved'] = True
                report['moved'].append(row['name'])
            else:
                report['notes'].append(f'cannot move {row["name"]} to the trash')
        report['rows'] = rows
        return report
    finally:
        claude_plugin_venv._venv_lock_release(lock)


def deploy_env_format(report: dict) -> str:
    """The terminal report: every environment with version, state, size and date, then totals.

    Search: environments report table, old environment command line, trash move summary.
    """
    lines = [f'plugin environments: {report.get("venvs", "")}']
    for row in report.get('rows') or []:
        size = row.get('bytes', 0) / 1048576
        action = ' (move)' if row.get('move') and not report.get('applied') else ''
        moved = ' (moved)' if row.get('moved') else ''
        lines.append(
            f'  {row["name"]}: version {row["version"]}, {row["state"]}, '
            f'{size:.1f} MiB, {row["date"]}{action}{moved}')
    if report.get('error'):
        lines.append(f'  fault: {report["error"]}')
    action = 'moved to the trash' if report.get('applied') else 'would move to the trash'
    lines.append(f'  total: {len(report.get("rows") or [])} environment(s), '
                 f'{action} {len(report.get("would_move") or [])} '
                 f'({report.get("bytes", 0) / 1048576:.1f} MiB)')
    if report.get('old') and not report.get('error'):
        lines.append(f'  to move the old ones: {claude_plugin_venv.CLAUDE_PLUGIN_VENV_OLD_COMMAND}')
    lines += [f'  note: {one}' for one in report.get('notes') or []]
    return '\n'.join(lines)


def _deploy_env_previous(data: Path, venvs: Path) -> str:
    """The previous generation named by the current release list, or ''."""
    stamp = claude_plugin_venv._venv_release_active_stamp(data)
    paths = []
    if stamp:
        paths.append(data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASES_DIR / f'{stamp}.json')
    current = venvs / claude_plugin_venv.CLAUDE_PLUGIN_VENV_CURRENT_LINK
    paths.append(current / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE)
    for path in paths:
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict) and str(payload.get('previous') or '').strip():
            return str(payload['previous']).strip()
    return ''


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog='deploy_env',
        description='List versioned plugin environments; --apply moves old ones to the trash.')
    ap.add_argument('names', nargs='*', help='environment names to consider; unknown ones move only when named')
    ap.add_argument('--data-dir', default='', help='the plugin data directory; default — the core plugin folder')
    ap.add_argument('--claude-home', default='', help='the Claude home; default — CLAUDE_CONFIG_DIR or ~/.claude')
    ap.add_argument('--apply', action='store_true',
                    help='move the reported old environments to the trash (default: report only)')
    ap.add_argument('--trash-dir', default='',
                    help='the freedesktop Trash directory to use; default — the desktop trash')
    ns = ap.parse_args(argv)
    report = deploy_env_sweep(data_dir=ns.data_dir, claude_home=ns.claude_home or None,
                              apply=ns.apply, names=ns.names, trash_dir=ns.trash_dir or None)
    print(deploy_env_format(report))
    return 1 if report.get('error') else 0


if __name__ == '__main__':
    raise SystemExit(_main())
