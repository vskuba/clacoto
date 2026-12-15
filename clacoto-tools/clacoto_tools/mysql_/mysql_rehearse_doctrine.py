"""
Rehearsal of Doctrine migrations: a disposable MySQL, up -> prev -> up, row counters and an idempotency verdict.

Search: doctrine migration rehearsal, migrate prev rollback, disposable mysql, idempotency verdict, php migration rehearsal.

The yoyo flavor of `mysql_rehearse` compares outputs of the second apply — for PHP services on Doctrine
migrations there is no "second apply": there is a **rollback** (`migrate prev`), and a crooked `down()`
(did not finish deleting a row, did not restore an index) is visible only on it. The manual round — a fresh
container, a network, `DATABASE_URL`, parsing `COUNT(*)` by hand: twenty minutes, and every time
it is scary to touch the live database.

Here the round is whole:

 - a private docker network and a disposable mysql container (names with a random suffix,
   torn down in any outcome, including an exception); the live database is neither started nor
   queried — `DATABASE_URL` points only at the rehearsal one;
 - the repository's PHP image over the worktree's code (the same mounts the suites use —
   `project_worktree_php_run`: code from the copy, `vendor/` from the main checkout read-only);
 - `bin/console doctrine:migrations:migrate` on a fresh database — the full chain,
   `migrate prev` x prev — rolling back the fresh migrations, `migrate` again — re-applying;
 - between phases — the row counts of the tables the rolled-back migrations touch (the names
   are parsed from the migration text), and the `--sql-check` result if given.

⚠ Tables are **parsed from the text**, not asked of the database: in a PHP migration they
sit inside `addSql('INSERT INTO …')`. I can read `INSERT [IGNORE] INTO`,
`REPLACE INTO`, `UPDATE`, `DELETE FROM`, `CREATE/ALTER/DROP/RENAME/TRUNCATE TABLE`,
`CREATE/DROP INDEX … ON`; a name built by concatenation in a loop will not parse —
in the report such a table shows `—`, and that is an honest "I do not know", not zero.

⚠ up->down->up counts as idempotent when **the row counts of the second `up` equal the counts
of the first** (and `--sql-check` matched). Comparing outputs is pointless: doctrine prints
the same thing while doing different things.
"""
import argparse
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

from clacoto.mysql_.mysql_source import mysql_source_ask

MYSQL_REHEARSE_DOCTRINE_IMAGE = 'mysql:8.0'      # the disposable database image; --image overrides
MYSQL_REHEARSE_DOCTRINE_DB = 'rehearse'           # the database name inside the container
MYSQL_REHEARSE_DOCTRINE_READY_TIMEOUT = 240       # seconds for the mysql container to become "ready"
MYSQL_REHEARSE_DOCTRINE_PHASE_TIMEOUT = 1800      # seconds per console-run phase

# Keywords after which a table name stands; longer forms before shorter ones.
_TABLE_IN = re.compile(
    r'\b(?:INSERT\s+(?:IGNORE\s+)?INTO|REPLACE\s+INTO|DELETE\s+FROM|UPDATE|'
    r'CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS|CREATE\s+TABLE|DROP\s+TABLE\s+IF\s+EXISTS|DROP\s+TABLE|'
    r'ALTER\s+TABLE|TRUNCATE\s+TABLE|TRUNCATE|RENAME\s+TABLE|'
    r'CREATE\s+(?:UNIQUE\s+)?INDEX\s+[`\w.]+\s+ON|DROP\s+INDEX\s+[`\w.]+\s+ON)'
    r'\s+`?([A-Za-z0-9_]+)`?', re.I)

# It cost one round of catching fake tables: `ON DUPLICATE KEY UPDATE col=…` and
# `ON UPDATE CURRENT_TIMESTAMP` are not the UPDATE statement but attributes; the prefix decides.
_NOT_UPDATE = re.compile(r'(?:\bON\b|DUPLICATE\s+KEY)\s*$', re.I)
_NAME_OK = re.compile(r'[A-Za-z0-9_]+')
_JUNK = {'IF', 'EXISTS', 'NOT', 'SELECT', 'SET', 'WHERE', 'TABLE', 'IGNORE'}


def mysql_rehearse_doctrine_run(repo: str, worktree: str = '', image: str = MYSQL_REHEARSE_DOCTRINE_IMAGE,
                                prev: int = 1, sql_check: str = '', timeout: float = MYSQL_REHEARSE_DOCTRINE_PHASE_TIMEOUT,
                                run_in_worktree=None) -> dict:
    """Apply migrations on a disposable MySQL, roll back prev of them, apply again; count rows and give the verdict.

    Search: rehearse doctrine migration, migrate prev rollback idempotence, disposable mysql rehearsal, doctrine migration verdict.

    Args:
        repo: the main layout of the PHP project (the image and `vendor/` come from it).
        worktree: the copy whose code runs; empty — `repo` itself.
        image: the mysql image for the rehearsal database.
        prev: how many times to run `migrate prev` (default 1 — the last migration).
        sql_check: a query whose answer is compared between phases (for example `SELECT COUNT(*) …`).
        timeout: seconds per console-run phase.
        run_in_worktree: the console runner — a callable
            `(repo, worktree, argv, env=…, networks=…, timeout=…) -> {'code', 'out'}`
            (the core's `project_worktree_php_run` fits; the CLI takes it from
            `mysql_rehearse_doctrine_runner()`). Required: without a runner there is
            nothing to run the console phases with.

    Returns:
        `{'ok', 'idempotent', 'digest', 'log', 'tables', 'migrations', 'phases'}` —
        a digest in words, the path to the full journal, the tables parsed, the migration files
        and the phase marks `{label, codes, ok, counts, check, delta, tail}`.

    Raises:
        RuntimeError: no console runner was passed, or preparing the database failed;
            the container and network are torn down nonetheless.

    ⚠⚠ The rehearsal does not see live databases at all: the php container gets `DATABASE_URL`
    only for the rehearsal mysql in a private network. The network is its own, names with a random
    suffix, cleanup in `finally` — but **it is worth launching not when someone is applying live
    migrations**: the docker network is one per host, and container names are
    a shared namespace quota.
    """
    if run_in_worktree is None:
        raise RuntimeError('mysql_rehearse_doctrine_run needs a console runner: pass '
                           'run_in_worktree=… (the CLI takes mysql_rehearse_doctrine_runner())')
    wt = Path(worktree or repo).resolve()
    files = _newest_migrations(wt, int(prev))
    tables = mysql_rehearse_doctrine_tables(files)
    token = secrets.token_hex(3)
    net, ctr = f'mysql-rehearse-{token}', f'mysql-rehearse-{token}-db'
    log = Path(tempfile.gettempdir()) / f'mysql_rehearse_doctrine_{token}.log'
    secret = Path(tempfile.mkdtemp(prefix='mysql-rehearse-'))
    os.chmod(secret, 0o700)
    # The password lives in a file that is mounted into the container — it is not in argv and does
    # not get into the journal: `ps` and digests show no secrets.
    password = secrets.token_hex(12)
    (secret / 'pw').write_text(password + '\n', encoding='utf-8')
    (secret / 'my.cnf').write_text(f'[client]\nuser=root\npassword={password}\n', encoding='utf-8')
    os.chmod(secret / 'pw', 0o600)
    os.chmod(secret / 'my.cnf', 0o600)
    url = f'mysql://root:{password}@{ctr}:3306/{MYSQL_REHEARSE_DOCTRINE_DB}'
    source = (f'docker exec -i {ctr} mysql --defaults-extra-file=/mysql-pw/my.cnf '
              f'-N {MYSQL_REHEARSE_DOCTRINE_DB}')
    phases: list = []
    _log(log, f'Doctrine rehearsal: {wt}; networks/containers: {net} / {ctr}; '
              f'migrations under rollback: {", ".join(one.name for one in files) or "—"}')
    try:
        _docker('network', 'create', net)
        _log(log, f'$ docker network create {net}')
        _docker('run', '-d', '--name', ctr, '--network', net, '--label', 'mysql-rehearse=1',
                '-v', f'{secret}:/mysql-pw:ro', '-e', 'MYSQL_ROOT_PASSWORD_FILE=/mysql-pw/pw',
                '-e', f'MYSQL_DATABASE={MYSQL_REHEARSE_DOCTRINE_DB}', image)
        _log(log, f'$ docker run -d --name {ctr} --network {net} … {image}')
        _wait_ready(source, log)
        up = ['bin/console', 'doctrine:migrations:migrate', '--no-interaction']
        phases.append(_phase(log, wt, repo, 'up', up, source, tables, sql_check, url, net, 1, timeout,
                             run_in_worktree))
        phases.append(_phase(log, wt, repo, 'prev', up[:2] + ['prev'] + up[2:], source,
                             tables, sql_check, url, net, max(int(prev), 1), timeout, run_in_worktree))
        phases.append(_phase(log, wt, repo, 'up again', up, source, tables, sql_check, url, net, 1, timeout,
                             run_in_worktree))
    finally:
        # Cleanup must run to the end in any outcome: a dangling network and container
        # hinder the next rehearsal and show up live in `docker ps`.
        for cmd in (('rm', '-f', '-v', ctr), ('network', 'rm', net)):
            done = subprocess.run(['docker', *cmd], capture_output=True, text=True, timeout=60)
            _log(log, f'$ docker {" ".join(cmd)} → {done.returncode}')
        subprocess.run(['rm', '-rf', str(secret)])
    return _tally(files, tables, phases, sql_check, log)


def mysql_rehearse_doctrine_tables(paths: list) -> list:
    """The table names these migration files touch (up and down together)."""
    names = set()
    for one in paths:
        for chunk in _sql_chunks(Path(one)):
            names |= _statement_tables(chunk)
    return sorted(one for one in names if _NAME_OK.fullmatch(one) and one.upper() not in _JUNK)


def mysql_rehearse_doctrine_format(result: dict) -> str:
    """The rehearsal report in words: phases with numbers, tails of failed runs, the verdict and the journal."""
    lines = [result['digest']]
    for phase in result['phases']:
        if not phase['ok'] and phase['tail']:
            lines.append(f"── output of phase {phase['label']} (tail)\n{phase['tail'][-1500:]}")
    lines.append(f'journal: {result["log"]}')
    return '\n'.join(lines)


def mysql_rehearse_doctrine_runner():
    """The console runner for the rehearsal's CLI: the core's worktree PHP runner.

    Search: doctrine rehearsal console runner, worktree php run for migrations rehearsal.

    The one guarded seam to the core (`project.project_worktree_php`): the rehearsal
    itself takes the runner as a parameter (`run_in_worktree`), and only this door —
    used by the command-line entries — reaches for the core implementation. A layer
    without the core package raises here, at the CLI, not at import.
    """
    try:
        from clacoto.project.project_worktree_php import project_worktree_php_run
    except ImportError as err:
        raise RuntimeError('the doctrine rehearsal CLI needs the core worktree runner '
                           '(clacoto.project.project_worktree_php); pass run_in_worktree=… '
                           'to mysql_rehearse_doctrine_run instead') from err
    return project_worktree_php_run


# ── implementation details ──

def _phase(log: Path, wt: Path, repo: str, label: str, argv: list, source: str,
           tables: list, sql_check: str, url: str, net: str, runs: int, timeout: float,
           run_in_worktree) -> dict:
    """One phase: console runs over the copy, then the measurement; a run fell — we go no further, but we measure."""
    codes, tail = [], ''
    for step in range(max(runs, 1)):
        php = run_in_worktree(repo, str(wt), argv, env={'DATABASE_URL': url},
                              networks=[net], timeout=timeout)
        codes.append(php['code'])
        tail = php['out']
        _log(log, f'── phase {label}, run {step + 1}: {argv} -> exit code {php["code"]}')
        _log(log, php['out'])
        if php['code'] != 0:
            break
    counts, check = _measure(source, tables, sql_check)
    _log(log, f'── measurement after {label}: ' +
              ', '.join(f'{one}={counts[one]}' for one in sorted(counts)) +
              (f' | check={check}' if check is not None else ''))
    return {'label': label, 'codes': codes, 'ok': all(one == 0 for one in codes),
            'counts': counts, 'check': check, 'delta': {}, 'tail': tail}


def _measure(source: str, tables: list, sql_check: str) -> tuple:
    """Row counts of each parsed table and the control query's answer; `None` — "I do not know"."""
    counts = {}
    for one in tables:
        got = mysql_source_ask(source, f'SELECT COUNT(*) FROM `{one}`')
        counts[one] = int(got['out'].strip()) if got['ok'] and got['out'].strip().isdigit() else None
    check = None
    if sql_check:
        got = mysql_source_ask(source, sql_check)
        check = got['out'].strip() if got['ok'] else f'error: {got["said"][:160]}'
    return counts, check


def _wait_ready(source: str, log: Path, timeout: float = MYSQL_REHEARSE_DOCTRINE_READY_TIMEOUT) -> None:
    """Wait for the database's real readiness: a question about the catalog itself, not `mysqladmin ping`.

    ⚠⚠ At the initialization stage the image starts a **temporary** server without grants —
    `mysqladmin ping` answers "alive" to it too, and by the ping the rehearsal used to start
    before the database was created. The `SHOW DATABASES` question to the temporary
    server yields emptiness: we wait until our database appears in the answer.
    """
    stop = time.monotonic() + timeout
    while time.monotonic() < stop:
        got = mysql_source_ask(source, f'SHOW DATABASES LIKE \'{MYSQL_REHEARSE_DOCTRINE_DB}\'')
        if MYSQL_REHEARSE_DOCTRINE_DB in (got['out'] or ''):
            _log(log, f'database {MYSQL_REHEARSE_DOCTRINE_DB} is ready')
            return
        time.sleep(2)
    raise RuntimeError(f'the mysql container did not become ready within {timeout:g}s — journal: {log}')


def _tally(files: list, tables: list, phases: list, sql_check: str, log: Path) -> dict:
    """Deltas between phases, the idempotency verdict, and the digest."""
    before = {one: 0 for one in tables}
    for phase in phases:
        phase['delta'] = {one: (phase['counts'][one] - before[one]
                               if None not in (phase['counts'][one], before[one]) else None)
                          for one in phase['counts']}
        before = phase['counts']
    ups = [one for one in phases if one['label'].startswith('up')]
    idempotent = (all(one['ok'] for one in phases) and len(ups) == 2
                  and ups[0]['counts'] == ups[1]['counts'] and ups[0]['check'] == ups[1]['check'])
    lines = [f'migrations under rollback: {", ".join(one.name for one in files)}',
             f'tables: {", ".join(tables) or "—"}']
    for phase in phases:
        cells = []
        for one in sorted(phase['counts']):
            delta = phase['delta'].get(one)
            mark = f' ({delta:+d})' if isinstance(delta, int) else ''
            cells.append(f'{one}={phase["counts"][one]}{mark}')
        lines.append(f"{phase['label']}: {' '.join(cells) or '—'}"
                     + (f' | check={phase["check"]}' if phase['check'] is not None else '')
                     + ('' if phase['ok'] else ' ⚠ runs fell over'))
    if sql_check:
        lines.append(f'sql-check: {sql_check}')
    lines.append(f'idempotent up->down->up: {"yes" if idempotent else "⚠ no"}')
    return {'ok': all(one['ok'] for one in phases), 'idempotent': idempotent,
            'digest': '\n'.join(lines), 'log': str(log), 'tables': tables,
            'migrations': [str(one) for one in files], 'phases': phases}


def _newest_migrations(wt: Path, prev: int) -> list:
    """The last `prev` migration files (by name — `Version…` sort by time)."""
    where = _migrations_dir(wt)
    files = sorted(list(where.glob('*.php')) + list(where.glob('*.sql')))
    if not files:
        raise RuntimeError(f'no migration files in {where}')
    return files[-max(int(prev), 1):]


def _migrations_dir(wt: Path) -> Path:
    """The migrations catalog: from `doctrine_migrations.yaml`, otherwise — wherever it is."""
    for cfg in (wt / 'config' / 'packages' / 'doctrine_migrations.yaml',
                wt / 'app' / 'config' / 'doctrine_migrations.yaml'):
        if cfg.is_file():
            found = re.search(r'%kernel\.project_dir%[/\\]([^\'"\s]+)',
                              cfg.read_text(encoding='utf-8', errors='replace'))
            if found and (wt / found.group(1)).is_dir():
                return wt / found.group(1)
    for one in ('migrations', 'src/Migrations', 'app/DoctrineMigrations'):
        if (wt / one).is_dir():
            return wt / one
    raise RuntimeError(f'the migrations catalog in {wt} was not found (neither doctrine_migrations.yaml nor migrations/)')


def _sql_chunks(path: Path) -> list:
    """Pieces of a migration's SQL: the whole file for `.sql`, string literals for a PHP class."""
    text = path.read_text(encoding='utf-8', errors='replace')
    if path.suffix.lower() == '.sql':
        return [text]
    return [one for pair in re.findall(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"", text) for one in pair if one]


def _statement_tables(chunk: str) -> set:
    """Tables of one SQL expression; comments are switched off, fake UPDATE attributes are dropped."""
    clean = re.sub(r'--[^\n]*|/\*.*?\*/', ' ', chunk, flags=re.S)
    got = set()
    for found in _TABLE_IN.finditer(clean):
        keyword = found.group(0).upper()
        prefix = clean[max(0, found.start() - 24):found.start()]
        if keyword.startswith('UPDATE') and _NOT_UPDATE.search(prefix):
            continue
        got.add(found.group(1))
    if re.search(r'\bRENAME\s+TABLE\b', clean, re.I):     # `RENAME TABLE a TO b` touches b as well
        got |= {found.group(1) for found in
                re.finditer(r'\bTO\s+`?([A-Za-z0-9_]+)`?', clean, re.I)}
    return got


def _docker(*argv: str, timeout: float = 120) -> str:
    """A docker command; a nonzero code — an exception with the error text (without the whole argv: there are mounts there)."""
    done = subprocess.run(['docker', *argv], capture_output=True, text=True, timeout=timeout)
    if done.returncode:
        raise RuntimeError(f'docker {" ".join(argv[:2])}: {(done.stderr or done.stdout).strip()[:300]}')
    return done.stdout


def _log(log: Path, text: str) -> None:
    """A line into the rehearsal's full journal (no secrets here by construction — see `_phase`)."""
    with log.open('a', encoding='utf-8') as handle:
        handle.write(str(text).rstrip() + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Rehearsal of Doctrine migrations: a disposable MySQL, up -> prev -> up, row counters.')
    parser.add_argument('repo', help='the main layout of the PHP project')
    parser.add_argument('--worktree', default='', help='the copy whose code runs; empty — repo itself')
    parser.add_argument('--image', default=MYSQL_REHEARSE_DOCTRINE_IMAGE, help='the mysql image')
    parser.add_argument('--prev', type=int, default=1, help='how many migrations to roll back')
    parser.add_argument('--sql-check', default='', help='a control query compared between phases')
    parser.add_argument('--timeout', type=float, default=MYSQL_REHEARSE_DOCTRINE_PHASE_TIMEOUT,
                        help='seconds per console-run phase')
    args = parser.parse_args()
    try:
        outcome = mysql_rehearse_doctrine_run(args.repo, args.worktree, args.image,
                                              args.prev, args.sql_check, args.timeout,
                                              run_in_worktree=mysql_rehearse_doctrine_runner())
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')
    print(mysql_rehearse_doctrine_format(outcome))
    raise SystemExit(0 if outcome['ok'] and outcome['idempotent'] else 1)
