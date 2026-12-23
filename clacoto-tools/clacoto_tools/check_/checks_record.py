"""The package check and data records: one declaration file per package, one entry point each.

Search: package check record, package data record, working check declaration,
old version reads new data declaration, discover clacoto.checks and clacoto.data.

A package describes the small commands that prove the new environment works in
`check_/checks.py` as `CHECKS`, and the data it keeps plus its write/read commands in
`data_/data.py` as `DATA`. Both files use frozen records and both are discovered through
entry points, with the same spelling as the service record:
`<package>.check_.checks:CHECKS` and `<package>.data_.data:DATA`.

Documentation: check_package_check
"""
from __future__ import annotations

import importlib.metadata
import re
import shlex
from dataclasses import asdict, dataclass
from pathlib import Path

CHECK_RECORD_EXTENSION_GROUP = 'clacoto.checks'
DATA_RECORD_EXTENSION_GROUP = 'clacoto.data'
_CHECK_RECORD_SUFFIX = '.check_.checks'
_DATA_RECORD_SUFFIX = '.data_.data'
_RECORD_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.@-]*$')
_RECORD_PACKAGE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]*$')
_RECORD_INTERPRETERS = frozenset(('python', 'python3', 'sh', 'bash', 'env'))
_DATA_ROOTS = frozenset(('home', 'project'))


@dataclass(frozen=True)
class CheckRecord:
    """One small proof that the new environment works: a name, a command, a limit, a good answer.

    Search: working check record, check command exit code output expectation, package check timeout.

    `command` is an argv-shaped console-script line, split with `shlex`, never run through a
    shell. `expect` is a substring the answer must contain; `exit_code` is the required status;
    `stderr_absent` is a substring that must not appear; `stdin` is fed to the command. `package`
    is filled by discovery and is empty in the declaration file.
    """
    name: str
    command: str
    timeout: float = 5.0
    expect: str = ''
    exit_code: int = 0
    stdin: str = ''
    stderr_absent: str = ''
    package: str = ''

    def __post_init__(self):
        _validate_record_name('check', self.name)
        _validate_record_command('check', self.name, self.command)
        _validate_timeout('check', self.name, self.timeout)
        for field in ('expect', 'stderr_absent'):
            value = getattr(self, field)
            if not isinstance(value, str):
                raise ValueError(
                    f"check {self.name!r}: field {field!r} must be a string, found {value!r}")
            if '\x00' in value:
                raise ValueError(
                    f"check {self.name!r}: field {field!r} must not contain a NUL byte")
        if not isinstance(self.stdin, str):
            raise ValueError(
                f"check {self.name!r}: field 'stdin' must be a string, found {self.stdin!r}")
        if isinstance(self.exit_code, bool) or not isinstance(self.exit_code, int):
            raise ValueError(
                f"check {self.name!r}: field 'exit_code' must be an integer, "
                f"found {self.exit_code!r}")
        if self.package:
            _validate_record_package('check', self.name, self.package)


@dataclass(frozen=True)
class DataRecord:
    """One data store a package keeps, with the new write command and the old read command.

    Search: package data record, declared data files folders, write read command old version.

    `paths` are files or folders relative to `root`: `home` is the real user's home (copied
    into the temporary home for the check) and `project` is the project root (copied into the
    temporary project root). `write` runs in the new environment on the copy; `read` runs in
    the previous environment on the same copy. `write_expect`/`read_expect` are substrings the
    command output must contain, and `package` is filled by discovery.
    """
    name: str
    paths: tuple
    write: str
    read: str
    root: str = 'home'
    timeout: float = 5.0
    write_expect: str = ''
    read_expect: str = ''
    package: str = ''

    def __post_init__(self):
        _validate_record_name('data', self.name)
        if self.root not in _DATA_ROOTS:
            raise ValueError(
                f"data {self.name!r}: field 'root' must be 'home' or 'project', "
                f"found {self.root!r}")
        if isinstance(self.paths, str) or not isinstance(self.paths, (tuple, list)):
            raise ValueError(
                f"data {self.name!r}: field 'paths' must be a tuple of relative paths, "
                f"found {self.paths!r}")
        paths = []
        for path in self.paths:
            if not isinstance(path, str) or not path.strip():
                raise ValueError(
                    f"data {self.name!r}: field 'paths' has an empty or non-string path "
                    f"{path!r}")
            candidate = Path(path)
            if candidate.is_absolute() or '..' in candidate.parts or path.startswith('~'):
                raise ValueError(
                    f"data {self.name!r}: field 'paths' must be relative inside its root, "
                    f"found {path!r}")
            if path == '.' or not candidate.parts:
                raise ValueError(
                    f"data {self.name!r}: field 'paths' must name a file or folder, "
                    f"found {path!r}")
            paths.append(path)
        if len(set(paths)) != len(paths):
            raise ValueError(f"data {self.name!r}: field 'paths' repeats a path")
        object.__setattr__(self, 'paths', tuple(paths))
        _validate_record_command('data', self.name, self.write)
        _validate_record_command('data', self.name, self.read)
        _validate_timeout('data', self.name, self.timeout)
        for field in ('write_expect', 'read_expect'):
            value = getattr(self, field)
            if not isinstance(value, str):
                raise ValueError(
                    f"data {self.name!r}: field {field!r} must be a string, found {value!r}")
            if '\x00' in value:
                raise ValueError(
                    f"data {self.name!r}: field {field!r} must not contain a NUL byte")
        if self.package:
            _validate_record_package('data', self.name, self.package)


def checks_record_discover() -> dict:
    """Every check record installed packages declare, with the packages that failed.

    Search: read package checks, discover clacoto.checks, installed check declarations.

    The one spelling is `<package>.check_.checks:CHECKS`, where `CHECKS` is a list of
    `CheckRecord` objects. A package whose entry point is misspelled, does not load, or is
    not that list is reported in `errors` with its package and reason.

    Returns:
        dict: `{records, errors}`; records carry the package name that declared them.
    """
    return _record_discover(CHECK_RECORD_EXTENSION_GROUP, _CHECK_RECORD_SUFFIX, 'CHECKS',
                            CheckRecord, 'check')


def checks_record_data_discover() -> dict:
    """Every data record installed packages declare, with the packages that failed.

    Search: read package data declarations, discover clacoto.data, installed data records.

    The one spelling is `<package>.data_.data:DATA`, where `DATA` is a list of `DataRecord`
    objects. The answer has the same shape as `checks_record_discover`.

    Returns:
        dict: `{records, errors}`; records carry the package name that declared them.
    """
    return _record_discover(DATA_RECORD_EXTENSION_GROUP, _DATA_RECORD_SUFFIX, 'DATA',
                            DataRecord, 'data')


def checks_record_package_discover() -> dict:
    """Both package declarations at once: checks and data, with one list of errors.

    Search: discover package checks and data together, read release declarations.

    Returns:
        dict: `{checks, data, errors}` where checks/data are lists of records and errors are
        the entry-point/load errors from both groups.
    """
    checks = checks_record_discover()
    data = checks_record_data_discover()
    return {'checks': checks['records'], 'data': data['records'],
            'errors': [*checks['errors'], *data['errors']]}


def checks_record_package_dict(discovered: dict) -> dict:
    """The JSON-safe shape of `checks_record_package_discover()`; records keep their package field.

    Search: package records to JSON, release check discovery payload shape.
    """
    return {
        'checks': [asdict(one) for one in discovered.get('checks') or []],
        'data': [asdict(one) for one in discovered.get('data') or []],
        'errors': list(discovered.get('errors') or []),
    }


def checks_record_from_dict(kind: str, row: dict):
    """One `CheckRecord` or `DataRecord` from its JSON-safe shape; raises ValueError on garbage.

    Search: rebuild package record from JSON, release check record payload.
    """
    cls = CheckRecord if kind == 'check' else DataRecord
    if not isinstance(row, dict):
        raise ValueError(f'{kind} record is not an object')
    try:
        return cls(**row)
    except (TypeError, ValueError) as bad:
        raise ValueError(f'{kind} record is invalid: {bad}') from bad


def _record_discover(group: str, suffix: str, attr: str, cls, kind: str) -> dict:
    records, errors = [], []
    try:
        points = importlib.metadata.entry_points(group=group)
    except Exception as err:                              # noqa: BLE001 — report broken discovery
        return {'records': records,
                'errors': [{'package': group, 'reason': f'{type(err).__name__}: {err}'}]}
    for point in points:
        package = _record_package(point)
        value = str(getattr(point, 'value', '') or '')
        module, _, name = value.partition(':')
        if name != attr or not module.endswith(suffix) or len(module.split('.')) < 3:
            errors.append({'package': package,
                           'reason': f'entry point must be <package>{suffix}:{attr}, '
                                     f'found {value!r}'})
            continue
        try:
            raw = point.load()
            loaded = _record_registration(raw, cls, kind, package)
            records.extend(loaded)
        except Exception as err:                          # noqa: BLE001 — report broken package
            errors.append({'package': package, 'reason': f'{type(err).__name__}: {err}'})
    return {'records': records, 'errors': errors}


def _record_registration(raw, cls, kind: str, package: str) -> list:
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f'expected a list of {cls.__name__}, found {type(raw).__name__}')
    out = []
    for row in raw:
        if not isinstance(row, cls):
            name = row.get('name') if isinstance(row, dict) else ''
            where = f' {name!r}' if isinstance(name, str) and name else ''
            raise ValueError(
                f'{kind} record{where}: expected {cls.__name__}, found {type(row).__name__}')
        out.append(cls(**{**asdict(row), 'package': package}))
    return out


def _record_package(point) -> str:
    value = str(getattr(point, 'value', '') or '')
    module = value.partition(':')[0]
    parts = module.split('.')
    package = '.'.join(parts[:-2]) if len(parts) >= 3 else ''
    return package or str(getattr(point, 'name', '') or '') or '<unknown>'


def _validate_record_name(kind: str, name) -> None:
    if not isinstance(name, str) or not _RECORD_NAME_RE.match(name):
        raise ValueError(
            f"{kind} {name!r}: field 'name' must be a simple record name, found {name!r}")


def _validate_record_package(kind: str, name: str, package) -> None:
    if not isinstance(package, str) or not _RECORD_PACKAGE_RE.match(package):
        raise ValueError(
            f"{kind} {name!r}: field 'package' must be a package name, found {package!r}")


def _validate_timeout(kind: str, name: str, timeout) -> None:
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) \
            or not 0 < float(timeout) <= 3600:
        raise ValueError(
            f"{kind} {name!r}: field 'timeout' must be a number of seconds in (0, 3600], "
            f"found {timeout!r}")


def _validate_record_command(kind: str, name: str, command) -> None:
    if not isinstance(command, str) or not command.strip():
        raise ValueError(
            f"{kind} {name!r}: field 'command' must be a non-empty string, found {command!r}")
    if '\x00' in command:
        raise ValueError(f"{kind} {name!r}: field 'command' contains a NUL byte")
    try:
        parts = shlex.split(command)
    except ValueError as err:
        raise ValueError(
            f"{kind} {name!r}: field 'command' is not a shell command: {err}") from err
    if not parts:
        raise ValueError(
            f"{kind} {name!r}: field 'command' must name a console script, found empty")
    script = parts[0]
    base = Path(script).name
    if '/' in script or '\\' in script or script.startswith(('~', '.')) \
            or base in _RECORD_INTERPRETERS or base.startswith('python') \
            or base.endswith('.py'):
        raise ValueError(
            f"{kind} {name!r}: field 'command' must start with a console script, "
            f"found interpreter or path {script!r}")
