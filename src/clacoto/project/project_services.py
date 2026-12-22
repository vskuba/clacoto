"""
The service registry of a project: the repository, database, vhost, service logs — in one place, with one name.

Search: service registry of a project, repository database vhost in one place, which services does this project have
Documentation: project_env

"Where is the code/the database of this service?" — a service is called in different ways: by the
folder `shop-service-orders`, by the database `orders_db`, by the domain `api.shop.example`. A tool
that matches these names against lists in three places drifts from reality at the first rename.
`ServiceRegistry` describes each service once (the canonical name → fields), and `project_service`
expands any of its names back — so `cct db "orders_db"` and `db "orders"` land on the same service.

The project declares the registry in `.clacoto/clacoto_/clacoto_services.py`:

    from clacoto.project.project_services import project_service, project_service_field

    project_service(SHOP_SERVICES, 'cash_register')['repo']   # 'shop-service-orders'
    project_service_field(SHOP_SERVICES, 'kassa', 'kind')     # 'php'

The fields are free-form: `repo`, `database`, `vhost`, `namespace`, `kind`, `log_filter` — the set
is agreed between the project and its tools; the layer guarantees only name resolution and a
clear refusal on a foreign name.

    cct project_services [--root DIR]   # what the registry declares
"""
import sys
from dataclasses import dataclass, field
from pathlib import Path

from clacoto.project.project_tools import (PROJECT_TOOLS_SERVICES_FILE, PROJECT_TOOLS_NS, project_tools_declaration,
                                project_tools_load)


# ---------------------------------------------------------------------- the registry

@dataclass(frozen=True)
class ServiceRegistry:
    """The services of a project: the canonical name → fields; the repository prefix knows how else they are called.

    Args:
        services: a name → fields (`{'orders': {'repo': ..., 'database': ..., 'vhost': ...}}`);
            the canonical name is short and human, the tools print it.
        repo_prefix: the common prefix of the repositories (`'shop-service-'`); by it the path
            `~/shop-service-orders` returns `orders`.
    """
    services: dict = field(default_factory=dict)
    repo_prefix: str = ''


# --------------------------------------------------------------- questions to the registry

def project_service(reg: ServiceRegistry, name_or_alias: str) -> dict:
    """
    The record of a service by any of its names: canonical, repository, database, vhost.

    Search: which service the database belongs to; where the code of a service is; find a
    service by its domain.

    Args:
        reg: the service registry of the project.
        name_or_alias: any of the names — `orders`, `shop-service-orders`, `orders_db`,
            `api.shop.example`; the host case does not matter.

    Returns:
        dict: the fields of the service plus `name` — the canonical name (print that one).

    Raises:
        ValueError: the name is not in the registry — the text lists the canonical names.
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
    raise ValueError(f'there is no service {name_or_alias!r} in the registry; services: '
                     f'{", ".join(sorted(reg.services)) or "none"}')


def project_service_field(reg: ServiceRegistry, name_or_alias: str, field_name: str) -> str:
    """
    One field of a service: the database, the repository, the vhost — by any of its names.

    Search: one field of a service by any name, database or repository or vhost of a service, what database does this service use

    Args:
        reg: the service registry of the project.
        name_or_alias: any of the names of the service (see `project_service`).
        field_name: the field (`database`, `repo`, `vhost`, ...).

    Returns:
        str: the value of the field.

    Raises:
        ValueError: there is no such service (the known ones are listed) or it has no such field (the fields are listed).
    """
    record = project_service(reg, name_or_alias)
    if field_name not in record:
        known = sorted(k for k in record if k != 'name')
        raise ValueError(f'the service {record["name"]} has no field {field_name!r}; fields: '
                         f'{", ".join(known) or "none"}')
    return record[field_name]


def project_service_registry(root='.') -> ServiceRegistry | None:
    """
    The service registry of the project from `.clacoto/clacoto_/clacoto_services.py`; no file — None.

    Search: service registry from the declaration file, read the services of the project, where services are declared

    Like the environment registry: the file loads by a fixed path, the registry is the first
    `ServiceRegistry` instance. An unfilled commented example is None as well.

    Args:
        root: the project root.

    Returns:
        ServiceRegistry or None — the project has not described its services yet; a tool that needs
        one refuses on its own, naming the path to the file.
    """
    file = project_tools_declaration(Path(root), PROJECT_TOOLS_SERVICES_FILE)
    module = project_tools_load(file, f'{PROJECT_TOOLS_NS}clacoto_services')
    if module is None:
        return None
    for value in vars(module).values():
        if isinstance(value, ServiceRegistry):
            return value
    return None


def project_services_main(argv=None) -> int:
    """CLI `project_services [--root DIR]`: print the declared service registry.

    Search: print the service registry as cli, services listing from the command line, show declared services in the shell

    Silence is also a refusal: without this entry point `project_services --help` printed nothing,
    and it was unclear whether the registry lives in the project or is not declared at all.
    """
    argv_in = list(sys.argv[1:] if argv is None else argv)
    args = [a for a in argv_in if a not in ('-h', '--help')]
    if len(argv_in) != len(args):
        print('usage: project_services [--root DIR] — show the declared service registry: '
              'a name and its keys; doctor, the logs and db read the registry')
    root = args[args.index('--root') + 1] if '--root' in args and len(args) > args.index('--root') + 1 else '.'
    reg = project_service_registry(root)
    if reg is None:
        print(f'the service registry is not declared: unpack and fill the example in '
              f'{PROJECT_TOOLS_SERVICES_FILE} (setup puts the file)')
        return 1
    for name in sorted(reg.services):
        fields = ', '.join(f'{key}={value}' for key, value in sorted(reg.services[name].items()))
        print(f'{name}: {fields}')
    if not reg.services:
        print('the registry is empty: no service has been declared yet')
    return 0


if __name__ == '__main__':
    sys.exit(project_services_main())
