"""Shared synthetic repos, fakes and fixtures for the deploy_ship test modules.

Search: deploy ship test helpers, synthetic release repo, fake claude bin, fake uv bin.
Documentation: deploy_ship

"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
import pytest
import clacoto.deploy_.deploy_ship as ds
import clacoto.deploy_.deploy_service as dsvc
import clacoto.deploy_.deploy_service_live as dlive
import clacoto.deploy_.deploy_service_snapshot as dsnap
import clacoto.deploy_.deploy_service_apply as dapply
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.deploy_.deploy_ship_pins as dp
from claude_plugin import claude_plugin_venv
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord
from clacoto_tools.config_.config_root import config_root_layer_checkout
_IDENTITY = {'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
             'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com'}
_FAKE_RELEASE_FLAGS = {'build_fail': False, 'switch_fail': False, 'probe_red': False, 'live_red': False}

@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """A temp HOME/Claude home and the test git identity for every commit and tool run."""
    for key, value in _IDENTITY.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    monkeypatch.delenv('PYTHONPATH', raising=False)
    monkeypatch.delenv('CLACOTO_SHIP_WORKTREE_ROOT', raising=False)
    (tmp_path / 'home').mkdir()
    (tmp_path / 'claude').mkdir()


@pytest.fixture(autouse=True)
def _release_mark_off(monkeypatch):
    """The steps of a release are tested without the mark of `--check`; its own tests undo this."""
    import clacoto.deploy_.deploy_ship as ship  # noqa: PLC0415
    with monkeypatch.context() as patch:
        patch.setattr(ship, 'pipeline_mark_fault', lambda *_args, **_named: '')
        yield patch


@pytest.fixture(autouse=True)
def _fake_release_env(tmp_path, monkeypatch):
    """A fake versioned-environment adapter: no real venv, home, plugin or service is built."""
    # monkeypatch puts the flags back after the test: the next one may have no such fixture
    for name in _FAKE_RELEASE_FLAGS:
        monkeypatch.setitem(_FAKE_RELEASE_FLAGS, name, False)

    def build(data_dir, release, timeout=None):
        if _FAKE_RELEASE_FLAGS['build_fail']:
            return {'ok': False, 'error': 'fake build red'}
        runtime = Path(data_dir) / 'venvs' / release['stamp'] / 'bin'
        runtime.mkdir(parents=True, exist_ok=True)
        for name in ('python', 'true', 'slow', 'old-serve', 'new-serve', 'slow-serve'):
            script = runtime / name
            if not script.exists():
                if name == 'python':
                    body = (f'#!{sys.executable}\nimport sys\n'
                            'if len(sys.argv) > 1 and sys.argv[1] == "-c":\n'
                            '    code = sys.argv[2]\n'
                            '    if "systemd_service_record_discover" in code:\n'
                            '        print(\'{"records": [], "errors": []}\')\n'
                            '    elif "checks_record_package_discover" in code:\n'
                            '        print(\'{"checks": [], "data": [], "errors": []}\')\n'
                            '    else:\n'
                            '        sys.argv = ["-c"] + sys.argv[3:]\n'
                            '        exec(compile(code, "<ship>", "exec"), {"__name__": "__main__"})\n'
                            '        sys.exit(0)\n'
                            'print(\'{"records": [], "errors": []}\')\n')
                else:
                    body = '#!/bin/sh\nexit 0\n'
                script.write_text(body, encoding='utf-8')
                script.chmod(0o755)
        return {'ok': True, 'stamp': release['stamp'],
                'python': str(runtime / 'python')}

    def switch(data_dir, stamp):
        if _FAKE_RELEASE_FLAGS['switch_fail']:
            return {'ok': False, 'error': 'fake switch red'}
        data = Path(data_dir)
        venvs = data / 'venvs'
        venvs.mkdir(parents=True, exist_ok=True)
        (venvs / str(stamp) / 'bin').mkdir(parents=True, exist_ok=True)
        link = venvs / 'current'
        previous = ''
        try:
            if link.is_symlink():
                previous = Path(os.readlink(link)).name
        except OSError:
            previous = ''
        temp = venvs / f'.current-test-{os.getpid()}'
        try:
            if temp.exists() or temp.is_symlink():
                temp.unlink()
            os.symlink(str(stamp), temp)
            if link.is_dir() and not link.is_symlink():
                link.rmdir()
            os.replace(temp, link)
        except OSError:
            pass
        return {'ok': True, 'previous': previous}

    def probe(python, timeout=None, isolated=False):
        if _FAKE_RELEASE_FLAGS['probe_red']:
            return {'ok': False, 'detail': 'fake environment probe red'}
        if _FAKE_RELEASE_FLAGS['live_red'] and '/current/' in str(python):
            return {'ok': False, 'detail': 'fake live probe red'}
        return {'ok': True, 'detail': ''}

    monkeypatch.setattr(dl, 'claude_plugin_venv_release_build', build)
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_switch', switch)
    monkeypatch.setattr(dl, 'claude_plugin_venv_probe', probe)
    monkeypatch.setattr(dl, 'claude_plugin_venv_python_path',
                        lambda data: Path(data) / 'venvs' / 'current' / 'bin' / 'python')



# ————— helpers —————

_RELEASE_BACKEND = '''import base64, hashlib, pathlib, re, zipfile


def _meta():
    text = pathlib.Path('pyproject.toml').read_text(encoding='utf-8')
    name = re.search(r'(?m)^name\\s*=\\s*"([^"]+)"', text).group(1)
    version = re.search(r'(?m)^version\\s*=\\s*"([^"]+)"', text).group(1)
    return name, version


def get_requires_for_build_wheel(config_settings=None):
    return []


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    name, version = _meta()
    dist = name.replace('-', '_')
    root = pathlib.Path('.')
    files = []
    for path in sorted(root.rglob('*.py')):
        if path.name == 'backend.py':
            continue
        files.append((path.as_posix(), path.read_bytes()))
    points = root / 'entry_points.txt'
    if points.is_file():
        files.append((f'{dist}-{version}.dist-info/entry_points.txt', points.read_bytes()))
    metadata = f'Metadata-Version: 2.1\\nName: {name}\\nVersion: {version}\\n'.encode()
    files.append((f'{dist}-{version}.dist-info/METADATA', metadata))
    files.append((f'{dist}-{version}.dist-info/WHEEL',
                  b'Wheel-Version: 1.0\\nGenerator: tiny\\nRoot-Is-Purelib: true\\n'
                  b'Tag: py3-none-any\\n'))
    records = []
    for rel, data in files:
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()
        records.append(f'{rel},sha256={digest},{len(data)}')
    records.append(f'{dist}-{version}.dist-info/RECORD,,')
    wheel = pathlib.Path(wheel_directory) / f'{dist}-{version}-py3-none-any.whl'
    with zipfile.ZipFile(wheel, 'w') as z:
        for rel, data in files:
            z.writestr(rel, data)
        z.writestr(f'{dist}-{version}.dist-info/RECORD', '\\n'.join(records) + '\\n')
    return wheel.name
'''


def _make_release_package(root, name, version, modules=None, dependencies=(),
                          pinned='', profile=None, entry_points=''):
    """A tiny installable package on master with a local bare origin and a full commit."""
    root.mkdir(parents=True)
    (root / 'backend.py').write_text(_RELEASE_BACKEND, encoding='utf-8')
    (root / 'pyproject.toml').write_text(
        '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n\n'
        f'[project]\nname = "{name}"\nversion = "{version}"\n'
        f'dependencies = {json.dumps(list(dependencies))}\n', encoding='utf-8')
    for rel, text in (modules or {f'{name.replace("-", "_")}/__init__.py':
                                   f'VALUE = "{version}"\n'}).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    if pinned:
        (root / 'requirements-pinned.txt').write_text(pinned, encoding='utf-8')
    if entry_points:
        (root / 'entry_points.txt').write_text(entry_points, encoding='utf-8')
    if profile is not None:
        _write_profile_file(root, **profile)
    _git(root, 'init', '-q', '-b', 'master')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'package')
    bare = _bare(root.parent, root.name)
    _git(root, 'remote', 'add', 'origin', str(bare))
    _git(root, 'push', '-q', '-u', 'origin', 'master')
    return root, bare, _git(root, 'rev-parse', 'HEAD')


def _make_release_repo(tmp_path, name='demo', profile=None):
    """A core release repo whose package installs and whose probe imports both modules."""
    root = config_root_layer_checkout(__file__)
    assert root is not None, 'the test helper needs a layer checkout'
    systemd = root / 'clacoto-tools' / 'clacoto_tools' / 'systemd_'
    modules = {
        'clacoto/__init__.py': '__version__ = "0.1.0"\n',
        'clacoto/text_/__init__.py': '',
        'clacoto/text_/text_short.py': 'def text_short(value=""):\n    return value\n',
        'clacoto_tools/__init__.py': 'VALUE = "ok"\n',
        'clacoto_tools/systemd_/__init__.py': '',
        'clacoto_tools/systemd_/systemd_unit.py':
            (systemd / 'systemd_unit.py').read_text(encoding='utf-8'),
        'clacoto_tools/systemd_/systemd_service_record.py':
            (systemd / 'systemd_service_record.py').read_text(encoding='utf-8'),
    }
    repo, _bare_repo, _head = _make_release_package(
        tmp_path / name, 'clacoto', '0.1.0', modules=modules, profile=profile)
    return repo, _bare_repo


def _service_record(name, command='true', may_restart=True, wait_s=1, port=0,
                    health='', schedule='', env=None):
    """One real ServiceRecord for switch tests; `command` must exist in the fake runtime."""
    return ServiceRecord(name=name, description=f'{name} test service', command=command,
                         port=port, health=health, may_restart=may_restart, wait_s=wait_s,
                         schedule=schedule, env=env or {})

def _patch_service_discover(monkeypatch, records):
    """Return `records` from the switch's discovery seam, keeping install/restart real."""
    def discover(env_python, timeout, log=None):
        return list(records), ''
    monkeypatch.setattr(dsvc, '_ship_service_discover', discover)

def _make_service_package(root, name, version, port=0, health_version=None,
                          may_restart=True, wait_s=1, replaces=(), after_release='',
                          schedule='', env=None):
    """A tiny package that declares one real service record and its health server."""
    module = name.replace('-', '_')
    health_version = version if health_version is None else health_version
    replaces_repr = repr(tuple(replaces))
    env_repr = repr(dict(env or {}))
    service = f'''import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

from clacoto_tools.systemd_.systemd_service_record import ServiceRecord

VERSION = "{health_version}"
SERVICES = [ServiceRecord(
    name="{name}", description="{name} service", command="{name}-serve",
    port={port}, health="{"/health" if port else ""}", may_restart={may_restart},
    wait_s={wait_s}, schedule={schedule!r}, env={env_repr},
    replaces={replaces_repr}, after_release={after_release!r})]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default={port})
    args = parser.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({{"service": "{name}", "version": VERSION}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
'''
    modules = {
        f'{module}/__init__.py': '',
        f'{module}/service_/__init__.py': '',
        f'{module}/service_/service.py': service,
    }
    points = (f'[console_scripts]\n{name}-serve = {module}.service_.service:main\n\n'
              f'[clacoto.services]\n{name}.service_.service = '
              f'{module}.service_.service:SERVICES\n')
    return _make_release_package(root, name, version, modules=modules,
                                 entry_points=points)

def _add_registry_entry(claude_home, key, commit, version, install_path, **extra):
    """Add one installed plugin entry without overwriting the other extensions."""
    path = Path(claude_home) / 'plugins' / 'installed_plugins.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'plugins': {}}
    entry = {'installPath': str(install_path), 'gitCommitSha': commit, 'version': version}
    entry.update(extra)
    data.setdefault('plugins', {})[key] = [entry]
    path.write_text(json.dumps(data), encoding='utf-8')


def _use_real_release_env(monkeypatch):
    """Use the real plugin-venv functions on the test's temporary data."""
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_build',
                        claude_plugin_venv.claude_plugin_venv_release_build)
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_switch',
                        claude_plugin_venv.claude_plugin_venv_release_switch)
    real_probe = claude_plugin_venv.claude_plugin_venv_probe

    def probe(python, timeout=None, isolated=False):
        if _FAKE_RELEASE_FLAGS['probe_red']:
            return False, 'fake environment probe red'
        if _FAKE_RELEASE_FLAGS['live_red'] and '/current/' in str(python):
            return False, 'fake live probe red'
        return real_probe(python, timeout=timeout, isolated=isolated)

    monkeypatch.setattr(dl, 'claude_plugin_venv_probe', probe)
    monkeypatch.setattr(dl, 'claude_plugin_venv_python_path',
                        claude_plugin_venv.claude_plugin_venv_python_path)


def _hide_uv(monkeypatch, bin_dir):
    """Keep fake systemctl/claude on PATH but hide every uv so the builder uses the venv pip."""
    try:
        (Path(bin_dir) / 'uv').unlink()
    except FileNotFoundError:
        pass
    parts = [str(bin_dir)] + [one for one in os.environ.get('PATH', '').split(os.pathsep)
                              if one and not os.path.exists(os.path.join(one, 'uv'))]
    monkeypatch.setenv('PATH', os.pathsep.join(parts))


def _row(res, step):
    """The one row a step contributed."""
    rows = [one for one in res['steps'] if one['step'] == step]
    assert rows, f'no {step} row in {res["steps"]}'
    return rows[0]


def _cli(repo, *args, worktree_root=None, claude_home=None):
    """The CLI entry point, with temp paths injected; returns its exit code."""
    argv = [str(repo), *[str(one) for one in args],
            '--worktree-root', str(worktree_root or (repo.parent / 'base')),
            '--claude-home', str(claude_home or (repo.parent / 'claude'))]
    return ds._main(argv)


def _git(repo, *args, identity=None, check=True):
    """A git call that must succeed unless `check=False`; the test identity rides in the env."""
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                          env={**os.environ, **_IDENTITY, **(identity or {})}, timeout=60)
    if check:
        assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _commit(repo, rel, text, message, identity=None):
    """Write one file and commit it under the test identity (or the given one)."""
    path = Path(repo) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message, identity=identity)


def _bump_core_version(repo, old='0.1.0', new='0.2.0'):
    """Rewrite every declared core version place the synthetic repos carry."""
    for relative in ('pyproject.toml', '.claude-plugin/plugin.json', 'clacoto/__init__.py'):
        path = Path(repo) / relative
        if not path.is_file():
            continue
        text = path.read_text(encoding='utf-8')
        if old in text:
            path.write_text(text.replace(old, new), encoding='utf-8')


def _profile(extra=None):
    """The default synthetic check profile plus overrides.

    No check commands: one launcher starts every test, so the fixture profile carries
    only the keys a test names explicitly.
    """
    data = {}
    data.update(extra or {})
    return data


def _write_profile_file(repo, **extra):
    """Write `.clacoto/dsh.json` with the default checks and the given keys (no commit)."""
    path = Path(repo) / '.clacoto' / 'dsh.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_profile(extra)), encoding='utf-8')


def _make_repo(tmp_path, name='demo', remote=True, plugin=False, profile=None):
    """A synthetic repo on master with one base commit, optional plugin/profile, local bare remote."""
    repo = tmp_path / name
    profile = {} if profile is None else profile
    repo.mkdir(parents=True)
    _git(repo, 'init', '-q', '-b', 'master')
    _commit(repo, 'base.txt', 'base\n', 'base')
    _commit(repo, 'pyproject.toml',
            '[project]\nname = "clacoto"\nversion = "0.1.0"\n'
            'dependencies = []\n', 'package metadata')
    if plugin:
        manifest = repo / '.claude-plugin' / 'plugin.json'
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({'name': name, 'version': '0.1.0'}) + '\n',
                            encoding='utf-8')
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-qm', 'plugin manifest')
    _write_profile_file(repo, **profile)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'check profile')
    remote_dir = None
    if remote:
        remote_dir = _bare(tmp_path, name)
        _git(repo, 'remote', 'add', 'origin', str(remote_dir))
        _git(repo, 'push', '-q', '-u', 'origin', 'master')
    return repo, remote_dir


def _bare(tmp_path, name):
    """A local bare repo standing in for the origin."""
    remote = tmp_path / f'{name}.git'
    remote.mkdir(parents=True)
    _git(remote, 'init', '-q', '--bare')
    return remote


def _feature(repo, name='feature', rel='feature.txt', text='one\n'):
    """A feature branch one commit ahead of master, then back on master."""
    _git(repo, 'checkout', '-qb', name)
    _commit(repo, rel, text, 'feature work')
    _git(repo, 'checkout', '-q', 'master')


def _make_consumer(tmp_path, name='consumer', old='0' * 40, regen_goldens=None,
                   base_url='https://github.com/example/base'):
    """A consumer repo pinning the base repo twice (one with #subdirectory) and a local remote."""
    repo = tmp_path / name
    repo.mkdir(parents=True)
    _git(repo, 'init', '-q', '-b', 'master')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "consumer"\ndependencies = ["clacoto", "clacoto-tools"]\n\n'
        '[tool.uv.sources]\n'
        f'clacoto = {{ git = "{base_url}", rev = "{old}" }}\n'
        f'clacoto-tools = {{ git = "{base_url}", rev = "{old}", '
        'subdirectory = "clacoto-tools" }\n', encoding='utf-8')
    (repo / 'requirements-pinned.txt').write_text(
        f'clacoto @ git+{base_url}@{old}\n'
        f'clacoto-tools @ git+{base_url}@{old}#subdirectory=clacoto-tools\n', encoding='utf-8')
    (repo / 'uv.lock').write_text('version = 1\n', encoding='utf-8')
    _write_profile_file(repo, **({'regen_goldens': regen_goldens} if regen_goldens else {}))
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'consumer pins')
    remote = _bare(tmp_path, name)
    _git(repo, 'remote', 'add', 'origin', str(remote))
    _git(repo, 'push', '-q', '-u', 'origin', 'master')
    return repo, remote


def _registry(claude_home, key, commit, version):
    """Write a minimal installed_plugins.json the way a Claude install records a plugin."""
    path = Path(claude_home) / 'plugins' / 'installed_plugins.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    install = Path(claude_home) / 'plugins' / 'cache' / 'demo' / commit
    install.mkdir(parents=True, exist_ok=True)
    data = {'plugins': {key: [{'installPath': str(install),
                               'gitCommitSha': commit, 'version': version}]}}
    path.write_text(json.dumps(data), encoding='utf-8')


def _fake_bins(tmp_path, monkeypatch):
    """Small fake `claude`, `uv` and `systemctl` on PATH; each records its invocation."""
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir(exist_ok=True)
    claude = bin_dir / 'claude'
    claude.write_text('''#!/usr/bin/env python3
import json, os, subprocess, sys
args = sys.argv[1:]
with open(os.environ.get('FAKE_TOOL_LOG', os.devnull), 'a') as log:
    log.write('claude ' + ' '.join(args) + '\\n')
if args[:3] == ['plugin', 'marketplace', 'update']:
    sys.exit(0)
if args[:2] == ['plugin', 'update']:
    if os.environ.get('FAKE_CLAUDE_FAIL'):
        print('fake claude update failed', file=sys.stderr)
        sys.exit(3)
    repo = os.environ.get('FAKE_CLAUDE_REPO', '')
    sha = subprocess.check_output(['git', '-C', repo, 'rev-parse', 'HEAD'],
                                  text=True).strip()
    key = args[2]
    home = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')
    path = os.path.join(home, 'plugins', 'installed_plugins.json')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    version = os.environ.get('FAKE_CLAUDE_VERSION', '1.0.0')
    install = os.path.join(home, 'plugins', 'cache', 'demo', sha)
    os.makedirs(install, exist_ok=True)
    data = {'plugins': {key: [{'installPath': install,
                               'gitCommitSha': sha, 'version': version}]}}
    with open(path, 'w') as handle:
        json.dump(data, handle)
    sys.exit(0)
sys.exit(2)
''', encoding='utf-8')
    uv = bin_dir / 'uv'
    uv.write_text('''#!/bin/sh
if [ -n "$FAKE_TOOL_LOG" ]; then echo "uv $*" >> "$FAKE_TOOL_LOG"; fi
if [ -n "$FAKE_UV_FAIL" ]; then echo "fake uv failure" >&2; exit 4; fi
if [ "$1" = "lock" ]; then touch uv.lock; fi
exit 0
''', encoding='utf-8')
    systemctl = bin_dir / 'systemctl'
    systemctl.write_text('''#!/usr/bin/env python3
import json
import os
import shlex
import sys
import time

args = sys.argv[1:]
log = os.environ.get('FAKE_TOOL_LOG')
if log:
    with open(log, 'a', encoding='utf-8') as handle:
        handle.write('systemctl ' + ' '.join(args) + '\\n')
if os.environ.get('FAKE_SYSTEMCTL_SLEEP'):
    time.sleep(float(os.environ['FAKE_SYSTEMCTL_SLEEP']))
state_path = os.environ.get('FAKE_SYSTEMD_STATE') or os.path.join(
    os.path.expanduser('~'), '.fake-systemd-state.json')
try:
    with open(state_path, encoding='utf-8') as handle:
        state = json.load(handle)
except (OSError, ValueError):
    state = {'units': {}, 'next_pid': 4321}
state.setdefault('units', {})
state.setdefault('next_pid', 4321)
words = list(args)
if words[:1] == ['--user']:
    words = words[1:]
command = words[0] if words else ''
unit = words[1] if len(words) > 1 and not words[1].startswith('--') else ''
unit_dir = os.path.join(os.path.expanduser('~'), '.config', 'systemd', 'user')
unit_file = os.path.join(unit_dir, unit) if unit else ''
props = [one.split('=', 1)[1] for one in words if one.startswith('--property=')]
values = {}, {}

def load(unit):
    if unit in state['units']:
        return state['units'][unit]
    exists = bool(unit_file and os.path.isfile(unit_file))
    entry = {'UnitFileState': 'enabled' if exists else 'disabled',
             'ActiveState': 'active' if exists else 'inactive',
             'MainPID': 4321 if exists else 0,
             'ExecMainStartTimestampMonotonic': '1000' if exists else '0'}
    state['units'][unit] = entry
    return entry

def save():
    with open(state_path, 'w', encoding='utf-8') as handle:
        json.dump(state, handle)

def new_process(entry):
    if os.environ.get('FAKE_SYSTEMD_SAME_PROCESS'):
        if not entry.get('MainPID'):
            entry['MainPID'] = 4321
            entry['ExecMainStartTimestampMonotonic'] = '1000'
        return
    pid = int(state.get('next_pid') or 4321)
    state['next_pid'] = pid + 1
    entry['MainPID'] = pid
    entry['ExecMainStartTimestampMonotonic'] = str(time.monotonic_ns())

if command == 'show':
    entry = load(unit)
    text = ''
    if unit_file and os.path.isfile(unit_file):
        with open(unit_file, encoding='utf-8') as handle:
            text = handle.read()
    exec_start = ''
    for line in text.splitlines():
        if line.startswith('ExecStart='):
            exec_start = line.split('=', 1)[1]
            break
    if not exec_start:
        exec_start = '/data/venvs/current/bin/python -m service'
    values_map = dict(entry)
    # The shape the real systemctl prints: words joined by a space, quotes gone.
    argv = shlex.split(exec_start)
    values_map['ExecStart'] = (
        f"{{ path={argv[0]} ; argv[]={' '.join(argv)} ; ignore_errors=no ; "
        "start_time=[n/a] ; stop_time=[n/a] ; pid=0 ; code=(null) ; status=0/0 }")
    if '--value' in words:
        for prop in props or ['ActiveState']:
            print(values_map.get(prop, ''))
    else:
        for prop in props or ['ActiveState', 'MainPID']:
            print(f'{prop}={values_map.get(prop, "")}')
    sys.exit(0)

if command == 'daemon-reload':
    sys.exit(0)

if command in ('enable', 'disable'):
    entry = load(unit)
    entry['UnitFileState'] = 'enabled' if command == 'enable' else 'disabled'
    if '--now' in words:
        if command == 'enable':
            entry['ActiveState'] = 'active'
            new_process(entry)
        else:
            entry['ActiveState'] = 'inactive'
            entry['MainPID'] = 0
    save()
    sys.exit(0)

if command == 'restart':
    entry = load(unit)
    entry['ActiveState'] = 'active'
    new_process(entry)
    save()
    sys.exit(0)

if command == 'start':
    entry = load(unit)
    entry['ActiveState'] = 'active'
    new_process(entry)
    save()
    sys.exit(0)

if command == 'stop':
    if unit in state['units']:
        entry = state['units'][unit]
        entry['ActiveState'] = 'inactive'
        entry['MainPID'] = 0
        save()
    sys.exit(0)

sys.exit(0)
''', encoding='utf-8')
    for one in (claude, uv, systemctl):
        one.chmod(0o755)
    monkeypatch.setenv('PATH', str(bin_dir) + os.pathsep + os.environ.get('PATH', ''))
    monkeypatch.setenv('FAKE_SYSTEMD_STATE', str(tmp_path / 'fake-systemd-state.json'))
    return bin_dir


def _ship_machine_state(data_dir, claude_home=None):
    """One comparable snapshot of the (fake) machine: current link, units, services,
    plugin copies and release-list results. Equality means the machine is wholly alike."""
    data = Path(data_dir)
    link = data / 'venvs' / 'current'
    if link.is_symlink():
        target = Path(os.readlink(link)).name
        kind = 'link' if (data / 'venvs' / target).is_dir() else 'dangling'
        current = {'kind': kind, 'target': target}
    elif link.is_dir():
        current = {'kind': 'dir', 'target': ''}
    elif link.exists():
        current = {'kind': 'file', 'target': ''}
    else:
        current = {'kind': 'missing', 'target': ''}
    # `_isolated_home` puts HOME into the test's folder, and the fake systemd keeps its state beside it.
    state_path = Path(os.environ['HOME']).parent / 'fake-systemd-state.json'
    try:
        fake_state = json.loads(state_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        fake_state = {}
    fake_units = fake_state.get('units') if isinstance(fake_state, dict) else {}
    unit_dir = Path(os.environ.get('HOME') or '') / '.config' / 'systemd' / 'user'
    units = {}
    if unit_dir.is_dir():
        for path in sorted(unit_dir.iterdir()):
            if path.suffix not in ('.service', '.timer') or not path.is_file():
                continue
            entry = fake_units.get(path.name) if isinstance(fake_units, dict) else None
            entry = entry if isinstance(entry, dict) else {}
            units[path.name] = {
                'text': path.read_bytes(),
                'enabled': entry.get('UnitFileState') in ('enabled', 'enabled-runtime') if entry else None,
                'active': entry.get('ActiveState') == 'active' if entry else None,
                'pid': entry.get('MainPID', 0) if entry else 0,
            }
    releases = {}
    release_dir = data / 'releases'
    if release_dir.is_dir():
        for path in sorted(release_dir.glob('*.json')):
            try:
                payload = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                payload = {}
            if isinstance(payload, dict):
                releases[path.stem] = {
                    'result': str(payload.get('result') or ''),
                    'reason': str(payload.get('reason') or ''),
                    'previous': str(payload.get('previous') or ''),
                    'after_switch': dict(payload.get('after_switch') or {}),
                }
            else:
                releases[path.stem] = {'result': '', 'reason': '', 'previous': '', 'after_switch': {}}
    current_payload = {}
    if current.get('target'):
        try:
            current_payload = json.loads((release_dir / f"{current['target']}.json").read_text(encoding='utf-8'))
        except (OSError, ValueError):
            current_payload = {}
    packages = current_payload.get('packages') if isinstance(current_payload, dict) else []
    services = {}
    for unit, entry in units.items():
        name = unit.rsplit('.', 1)[0]
        version = ''
        for package in packages or []:
            pname = str(package.get('name') or '')
            if name == pname or name.startswith(pname + '-'):
                version = str(package.get('version') or '')
        services[unit] = {'active': entry.get('active'), 'pid': entry.get('pid'), 'version': version}
    home = Path(claude_home) if claude_home else Path(
        os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))
    registry_path = home / 'plugins' / 'installed_plugins.json'
    if registry_path.is_file():
        try:
            registry_data = json.loads(registry_path.read_text(encoding='utf-8'))
            plugins = registry_data.get('plugins') if isinstance(registry_data, dict) else None
            plugins = plugins if isinstance(plugins, dict) else {}
            plugins = {key: [{'commit': str(e.get('gitCommitSha') or ''),
                              'version': str(e.get('version') or ''),
                              'installPath': str(e.get('installPath') or '')}
                             for e in (raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else [])
                             if isinstance(e, dict)]
                       for key, raw in sorted(plugins.items())}
        except (OSError, ValueError):
            plugins = {'raw': registry_path.read_bytes()}
    else:
        plugins = {}
    generations = []
    venvs = data / 'venvs'
    if venvs.is_dir():
        generations = sorted(one.name for one in venvs.iterdir()
                             if one.is_dir() and not one.is_symlink())
    return {'current': current, 'units': units, 'services': services,
            'plugins': plugins, 'releases': releases, 'generations': generations}

__all__ = [
    '_release_mark_off','_ship_machine_state', '_FAKE_RELEASE_FLAGS', '_isolated_home', '_fake_release_env', '_make_release_package', '_make_release_repo', '_service_record', '_patch_service_discover', '_make_service_package', '_add_registry_entry', '_use_real_release_env', '_hide_uv', '_row', '_cli', '_git', '_commit', '_bump_core_version', '_profile', '_write_profile_file', '_make_repo', '_bare', '_feature', '_make_consumer', '_registry', '_fake_bins', '_IDENTITY']
