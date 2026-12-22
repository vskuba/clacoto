"""
The environment registry of a project: where everything lives — hosts, databases, keys — in one dict, not in people's heads.

Search: environment registry of a project, where hosts databases and keys live, one dict of the environment truth
Documentation: project_env

"Where is the stage database?", "what is the dev api host called?" — the answers are scattered over
scripts, and every new tool either asks them again or, worse, guesses. `EnvRegistry` gathers the
facts about environments in one place: the environment names, host templates by role, databases by
service, the key prefix. The project declares them once in `.clacoto/clacoto_/clacoto_env.py`, the
tools only ask:

    from clacoto_.clacoto_env import SHOP_ENV
    from clacoto.project.project_env import project_env_host, project_env_key

    project_env_host(SHOP_ENV, 'stage', 'api', scheme=True)   # https://stage-api.shop.example
    project_env_key(SHOP_ENV, 'stage', 'mysql_password')      # from .env: SHOP_STAGE_MYSQL_PASSWORD

Hosts come from the template `'{env}role.domain'`: the `{env}` substitution is the environment
prefix (`dev-`, `stage-`, empty for prod), the rule lives in the registry, not in every host.
A typo in an environment name fails with "there is no such environment, here are the ones there
are", not with a silent `prod`: a wrong environment is more dangerous than a missing one.

    cct project_env [--root DIR]   # what the registry declares
"""
import sys
from dataclasses import dataclass, field
from pathlib import Path

from clacoto.project.project_keys import project_key
from clacoto.project.project_tools import (PROJECT_TOOLS_ENV_FILE, PROJECT_TOOLS_NS, project_tools_declaration,
                                project_tools_load)


# ---------------------------------------------------------------------- the registry

@dataclass(frozen=True)
class EnvRegistry:
    """The facts about the project environments: environments, hosts, databases, keys — described once, asked many times.

    Args:
        envs: the environment names in order (`('dev', 'stage', 'prod')`) — the validator and the display.
        hosts: a role → a host template with `{env}` (`{'api': '{env}api.shop.example'}`);
            `{env}` expands to the environment prefix (`dev-`, `stage-`, empty for prod),
            `{name}` is the whole environment name, `{prefix}` is the same as `{env}`.
        http_roles: the roles that go over `https://` (for `scheme=True`); the rest — `http://`.
        databases: a service → a database name (`{'orders': 'orders'}`); where a database differs
            by environment it is a template, `{name}` is exactly for those (`'orders_{name}'`).
        key_prefix: the prefix of the keys `<PREFIX>_<ENV>_<FIELD>` (`shop` → `SHOP_STAGE_TOKEN`).
        prod_name: the name of the production environment; `prod` by default.
        prod_read_only: prod is read only: tools must suppress edits there; the tool flags read
            this field instead of guessing by the environment name.
        env_prefix: the host prefix by environment; empty — the rule `prod_name → ''`, otherwise
            `'<env>-'`; change it if the project has `test-`, `preprod-` or something else.
    """
    envs: tuple = ()
    hosts: dict = field(default_factory=dict)
    http_roles: tuple = ()
    databases: dict = field(default_factory=dict)
    key_prefix: str = ''
    prod_name: str = 'prod'
    prod_read_only: bool = True
    env_prefix: dict = field(default_factory=dict)


# --------------------------------------------------------------- questions to the registry

def project_env_host(reg: EnvRegistry, env: str, role: str, scheme: bool = False) -> str:
    """
    The host of a role in an environment: the registry template plus the environment prefix; `scheme` — with a protocol.

    Search: the api host on stage; the service address in dev; the url of the
    production database.

    Args:
        reg: the environment registry of the project.
        env: the environment; a foreign name — an error listing the known ones.
        role: the host role (`api`, `db`, `opensearch`).
        scheme: add a protocol (`https://` for roles from `http_roles`, otherwise `http://`).

    Returns:
        str: a host or a url; without suffixes and paths — the caller adds those.

    Raises:
        ValueError: there is no such environment (the known ones are listed) or the role is not in the registry (the known ones are listed).
    """
    _project_env_env(reg, env)
    template = reg.hosts.get(role)
    if template is None:
        raise ValueError(f'there is no role {role!r} in the host registry; roles: '
                         f'{", ".join(sorted(reg.hosts)) or "none"}')
    host = template.format(**_project_env_fmt(reg, env))
    if not scheme:
        return host
    return f'{"https" if role in reg.http_roles else "http"}://{host}'


def project_env_database(reg: EnvRegistry, env: str, service: str) -> str:
    """
    The database name of a service in an environment from the registry; no such service — an error listing the known ones.

    Search: database name of a service in an environment, which db does this service use here, service database from the registry

    Args:
        reg: the environment registry of the project.
        env: the environment; the check is cheap, staying silent about a wrong one is expensive.
        service: the service name (canonical; the service registry expands the renames).

    Returns:
        str: the database name (a template with `{name}`, if the project set it as a template).

    Raises:
        ValueError: there is no such environment or service — the text lists the known names.
    """
    _project_env_env(reg, env)
    template = reg.databases.get(service)
    if template is None:
        raise ValueError(f'there is no service {service!r} in the database registry; databases: '
                         f'{", ".join(sorted(reg.databases)) or "none"}')
    return template.format(**_project_env_fmt(reg, env))


def project_env_key(reg: EnvRegistry, env: str, field: str, root: str = '') -> str:
    """
    The environment key by the `<KEY_PREFIX>_<ENV>_<FIELD>` convention — the `.env` root comes from git, not from cwd.

    Search: the stage database password; the dev token; a production environment key.

    Args:
        reg: the environment registry (`key_prefix` and environment validation come from it).
        env: the environment; a foreign name — an error listing the known ones.
        field: the field (`mysql_user`, `token`).
        root: a foreign checkout for the keys; empty — the main checkout.

    Returns:
        str: the value; the error texts never contain a value.

    Raises:
        ValueError: there is no such environment, or the key is missing from `.env`/`.env.local` — the key is named, not the value.
    """
    _project_env_env(reg, env)
    return project_key(reg.key_prefix, env, field, root=root)


def project_env_check(reg: EnvRegistry, env: str) -> dict:
    """
    The expanded view of an environment at one glance: hosts by role, databases by service, the prod flag.

    Search: expanded view of one environment, hosts by role and databases by service, one glance at an environment

    It serves the display tools (`env map`, `doctor`) and a person: before sending a request to an
    "almost right" environment, one looks at it.

    Args:
        reg: the environment registry of the project.
        env: the environment; a foreign name — an error listing the known ones.

    Returns:
        dict: `{'env', 'prod', 'hosts': {role: host}, 'databases': {service: database}}`.

    Raises:
        ValueError: there is no such environment; the text lists the ones there are.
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
    Whether the environment is production: exactly `prod_name`, not "looks similar as a string".

    Search: is this environment production, exact prod name compare not a guess, does this name mean prod

    The edit guardians need it: `prod_read_only` works only when prod is identified exactly.

    Raises:
        ValueError: the environment is not in the registry — the known ones are listed.
    """
    _project_env_env(reg, env)
    return env == reg.prod_name


def project_env_registry(root='.') -> EnvRegistry | None:
    """
    The environment registry of the project from `.clacoto/clacoto_/clacoto_env.py`; no file — None.

    Search: environment registry from the declaration file, read the env registry of the project, where the environments are declared

    The file loads by path (`project_tools_load`), not by import: the name is fixed and the same
    in every project. The registry is the first `EnvRegistry` instance in the file namespaces.

    Args:
        root: the project root.

    Returns:
        EnvRegistry, or None — the file was not created or is still commented out (`init` puts
        a commented example): a project without a registry does not happen, an unfilled one does.
        A tool that needs the registry must refuse on its own, naming the path to the file.
    """
    file = project_tools_declaration(Path(root), PROJECT_TOOLS_ENV_FILE)
    module = project_tools_load(file, f'{PROJECT_TOOLS_NS}clacoto_env')
    if module is None:
        return None
    for value in vars(module).values():
        if isinstance(value, EnvRegistry):
            return value
    return None


def project_env_main(argv=None) -> int:
    """CLI `project_env [--root DIR]`: print the declared environment registry.

    Search: print the environment registry as cli, env registry listing from the command line, show declared environments in the shell

    Silence is also a refusal: without this entry point `project_env --help` printed nothing, and
    it was unclear whether the registry lives in the project or is not declared at all.
    """
    argv_in = list(sys.argv[1:] if argv is None else argv)
    args = [a for a in argv_in if a not in ('-h', '--help')]
    if len(argv_in) != len(args):
        print('usage: project_env [--root DIR] — show the declared environment registry: '
              'environments, hosts, databases and key names; doctor and the environment tools read the registry')
    root = args[args.index('--root') + 1] if '--root' in args and len(args) > args.index('--root') + 1 else '.'
    reg = project_env_registry(root)
    if reg is None:
        print(f'the environment registry is not declared: unpack and fill the example in '
              f'{PROJECT_TOOLS_ENV_FILE} (setup puts the file) — until then the environment tools do not work')
        return 1
    print(f'environments: {", ".join(reg.envs) or "none"} (production — {reg.prod_name}, '
          f'read only: {reg.prod_read_only})')
    for role, pattern in reg.hosts.items():
        print(f'host {role}: {pattern}')
    for service, db in reg.databases.items():
        print(f'database {service}: {db}')
    if reg.key_prefix:
        print(f'keys: {reg.key_prefix.upper()}_<ENV>_<FIELD> (from .env/.env.local)')
    return 0


# ----------------------------------------------------------------------- below

def _project_env_env(reg: EnvRegistry, env: str) -> None:
    """An environment from the `envs` list; a foreign one — ValueError listing the known ones."""
    if env not in reg.envs:
        raise ValueError(f'there is no environment {env!r}; there are {", ".join(reg.envs) or "none"}')


def _project_env_fmt(reg: EnvRegistry, env: str) -> dict:
    """The template fields: `{env}` is the environment prefix (`stage-`, empty for prod), `{name}` is the name."""
    if env in reg.env_prefix:
        prefix = reg.env_prefix[env]
    else:
        prefix = '' if env == reg.prod_name else f'{env}-'
    return {'env': prefix, 'name': env, 'prefix': prefix}

if __name__ == '__main__':
    sys.exit(project_env_main())
