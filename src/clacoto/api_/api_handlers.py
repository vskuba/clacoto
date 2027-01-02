"""The API route functions: events and jobs; each answers `(status, body)` from one request.

Search: API event handler, API job handlers, POST /api/events handler.

Documentation: token_api

A handler gets an `ApiRequest` (method, path, params, headers, parsed `json`, token owner,
rights and the service context) and returns `(status, payload)`. The server adds the JSON
content type and sends it; no handler and no server answer adds a CORS header.
"""
from clacoto.event_.event_store import event_store_add


def api_handlers_events_create(request) -> tuple:
    """`POST /api/events`: validate the note, write it with the token name as source, answer 201.

    Search: API events create handler, post event note through service, event id dedupe.
    """
    data = request.json if isinstance(request.json, dict) else {}
    allowed = ('area', 'level', 'title', 'detail', 'project', 't', 'id', 'subject', 'closes',
               'answered')
    for key in data:
        if key not in allowed:
            return 400, {'ok': False, 'error': f'{key} is not an accepted field'}
    result = event_store_add(
        data.get('area'), data.get('level'), data.get('title'), data.get('detail', ''),
        data.get('project', ''), data.get('t'), source=request.owner, id=data.get('id'),
        now=request.now, journal_path=request.journal_path,
        subject=data.get('subject', ''), closes=data.get('closes', False),
        answered=data.get('answered', False))
    if not result.get('ok'):
        reason = str(result.get('error') or '')
        if reason and not reason.startswith('event was not written'):
            return 400, {'ok': False, 'error': reason}
        return 500, {'ok': False, 'error': 'event was not written'}
    return 201, {'ok': True, 'id': result['id']}


def api_handlers_jobs_create(request) -> tuple:
    """`POST /api/jobs`: validate and register/update one job for the token owner.

    Search: API jobs create handler, register job through API, update job by name.

    A new name answers 201 and an existing name answers 200. On update omitted fields keep
    their old values; the name cannot change. An optional boolean `declared` is stored and
    returned; only the release sets it true, hand-made jobs leave it false. The next due time is recomputed from the
    schedule and the request clock; the runs and the failure state stay with the job.
    """
    from clacoto.job_.job_schedule import job_schedule_next
    from clacoto.job_.job_scheduler import job_scheduler_effective
    from clacoto.job_.job_store import job_store_update
    from clacoto.job_.job_validate import job_validate_definition, job_validate_name

    scheduler = getattr(request.service, 'jobs', None)
    if scheduler is None:
        return 500, {'ok': False, 'error': 'job scheduler is not available'}
    if not isinstance(request.json, dict):
        return 400, {'ok': False, 'error': 'job body must be a JSON object'}
    data = request.json
    try:
        job_validate_name(data.get('name'))
    except ValueError as bad:
        return 400, {'ok': False, 'error': str(bad)}
    name = data['name']
    owner = request.owner
    answer = {}

    def change(records):
        jobs = records.get(owner)
        if not isinstance(jobs, dict):
            jobs = {}
            records[owner] = jobs
        existing = jobs.get(name)
        try:
            fields = job_validate_definition(data, owner, existing, now=request.now)
        except ValueError as bad:
            answer.update({'status': 400, 'body': {'ok': False, 'error': str(bad)}})
            return False, False
        now = float(request.now)
        store_path = getattr(scheduler, 'store_path', None) or ''
        effective = job_scheduler_effective(
            {**fields, 'owner': owner, 'name': name}, store_path)
        next_due = job_schedule_next(effective, now)
        if isinstance(existing, dict):
            old_effective = job_scheduler_effective(existing, store_path)
            if old_effective == effective and existing.get('next_due'):
                next_due = existing['next_due']   # registered again as it was: its time stands
            record = dict(existing)
            record.update({'title': fields['title'], 'command': fields['command'],
                           'schedule': fields['schedule'], 'timeout': fields['timeout'],
                           'owner': owner, 'name': name, 'updated': now,
                           'next_due': next_due, 'declared': fields['declared'],
                           'time_setting': fields.get('time_setting', '')})
            created = False
        else:
            record = {'name': name, 'owner': owner, 'title': fields['title'],
                      'command': fields['command'], 'schedule': fields['schedule'],
                      'timeout': fields['timeout'], 'created': now, 'updated': now,
                      'next_due': next_due, 'runs': [], 'failing': False,
                      'last_failure': '', 'last_start': None, 'last_status': '',
                      'running': False, 'declared': fields['declared'],
                      'time_setting': fields.get('time_setting', '')}
            created = True
        jobs[name] = record
        answer.update({'status': 201 if created else 200,
                       'body': {'ok': True, 'name': name, 'created': created,
                                'job': _job_public(record)}})
        return True, True

    try:
        job_store_update(change, getattr(scheduler, 'store_path', None))
    except (ValueError, OSError):
        return 500, {'ok': False, 'error': 'job store is not available'}
    if 'status' not in answer:
        return 500, {'ok': False, 'error': 'job was not stored'}
    return answer['status'], answer['body']


def api_handlers_jobs_list(request) -> tuple:
    """`GET /api/jobs`: list only the token owner's jobs with their last 50 runs.

    Search: API jobs list handler, list jobs through API, own jobs.
    """
    from clacoto.job_.job_store import job_store_records

    scheduler = getattr(request.service, 'jobs', None)
    if scheduler is None:
        return 500, {'ok': False, 'error': 'job scheduler is not available'}
    records = job_store_records(getattr(scheduler, 'store_path', None) or '')
    jobs = records.get(request.owner) or {}
    rows = [_job_public(jobs[name]) for name in sorted(jobs)]
    return 200, {'ok': True, 'jobs': rows}


def api_handlers_jobs_drop(request) -> tuple:
    """`DELETE /api/jobs/NAME`: remove one of the token owner's jobs.

    Search: API jobs drop handler, delete job through API.
    """
    scheduler = getattr(request.service, 'jobs', None)
    if scheduler is None:
        return 500, {'ok': False, 'error': 'job scheduler is not available'}
    name = request.params.get('name', '')
    result = scheduler.drop(request.owner, name)
    if result.get('ok'):
        return 200, {'ok': True, 'name': name}
    if result.get('error') == 'job not found':
        return 404, {'ok': False, 'error': 'job not found'}
    return 500, {'ok': False, 'error': result.get('error') or 'job was not dropped'}


def api_handlers_jobs_run(request) -> tuple:
    """`POST /api/jobs/NAME/run`: start one run now unless this job is already running.

    Search: API jobs run handler, run job on request, job already running 409.
    """
    scheduler = getattr(request.service, 'jobs', None)
    if scheduler is None:
        return 500, {'ok': False, 'error': 'job scheduler is not available'}
    name = request.params.get('name', '')
    result = scheduler.run_now(request.owner, name)
    if result.get('ok'):
        return 202, {'ok': True, 'name': name, 'started': True}
    return int(result.get('status') or 500), {'ok': False,
                                             'error': result.get('error') or 'job was not started'}


def api_handlers_human_create(request) -> tuple:
    """`POST /api/human-decisions`: add one open question for the token owner as source.

    Search: API human decisions create handler, add human decision through API, ask person through API.

    A new question answers 201; the same open `what` of the same project answers 200 with
    the existing id. `why` and `recommendation` are required and not blank.
    """
    from pathlib import Path

    from clacoto.human_.human_store import human_store_add

    if not isinstance(request.json, dict):
        return 400, {'ok': False, 'error': 'human decision body must be a JSON object'}
    data = request.json
    try:
        stored = human_store_add(data.get('what'), data.get('why'), data.get('recommendation'),
                                 details=data.get('details', '') or '', project=data.get('project', '') or '',
                                 source=request.owner, now=request.now,
                                 target=_human_store_path(request))
    except ValueError as bad:
        return 400, {'ok': False, 'error': str(bad)}
    except OSError:
        return 500, {'ok': False, 'error': 'human decisions store is not available'}
    question = {key: value for key, value in stored.items() if key != 'duplicate'}
    return (200 if stored.get('duplicate') else 201), {
        'ok': True, 'id': stored['id'], 'duplicate': bool(stored.get('duplicate')),
        'question': question}


def api_handlers_human_list(request) -> tuple:
    """`GET /api/human-decisions`: list the questions, newest first; `?status=open|answered` filters.

    Search: API human decisions list handler, list human decisions through API, open human questions.
    """
    from clacoto.human_.human_store import human_store_list

    status = str(request.params.get('status') or '')
    try:
        rows = human_store_list(status, _human_store_path(request))
    except ValueError as bad:
        return 400, {'ok': False, 'error': str(bad)}
    except OSError:
        return 500, {'ok': False, 'error': 'human decisions store is not available'}
    return 200, {'ok': True, 'questions': rows}


def api_handlers_human_answer(request) -> tuple:
    """`POST /api/human-decisions/{id}/answer`: answer one open question `yes`, `no` or text.

    Search: API human decisions answer handler, answer human decision through API.
    """
    from clacoto.human_.human_store import human_store_answer

    if not isinstance(request.json, dict):
        return 400, {'ok': False, 'error': 'human decision body must be a JSON object'}
    try:
        stored = human_store_answer(request.params.get('id', ''), request.json.get('answer'),
                                    now=request.now, target=_human_store_path(request))
    except ValueError as bad:
        return 400, {'ok': False, 'error': str(bad)}
    except OSError:
        return 500, {'ok': False, 'error': 'human decisions store is not available'}
    if stored is None:
        return 404, {'ok': False, 'error': 'question not found'}
    if not stored.get('updated', True):
        return 409, {'ok': False, 'error': 'question is already answered',
                     'question': {k: v for k, v in stored.items() if k != 'updated'}}
    return 200, {'ok': True, 'question': {k: v for k, v in stored.items() if k != 'updated'}}


def _human_store_path(request) -> str:
    """The human decisions store beside the scheduler's job store; '' means the home default."""
    scheduler = getattr(request.service, 'jobs', None)
    store_path = getattr(scheduler, 'store_path', None)
    if store_path:
        from pathlib import Path
        return str(Path(store_path).with_name('human_decisions.json'))
    return ''


def _job_public(record: dict) -> dict:
    """The safe public view of one job record (no store internals beyond the documented runs)."""
    return {'name': record.get('name'), 'owner': record.get('owner'),
            'title': record.get('title'), 'command': list(record.get('command') or []),
            'schedule': record.get('schedule', ''), 'timeout': record.get('timeout'),
            'created': record.get('created'), 'updated': record.get('updated'),
            'next_due': record.get('next_due'), 'last_start': record.get('last_start'),
            'last_status': record.get('last_status', ''),
            'failing': bool(record.get('failing')),
            'running': bool(record.get('running')),
            'declared': bool(record.get('declared')),
            'time_setting': record.get('time_setting', ''),
            'runs': [dict(one) for one in (record.get('runs') or [])]}
