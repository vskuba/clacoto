"""The one reader and writer of `~/.local/state/clacoto/human_decisions.json` (0600, folder 0700, lock).

Search: human decisions store, read human_decisions.json, write human_decisions.json,
lock the human decisions store, human decision questions.

Documentation: human_decisions

A question is `{id, t, what, why, recommendation, details, project, source, status,
answer, answered_t}`: `what` is one line (up to 200), `why` and `recommendation` up to
500, `details` up to 2000; `status` is `open` or `answered`, `answer` is `yes`, `no` or
free text and `answered_t` is the epoch of the answer. The folder is 0700, the file and
its side lock are 0600, and every change replaces the file atomically under an exclusive
flock held for the whole read-change-write, the way the job store keeps its file. The
store is bounded: at most `HUMAN_KEEP` questions, oldest answered ones go first. The same
open `what` of the same project is not added twice: the existing id is returned.
"""
import contextlib
import fcntl
import json
import math
import os
import time
import uuid
from pathlib import Path

from clacoto_tools.file_.file_write_atomic import file_write_atomic

HUMAN_DECISIONS_REL = '.local/state/clacoto/human_decisions.json'
HUMAN_KEEP = 500
HUMAN_ANSWERED_DAYS = 90
HUMAN_WHAT_CHARS = 200
HUMAN_WHY_CHARS = 500
HUMAN_RECOMMENDATION_CHARS = 500
HUMAN_DETAILS_CHARS = 2000
HUMAN_ANSWER_CHARS = 2000
HUMAN_STATUSES = ('open', 'answered')
_HUMAN_FIELDS = frozenset(('id', 't', 'what', 'why', 'recommendation', 'details',
                           'project', 'source', 'status', 'answer', 'answered_t'))


def human_store_path() -> Path:
    """The human decisions store path in the current home.

    Search: human decisions store path, where human questions live, human_decisions.json location.
    """
    return Path.home() / HUMAN_DECISIONS_REL


def human_store_state_path(state_home='') -> Path:
    """The human decisions store path under an explicit state folder; empty — the home store.

    Search: human decisions store path for state folder, human questions under explicit state home.
    """
    if not state_home:
        return human_store_path()
    return Path(state_home) / 'clacoto' / 'human_decisions.json'


@contextlib.contextmanager
def human_store_lock(target=None):
    """Hold the exclusive side lock of one human decisions store: folder 0700, lock file 0600, flock.

    Search: lock the human decisions store, human decisions store context manager, exclusive lock.
    """
    path = Path(target) if target else human_store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
    except OSError as bad:
        raise _HumanStoreError('human decisions folder is not available') from bad
    lock_path = path.with_name(path.name + '.lock')
    try:
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as bad:
        raise _HumanStoreError('human decisions lock is not available') from bad
    try:
        try:
            os.chmod(lock_path, 0o600)
        except OSError:
            pass
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError as bad:
            raise _HumanStoreError('human decisions lock is not available') from bad
        yield path
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass


def human_store_read(target=None) -> list:
    """Read the human decisions store: a list of question dicts; missing is `[]`.

    Search: read the human decisions store, load human_decisions.json, all human questions.

    Raises:
        ValueError: the store is unreadable or a question is malformed.
    """
    path = Path(target) if target else human_store_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as bad:
        raise _HumanStoreError('human decisions store is unreadable') from bad
    if not isinstance(data, list):
        raise _HumanStoreError('human decisions store is unreadable')
    questions = []
    for entry in data:
        clean = _human_store_question(entry)
        if clean is None:
            raise _HumanStoreError('human decisions store is unreadable')
        questions.append(clean)
    return questions


def human_store_write(target, questions: list) -> None:
    """Replace the human decisions store atomically at mode 0600; caller holds the lock.

    Search: write the human decisions store, save human_decisions.json atomically.
    """
    path = Path(target) if target else human_store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        text = json.dumps(questions, ensure_ascii=False, indent=1, sort_keys=True) + '\n'
        file_write_atomic(str(path), text, mode=0o600)
    except OSError as bad:
        raise _HumanStoreError('human decisions store could not be written') from bad


def human_store_update(change, target=None):
    """Lock, read, let `change(questions)` mutate the list, write when asked, return its result.

    Search: change the human decisions store atomically, human decisions read change write.

    `change` receives the list of question dicts and returns `(result, changed)`. The lock
    covers the whole read-change-write.
    """
    with human_store_lock(target) as path:
        questions = human_store_read(path)
        result, changed = change(questions)
        if changed:
            human_store_write(path, questions)
        return result


def human_store_add(what, why, recommendation, details='', project='', source='',
                    now=None, target=None, id=None) -> dict:
    """Add one open question, or return the existing one for the same open `what` and project.

    Search: add a human decision question, ask the person a question, store a human question.

    `why` and `recommendation` are required and not blank; `what` is one line. The same
    open `what` of the same project is not added twice: the existing question is returned
    with `duplicate` True. Returns the stored question dict.

    Raises:
        ValueError: a field is wrong; the reason names the field.
    """
    clean_what = _human_required_text(what, 'what', HUMAN_WHAT_CHARS, one_line=True)
    clean_why = _human_required_text(why, 'why', HUMAN_WHY_CHARS)
    clean_rec = _human_required_text(recommendation, 'recommendation', HUMAN_RECOMMENDATION_CHARS)
    clean_details = _human_optional_text(details, 'details', HUMAN_DETAILS_CHARS)
    clean_project = _human_optional_text(project, 'project', None, one_line=True)
    clean_source = _human_optional_text(source, 'source', None, one_line=True)
    current = float(time.time() if now is None else now)
    question_id = id if isinstance(id, str) and id else uuid.uuid4().hex

    def change(questions):
        for one in questions:
            if one.get('status') == 'open' and one.get('what') == clean_what \
                    and one.get('project', '') == clean_project:
                answer = dict(one)
                answer['duplicate'] = True
                return answer, False
        question = {'id': question_id, 't': current, 'what': clean_what, 'why': clean_why,
                    'recommendation': clean_rec, 'details': clean_details,
                    'project': clean_project, 'source': clean_source,
                    'status': 'open', 'answer': '', 'answered_t': None}
        questions.append(question)
        _human_trim(questions)
        return dict(question), True

    stored = human_store_update(change, target)
    return stored


def human_store_list(status='', target=None) -> list:
    """The questions of one status (`open` or `answered`); empty status — all, newest first.

    Search: list human decision questions, open human questions, answered human questions.
    """
    if status and status not in HUMAN_STATUSES:
        raise ValueError(f"status must be one of {', '.join(HUMAN_STATUSES)} or empty")
    questions = human_store_read(target)
    rows = [one for one in questions if not status or one.get('status') == status]
    return sorted(rows, key=lambda one: float(one.get('t') or 0), reverse=True)


def human_store_answer(id, answer, now=None, target=None) -> dict | None:
    """Answer one open question with `yes`, `no` or free text; None when it is not open.

    Search: answer a human decision question, answer human question yes no text.
    """
    if not isinstance(id, str) or not id:
        raise ValueError('id must be text')
    clean = _human_required_text(answer, 'answer', HUMAN_ANSWER_CHARS)
    if clean not in ('yes', 'no') and len(clean.split()) <= 1 and clean.lower() in ('yes', 'no'):
        clean = clean.lower()
    current = float(time.time() if now is None else now)

    def change(questions):
        for one in questions:
            if one.get('id') == id:
                if one.get('status') != 'open':
                    answer = dict(one)
                    answer['updated'] = False
                    return answer, False
                one['status'] = 'answered'
                one['answer'] = clean
                one['answered_t'] = current
                answer = dict(one)
                answer['updated'] = True
                return answer, True
        return None, False

    return human_store_update(change, target)


def human_store_collect(path='', now=None) -> list:
    """The `meta.human_decisions` rows: every open question plus answered ones of the last 90 days.

    Search: collect human decisions for stats model, meta human_decisions, human decisions model rows.

    An unreadable store answers an empty list, never a failure of the whole model. Newest first.
    """
    current = float(time.time() if now is None else now)
    try:
        questions = human_store_read(Path(path) if path else human_store_path())
    except ValueError:
        return []
    horizon = current - HUMAN_ANSWERED_DAYS * 86400
    rows = []
    for one in questions:
        if one.get('status') == 'open':
            rows.append(dict(one))
        elif one.get('status') == 'answered' and float(one.get('answered_t') or 0) >= horizon:
            rows.append(dict(one))
    return sorted(rows, key=lambda one: float(one.get('t') or 0), reverse=True)


class _HumanStoreError(ValueError):
    """A private store error: helpers raise it, public functions turn it into a reason."""


def _human_trim(questions: list) -> None:
    """Keep at most `HUMAN_KEEP` questions: oldest answered ones go first, then oldest open ones."""
    while len(questions) > HUMAN_KEEP:
        for status in ('answered', 'open'):
            index = min((i for i, one in enumerate(questions) if one.get('status') == status),
                        key=lambda i: float(questions[i].get('t') or 0), default=None)
            if index is not None:
                del questions[index]
                break
        else:  # pragma: no cover — an empty list never exceeds the bound
            break


def _human_store_question(entry) -> dict | None:
    """One validated question dict or None."""
    if not isinstance(entry, dict) or set(entry) != _HUMAN_FIELDS:
        return None
    if not isinstance(entry.get('id'), str) or not entry['id']:
        return None
    if not _human_store_number(entry.get('t')):
        return None
    for key in ('what', 'why', 'recommendation', 'details', 'project', 'source'):
        if not isinstance(entry.get(key), str):
            return None
    if not entry['what'] or not entry['why'] or not entry['recommendation']:
        return None
    if len(entry['what']) > HUMAN_WHAT_CHARS or len(entry['why']) > HUMAN_WHY_CHARS \
            or len(entry['recommendation']) > HUMAN_RECOMMENDATION_CHARS \
            or len(entry['details']) > HUMAN_DETAILS_CHARS:
        return None
    if entry.get('status') not in HUMAN_STATUSES:
        return None
    if not isinstance(entry.get('answer'), str) or len(entry['answer']) > HUMAN_ANSWER_CHARS:
        return None
    answered_t = entry.get('answered_t')
    if entry['status'] == 'open':
        if entry['answer'] or answered_t is not None:
            return None
    elif not entry['answer'] or not _human_store_number(answered_t):
        return None
    return dict(entry)


def _human_store_number(value) -> bool:
    """A finite int/float (not a bool) number."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(float(value))


def _human_text(value, *, one_line=False) -> str:
    """Remove control characters; one-line fields fold whitespace to one line."""
    out = []
    for char in str(value):
        code = ord(char)
        if char == '\r':
            continue
        if char in ('\n', '\t', '\v', '\f', '\u2028', '\u2029'):
            out.append(' ')
        elif code < 32 or code == 127 or 0x80 <= code <= 0x9f:
            continue
        else:
            out.append(char)
    text = ''.join(out)
    return ' '.join(text.split()) if one_line else text.strip()


def _human_required_text(value, field, limit, *, one_line=False) -> str:
    """Required text within its character limit; a bad value raises naming the field."""
    if not isinstance(value, str):
        raise _HumanStoreError(f'{field} must be text')
    text = _human_text(value, one_line=one_line)
    if not text:
        raise _HumanStoreError(f'{field} is required')
    if len(text) > limit:
        raise _HumanStoreError(f'{field} must be at most {limit} characters')
    return text


def _human_optional_text(value, field, limit, *, one_line=False) -> str:
    """Optional text: empty is empty; the limit is checked when one is given."""
    if value is None:
        return ''
    if not isinstance(value, str):
        raise _HumanStoreError(f'{field} must be text')
    text = _human_text(value, one_line=one_line)
    if limit is not None and len(text) > limit:
        raise _HumanStoreError(f'{field} must be at most {limit} characters')
    return text
