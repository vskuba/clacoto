"""
The PHP suite (phpunit / behat / phpcs / psalm) on worktree code: a php-fpm container with the copy instead of the main checkout.

Search: php suite on a worktree, php-fpm container over a copy, phpunit behat phpcs psalm worktree run, php console command in a copy.
Documentation: php_worktree

The edit ticket lives in a `git worktree`, while PHP project tests are used to running
`docker-compose exec php-fpm …` — which mounts the **main** checkout, so the copy's edits never
enter the run at all: the container honestly runs someone else's code and honestly turns red.
Runs assembled by hand (`docker run -v …`) are rebuilt every time and lose either the compose
networks (the database and queues then are unreachable), or `vendor/` (which `git worktree add`
does not create in a copy), or the cleanup — and `git worktree remove` then stops at
`Permission denied` on the root-owned `var/`.

Here the whole circle is: find the service in the main checkout compose that runs PHP (by the word
`php` in its image or name, with the code mounted), assemble a `docker run --rm` with the copy at
the code root from compose (`/usr/src/app` and the like), with `vendor/` and the rest of the
gitignored files from the main checkout mounted read-only, with all networks and variables of that
service — and run the suite. Afterwards a one-off container of the same image sweeps the root-owned
run artifacts out of the copy, otherwise it cannot be removed.

⚠ The compose project is the **main** checkout even when a copy directory was passed to it:
compose remembers the project by directory, so from the copy folder the build-only image name is
built after the copy (`<copy>-php-fpm`) while the image was built after the main checkout —
`docker` does not find it, and the networks grow from a foreign name. `APP_ENV=test` comes from
the same place: otherwise Symfony reads the main checkout `.env` with the dev database instead of
`.env.test`, as in the manually verified command.

```bash
PYTHONPATH=src python3 -m clacoto_tools.php_.php_worktree <repo> --worktree <copy> --suite phpunit --filter AcmePay
PYTHONPATH=src python3 -m clacoto_tools.php_.php_worktree <repo> --worktree <copy> --suite behat --path behat/features/x
```

The core `project.project_worktree` takes the same suites through this module: its `test`
command with `--suite phpunit|behat|phpcs|psalm` calls `php_worktree_test`, and its `up`
calls `php_worktree_up`.
"""
import argparse
import csv
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import clacoto_tools.path  # noqa: F401

from clacoto_tools.git_.git_commit_diff_master import git_commit_diff_master
from clacoto_tools.config_.config_root import config_root_git, config_root_main_root

# The suites and their binaries relative to the code root (the first existing one is taken).
PHP_WORKTREE_SUITES = ('phpunit', 'behat', 'phpcs', 'psalm')
PHP_WORKTREE_BINS = {
    'phpunit': ('bin/phpunit', 'vendor/bin/phpunit'),
    'behat': ('vendor/bin/behat',),
    'phpcs': ('vendor/bin/phpcs',),
    'psalm': ('vendor/bin/psalm',),
}

# What is taken from the main checkout when the copy lacks it (gitignored):
# directories (vendor, the phpunit bridge cache) are mounted read-only, and config files
# (suite configs, `.env`) — through staging and cp inside the container: for a bind file docker
# creates the mount point on the host, and inside the rw mount of the copy it would have left an
# empty behat.yml that next time would look like "the file exists".
PHP_WORKTREE_TAKE = ('vendor', 'bin/.phpunit', '.env', 'phpunit.xml', 'behat.yml',
                             'ruleset.xml', 'psalm.xml')

# Container artifacts in the copy: root-owned, which is why `git worktree remove`
# fails with "Permission denied".
PHP_WORKTREE_ARTIFACTS = ('var', '.phpcs-cache', '.phpunit.cache')

# The suite always runs in the test environment: by it Symfony picks up `.env.test`
# (the test database) instead of the main checkout `.env` — as in the manually
# verified command `APP_ENV=test php -d memory_limit=-1 vendor/bin/behat …`.
PHP_WORKTREE_ENV = {'APP_ENV': 'test'}

# The phpcs csv line, as `--report=csv` really writes it:
# `"processors/X.php",24,13,error,"Expected 0 spaces after opening bracket; newline found",PSR2.…,5,1`
# — the header is `File,Line,Column,Type,Message,Source,Severity,Fixable`, Line/Column are bare
# numbers, Type is lowercase, Message is quoted and can hold commas. Older phpcs quotes every
# field and capitalizes Type, so both shapes are recognized.
PHPCS_CSV_HEADER = re.compile(r'^"?File"?\s*,\s*"?Line"?', re.I)
PHPCS_KINDS = ('error', 'warning')


def php_worktree_test(repo: str = '', worktree: str = '', suite: str = 'phpunit',
                              filt: str = '', path: str = '', timeout: float = 3600) -> dict:
    """Run a PHP suite on worktree code: a php-fpm container over the copy, a digest in numbers and the path to the full journal.

    Search: run phpunit on a worktree, behat suite in a copy, phpcs psalm over changed php files,
    run tests of a php service with a temporary mysql.

    Args:
        repo: the main checkout of the PHP project — or the copy itself: the main one is found by
            `git rev-parse --git-common-dir`, the compose project comes from it. Empty — the main
            checkout of `worktree`.
        worktree: the copy directory; empty — the current one (if `repo` is a copy, we run it).
        suite: `phpunit` (`bin/phpunit [--filter] [path]`), `behat`
               (`vendor/bin/behat [--name] [path]`), `phpcs` over the files changed
               against merge-base (`--standard=ruleset.xml`, with the
               delta against the base) or `psalm` over those same changed files.
        filt: the `--filter` of phpunit, the `--name` of behat.
        path: the feature/suite path for behat and phpunit (`behat/features/x`).
        timeout: seconds for the run; exhausted — code -1 and the journal up to the cut.

    Returns:
        `{'suite', 'code', 'ok', 'digest', 'log', 'passed', 'failed', 'failures'}` —
        the exit code of the first (main) run, the digest, the full journal file,
        the counters and the headings of failed tests/scenarios.

    ⚠⚠ The container writes into the copy as root (`var/`, caches) — after the run a one-off
    container of the same image cleans them out; if it does not, `git worktree remove` fails and
    removal has to run under sudo.
    ⚠ `vendor/` and the configs come read-only from the main checkout: the copy does not survive
    `composer install` or an edit of those files — do it in the main checkout first.
    ⚠ Edits to the read-only mounted configs (`behat.yml`) are not visible from the copy; the
    file from the copy wins as soon as it exists there.
    ⚠ The database is shared with the stack of the main checkout: the suite writes to the same
    MySQL/Redis as the main stand of the project.
    """
    wt = _checkout_of(worktree, repo)
    root = config_root_main_root(root=str(Path(repo).resolve() if repo else wt))
    service, spec, config, error = _php_service(root)
    if error:
        raise ValueError(error)
    code_root, networks, image = _php_runtime(root, service, spec, config)
    mounts, staged = _php_mounts(wt, root, code_root)
    token = secrets.token_hex(3)
    log = Path(tempfile.gettempdir()) / f'php_worktree_{suite}_{token}.log'
    runs, note, base, merge_base = _php_runs(suite, wt, root, code_root, filt, path)
    if runs is None:
        log.write_text(note + '\n', encoding='utf-8')
        return {'suite': suite, 'code': 0, 'ok': True, 'digest': note, 'log': str(log),
                'passed': 0, 'failed': 0, 'failures': []}
    with _php_stage(root, code_root, staged) as (stage_mount, pre):
        if base:
            with _php_base(root, base, merge_base) as extra:
                runs = [(argv, extra if mark else '') for argv, mark in runs]
                output, rc = _docker_run(f'wt-php-{token}', image, networks, spec,
                                         mounts + stage_mount, code_root, pre, runs, timeout, log,
                                         PHP_WORKTREE_ENV)
        else:
            output, rc = _docker_run(f'wt-php-{token}', image, networks, spec, mounts + stage_mount,
                                     code_root, pre, [(argv, '') for argv, _ in runs], timeout, log,
                                     PHP_WORKTREE_ENV)
    _php_sweep(wt, image)
    info = _php_digest(suite, output, rc, filt)
    info.update(suite=suite, log=str(log))
    return info


def php_worktree_run(repo: str = '', worktree: str = '', argv: list = None,
                             env: dict = None, networks: list = None,
                             timeout: float = 1800) -> dict:
    """An arbitrary command of the same php container — over worktree code; the code, the tail of output and the full journal.

    Search: php console command in a worktree, artisan command over the copy, custom php container run.

    Args:
        repo: the main checkout of the PHP project — or the copy itself: the main one is found by
            `git rev-parse --git-common-dir`, the compose project comes from it. Empty — the main
            checkout of `worktree`.
        worktree: the copy directory; empty — the current one (if `repo` is a copy, we run it).
        argv: the command inside the container (the working directory is the code root); the
            prefix `php -d memory_limit=-1` is added when the command starts with `php`.
        env: extra run variables (for instance `DATABASE_URL`); written to a 600 file
            **after** the service variables — they override them.
        networks: extra docker networks (for instance a private one with a one-off database).
        timeout: seconds for the run; exhausted — code -1 and the journal up to the cut.

    Returns:
        `{'ok', 'code', 'out', 'log'}` — the exit code, the tail of output, the path to the full journal.

    ⚠ The same price as for the suite: `vendor/` and the configs read-only from the main
    checkout, and the root-owned run artifacts are afterwards swept out of the copy.
    """
    wt = _checkout_of(worktree, repo)
    root = config_root_main_root(root=str(Path(repo).resolve() if repo else wt))
    service, spec, config, error = _php_service(root)
    if error:
        raise ValueError(error)
    code_root, nets, image = _php_runtime(root, service, spec, config)
    mounts, staged = _php_mounts(wt, root, code_root)
    token = secrets.token_hex(3)
    log = Path(tempfile.gettempdir()) / f'php_worktree_run_{token}.log'
    head = [str(one) for one in (argv or [])]
    if head and head[0] == 'php':
        head = head[:1] + ['-d', 'memory_limit=-1'] + head[1:]
    with _php_stage(root, code_root, staged) as (stage_mount, pre):
        output, rc = _docker_run(f'wt-php-{token}', image, nets + list(networks or []), spec,
                                 mounts + stage_mount, code_root, pre, [(head, '')], timeout,
                                 log, env)
    _php_sweep(wt, image)
    return {'ok': rc == 0, 'code': rc, 'out': output, 'log': str(log)}


def php_worktree_up(repo: str = '', worktree: str = '', timeout: float = 300) -> str:
    """A PHP project without a permanent service for the task: raise the stack of the main checkout (database, redis) for the suite.

    Search: raise php project stack for a worktree, docker compose up database redis, php service stack for a suite.

    There is no server of its own — the suite container is one-off, and the infrastructure is
    shared: mysql/redis are raised once from the compose of the **main** checkout so that the
    networks and images stay hers, not of the copy directory.

    Args:
        repo: the main checkout of the PHP project — or the copy itself: the main one is found by
            `git rev-parse --git-common-dir`, the compose project comes from it. Empty — the main
            checkout of `worktree`.
        worktree: the copy directory; empty — the current one.
        timeout: seconds for the raise.

    Returns:
        A line about the raised stack — a base url is nothing here: the suite is a container, not a server.

    ⚠ The stack is shared with the main checkout: the main stand raises the same one, a repeated
    `up` is a no-op. ⚠ Not a PHP project (no php service in compose) — `ValueError`: let them
    raise it with the core `project.project_worktree`'s own up.
    """
    root = config_root_main_root(root=str(Path(repo or worktree or Path.cwd()).resolve()))
    service, spec, config, error = _php_service(root)
    if error:
        raise ValueError(error)
    done = subprocess.run(['docker', 'compose', 'up', '-d'], cwd=str(root),
                          capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        raise ValueError(f'docker compose up in {root} did not succeed: {(done.stderr or done.stdout)[-300:]}')
    return (f'the stack of the main checkout {root} is raised; {service} itself is not needed: '
            'the suite runs as a one-off container over the copy')


# ── implementation details ──

def _checkout_of(worktree: str, repo: str) -> Path:
    """What we run: the explicit copy; without it — the checkout passed in, if it is a copy itself; otherwise the current directory.

    ⚠ The CLI calls `test <path> --suite …` and the path lands in `repo`: of a copy silently taken
    for the main checkout, the compose project, the image and the network are built after its
    directory — hence also "Unable to find image `<copy>-php-fpm`".
    """
    if worktree:
        return Path(worktree).resolve()
    if repo:
        way = Path(repo).resolve()
        if config_root_main_root(root=str(way)) != way:
            return way                     # the positional path is a copy: we run it, not cwd
    return Path.cwd().resolve()


def _php_service(root: Path) -> tuple:
    """The compose service that runs PHP: by the word `php` in its image or name, preferring the one that mounts the code."""
    done = subprocess.run(['docker', 'compose', '--profile', '*', 'config', '--format', 'json'],
                          cwd=str(root), capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        return '', {}, {}, f'docker compose config in {root} did not succeed: {(done.stderr or done.stdout)[-300:]}'
    config = json.loads(done.stdout or '{}') or {}
    services = config.get('services') or {}

    def php_like(name: str, spec: dict) -> bool:
        text = f"{name} {(spec or {}).get('image', '')}".lower()
        return 'php' in text and not re.search(r'myadmin|adminer', text)

    named = {k: v or {} for k, v in services.items() if php_like(k, v)}
    mounted = sorted(k for k, v in named.items()
                     if any(_bind_root(one, root) for one in (v.get('volumes') or [])))
    pick = (mounted or sorted(named) or [''])[0]
    if not pick:
        return '', {}, config, (f'no service with php in the compose files of {root} '
                                f'(services: {", ".join(sorted(services))})')
    return pick, named[pick], config, ''


def _php_runtime(root: Path, service: str, spec: dict, config: dict) -> tuple:
    """The code root inside the container, the network names and the image of this php service."""
    code = next((v['target'] for v in spec.get('volumes') or [] if _bind_root(v, root)), '')
    if not code:                                   # a single bind without an explicit root — take it
        binds = [v.get('target') for v in spec.get('volumes') or [] if v.get('type') != 'volume']
        code = binds[0] if len(binds) == 1 else ''
    if not code:
        raise ValueError(f'service {service!r} has no mount of the root {root} — where the '
                         'project lands inside the container is unknown')
    networks = [(((config.get('networks') or {}).get(key) or {}).get('name')) or key
                for key in (spec.get('networks') or {})]
    image = spec.get('image') or f"{(config.get('name') or root.name).lower()}-{service}"
    return code, networks, image


def _php_mounts(wt: Path, root: Path, code: str) -> tuple:
    """Run mounts: the copy at the code root; whatever the copy lacks — read-only directories from the main one, files into staging.

    A bind file cannot be placed inside the rw mount of the copy: for a nonexistent point docker
    creates a file on the host, and the copy keeps a 0-byte behat.yml — next time it would look
    like "the file exists". We do not argue with emptiness: an empty file or an empty directory
    counts as missing.
    """
    mounts, staged = ['-v', f'{wt}:{code}'], []
    for one in PHP_WORKTREE_TAKE:
        here, there = wt / one, root / one
        if not there.exists():
            continue
        if here.is_dir() and any(here.iterdir()):
            continue                                       # the copy has the directory — take it
        if here.is_file() and here.stat().st_size:
            continue                                       # the copy has a non-empty file — it wins
        if there.is_dir():
            mounts += ['-v', f'{there}:{code}/{one}:ro']    # a directory mount point is harmless to the host
        else:
            staged.append(one)
    return mounts, staged


@contextmanager
def _php_stage(root: Path, code: str, names: list):
    """Configs the copy lacks go into the container as staging: a mount and an sh prefix to every run.

    Exactly cp, not a bind file: see `_php_mounts` about 0-byte mount points.
    """
    if not names:
        yield [], ''
        return
    tmp = Path(tempfile.mkdtemp(prefix='php-stage-'))
    try:
        for one in names:
            shutil.copy2(str(root / one), str(tmp / one))
        pre = '; '.join(f'cp -f /php-stage/{one} {code}/{one}' for one in names)
        yield ['-v', f'{tmp}:/php-stage:ro'], pre
    finally:
        subprocess.run(['rm', '-rf', str(tmp)])


def _php_runs(suite: str, wt: Path, root: Path, code: str, filt: str, path: str) -> tuple:
    """Container runs `[(argv, whether to mount the base)]` and the file versions for the baseline run.

    The first run is the main one, its exit code and digest; the second (phpcs over merge-base)
    is needed only to state the "delta", and its failure is not to blame.
    """
    head = ['php', '-d', 'memory_limit=-1', _php_bin(suite, wt, root)]
    if suite == 'phpunit':
        return [(head + (['--filter', filt] if filt else []) + ([path] if path else []), False)], '', [], ''
    if suite == 'behat':
        return [(head + (['--name', filt] if filt else []) + ([path] if path else []), False)], '', [], ''
    files, base_files, merge_base = _php_changed(wt)
    if not files:
        return None, 'no .php files changed against merge-base — nothing to run', [], ''
    if suite == 'phpcs':
        runs = [(head + ['--standard=ruleset.xml', '--report=csv', *files], False)]
        if base_files:
            runs.append((['php', 'vendor/bin/phpcs', f'--standard={code}/ruleset.xml', '--report=csv',
                          *[f'/php-base/{one}' for one in base_files]], True))
        return runs, '', base_files, merge_base
    return [(head + ['--no-progress', *files], False)], '', [], merge_base


def _php_bin(suite: str, wt: Path, root: Path) -> str:
    """The suite binary relative to the code root: what the copy has, otherwise what arrives from the main checkout."""
    for one in PHP_WORKTREE_BINS[suite]:
        if (wt / one).exists() or (root / one).exists():
            return one
    raise ValueError(f'the suite binary {suite!r} is found neither in the copy {wt} nor in the main {root}'
                     ' — run composer install in the main checkout')


def _php_changed(wt: Path) -> tuple:
    """The copy `.php` files changed against merge-base (with uncommitted and new ones), their paths in the base, and the base itself.

    merge-base is computed from the copy: the edits are made on it, while the main checkout may
    stand on any commit of its own — the base has to be archived from the same base as the list.
    """
    try:
        merge_base = git_commit_diff_master(root=str(wt))['merge_base']
    except RuntimeError as err:
        raise ValueError(f'the branch base was not found ({err}); phpcs/psalm count their delta from merge-base') from err
    changed, base = [], []
    for line in config_root_git(wt, 'diff', '--name-status', merge_base).splitlines():
        parts = line.split('\t')
        if len(parts) < 2:
            continue
        mark, new = parts[0][:1], parts[-1]
        old = parts[1] if mark in 'RC' else new        # a renamed file lies in the base under its old name
        if new.endswith('.php') and mark != 'D' and (wt / new).is_file():
            changed.append(new)
            if mark != 'A' and old.endswith('.php'):
                base.append(old)
    changed += [one for one in config_root_git(wt, 'ls-files', '--others', '--exclude-standard').splitlines()
                if one.endswith('.php') and (wt / one).is_file()]
    return sorted(set(changed)), sorted(set(base)), merge_base


def _php_sweep(wt: Path, image: str) -> None:
    """Sweep the root-owned container artifacts out of the copy: otherwise `git worktree remove` drowns in Permission denied."""
    rm = '; '.join(f'find "/sweep/{one}" -maxdepth 0 -user 0 -exec rm -rf {{}} +'
                   for one in PHP_WORKTREE_ARTIFACTS)
    chown = (f'find /sweep -xdev ! -user {os.getuid()} -print0 '
             f'| xargs -0 -r chown -h {os.getuid()}:{os.getgid()}')
    subprocess.run(['docker', 'run', '--rm', '-v', f'{wt}:/sweep', image, 'sh', '-c',
                    f'{rm}; {chown}'], capture_output=True, text=True, timeout=300)


def _php_digest(suite: str, output: str, code: int, filt: str = '') -> dict:
    """The digest of a run in numbers and the headings of what failed; parsing follows the report format of each suite."""
    passed, failed, failures, digest = 0, 0, [], ''
    if suite == 'phpunit':
        ok = re.search(r'OK \((\d+) tests?', output)
        counts = dict(re.findall(r'(Tests|Assertions|Failures|Errors|Warnings|Skipped): (\d+)', output))
        if ok:
            passed = int(ok.group(1))
            digest = f'phpunit{" " + filt if filt else ""}: OK, {passed} tests'
        elif counts:
            failed = int(counts.get('Failures', 0)) + int(counts.get('Errors', 0))
            passed = max(int(counts.get('Tests', 0)) - failed - int(counts.get('Skipped', 0)), 0)
            digest = f'phpunit{" " + filt if filt else ""}: ' + ', '.join(
                f'{k}: {counts[k]}' for k in ('Tests', 'Failures', 'Errors') if k in counts)
        elif re.search(r'No tests executed', output):
            digest = f'phpunit{" " + filt if filt else ""}: no test matched the filter'
        else:
            digest = 'phpunit: the result is not parsed — see the journal'
        failures = re.findall(r'^\d+\) (\S+)', output, re.M)[:20]
    elif suite == 'behat':
        sc = re.search(r'(\d+) scenarios? \(([^)]*)\)', output)
        counts = {word: int(num) for num, word in
                  re.findall(r'(\d+) (passed|failed|skipped|undefined|pending)', sc.group(2))} if sc else {}
        passed, failed = counts.get('passed', 0), counts.get('failed', 0)
        failures = re.findall(r'^[ \t]+(\S+\.feature:\d+)', output, re.M)[:20]
        digest = (f'behat: {sc.group(1)} scenarios ({sc.group(2)})' if sc
                  else 'behat: the result is not parsed — see the journal')
    elif suite == 'phpcs':
        before, marker, after = output.partition('=== base run ===')
        rows_now, errors_now, warnings_now, parsed, rec_now = _phpcs_count(before)
        failed = errors_now
        has_base = marker and bool(after.strip())
        base = _phpcs_count(after) if has_base else (0, 0, 0, True, [])
        failures = [f'{one}: {msg}' for one, _, _, msg in rec_now[:20]]
        delta = (f', delta against the base {rows_now - base[0]:+d} (was {base[0]})'
                 if has_base and base[3] else '')
        digest = ('phpcs: unparsed — see the journal' if not parsed else
                  f'phpcs: {rows_now} findings ({errors_now} errors, {warnings_now} warnings){delta}')
    else:
        bad = re.search(r'([\d,]+) errors? found', output)
        failures = re.findall(r'^(\S+\.php:\d+):\d+ (error \w+)', output, re.M)[:20]
        failed = int(bad.group(1).replace(',', '')) if bad else 0
        # different psalm versions write either 'No errors detected' or 'No errors found!'
        passed = 1 if not bad and re.search(r'No errors (detected|found)', output) else 0
        digest = (f'psalm: {failed} errors' if bad else
                  'psalm: clean' if passed else 'psalm: the run broke — see the journal')
    broken = 'not parsed' in digest or 'the run broke' in digest or 'unparsed' in digest
    return {'ok': code == 0 and failed == 0 and not broken, 'code': code, 'passed': passed,
            'failed': failed, 'failures': failures, 'digest': digest}


def _phpcs_count(chunk: str) -> tuple:
    """(records, errors, warnings, parsed, records as (file, line, type, message)) from the phpcs csv report; empty output — zero findings.

    The csv module does the job: the Message is quoted with commas inside, so a regex either
    cuts the line at the first message comma or, expecting quoted numbers and an uppercase
    Type, misses every line and reports a red run as 0 findings. A non-empty chunk without the
    header and without a recognizable line is **not** a clean run: `parsed` comes back false and
    the digest says 'unparsed', not 0.
    """
    lines = chunk.splitlines()
    head = next((i for i, one in enumerate(lines) if PHPCS_CSV_HEADER.match(one)), None)
    records = [(one[0], one[1], one[3].strip().lower(), one[4]) for one in
               csv.reader(lines[head + 1:] if head is not None else lines)
               if len(one) >= 5 and one[1].strip().isdigit() and one[3].strip().lower() in PHPCS_KINDS]
    errors = sum(1 for _, _, kind, _ in records if kind == 'error')
    parsed = head is not None or bool(records) or not chunk.strip()
    return len(records), errors, len(records) - errors, parsed, records


def _docker_run(name: str, image: str, networks: list, spec: dict, mounts: list, code: str,
                pre: str, runs: list, timeout: float, log: Path, extra_env: dict = None) -> tuple:
    """Every run is a `docker run --rm`; stdout+stderr goes to the journal, the caller gets the tail, the code comes from the main (first) run.

    Service secrets travel as a 600 file, not as arguments: a command line is visible in `ps`.
    `extra_env` is written to that same file **after** the service variables — in `--env-file`
    the last line wins, that is how the service `DATABASE_URL` is overridden.
    """
    cmd = ['docker', 'run', '--rm', '--name', name, '-w', code, *mounts]
    for net in networks:
        cmd += ['--network', net]
    for host in spec.get('extra_hosts') or []:
        cmd += ['--add-host', host.replace('=', ':', 1)]
    if spec.get('user'):
        cmd += ['--user', str(spec['user'])]
    chunks, rc = [], 0
    with tempfile.NamedTemporaryFile('w', suffix='.env', delete=False) as handle:
        os.chmod(handle.name, 0o600)
        for key, value in (spec.get('environment') or {}).items():
            if value is not None and '\n' not in str(value):
                handle.write(f'{key}={value}\n')
        for key, value in (extra_env or {}).items():
            if value is not None and '\n' not in str(value):
                handle.write(f'{key}={value}\n')
        handle.flush()                            # otherwise docker sees an empty env file
        try:
            with log.open('w', encoding='utf-8') as journal:
                try:
                    for index, (argv, extra) in enumerate(runs, start=1):
                        if pre:                   # first lay out the staging configs, then the suite
                            argv = ['sh', '-c', f'{pre}; exec "$@"', 'wt-php', *argv]
                        journal.write(f'\n=== {"base run" if extra else "run"} {index} ===\n')
                        done = subprocess.run(cmd + list(extra) + ['--env-file', handle.name, image, *argv],
                                              capture_output=True, text=True, timeout=timeout)
                        text = (done.stdout or '') + (done.stderr or '')
                        journal.write(f'$ docker run … {image} {" ".join(argv)}\n{text}\n')
                        chunks.append(('=== base run ===\n' if extra else '') + text)
                        if index == 1:
                            rc = done.returncode
                except subprocess.TimeoutExpired as err:
                    partial = err.stdout.decode('utf-8', 'replace') if isinstance(err.stdout, bytes) else (err.stdout or '')
                    journal.write(f'{partial}\nthe run was cut after a timeout of {timeout:g} s\n')
                    chunks.append(f'{partial}\nthe run was cut after a timeout of {timeout:g} s')
                    rc = -1
        finally:
            os.unlink(handle.name)
            # ⚠ A `docker run` client killed by the timeout leaves the container alive.
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=60)
    return '\n'.join(chunks)[-6000:], rc


@contextmanager
def _php_base(root: Path, files: list, merge_base: str = ''):
    """File versions from merge-base in a temporary directory: phpcs measures its delta against them, not against a foreign edit.

    It returns an extra mount at `/php-base`; the directory itself lives only inside the block.
    merge-base comes from `_php_changed` — the same one the edit list was computed from; without
    it — the base of the main checkout (the objects are shared, the copy commit is visible from here too).
    """
    if not merge_base:
        merge_base = git_commit_diff_master(root=str(root))['merge_base']
    archive = subprocess.run(['git', 'archive', merge_base, '--', *files], cwd=str(root),
                             capture_output=True, timeout=120)
    if archive.returncode != 0:
        raise ValueError(f'git archive {merge_base} did not succeed: {archive.stderr[-300:].decode("utf-8", "replace")}')
    tmp = Path(tempfile.mkdtemp(prefix='php-base-'))
    try:
        tarfile.open(fileobj=BytesIO(archive.stdout)).extractall(path=str(tmp))  # the archive is our own, from git
        yield ['-v', f'{tmp}:/php-base']
    finally:
        subprocess.run(['rm', '-rf', str(tmp)])


def _bind_root(volume: dict, root: Path) -> bool:
    """Whether this mount is the repository root (`.:/usr/src/app`, an absolute path — the same thing)."""
    source = str(volume.get('source') or '')
    if not source:
        return False
    way = Path(source)
    return (way if way.is_absolute() else root / source).resolve() == root


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='A PHP suite on a worktree: a php-fpm container over the copy, a digest and a journal.')
    ap.add_argument('repo', nargs='?', default='', help='the main checkout; empty — the main checkout of --worktree')
    ap.add_argument('--worktree', default='', help='the copy directory; empty — the current one')
    ap.add_argument('--suite', choices=list(PHP_WORKTREE_SUITES), default='phpunit',
                    help='what to run')
    ap.add_argument('--filter', default='', help='phpunit --filter / behat --name')
    ap.add_argument('--path', default='', help='the feature/suite path (phpunit, behat)')
    ap.add_argument('--timeout', type=float, default=3600, help='seconds for the run')
    ns = ap.parse_args()
    try:
        result = php_worktree_test(ns.repo, ns.worktree, ns.suite, ns.filter, ns.path, ns.timeout)
    except ValueError as err:
        raise SystemExit(f'error: {err}')
    print(result['digest'])
    print(f'journal: {result["log"]}')
    raise SystemExit(result['code'])
