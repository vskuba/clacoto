"""`project_worktree_test`: docker and git are stand-ins, the file system is real (tmp_path).

There is no live docker: the whole container mechanics is covered by a double of `subprocess.run`,
`git` by a double of `config_root_git`, HTTP by a double of `http_pool_client`. What gets checked are
the module's decisions: parsing `compose ps` (the ports line is a string, not a list!), the choice
of `restart` over `up` by the sign of being raised, the image name for a build-only service, the
copy at `/app` instead of the main checkout, a secret through a 600 env file rather than argv, the
symlinks of the links, the `PYTHONPATH` shim for empty submodules, and container cleanup under any
outcome.
"""
import asyncio
import contextlib
import json
import os
import subprocess
from pathlib import Path

import pytest

import clacoto.project.project_worktree as pwt


# ————— parsing the `compose ps` lines —————

def test_name_prefers_service_and_strips_slash_from_names():
    assert pwt._name({'Service': 'uvicorn_task', 'Names': ['/app-x-1']}) == 'uvicorn_task'
    assert pwt._name({'Names': ['/app-x-1']}) == 'app-x-1'    # the old format — a name with a `/`
    assert pwt._name({}) == ''


def test_found_matches_substring():
    rows = [_row('uvicorn'), _row('uvicorn_task')]
    assert pwt._found(rows, 'uvicorn_task')['Service'] == 'uvicorn_task'
    assert pwt._found(rows, 'absent') == {}


def test_base_reads_published_port_from_the_ports_string():
    """⚠ `Ports` is the string `'0.0.0.0:8013->8000/tcp, ...'`: walking it by characters lost the port."""
    row = _row(ports='0.0.0.0:8013->8000/tcp, [::]:8013->8000/tcp')
    assert pwt._base(row) == 'http://127.0.0.1:8013'
    assert pwt._base({'Service': 's', 'Ports': ['0.0.0.0:49001->8000/tcp']}) == \
        'http://127.0.0.1:49001'                              # a list happens too


def test_base_without_published_port_is_error():
    with pytest.raises(ValueError, match='uvicorn_task'):
        pwt._base(_row(ports=''))


# ————— the main checkout root —————

def test_main_of_uses_the_common_git_of_the_given_checkout(tmp_path, monkeypatch):
    main = tmp_path / 'main'
    monkeypatch.setattr(pwt, 'config_root_git', lambda cwd, *args: str(main / '.git'))
    assert pwt._main_of(tmp_path / 'wt') == main
    monkeypatch.setattr(pwt, 'config_root_git', lambda cwd, *args: '')
    assert pwt._main_of(tmp_path / 'wt') == tmp_path / 'wt'  # outside git — its own root


# ————— links and empty submodules —————

def test_ensure_links_symlinks_only_what_the_copy_lacks(tmp_path):
    repo, wt = tmp_path / 'repo', tmp_path / 'wt'
    (repo / 'clacoto').mkdir(parents=True)
    (repo / '.env').write_text('x\n', encoding='utf-8')
    wt.mkdir()
    (wt / 'clacoto').mkdir()                              # a directory of its own — leave it be
    (wt / '.env.local').write_text('own\n', encoding='utf-8')
    pwt._ensure_links(wt, repo, ('.env', '.env.local', '.venv', 'clacoto'))
    assert (wt / '.env').is_symlink() and (wt / '.env').resolve() == (repo / '.env')
    assert (wt / '.env.local').read_text() == 'own\n'        # an existing file is not overwritten
    assert (wt / 'clacoto').is_dir() and not (wt / 'clacoto').is_symlink()
    assert not (wt / '.venv').exists()                       # the main one lacks it — nothing to link


def test_empty_submodules_lists_only_empty_dirs_with_content_in_main(tmp_path, monkeypatch):
    repo, wt = tmp_path / 'repo', tmp_path / 'wt'
    monkeypatch.setattr(pwt, 'config_root_git', lambda cwd, *args:
                        'submodule.a.path src/a\nsubmodule.b.path src/b')
    (wt / 'src' / 'a').mkdir(parents=True)
    (repo / 'src' / 'a').mkdir(parents=True)
    (wt / 'src' / 'b').mkdir(parents=True)
    (repo / 'src' / 'b').mkdir(parents=True)
    (wt / 'src' / 'b' / 'file.py').write_text('', encoding='utf-8')   # non-empty — not a substitution
    (wt / 'clacoto').mkdir()
    (repo / 'clacoto').mkdir()
    assert pwt._empty_submodules(wt, repo) == ['src/a', 'clacoto']


def test_empty_submodules_ignores_missing_in_main(tmp_path, monkeypatch):
    repo, wt = tmp_path / 'repo', tmp_path / 'wt'
    monkeypatch.setattr(pwt, 'config_root_git', lambda cwd, *args: 'submodule.a.path src/a')
    (wt / 'src' / 'a').mkdir(parents=True)                   # the copy has it, the main checkout does not
    assert pwt._empty_submodules(wt, repo) == []


# ————— the host PYTHONPATH and the shim —————

def test_host_pythonpath_shims_shared_and_maps_app_entries(tmp_path):
    repo, shim = tmp_path / 'repo', tmp_path / 'shim'
    shim.mkdir()
    (repo / 'clacoto').mkdir(parents=True)
    spec = {'environment': {'PYTHONPATH': '/app:/app/clacoto:/app/src'}}
    got = pwt._host_pythonpath(spec, repo, ['clacoto'], str(shim), '/inherited')
    parts = got.split(os.pathsep)
    assert parts[0] == str(shim) and str(repo / 'clacoto') in parts
    assert parts[-1] == '/inherited'
    assert os.readlink(os.path.join(shim, 'clacoto')) == str(repo / 'clacoto')


def test_host_pythonpath_does_not_remap_plain_app(tmp_path):
    """/app on its own is not a submodule: only the shim plus the inherited part."""
    shim = tmp_path / 'shim'
    shim.mkdir()
    got = pwt._host_pythonpath({'environment': {'PYTHONPATH': '/app'}},
                               tmp_path, [], str(shim), '/inh')
    assert got == f'{shim}{os.pathsep}/inh'


def test_container_pythonpath_prefers_service_spec(monkeypatch):
    def run(argv, *a, **kw):
        raise AssertionError('the image is not asked for when PYTHONPATH is described in the service')

    monkeypatch.setattr(pwt.subprocess, 'run', run)
    assert pwt._container_pythonpath({'environment': {'PYTHONPATH': '/a:/b'}}) == '/a:/b'


def test_container_pythonpath_falls_to_image_env(monkeypatch):
    calls, _, _ = _fake(monkeypatch)
    assert pwt._container_pythonpath({'image': 'img'}) == '/img/app'
    assert any(a[:3] == ['docker', 'image', 'inspect'] for a, _ in calls)


def test_container_pythonpath_empty_when_nowhere(monkeypatch):
    def run(argv, *a, **kw):
        return subprocess.CompletedProcess(argv, 0, 'PATH=/usr/bin\n', '')

    monkeypatch.setattr(pwt.subprocess, 'run', run)
    assert pwt._container_pythonpath({'image': 'img'}) == ''


# ————— the service description and starting the container —————

def test_service_spec_names_build_only_image_and_resolves_network(tmp_path, monkeypatch):
    repo, wt, config = _scene(tmp_path, monkeypatch)
    calls, _, _ = _fake(monkeypatch, config=config())
    spec, network = pwt._service_spec(repo, 'uvicorn_task', wt)
    assert spec['image'] == 'app-uvicorn_task' and network == 'app_net'
    _, kwargs = next(item for item in calls
                     if item[0][:2] == ['docker', 'compose'] and 'config' in item[0])
    assert kwargs['env'][pwt.PROJECT_WORKTREE_DIR_VAR] == str(wt)   # the task directory was passed


def test_service_spec_without_service_is_error(tmp_path, monkeypatch):
    repo, wt, config = _scene(tmp_path, monkeypatch)
    cfg = config()
    cfg['services'] = {'nginx': {'image': 'nginx'}}
    _fake(monkeypatch, config=cfg)
    with pytest.raises(ValueError, match='in the compose of the main checkout'):
        pwt._service_spec(repo, 'uvicorn_task', wt)


def test_build_only_service_image_defaults_to_project_name(tmp_path, monkeypatch):
    repo, wt, config = _scene(tmp_path, monkeypatch)
    cfg = config()
    cfg['name'] = ''
    cfg['services']['uvicorn_task'] = {'build': {'context': '.'},
                                       'volumes': [], 'networks': {}}
    _fake(monkeypatch, config=cfg)
    spec, _ = pwt._service_spec(repo, 'uvicorn_task', wt)
    assert spec['image'] == f'{repo.name.lower()}-uvicorn_task'


def test_run_container_mounts_copy_and_hides_secrets_from_argv(tmp_path, monkeypatch):
    repo, wt, config = _scene(tmp_path, monkeypatch)
    calls, envs, _ = _fake(monkeypatch)
    pwt._run_container('svc-abc', config()['services']['uvicorn_task'],
                       'app_net', wt, ['clacoto'])
    run, kwargs = next(item for item in calls if item[0][:2] == ['docker', 'run'])
    joined = ' '.join(run)
    assert run[1:3] == ['run', '-d'] and run[4] == 'svc-abc'
    assert '-p' in run and '127.0.0.1::8000' in run
    assert f'{wt}:/app' in run and f'{repo}:/app' not in run        # the code comes from the copy
    assert f'{repo}/clacoto:/app/clacoto' in run              # the gitlink comes from the main checkout
    assert run[run.index('--network') + 1] == 'app_net'
    assert run[run.index('--add-host') + 1] == 'db:10.0.0.5'         # host=addr → host:addr
    assert run[-3:] == ['sh', '-c', 'uvicorn x:app']                 # the service command as it is
    assert 'p w' not in joined                                       # the secret is not in the command line
    text, mode = envs[0]
    assert 'MULTI' not in text                                       # multiline values do not go into the env file
    assert 'DB_PASS=p w' in text
    assert mode == 0o600                                             # and the file is 600
    env_file = run[run.index('--env-file') + 1]
    assert not os.path.exists(env_file)                              # and the file is deleted after the launch


def test_give_back_chowns_root_files_but_prunes_shared(tmp_path, monkeypatch):
    calls, _, _ = _fake(monkeypatch)
    pwt._give_back('svc-abc', ['clacoto'])
    run, _ = next(item for item in calls if item[0][:2] == ['docker', 'exec'])
    script = run[-1]
    assert run[2] == 'svc-abc'
    assert '-path /app/clacoto -prune' in script          # what is mounted is not touched
    assert '-user 0' in script and f'chown {os.getuid()}:{os.getgid()}' in script


# ————— waiting for health —————

def test_alive_accepts_any_http_answer(tmp_path, monkeypatch):
    """Under a guardian even 401 is a sign of life; what is waited for is any answer, not 2xx."""
    monkeypatch.setattr(pwt, 'http_pool_client', _http(fails=1))

    async def fast(_):
        pass

    monkeypatch.setattr(pwt.asyncio, 'sleep', fast)
    assert asyncio.run(pwt._alive('http://127.0.0.1:8013', timeout=5)) == \
        'http://127.0.0.1:8013'


def test_alive_timeout_names_the_base_and_last_error(monkeypatch):
    monkeypatch.setattr(pwt, 'http_pool_client', _http(fails=10 ** 9))
    with pytest.raises(TimeoutError, match='gave no sign of life'):
        asyncio.run(pwt._alive('http://127.0.0.1:8013', timeout=0))


def test_published_reads_host_loop_port(monkeypatch):
    calls, _, _ = _fake(monkeypatch, port='0.0.0.0:49001')
    assert pwt._published('svc-abc') == 'http://127.0.0.1:49001'


def test_published_without_port_is_error(monkeypatch):
    _fake(monkeypatch, port='')
    with pytest.raises(ValueError, match='has no published port'):
        pwt._published('svc-abc')


# ————— up / down —————

def test_up_restarts_existing_service_and_passes_worktree_dir(tmp_path, monkeypatch):
    repo, wt = tmp_path / 'repo', tmp_path / 'wt'
    repo.mkdir()
    wt.mkdir()
    (repo / '.env').write_text('x\n', encoding='utf-8')
    monkeypatch.setattr(pwt, 'config_root_git', lambda cwd, *args: str(repo / '.git'))
    monkeypatch.setattr(pwt, 'http_pool_client', _http())
    calls, _, _ = _fake(monkeypatch, ps_rows=[_row()])
    base = asyncio.run(pwt.project_worktree_up(str(wt)))
    assert base == 'http://127.0.0.1:8013'
    restart = next(a for a, kw in calls if a[:2] == ['docker', 'compose'] and 'restart' in a)
    assert restart[2] == 'restart' and restart[3] == 'uvicorn_task'
    _, kwargs = next(item for item in calls if item[0] == restart)
    assert kwargs['env'][pwt.PROJECT_WORKTREE_DIR_VAR] == str(wt.resolve())
    assert not any(a[:3] == ['docker', 'compose', 'up'] for a, kw in calls)
    assert (wt / '.env').is_symlink()                        # the links are checked before the raise


def test_up_without_running_service_starts_with_up_dash_d(tmp_path, monkeypatch):
    repo, wt = tmp_path / 'repo', tmp_path / 'wt'
    repo.mkdir()
    wt.mkdir()
    (repo / '.env').write_text('x\n', encoding='utf-8')
    monkeypatch.setattr(pwt, 'config_root_git', lambda cwd, *args: str(repo / '.git'))
    monkeypatch.setattr(pwt, 'http_pool_client', _http())
    calls, _, _ = _fake(monkeypatch, ps_rows=[], ps_after=[_row()])
    base = asyncio.run(pwt.project_worktree_up(str(wt)))
    assert base == 'http://127.0.0.1:8013'
    up = next(a for a, kw in calls if a[:3] == ['docker', 'compose', 'up'])
    assert up[3:5] == ['-d', 'uvicorn_task']


def test_up_php_project_raises_main_stack_not_uvicorn(tmp_path, monkeypatch):
    """A PHP/Symfony copy: `uvicorn_task` is a foreign service; the stack of the main checkout is raised, no links are glued."""
    repo, wt = tmp_path / 'app', tmp_path / 'wt'
    repo.mkdir()
    wt.mkdir()
    (repo / 'composer.json').write_text('{}\n', encoding='utf-8')
    (repo / '.env').write_text('x\n', encoding='utf-8')
    monkeypatch.setattr(pwt, 'config_root_git', lambda cwd, *args: str(repo / '.git'))
    seen = []
    monkeypatch.setattr(pwt, 'php_worktree_up',
                        lambda root, worktree='': seen.append(root) or 'the stack is raised')
    calls, _, _ = _fake(monkeypatch, config={'services': {'php-fpm': {'image': 'app-php-fpm'}}})
    answer = asyncio.run(pwt.project_worktree_up(str(wt)))
    assert answer == 'the stack is raised' and seen == [str(repo.resolve())]
    assert not any(a[:3] == ['docker', 'compose', 'up'] for a, kw in calls)   # uvicorn_task was not touched
    assert not any('uvicorn_task' in ' '.join(a) for a, kw in calls)
    assert not (wt / '.env').exists()               # the python links are not needed by a PHP copy


def test_up_service_present_stays_on_old_path_even_with_composer(tmp_path, monkeypatch):
    """Composer.json plus a service in compose — the usual path: the PHP branch only when the service is absent altogether."""
    repo, wt = tmp_path / 'app', tmp_path / 'wt'
    repo.mkdir()
    wt.mkdir()
    (repo / 'composer.json').write_text('{}\n', encoding='utf-8')
    monkeypatch.setattr(pwt, 'config_root_git', lambda cwd, *args: str(repo / '.git'))
    monkeypatch.setattr(pwt, 'http_pool_client', _http())
    calls, _, _ = _fake(monkeypatch, ps_rows=[], ps_after=[_row()],
                        config={'services': {'uvicorn_task': {'image': 'app-uvicorn'}}})
    base = asyncio.run(pwt.project_worktree_up(str(wt)))
    assert base == 'http://127.0.0.1:8013'
    up = next(a for a, kw in calls if a[:3] == ['docker', 'compose', 'up'])
    assert up[3:5] == ['-d', 'uvicorn_task']


def test_down_stops_and_removes_the_found_service(tmp_path, monkeypatch):
    repo = tmp_path / 'repo'
    repo.mkdir()
    monkeypatch.setattr(pwt, 'config_root_git', lambda cwd, *args: str(repo / '.git'))
    calls, _, _ = _fake(monkeypatch, ps_rows=[_row('uvicorn_task-abc')])
    answer = pwt.project_worktree_down('uvicorn_task')
    assert 'uvicorn_task-abc' in answer
    verbs = [a[2] for a, kw in calls if a[:2] == ['docker', 'compose'] and a[2] != 'ps']
    assert verbs == ['stop', 'rm']
    assert all('uvicorn_task-abc' in a for a, kw in calls
               if a[:2] == ['docker', 'compose'] and a[2] != 'ps')


# ————— project_worktree_test: one's own server, the suite against it, cleanup —————

def test_worktree_test_runs_suite_on_own_container(tmp_path, monkeypatch):
    repo, wt, config = _scene(tmp_path, monkeypatch)
    calls, envs, py = _fake(monkeypatch, config=config())
    result = pwt.project_worktree_test(['tests/test_a.py'], str(wt), timeout=2)
    assert result['code'] == 5 and result['base'] == 'http://127.0.0.1:49001'
    assert '5 failed' in result['output']

    run, _ = next(item for item in calls if item[0][:2] == ['docker', 'run'])
    assert f'{wt}:/app' in run and f'{repo}/clacoto:/app/clacoto' in run
    assert 'app-uvicorn_task' in run

    assert py['env']['BASE_URL'] == 'http://127.0.0.1:49001'
    assert py['cwd'] == str(wt)
    assert py['argv'][3] == 'tests/test_a.py' and '-q' in py['argv']
    path_parts = py['env']['PYTHONPATH'].split(os.pathsep)
    assert path_parts[0] == py['shim'] and py['shim_link'] == str(repo / 'clacoto')
    assert str(repo / 'clacoto') in path_parts
    assert not os.path.exists(py['shim'])                           # the shim is gone

    assert any(a[:3] == ['docker', 'rm', '-f'] and a[3].startswith('uvicorn_task-')
               for a, kw in calls)                            # the container is taken down


def test_worktree_test_cleans_up_when_server_never_wakes(tmp_path, monkeypatch):
    repo, wt, config = _scene(tmp_path, monkeypatch)
    calls, _, _ = _fake(monkeypatch, config=config(), logs='ModuleNotFoundError: x\n')
    monkeypatch.setattr(pwt, 'http_pool_client', _http(fails=10 ** 9))

    async def fast(_):
        pass

    monkeypatch.setattr(pwt.asyncio, 'sleep', fast)
    with pytest.raises(TimeoutError) as err:
        pwt.project_worktree_test(['tests'], str(wt), timeout=0.05)
    assert 'the container journal' in str(err.value)
    assert 'ModuleNotFoundError' in str(err.value)
    assert any(a[:3] == ['docker', 'rm', '-f'] for a, kw in calls)   # it still cleaned up after itself


def _row(service='uvicorn_task', ports='0.0.0.0:8013->8000/tcp'):
    return {'Service': service, 'Name': f'app-{service}-1', 'Ports': ports}


def _http(fails=0):
    """A double of `http_pool_client`: the first `fails` requests get connection refused."""
    left = {'n': fails}

    @contextlib.asynccontextmanager
    async def client(**kw):
        class C:
            async def get(self, url):
                if left['n'] > 0:
                    left['n'] -= 1
                    raise ConnectionRefusedError('refused')

        yield C()

    return client


def _fake(monkeypatch, *, ps_rows=(), ps_after=None, config=None, port='0.0.0.0:49001',
          logs='traceback in container\n', py_rc=5, py_out='5 failed\n', py_err=''):
    """A stand-in for all `subprocess.run` of the module: docker by its words, pytest as a process.

    Returns: `calls` — every call; `envs` — the env file texts; `py` — the last suite launch
    (argv, kwargs, a snapshot of the shim at the moment of the launch). A `git` call that was not
    stood in for — a test error.
    """
    calls, envs, py = [], [], {}
    state = {'ps': 0}

    def run(argv, *args, **kwargs):
        argv = [str(item) for item in argv]
        calls.append((argv, kwargs))
        if argv[0] == 'git':
            raise AssertionError('git must go through config_root_git')
        if argv[:2] == ['docker', 'compose']:
            if '--services' in argv:
                return subprocess.CompletedProcess(
                    argv, 0, '\n'.join((config or {}).get('services', {})), '')
            if 'config' in argv:
                return subprocess.CompletedProcess(argv, 0, json.dumps(config or {}), '')
            is_ps = argv[2:3] == ['ps']
            rows = ps_rows if (ps_after is None or state['ps'] == 0) else ps_after
            if is_ps:
                state['ps'] += 1
            return subprocess.CompletedProcess(argv, 0,
                                               '\n'.join(json.dumps(r) for r in rows), '')
        if argv[:2] == ['docker', 'port']:
            return subprocess.CompletedProcess(argv, 0, port + '\n', '')
        if argv[:2] == ['docker', 'logs']:
            return subprocess.CompletedProcess(argv, 0, logs, '')
        if argv[:3] == ['docker', 'image', 'inspect']:
            return subprocess.CompletedProcess(argv, 0, 'PATH=/usr/bin\nPYTHONPATH=/img/app\n', '')
        if argv[:2] == ['docker', 'run'] and '--env-file' in argv:
            way = argv[argv.index('--env-file') + 1]
            envs.append((open(way, encoding='utf-8').read(),
                         os.stat(way).st_mode & 0o777))
        if argv[1:3] == ['-m', 'pytest']:
            shim = str(kwargs['env'].get('PYTHONPATH', '')).split(os.pathsep)[0]
            link = os.path.join(shim, 'clacoto')
            py.clear()
            py.update(argv=argv, shim=shim,
                      shim_link=os.readlink(link) if os.path.islink(link) else '', **kwargs)
            return subprocess.CompletedProcess(argv, py_rc, py_out, py_err)
        return subprocess.CompletedProcess(argv, 0, '', '')

    monkeypatch.setattr(pwt.subprocess, 'run', run)
    return calls, envs, py


def _scene(tmp_path, monkeypatch, *, gitmodules='submodule.clacoto.path Clacoto'):
    """A copy `wt` over the main checkout `repo`: an empty gitlink, `.venv` and `.env` in the main one."""
    repo, wt = tmp_path / 'repo', tmp_path / 'wt'
    (repo / '.venv' / 'bin').mkdir(parents=True)
    (repo / '.venv' / 'bin' / 'python3').write_text('', encoding='utf-8')
    (repo / '.env').write_text('SECRET_KEY=abc\n', encoding='utf-8')
    (repo / 'clacoto').mkdir()
    (repo / 'clacoto' / 'layer.py').write_text('', encoding='utf-8')
    wt.mkdir()
    (wt / 'clacoto').mkdir()                 # gitlink: `git worktree add` left it empty
    monkeypatch.setattr(pwt, 'config_root_git', lambda cwd, *args: (
        str(repo / '.git') if args and args[0] == 'rev-parse' else gitmodules))

    def config():
        return {
            'name': 'App',
            'services': {'uvicorn_task': {
                'image': 'app-uvicorn_task',
                'command': ['sh', '-c', 'uvicorn x:app'],
                'volumes': [{'type': 'bind', 'source': str(repo), 'target': '/app'}],
                'networks': {'app_net': None},
                'extra_hosts': ['db=10.0.0.5'],
                'environment': {'PYTHONPATH': '/app:/app/clacoto',
                                'DB_PASS': 'p w', 'MULTI': 'a\nb'},
            }},
            'networks': {'app_net': {'name': 'app_net'}},
        }

    monkeypatch.setattr(pwt, 'http_pool_client', _http())
    return repo, wt, config
