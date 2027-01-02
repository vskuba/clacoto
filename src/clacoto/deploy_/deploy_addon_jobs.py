"""Register the jobs an add-on declares through the API of the now-current release.

Search: add-on jobs on release, register declared jobs, reconcile add-on jobs, remove undeclared
release jobs, job failure event on release.

Documentation: deploy_ship

The packages of a release environment declare their jobs in `job_/job.py` as `JOBS` and register
the entry point group `clacoto.jobs`. After the switch, once the add-on tokens exist and the API
of the new generation answers `/health` (waited for at most 15 seconds), this step discovers
those records in that environment and, with each owner's own token file, posts them to
`POST /api/jobs` with `declared: true`. It then lists that owner's jobs and deletes the
release-declared ones the add-on no longer declares; jobs registered by hand (`declared: false`)
stay. The command sent is `<runtime data dir>/venvs/current/bin/<script>` with `current` left
unresolved. A failure never stops the release: it prints one line and writes one `bad` event
naming the add-on, the job and the reason.
"""
import contextlib
import http.client
import json
import os
import time
import urllib.parse
from pathlib import Path

from clacoto.deploy_.deploy_command import deploy_command_run, deploy_command_tail
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.event_.event_note import event_note
from clacoto.job_.job_store import job_store_state_path, job_store_subject, job_store_trouble_open
from clacoto.token_.token_issue import token_issue_addon_path

# One child process of the release environment prints each owner's records and discovery errors.
DEPLOY_ADDON_JOBS_DISCOVER = (
    'import json\n'
    'from clacoto.job_.job_record import job_record_discover\n'
    'got = job_record_discover(with_owners=True)\n'
    'owners = {}\n'
    'for owner, records in (got.get("owners") or {}).items():\n'
    '    owners[str(owner)] = [\n'
    '        {"name": one.name, "title": one.title, "command": one.command,\n'
    '         "args": list(one.args), "schedule": one.schedule, "timeout": one.timeout,\n'
    '         "time_setting": one.time_setting}\n'
    '        for one in records]\n'
    'print(json.dumps({"owners": owners, "errors": got.get("errors") or []}, '
    'ensure_ascii=False))\n'
)
DEPLOY_ADDON_JOBS_HEALTH_WAIT = 15.0
DEPLOY_ADDON_JOBS_HEALTH_POLL = 0.15
DEPLOY_ADDON_JOBS_HTTP_TIMEOUT = 5.0
DEPLOY_ADDON_JOBS_CORE_NAME = 'clacoto'
DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER = '<jobs>'


def deploy_addon_jobs_discover(env_python, timeout=30.0, log=None) -> dict:
    """Discover the job records of one release environment in one child process.

    Search: discover add-on jobs, read clacoto.jobs records of an environment.

    Returns:
        dict: `{ok, error, owners, errors}`; `owners` maps the owning distribution name to its
        record dicts, and `errors` lists `{package, reason}` for broken declarations.
    """
    answer = {'ok': False, 'error': '', 'owners': {}, 'errors': []}
    if not env_python or not Path(env_python).is_file():
        answer['error'] = 'release environment interpreter is missing'
        return answer
    done = deploy_command_run(
        [str(env_python), '-c', DEPLOY_ADDON_JOBS_DISCOVER],
        cwd=str(Path(env_python).resolve().parent.parent), env=deploy_profile_env(),
        timeout=timeout, log=log, display='discover add-on jobs')
    if done.get('timeout'):
        answer['error'] = f'add-on job discovery timed out after {timeout:g} s'
        return answer
    if done.get('rc') != 0:
        answer['error'] = 'add-on job discovery failed: ' + (
            deploy_command_tail(done.get('out'), 1) or f'rc {done.get("rc")}')
        return answer
    lines = [one for one in str(done.get('out') or '').splitlines() if one.strip()]
    try:
        got = json.loads(lines[-1]) if lines else None
    except ValueError:
        got = None
    if not isinstance(got, dict) or not isinstance(got.get('owners'), dict):
        answer['error'] = 'add-on job discovery returned no JSON object'
        return answer
    owners = {}
    for owner, rows in got['owners'].items():
        if not isinstance(owner, str) or not owner or not isinstance(rows, list):
            answer['error'] = 'add-on job discovery returned a broken owner table'
            return answer
        clean = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get('name'), str):
                answer['error'] = 'add-on job discovery returned a broken job row'
                return answer
            clean.append(row)
        owners[owner] = clean
    errors = got.get('errors')
    answer.update(ok=True, owners=owners,
                  errors=[one for one in errors or [] if isinstance(one, dict)])
    return answer


def deploy_addon_jobs_sync(env_python, data_dir='', timeout=30.0, log=None,
                           state_home='', api_port=None, health_wait=None) -> dict:
    """Discover and register the add-on jobs of the release environment; never raises.

    Search: sync add-on jobs for release environment, register declared jobs on release,
    remove old release-declared jobs.

    Args:
        env_python: the interpreter of the installed generation.
        data_dir: the runtime data directory, so the command keeps `venvs/current` unresolved.
        timeout: the discovery command ceiling, seconds.
        log: optional DeployCommandLog.
        state_home: the state folder for tests; empty — `~/.local/state`.
        api_port: explicit API port for tests; None — the `api.port` setting / environment.
        health_wait: seconds to wait for `/health`; None — 15.

    Returns:
        dict: `{ok, error, registered, removed, failed}`; a failed step is `ok: False` with
        the reason in `error` and must never stop the release.
    """
    try:
        port = _deploy_addon_jobs_port(api_port)
    except Exception as bad:                         # noqa: BLE001 — never breaks a release
        return {'ok': False, 'error': f'API port is not available: {bad}',
                'registered': [], 'removed': [], 'failed': []}
    with _deploy_addon_jobs_port_env(api_port):
        try:
            found = deploy_addon_jobs_discover(env_python, timeout=timeout, log=log)
            if not found.get('ok'):
                reason = found.get('error') or 'add-on job discovery failed'
                failure = _deploy_addon_jobs_failure(
                    DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER, DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER,
                    reason, log, state_home)
                return {'ok': False, 'error': reason, 'registered': [], 'removed': [],
                        'failed': [failure]}
            failed = []
            for one in found.get('errors') or []:
                failed.append(_deploy_addon_jobs_failure(
                    str(one.get('package') or DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER),
                    DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER,
                    str(one.get('reason') or 'broken job declaration'), log, state_home))
            owners = found.get('owners') or {}
            # The core declares no jobs today; an empty core owner must not make every release
            # wait for an API service that no job needs. An add-on with an empty list may have
            # just removed its last job, so its owner still gets its list reconciled.
            active = {owner: rows for owner, rows in owners.items()
                      if rows or owner != DEPLOY_ADDON_JOBS_CORE_NAME}
            if not active:
                return {'ok': not failed,
                        'error': failed[0]['reason'] if failed else '',
                        'registered': [], 'removed': [], 'failed': failed}
            runtime = data_dir or _deploy_addon_jobs_data_dir(env_python)
            answer = deploy_addon_jobs_apply(
                active, data_dir=runtime, timeout=timeout, log=log, state_home=state_home,
                api_port=port, health_wait=health_wait)
            answer['failed'] = failed + list(answer.get('failed') or [])
            answer['ok'] = bool(answer.get('ok')) and not failed
            if failed and not answer.get('error'):
                answer['error'] = failed[0]['reason']
            return answer
        except Exception as bad:                     # noqa: BLE001 — jobs never break a release
            reason = f'add-on jobs step failed: {type(bad).__name__}: {bad}'
            return {'ok': False, 'error': reason, 'registered': [], 'removed': [],
                    'failed': [_deploy_addon_jobs_failure(
                        DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER, DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER,
                        reason, log, state_home)]}


def deploy_addon_jobs_apply(owners, data_dir='', timeout=30.0, log=None, state_home='',
                            api_port=None, health_wait=None) -> dict:
    """Register the records of `owners` and delete stale release-declared jobs; never raises.

    Search: apply add-on job records, reconcile declared jobs through API.

    Args:
        owners: `{add-on name: [record dict, ...]}` from `deploy_addon_jobs_discover`.
        data_dir: runtime data dir whose `venvs/current/bin/<script>` is sent unresolved.
        timeout: request ceiling, seconds.
        log: optional DeployCommandLog.
        state_home: state folder for token files; empty — `~/.local/state`.
        api_port: explicit API port; None — setting/environment.
        health_wait: seconds to wait for `/health`; None — 15.

    Returns:
        dict: `{ok, error, registered, removed, failed}`; failures are visible in one output
        line and one `bad` event each, and never raise.
    """
    answer = {'ok': True, 'error': '', 'registered': [], 'removed': [], 'failed': []}

    def fail(addon, job, reason):
        answer['failed'].append(
            _deploy_addon_jobs_failure(addon, job, reason, log, state_home))
        answer['ok'] = False
        if not answer['error']:
            answer['error'] = reason

    try:
        port = _deploy_addon_jobs_port(api_port)
    except Exception as bad:                         # noqa: BLE001 — never raises
        fail(DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER, DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER,
             f'API port is not available: {bad}')
        return answer
    with _deploy_addon_jobs_port_env(api_port):
        try:
            wait = DEPLOY_ADDON_JOBS_HEALTH_WAIT if health_wait is None else float(health_wait)
            if not _deploy_addon_jobs_wait_health(port, wait):
                reason = f'API service did not answer /health within {wait:g} s'
                for owner in sorted(owners):
                    rows = owners[owner] or []
                    if not rows:
                        fail(owner, DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER, reason)
                    for row in rows:
                        fail(owner, str(row.get('name') or DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER),
                             reason)
                return answer
            for owner in sorted(owners):
                rows = owners[owner] or []
                token_file = token_issue_addon_path(owner, state_home)
                try:
                    token = token_file.read_text(encoding='utf-8').strip()
                except OSError:
                    token = ''
                if not token:
                    reason = f'token file is missing or empty: {token_file}'
                    if not rows:
                        fail(owner, DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER, reason)
                    for row in rows:
                        fail(owner, str(row.get('name') or DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER),
                             reason)
                    continue
                declared = set()
                for row in rows:
                    name = str(row.get('name') or '')
                    declared.add(name)
                    command = _deploy_addon_jobs_command(data_dir, row)
                    body = {'name': name, 'title': row.get('title'),
                            'command': command, 'schedule': row.get('schedule', ''),
                            'timeout': row.get('timeout'), 'declared': True,
                            'time_setting': row.get('time_setting', '')}
                    status, got, error = _deploy_addon_jobs_request(
                        port, 'POST', '/api/jobs', token, body, timeout=timeout)
                    if not (200 <= status < 300) or got.get('ok') is not True:
                        fail(owner, name, _deploy_addon_jobs_http_reason(
                            'POST /api/jobs', status, got, error))
                        continue
                    answer['registered'].append(f'{owner}/{name}')
                status, got, error = _deploy_addon_jobs_request(
                    port, 'GET', '/api/jobs', token, None, timeout=timeout)
                if not (200 <= status < 300) or got.get('ok') is not True \
                        or not isinstance(got.get('jobs'), list):
                    reason = _deploy_addon_jobs_http_reason('GET /api/jobs', status, got, error)
                    if not rows:
                        fail(owner, DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER, reason)
                    for row in rows:
                        fail(owner, str(row.get('name') or DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER),
                             reason)
                    continue
                for job in got['jobs']:
                    if not isinstance(job, dict) or job.get('declared') is not True:
                        continue
                    name = str(job.get('name') or '')
                    if not name or name in declared:
                        continue
                    path = '/api/jobs/' + urllib.parse.quote(name, safe='')
                    status, dropped, error = _deploy_addon_jobs_request(
                        port, 'DELETE', path, token, None, timeout=timeout)
                    if not (200 <= status < 300) or dropped.get('ok') is not True:
                        fail(owner, name, _deploy_addon_jobs_http_reason(
                            'DELETE ' + path, status, dropped, error))
                        continue
                    answer['removed'].append(f'{owner}/{name}')
        except Exception as bad:                     # noqa: BLE001 — jobs never break a release
            fail(DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER, DEPLOY_ADDON_JOBS_JOB_PLACEHOLDER,
                 f'add-on jobs step failed: {type(bad).__name__}: {bad}')
    return answer


def deploy_addon_jobs_failure(addon, job, reason, log=None, state_home='') -> dict:
    """Report one add-on job failure as a release line and one `bad` event; never raises.

    Search: add-on job failure event, release job failure line, report a failed add-on job.
    """
    return _deploy_addon_jobs_failure(addon, job, reason, log=log, state_home=state_home)


def _deploy_addon_jobs_data_dir(env_python) -> str:
    """The runtime data dir behind `.../venvs/<stamp>/bin/python`, or '' when not that shape."""
    path = Path(str(env_python or ''))
    try:
        if path.parent.parent.parent.name == 'venvs':
            return str(path.parent.parent.parent.parent)
    except Exception:                                # noqa: BLE001 — an odd interpreter path
        pass
    return ''


def _deploy_addon_jobs_port(api_port=None) -> int:
    """The API port for this step; explicit wins, then the setting/environment."""
    from clacoto.api_.api_server import api_server_port_resolve
    return api_server_port_resolve(api_port)


@contextlib.contextmanager
def _deploy_addon_jobs_port_env(api_port):
    """Make event notes sent from this step use the same explicit test port, then restore."""
    if api_port is None:
        yield
        return
    try:
        from clacoto.clacoto.clacoto_settings import clacoto_settings_state
        state = clacoto_settings_state(env={})
        row = (state.get('rows') or {}).get('api.port') or {}
        env_name = str(row.get('env_name') or '')
    except Exception:                                # noqa: BLE001 — no env override then
        env_name = ''
    if not env_name:
        yield
        return
    old = os.environ.get(env_name)
    os.environ[env_name] = str(int(api_port))
    try:
        yield
    finally:
        if old is None:
            os.environ.pop(env_name, None)
        else:
            os.environ[env_name] = old


def _deploy_addon_jobs_command(data_dir, row) -> list:
    """Build the console script address `<data>/venvs/current/bin/<script>` without resolving."""
    base = str(data_dir or '')
    if not base:
        base = ''
    script = str(row.get('command') or '')
    command = [str(Path(base) / 'venvs' / 'current' / 'bin' / script) if base
               else f'venvs/current/bin/{script}']
    command.extend(str(one) for one in (row.get('args') or []))
    return command


def _deploy_addon_jobs_wait_health(port, wait) -> bool:
    """Whether `/health` answers within `wait` seconds; at most one try when wait is zero."""
    deadline = time.monotonic() + max(0.0, float(wait))
    while True:
        if _deploy_addon_jobs_health(port):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(min(DEPLOY_ADDON_JOBS_HEALTH_POLL, max(0.0, deadline - time.monotonic())))


def _deploy_addon_jobs_health(port) -> bool:
    """True when the local API answers `/health` with HTTP 200."""
    try:
        connection = http.client.HTTPConnection('127.0.0.1', int(port), timeout=1.0)
        try:
            connection.request('GET', '/health')
            response = connection.getresponse()
            response.read()
            return 200 <= response.status < 300
        finally:
            connection.close()
    except Exception:                                # noqa: BLE001 — no answer is not health
        return False


def _deploy_addon_jobs_request(port, method, path, token, body, timeout=5.0) -> tuple:
    """One API request; answers `(status, JSON object, connection error text)`."""
    raw = None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
    headers = {'Authorization': 'Bearer ' + token}
    if raw is not None:
        headers['Content-Type'] = 'application/json'
    try:
        connection = http.client.HTTPConnection('127.0.0.1', int(port),
                                                timeout=float(timeout or 5.0))
        try:
            connection.request(method, path, body=raw, headers=headers)
            response = connection.getresponse()
            text = response.read().decode('utf-8', 'replace')
            try:
                got = json.loads(text) if text else {}
            except ValueError:
                got = {}
            return response.status, got if isinstance(got, dict) else {}, ''
        finally:
            connection.close()
    except Exception as bad:                         # noqa: BLE001 — reported as a failed job
        return 0, {}, str(bad) or type(bad).__name__


def _deploy_addon_jobs_http_reason(what, status, got, error) -> str:
    """One readable reason for a refused HTTP call, never carrying a token."""
    if error:
        return f'{what} failed: {error}'
    detail = ''
    if isinstance(got, dict):
        detail = str(got.get('error') or '')
    if not detail:
        detail = f'HTTP {status}'
    return f'{what} refused: {detail}'


def _deploy_addon_jobs_failure(addon, job, reason, log=None, state_home='') -> dict:
    """Print one line and write one `bad` event naming add-on, job and reason; never raises."""
    line = f'add-on job failed: {addon} {job}: {reason}'
    try:
        print(line, flush=True)
    except Exception:                                # noqa: BLE001 — output never breaks a release
        pass
    if log is not None:
        try:
            log.write(line)
        except Exception:                            # noqa: BLE001 — a log write is optional
            pass
    try:
        title = f'add-on {addon} job {job} failed: {reason}'[:200]
        detail = f'add-on {addon} job {job}: {reason}'[:2000]
        token_file = ''
        if state_home:
            token_file = str(token_issue_addon_path(DEPLOY_ADDON_JOBS_CORE_NAME, state_home))
        subject = job_store_subject(addon, job)
        answer = event_note('Jobs', 'bad', title, detail=detail, token_file=token_file,
                            subject=subject)
        if not isinstance(answer, dict) or answer.get('ok') is not False:
            jobs_path = str(job_store_state_path(state_home))
            job_store_trouble_open(addon, job, store_path=jobs_path)
    except Exception:                                # noqa: BLE001 — event never breaks a release
        pass
    return {'addon': addon, 'job': job, 'reason': reason}
