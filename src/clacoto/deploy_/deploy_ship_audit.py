"""Read-only ship state: `--status` and the release-rules `--audit`.
Search: ship status, is the land pushed, installed plugin version, service running,
read-only release audit, release rules evidence.
Documentation: deploy_ship
`deploy_ship_audit_status` reads git, the plugin registry and the declared services;
`deploy_ship_audit` checks the release rules against the release lists and the filesystem.
Both are read-only and never lock, log, write, install, restart or push.
"""
import json
import os
import re
import shlex
from pathlib import Path
from clacoto.deploy_.deploy_plugin import (
    deploy_plugin_identity,
    deploy_plugin_installed_info,
)
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.deploy_.deploy_integrate import (
    DEPLOY_SHARED_COMMAND_TIMEOUT,
    DEPLOY_SHARED_GIT_TIMEOUT,
    deploy_integrate_shared_commits_ahead,
    deploy_integrate_shared_env_for_python,
    deploy_integrate_shared_remote_state,
    deploy_integrate_shared_remote_url,
    deploy_integrate_shared_run,
    deploy_integrate_shared_tail,
)
from clacoto.deploy_.deploy_ship_release import (
    DEPLOY_SHIP_CURRENT_LINK,
    DEPLOY_SHIP_RELEASE_DIR,
    DEPLOY_SHIP_VENVS_DIR,
    _ship_core_version,
    _ship_current_release,
    _ship_data_dir,
    _ship_package_roots,
    _ship_read_release,
)
from clacoto.deploy_.deploy_ship_pins import _ship_pin_scan
from clacoto.deploy_.deploy_ship_switch import _ship_current_python
from clacoto_tools.config_.config_root import config_root_git, config_root_main_root
from clacoto_tools.git_.git_command import git_command_ask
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
    """Read-only automatic check of the release rules in section 9, with evidence per rule.

    Search: release rules audit, section 9 check, runtime environments count, services
    interpreter check, lock installed versions agree, read-only release audit.
    """
    out = {
        'ok': True,
        'repo': '',
        'data_dir': '',
        'rules': [],
        'runtime_environments': {'count': 0, 'paths': [], 'outside': []},
        'outside_references': [],
        'services': {'declared': 0, 'units': []},
        'lock_agrees': None,
        'releases': [],
        'error': '',
    }
    try:
        main = None
        if repo:
            main = config_root_main_root(Path(repo).resolve())
            if not config_root_git(main, 'rev-parse', '--git-dir'):
                raise RuntimeError(f'{main} is not a git repository')
            out['repo'] = str(main)
        data = _ship_data_dir(data_dir, claude_home)
        out['data_dir'] = str(data)
        if not data.is_dir():
            out['rules'] = [
                {
                    'rule': name,
                    'status': 'not_checked',
                    'evidence': {'reason': f'{data} does not exist'},
                }
                for name in _ship_audit_rule_names()
            ]
            return out
        out['runtime_environments'] = _ship_audit_environments(data)
        current = _ship_current_release(data)
        releases = _ship_audit_releases(data)
        out['releases'] = [
            {
                'stamp': one.get('stamp', ''),
                'result': one.get('result', ''),
                'path': path,
            }
            for path, one in releases
        ]
        package_roots = _ship_package_roots(main) if main else []
        services, service_error = _ship_service_records()
        interpreters = _ship_audit_interpreters(main, services) if main else []
        out['services'] = {
            'declared': len(services),
            'units': [f'{one.name}.service' for one in services],
            'interpreters': interpreters,
        }
        if service_error:
            out['services']['error'] = service_error
        out['interpreters'] = interpreters
        outside_refs = _ship_audit_outside_refs(
            data, package_roots, claude_home)
        out['outside_references'] = outside_refs
        _versions, lock_agrees, lock_detail = _ship_audit_lock(
            main, data, current, package_roots)
        out['lock_agrees'] = lock_agrees
        rules = _ship_audit_rules(
            main, data, current, releases, services, interpreters,
            lock_agrees, lock_detail, outside_refs)
        out['rules'] = rules
        out['ok'] = not any(one['status'] == 'not_met' for one in rules)
        return out
    except Exception as bad:                         # noqa: BLE001 — audit reports, never crashes
        out.update(ok=False, error=str(bad) or type(bad).__name__)
        return out


def _ship_audit_rule_names():
    return [
        'one_runtime_environment',
        'worktree_never_writes',
        'versioned_environments_and_switch',
        'only_release_or_update_builds',
        'hooks_run_runtime_environment',
        'release_list_and_journal',
        'real_floors',
        'lock_and_export_agree',
        'land_version_tag',
        'one_command_steps',
        'update_command',
        'refresh_installs_no_packages',
        'check_before_restart',
        'all_python_from_environment',
        'packages_declare_services',
        'previous_version_reads_data',
        'rollback_by_switch',
    ]


def _ship_audit_environments(data_dir):
    data = Path(data_dir)
    paths = []
    venvs = data / DEPLOY_SHIP_VENVS_DIR
    try:
        if venvs.is_dir():
            paths += [
                str(one)
                for one in sorted(venvs.iterdir())
                if one.is_dir() and not one.name.startswith('.') and
                one.name != DEPLOY_SHIP_CURRENT_LINK
            ]
        legacy = data / 'venv'
        if legacy.is_dir():
            paths.append(str(legacy))
    except OSError:
        pass
    outside = []
    for one in paths:
        try:
            if not Path(one).is_relative_to(venvs):
                outside.append(one)
        except (OSError, ValueError):
            outside.append(one)
    return {'count': len(paths), 'paths': paths, 'outside': outside}


def _ship_audit_outside_refs(data_dir, package_roots=(), claude_home=None):
    """Name units and pinned files that still point into an environment outside `venvs/`."""
    data = Path(data_dir)
    envs = _ship_audit_environments(data)
    outside = [Path(one) for one in envs.get('outside') or []]
    if not outside:
        return []
    files = []
    unit_dir = Path(os.path.expanduser('~/.config/systemd/user'))
    try:
        if unit_dir.is_dir():
            for one in sorted(unit_dir.iterdir()):
                if one.is_file() and one.suffix in ('.service', '.timer'):
                    files.append((one, 'unit'))
    except OSError:
        pass
    for root in package_roots or []:
        path = Path(root) / 'requirements-pinned.txt'
        try:
            if path.is_file():
                files.append((path, 'pinned'))
        except OSError:
            pass
    home = Path(claude_home) if claude_home else Path(
        os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))
    for name in ('settings.json', 'settings.local.json'):
        path = home / name
        try:
            if path.is_file():
                files.append((path, 'pinned'))
        except OSError:
            pass
    refs = []
    for path, kind in files:
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        for line in lines:
            for env in outside:
                if str(env) in line:
                    refs.append({
                        'kind': kind,
                        'path': str(path),
                        'env': str(env),
                        'line': line.strip()[:240],
                    })
    return refs


def _ship_audit_releases(data_dir):
    directory = Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR
    out = []
    try:
        files = sorted(directory.glob('*.json'))
    except OSError:
        return out
    for path in files:
        payload = _ship_read_release(path)
        if payload:
            out.append((str(path), payload))
    return out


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


def _ship_audit_interpreters(main, services):
    out = []
    for one in services:
        argv = ['systemctl', '--user', 'show', f'{one.name}.service',
                '--property=ExecStart', '--value']
        done = deploy_integrate_shared_run(
            argv, cwd=main, env=deploy_profile_env(), timeout=10.0,
            display=shlex.join(argv))
        text = (done['out'] or '').strip()
        match = re.search(
            r'(?:path=|argv\[\]=\s*)([^\s;}\'"]*python[^\s;}\'"]*)', text)
        ok = done['rc'] == 0 and not done['timeout']
        out.append({
            'unit': f'{one.name}.service',
            'interpreter': match.group(1) if match else '',
            'ok': ok,
            'output': deploy_integrate_shared_tail(text, 2),
            'error': '' if ok else 'systemctl show failed',
        })
    return out


def _ship_audit_lock(main, data_dir, current, package_roots):
    evidence = {'lock': {}, 'installed': {}, 'source': '', 'error': ''}
    if not current:
        evidence['error'] = 'no current release list'
        return {}, None, evidence
    versions = {
        str(one.get('name')): str(one.get('version') or '')
        for one in (current.get('packages') or []) if one.get('name')
    }
    locked = current.get('locked') if isinstance(current.get('locked'), dict) else {}
    evidence.update(lock=dict(locked), source=str(current.get('path') or ''))
    python = _ship_current_python(data_dir)
    evidence['python'] = python
    if Path(python).is_file() and versions:
        script = (
            'import importlib.metadata as m, json, sys\n'
            'print(json.dumps({n: m.version(n) for n in json.loads(sys.argv[1])}))'
        )
        done = deploy_integrate_shared_run(
            [python, '-c', script, json.dumps(sorted(versions))],
            cwd=main or Path.cwd(),
            env=deploy_integrate_shared_env_for_python(python),
            timeout=30.0,
            display=f'{python} -c <installed versions>',
        )
        if done['rc'] == 0:
            try:
                installed = json.loads(done['out'])
                evidence['installed'] = installed if isinstance(installed, dict) else {}
            except ValueError:
                evidence['error'] = 'installed versions output is not JSON'
        else:
            evidence['error'] = deploy_integrate_shared_tail(done['out'], 2) or \
                'installed versions probe failed'
    installed = evidence.get('installed') or {}
    if not installed:
        if not locked:
            return installed, None, evidence
        mismatches = {
            name: {'locked': pinned, 'list': versions[name]}
            for name, pinned in locked.items()
            if name in versions and str(pinned) != str(versions[name])
        }
        evidence['error'] = evidence['error'] or 'active environment is not readable'
        return installed, not mismatches, evidence
    mismatches = {
        name: {'list': versions[name], 'installed': str(installed.get(name) or '')}
        for name in sorted(versions)
        if str(installed.get(name) or '') != versions[name]
    }
    mismatches.update({
        name: {'locked': pinned, 'installed': str(installed.get(name) or '')}
        for name, pinned in locked.items()
        if str(installed.get(name) or '') != str(pinned)
    })
    evidence['mismatches'] = mismatches
    return installed, not mismatches, evidence


def _ship_audit_rules(main, data_dir, current, releases, services, interpreters,
                      lock_agrees, lock_detail, outside_refs=()):
    def row(rule, status, evidence):
        return {'rule': rule, 'status': status, 'evidence': evidence}

    envs = _ship_audit_environments(data_dir)
    current = current or {}
    result = str(current.get('result') or '')
    journal = current.get('journal') if isinstance(current, dict) else []
    states = [str(one.get('result') or '') for one in journal if isinstance(one, dict)]
    has_current = bool(current)
    release_count = len(releases)
    link = Path(data_dir) / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK
    versioned = link.is_symlink()
    tag, tag_error = '', ''
    if main:
        try:
            version = _ship_core_version(current.get('packages') or [])
            tags = [
                one.strip()
                for one in str(git_command_ask(main, 'tag', '--points-at', 'HEAD') or '').splitlines()
                if one.strip()
            ]
            tag = next((one for one in tags if one in (f'v{version}', version)), '')
        except Exception as bad:                     # noqa: BLE001 — audit reports, never crashes
            tag_error = str(bad) or type(bad).__name__
    interps = [one.get('interpreter') or '' for one in interpreters]
    all_in_env = bool(interps) and all(str(data_dir) in one for one in interps)
    check_before = 'checked' in states and ('live' in states or 'rolled_back' in states)
    rolled = sum(
        1 for _path, one in releases if str(one.get('result') or '') == 'rolled_back')
    rows = [
        row('one_runtime_environment',
            'met' if envs['count'] == 1 and not envs.get('outside') else 'not_met',
            {'environments': envs, 'outside_references': list(outside_refs)}),
        row('worktree_never_writes', 'not_checked',
            {'reason': 'not observable statically'}),
        row('versioned_environments_and_switch',
            'met' if versioned and envs['count'] >= 1 else 'not_met',
            {'current_is_symlink': versioned, 'environments': envs}),
        row('only_release_or_update_builds', 'not_checked',
            {'reason': 'covered by tests'}),
        row('hooks_run_runtime_environment', 'not_checked',
            {'reason': 'hooks not inspected'}),
        row('release_list_and_journal',
            'met' if has_current and bool(journal) else 'not_met',
            {'current': current.get('stamp', ''), 'result': result,
             'journal_entries': len(journal), 'release_files': release_count}),
        row('real_floors', 'not_checked', {'reason': 'precheck concern'}),
        row('lock_and_export_agree',
            'not_checked' if lock_agrees is None else ('met' if lock_agrees else 'not_met'),
            {'agrees': lock_agrees, 'detail': lock_detail}),
        row('land_version_tag',
            'met' if tag else ('not_met' if main and not tag_error else 'not_checked'),
            {'tag': tag,
             'head': git_command_ask(main, 'rev-parse', 'HEAD') if main else '',
             'error': tag_error}),
        row('one_command_steps',
            'met' if has_current and result in ('checked', 'live', 'rolled_back') and
            any(step in str(journal) for step in ('built', 'checked', 'live'))
            else 'not_checked',
            {'current_result': result}),
        row('update_command', 'not_checked',
            {'reason': 'not recorded in a release list'}),
        row('refresh_installs_no_packages', 'not_checked',
            {'reason': 'not inspected'}),
        row('check_before_restart',
            'met' if check_before else ('not_checked' if not has_current else 'not_met'),
            {'journal_states': states}),
        row('all_python_from_environment',
            'met' if all_in_env else ('not_met' if interps else 'not_checked'),
            {'services': interpreters, 'data_dir': str(data_dir)}),
        row('packages_declare_services',
            'met' if services else 'not_checked',
            {'declared': len(services),
             'units': [f'{one.name}.service' for one in services]}),
        row('previous_version_reads_data', 'not_checked',
            {'reason': 'not exercised read-only'}),
        row('rollback_by_switch',
            'met' if rolled else ('not_checked' if not has_current else 'not_met'),
            {'rolled_back_releases': rolled, 'current_is_symlink': versioned,
             'release_files': release_count}),
    ]
    return rows


def _ship_audit_format(res):
    lines = [
        f'release audit {res.get("repo") or "(no repo)"}: '
        f'{res.get("data_dir") or "(no data dir)"}'
    ]
    envs = res.get('runtime_environments') or {}
    if envs.get('paths'):
        lines.append('environments: ' + ', '.join(envs['paths']))
    for one in res.get('outside_references') or []:
        lines.append(
            f'outside env: {one.get("env", "")} referenced by {one.get("kind", "")} '
            f'{one.get("path", "")}: {one.get("line", "")}')
    for one in res.get('rules') or []:
        text = one.get('evidence')
        if isinstance(text, dict):
            bits = []
            for key, value in text.items():
                if key in ('services', 'detail'):
                    continue
                if value in ('', None):
                    continue
                if isinstance(value, (list, tuple)):
                    value = '[' + ', '.join(str(one) for one in value) + ']'
                elif isinstance(value, dict):
                    value = json.dumps(value, sort_keys=True)
                bits.append(f'{key}={value}')
            text = ', '.join(bits)
        lines.append(f'{one["status"]:<12} {one["rule"]:<36} {text}')
    if res.get('error'):
        lines.append(f'ERROR: {res["error"]}')
    return '\n'.join(lines)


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
