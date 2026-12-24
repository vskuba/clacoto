"""`clacoto_tools.symfony.symfony_test`: root finding, docker command assembly and compose-file parsing — offline.

Offline strategy: docker is the module's own `subprocess.run` and `shutil.which`, both
replaced (`_docker`); on disk only a `tmp_path` with `bin/console` and `docker-compose.yml`.
No test calls docker, the network, or a live container. What we check is what would only
be visible live through a successful run: how the command line is built, where the module
must stop without starting a process, and with what text it explains a refusal.
"""
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import clacoto_tools.symfony.symfony as mod

REPO = Path(__file__).resolve().parents[2]

COMPOSE_PLAIN = """services:
    php-fpm:
        image: registry.example/php:8.4-fpm
        working_dir: /usr/src/app
    nginx:
        image: nginx:1.2
"""

COMPOSE_BUILT_PHP = """services:
    php-fpm:
        build:
            context: .
    mysql:
        image: mysql:8
"""


# ————— project root finding —————


def test_project_root_found_from_nested_dir(tmp_path):
    """The root is where `bin/console` is, not where we started."""
    root = _project(tmp_path)
    start = root / 'src' / 'Payment'
    start.mkdir(parents=True)

    assert mod.symfony_project_root(str(start)) == (str(root), None)


def test_project_root_defaults_to_current_dir(tmp_path, monkeypatch):
    """Without `cwd` the start point is the current process directory."""
    root = _project(tmp_path)
    monkeypatch.chdir(root)

    assert mod.symfony_project_root() == (str(root), None)


def test_project_root_needs_console_file_not_a_directory(tmp_path):
    """A `bin/console` directory does not count as a root: they look at a file, not a name."""
    bin_dir = tmp_path / 'shop' / 'bin'
    (bin_dir / 'console').mkdir(parents=True)

    found, err = mod.symfony_project_root(str(bin_dir), max_up=2)
    assert found is None and 'bin/console' in err


def test_project_root_error_names_start_dir_and_depth(tmp_path):
    """A refusal must name where we looked and how far, otherwise fixes are blind."""
    start = tmp_path / 'a' / 'b'
    start.mkdir(parents=True)

    found, err = mod.symfony_project_root(str(start), max_up=3)
    assert found is None
    assert 'not found' in err and 'up to 3' in err and str(start) in err


def test_project_root_stops_at_max_up(tmp_path):
    """`max_up` is the climb ceiling: one step shorter and the root is out of sight."""
    root = _project(tmp_path)
    start = root / 'a' / 'b' / 'c'
    start.mkdir(parents=True)

    assert mod.symfony_project_root(str(start), max_up=3)[0] is None
    assert mod.symfony_project_root(str(start), max_up=4) == (str(root), None)


def test_project_root_scan_stops_at_filesystem_top():
    """At the tree top the loop breaks, it doesn't spin for the rest of its life."""
    found, err = mod.symfony_project_root('/')
    assert found is None and 'not found' in err


# ————— console inside a live container —————


def test_console_run_composes_into_php_container(tmp_path, monkeypatch):
    """argv is exactly as before: v2 plugin, `-T`, the php-fpm service, the console path inside the container."""
    root = _project(tmp_path)
    calls = _docker(monkeypatch, stdout='[OK] Cache cleared.\n')

    assert mod.symfony_console_run('cache:clear -e=test', cwd=str(root)) == (0, '[OK] Cache cleared.\n', None)
    assert calls[-1][0] == (f'cd {root} && docker compose exec -T {mod.SYMFONY_PHP_CONTAINER} php '
                            f'{mod.SYMFONY_CONSOLE_BIN} cache:clear -e=test')


def test_console_run_falls_back_to_v1_when_plugin_probe_fails(tmp_path, monkeypatch):
    """`docker` exists but the `compose` plugin does not — v1, otherwise container recreation dies on ContainerConfig."""
    root = _project(tmp_path)
    calls = _docker(monkeypatch, v2=False)

    mod.symfony_console_run('list', cwd=str(root))
    assert calls[-1][0].startswith(f'cd {root} && docker-compose exec -T ')


def test_console_run_skips_probe_without_docker_binary(tmp_path, monkeypatch):
    """No `docker` binary — we do not run the `docker compose version` probe at all."""
    root = _project(tmp_path)
    calls = _docker(monkeypatch, docker=False)

    mod.symfony_console_run('list', cwd=str(root))
    assert calls[-1][0].startswith(f'cd {root} && docker-compose exec -T ')
    assert not any('compose version' in command for command, _ in calls)


def test_console_run_uses_custom_container_and_console_path(tmp_path, monkeypatch):
    """Service and binary path come from arguments: the module is not tied to the payment-gateway stack."""
    root = _project(tmp_path)
    calls = _docker(monkeypatch)

    mod.symfony_console_run('doctrine:migrations:diff', cwd=str(root),
                            container='php-cli', console_bin='/app/bin/console')
    assert 'exec -T php-cli php /app/bin/console doctrine:migrations:diff' in calls[-1][0]


def test_console_run_forwards_timeout_and_merges_env(tmp_path, monkeypatch):
    """The child's environment — os.environ plus overrides; the timeout goes to the process."""
    root = _project(tmp_path)
    monkeypatch.setenv('SYMFONY_TEST_VAR', 'from-process')
    calls = _docker(monkeypatch)

    mod.symfony_console_run('list', cwd=str(root), timeout=7, env={'SYMFONY_TEST_VAR': 'overridden'})
    kw = calls[-1][1]
    assert kw['timeout'] == 7 and kw['shell'] is True and kw['capture_output'] is True
    assert kw['env']['SYMFONY_TEST_VAR'] == 'overridden'
    assert kw['env']['PATH'] == os.environ['PATH']


def test_console_run_without_root_starts_no_process(tmp_path, monkeypatch):
    """No `bin/console` — not a single process: refusal before docker, not after."""
    calls = _docker(monkeypatch)

    rc, out, err = mod.symfony_console_run('cache:clear', cwd=str(tmp_path))
    assert (rc, out) == (None, None) and 'bin/console' in err
    assert calls == []


def test_console_run_error_names_rc_and_stderr(tmp_path, monkeypatch):
    """A nonzero code — an error with the code and a stderr tail; stdout stays whole."""
    root = _project(tmp_path)
    _docker(monkeypatch, returncode=1, stdout='part', stderr='There are no commands defined in the "zz" namespace.')

    rc, out, err = mod.symfony_console_run('zz', cwd=str(root))
    assert (rc, out) == (1, 'part')
    assert 'returned 1' in err and 'no commands defined' in err


def test_console_run_falls_back_to_stdout_when_stderr_empty(tmp_path, monkeypatch):
    """symfony writes the fatal into stdout — the refusal text must come from there, not be empty."""
    root = _project(tmp_path)
    _docker(monkeypatch, returncode=255, stdout='PHP Fatal error: Allowed memory size exhausted')

    _, _, err = mod.symfony_console_run('list', cwd=str(root))
    assert 'Allowed memory size exhausted' in err


def test_console_run_error_text_capped_at_300_chars(tmp_path, monkeypatch):
    """Kilobytes of stderr do not ride into the error: a 300-char slice — which is also the useful tail."""
    root = _project(tmp_path)
    _docker(monkeypatch, returncode=1, stderr='E' * 5000)

    _, _, err = mod.symfony_console_run('list', cwd=str(root))
    assert 'E' * 300 in err and 'E' * 301 not in err


def test_console_run_executes_inside_the_project_it_found(tmp_path, monkeypatch):
    """The root was found from `cwd`, but the command runs from another directory: compose would take a foreign stack or refuse."""
    root = _project(tmp_path)
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    calls = _docker(monkeypatch)

    mod.symfony_console_run('list', cwd=str(root))
    assert calls[-1][0].startswith(f'cd {root} && docker')


# ————— one-off console run outside the container —————


def test_php84_run_takes_image_from_compose_file(tmp_path, monkeypatch):
    """Without an explicit image, the php-fpm service's `image:` is taken; mounting and name match `docker run`."""
    root = _project(tmp_path, compose=COMPOSE_PLAIN)
    calls = _docker(monkeypatch)

    assert mod.symfony_console_php84_run('doctrine:migrations:migrate -n', cwd=str(root)) == (0, '', None)
    command = calls[-1][0]
    assert command.startswith(f'cd {root} && docker run --rm -i registry.example/php:8.4-fpm php ')
    assert command.endswith(f'{mod.SYMFONY_CONSOLE_BIN} doctrine:migrations:migrate -n')


def test_php84_run_skips_compose_lookup_when_image_named(tmp_path, monkeypatch):
    """A named image — we do not read the compose file: works even on a clean checkout without docker-compose.yml."""
    root = _project(tmp_path)
    calls = _docker(monkeypatch)

    assert mod.symfony_console_php84_run('list', cwd=str(root), image='php:8.4-cli') == (0, '', None)
    assert 'docker run --rm -i php:8.4-cli php ' in calls[-1][0]


def test_php84_run_without_image_source_starts_no_process(tmp_path, monkeypatch):
    """No image in the argument or in compose — refusal before any process."""
    root = _project(tmp_path)
    calls = _docker(monkeypatch)

    rc, out, err = mod.symfony_console_php84_run('list', cwd=str(root))
    assert (rc, out) == (None, None) and 'docker-compose.yml' in err
    assert calls == []


def test_php84_run_passes_every_ini_flag_with_d(tmp_path, monkeypatch):
    """Every php84 ini flag — its own `-d`: without memory_limit/xdebug a one-off run fatals."""
    root = _project(tmp_path, compose=COMPOSE_PLAIN)
    calls = _docker(monkeypatch)

    mod.symfony_console_php84_run('list', cwd=str(root), memory_limit='',
                                  ini=('opcache.enable=0', 'display_errors=1'))
    assert '-d opcache.enable=0 -d display_errors=1' in calls[-1][0]


def test_php84_run_memory_limit_lands_as_ini_directive(tmp_path, monkeypatch):
    """`memory_limit='4096M'` must arrive as `-d memory_limit=4096M` and cancel the value from `ini`."""
    root = _project(tmp_path, compose=COMPOSE_PLAIN)
    calls = _docker(monkeypatch)

    mod.symfony_console_php84_run('bin/console', cwd=str(root), memory_limit='4096M')
    command = calls[-1][0]
    assert '-d memory_limit=4096M' in command
    assert '-d memory_limit=2048M' not in command and '-d 4096M ' not in command


def test_php84_run_nonzero_reports_once_run(tmp_path, monkeypatch):
    """The code and the stderr tail in the refusal, plus the "one-off" mark: otherwise it's unclear which path ran."""
    root = _project(tmp_path, compose=COMPOSE_PLAIN)
    _docker(monkeypatch, returncode=2, stderr='PHP Startup: xdebug.mode')

    rc, _, err = mod.symfony_console_php84_run('list', cwd=str(root))
    assert rc == 2 and 'one-off' in err and 'returned 2' in err and 'xdebug.mode' in err


# ————— an arbitrary command in php-fpm —————


def test_compose_run_wraps_command_in_php_fpm_exec(tmp_path, monkeypatch):
    """The command goes into the same container and from the project root: `cd root && compose exec -T php-fpm …`."""
    root = _project(tmp_path)
    calls = _docker(monkeypatch)

    assert mod.symfony_compose_run('vendor/bin/phpunit --filter=x', cwd=str(root)) == (0, '', None)
    assert calls[-1][0] == (f'cd {root} && docker compose exec -T {mod.SYMFONY_PHP_CONTAINER} '
                            'vendor/bin/phpunit --filter=x')


def test_compose_run_prefers_v1_without_v2_plugin(tmp_path, monkeypatch):
    """v1 here too when the plugin is missing: the same pair of commands must not split across versions."""
    root = _project(tmp_path)
    calls = _docker(monkeypatch, v2=False)

    mod.symfony_compose_run('composer dump-autoload', cwd=str(root))
    assert calls[-1][0] == f'cd {root} && docker-compose exec -T php-fpm composer dump-autoload'


def test_compose_run_error_names_executable(tmp_path, monkeypatch):
    """The refusal names the binary that ran, not the first word of the whole argument string."""
    root = _project(tmp_path)
    _docker(monkeypatch, returncode=1, stderr='There were 2 failures')

    rc, _, err = mod.symfony_compose_run('vendor/bin/phpunit -d --filter=x', cwd=str(root))
    assert rc == 1 and 'vendor/bin/phpunit returned 1' in err and 'There were 2 failures' in err


def test_compose_run_without_root_starts_no_process(tmp_path, monkeypatch):
    """The same refusal before docker: outside a Symfony root we start nothing."""
    calls = _docker(monkeypatch)

    rc, out, err = mod.symfony_compose_run('php -v', cwd=str(tmp_path))
    assert (rc, out) == (None, None) and calls == []


# ————— the php image from docker-compose.yml —————


def test_php_image_reads_service_image(tmp_path):
    """The image comes from the php-fpm service, not from the first `image:` in the file."""
    _compose(tmp_path, COMPOSE_PLAIN)
    assert mod._symfony_php_image(str(tmp_path)) == ('registry.example/php:8.4-fpm', None)


def test_php_image_skips_comments_before_image(tmp_path):
    """Comments between the service name and `image:` are normal in a production compose."""
    _compose(tmp_path, 'services:\n    php-fpm:\n        # image for php84\n'
                       '        # built from Dockerfile\n        image: php:8.4-fpm\n')
    assert mod._symfony_php_image(str(tmp_path)) == ('php:8.4-fpm', None)


def test_php_image_reads_file_with_windows_line_ends(tmp_path):
    """CRLF from Windows or after `git config core.autocrlf` — the parse does not fall apart."""
    _compose(tmp_path, 'services:\r\n    php-fpm:\r\n        image: php:8.4-fpm\r\n', binary=True)
    assert mod._symfony_php_image(str(tmp_path)) == ('php:8.4-fpm', None)


def test_php_image_service_without_image_asks_to_add_it(tmp_path):
    """php-fpm has only `build:` — we ask to add `image` instead of silently taking a foreign one (mysql)."""
    _compose(tmp_path, COMPOSE_BUILT_PHP)

    image, err = mod._symfony_php_image(str(tmp_path))
    assert image is None and 'image' in err and 'php-fpm' in err


def test_php_image_prefers_main_file_over_override(tmp_path):
    """The override does not outvote the main file: the first file where the image is found wins."""
    _compose(tmp_path, COMPOSE_PLAIN, name='docker-compose.yml')
    _compose(tmp_path, 'services:\n    php-fpm:\n        image: php:local\n', name='docker-compose.override.yml')

    assert mod._symfony_php_image(str(tmp_path)) == ('registry.example/php:8.4-fpm', None)


def test_php_image_falls_through_to_override_file(tmp_path):
    """The main file does not declare the image — we look in the override: that is how the stack is patched locally."""
    _compose(tmp_path, COMPOSE_BUILT_PHP, name='docker-compose.yml')
    _compose(tmp_path, 'services:\n    php-fpm:\n        image: php:local\n', name='docker-compose.override.yml')

    assert mod._symfony_php_image(str(tmp_path)) == ('php:local', None)


def test_php_image_reads_yaml_variant(tmp_path):
    """`docker-compose.yaml` — the same parse as `.yml`."""
    _compose(tmp_path, COMPOSE_PLAIN, name='docker-compose.yaml')
    assert mod._symfony_php_image(str(tmp_path)) == ('registry.example/php:8.4-fpm', None)


def test_php_image_error_lists_compose_and_service(tmp_path):
    """The refusal names the file and the service — the fix is obvious without reading the module."""
    _compose(tmp_path, 'services:\n    php-fpm:\n        build: .\n')

    image, err = mod._symfony_php_image(str(tmp_path))
    assert image is None and 'docker-compose.yml' in err and 'php-fpm' in err


# ————— CLI —————


def test_cli_root_prints_project_root(tmp_path):
    """Smoke: `root --cwd` prints the found root and exits with zero."""
    root = _project(tmp_path)
    (root / 'web').mkdir()

    proc = _cli('root', '--cwd', str(root / 'web'))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == str(root)


def test_cli_run_without_project_explains_and_fails(tmp_path):
    """`run` outside a project — "error: …" in stderr and code 1; docker is never reached."""
    proc = _cli('run', '--cwd', str(tmp_path), '--args', 'list')
    assert proc.returncode == 1
    assert 'error' in proc.stderr and 'bin/console' in proc.stderr


# ————— fakes —————


def _project(tmp_path, compose=None):
    """A laid-out Symfony project: `bin/console`, optionally docker-compose.yml next to it."""
    root = tmp_path / 'shop'
    (root / 'bin').mkdir(parents=True)
    (root / 'bin' / 'console').write_text('#!/usr/bin/env php\n', encoding='utf-8')
    if compose is not None:
        _compose(root, compose)
    return root


def _compose(where, text, name='docker-compose.yml', binary=False):
    """A compose file with the given text; `binary=True` — bytes, so CRLF survives to the parse."""
    where.mkdir(parents=True, exist_ok=True)
    path = where / name
    if binary:
        path.write_bytes(text.encode('utf-8'))
    else:
        path.write_text(text, encoding='utf-8')
    return path


def _docker(monkeypatch, *, docker=True, v2=True, returncode=0, stdout='', stderr=''):
    """docker instead of a process: a call list + a prepared answer.

    `docker=False` — no binary, `v2=False` — no `docker compose` plugin. The version probe
    runs through the same `subprocess.run`, so it is routed by the `compose version` substring.
    """
    calls = []

    def fake_run(command, **kw):
        calls.append((str(command), kw))
        if 'compose version' in calls[-1][0]:
            return SimpleNamespace(returncode=0 if v2 else 1, stdout='', stderr='')
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(mod, 'subprocess', SimpleNamespace(run=fake_run))
    monkeypatch.setattr(mod, 'shutil',
                        SimpleNamespace(which=lambda name: '/usr/bin/docker' if docker else None))
    return calls


def _cli(*args):
    """The same CLI as by hand: `-m clacoto_tools.symfony.symfony` in an isolated directory, without docker."""
    return subprocess.run([sys.executable, '-m', 'clacoto_tools.symfony.symfony', *args],
                          cwd=str(REPO), env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, timeout=60)
