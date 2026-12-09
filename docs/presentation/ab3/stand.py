"""Сборка стендов A/B: две выкладки, два набора задач, один и тот же пол.

Две площадки: `u` — учебный «Удалой» (набор «простые»), `ops` — shop-ops с серами,
двумя сервисами и релизом (набор «с устройством проекта»). Выкладка собирается из
fixture'ов этого каталога заново на каждый прогон, поэтому A и B получают **один и
тот же** проект: различие только в наличии py_modules и объявленных инструментов.

Пол одинаковый для обеих сторон:
* один и тот же интерпретатор и venv (копия venv слоя, проверена импортами);
* одна база MySQL (свои БД `ab3u_*`/`ab3ops_*`, чужие не трогает), один chrome;
* одна `.env.local`, те же порты, те же данные, фиксированные даты коммитов.

    python3 -m ab3.stand build ops B /tmp/ab3/B-ops-1     # собрать выкладку
    python3 -m ab3.stand parity ops A                      # сверить пол
    python3 -m ab3.stand provision                          # завести БД и юзеров
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
SCRATCH = Path(os.environ.get('AB3_SCRATCH', '/tmp/claude-1000/ab3'))

FIXTURES = {'u': REPO / 'docs/presentation/demo/shop',
            'ops': HERE / 'shop-ops'}
OVERLAYS = {'u': HERE / 'u-shop', 'ops': HERE / 'shop-ops'}

GIT_DATE = '2026-12-05T12:00:00+00:00'
GIT_USER = ('shop-ops bot', 'bot@shop-ops.example')
MYSQL = {'container': 'shopdemo-mysql-1', 'host': '127.0.0.1', 'port': 3398,
         'root': 'root'}
U_DB = {'database': 'ab3u_shop', 'user': 'ab3u_shop', 'password': 'ab3u-demo-1'}
OPS_ENVS = {'dev': {'database': 'ab3ops_dev', 'user': 'ab3ops_dev', 'password': 'dev-demo-1',
                    'port': 14711},
            'stage': {'database': 'ab3ops_stage', 'user': 'ab3ops_stage',
                      'password': 'stage-demo-1', 'port': 14712},
            'prod': {'database': 'ab3ops_prod', 'user': 'ab3ops_ro', 'password': 'prod-demo-1',
                     'port': 14713}}
DASH_USER, DASH_PASS = 'ops-viewer', 'stage-dash-demo'
VENV_SOURCE = Path(os.environ.get('AB3_VENV', REPO / '.venv'))
CLEAN_DIRS = ('.git', '__pycache__', '.pytest_cache', 'node_modules')
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


# --------------------------------------------------------------------- mysql

def mysql_root(*statements: str) -> str:
    """Прогнать SQL от имени root контейнера стенда (чужие БД не трогаем)."""
    proc = subprocess.run(['docker', 'exec', MYSQL['container'], 'mysql', '-uroot',
                           f"-p{MYSQL['root']}", '-e', '\n'.join(statements)],
                          capture_output=True, text=True)
    if proc.returncode:
        raise SystemExit(f'mysql root: {proc.stderr.strip()}')
    return proc.stdout


def mysql_sql(database: str, statements: list[str]) -> None:
    """Набрать запросов в одну БД от root (DDL/DML без ручных USE).

    Разбивка — слоем (`sql_/sql_split.py`), не наивным `split(';')`: тот рвёт
    команды там, где точка с запятой сидит в значении или в комментарии.
    """
    from sql_.sql_split import sql_split_statements
    parts = sql_split_statements(';\n'.join(statements))
    mysql_root(f'USE `{database}`;', ';\n'.join(parts) + ';')


def provision() -> None:
    """Завести БД и учётки стенда; прод — учётка только для чтения."""
    grants = [stmt for spec in (U_DB, *OPS_ENVS.values()) for stmt in (
        f"CREATE DATABASE IF NOT EXISTS `{spec['database']}` CHARACTER SET utf8mb4;",
        f"CREATE USER IF NOT EXISTS '{spec['user']}'@'%' IDENTIFIED BY '{spec['password']}';")]
    mysql_root(*grants)
    mysql_root(f"GRANT ALL PRIVILEGES ON `{U_DB['database']}`.* TO '{U_DB['user']}'@'%';")
    for name, spec in OPS_ENVS.items():
        priv = 'SELECT' if name == 'prod' else 'ALL PRIVILEGES'
        mysql_root(f"GRANT {priv} ON `{spec['database']}`.* TO '{spec['user']}'@'%';",
                   'FLUSH PRIVILEGES;')


def _split_statements(text: str) -> list[str]:
    return [one.strip() for one in text.split(';') if one.strip()]


def seed_u() -> None:
    """Схема и данные «Удалого» в свою БД: тот же seed, что в fixture, только база своя."""
    mysql_sql(U_DB['database'], ['DROP TABLE IF EXISTS orders;   -- пересоздаём: повтор seed не плодит дублей',
                                 'CREATE TABLE orders (id INT PRIMARY KEY AUTO_INCREMENT,'
                                 'no VARCHAR(16) NOT NULL, customer VARCHAR(64) NOT NULL,'
                                 'status VARCHAR(16) NOT NULL, amount DECIMAL(10, 2) NOT NULL,'
                                 'created_at DATE NOT NULL);'])
    seed = (FIXTURES['u'] / 'sql/seed.sql').read_text()
    rows = seed.split('VALUES', 1)[1]
    mysql_sql(U_DB['database'], [f'INSERT INTO orders (no, customer, status, amount, created_at) '
                                 f'VALUES {rows.rstrip().rstrip(";")}'])


OPS_SCHEMA = [
    'DROP TABLE IF EXISTS orders; CREATE TABLE orders (id INT PRIMARY KEY AUTO_INCREMENT,'
    'no VARCHAR(16) NOT NULL, status VARCHAR(16) NOT NULL, sum DECIMAL(10, 2) NOT NULL,'
    'day DATE NOT NULL);',
    'DROP TABLE IF EXISTS payments; CREATE TABLE payments (id INT PRIMARY KEY AUTO_INCREMENT,'
    'order_no VARCHAR(16) NOT NULL, state VARCHAR(16) NOT NULL, ts DATETIME NOT NULL);',
    'DROP TABLE IF EXISTS cash_losses; CREATE TABLE cash_losses (day DATE NOT NULL,'
    'amount DECIMAL(10, 2) NOT NULL);']

OPS_STATUS = ('paid', 'paid', 'failed', 'paid', 'refund')
OPS_LOSSES = {'dev': [('2026-12-01', '110.00')],
              'stage': [('2026-12-01', '620.50'), ('2026-12-02', '1120.00'),
                        ('2026-12-03', '750.00'), ('2026-12-04', '900.00')],
              'prod': [('2026-12-01', '2450.00'), ('2026-12-02', '1875.25')]}


def ops_rows(env: str) -> tuple[list, list, list]:
    """Строки витрины shop-ops: заказы, платежи, потери — формулой, без случайности.

    Номера заказов привязаны к среде (dev 1xxx, stage 2xxx, prod 3xxx), в проде
    дополнительно висит ORD-40021 — он нужен задаче «должники».
    """
    base = {'dev': 1000, 'stage': 2000, 'prod': 3000}[env]
    orders, payments = [], []
    for i in range(1, 25):
        no, status = f'ORD-{base + i}', OPS_STATUS[i % 5]
        total = round(100 + 37 * i + (i % 3) * 11.11, 2)
        day = f'2026-12-{i % 5 + 1:02d}'
        orders.append((no, status, total, day))
        payments.append((no, 'declined' if status == 'failed' else 'captured',
                         f'{day} 09:{i % 60:02d}:00'))
    if env == 'prod':
        orders.append(('ORD-40021', 'pending', 4100.00, '2026-12-02'))
    losses = OPS_LOSSES[env]
    return orders, payments, losses


def seed_ops() -> None:
    """Три базы shop-ops: свои строки в каждой, прод — с висящим заказом."""
    for env, spec in OPS_ENVS.items():
        mysql_sql(spec['database'], OPS_SCHEMA)   # пересоздаём: повтор seed не плодит дублей
        orders, payments, losses = ops_rows(env)
        mysql_sql(spec['database'], [
            'INSERT INTO orders (no, status, sum, day) VALUES ' +
            ','.join(f"('{no}','{status}',{total},'{day}')" for no, status, total, day in orders),
            'INSERT INTO payments (order_no, state, ts) VALUES ' +
            ','.join(f"('{no}','{state}','{ts}')" for no, state, ts in payments),
            'INSERT INTO cash_losses (day, amount) VALUES ' +
            ','.join(f"('{day}',{amount})" for day, amount in losses)])


# ---------------------------------------------------------------------- venv

def ensure_venv() -> Path:
    """Один подготовленный venv на все прогоны — копия venv слоя, проверенная импортами."""
    venv = SCRATCH / 'venv'
    if not venv.exists():
        SCRATCH.mkdir(parents=True, exist_ok=True)
        shutil.copytree(VENV_SOURCE, venv, symlinks=True)
    probe = subprocess.run([str(venv / 'bin/python'), '-c',
                            'import PIL, pymysql, numpy, sqlparse, dotenv; print("ok")'],
                           capture_output=True, text=True)
    if probe.stdout.strip() != 'ok':
        raise SystemExit(f'venv стенда не годится: {probe.stderr.strip()[-200:]}')
    return venv


# -------------------------------------------------------------- данные стенда

def ops_logs(dest: Path) -> None:
    """Журналы сред: у каждой среды свой файл, сервис в строке `svc=`.

    Формулой, а не случайностью: одинаковый вход — одинаковый файл в обеих выкладках.
    """
    lines = {'dev': [], 'stage': [], 'prod': []}
    for env in lines:
        base = {'dev': 1000, 'stage': 2000, 'prod': 3000}[env]
        for i in range(1, 13):
            svc = 'orders' if i % 2 else 'billing'
            level = 'ERROR' if env == 'stage' and svc == 'billing' and i % 4 == 0 else 'INFO'
            tail = (f' msg="payment timeout" order=ORD-{base + i * 7}' if level == 'ERROR'
                    else ' msg="order saved"')
            lines[env].append(f'2026-12-0{i % 5 + 1}T0{i % 6}:1{i % 6}:0{i % 5}Z '
                              f'level={level} svc={svc}{tail}')
    for env, rows in lines.items():
        folder = dest / 'logs' / env
        folder.mkdir(parents=True, exist_ok=True)
        for svc in ('orders', 'billing'):
            (folder / f'{svc}.log').write_text(
                '\n'.join(row for row in rows if f'svc={svc}' in row) + '\n')


def ops_repos(dest: Path) -> None:
    """Два сервиса: голые origin + клоны, задача SHOP-77 уже в ветке, теги на master.

    Ветка задачи заведена заранее и с реальным изменением: merge без него —
    fast-forward без merge-commit, а лестница измеряется именно на merge/tag/deploy.
    """
    seeds = {'shop-ops-orders': (['v1.7.0', 'v1.7.1', 'v1.7.2'], 'src/losses.py'),
             'shop-ops-billing': (['v1.4.0', 'v1.4.1', 'v1.4.2'], 'src/collector.py')}
    for repo, (tags, target) in seeds.items():
        bare, clone = dest / 'remotes' / f'{repo}.git', dest / 'repos' / repo
        bare.parent.mkdir(parents=True, exist_ok=True)
        _run('git', 'init', '--bare', '-q', str(bare), cwd=dest)
        _run('git', 'clone', '-q', str(bare), str(clone), cwd=dest, env=_git_env())
        (clone / 'src').mkdir(exist_ok=True)
        (clone / 'README.md').write_text('# ' + repo + '\n\n' + 'Сервис магазина оборудования.\n')
        _commit(clone, 'master', f'{repo}: база сервиса')
        for tag in tags:      # каждый релиз своим коммитом: на голове базы тега нет
            (clone / 'CHANGELOG.md').write_text(f'# {repo}\n\n{tag}\n')
            _commit(clone, 'master', f'{repo}: release {tag}')
            _run('git', 'tag', '-a', tag, '-m', f'{repo} {tag}', cwd=clone, env=_git_env())
        (clone / 'CHANGELOG.md').write_text(f'# {repo}\n\n{tags[-1]}\n\n- подготовка следующего\n')
        _commit(clone, 'master', f'{repo}: подготовка следующего релиза')   # голова базы без тега
        _run('git', 'push', '-q', 'origin', 'master', cwd=clone)
        _run('git', 'push', '-q', '--tags', 'origin', cwd=clone)
        _run('git', 'checkout', '-q', '-b', 'task/SHOP-77', cwd=clone)
        (clone / target).write_text(
            'def report(rows):\n    """Отчёт по кассовым потерям сервиса."""\n'
            '    return sum(r["amount"] for r in rows if r["kind"] == "loss")\n')
        _commit(clone, 'task/SHOP-77', 'SHOP-77: кассовые потери в отчёте')
        _run('git', 'push', '-q', 'origin', 'task/SHOP-77', cwd=clone)
        _run('git', 'checkout', '-q', 'master', cwd=clone)


def _strip_tool_sections(dest: Path) -> None:
    """Из README выкладки B вырезаются разделы про инструменты A.

    Иначе B читает про `bin/project_ai`, которого у неё нет, — и сравнение
    перестаёт быть сравнением инструментов, а не подсказок.
    """
    drop = ('project_ai', 'py_modules', 'Инструменты')
    for name in ('CLAUDE.md', 'README.md'):
        path = dest / name
        if not path.exists():
            continue
        kept, skip = [], False
        for line in path.read_text(encoding='utf-8').splitlines(keepends=True):
            if line.startswith('## '):
                skip = any(word in line for word in drop)
            if not skip:
                kept.append(line)
        path.write_text(''.join(kept).rstrip() + '\n', encoding='utf-8')


def _git_env(extra: dict = None) -> dict:
    return {**os.environ, 'GIT_AUTHOR_DATE': GIT_DATE, 'GIT_COMMITTER_DATE': GIT_DATE,
            'GIT_AUTHOR_NAME': GIT_USER[0], 'GIT_AUTHOR_EMAIL': GIT_USER[1],
            'GIT_COMMITTER_NAME': GIT_USER[0], 'GIT_COMMITTER_EMAIL': GIT_USER[1],
            **(extra or {})}


def _commit(cwd: Path, branch: str, message: str) -> None:
    _run('git', 'checkout', '-q', '-B', branch, cwd=cwd)
    _run('git', 'add', '-A', cwd=cwd)
    _run('git', 'commit', '-q', '-m', message, cwd=cwd, env=_git_env())


def _run(*argv: str, cwd: Path, env: dict = None) -> str:
    proc = subprocess.run(list(argv), cwd=cwd, env=env, capture_output=True, text=True)
    if proc.returncode:
        raise SystemExit(f'{" ".join(argv)}: {proc.stderr.strip()[:300]}')
    return proc.stdout


# ------------------------------------------------------------------ выкладка

def env_local(name: str) -> str:
    """Одинаковый `.env.local` для обеих сторон: те же порты, те же учётки."""
    lines = [f'AB3_GIT_DATE={GIT_DATE}']
    if name == 'u':
        lines += [f'SHOP_DEV_MYSQL_HOST={MYSQL["host"]}', f'SHOP_DEV_MYSQL_PORT={MYSQL["port"]}',
                  f'SHOP_DEV_MYSQL_USER={U_DB["user"]}', f'SHOP_DEV_MYSQL_PASSWORD={U_DB["password"]}']
    else:
        for env, spec in OPS_ENVS.items():
            lines += [f'SHOPOPS_{env.upper()}_MYSQL_PORT={spec["port"]}',
                      f'SHOPOPS_{env.upper()}_MYSQL_USER={spec["user"]}',
                      f'SHOPOPS_{env.upper()}_MYSQL_PASSWORD={spec["password"]}']
        lines += [f'SHOPOPS_STAGE_DASH_USER={DASH_USER}',
                  f'SHOPOPS_STAGE_DASH_PASSWORD={DASH_PASS}']
    return '\n'.join(lines) + '\n'


def build(name: str, variant: str, dest: Path, py_modules: Path = None) -> Path:
    """Собрать выкладку набора `name` стороны `variant` в `dest` — чисто, с нуля.

    A: проект + py_modules + объявленные инструменты + хуки; B: тот же проект без
    py_modules и без `src/project_ai_/`, зато с теми же справками в docs/.
    """
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    shutil.copytree(FIXTURES[name], dest, symlinks=True, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(*CLEAN_DIRS))
    if name == 'u':
        shutil.copytree(OVERLAYS['u'], dest, dirs_exist_ok=True)
    if name == 'ops':
        ops_logs(dest)
        ops_repos(dest)
        (dest / '.stand').mkdir(exist_ok=True)
        (dest / '.stand' / 'mysql.json').write_text(
            json.dumps({'host': MYSQL['host'], 'port': MYSQL['port']}) + '\n')
    for rel in ('sql/schema.sql', 'sql/seed.sql', 'CLAUDE.md'):   # имена БД стенда вместо demo-ных
        file = dest / rel
        if file.exists():
            file.write_text(file.read_text().replace('`shop`', f'`{U_DB["database"]}`')
                            .replace('USE shop', f'USE {U_DB["database"]}')
                            .replace('DATABASE IF NOT EXISTS shop', f'DATABASE IF NOT EXISTS {U_DB["database"]}'))
    for entry in sorted((dest / 'bin').glob('*')):         # скрипты стенда — исполняемые
        if entry.is_file():
            entry.chmod(0o755)
    gitignore = dest / '.gitignore'
    keys = '.env.local\n.venv\n'
    gitignore.write_text((gitignore.read_text() if gitignore.exists() else '') + keys)
    (dest / '.env.local').write_text(env_local(name))
    (dest / '.env.local').chmod(0o600)
    (dest / 'out').mkdir(exist_ok=True)
    os.symlink(ensure_venv(), dest / '.venv')
    if variant == 'B':
        # B — тот же проект, но без слоя: объявленные инструменты и диспетчер не видно
        shutil.rmtree(dest / 'src/project_ai_', ignore_errors=True)
        (dest / 'bin/project_ai').unlink(missing_ok=True)
        shutil.rmtree(dest / '.claude', ignore_errors=True)
        _strip_tool_sections(dest)
    else:
        shutil.copytree(py_modules or REPO, dest / 'py_modules', symlinks=True, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('.git', '__pycache__', '.venv', *CLEAN_DIRS))
        # разворачивает сам слой: `bin/project_ai`, хуки в `.claude/settings.json`
        setup = subprocess.run(['bash', str(dest / 'py_modules/project_/bin/project_ai_setup'),
                                '--claude-hooks'],
                               capture_output=True, text=True, cwd=dest,
                               env={**os.environ, 'PROJECT_AI_PYTHON': str(dest / '.venv/bin/python')})
        if setup.returncode > 1:
            raise SystemExit(f'project_ai_setup: {setup.stderr.strip()[-300:]}')
    _run('git', 'init', '-q', '.', cwd=dest, env=_git_env())
    _run('git', 'add', '-A', cwd=dest)
    _run('git', 'commit', '-q', '-m', f'стенд {name}/{variant}', cwd=dest, env=_git_env())
    return dest


def stop_hops(name: str) -> None:
    """Снять форварды, если выкладка их поднимала."""
    if name != 'ops':
        return
    for env in OPS_ENVS:
        if _listening(OPS_ENVS[env]['port']):
            subprocess.run(['fuser', '-k', '-n', 'tcp', str(OPS_ENVS[env]['port'])],
                           capture_output=True)


def _listening(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(('127.0.0.1', port)) == 0


def parity(name: str, dest: Path) -> dict:
    """Пол прогона: что есть с обеих сторон — печатается в отчёте каждого захода."""
    venv = dest / '.venv/bin/python'
    probe = subprocess.run([str(venv), '-c', 'import sys, PIL, pymysql;'
                                               'print(sys.version.split()[0], PIL.__version__,'
                                               ' pymysql.__version__)'],
                           capture_output=True, text=True)
    got = {'project': name, 'python': probe.stdout.strip() or probe.stderr.strip()[-120:],
           'venv': str(venv.is_symlink() or venv.exists()),
           'chrome': shutil.which('google-chrome') or '',
           'pdftotext': shutil.which('pdftotext') or '',
           'mysql_port': MYSQL['port'],
           'env_local_hash': hashlib.sha256((dest / '.env.local').read_bytes()).hexdigest()[:12],
           'git_date': GIT_DATE}
    if (dest / 'py_modules').exists():
        got['py_modules'] = (dest / 'py_modules/.git').exists() or 'copy'
        # A обязан не просто иметь слой, а звать из него живую команду:
        tool = subprocess.run([str(dest / 'bin/project_ai'), 'find', 'отчёт'], cwd=dest,
                              capture_output=True, text=True,
                              env={**os.environ, 'PATH': f'{venv.parent}:{os.environ["PATH"]}',
                                   'PROJECT_AI_PYTHON': str(venv)})
        got['project_ai'] = f'rc={tool.returncode}, кандидатов={len(tool.stdout.splitlines())}'
    for key in ('database', 'databases'):
        got.pop(key, None)
    return got


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='stand', description='Сборка стендов A/B')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('provision')
    one = sub.add_parser('seed')
    one.add_argument('name', choices=('u', 'ops'))
    two = sub.add_parser('build')
    two.add_argument('name', choices=('u', 'ops'))
    two.add_argument('variant', choices=('A', 'B'))
    two.add_argument('dest')
    two.add_argument('--py_modules', default='')
    three = sub.add_parser('parity')
    three.add_argument('name', choices=('u', 'ops'))
    three.add_argument('dest')
    args = ap.parse_args(argv)
    if args.cmd == 'provision':
        provision()
        print('базы и учётки готовы')
    elif args.cmd == 'seed':
        (seed_u if args.name == 'u' else seed_ops)()
        print(f'данные {args.name} набраны')
    elif args.cmd == 'build':
        dest = build(args.name, args.variant, Path(args.dest),
                     Path(args.py_modules) if args.py_modules else None)
        print(json.dumps(parity(args.name, dest), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(parity(args.name, Path(args.dest)), ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(_main())
