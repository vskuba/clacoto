"""Job definition rules: name, title, command, schedule and timeout.

Search: validate job name, job command executable owned not writable, job timeout, job fields,
job update partial fields.

Documentation: token_api

The command is a list of texts run without a shell. The first text is an absolute path of an
existing regular executable that belongs to this user or root and that nobody else may write. A
group with this user alone in it is nobody else: many systems give every user such a group and
create files writable for it.
The schedule is optional; an empty schedule means the job runs only on request.
The optional `declared` boolean marks a job the release registered; hand-made jobs omit it.
"""
import grp
import os
import pwd
import re
import stat

from clacoto.job_.job_schedule import job_schedule_parse

JOB_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')
JOB_TITLE_CHARS = 200
JOB_DESCRIPTION_CHARS = 500
JOB_COMMAND_MAX_ARGS = 64
JOB_COMMAND_ARG_CHARS = 4096
JOB_FIELDS = frozenset(('name', 'title', 'command', 'schedule', 'timeout', 'declared',
                        'time_setting'))
JOB_COMMAND_SCRIPT_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
JOB_COMMAND_INTERPRETERS = frozenset(('python', 'python3', 'sh', 'bash', 'env'))


def job_validate_name(value) -> str:
    """Return a valid job name or raise ValueError naming `name`.

    Search: validate job name, job name characters.
    """
    if not isinstance(value, str) or not JOB_NAME_RE.match(value):
        raise _JobFieldError(
            'name must be 1-64 letters, digits, dots, dashes or underscores and start with a '
            'letter or digit')
    return value


def job_validate_title(value) -> str:
    """Clean one-line title text and cap it at 200 characters; refuse an empty title.

    Search: validate job title, clean job title.
    """
    if not isinstance(value, str):
        raise _JobFieldError('title must be text')
    clean = ''.join(' ' if ord(ch) < 32 or ord(ch) == 127 else ch for ch in value)
    clean = ' '.join(clean.split())
    if not clean:
        raise _JobFieldError('title must not be empty')
    return clean[:JOB_TITLE_CHARS]


def job_validate_command(value) -> list:
    """Validate the no-shell command list and its first executable path.

    Search: validate job command, job executable path owner not writable, no shell command.

    Raises:
        ValueError: the list, an argument or the executable fails a rule; the reason names
            `command`.
    """
    if not isinstance(value, list) or not value:
        raise _JobFieldError('command must be a non-empty list of texts')
    if len(value) > JOB_COMMAND_MAX_ARGS:
        raise _JobFieldError(f'command must have at most {JOB_COMMAND_MAX_ARGS} arguments')
    clean = []
    for index, part in enumerate(value):
        if not isinstance(part, str) or not part or '\x00' in part or len(part) > JOB_COMMAND_ARG_CHARS:
            raise _JobFieldError(f'command[{index}] must be a non-empty text without NUL')
        clean.append(part)
    path = clean[0]
    if not os.path.isabs(path):
        raise _JobFieldError('command[0] must be an absolute path')
    try:
        info = os.stat(path)
    except OSError:
        raise _JobFieldError(
            f'command[0] must be an existing executable; missing: {path}') from None
    if not stat.S_ISREG(info.st_mode) or not os.access(path, os.X_OK):
        raise _JobFieldError('command[0] must be an existing executable')
    if info.st_uid not in (os.getuid(), 0):
        raise _JobFieldError('command[0] must belong to you or root')
    if info.st_mode & stat.S_IWOTH or (
            info.st_mode & stat.S_IWGRP and not _job_group_is_own(info.st_gid)):
        raise _JobFieldError('command[0] must not be writable by others')
    return clean


def job_validate_command_name(value) -> str:
    """Return a console script name (never a path or interpreter) or raise naming `command`.

    Search: validate job command name, job console script, query job script not a path.
    """
    if not isinstance(value, str) or not JOB_COMMAND_SCRIPT_RE.match(value) \
            or value in JOB_COMMAND_INTERPRETERS or value.startswith('python') \
            or value.endswith('.py'):
        raise _JobFieldError(
            'command must be a console script name, not a path or an interpreter')
    return value


def job_validate_args(value) -> tuple:
    """Return a tuple of job arguments or raise naming `args`.

    Search: validate job arguments, job args tuple, job record args.
    """
    if isinstance(value, str) or not isinstance(value, (tuple, list)):
        raise _JobFieldError('args must be a tuple of texts')
    if len(value) > JOB_COMMAND_MAX_ARGS:
        raise _JobFieldError(f'args must have at most {JOB_COMMAND_MAX_ARGS} entries')
    clean = []
    for index, part in enumerate(value):
        if not isinstance(part, str) or not part or '\x00' in part \
                or len(part) > JOB_COMMAND_ARG_CHARS:
            raise _JobFieldError(f'args[{index}] must be a non-empty text without NUL')
        clean.append(part)
    return tuple(clean)


def job_validate_timeout(value) -> int:
    """Return an integer timeout in seconds 1..3600 or raise naming `timeout`.

    Search: validate job timeout, job timeout field.
    """
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 3600:
        raise _JobFieldError('timeout must be an integer between 1 and 3600 seconds')
    return value


def job_validate_description(value) -> str:
    """Clean one paragraph of one or two sentences and cap it at 500 characters; never raises on empty.

    Search: validate job description, declared job description, job description sentences.

    A missing or empty description is allowed — a job may declare none. A non-text value,
    NUL, text over the limit or more than two sentence ends is refused.
    """
    if value is None:
        return ''
    if not isinstance(value, str):
        raise _JobFieldError('description must be text')
    if '\x00' in value:
        raise _JobFieldError('description must not contain NUL')
    clean = ''.join(' ' if ord(ch) < 32 or ord(ch) == 127 else ch for ch in value)
    clean = ' '.join(clean.split())
    if len(clean) > JOB_DESCRIPTION_CHARS:
        raise _JobFieldError(
            f'description must be at most {JOB_DESCRIPTION_CHARS} characters')
    if len(re.findall(r'[.!?](?=\s|$)', clean)) > 2:
        raise _JobFieldError('description must be one or two sentences')
    return clean


def job_validate_schedule(value) -> str:
    """Return the normalized schedule text ('' for only on request) or raise naming it.

    Search: validate job schedule, job schedule field.
    """
    parsed = job_schedule_parse(value)
    return parsed['text'] if parsed else ''


JOB_TIME_SETTING_RE = re.compile(r'^(\d{1,2}):(\d{1,2})$')


def job_validate_time_setting(value) -> str:
    """Return the optional setting key holding a daily time ('' when unset) or raise naming it.

    Search: validate job time setting, daily time setting HH:MM, job time_setting field.

    The value is the setting key, not the time itself; an empty value means no setting
    moves the daily time. The setting's own value is checked as HH:MM by the scheduler.
    """
    if value is None:
        return ''
    if not isinstance(value, str):
        raise _JobFieldError('time_setting must be text')
    clean = value.strip()
    if not clean:
        return ''
    if not re.match(r'^[A-Za-z][A-Za-z0-9_.-]*$', clean):
        raise _JobFieldError('time_setting must be a setting key name')
    return clean


def job_validate_time_is_hhmm(value) -> bool:
    """Whether a setting value is a valid `HH:MM` daily time between 00:00 and 23:59.

    Search: setting value is HH:MM, valid daily time setting value.
    """
    if not isinstance(value, str):
        return False
    match = JOB_TIME_SETTING_RE.match(value.strip())
    if not match:
        return False
    return 0 <= int(match.group(1)) <= 23 and 0 <= int(match.group(2)) <= 59


def job_validate_declared(value) -> bool:
    """Return the optional boolean `declared` marker or raise naming `declared`.

    Search: validate job declared marker, release declared job flag.
    """
    if not isinstance(value, bool):
        raise _JobFieldError('declared must be a boolean')
    return value


def job_validate_definition(data, owner: str, existing: dict | None = None,
                            now: float = 0.0) -> dict:
    """Validate one create/update body and return the definition fields.

    Search: validate job definition, register job fields, update job by name.

    On create `title`, `command` and `timeout` are required; `schedule` may be absent or empty.
    On update missing fields keep the existing values, and the name must equal the existing
    name. Unknown fields are refused by name.

    Raises:
        ValueError: one field is wrong; the reason names the field.
    """
    if not isinstance(data, dict):
        raise _JobFieldError('job body must be a JSON object')
    unknown = sorted(set(data) - JOB_FIELDS)
    if unknown:
        raise _JobFieldError(f"unknown field '{unknown[0]}'")
    base = existing or {}
    name = data.get('name', base.get('name'))
    if name is None:
        raise _JobFieldError('name is required')
    job_validate_name(name)
    if existing is not None and name != existing.get('name'):
        raise _JobFieldError('name cannot change on update')
    if 'title' not in data and 'title' not in base:
        raise _JobFieldError('title is required')
    if 'command' not in data and 'command' not in base:
        raise _JobFieldError('command is required')
    if 'timeout' not in data and 'timeout' not in base:
        raise _JobFieldError('timeout is required')
    title = job_validate_title(data.get('title', base.get('title')))
    command = job_validate_command(data.get('command', base.get('command')))
    timeout = job_validate_timeout(data.get('timeout', base.get('timeout')))
    schedule = job_validate_schedule(data.get('schedule', base.get('schedule', '')))
    declared = job_validate_declared(data.get('declared', base.get('declared', False)))
    time_setting = job_validate_time_setting(data.get('time_setting', base.get('time_setting', '')))
    return {'name': name, 'owner': owner, 'title': title, 'command': command,
            'schedule': schedule, 'timeout': timeout, 'declared': declared,
            'time_setting': time_setting, 'now': float(now)}


class _JobFieldError(ValueError):
    """A private validation error: the public validator turns it into a reason."""


def _job_group_is_own(gid) -> bool:
    """Whether this user alone is in the group: no other member, no other user's first group."""
    try:
        me = pwd.getpwuid(os.getuid())
        group = grp.getgrgid(gid)
        return (gid == me.pw_gid and set(group.gr_mem) <= {me.pw_name}
                and all(one.pw_uid == me.pw_uid for one in pwd.getpwall() if one.pw_gid == gid))
    except (KeyError, OSError):
        return False
