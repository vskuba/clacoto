"""The job record: one frozen declaration per job, validated and discovered by entry point.

Search: job record, declare a job, discover clacoto.jobs records, console script job declaration,
job JOBS entry point.

Documentation: token_api

A package declares its jobs in `job_/job.py` as `JOBS`, a list of frozen `JobRecord` objects,
and registers the file in `[project.entry-points."clacoto.jobs"]` with the one spelling
`<package>.job_.job:JOBS`. `command` is the name of a console script of the runtime
environment, never a path; the release turns it into the stable
`<runtime data dir>/venvs/current/bin/<script>` address. Records are discovered only through
that entry-point group, and one broken package is reported with its package and reason while
the others go on.
"""
from __future__ import annotations

import importlib.metadata
from dataclasses import dataclass

from clacoto.job_.job_validate import (job_validate_args, job_validate_command_name,
                                       job_validate_description, job_validate_name,
                                       job_validate_schedule, job_validate_time_setting,
                                       job_validate_timeout, job_validate_title)

JOB_RECORD_EXTENSION_GROUP = 'clacoto.jobs'
_JOB_RECORD_SUFFIX = '.job_.job'


@dataclass(frozen=True)
class JobRecord:
    """One job declaration: its name, title, console script, arguments, schedule and timeout.

    Search: job declaration, job record fields, console script job, scheduled job record.

    `command` names a console script of the runtime environment (never a path); `args` are its
    fixed arguments; `schedule` is empty for a job run only on request; `timeout` is seconds.
    `time_setting` names a setting whose HH:MM value moves a daily schedule on each poll.
    `description` is the short plain English account the Planned page shows beside the job;
    it belongs to the declaration and is never sent to the job store.
    """
    name: str
    title: str
    command: str
    args: tuple = ()
    schedule: str = ''
    timeout: int = 60
    time_setting: str = ''
    description: str = ''

    def __post_init__(self):
        object.__setattr__(self, 'name', job_validate_name(self.name))
        object.__setattr__(self, 'title', job_validate_title(self.title))
        object.__setattr__(self, 'command', job_validate_command_name(self.command))
        object.__setattr__(self, 'args', job_validate_args(self.args))
        object.__setattr__(self, 'schedule', job_validate_schedule(self.schedule))
        object.__setattr__(self, 'timeout', job_validate_timeout(self.timeout))
        object.__setattr__(self, 'time_setting', job_validate_time_setting(self.time_setting))
        object.__setattr__(self, 'description', job_validate_description(self.description))


def job_record_discover(*, with_owners: bool = False) -> dict:
    """Every job record the installed packages declare, with the packages that failed.

    Search: read job records, discover clacoto.jobs, installed job declarations,
    job entry point spelling, job records by owning distribution.

    The one spelling of an entry point is `<package>.job_.job:JOBS`, where `JOBS` is a list of
    `JobRecord` objects. A package whose entry point is misspelled, does not load, or is not
    that list is reported in `errors` with its package and reason, so the caller can decide;
    it is never silently dropped.

    Args:
        with_owners: add an `owners` table mapping the owning distribution name to its loaded
            records. The default answer keeps its shape `{records, errors}`.

    Returns:
        dict: `{records, errors}`. `records` is the list of `JobRecord` objects in entry-point
        order; `errors` is a list of `{package, reason}` objects. With `with_owners=True` the
        dict also carries `owners`: `{distribution name: [JobRecord, ...]}`.
    """
    records = []
    errors = []
    owners = {}
    try:
        points = importlib.metadata.entry_points(group=JOB_RECORD_EXTENSION_GROUP)
    except Exception as err:                              # noqa: BLE001 — report broken discovery
        out = {'records': records,
               'errors': [{'package': JOB_RECORD_EXTENSION_GROUP,
                           'reason': f'{type(err).__name__}: {err}'}]}
        if with_owners:
            out['owners'] = owners
        return out
    for point in points:
        package = _job_record_package(point)
        owner = _job_record_owner(point)
        value = str(getattr(point, 'value', '') or '')
        module, _, name = value.partition(':')
        if name != 'JOBS' or not module.endswith(_JOB_RECORD_SUFFIX) \
                or len(module.split('.')) < 3:
            errors.append({'package': package,
                           'reason': 'entry point must be <package>.job_.job:JOBS, '
                                     f'found {value!r}'})
            continue
        try:
            raw = point.load()
            loaded = _job_record_registration(raw)
            records.extend(loaded)
            owners.setdefault(owner, []).extend(loaded)
        except Exception as err:                          # noqa: BLE001 — report broken package
            errors.append({'package': package, 'reason': f'{type(err).__name__}: {err}'})
    out = {'records': records, 'errors': errors}
    if with_owners:
        out['owners'] = owners
    return out


def job_record_descriptions() -> dict:
    """Return the declared descriptions of the installed jobs: `{owner: {name: text}}`.

    Search: declared job descriptions, job descriptions by owner, planned job description.

    Only records that declare a description appear in the map; discovery errors stay in
    `job_record_discover` and never turn into a failed description read.
    """
    found = job_record_discover(with_owners=True)
    answer = {}
    for owner, records in sorted((found.get('owners') or {}).items()):
        for record in records:
            text = getattr(record, 'description', '') or ''
            if text:
                answer.setdefault(str(owner), {})[record.name] = text
    return answer


def _job_record_registration(raw) -> list:
    """One package's job records; anything but a list of JobRecord raises ValueError."""
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f'expected a list of JobRecord, found {type(raw).__name__}')
    for one in raw:
        if not isinstance(one, JobRecord):
            raise ValueError(f'expected JobRecord, found {type(one).__name__}')
    return list(raw)


def _job_record_owner(point) -> str:
    """The distribution that declares a job entry point; a package-name fallback."""
    try:
        dist = getattr(point, 'dist', None)
        if dist is not None:
            name = getattr(dist, 'name', '') or ''
            if not name:
                metadata = getattr(dist, 'metadata', None)
                if metadata is not None:
                    name = metadata.get('Name', '') or ''
            if name:
                return str(name).strip()
    except Exception:                                     # noqa: BLE001 — fall back to the point name
        pass
    name = str(getattr(point, 'name', '') or '').strip()
    if name:
        return name
    return _job_record_package(point).replace('_', '-')


def _job_record_package(point) -> str:
    value = str(getattr(point, 'value', '') or '')
    module = value.partition(':')[0]
    parts = module.split('.')
    package = '.'.join(parts[:-2]) if len(parts) >= 3 else ''
    return package or str(getattr(point, 'name', '') or '') or '<unknown>'
