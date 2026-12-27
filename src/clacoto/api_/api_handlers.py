"""The API route functions: events now, jobs next; each answers `(status, body)` from one request.

Search: API event handler, API job handlers, POST /api/events handler.

Documentation: token_api

A handler gets an `ApiRequest` (method, path, params, headers, parsed `json`, token owner,
rights and the service context) and returns `(status, payload)`. The server adds the JSON
content type and sends it; no handler and no server answer adds a CORS header.
"""
from clacoto.event_.event_store import event_store_add


def api_events_create(request) -> tuple:
    """`POST /api/events`: validate the note, write it with the token name as source, answer 201.

    Search: API events create handler, post event note through service, event id dedupe.
    """
    data = request.json if isinstance(request.json, dict) else {}
    allowed = ('area', 'level', 'title', 'detail', 'project', 't', 'id')
    for key in data:
        if key not in allowed:
            return 400, {'ok': False, 'error': f'{key} is not an accepted field'}
    result = event_store_add(
        data.get('area'), data.get('level'), data.get('title'), data.get('detail', ''),
        data.get('project', ''), data.get('t'), source=request.owner, id=data.get('id'),
        now=request.now, journal_path=request.journal_path)
    if not result.get('ok'):
        reason = str(result.get('error') or '')
        if reason and not reason.startswith('event was not written'):
            return 400, {'ok': False, 'error': reason}
        return 500, {'ok': False, 'error': 'event was not written'}
    return 201, {'ok': True, 'id': result['id']}
