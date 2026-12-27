"""Run one job without a shell, kill its whole process group on timeout, keep bounded output.

Search: run job command, job JSON answer last line, job timeout process group, clean job
environment, job failure event, job works again event, job last 50 runs.

Documentation: token_api

The runner starts the command list directly (no shell), in HOME, in its own session/process
group and at a lower priority (nice +10), with a clean environment that carries no token of
anyone. Stdout
and stderr are read continuously into separate bounded tails, so a huge output cannot grow
memory or stop a pipe. The last non-empty line of stdout is the one JSON answer; stderr is
never part of the answer, and its last non-empty line joins the summary of a failed run. A
non-zero exit code, silence, a non-JSON answer, an unknown status, a bad event list or the
timeout all count as failure; silence is never success. On timeout the whole process group is
killed. A failed run sends one event; the same failure in a row does not repeat it; the next
good run sends "works again".
"""
import json
import os
import signal
import subprocess
import threading
import time
from collections import deque

from clacoto.event_.event_store import event_store_add
from clacoto.job_.job_store import (JOB_RUNS_KEEP, JOB_SUMMARY_CHARS,
                                    job_store_subject, job_store_trouble_close,
                                    job_store_trouble_open, job_store_update)

JOB_OUTPUT_MAX_BYTES = 256 * 1024
JOB_EVENTS_MAX = 20
JOB_PRIORITY_NICE = 10
JOB_ANSWER_STATUSES = ('ok', 'nothing', 'failed')

# The clean environment keeps only harmless process facts; no CLACOTO_* and no token of anyone.
_JOB_ENV_KEEP = ('PATH', 'HOME', 'LANG', 'LC_ALL', 'TZ')


def job_runner_env_clean(environ=None) -> dict:
    """The clean environment of a job child: PATH/HOME/LANG/LC_ALL/TZ only, no token variable.

    Search: clean job environment, job child without tokens, job environment allowlist.
    """
    source = os.environ if environ is None else environ
    env = {}
    for key in _JOB_ENV_KEEP:
        value = source.get(key)
        if value is not None:
            env[key] = value
    env.setdefault('PATH', '/usr/local/bin:/usr/bin:/bin')
    return env


def job_runner_parse_answer(output: bytes) -> dict:
    """Parse the LAST non-empty line of output as the one JSON job answer.

    Search: parse job answer, last line JSON answer, job status ok nothing failed.

    Returns:
        `{status, summary, events}` where summary is cleaned/capped at 300 characters and
        events is the first 20 objects of the answer's list.

    Raises:
        ValueError: no answer, non-JSON, non-object, unknown status, bad summary or bad events.
    """
    last = _job_output_last_line(output)
    if not last:
        raise _JobAnswerError('no answer')
    try:
        answer = json.loads(last)
    except ValueError:
        raise _JobAnswerError('answer is not JSON') from None
    if not isinstance(answer, dict):
        raise _JobAnswerError('answer is not a JSON object')
    status = answer.get('status')
    if status not in JOB_ANSWER_STATUSES:
        raise _JobAnswerError('unknown status')
    summary = answer.get('summary', '')
    if not isinstance(summary, str):
        raise _JobAnswerError('summary must be text')
    summary = job_runner_summary_clean(summary)
    events = answer.get('events', [])
    if events is None:
        events = []
    if not isinstance(events, list):
        raise _JobAnswerError('events must be a list')
    if any(not isinstance(one, dict) for one in events[:JOB_EVENTS_MAX]):
        raise _JobAnswerError('events must be objects')
    return {'status': status, 'summary': summary,
            'events': [dict(one) for one in events[:JOB_EVENTS_MAX]]}


def job_runner_summary_clean(value) -> str:
    """One-line cleaned summary capped at 300 characters.

    Search: clean job summary, job answer summary text.
    """
    text = value if isinstance(value, str) else str(value)
    clean = ''.join(' ' if ord(ch) < 32 or ord(ch) == 127 else ch for ch in text)
    clean = ' '.join(clean.split())
    return clean[:JOB_SUMMARY_CHARS]


def job_runner_execute(job: dict, now=None) -> dict:
    """Run one job definition and answer its parsed result without writing the store.

    Search: execute job command, run job with timeout, job process group kill, job huge output.

    The result carries `start`, `seconds`, `status` (`ok`/`nothing`/`failed`), `summary`,
    `events` (only for a good answer), `exit_code`, `timed_out`, `failure_key` and `reason`.
    A missing executable, a refused start and a timeout are all failed runs, never exceptions.
    """
    clock = time.time if now is None else now
    start = float(clock())
    command = job.get('command') if isinstance(job, dict) else None
    timeout = job.get('timeout') if isinstance(job, dict) else 1
    if not isinstance(command, list) or not command:
        result = _job_failed_result(start, 'invalid job command')
        result['seconds'] = 0.0
        return result
    env = job_runner_env_clean()
    try:
        proc = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, cwd=env.get('HOME') or os.path.expanduser('~'), shell=False,
            start_new_session=True)
    except OSError as bad:
        result = _job_failed_result(start, f'cannot start job: {bad.strerror or bad}')
        result['seconds'] = max(0.0, float(clock()) - start)
        return result
    try:
        os.setpriority(os.PRIO_PGRP, proc.pid, JOB_PRIORITY_NICE)
    except OSError:
        pass

    stdout_tail = {}
    stderr_tail = {}
    readers = [
        threading.Thread(target=_job_read_tail, args=(proc.stdout, stdout_tail),
                         name='job-stdout', daemon=True),
        threading.Thread(target=_job_read_tail, args=(proc.stderr, stderr_tail),
                         name='job-stderr', daemon=True),
    ]
    for reader in readers:
        reader.start()
    timed_out = False
    exit_code = None
    try:
        exit_code = proc.wait(timeout=float(timeout))
    except subprocess.TimeoutExpired:
        timed_out = True
        _job_kill_group(proc)
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass
    finally:
        # A finished parent can leave a forked child holding stdout or stderr; clean the group.
        _job_kill_group(proc)
        for reader in readers:
            try:
                reader.join(timeout=0.5)
            except RuntimeError:
                pass
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass
    seconds = max(0.0, float(clock()) - start)
    output = stdout_tail.get('tail', b'')
    error_output = stderr_tail.get('tail', b'')
    if timed_out:
        result = _job_failed_result(start, _job_with_stderr(
            f'timed out after {timeout} s', error_output))
        result['seconds'] = seconds
        result['timed_out'] = True
        return result
    if exit_code != 0:
        try:
            answer = job_runner_parse_answer(output)
            detail = answer['summary']
        except ValueError:
            detail = ''
        message = f'exit code {exit_code}'
        if detail:
            message = f'{message}: {detail}'
        result = _job_failed_result(start, _job_with_stderr(message, error_output),
                                    reason=f'exit code {exit_code}')
        result['seconds'] = seconds
        result['exit_code'] = exit_code
        return result
    try:
        answer = job_runner_parse_answer(output)
    except ValueError as bad:
        result = _job_failed_result(start, _job_with_stderr(str(bad), error_output),
                                    reason=str(bad))
        result['seconds'] = seconds
        result['exit_code'] = exit_code
        return result
    status = answer['status']
    summary = answer['summary']
    if status == 'failed':
        result = _job_failed_result(start, _job_with_stderr(
            summary or 'job reported failed', error_output))
        result['seconds'] = seconds
        result['exit_code'] = exit_code
        result['events'] = []
        return result
    return {'start': start, 'seconds': seconds, 'status': status, 'summary': summary,
            'events': answer['events'], 'exit_code': exit_code, 'timed_out': False,
            'failure_key': '', 'reason': ''}


def job_runner_apply_result(owner: str, name: str, result: dict, journal_path='', now=None,
                     expected_created=None, store_path='') -> dict | None:
    """Store one run (keep last 50) and send failure/recovery events for the job.

    Search: save job run, job last 50 runs, job failure event once, job recovery works again.

    The job must still exist for its owner; a job dropped while its run was in flight gets no
    row and no event. A failed run sends one event and remembers its failure signature; the
    same failure next time is silent, a different failure or the next failure after recovery
    sends again. A non-failed run after failure or after a refused registration sends one
    "works again" event that closes the same subject and clears it. Two fast closing runs
    send one event: the open-trouble registry is claimed under its lock.
    """
    current = float(time.time() if now is None else now)
    answer = {'stored': False, 'event_ids': [], 'duplicate_failure': False, 'recovered': False}

    def change(records):
        jobs = records.get(owner)
        job = jobs.get(name) if isinstance(jobs, dict) else None
        if not isinstance(job, dict):
            return dict(answer), False
        if expected_created is not None and float(job.get('created') or 0.0) != float(expected_created):
            return dict(answer), False
        run = {'start': float(result.get('start', current)),
               'seconds': max(0.0, float(result.get('seconds', 0.0))),
               'status': result.get('status', 'failed'),
               'summary': job_runner_summary_clean(result.get('summary', ''))}
        runs = list(job.get('runs') or [])
        runs.append(run)
        job['runs'] = runs[-JOB_RUNS_KEEP:]
        job['last_start'] = run['start']
        job['last_status'] = run['status']
        changed = True
        event_ids = []
        if run['status'] == 'failed':
            signature = str(result.get('failure_key') or run['summary'])
            if job.get('failing') and job.get('last_failure') == signature:
                answer['duplicate_failure'] = True
                job_store_trouble_open(owner, name, now=current, store_path=store_path)
            else:
                event_id = _job_failure_event(job, owner, run, journal_path, current)
                if event_id:
                    event_ids.append(event_id)
                    job['failing'] = True
                    job['last_failure'] = signature
                    job_store_trouble_open(owner, name, now=current, store_path=store_path)
            answer['event_ids'] = event_ids
            answer['stored'] = True
            answer['job'] = dict(job)
            return dict(answer), changed
        trouble_found, event_id = job_store_trouble_close(
            owner, name,
            lambda: _job_recovery_event(job, owner, run, journal_path, current),
            store_path=store_path)
        if not trouble_found and job.get('failing'):
            event_id = _job_recovery_event(job, owner, run, journal_path, current)
        if event_id:
            event_ids.append(event_id)
            job['failing'] = False
            job['last_failure'] = ''
            answer['recovered'] = True
        answer['event_ids'] = event_ids
        answer['stored'] = True
        answer['job'] = dict(job)
        return dict(answer), changed

    try:
        return job_store_update(change, store_path or None)
    except (ValueError, OSError):
        return None


def job_runner_apply_script_events(owner: str, result: dict, journal_path='', now=None) -> list:
    """Send the successful run's answer events (up to 20) as common-form events from the owner.

    Search: job script events, job answer events into journal.
    """
    ids = []
    if result.get('status') not in ('ok', 'nothing') or result.get('timed_out'):
        return ids
    current = float(time.time() if now is None else now)
    for event in (result.get('events') or [])[:JOB_EVENTS_MAX]:
        if not isinstance(event, dict):
            continue
        fields = {}
        for key in ('area', 'level', 'title', 'detail', 'project', 't', 'id', 'subject',
                    'closes'):
            if key in event:
                fields[key] = event[key]
        fields.setdefault('t', result.get('start', current))
        saved = event_store_add(fields.get('area'), fields.get('level'), fields.get('title'),
                                detail=fields.get('detail', ''),
                                project=fields.get('project', ''),
                                t=fields.get('t'), source=owner, id=fields.get('id'),
                                now=max(current, float(result.get('start') or current)),
                                journal_path=journal_path,
                                subject=fields.get('subject', ''),
                                closes=fields.get('closes', False))
        if saved.get('ok') and saved.get('id'):
            ids.append(saved['id'])
    return ids


class _JobAnswerError(ValueError):
    """A private answer error: the answer parser turns it into a failure summary."""


def _job_failure_event(job, owner, run, journal_path, now) -> str:
    """Write one failure note; empty when the store refused it."""
    import uuid
    event_id = 'job-failure-' + uuid.uuid4().hex
    saved = event_store_add(
        'Jobs', 'bad', f"job {job.get('name')} failed", detail=run.get('summary', ''),
        project='', t=run.get('start'), source=owner, id=event_id,
        now=max(float(now), float(run.get('start', now))), journal_path=journal_path,
        subject=job_store_subject(owner, job.get('name')))
    return saved.get('id', '') if saved.get('ok') else ''


def _job_recovery_event(job, owner, run, journal_path, now) -> str:
    """Write one "works again" note; empty when the store refused it."""
    import uuid
    event_id = 'job-recovery-' + uuid.uuid4().hex
    saved = event_store_add(
        'Jobs', 'info', f"job {job.get('name')} works again", detail=run.get('summary', ''),
        project='', t=run.get('start'), source=owner, id=event_id,
        now=max(float(now), float(run.get('start', now))), journal_path=journal_path,
        subject=job_store_subject(owner, job.get('name')), closes=True)
    return saved.get('id', '') if saved.get('ok') else ''


def _job_failed_result(start: float, summary: str, reason: str = 'failed') -> dict:
    clean = job_runner_summary_clean(summary)
    return {'start': float(start), 'seconds': 0.0, 'status': 'failed', 'summary': clean,
            'events': [], 'exit_code': None, 'timed_out': False,
            'failure_key': f'{reason}:{clean}', 'reason': reason}


def _job_with_stderr(summary: str, output) -> str:
    """Add the last non-empty stderr line to one failed-run summary."""
    line = _job_output_last_line(output)
    if not line:
        return summary
    return f'{summary}; stderr: {line}' if summary else line


def _job_output_last_line(output) -> str:
    """The last non-empty line of one stdout/stderr text, stripped; '' when empty."""
    text = output.decode('utf-8', 'replace') if isinstance(output, (bytes, bytearray)) \
        else str(output or '')
    for line in reversed(text.splitlines()):
        if line.strip():
            return line.strip()
    return ''

def _job_kill_group(proc) -> None:
    """Kill the whole process group of one job child; never raises."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        if proc.poll() is None:
            proc.kill()
    except OSError:
        pass


def _job_read_tail(stream, bucket: dict) -> None:
    """Read a pipe continuously and keep only its last `JOB_OUTPUT_MAX_BYTES` bytes."""
    chunks = deque()
    total = 0
    try:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            while total > JOB_OUTPUT_MAX_BYTES and chunks:
                first = chunks[0]
                if total - len(first) >= JOB_OUTPUT_MAX_BYTES:
                    chunks.popleft()
                    total -= len(first)
                else:
                    drop = total - JOB_OUTPUT_MAX_BYTES
                    chunks[0] = first[drop:]
                    total -= drop
    except (OSError, ValueError):
        pass
    finally:
        bucket['tail'] = b''.join(chunks)
