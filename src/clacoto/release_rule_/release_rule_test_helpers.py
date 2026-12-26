"""Shared fixtures for the release rule tests: fake repositories and machines.

Search: release rule test helpers, fake repo, fake machine fixture.
Documentation: deploy_lint
"""
from clacoto_tools.systemd_.systemd_service_record import (
    ServiceRecord, systemd_service_record_timer, systemd_service_record_unit)

import clacoto.deploy_.deploy_ship as ds

import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_ship_test_helpers import _add_registry_entry, _fake_bins, _hide_uv, _make_release_package, _make_release_repo, _make_service_package, _use_real_release_env
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import json
import os
import subprocess
import threading

__all__ = ['FULL', 'OTHER', '_write', '_make_repo', '_rule', '_assert_stop', '_assert_ok', '_git', '_git_repo', '_git_repo_for_pins', '_service_text', '_append_service', '_make_machine', '_add_listed_library', '_rewrite_release', '_HealthHandler', '_start_health_server', '_real_release_machine', '_patch_real_service', '_rewrite_real_release', '_service_machine', '_live_service_machine', '_live_patch_service', '_patch_status', '_patch_service', '_pin_repo', '_extension_repo', '_unit_env', '_holder_table', '_holder_rows']

FULL = 'a' * 40

OTHER = 'b' * 40

def _write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path

def _make_repo(tmp_path, core='0.1.0', tools='1.0.0', uv_lock=None, pinned=None,
               dependencies=None):
    root = tmp_path / 'repo'
    deps = ['"clacoto-tools>=1.0.0,<2"'] if dependencies is None else dependencies
    _write(root / 'pyproject.toml', (
        '[project]\nname = "clacoto"\nversion = "' + core + '"\n'
        'requires-python = ">=3.10"\ndependencies = [' + ', '.join(deps) + ']\n'))
    _write(root / '.claude-plugin' / 'plugin.json',
           json.dumps({'name': 'clacoto', 'version': core}))
    _write(root / 'src' / 'clacoto' / 'clacoto' / 'clacoto_extensions.py',
           f"CLACOTO_BASE_VERSION = '{core}'\n")
    _write(root / 'clacoto-tools' / 'pyproject.toml',
           '[project]\nname = "clacoto-tools"\nversion = "' + tools + '"\n')
    _write(root / 'clacoto-tools' / 'clacoto_tools' / '__init__.py',
           f'__version__ = "{tools}"\n')
    _write(root / 'src' / 'clacoto' / 'docs_' / 'about' / 'clacoto_tools.json',
           json.dumps({'version': tools}))
    _write(root / 'requirements.txt', f'clacoto-tools>={tools},<2\n')
    if uv_lock is None:
        uv_lock = ('[[package]]\nname = "clacoto-tools"\nversion = "' + tools + '"\n'
                   'source = { editable = "clacoto-tools" }\n')
    _write(root / 'uv.lock', uv_lock)
    if pinned is not None:
        _write(root / 'requirements-pinned.txt', pinned)
    return root

def _rule(res, name):
    return next(one for one in res['rules'] if one['rule'] == name)

def _assert_stop(res, name):
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row

def _assert_ok(res):
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])

def _git(root, *args):
    env = dict(os.environ)
    env.update(GIT_AUTHOR_NAME='Test', GIT_AUTHOR_EMAIL='test@example.com',
               GIT_COMMITTER_NAME='Test', GIT_COMMITTER_EMAIL='test@example.com')
    done = subprocess.run(['git', '-C', str(root), *args], capture_output=True,
                          text=True, env=env)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()

def _git_repo(tmp_path, tags=()):
    root = _make_repo(tmp_path)
    _git(root, 'init', '-q')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'base')
    for tag in tags:
        _git(root, 'tag', tag)
    return root

def _git_repo_for_pins(tmp_path, full=FULL, pyproject_rev=None, lock_rev=None,
                       pinned_rev=None, skip_lock=False, skip_pinned=False):
    pyproject_rev = full if pyproject_rev is None else pyproject_rev
    lock_rev = full if lock_rev is None else lock_rev
    pinned_rev = full if pinned_rev is None else pinned_rev
    lock = ''
    if not skip_lock:
        lock = ('[[package]]\nname = "clacoto-tools"\nversion = "1.0.0"\n'
                'source = { git = "https://github.com/vskuba/clacoto-tools?rev='
                + lock_rev + '#' + lock_rev + '" }\n')
    else:
        lock = ('[[package]]\nname = "clacoto-tools"\nversion = "1.0.0"\n'
                'source = { editable = "clacoto-tools" }\n')
    pinned = '' if skip_pinned else (
        'clacoto-tools @ git+https://github.com/vskuba/clacoto-tools@' + pinned_rev + '\n')
    root = _make_repo(tmp_path, uv_lock=lock, pinned=pinned)
    with (root / 'pyproject.toml').open('a', encoding='utf-8') as handle:
        handle.write('\n[tool.uv.sources]\nclacoto-tools = { git = '
                     '"https://github.com/vskuba/clacoto-tools", rev = "'
                     + pyproject_rev + '" }\n')
    return root

def _service_text(*records):
    head = ('from clacoto_tools.systemd_.systemd_service_record import ServiceRecord\n\n'
            'SERVICES = [\n')
    return head + ''.join('    ' + one + ',\n' for one in records) + ']\n'

def _append_service(root, *records):
    _write(root / 'src' / 'demo' / 'service_' / 'service.py', _service_text(*records))
    return root

def _make_machine(tmp_path, result='live', previous='0.1.0@old',
                  packages=None, locked=None, services=None, with_previous=True,
                  with_release=True):
    data = tmp_path / 'data'
    claude = tmp_path / 'claude'
    units = tmp_path / 'units'
    stamp = '0.2.0@new'
    packages = packages if packages is not None else [
        {'name': 'clacoto', 'version': '0.2.0', 'source': 'https://example.com/clacoto',
         'commit': FULL},
        {'name': 'clacoto-tools', 'version': '1.0.0', 'source': 'https://example.com/clacoto',
         'commit': FULL, 'subdirectory': 'clacoto-tools'},
    ]
    locked = locked if locked is not None else {'dep': '1.0.0'}
    payload = {
        'stamp': stamp, 'created': '2025-01-01T00:00:00Z', 'packages': packages,
        'locked': locked, 'result': result, 'reason': '', 'journal': [],
        'previous': previous, 'services': {'records': services or []},
    }
    generation = data / 'venvs' / stamp
    _write(generation / 'bin' / 'python', '')
    _write(generation / '.clacoto-plugin-stamp', stamp)
    _write(generation / '.clacoto-release.json', json.dumps(payload))
    if with_release:
        _write(data / 'releases' / f'{stamp}.json', json.dumps(payload))
    (data / 'venvs').mkdir(parents=True, exist_ok=True)
    (data / 'venvs' / 'current').symlink_to(stamp)
    if with_previous:
        old = data / 'venvs' / previous
        _write(old / 'bin' / 'python', '')
        _write(old / '.clacoto-plugin-stamp', previous)
    for one in list(packages) + [{'name': key, 'version': value}
                                 for key, value in locked.items()]:
        name = str(one['name']).replace('-', '_')
        version = str(one['version'])
        _write(generation / 'lib' / 'python3.11' / 'site-packages' /
               f'{name}-{version}.dist-info' / 'METADATA',
               f'Name: {one["name"]}\nVersion: {version}\n')
    root = claude / 'plugins' / 'cache' / 'clacoto' / FULL
    _write(root / 'pyproject.toml',
           '[project]\nname = "clacoto"\nversion = "0.2.0"\n')
    _write(claude / 'plugins' / 'installed_plugins.json', json.dumps({'plugins': {
        'clacoto@clacoto': [{
            'installPath': str(root), 'gitCommitSha': FULL, 'version': '0.2.0'}]}}))
    return {'data': data, 'claude': claude, 'units': units, 'stamp': stamp,
            'payload': payload, 'root': root}

def _add_listed_library(fix, fact=None):
    """Add one git-library row to the fixture release list and its installed metadata."""
    payload = dict(fix['payload'])
    row = {'name': 'ui-kit', 'version': '1.0.0',
           'source': 'https://example.com/ui-kit', 'commit': FULL}
    if fact is not None:
        row['plugin_copy'] = fact
    payload['packages'] = list(payload['packages']) + [row]
    _rewrite_release(fix, payload)
    _write(fix['data'] / 'venvs' / fix['stamp'] / 'lib' / 'python3.11' / 'site-packages' /
           'ui_kit-1.0.0.dist-info' / 'METADATA',
           'Name: ui-kit\nVersion: 1.0.0\n')
    return payload

def _rewrite_release(fix, payload=None):
    payload = payload or fix['payload']
    _write(fix['data'] / 'releases' / f'{fix["stamp"]}.json', json.dumps(payload))
    return payload

class _HealthHandler(BaseHTTPRequestHandler):
    """A minimal health answer for the real-release machine fixture."""

    def do_GET(self):
        body = json.dumps({'service': 'ext', 'version': self.server.version}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

def _start_health_server(version):
    server = HTTPServer(('127.0.0.1', 0), _HealthHandler)
    server.version = version
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]

def _real_release_machine(tmp_path, monkeypatch):
    """Build two real releases with a port service, a timer, a previous generation and a library."""
    for key, value in {
        'HOME': str(tmp_path / 'home'),
        'CLAUDE_CONFIG_DIR': str(tmp_path / 'claude'),
        'GIT_AUTHOR_NAME': 'Test Author',
        'GIT_AUTHOR_EMAIL': 'author@example.com',
        'GIT_COMMITTER_NAME': 'Test Author',
        'GIT_COMMITTER_EMAIL': 'author@example.com',
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv('PYTHONPATH', raising=False)
    monkeypatch.delenv('CLACOTO_SHIP_WORKTREE_ROOT', raising=False)
    home, claude = tmp_path / 'home', tmp_path / 'claude'
    home.mkdir()
    claude.mkdir()
    repo, _remote = _make_release_repo(tmp_path)
    _library, library_bare, library_head = _make_release_package(
        tmp_path / 'ui-kit', 'ui-kit', '1.0.0')
    with (repo / 'pyproject.toml').open('a', encoding='utf-8') as handle:
        handle.write('\n[tool.uv.sources]\nui-kit = { git = "' + str(library_bare) +
                     '", rev = "' + library_head + '" }\n')
    _write(repo / 'uv.lock',
           'version = 1\n[[package]]\nname = "ui-kit"\nversion = "1.0.0"\n'
           'source = { git = "' + str(library_bare) + '?rev=' + library_head + '#' +
           library_head + '" }\n')
    _write(repo / 'requirements-pinned.txt',
           'ui-kit @ git+' + library_bare.as_uri() + '@' + library_head + '\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'add the ui-kit library')
    _git(repo, 'push', '-q', 'origin', 'master')
    server, port = _start_health_server('1.0.0')
    try:
        extension, _extension_remote, extension_head = _make_service_package(
            tmp_path / 'ext', 'ext', '1.0.0', port=port)
        timer, _timer_remote, timer_head = _make_service_package(
            tmp_path / 'cron', 'cron', '1.0.0', schedule='*:0/5')
        _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
        _add_registry_entry(claude, 'cron@cron', timer_head, '1.0.0', timer)
        _use_real_release_env(monkeypatch)
        bin_dir = _fake_bins(tmp_path, monkeypatch)
        _hide_uv(monkeypatch, bin_dir)
        first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                               claude_home=claude)
        assert first['ok'], first['error']
        pyproject = repo / 'pyproject.toml'
        pyproject.write_text(pyproject.read_text(encoding='utf-8').replace(
            'version = "0.1.0"', 'version = "0.2.0"'), encoding='utf-8')
        init = repo / 'clacoto' / '__init__.py'
        init.write_text(init.read_text(encoding='utf-8').replace(
            '__version__ = "0.1.0"', '__version__ = "0.2.0"'), encoding='utf-8')
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-qm', 'bump the core')
        _git(repo, 'push', '-q', 'origin', 'master')
        second = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                                claude_home=claude)
        assert second['ok'], second['error']
        data = Path(second['data_dir'])
        units = home / '.config' / 'systemd' / 'user'
        monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(units))
        return {'data': data, 'claude': claude, 'units': units,
                'stamp': second['release']['stamp'],
                'first_stamp': first['release']['stamp'], 'server': server}
    except Exception:
        server.shutdown()
        server.server_close()
        raise

def _patch_real_service(fix, monkeypatch, process_stamp):
    cmdline = (f'{fix["data"]}/venvs/{process_stamp}/bin/python '
               f'{fix["data"]}/venvs/current/bin/ext-serve serve')
    _patch_status(monkeypatch, lambda limit=0: ([{'pid': 4242, 'cmdline': cmdline}], None))

def _rewrite_real_release(fix, payload):
    text = json.dumps(payload)
    _write(fix['data'] / 'releases' / f'{fix["stamp"]}.json', text)
    _write(fix['data'] / 'venvs' / fix['stamp'] / '.clacoto-release.json', text)

def _service_machine(tmp_path, schedule=''):
    fix = _make_machine(tmp_path, services=[{
        'name': 'svc', 'command': 'svc-cli', 'schedule': schedule}])
    fix['units'].mkdir(parents=True, exist_ok=True)
    _write(fix['units'] / 'svc.service',
           f'[Service]\nExecStart={fix["data"]}/venvs/current/bin/python -m svc\n')
    return fix

def _live_service_machine(tmp_path, schedule='', port=0):
    """A machine fixture with one complete service record, rendered unit and timer."""
    record = {
        'name': 'clacoto-svc', 'description': 'Demo service', 'command': 'svc-cli',
        'port': port, 'health': '/health' if port else '', 'schedule': schedule,
    }
    fix = _make_machine(tmp_path, services=[record])
    _write(fix['data'] / 'venvs' / fix['stamp'] / 'bin' / 'svc-cli', '')
    fix['units'].mkdir(parents=True, exist_ok=True)
    runtime = fix['data'] / 'venvs' / 'current'
    parsed = ServiceRecord(**record)
    _write(fix['units'] / 'clacoto-svc.service',
           systemd_service_record_unit(parsed, runtime))
    if schedule:
        _write(fix['units'] / 'clacoto-svc.timer',
               systemd_service_record_timer(parsed, runtime))
    return fix

def _live_patch_service(fix, monkeypatch):
    """Point the fixture's unit dir at its units and give it a current process."""
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    _patch_service(monkeypatch, [
        f'{fix["data"]}/venvs/{fix["stamp"]}/bin/python', '-m', 'svc'])

def _patch_status(monkeypatch, ps_list):
    from clacoto.release_rule_ import release_part_service_live, release_rule_service_active, release_rule_service_runtime
    for module in (release_part_service_live, release_rule_service_active, release_rule_service_runtime):
        monkeypatch.setattr(module, 'systemd_status_get',
                            lambda unit, user=True: {'state': 'active', 'pid': 4242})
        monkeypatch.setattr(module, 'proc_ps_list', ps_list, raising=False)


def _patch_service(monkeypatch, argv):
    _patch_status(monkeypatch, lambda limit=0: ([{'pid': 4242, 'cmdline': ' '.join(argv)}], None))

def _pin_repo(tmp_path, name, rev):
    root = tmp_path / name
    _write(root / 'pyproject.toml',
           '[project]\nname = "' + name + '"\nversion = "0.1.0"\n\n'
           '[tool.uv.sources]\nclacoto = { git = "https://example.com/clacoto.git", '
           'rev = "' + rev + '" }\n')
    _write(root / 'uv.lock',
           'version = 1\n[[package]]\nname = "clacoto"\nversion = "0.1.0"\n'
           'source = { git = "https://example.com/clacoto.git?rev=' + rev + '#' + rev + '" }\n')
    _write(root / 'requirements-pinned.txt',
           'clacoto @ git+https://example.com/clacoto.git@' + rev + '\n')
    return root

def _extension_repo(tmp_path, manifest_level, registered_level, imports=''):
    root = tmp_path / 'ext'
    _write(root / 'pyproject.toml',
           '[project]\nname = "ext"\nversion = "0.1.0"\n\n'
           '[project.entry-points."clacoto.extensions"]\n'
           'ext = "ext_mod.extension:extension"\n')
    _write(root / '.claude-plugin' / 'plugin.json',
           json.dumps({'name': 'ext', 'version': '0.1.0',
                       'clacoto': {'min_api_level': manifest_level}}))
    _write(root / 'src' / 'ext_mod' / 'extension.py',
           f"extension = {{'contract': 1, 'name': 'ext', "
           f"'min_api_level': {registered_level}}}\n")
    if imports:
        _write(root / 'src' / 'ext_mod' / 'use.py', imports)
    return root

def _unit_env(monkeypatch, fix):
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))

def _holder_table(rows):
    return '\n'.join(['# Rules', '', '| id | rule | holder |', '|---|---|---|'] + rows) + '\n'

def _holder_rows(skip=()):
    rows = []
    for index, (name, *_rest) in enumerate(dl._DEPLOY_LINT_RULES):
        if name in skip:
            continue
        rows.append(f'| r{index} | rule {index} | deploy_lint:{name} |')
    return rows
