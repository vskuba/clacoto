"""
Реестр сред проекта: где что живёт — хосты, базы, ключи — в одном словаре, а не в головах.

«Где база stage?», «как зовётся api-хост дева?» — ответы разбросаны по скриптам, и каждый
новый инструмент переспрашивает их заново или, хуже, догадывается. `EnvRegistry` собирает
факты об окружениях в одно место: имена сред, шаблоны хостов по ролям, базы по сервисам,
префикс ключей. Проект объявляет их один раз в `project_ai/project_ai_/project_ai_env.py`,
инструменты только спрашивают:

    from project_ai_.project_ai_env import SHOP_ENV
    from project_.project_env import project_env_host, project_env_key

    project_env_host(SHOP_ENV, 'stage', 'api', scheme=True)   # https://stage-api.shop.example
    project_env_key(SHOP_ENV, 'stage', 'mysql_password')      # из .env: SHOP_STAGE_MYSQL_PASSWORD

Хосты выводятся шаблоном `'{env}роль.домен'`: подстановка `{env}` — это префикс среды
(`dev-`, `stage-`, у прода — пустой), правило живёт в реестре, а не в каждом хосте.
Опечатка в имени среды падает словами «среды нет, вот какие есть», а не молчаливым
`prod`: неверная среда опаснее отсутствующей.

    project_ai/bin/project_ai project_env [--root DIR]   # что объявлено в реестре
"""
import sys
from dataclasses import dataclass, field
from pathlib import Path

from project_.project_keys import project_key
from project_.project_tools import (PROJECT_TOOLS_ENV_FILE, PROJECT_TOOLS_NS, project_tools_declaration,
                                project_tools_load)


# ---------------------------------------------------------------------- реестр

@dataclass(frozen=True)
class EnvRegistry:
    """Факты об окружениях проекта: среды, хосты, базы, ключи — описаны раз, спрошены много.

    Args:
        envs: имена сред по порядку (`('dev', 'stage', 'prod')`) — валидатор и показ.
        hosts: роль → шаблон хоста с `{env}` (`{'api': '{env}api.shop.example'}`);
            `{env}` разворачивается в префикс среды (`dev-`, `stage-`, у прода — пусто),
            `{name}` — имя среды целиком, `{prefix}` то же, что `{env}`.
        http_roles: роли, которые ходят по `https://` (для `scheme=True`); остальные — `http://`.
        databases: сервис → имя базы (`{'orders': 'orders'}`); где база отличается по
            средам — шаблон, `{name}` как раз для них (`'orders_{name}'`).
        key_prefix: префикс ключей `<PREFIX>_<ENV>_<FIELD>` (`shop` → `SHOP_STAGE_TOKEN`).
        prod_name: имя боевой среды; по умолчанию `prod`.
        prod_read_only: прод только для чтения: инструменты обязаны гасить правки в нём;
            флаги инструментов читают это поле, а не гадают по имени среды.
        env_prefix: префикс хоста по среде; пусто — правило `prod_name → ''`, иначе
            `'<env>-'`; правится, если у проекта `test-`, `preprod-` или что-то ещё.
    """
    envs: tuple = ()
    hosts: dict = field(default_factory=dict)
    http_roles: tuple = ()
    databases: dict = field(default_factory=dict)
    key_prefix: str = ''
    prod_name: str = 'prod'
    prod_read_only: bool = True
    env_prefix: dict = field(default_factory=dict)


# --------------------------------------------------------------- вопросы реестру

def project_env_host(reg: EnvRegistry, env: str, role: str, scheme: bool = False) -> str:
    """
    Хост роли в среде: шаблон реестра плюс префикс среды; `scheme` — с протоколом.

    Ищут словами: хост api на stage; адрес сервиса в деве; url базы прод-окружения.

    Args:
        reg: реестр сред проекта.
        env: среда; чужое имя — ошибка со списком своих.
        role: роль хоста (`api`, `db`, `opensearch`).
        scheme: добавить протокол (`https://` для ролей из `http_roles`, иначе `http://`).

    Returns:
        str: хост или url; без суффиксов и путей — их добавляет вызывающий.

    Raises:
        ValueError: среды нет (перечислены свои) или роли нет в реестре (перечислены свои).
    """
    _project_env_env(reg, env)
    template = reg.hosts.get(role)
    if template is None:
        raise ValueError(f'роли {role!r} нет в реестре хостов; роли: '
                         f'{", ".join(sorted(reg.hosts)) or "пусто"}')
    host = template.format(**_project_env_fmt(reg, env))
    if not scheme:
        return host
    return f'{"https" if role in reg.http_roles else "http"}://{host}'


def project_env_database(reg: EnvRegistry, env: str, service: str) -> str:
    """
    Имя базы сервиса в среде из реестра; сервиса нет — ошибка со списком известных.

    Args:
        reg: реестр сред проекта.
        env: среда; сверка дешёвая, а молчать про неверную — дорого.
        service: имя сервиса (каноническое; переименования разворачивает сервисный реестр).

    Returns:
        str: имя базы (шаблон с `{name}`, если проект задал его шаблоном).

    Raises:
        ValueError: среды или сервиса нет — в тексте свои имена.
    """
    _project_env_env(reg, env)
    template = reg.databases.get(service)
    if template is None:
        raise ValueError(f'сервиса {service!r} нет в реестре баз; базы: '
                         f'{", ".join(sorted(reg.databases)) or "пусто"}')
    return template.format(**_project_env_fmt(reg, env))


def project_env_key(reg: EnvRegistry, env: str, field: str, root: str = '') -> str:
    """
    Ключ среды по конвенции `<KEY_PREFIX>_<ENV>_<FIELD>` — корень `.env` у git, не у cwd.

    Ищут словами: пароль базы stage; токен дева; ключ прод-среды.

    Args:
        reg: реестр сред (нужен `key_prefix` и валидация среды).
        env: среда; чужое имя — ошибка со списком своих.
        field: поле (`mysql_user`, `token`).
        root: чужой checkout для ключей; пусто — главная выкладка.

    Returns:
        str: значение; текста ошибки значения не содержат.

    Raises:
        ValueError: среды нет, или ключа нет в `.env`/`.env.local` — назван ключ, не значение.
    """
    _project_env_env(reg, env)
    return project_key(reg.key_prefix, env, field, root=root)


def project_env_check(reg: EnvRegistry, env: str) -> dict:
    """
    Развернутый вид среды одним взглядом: хосты по ролям, базы по сервисам, флаг прода.

    Нужен инструментам-показщикам (`env map`, `doctor`) и человеку: прежде чем слать
    запрос в «почти нужную» среду, её смотрят.

    Args:
        reg: реестр сред проекта.
        env: среда; чужое имя — ошибка со списком своих.

    Returns:
        dict: `{'env', 'prod', 'hosts': {роль: хост}, 'databases': {сервис: база}}`.

    Raises:
        ValueError: среды нет; в тексте — какие бывают.
    """
    _project_env_env(reg, env)
    return {
        'env': env,
        'prod': project_env_is_prod(reg, env),
        'hosts': {role: template.format(**_project_env_fmt(reg, env))
                  for role, template in reg.hosts.items()},
        'databases': {svc: template.format(**_project_env_fmt(reg, env))
                      for svc, template in reg.databases.items()},
    }


def project_env_is_prod(reg: EnvRegistry, env: str) -> bool:
    """
    Боевая ли среда: ровно `prod_name`, а не «похожа строкой».

    Нужна стражам правок: `prod_read_only` работает тогда, когда прод опознан точно.

    Raises:
        ValueError: среды нет в реестре — список своих.
    """
    _project_env_env(reg, env)
    return env == reg.prod_name


def project_env_registry(root='.') -> EnvRegistry | None:
    """
    Реестр сред проекта из `project_ai/project_ai_/project_ai_env.py`; файла нет — None.

    Файл грузится по пути (`project_tools_load`), а не импортом: имя фиксировано и
    одинаково во всех проектах. Реестром считается первый экземпляр `EnvRegistry` в
    пространствах имён файла.

    Args:
        root: корень проекта.

    Returns:
        EnvRegistry, либо None — файл не заведён или ещё не раскомментирован (`init`
        кладёт commented пример): проекта без реестра не бывает, бывает незаполненный.
        Требующий реестр инструмент обязан отказать сам, назвав путь к файлу.
    """
    file = project_tools_declaration(Path(root), PROJECT_TOOLS_ENV_FILE)
    module = project_tools_load(file, f'{PROJECT_TOOLS_NS}project_ai_env')
    if module is None:
        return None
    for value in vars(module).values():
        if isinstance(value, EnvRegistry):
            return value
    return None


def project_env_main(argv=None) -> int:
    """CLI `project_env [--root DIR]`: печать объявленного реестра сред.

    Молчание — тоже отказ: без этой точки входа `project_env --help` не печатал ничего,
    и непонятно было, жив ли реестр в проекте или не объявлен вовсе.
    """
    argv_in = list(sys.argv[1:] if argv is None else argv)
    args = [a for a in argv_in if a not in ('-h', '--help')]
    if len(argv_in) != len(args):
        print('использование: project_env [--root DIR] — показать объявленный реестр сред: '
              'среды, хосты, базы и имена ключей; реестр читают doctor и инструменты сред')
    root = args[args.index('--root') + 1] if '--root' in args and len(args) > args.index('--root') + 1 else '.'
    reg = project_env_registry(root)
    if reg is None:
        print(f'реестр сред не объявлен: распакуйте и заполните пример в '
              f'{PROJECT_TOOLS_ENV_FILE} (файл кладёт setup) — пока инструменты сред не работают')
        return 1
    print(f'среды: {", ".join(reg.envs) or "пусто"} (боевая — {reg.prod_name}, '
          f'только для чтения: {reg.prod_read_only})')
    for role, pattern in reg.hosts.items():
        print(f'хост {role}: {pattern}')
    for service, db in reg.databases.items():
        print(f'база {service}: {db}')
    if reg.key_prefix:
        print(f'ключи: {reg.key_prefix.upper()}_<ENV>_<FIELD> (из .env/.env.local)')
    return 0


# ----------------------------------------------------------------------- ниже

def _project_env_env(reg: EnvRegistry, env: str) -> None:
    """Среда из списка `envs`; чужая — ValueError со списком своих."""
    if env not in reg.envs:
        raise ValueError(f'среды {env!r} нет; есть {", ".join(reg.envs) or "пусто"}')


def _project_env_fmt(reg: EnvRegistry, env: str) -> dict:
    """Поля шаблона: `{env}` — префикс среды (`stage-`, у прода пусто), `{name}` — имя."""
    if env in reg.env_prefix:
        prefix = reg.env_prefix[env]
    else:
        prefix = '' if env == reg.prod_name else f'{env}-'
    return {'env': prefix, 'name': env, 'prefix': prefix}

if __name__ == '__main__':
    sys.exit(project_env_main())
