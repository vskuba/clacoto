"""Ask the person a question that needs a decision, list and answer those questions.

Search: ask the person a question that needs a decision, human decision question, add a
human decision, list human decisions, answer a human decision.
Documentation: human_decisions

The Python way is `human_decision_add(what, why, recommendation, details='', project='')`
and `human_decision_answer(id, answer)`: both post through the API (`POST /api/human-decisions`,
`POST /api/human-decisions/{id}/answer`) with the caller's token, the token owner becoming
the source. `why` and `recommendation` are required and not blank. The terminal way calls
the same functions:

    cct human_.human_decision --add "what" --why ... --recommendation ... [--details ...] [--project ...]
    cct human_.human_decision --list [--open|--answered] [--json]
    cct human_.human_decision --answer ID yes|no|"text"
"""
import argparse
import http.client
import json
import sys

from clacoto.api_.api_server import api_server_port_resolve
from clacoto.event_.event_note import _event_note_token

HUMAN_DECISION_TIMEOUT_S = 1.0


def human_decision_add(what, why, recommendation, details='', project='', token_file='',
                       token='', timeout=None, now=None) -> dict:
    """Add one open question through the API; never throws, answers `{ok, id, error}`.

    Search: add a human decision question, ask the person a question through API.

    The same open `what` of the same project answers the existing id with `duplicate` True.
    """
    try:
        token_text = _event_note_token(token, token_file)
        if not token_text:
            return {'ok': False, 'id': '', 'error': 'a valid token is required'}
        body = {'what': what, 'why': why, 'recommendation': recommendation,
                'details': details or '', 'project': project or ''}
        wait = HUMAN_DECISION_TIMEOUT_S if timeout is None else float(timeout)
        status, answer = _human_decision_request('POST', '/api/human-decisions', body,
                                                 token_text, wait)
        if 200 <= status < 300 and isinstance(answer, dict) and answer.get('ok'):
            return {'ok': True, 'id': str(answer.get('id') or ''), 'error': '',
                    'duplicate': bool(answer.get('duplicate'))}
        if 200 <= status < 300:
            return {'ok': False, 'id': '', 'error': 'question was not stored'}
        return {'ok': False, 'id': '', 'error': str((answer or {}).get('error') or 'question was not added')}
    except Exception:                    # noqa: BLE001 — a refused question must not break the caller
        return {'ok': False, 'id': '', 'error': 'question was not added'}


def human_decision_list(status='', token_file='', token='', timeout=None) -> dict:
    """List human decision questions through the API; answers `{ok, questions, error}`.

    Search: list human decisions through API, open human questions through API, answered human questions.

    `status` is `open`, `answered` or empty for all; the newest question comes first.
    """
    try:
        token_text = _event_note_token(token, token_file)
        if not token_text:
            return {'ok': False, 'questions': [], 'error': 'a valid token is required'}
        path = '/api/human-decisions'
        if status:
            path += '?status=' + status
        wait = HUMAN_DECISION_TIMEOUT_S if timeout is None else float(timeout)
        status_code, answer = _human_decision_request('GET', path, None, token_text, wait)
        if 200 <= status_code < 300 and isinstance(answer, dict) and answer.get('ok'):
            rows = answer.get('questions') if isinstance(answer.get('questions'), list) else []
            return {'ok': True, 'questions': rows, 'error': ''}
        return {'ok': False, 'questions': [], 'error': str((answer or {}).get('error') or 'questions were not listed')}
    except Exception:                    # noqa: BLE001 — a refused list must not break the caller
        return {'ok': False, 'questions': [], 'error': 'questions were not listed'}


def human_decision_answer(id, answer, token_file='', token='', timeout=None) -> dict:
    """Answer one open question with `yes`, `no` or free text; answers `{ok, question, error}`.

    Search: answer a human decision question through API, answer human question yes no text.
    """
    try:
        token_text = _event_note_token(token, token_file)
        if not token_text:
            return {'ok': False, 'question': None, 'error': 'a valid token is required'}
        wait = HUMAN_DECISION_TIMEOUT_S if timeout is None else float(timeout)
        status, data = _human_decision_request('POST', f'/api/human-decisions/{id}/answer',
                                               {'answer': answer}, token_text, wait)
        if 200 <= status < 300 and isinstance(data, dict) and data.get('ok'):
            return {'ok': True, 'question': data.get('question'), 'error': ''}
        return {'ok': False, 'question': None, 'error': str((data or {}).get('error') or 'question was not answered')}
    except Exception:                    # noqa: BLE001 — a refused answer must not break the caller
        return {'ok': False, 'question': None, 'error': 'question was not answered'}


def human_decision_main(argv=None) -> int:
    """CLI: add, list or answer human decision questions from the terminal.

    Search: human decision command, cct human_decision, add list answer human decisions.
    """
    parser = argparse.ArgumentParser(prog='human_decision', description=__doc__.splitlines()[0])
    parser.add_argument('--add', metavar='WHAT', help='the one-line question to ask the person')
    parser.add_argument('--why', default='', help='why a person is needed')
    parser.add_argument('--recommendation', default='', help='the recommended answer')
    parser.add_argument('--details', default='', help='optional detail text, up to 2000 characters')
    parser.add_argument('--project', default='', help='optional project or repository name')
    parser.add_argument('--list', action='store_true', help='list human decision questions')
    parser.add_argument('--open', action='store_true', help='with --list: only open questions')
    parser.add_argument('--answered', action='store_true', help='with --list: only answered questions')
    parser.add_argument('--json', action='store_true', help='with --list: print the questions as JSON')
    parser.add_argument('--answer', nargs=2, metavar=('ID', 'ANSWER'),
                        help='answer one question: ID and yes, no or free text')
    parser.add_argument('--token-file', default='', help='file holding the caller token')
    args = parser.parse_args(argv)
    if args.add is not None:
        result = human_decision_add(args.add, args.why, args.recommendation,
                                    details=args.details, project=args.project,
                                    token_file=args.token_file)
        if result['ok']:
            print(json.dumps(result, ensure_ascii=False))
            return 0
        print(result['error'], file=sys.stderr)
        return 1
    if args.list:
        if args.open and args.answered:
            print('human_decision: --open and --answered cannot be combined', file=sys.stderr)
            return 1
        status = 'open' if args.open else 'answered' if args.answered else ''
        result = human_decision_list(status, token_file=args.token_file)
        if not result['ok']:
            print(result['error'], file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result['questions'], ensure_ascii=False, indent=1))
            return 0
        for one in result['questions']:
            line = f"{one.get('id', '')}  {one.get('status', '')}  {one.get('what', '')}"
            if one.get('status') == 'answered':
                line += f" -> {one.get('answer', '')}"
            print(line)
        return 0
    if args.answer:
        result = human_decision_answer(args.answer[0], args.answer[1], token_file=args.token_file)
        if result['ok']:
            print(json.dumps(result, ensure_ascii=False))
            return 0
        print(result['error'], file=sys.stderr)
        return 1
    parser.print_help(sys.stderr)
    return 1


def _human_decision_request(method, path, body, token_text, timeout) -> tuple:
    """One API call inside the timeout; answers `(status, JSON object or {})`."""
    port = api_server_port_resolve()
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        headers = {'Authorization': 'Bearer ' + token_text}
        raw = None
        if body is not None:
            raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        connection.request(method, path, body=raw, headers=headers)
        response = connection.getresponse()
        text = response.read()
        try:
            data = json.loads(text.decode('utf-8')) if text else {}
        except (UnicodeDecodeError, ValueError):
            data = {}
        return response.status, data if isinstance(data, dict) else {}
    finally:
        connection.close()




if __name__ == '__main__':
    raise SystemExit(human_decision_main())
