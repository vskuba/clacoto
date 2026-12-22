"""Read-only ship state: `--status` and the machine release audit.
Search: ship status, is the land pushed, installed plugin version, service running,
read-only release audit, machine release lint.
Documentation: deploy_ship
`deploy_ship_audit_status` reads git, the plugin registry and the declared services;
`deploy_ship_audit` delegates the release rules to `deploy_lint(machine=True)`.
Both are read-only and never lock, log, write, install, restart or push.
"""
from pathlib import Path

from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.deploy_.deploy_plugin import (
    deploy_plugin_identity,
    deploy_plugin_installed_info,
)
from clacoto.deploy_.deploy_integrate import (
    deploy_integrate_shared_commits_ahead,
    deploy_integrate_shared_remote_state,
)
from clacoto.deploy_.deploy_ship_release import (
    DEPLOY_SHIP_RELEASE_DIR,
    _ship_current_release,
    _ship_data_dir,
)
from clacoto.deploy_.deploy_ship_pins import _ship_pin_scan
from clacoto.deploy_.deploy_ship_switch import _ship_current_python
from clacoto_tools.config_.config_root import config_root_git, config_root_main_root
from clacoto_tools.git_.git_ref import git_ref_default_branch, git_ref_rev_parse
from clacoto_tools.systemd_.systemd_service_record import systemd_service_record_discover
from clacoto_tools.systemd_.systemd_status import systemd_status_get


def deploy_ship_audit_status(repo, claude_home=None, data_dir='') -> dict:
    """What is landed, pushed, installed, running and released for one repository.

    Search: ship status, is the land pushed, installed plugin version, service running, pinned
    consumer versions, deploy ship --status, current release list.
    """
    out = {
        'ok': False,
        'repo': '',
        'main': '',
        'default': '',
        'head': '',
        'landed': {},
        'pushed': {},
        'installed': {},
        'running': {},
        'pinned': [],
        'release': {},
        'data_dir': '',
        'error': '',
    }
    try:
        main = config_root_main_root(Path(repo).resolve())
        if not config_root_git(main, 'rev-parse', '--git-dir'):
            raise RuntimeError(f'{main} is not a git repository')
        default = git_ref_default_branch(main)
        head = git_ref_rev_parse(main, default)
        data = _ship_data_dir(data_dir, claude_home)
        out.update(
            ok=True,
            repo=main.name,
            main=str(main),
            default=default,
            head=head,
            data_dir=str(data),
        )
        remote, _url, remote_sha, remote_error = deploy_integrate_shared_remote_state(main, default)
        ahead = deploy_integrate_shared_commits_ahead(main, remote_sha, head) if remote_sha else None
        out.update(
            landed={'branch': default, 'sha': head, 'ahead_of_remote': ahead},
            pushed={
                'remote': remote,
                'sha': remote_sha,
                'in_sync': bool(remote_sha) and remote_sha == head,
                'error': remote_error,
            },
            installed=_ship_installed_state(main, head, claude_home),
            running=_ship_running_state(main, data),
            pinned=_ship_pin_scan(main, head),
        )
        current = _ship_current_release(data)
        out['release'] = ({
            'stamp': current.get('stamp', ''),
            'result': current.get('result') or '',
            'reason': current.get('reason', ''),
            'path': str(data / DEPLOY_SHIP_RELEASE_DIR / f'{current.get("stamp", "")}.json'),
            'packages': current.get('packages') or [],
            'journal': current.get('journal') or [],
        } if current else {
            'stamp': '',
            'result': 'none',
            'path': '',
            'packages': [],
            'journal': [],
        })
    except Exception as bad:                         # noqa: BLE001 — status reports the reason
        out.update(ok=False, error=str(bad) or type(bad).__name__)
    return out


def deploy_ship_audit(repo='', data_dir='', claude_home=None) -> dict:
    """Read-only machine release audit, delegated to `deploy_lint(machine=True)`.

    Search: release rules audit, section 9 check, machine release lint, read-only release audit.
    """
    res = deploy_lint(machine=True, data_dir=data_dir, claude_home=claude_home)
    if repo:
        res['repo'] = str(Path(repo).resolve())
    return res


def _ship_installed_state(main, head, claude_home):
    identity = deploy_plugin_identity(main)
    if not identity['plugin_repo']:
        return {'plugin': False, 'current': True, 'detail': 'not a plugin repo'}
    info = deploy_plugin_installed_info(main, claude_home)
    current = False
    if info['installed']:
        current = (info['commit'] == head if info['commit']
                   else info['version'] == identity['version'] if info['version'] else False)
    return {
        'plugin': True,
        'key': identity['key'],
        'installed': info['installed'],
        'commit': info['commit'],
        'version': info['version'],
        'path': info['path'],
        'manifest_version': identity['version'],
        'target_commit': head,
        'current': current,
        'error': info['error'],
    }


def _ship_service_records():
    try:
        got = systemd_service_record_discover()
    except Exception as bad:                         # noqa: BLE001 — audit reports, never crashes
        return [], f'{type(bad).__name__}: {bad}'
    if not isinstance(got, dict):
        return [], 'service record discovery returned no table'
    records = [one for one in got.get('records') or [] if hasattr(one, 'name')]
    errors = got.get('errors') or []
    if errors:
        bits = [
            f'{one.get("package", "?")}: {one.get("reason", "?")}'
            for one in errors if isinstance(one, dict)
        ]
        return records, 'service records cannot be read: ' + '; '.join(bits or ['unknown error'])
    return records, ''


def _ship_running_state(main, data_dir=None):
    records, record_error = _ship_service_records()
    units = []
    for one in records:
        unit = f'{one.name}.service'
        try:
            got = systemd_status_get(unit, user=True)
        except Exception as bad:                     # noqa: BLE001 — a status probe never crashes
            got = {'state': 'unknown', 'error': str(bad)}
        units.append({
            'unit': unit,
            'user': True,
            'may_restart': bool(one.may_restart),
            'state': got.get('state', 'unknown'),
            'pid': got.get('pid', 0),
            'error': got.get('error', ''),
        })
    out = {'units': units, 'interpreter': _ship_current_python(data_dir) if data_dir else ''}
    if record_error:
        out['error'] = record_error
    return out


def _ship_status_format(res):
    lines = [f'ship status {res.get("repo", "")}']
    if not res.get('ok'):
        return '\n'.join(lines + [f'FAILED: {res.get("error", "")}'])
    landed = res.get('landed') or {}
    ahead = landed.get('ahead_of_remote')
    lines.append(
        f'landed: {landed.get("branch", "")} @ {str(landed.get("sha", ""))[:12]}'
        + (f' ({ahead} commit(s) not pushed)' if ahead else ''))
    pushed = res.get('pushed') or {}
    state = ('in sync' if pushed.get('in_sync') else pushed.get('error') or
             ('behind' if ahead else 'different') if pushed.get('sha') else 'not pushed')
    lines.append(
        f'pushed: {pushed.get("remote", "origin")} @ '
        f'{str(pushed.get("sha") or "(missing)")[:12]} — {state}')
    installed = res.get('installed') or {}
    if installed.get('plugin'):
        if installed.get('installed'):
            at = installed.get('commit') or installed.get('version') or '?'
            lines.append(
                f'installed: {installed.get("key")} @ {str(at)[:12]} — '
                + ('current' if installed.get('current') else 'stale'))
        else:
            lines.append(f'installed: {installed.get("key")} — not installed')
    else:
        lines.append('installed: not a plugin repo')
    running = res.get('running') or {}
    for one in running.get('units') or []:
        lines.append(
            f'running: {one.get("unit")} — {one.get("state")}'
            + (f' (pid {one.get("pid")})' if one.get('pid') else ''))
    if not running.get('units'):
        lines.append('running: no services declared')
    pinned = res.get('pinned') or []
    if not pinned:
        lines.append('pinned: no consumer repo pins this repo')
    for one in pinned:
        revs = ', '.join(f'{str(rev)[:12]}' for rev in one.get('revs') or [])
        lines.append(
            f'pinned: {Path(one["root"]).name} @ {revs} — '
            + ('current' if one.get('current') else 'behind'))
    return '\n'.join(lines)
