"""
Доктор проекта: жив ли каждый доступ — ключ, хост, база, команда — одной командой, до релиза.

«Прогон встал на 401/тунель/битом ключе» — дешевле проверить заранее, чем обнаружить на
релизе. Реестры (среды, сервисы, ключи) уже знают, *что* должно быть живым; доктор ходит по
этому списку дешёвыми read-only пробами и печатает ✅/❌ с подсказкой. Значений ключей он не
печатает никогда: в отчёте имена ключей, хосты и причины отказа.

Проект объявляет свой список в `project_ai/project_ai_/project_ai_doctor.py`; нет —
гоняются общие проверки, выведенные из реестров:

    project_ai/bin/project_ai project_.project_doctor          # всё, что видит проект
    project_ai/bin/project_ai project_.project_doctor --env stage --only db

Коды возврата: 0 — всё живое живо, 1 — есть ❌ (чинить, а не повторять), 2 — проверять
нечего (ни объявленных проверок, ни реестра сред).
"""
import argparse
import inspect
import shutil
import socket
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from net_.net_port import NET_PORT_PROBE, net_port_free
from project_.project_env import project_env_host, project_env_key, project_env_registry
from project_.project_tools import (PROJECT_TOOLS_DOCTOR_FILE, PROJECT_TOOLS_ENTRY, PROJECT_TOOLS_NS,
                                    project_tools_declaration, project_tools_legacy_notice,
                                    project_tools_load)

# Функция объявления: `project_ai_doctor_checks()` (может принять именованный `env`).
PROJECT_DOCTOR_LOADS = 'project_ai_doctor_checks'
# Проба базы: сервер обязан ответить, данные не читаем.
PROJECT_DOCTOR_DB_SQL = 'select 1'
# Поля учётки mysql по конвенции `project_.project_db` — их и спрашиваем в общей проверке.
PROJECT_DOCTOR_MYSQL_FIELDS = ('mysql_user', 'mysql_password')


# ------------------------------------------------------------------- проверка

@dataclass(frozen=True)
class DoctorCheck:
    """Одна проверка доктора: как спросить, что значит ответ и что делать при ❌.

    Args:
        name: имя в таблице; подстрока `--only` сравнивается с ним и с `group`.
        run: вызывается без аргументов и возвращает `(ok, detail)`; бросить исключение
            можно — доктор засчитает ❌ с причиной; значений секретов в `detail` быть не
            должно (фабрики ниже этому учат). `ok=None` — третье состояние: не поломка,
            а необязательное, ещё не сделанное (➖); на код возврата оно не влияет.
        hint: что делать при ❌; печатается только на упавшей проверке.
        group: секция отчёта — обычно среда (`stage`) или тема (`secrets`).
    """
    name: str
    run: Callable = field(default_factory=lambda: (lambda: (True, '')))
    hint: str = ''
    group: str = ''


def project_doctor_run(checks: list, only: str = '') -> list[dict]:
    """
    Прогнать проверки по очереди; вернуть отчёт [{name, group, ok, detail, hint}].

    Ищут словами: прогнать проверки доступов; док-чек по ключам и хостам; список
    результатов doctor.

    Args:
        checks: список `DoctorCheck`.
        only: подстрока; проверять только те, у кого она есть в имени или группе
            (регистр не важен). Пусто — все.

    Returns:
        list[dict]: по строке на каждую выполненную проверку, в порядке списка;
            исключение из `run` становится ❌ с именем класса ошибки в `detail`.
    """
    results = []
    for check in checks:
        if only and only.casefold() not in f'{check.name} {check.group}'.casefold():
            continue
        ok, detail = _project_doctor_call(check)
        results.append({'name': check.name, 'group': check.group, 'ok': ok,
                        'detail': detail, 'hint': check.hint})
    return results


def project_doctor_text(results: list[dict]) -> str:
    """
    Отчёт доктора текстом: ✅/❌/➖ по строке на проверку, hint — под всем, что не ✅.

    Args:
        results: отчёт `project_doctor_run`; `ok is None` — третья строка, ➖.

    Returns:
        str: готовые к печати строки с итогом «N ok, M fail» последней.
    """
    lines, last_group = [], None
    for row in results:
        if row['group'] and row['group'] != last_group:
            lines.append(f'— {row["group"]}')
            last_group = row['group']
        mark = '✅' if row['ok'] else '➖' if row['ok'] is None else '❌'
        lines.append(f'{mark} {row["name"]}' + (f' — {row["detail"]}' if row['detail'] else ''))
        if row['ok'] is not True and row['hint']:
            lines.append(f'   ↳ {row["hint"]}')
    ok = sum(1 for row in results if row['ok'])
    skip = sum(1 for row in results if row['ok'] is None)
    lines.append(f'итог: {ok} ok, {len(results) - ok - skip} fail'
                 + (f', {skip} опц.' if skip else ''))
    return '\n'.join(lines)


def project_doctor_rc(results: list[dict]) -> int:
    """Код возврата: 1 — хоть одна проверка упала, иначе 0 (пустой список — 0).

    Третье состояние (`ok is None`, ➖ — необязательное не сделано) в код не входит:
    его не за что чинить, иначе каждый optional-блок становился бы падением.
    """
    return 1 if any(row['ok'] is False for row in results) else 0


# ------------------------------------------------- готовые проверки-фабрики

def project_doctor_key(env_reg, env: str, field: str, root: str = '') -> DoctorCheck:
    """
    Жив ли ключ `<PREFIX>_<ENV>_<FIELD>` в `.env`/`.env.local` главной выкладки.

    Args:
        env_reg: реестр сред — из него `key_prefix`.
        env: среда.
        field: поле ключа (`mysql_user`, `token`).
        root: чужой checkout; пусто — выкладка этого py_modules.

    Returns:
        DoctorCheck: имя — само имя ключа (значения наружу не печатаются никогда).
    """
    key = '_'.join(p for p in (env_reg.key_prefix, env, field) if p).upper()

    def run():
        try:
            project_env_key(env_reg, env, field, root=root)
        except ValueError as exc:
            return False, str(exc)
        return True, 'значение есть'
    return DoctorCheck(name=key, run=run, group=env,
                       hint='впиши значение в .env.local главной выкладки '
                            '(docs/env_config_rules.md)')


def project_doctor_host(env_reg, env: str, role: str, port: int = 0,
                        timeout: float = NET_PORT_PROBE) -> DoctorCheck:
    """
    Достижим ли хост роли: имя разворачивается и резолвится, с `port` — ещё и коннект.

    Args:
        env_reg: реестр сред.
        env: среда.
        role: роль хоста (`api`, `db`, `opensearch`).
        port: 0 — только DNS; иначе ещё и TCP-коннект к этому порту.
        timeout: потолок попытки (для порта) — `net_.net_port`.

    Returns:
        DoctorCheck: detail — хост, адрес из реестра, не секрет.
    """
    def run():
        host = project_env_host(env_reg, env, role)
        if not port:
            socket.getaddrinfo(host, None)
            return True, f'{host} — резолвится'
        if net_port_free(port, host=host, timeout=timeout):
            return False, f'{host}:{port} — не отвечает'
        return True, f'{host}:{port} — принимает'
    return DoctorCheck(name=f'host {role}', run=run, group=env,
                       hint='проверь туннель (WG) и хост в реестре сред')


def project_doctor_database(env_reg, services=None, env: str = '', service: str = '',
                            sql: str = PROJECT_DOCTOR_DB_SQL, root: str = '') -> DoctorCheck:
    """
    Отвечает ли база сервиса: `select 1` через `project_.project_db` (адрес и учётка — оттуда же).

    Args:
        env_reg: реестр сред.
        services: реестр сервисов; пусто — подгрузится из проекта.
        env: среда.
        service: сервис в любом из имён.
        sql: проба; по умолчанию `select 1`.
        root: корень проекта.

    Returns:
        DoctorCheck: ошибка соединения становится ❌ с причиной; значений ключей
            в отчёте не появляется.
    """
    def run():
        from project_.project_db import project_db_query  # поздно: mysql-стек нужен не всем
        project_db_query(sql, env=env, service=service,
                         env_reg=env_reg, services=services, root=root)
        return True, f'{sql} — сервер ответил'
    return DoctorCheck(name=f'db {service}', run=run, group=env,
                       hint=f'проверь ключи <PREFIX>_{env.upper()}_MYSQL_* в .env и маршрут до хоста')


def project_doctor_command(name: str = '', command: str = '') -> DoctorCheck:
    """
    Есть ли команда в PATH: `git`, `docker`, `mysqldump` — чем пользуется проект.

    Args:
        name: имя в отчёте; пусто — само `command`.
        command: команда; пусто — `name`.

    Returns:
        DoctorCheck: detail — путь находки либо «не найдена в PATH».
    """
    command = command or name

    def run():
        path = shutil.which(command)
        return (True, path) if path else (False, f'{command} — не найдена в PATH')
    return DoctorCheck(name=name or command, run=run, group='commands',
                       hint='поставь утилиту или добавь её каталог в PATH')


def project_doctor_file(name: str = '', path: str = '') -> DoctorCheck:
    """
    На месте ли файл: конфиг, ключ, смонтированный том — «файл есть» как факт.

    Args:
        name: имя в отчёте; пусто — путь.
        path: путь (допускается `~`).

    Returns:
        DoctorCheck: detail — путь.
    """
    def run():
        got = Path(path).expanduser()
        return (True, f'{got} — есть') if got.exists() else (False, f'{got} — файла нет')
    return DoctorCheck(name=name or path, run=run, group='files',
                       hint='проверь монтирование и путь в объявлении проверки')


def project_doctor_generic(env_reg=None, env: str = '', root: str = '.') -> list:
    """
    Общие проверки из реестра сред: хосты резолвятся, учётка mysql объявлена где есть базы.

    Так гоняет доктор проекта, который своих проверок ещё не объявил.

    Args:
        env_reg: реестр сред; пусто — подгрузить из объявления сред (`project_ai/`,
            у немигрированных — `src/`).
        env: только эта среда; пусто — все из реестра.
        root: корень проекта.

    Returns:
        list[DoctorCheck]: пусто — реестра сред нет (требующий вызывающий откажет сам).
    """
    env_reg = env_reg if env_reg is not None else project_env_registry(root)
    if env_reg is None:
        return []
    checks = []
    for one in ((env,) if env else env_reg.envs):
        for role in sorted(env_reg.hosts):
            checks.append(project_doctor_host(env_reg, one, role))
        if env_reg.databases:
            for fld in PROJECT_DOCTOR_MYSQL_FIELDS:
                checks.append(project_doctor_key(env_reg, one, fld))
    return checks


# ------------------------------------------------------------------- запуск

def project_doctor_load(root: str = '.', env: str = '') -> list | None:
    """
    Проверки проекта из `project_ai/project_ai_/project_ai_doctor.py` (у
    немигрированных — из `src/...`); нет файла — None.

    Функция `project_ai_doctor_checks` может принять именованный `env` — тогда доктор
    отдаёт ей среду из `--env`.

    Args:
        root: корень проекта.
        env: среда для объявляющей функции, если она её просит.

    Returns:
        list[DoctorCheck] либо None — файл не объявлен (ошибку загрузки видно на stderr).
    """
    module = project_tools_load(project_tools_declaration(Path(root), PROJECT_TOOLS_DOCTOR_FILE),
                                f'{PROJECT_TOOLS_NS}project_ai_doctor')
    if module is None:
        return None
    declare = getattr(module, PROJECT_DOCTOR_LOADS, None)
    if not callable(declare):
        return None
    kwargs = {'env': env} if _project_doctor_takes_env(declare) else {}
    return list(declare(**kwargs))


def _project_doctor_takes_env(fn) -> bool:
    """Принимает ли объявляющая функция именованный `env` (`**kwargs` считается)."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return 'env' in params or any(p.kind is p.VAR_KEYWORD for p in params.values())


def _project_doctor_call(check: DoctorCheck):
    """Один вызов `run` с превращением исключения в пару (False, причина)."""
    try:
        ok, detail = check.run()
        # `None` — третье состояние: не падение, а «необязательное ещё не сделано» (➖).
        return (None if ok is None else bool(ok)), str(detail)
    except Exception as exc:  # noqa: BLE001 — битый ключ не должен гасить остальные
        return False, f'{type(exc).__name__}: {exc}'


def _main(argv=None) -> int:
    """CLI: загрузить проверки проекта (или общие из реестра), прогнать, напечатать, rc."""
    parser = argparse.ArgumentParser(
        prog=f'{PROJECT_TOOLS_ENTRY} project_.project_doctor',
        description='доктор проекта: жив ли каждый доступ — ключ, хост, база, команда')
    parser.add_argument('--env', default='', help='среда (фильтр общих проверок и аргумент объявления)')
    parser.add_argument('--only', default='', help='подстрока: гнать только совпавшие проверки')
    parser.add_argument('--root', default='.', help='корень проекта')
    ns = parser.parse_args(argv)

    root = Path(ns.root).resolve()
    notice = project_tools_legacy_notice(root)   # ровно одна строка на запуск
    if notice:
        print(notice, file=sys.stderr)
    checks = project_doctor_load(root, env=ns.env)
    if checks is None:
        checks = project_doctor_generic(env=ns.env, root=ns.root)
        if not checks:
            print(f'проверок нет: объявь {PROJECT_TOOLS_DOCTOR_FILE} '
                  f'(project_ai_doctor_checks) или реестр сред', file=sys.stderr)
            return 2
    results = project_doctor_run(checks, only=ns.only)
    print(project_doctor_text(results))
    return project_doctor_rc(results)


if __name__ == '__main__':
    sys.exit(_main())
