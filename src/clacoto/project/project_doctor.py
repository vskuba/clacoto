"""
The project doctor: whether every access is alive — a key, a host, a database, a command — with one command, before a release.

Search: project doctor before a release, are keys hosts and databases alive, one command health check of the project
Documentation: project_doctor

"A run stopped on a 401/a tunnel/a broken key" is cheaper to check in advance than to discover on a
release. The registries (environments, services, keys) already know *what* has to be alive; the doctor
walks that list with cheap read-only probes and prints ✅/❌ with a hint. It never prints key values:
the report holds key names, hosts and refusal reasons.

The project declares its own list in `.clacoto/clacoto_/clacoto_doctor.py`; if it has none, the
shared checks derived from the registries run:

    cct project.project_doctor          # everything the project can see
    cct project.project_doctor --env stage --only db

Return codes: 0 — everything that is alive is alive, 1 — there is a ❌ (fix it, do not repeat it),
2 — there is nothing to check (neither declared checks nor an environment registry).
"""
import argparse
import inspect
import shutil
import socket
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from clacoto_tools.net_.net_port import NET_PORT_PROBE, net_port_free
from clacoto.project.project import clacoto_tool_dirs, project_entry_shown
from clacoto.project.project_env import project_env_host, project_env_key, project_env_registry
from clacoto.project.project_tools import (PROJECT_TOOLS_DOCTOR_FILE, PROJECT_TOOLS_NS,
                                    project_tools_declaration, project_tools_legacy_notice,
                                    project_tools_load)

# The declaration function: `clacoto_doctor_checks()` (it may take a named `env`).
PROJECT_DOCTOR_LOADS = 'clacoto_doctor_checks'
# The database probe: the server must answer, the data is not read.
PROJECT_DOCTOR_DB_SQL = 'select 1'
# The mysql credential fields by the `clacoto.project.project_db` convention — the shared check asks exactly those.
PROJECT_DOCTOR_MYSQL_FIELDS = ('mysql_user', 'mysql_password')


# ------------------------------------------------------------------- the check

@dataclass(frozen=True)
class DoctorCheck:
    """One doctor check: how to ask, what the answer means and what to do on a ❌.

    Args:
        name: the name in the table; the `--only` substring is compared with it and with `group`.
        run: called with no arguments, returns `(ok, detail)`; it may raise — the doctor counts a ❌
            with the reason; `detail` must hold no secret values (the factories below teach this).
            `ok=None` is a third state: not a breakage but an optional thing not done yet (➖); it
            does not affect the return code.
        hint: what to do on a ❌; printed only on a failed check.
        group: the report section — usually an environment (`stage`) or a topic (`secrets`).
    """
    name: str
    run: Callable = field(default_factory=lambda: (lambda: (True, '')))
    hint: str = ''
    group: str = ''


def project_doctor_run(checks: list, only: str = '') -> list[dict]:
    """
    Run the checks one by one; return the report [{name, group, ok, detail, hint}].

    Search: run the access checks; the doctor over keys and hosts; the list of
    doctor results; whether every credential is alive.

    Args:
        checks: a list of `DoctorCheck`.
        only: a substring; check only the ones that have it in their name or group (case does not
            matter). Empty — all of them.

    Returns:
        list[dict]: one line per executed check, in the order of the list; an exception out of
            `run` becomes a ❌ with the error class name in `detail`.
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
    The doctor report as text: ✅/❌/➖ one line per check, the hint under everything that is not ✅.

    Search: doctor report as text lines, checkmark table with hints, render the doctor findings

    Args:
        results: the report of `project_doctor_run`; `ok is None` — the third kind of line, ➖.

    Returns:
        str: lines ready to print, with the "N ok, M fail" summary last.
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
    lines.append(f'summary: {ok} ok, {len(results) - ok - skip} fail'
                 + (f', {skip} optional' if skip else ''))
    return '\n'.join(lines)


def project_doctor_rc(results: list[dict]) -> int:
    """The return code: 1 if at least one check failed, otherwise 0 (an empty list — 0).

    Search: doctor exit code, one if any check failed, rc of the doctor run

    The third state (`ok is None`, ➖ — an optional thing not done) is not in the code: there is
    nothing to fix there, otherwise every optional block would become a failure.
    """
    return 1 if any(row['ok'] is False for row in results) else 0


# ------------------------------------------------- the ready-made factory checks

def project_doctor_key(env_reg, env: str, field: str, root: str = '') -> DoctorCheck:
    """
    Whether the key `<PREFIX>_<ENV>_<FIELD>` is alive in the `.env`/`.env.local` of the main checkout.

    Search: is this key alive in the env files, prefix env field key check, is the credential declared

    Args:
        env_reg: the environment registry — `key_prefix` comes from it.
        env: the environment.
        field: the key field (`mysql_user`, `token`).
        root: a foreign checkout; empty — the checkout of this Clacoto.

    Returns:
        DoctorCheck: the name is the key name itself (values are never printed outward).
    """
    key = '_'.join(p for p in (env_reg.key_prefix, env, field) if p).upper()

    def run():
        try:
            project_env_key(env_reg, env, field, root=root)
        except ValueError as exc:
            return False, str(exc)
        return True, 'the value is there'
    return DoctorCheck(name=key, run=run, group=env,
                       hint='write the value into the .env.local of the main checkout '
                            '(docs/rule/env_config.md)')


def project_doctor_host(env_reg, env: str, role: str, port: int = 0,
                        timeout: float = NET_PORT_PROBE) -> DoctorCheck:
    """
    Whether the host of a role is reachable: the name expands and resolves, with `port` also a connect.

    Search: is the host of a role reachable, role host resolves and connects, can we reach the host of this role

    Args:
        env_reg: the environment registry.
        env: the environment.
        role: the host role (`api`, `db`, `opensearch`).
        port: 0 — DNS only; otherwise also a TCP connect to this port.
        timeout: the attempt ceiling (for a port) — `net_.net_port`.

    Returns:
        DoctorCheck: the detail is a host, an address from the registry, not a secret.
    """
    def run():
        host = project_env_host(env_reg, env, role)
        if not port:
            socket.getaddrinfo(host, None)
            return True, f'{host} — resolves'
        if net_port_free(port, host=host, timeout=timeout):
            return False, f'{host}:{port} — no answer'
        return True, f'{host}:{port} — accepts'
    return DoctorCheck(name=f'host {role}', run=run, group=env,
                       hint='check the tunnel (WG) and the host in the environment registry')


def project_doctor_database(env_reg, services=None, env: str = '', service: str = '',
                            sql: str = PROJECT_DOCTOR_DB_SQL, root: str = '') -> DoctorCheck:
    """
    Whether the database of a service answers: `select 1` through `clacoto.project.project_db` (the address and the credentials come from there too).

    Search: does the service database answer, select one through the project db, is this service db alive

    Args:
        env_reg: the environment registry.
        services: the service registry; empty — it loads from the project.
        env: the environment.
        service: the service by any of its names.
        sql: the probe; `select 1` by default.
        root: the project root.

    Returns:
        DoctorCheck: a connection error becomes a ❌ with the reason; key values never appear in
            the report.
    """
    def run():
        from clacoto.project.project_db import project_db_query  # late: not everyone needs the mysql stack
        project_db_query(sql, env=env, service=service,
                         env_reg=env_reg, services=services, root=root)
        return True, f'{sql} — the server answered'
    return DoctorCheck(name=f'db {service}', run=run, group=env,
                       hint=f'check the <PREFIX>_{env.upper()}_MYSQL_* keys in .env and the route to the host')


def project_doctor_command(name: str = '', command: str = '') -> DoctorCheck:
    """
    Whether a command is in PATH: `git`, `docker`, `mysqldump` — whatever the project uses.

    Search: is a command in path, git docker mysqldump present, does the toolchain command exist

    Args:
        name: the name in the report; empty — `command` itself.
        command: the command; empty — `name`.

    Returns:
        DoctorCheck: the detail is the found path or "not found in PATH".
    """
    command = command or name

    def run():
        path = shutil.which(command)
        return (True, path) if path else (False, f'{command} — not found in PATH')
    return DoctorCheck(name=name or command, run=run, group='commands',
                       hint='install the utility or add its directory to PATH')


def project_doctor_file(name: str = '', path: str = '') -> DoctorCheck:
    """
    Whether a file is in place: a config, a key, a mounted volume — "the file is there" as a fact.

    Search: is a file in place, config or key or volume exists check, does the expected file exist

    Args:
        name: the name in the report; empty — the path.
        path: the path (`~` is allowed).

    Returns:
        DoctorCheck: the detail is the path.
    """
    def run():
        got = Path(path).expanduser()
        return (True, f'{got} — there') if got.exists() else (False, f'{got} — no such file')
    return DoctorCheck(name=name or path, run=run, group='files',
                       hint='check the mount and the path in the check declaration')


def project_doctor_semantic_search() -> DoctorCheck:
    """
    Search by meaning: the encoder's libraries and model on this machine.

    Search: semantic search readiness check, is search by meaning installed, doctor check for the semantic encoder

    Ready is a ✅ with detail `ready`; a missing part is the third state (➖, `ok=None`)
    — search by words still works, so the return code does not change. The hint is the
    `--apply` command with the download sizes. One factory for the setup checklist and
    the doctor: both places show the same line.
    """
    from clacoto.tool_.tool_semantic_install import (TOOL_SEMANTIC_INSTALL_COMMAND,
                                                      TOOL_SEMANTIC_INSTALL_LIBRARIES_MB,
                                                      TOOL_SEMANTIC_INSTALL_MODEL_MB)

    def run():
        from clacoto.tool_.tool_semantic_install import tool_semantic_install_state
        state = tool_semantic_install_state()
        if state['ready']:
            return True, 'ready'
        missing = []
        if not state['libraries']:
            missing.append('libraries')
        if not state['model']:
            missing.append('model')
        return None, 'missing: ' + ', '.join(missing)
    total = TOOL_SEMANTIC_INSTALL_LIBRARIES_MB + TOOL_SEMANTIC_INSTALL_MODEL_MB
    hint = (f'{TOOL_SEMANTIC_INSTALL_COMMAND} — libraries about '
            f'{TOOL_SEMANTIC_INSTALL_LIBRARIES_MB} MB, model about '
            f'{TOOL_SEMANTIC_INSTALL_MODEL_MB} MB, about {total} MB once per machine')
    return DoctorCheck(name='Semantic search', run=run, group='search', hint=hint)


# Lines of the shadowing report that fit into one doctor line.
PROJECT_DOCTOR_SHADOW_LINES = 8


def project_doctor_shadowing(root: str = '.') -> DoctorCheck:
    """
    Whether same-named packages of the project and the layer still hide content from each other.

    Search: do same-named packages hide each other, project shadowing the layer package, name clash of project and layer modules, pytest rootdir worktree import shadowing

    Same-named packages merge automatically (`clacoto_tools.path.clacoto_path_merge_install`), but two
    kinds of silent loss survive the merge: a same-named `.py` file in a same-named package — the
    earlier copy wins, the later one is never imported — and a package `__init__.py` with real
    code behind the project's own `__init__.py` — its code never runs. The check is the report of
    `clacoto_tools.path.clacoto_path_conflicts` over the project's floors first and the layer's floors
    after — exactly the priority the import machinery sees.

    Args:
        root: the project root.

    Returns:
        DoctorCheck: group `layout`; the detail lists the hidden files, values are paths, no secrets.
    """
    def run():
        try:
            import clacoto_tools.path    # the layer layout answers the layout questions
        except ImportError:
            return True, 'no layer checkout here — a plain install has no floors to shadow'
        roots = [str(root), *[str(one) for one in clacoto_tool_dirs(root)]]
        roots.append(str(clacoto_tools.path.clacoto_path_layer_root()))
        roots += clacoto_tools.path.clacoto_path_topic_dirs()
        try:
            from clacoto.clacoto.clacoto_extensions import clacoto_plugin_floor_dirs
            roots += clacoto_plugin_floor_dirs()
        except ImportError:
            pass
        rows = clacoto_tools.path.clacoto_path_conflicts(roots)
        if not rows:
            return True, 'the merge is clean'
        shown = '; '.join(f"{one['hidden']} hidden by {one['winner']}"
                          for one in rows[:PROJECT_DOCTOR_SHADOW_LINES])
        extra = f' (+{len(rows) - PROJECT_DOCTOR_SHADOW_LINES} more)' \
            if len(rows) > PROJECT_DOCTOR_SHADOW_LINES else ''
        return False, f'{len(rows)} hidden: {shown}{extra}'
    return DoctorCheck(name='tool shadowing', run=run, group='layout',
                       hint='rename the file, fold the code into the visible one, or move the '
                            'package into a namespace of its own — the hidden copy is never imported')


def project_doctor_generic(env_reg=None, env: str = '', root: str = '.') -> list:
    """
    The shared checks from the environment registry: hosts resolve, the mysql credentials are declared where there are databases.

    Search: shared checks from the env registry, hosts resolve and credentials declared, generic environment doctor checks

    This is how the doctor of a project that has not declared its own checks runs.

    Args:
        env_reg: the environment registry; empty — load it from the environment declaration
            (`.clacoto/`, for a non-migrated one — `src/`).
        env: this environment only; empty — all of them from the registry.
        root: the project root.

    Returns:
        list[DoctorCheck]: empty — there is no environment registry (a demanding caller refuses on its own).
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
    checks.append(project_doctor_semantic_search())
    return checks


def project_doctor_local_env(root: str = '.') -> DoctorCheck:
    """
    The project's machine file `.clacoto/.env`: whether it is there, closed and out of git.

    Search: machine file check of the project, dot clacoto env present gitignored and closed, is the local env file healthy

    The file carries the machine settings of the project (the loader is
    `config_.config_local`), so the doctor cares about the file itself, never about its
    values: the detail names the keys that are set, an unset key is not listed, a value
    is never printed. Three breakages: the file is absent (setup creates it from the
    template), group or others can read it (the template lands at 0600), and git tracks
    it (the machine's names must not reach the public history).

    Args:
        root: the project root.

    Returns:
        DoctorCheck: group `files`; the detail is names and a mode, no secrets.
    """
    def run():
        import subprocess
        from clacoto_tools.config_.config_local import (CONFIG_LOCAL_DIR, CONFIG_LOCAL_FILE,
                                                  config_local_default, config_local_mode_ok,
                                                  config_local_values)
        spot = Path(root) / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE
        if not spot.is_file():
            return False, f'{CONFIG_LOCAL_DIR}/{CONFIG_LOCAL_FILE} is absent — ' \
                          'setup creates it from the key registry (0600, defaults filled in)'
        rel = spot.relative_to(Path(root)).as_posix()
        tracked = subprocess.run(['git', '-C', str(root), 'ls-files', '--error-unmatch', rel],
                                 capture_output=True)
        if tracked.returncode == 0:
            return False, f'{rel} is tracked by git — `git rm --cached {rel}`; ' \
                          'setup appends the .gitignore line'
        if not config_local_mode_ok(str(spot)):
            return False, f'{rel} has mode {oct(spot.stat().st_mode & 0o777)} — ' \
                          'group or others can read it, the template is 0600'
        values = config_local_values(str(spot))
        names = sorted(key for key, value in values.items()
                       if value and value != config_local_default(key, str(root)))
        return True, ('set: ' + ', '.join(names)) if names else 'every key — by its default'
    return DoctorCheck(name='.clacoto/.env: the machine file', group='files', run=run,
                       hint='run setup: it lays the file from the key registry, closes it to 0600 '
                            'and keeps it out of git; fill in only the keys this machine differs in')


# ------------------------------------------------------------------- the run

def project_doctor_load(root: str = '.', env: str = '') -> list | None:
    """
    The checks of the project from `.clacoto/clacoto_/clacoto_doctor.py` (for a non-migrated
    project — from `src/...`); no file — None.

    Search: project doctor checks from the declaration file, load clacoto doctor additions, read the project specific checks

    The `clacoto_doctor_checks` function may take a named `env` — then the doctor hands it the
    environment from `--env`.

    Args:
        root: the project root.
        env: the environment for the declaring function, if it asks for one.

    Returns:
        list[DoctorCheck] or None — the file is not declared (the load error is visible on stderr).
    """
    module = project_tools_load(project_tools_declaration(Path(root), PROJECT_TOOLS_DOCTOR_FILE),
                                f'{PROJECT_TOOLS_NS}clacoto_doctor')
    if module is None:
        return None
    declare = getattr(module, PROJECT_DOCTOR_LOADS, None)
    if not callable(declare):
        return None
    kwargs = {'env': env} if _project_doctor_takes_env(declare) else {}
    return list(declare(**kwargs))


def _project_doctor_takes_env(fn) -> bool:
    """Whether the declaring function takes a named `env` (`**kwargs` counts)."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return 'env' in params or any(p.kind is p.VAR_KEYWORD for p in params.values())


def _project_doctor_call(check: DoctorCheck):
    """One `run` call that turns an exception into the pair (False, reason)."""
    try:
        ok, detail = check.run()
        # `None` is the third state: not a failure but "an optional thing not done yet" (➖).
        return (None if ok is None else bool(ok)), str(detail)
    except Exception as exc:  # noqa: BLE001 — a broken key must not switch off the rest
        return False, f'{type(exc).__name__}: {exc}'


def _main(argv=None) -> int:
    """CLI: load the checks of the project (or the shared ones from the registry), run, print, rc."""
    parser = argparse.ArgumentParser(
        prog=f'{project_entry_shown()} project.project_doctor',
        description='the project doctor: whether every access is alive — a key, a host, a database, a command')
    parser.add_argument('--env', default='', help='the environment (a filter of the shared checks and a declaration argument)')
    parser.add_argument('--only', default='', help='a substring: run only the checks that matched')
    parser.add_argument('--root', default='.', help='the project root')
    ns = parser.parse_args(argv)

    root = Path(ns.root).resolve()
    notice = project_tools_legacy_notice(root)   # exactly one line per run
    if notice:
        print(notice, file=sys.stderr)
    checks = project_doctor_load(root, env=ns.env)
    declared = checks is not None
    if checks is None:
        checks = project_doctor_generic(env=ns.env, root=ns.root)
        if not checks:
            print(f'there are no checks: declare {PROJECT_TOOLS_DOCTOR_FILE} '
                  f'(clacoto_doctor_checks) or an environment registry', file=sys.stderr)
            return 2
    # The layout check belongs to every project, declared or not: a hidden tool file is a silent
    # loss whether or not the project declared its keys. The `--only` filter can still drop it.
    # The generic checks already carry the semantic line; a declared project gets it here.
    checks = [*checks, project_doctor_shadowing(root), project_doctor_local_env(root)]
    if declared:
        checks.append(project_doctor_semantic_search())
    results = project_doctor_run(checks, only=ns.only)
    print(project_doctor_text(results))
    return project_doctor_rc(results)


if __name__ == '__main__':
    sys.exit(_main())
