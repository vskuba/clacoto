"""
Реестр сервисов проекта: репозиторий, база, vhost, логи сервиса — в одном месте, имя одно.

«Где код/orders база этого сервиса?» — сервис зовут по-разному: папкой `shop-service-orders`,
базой `orders_db`, доменом `api.shop.example`. Инструмент, который сверяет эти имена
списками в трёх местах, разойдётся с реальностью при первом переименовании. `ServiceRegistry`
описывает каждый сервис один раз (каноническое имя → поля), а `project_service` разворачивает
вспять любое из его имён — так `project_ai/bin/project_ai db "orders_db"` и `db "orders"` попадают
в один и тот же сервис.

Проект объявляет реестр в `project_ai/project_ai_/project_ai_services.py`:

    from project_.project_services import project_service, project_service_field

    project_service(SHOP_SERVICES, 'cash_register')['repo']   # 'shop-service-orders'
    project_service_field(SHOP_SERVICES, 'kassa', 'kind')     # 'php'

Поля свободной формы: `repo`, `database`, `vhost`, `namespace`, `kind`, `log_filter` —
набор договаривается проектом со своими инструментами; слой гарантирует только разрешение
имён и понятный отказ на чужом имени.

    project_ai/bin/project_ai project_services [--root DIR]   # что объявлено в реестре
"""
import sys
from dataclasses import dataclass, field
from pathlib import Path

from project_.project_tools import (PROJECT_TOOLS_SERVICES_FILE, PROJECT_TOOLS_NS, project_tools_declaration,
                                project_tools_load)


# ---------------------------------------------------------------------- реестр

@dataclass(frozen=True)
class ServiceRegistry:
    """Сервисы проекта: каноническое имя → поля; как назваться ещё — знает префикс репозитория.

    Args:
        services: имя → поля (`{'orders': {'repo': ..., 'database': ..., 'vhost': ...}}`);
            каноническое имя — короткое и человеческое, его печатают инструменты.
        repo_prefix: общий префикс репозиториев (`'shop-service-'`); по нему из пути
            `~/shop-service-orders` возвращается `orders`.
    """
    services: dict = field(default_factory=dict)
    repo_prefix: str = ''


# --------------------------------------------------------------- вопросы реестру

def project_service(reg: ServiceRegistry, name_or_alias: str) -> dict:
    """
    Запись сервиса по любому его имени: каноническому, репозиторию, базе, vhost.

    Ищут словами: к какому сервису база; где код сервиса; найти сервис по домену.

    Args:
        reg: реестр сервисов проекта.
        name_or_alias: любое из имён — `orders`, `shop-service-orders`, `orders_db`,
            `api.shop.example`; регистр хоста не важен.

    Returns:
        dict: поля сервиса плюс `name` — каноническое имя (его печатать).

    Raises:
        ValueError: имени нет в реестре — в тексте канонические имена.
    """
    for canon, fields in reg.services.items():
        if canon == name_or_alias:
            return {'name': canon, **fields}
    for canon, fields in reg.services.items():
        values = {str(v).casefold() for v in fields.values() if isinstance(v, str)}
        if name_or_alias.casefold() in values:
            return {'name': canon, **fields}
        if reg.repo_prefix:
            repo = fields.get('repo', '')
            if repo.startswith(reg.repo_prefix) and repo[len(reg.repo_prefix):] == name_or_alias:
                return {'name': canon, **fields}
    raise ValueError(f'сервиса {name_or_alias!r} нет в реестре; сервисы: '
                     f'{", ".join(sorted(reg.services)) or "пусто"}')


def project_service_field(reg: ServiceRegistry, name_or_alias: str, field_name: str) -> str:
    """
    Одно поле сервиса: база, репозиторий, vhost — по любому из имён сервиса.

    Args:
        reg: реестр сервисов проекта.
        name_or_alias: любое из имён сервиса (см. `project_service`).
        field_name: поле (`database`, `repo`, `vhost`, ...).

    Returns:
        str: значение поля.

    Raises:
        ValueError: сервиса нет (список своих) либо у него нет такого поля (список полей).
    """
    record = project_service(reg, name_or_alias)
    if field_name not in record:
        known = sorted(k for k in record if k != 'name')
        raise ValueError(f'поля {field_name!r} у сервиса {record["name"]} нет; поля: '
                         f'{", ".join(known) or "пусто"}')
    return record[field_name]


def project_service_registry(root='.') -> ServiceRegistry | None:
    """
    Реестр сервисов проекта из `project_ai/project_ai_/project_ai_services.py`; нет файла — None.

    Как и реестр сред: файл грузится по фиксированному пути, реестром считается первый
    экземпляр `ServiceRegistry`. Незаполненный commented пример — то же None.

    Args:
        root: корень проекта.

    Returns:
        ServiceRegistry либо None — проект ещё не описал сервисы; требующий инструмент
        откажет сам, назвав путь к файлу.
    """
    file = project_tools_declaration(Path(root), PROJECT_TOOLS_SERVICES_FILE)
    module = project_tools_load(file, f'{PROJECT_TOOLS_NS}project_ai_services')
    if module is None:
        return None
    for value in vars(module).values():
        if isinstance(value, ServiceRegistry):
            return value
    return None


def project_services_main(argv=None) -> int:
    """CLI `project_services [--root DIR]`: печать объявленного реестра сервисов.

    Молчание — тоже отказ: без этой точки входа `project_services --help` не печатал
    ничего, и непонятно было, жив ли реестр в проекте или не объявлен вовсе.
    """
    argv_in = list(sys.argv[1:] if argv is None else argv)
    args = [a for a in argv_in if a not in ('-h', '--help')]
    if len(argv_in) != len(args):
        print('использование: project_services [--root DIR] — показать объявленный реестр '
              'сервисов: имя и его ключи; реестр читают doctor, логи и db')
    root = args[args.index('--root') + 1] if '--root' in args and len(args) > args.index('--root') + 1 else '.'
    reg = project_service_registry(root)
    if reg is None:
        print(f'реестр сервисов не объявлен: распакуйте и заполните пример в '
              f'{PROJECT_TOOLS_SERVICES_FILE} (файл кладёт setup)')
        return 1
    for name in sorted(reg.services):
        fields = ', '.join(f'{key}={value}' for key, value in sorted(reg.services[name].items()))
        print(f'{name}: {fields}')
    if not reg.services:
        print('реестр пуст: ни одного сервиса ещё не объявлено')
    return 0


if __name__ == '__main__':
    sys.exit(project_services_main())
