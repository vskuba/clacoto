"""Tests for the `journal_catch` gate: frame selection, context, reentrancy and install — offline.

No database: `write` is a collecting closure. The decision is checked, not the plumbing:
which traceback frame shows up in the journal line, what counts as an exception, and
whether the handler is installed exactly once.
"""
import logging
import sys
from pathlib import Path
from traceback import FrameSummary

# pytest puts this file's directory into sys.path; we rearrange the paths the same
# way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

import pytest

import clacoto.journal_.journal_catch as mod
from clacoto.journal_.journal_catch import (JournalCatch, journal_catch_context,
                                    journal_catch_failed, journal_catch_install,
                                    journal_catch_remove, journal_catch_traceback)

LAYER_FILE = '/home/proj/clacoto/mysql_/mysql_.py'          # common layer
PROJECT_FILE = '/home/proj/shop/services/sync.py'              # project code
LIB_FILE = '/usr/lib/python3.11/site-packages/pymysql/err.py'  # foreign library


@pytest.fixture(autouse=True)
def _no_handler_left():
    """The process handler is global: we install in the test and remove it after."""
    journal_catch_remove()
    yield
    journal_catch_remove()


def _rec(msg='boom', name='app.module', exc_info=None, sinfo=None,
         level=logging.ERROR, pathname='/srv/project/app/module.py'):
    return logging.LogRecord(name, level, pathname, 11, msg, None, exc_info,
                             func='do_work', sinfo=sinfo)


def _raise_here():
    raise ValueError('inner boom')


def _exc_info():
    try:
        _raise_here()
    except ValueError:
        return sys.exc_info()


# ————— what counts as an exception —————

def test_placeholder_exc_info_is_not_a_failure():
    """`logger_exception` outside except gives `(None, None, None)` — that is not an error."""
    assert not journal_catch_failed(_rec(exc_info=(None, None, None)))
    assert not journal_catch_failed(_rec())


def test_real_exception_is_a_failure():
    assert journal_catch_failed(_rec(exc_info=_exc_info()))


# ————— traceback —————

def test_traceback_formatting_keeps_the_exception():
    text = journal_catch_traceback(_rec(exc_info=_exc_info()))
    assert 'ValueError' in text and 'inner boom' in text and '_raise_here' in text


def test_placeholder_exc_info_gives_no_none_traceback():
    """Otherwise the line `NoneType: None` would land in the journal instead of emptiness."""
    assert journal_catch_traceback(_rec(exc_info=(None, None, None))) == ''


def test_stack_info_is_kept_when_no_exception():
    assert journal_catch_traceback(_rec(sinfo='Stack (most recent call last):\n  x')) == \
        'Stack (most recent call last):\n  x'
    assert journal_catch_traceback(_rec()) == ''


# ————— frame selection: project → layer → library —————

def test_frame_empty_frames_is_none():
    assert mod._frame([]) is None


def test_frame_last_own_wins_over_trailing_library():
    """The last frame is `pymysql/err.py`; show the project line that called it."""
    frames = [FrameSummary(PROJECT_FILE, 42, 'sync_users'),
              FrameSummary(LIB_FILE, 154, 'raise_mysql_exception')]
    assert mod._frame(frames).filename == PROJECT_FILE


def test_frame_prefers_project_over_layer():
    """The common-layer frame (`mysql_.py execute`) is identical for all queries — not worth showing."""
    frames = [FrameSummary(LAYER_FILE, 111, 'execute'),
              FrameSummary(PROJECT_FILE, 20, 'sync_users')]
    assert mod._frame(frames).filename == PROJECT_FILE
    # within "own" the last wins, even if the layer stands after the project
    assert mod._frame(list(reversed(frames))).filename == PROJECT_FILE


def test_frame_falls_back_to_layer_then_foreign():
    """No own frame — take the layer; only fully foreign — the last frame as is."""
    layer = [FrameSummary(LAYER_FILE, 111, 'execute'),
             FrameSummary('/x/clacoto/logging_/logging_.py', 49, 'logger_exception')]
    assert mod._frame(layer).filename.endswith('logging_.py')
    foreign = [FrameSummary(LIB_FILE, 1, 'a'), FrameSummary('/dist-packages/z.py', 2, 'b')]
    assert mod._frame(foreign).filename == '/dist-packages/z.py'


# ————— context —————

def test_context_without_exception_uses_record_fields():
    context = journal_catch_context(_rec())
    assert context['module'] == 'module'
    assert context['func'] == 'do_work'
    assert context['line'] == 11
    assert context['file'] == '/srv/project/app/module.py'
    assert 'trace_id' not in context


def test_context_with_exception_points_at_raise_site():
    """The location comes from the traceback: record fields would show the wrapper, not the failure."""
    context = journal_catch_context(_rec(exc_info=_exc_info()))
    assert Path(context['file']).name == Path(__file__).name
    assert context['func'] == '_raise_here'


def test_context_prefers_project_frame_from_real_traceback():
    """Frames from a live traceback list: the project line beats the test frame."""
    try:
        exec(compile('raise ValueError("deep")', PROJECT_FILE, 'exec'), {})
    except ValueError:
        info = sys.exc_info()
    context = journal_catch_context(_rec(exc_info=info))
    assert context['file'] == PROJECT_FILE
    assert context['line'] == 1


def test_context_carries_trace_id_as_text():
    record = _rec()
    record.trace_id = 7
    assert journal_catch_context(record)['trace_id'] == '7'


# ————— emit —————

def test_emit_calls_write_with_full_row():
    rows = []
    handler = JournalCatch('worker', lambda **kw: rows.append(kw))
    handler.emit(_rec(name='app.sync'))

    [row] = rows
    assert row['source'] == 'worker'
    assert row['message'] == 'boom'
    assert row['level'] == 'ERROR'
    assert row['logger_name'] == 'app.sync'
    assert row['traceback_text'] == ''
    assert row['context']['func'] == 'do_work'


def test_emit_skips_logger_by_prefix():
    rows = []
    handler = JournalCatch('s', lambda **kw: rows.append(kw), skip=('app.journal',))
    handler.emit(_rec(name='app.journal.writer'))
    handler.emit(_rec(name='app.sync'))
    assert [one['logger_name'] for one in rows] == ['app.sync']


def test_handle_without_logger_does_not_filter_by_level():
    """Level filtering is not in `emit`: run past the logger, the handler still writes."""
    rows = []
    handler = JournalCatch('s', lambda **kw: rows.append(kw))
    handler.handle(_rec(msg='meh', level=logging.WARNING))
    assert [one['message'] for one in rows] == ['meh']


def test_warning_through_logger_never_reaches_journal():
    """Through a real logger the level is filtered: WARNING is not an error, no lines."""
    rows = []
    logger = logging.getLogger('journal_test_levels')
    handler = JournalCatch('s', lambda **kw: rows.append(kw))
    logger.propagate = False
    logger.addHandler(handler)
    try:
        logger.warning('strange, but working')
        logger.error('bang')
    finally:
        logger.removeHandler(handler)
    assert [one['message'] for one in rows] == ['bang']


def test_emit_never_raises_out():
    """The writing code must not fail because of an unavailable journal."""
    def bad_write(**kw):
        raise RuntimeError('base down')

    handler = JournalCatch('s', bad_write)
    handler.emit(_rec())  # handleError prints to stderr but does not raise outward


def test_emit_reentrancy_guard_breaks_the_circle():
    """A write failure complaining to the same logger does not call write a second time."""
    calls = []
    handler = JournalCatch('s', lambda **kw: calls.append(kw))

    def write_and_log(**kw):
        calls.append('write')
        handler.emit(_rec(msg='inner'))  # same record from inside a record

    handler.write = write_and_log
    handler.emit(_rec(msg='outer'))
    assert calls == ['write']
    assert not getattr(mod._busy, 'flag', False)


# ————— install and removal —————

def test_install_adds_root_and_detached_only_once():
    root = logging.getLogger()
    detached = logging.getLogger('uvicorn.error')
    connected = logging.getLogger('rq.worker')
    saved = (detached.propagate, connected.propagate)
    try:
        detached.propagate, connected.propagate = False, True
        handler = journal_catch_install('server', write=lambda **kw: None)
        assert handler is not None
        assert handler in root.handlers
        assert handler in detached.handlers
        assert handler not in connected.handlers  # reaches the root itself — do not double

        assert journal_catch_install('server', write=lambda **kw: None) is None
        assert root.handlers.count(handler) == 1
    finally:
        journal_catch_remove()
        detached.propagate, connected.propagate = saved

    assert handler not in root.handlers
    assert handler not in detached.handlers


def test_remove_without_install_is_silent():
    journal_catch_remove()


def test_end_to_end_error_lands_in_journal_once():
    """Through a real logger: `error` — one journal line, `warning` — none."""
    rows = []
    journal_catch_install('test', write=lambda **kw: rows.append(kw))

    logging.getLogger('app.sync').error('boom %s', 'end')
    logging.getLogger('app.sync').warning('strange, but working')

    assert [one['message'] for one in rows] == ['boom end']
    assert rows[0]['level'] == 'ERROR'
    assert rows[0]['source'] == 'test'
