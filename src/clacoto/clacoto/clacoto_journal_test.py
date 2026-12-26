"""Checks for clacoto_journal: the envelope, redaction, rotation, the readers, and the
dual-write bridge that keeps every legacy record byte-identical."""
import json
import os
import time

import pytest

from clacoto.clacoto import clacoto_journal
from clacoto.clacoto.clacoto_journal import (CLACOTO_JOURNAL_LINE_BYTES, CLACOTO_JOURNAL_VERSION,
                                             clacoto_journal_append, clacoto_journal_check,
                                             clacoto_journal_events, clacoto_journal_kinds,
                                             clacoto_journal_legacy, clacoto_journal_load,
                                             clacoto_journal_merge, clacoto_journal_normalize_row,
                                             clacoto_journal_register, clacoto_journal_rotate,
                                             clacoto_journal_tail)
from clacoto_tools.event_.event import EventField, EventRecord


# ── implementation details ──

def test_check_ok_for_a_payload_matching_the_record():
    """A payload with the required fields, right types and allowed values checks ok."""
    assert clacoto_journal_check('tool.run', {'name': 'x_.x_y', 'rc': 0, 'sec': 1.2}) == ('ok', [])
    assert clacoto_journal_check('loop.answer', {'id': 'd1', 'choice': 'later',
                                                 'action': 'snooze', 'kind': 'k', 'key': 'k',
                                                 'name': 'n', 'days': 7})[0] == 'ok'


def test_check_mismatch_names_missing_wrong_type_and_bad_value():
    """Missing required, wrong type and outside-allowed each name the field."""
    status, issues = clacoto_journal_check('tool.run', {'rc': '0'})
    assert status == 'mismatch'
    assert any('missing' in one and 'name' in one for one in issues)
    assert any('rc' in one and 'number' in one for one in issues)
    status, issues = clacoto_journal_check('loop.answer', {'id': 'd1', 'choice': 'maybe',
                                                           'action': 'accept', 'kind': 'k',
                                                           'key': 'k', 'name': 'n', 'days': 1})
    assert status == 'mismatch' and any('choice' in one for one in issues)


def test_check_undeclared_kind_and_unknown_fields_are_not_issues():
    """An undeclared kind is marked; a field the record does not list is not an issue."""
    status, _issues = clacoto_journal_check('future.kind', {'anything': 1})
    assert status == 'undeclared'
    assert clacoto_journal_check('tool.run', {'name': 'x', 'future_field': 1}) == ('ok', [])


def test_append_marks_check_and_strict_raises(tmp_path, monkeypatch):
    """An append is marked ok/mismatch/undeclared; strict raises after writing."""
    _live(monkeypatch)
    path = tmp_path / 'events.jsonl'
    assert clacoto_journal_append('tool.run', {'name': 'x', 'rc': 0}, path=str(path))
    assert clacoto_journal_append('tool.run', {'rc': 0}, path=str(path))
    assert clacoto_journal_append('future.kind', {}, path=str(path))
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [row['check'] for row in rows] == ['ok', 'mismatch', 'undeclared']
    assert 'name' in rows[1]['check_issues'][0]
    monkeypatch.setenv('CLACOTO_JOURNAL_STRICT', '1')
    with pytest.raises(ValueError):
        clacoto_journal_append('tool.run', {}, path=str(path))
    assert len(path.read_text().splitlines()) == 4       # strict still wrote the row


def test_register_adds_an_add_on_kind():
    """A registered record checks its kind; an unregistered one stays undeclared."""
    record = EventRecord(kind='sample.test', meaning='One sample test fact.',
                         fields=(EventField('name', 'str', required=True),))
    assert clacoto_journal_register(record) is True
    assert clacoto_journal_check('sample.test', {'name': 'x'}) == ('ok', [])
    assert clacoto_journal_check('sample.test', {})[0] == 'mismatch'


def test_events_reader_yields_one_kind_for_a_period(tmp_path, monkeypatch):
    """The kind reader yields only that kind, inside since/until, tolerating old rows."""
    _live(monkeypatch)
    path = tmp_path / 'events.jsonl'
    clacoto_journal_append('tool.run', {'name': 'old'}, path=str(path), ts=1000.0)
    clacoto_journal_append('tool.find', {'query': 'q'}, path=str(path), ts=2000.0)
    clacoto_journal_append('tool.run', {'name': 'new'}, path=str(path), ts=3000.0)
    assert [e['t'] for e in clacoto_journal_events('tool.run', path=str(path))] == [1000.0, 3000.0]
    assert [e['t'] for e in clacoto_journal_events('tool.run', path=str(path),
                                                   since=1500.0)] == [3000.0]
    assert [e['t'] for e in clacoto_journal_events('tool.run', path=str(path),
                                                   until=2500.0)] == [1000.0]
    assert list(clacoto_journal_events('tool.run', path=str(path), project='other')) == []



def test_append_writes_the_v1_envelope_private_file(tmp_path, monkeypatch):
    """One append lands a v1 envelope with a float time and the payload; file 0600, dir 0700."""
    _live(monkeypatch)
    path = tmp_path / 'sub' / 'events.jsonl'
    assert clacoto_journal_append('tool.run', {'name': 'x_.x_y', 'rc': 0, 'sec': 1.2},
                                  project='app', session='s1', path=str(path))
    assert oct(os.stat(path).st_mode & 0o777) == '0o600'
    assert oct(os.stat(path.parent).st_mode & 0o777) == '0o700'
    event = json.loads(path.read_text(encoding='utf-8'))
    assert event['v'] == CLACOTO_JOURNAL_VERSION == 1
    assert isinstance(event['t'], float)
    assert event['kind'] == 'tool.run' and event['project'] == 'app' and event['session'] == 's1'
    assert event['payload'] == {'name': 'x_.x_y', 'rc': 0, 'sec': 1.2}
    assert event['cwd'] == os.getcwd()


def test_append_never_throws(tmp_path, monkeypatch):
    """A directory as the file, a bad kind, a non-dict or unserializable payload — False, no raise."""
    _live(monkeypatch)
    assert clacoto_journal_append('tool.run', {}, path=str(tmp_path)) is False   # a directory
    assert clacoto_journal_append('', {}, path=str(tmp_path / 'e.jsonl')) is False
    assert clacoto_journal_append('k', 'not-a-dict', path=str(tmp_path / 'e.jsonl')) is False
    assert clacoto_journal_append('k', {'bad': object()}, path=str(tmp_path / 'e.jsonl')) is False


def test_off_switch_and_pytest_guard(tmp_path, monkeypatch):
    """TOOL_USAGE_OFF kills the write; under pytest without a path nothing is written."""
    _live(monkeypatch)
    path = tmp_path / 'e.jsonl'
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    assert clacoto_journal_append('tool.run', {}, path=str(path)) is False
    monkeypatch.delenv('TOOL_USAGE_OFF')
    monkeypatch.delenv('CLACOTO_JOURNAL_FILE', raising=False)
    assert clacoto_journal_append('tool.run', {}) is False        # pytest guard: no path, no env
    assert clacoto_journal_load() == [] and clacoto_journal_tail() == []


def test_env_file_and_dir_overrides(tmp_path, monkeypatch):
    """CLACOTO_JOURNAL_FILE wins; CLACOTO_JOURNAL_DIR places events.jsonl when no file is set."""
    _live(monkeypatch)
    monkeypatch.delenv('CLACOTO_JOURNAL_FILE', raising=False)
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)      # exercise the real-home resolution path
    monkeypatch.setenv('CLACOTO_JOURNAL_DIR', str(tmp_path / 'bydir'))
    assert clacoto_journal_append('tool.run', {'n': 1})
    assert (tmp_path / 'bydir' / 'events.jsonl').is_file()
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'byfile.jsonl'))
    assert clacoto_journal_append('tool.run', {'n': 2})
    assert (tmp_path / 'byfile.jsonl').is_file()
    assert len(clacoto_journal_load()) == 1                       # the file override governs the read


def test_session_from_env_and_caller_outranks(tmp_path, monkeypatch):
    """The session comes from the console env; the caller's session outranks it; capped at 64."""
    _live(monkeypatch)
    monkeypatch.setenv('DSH_SESSION_ID', 'env-session')
    path = tmp_path / 'e.jsonl'
    clacoto_journal_append('tool.run', {}, path=str(path))
    clacoto_journal_append('tool.run', {}, session='caller', path=str(path))
    rows = [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines()]
    assert rows[0]['session'] == 'env-session' and rows[1]['session'] == 'caller'
    monkeypatch.setenv('DSH_SESSION_ID', 'x' * 200)
    clacoto_journal_append('tool.run', {}, path=str(path))
    assert len(json.loads(path.read_text(encoding='utf-8').splitlines()[-1])['session']) == 64


def test_synthetic_marking_reuses_usage_rules(tmp_path, monkeypatch):
    """A probe flag, a board session and a card worktree mark the event synthetic with an origin."""
    _live(monkeypatch)
    path = tmp_path / 'e.jsonl'
    monkeypatch.setenv('CLACOTO_USAGE_PROBE', '1')
    clacoto_journal_append('tool.run', {}, path=str(path))
    monkeypatch.delenv('CLACOTO_USAGE_PROBE')
    clacoto_journal_append('tool.run', {}, session='continuous-abc', path=str(path))
    rows = [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines()]
    assert rows[0]['synthetic'] is True and rows[0]['origin'] == 'probe'
    assert rows[1]['synthetic'] is True and rows[1]['origin'] == 'dsh-session'


def test_live_machine_fact_ignores_probe_and_card_origin(tmp_path, monkeypatch):
    """A `live=True` fact keeps the session/cwd as given and is never marked synthetic, even
    in a probe shell or from a card worktree."""
    path = tmp_path / 'e.jsonl'
    monkeypatch.setenv('DSH_SHELL', '1')
    monkeypatch.setenv('DSH_SESSION_ID', 'continuous-abc')
    cwd = tmp_path / '.claude' / 'worktrees' / 'dsh-card'
    cwd.mkdir(parents=True)
    monkeypatch.chdir(cwd)
    assert clacoto_journal_append('machine.oom', {'key': 'k'}, project='(host)', ts=1.0,
                                  path=str(path), live=True) is True
    row = json.loads(path.read_text(encoding='utf-8').splitlines()[-1])
    assert row['session'] == '' and row['cwd'] == ''
    assert 'synthetic' not in row


def test_redaction_scrubs_secrets_and_caps_prose(tmp_path, monkeypatch):
    """Secret JSON pairs, URL passwords and auth headers are scrubbed; long prose is capped."""
    _live(monkeypatch)
    path = tmp_path / 'e.jsonl'
    payload = {'a': '{"api_password": "hunter2"}', 'b': 'socks5://user:pass@host',
               'c': 'Authorization: Bearer abc123', 'd': 'x' * 900,
               'nested': {'e': '{"token": "sk-live-9"}'}, 'list': ['{"secret": "s3cr3t"}']}
    clacoto_journal_append('find.miss', payload, path=str(path))
    got = json.loads(path.read_text(encoding='utf-8'))['payload']
    assert 'hunter2' not in got['a'] and '•••' in got['a']
    assert 'pass@' not in got['b'] and '•••' in got['b']
    assert 'abc123' not in got['c']
    assert len(got['d']) <= 401 and got['d'].endswith('…')
    assert 'sk-live-9' not in got['nested']['e']
    assert 's3cr3t' not in got['list'][0]


def test_refused_fields_dropped_and_named(tmp_path, monkeypatch):
    """Prompt/answer/transcript/run-argument fields never enter the payload; the envelope names them."""
    _live(monkeypatch)
    path = tmp_path / 'e.jsonl'
    clacoto_journal_append('tool.run', {'prompt': 'p', 'answer': 'a', 'transcript': 't',
                                        'args': ['--key'], 'arguments': 'x', 'name': 'n'},
                           path=str(path))
    event = json.loads(path.read_text(encoding='utf-8'))
    assert event['payload'] == {'name': 'n'}
    assert event['refused'] == ['answer', 'args', 'arguments', 'prompt', 'transcript']


def test_line_cap_replaces_oversize_payload_with_marker(tmp_path, monkeypatch):
    """A payload whose line exceeds the cap becomes a truncation marker; the line stays bounded."""
    _live(monkeypatch)
    path = tmp_path / 'e.jsonl'
    clacoto_journal_append('tool.run', {'blob': ['x' * 300] * 200}, path=str(path))
    line = path.read_text(encoding='utf-8').strip()
    assert len(line.encode('utf-8')) <= CLACOTO_JOURNAL_LINE_BYTES
    event = json.loads(line)
    assert event['payload']['truncated'] is True and event['payload']['bytes'] > CLACOTO_JOURNAL_LINE_BYTES
    assert 'blob' not in event['payload']


def test_a_cut_row_still_names_its_setting(tmp_path, monkeypatch):
    """The short fields stay beside the marker, the long ones go: the row still says which setting changed."""
    _live(monkeypatch)
    path = tmp_path / 'e.jsonl'
    many = {f'word{i}': '\u044f' * 120 for i in range(500)}
    clacoto_journal_append('setting.set', {'key': 'page.layout', 'who': 'dashboard', 'new': {'panels': ['x' * 300] * 200}}, path=str(path))
    clacoto_journal_append('tool.run', many, path=str(path))
    first, second = path.read_text(encoding='utf-8').splitlines()
    kept = json.loads(first)['payload']
    assert kept['key'] == 'page.layout' and kept['who'] == 'dashboard' and kept['truncated'] is True
    assert 'new' not in kept
    assert len(second.encode('utf-8')) <= CLACOTO_JOURNAL_LINE_BYTES


def test_load_filters_and_skips_broken_lines(tmp_path, monkeypatch):
    """Load filters by days/kind/session/project and skips garbage; events come back in time order."""
    _live(monkeypatch)
    path = tmp_path / 'e.jsonl'
    now = time.time()
    rows = [{'v': 1, 't': now - 9 * 86400, 'kind': 'tool.run', 'session': 's1', 'project': 'app', 'payload': {}},
            {'v': 1, 't': now, 'kind': 'find.show', 'session': 's2', 'project': 'app', 'payload': {}},
            {'v': 1, 't': now, 'kind': 'tool.run', 'session': 's1', 'project': 'other', 'payload': {}}]
    path.write_text('\n'.join(json.dumps(r) for r in rows) + '\nnot json\n[1]\n', encoding='utf-8')
    assert len(clacoto_journal_load(path=str(path))) == 3
    assert len(clacoto_journal_load(path=str(path), days=1)) == 2
    assert len(clacoto_journal_load(path=str(path), kind='tool.run')) == 2
    assert len(clacoto_journal_load(path=str(path), session='s1')) == 2
    assert len(clacoto_journal_load(path=str(path), project='app')) == 2


def test_load_window_skips_segments_written_before_it(tmp_path, monkeypatch):
    """A segment whose last write predates the window passes by whole; `days=0` still reads it.

    Search: aged rotated segment skipped by window, mtime segment skip, all-time load reads history
    """
    _live(monkeypatch)
    now = time.time()
    aged = tmp_path / 'events-20260101-000000.jsonl'
    aged.write_text(json.dumps({'v': 1, 't': now - 3 * 86400, 'kind': 'tool.run',
                                'session': 's1', 'project': 'app', 'payload': {}}) + '\n',
                    encoding='utf-8')
    os.utime(aged, (now - 3 * 86400, now - 3 * 86400))
    kept = tmp_path / 'events-20260102-000000.jsonl'            # rotated yesterday: in the window
    kept.write_text(json.dumps({'v': 1, 't': now - 0.5 * 86400, 'kind': 'tool.run',
                                'session': 's1', 'project': 'app', 'payload': {}}) + '\n',
                    encoding='utf-8')
    os.utime(kept, (now - 0.5 * 86400, now - 0.5 * 86400))
    live = tmp_path / 'events.jsonl'
    assert clacoto_journal_append('tool.run', {'name': 'x_.x_y', 'rc': 0}, session='s1',
                                  project='app', path=str(live))
    assert len(clacoto_journal_load(path=str(live), days=1)) == 2      # the aged segment: not read
    assert len(clacoto_journal_load(path=str(live))) == 3              # all time: every segment


def test_line_probe_speaks_only_certainty(monkeypatch):
    """The prefilter drops only lines certainly out; an unseen field or a floor second — parse.

    Search: journal line probe conservative, kind prefix skip without parsing, whole-second floor
    """
    _live(monkeypatch)
    since = time.time() - 86400
    floor = int(since)
    out = clacoto_journal.clacoto_journal_line_is_out
    assert out(json.dumps({'v': 1, 't': floor - 5, 'kind': 'tool.run'}), since, 'tool.')
    assert out(json.dumps({'v': 1, 't': floor + 1, 'kind': 'tests.run'}), since, 'tool.')
    assert out(json.dumps({'v': 1, 't': floor - 5, 'kind': 'tool.run'},
                          separators=(',', ':')), since, 'tool.')     # compact dumps spelling too
    assert not out(json.dumps({'v': 1, 't': floor + 1, 'kind': 'tool.run'}), since, 'tool.')
    # a line whose whole second merely touches the floor: parse, the real comparison decides
    assert not out(json.dumps({'v': 1, 't': floor + 0.4}), floor + 0.6)
    # a hand-written order keeps `kind` past the probe margin: unknown — parse
    assert not out(json.dumps({'payload': {'pad': 'y' * 300}, 'v': 1, 't': floor - 5,
                               'kind': 'tool.run'}), since, 'tool.')
    assert not out('not json at all', since, 'tool.')


def test_load_completes_a_half_written_tail_on_the_next_read(tmp_path, monkeypatch):
    """A line cut mid-write is not kept by any read; the read after it completes sees it once.

    Search: half-written journal tail line, torn last line skipped then completed
    """
    _live(monkeypatch)
    path = tmp_path / 'events.jsonl'
    event = json.dumps({'v': 1, 't': time.time(), 'kind': 'tool.run', 'session': 's',
                        'project': 'app', 'payload': {}})
    path.write_text(event[:20], encoding='utf-8')                     # cut mid-stamp
    assert clacoto_journal_load(path=str(path)) == []
    with path.open('a', encoding='utf-8') as handle:
        handle.write(event[20:] + '\n')
    assert len(clacoto_journal_load(path=str(path))) == 1


def test_default_retention_covers_the_report_window():
    """Recon 19.12 fix 7: the segment-count cap, not just the age cap, must hold the stats page's
    window. At the machine-measured ~3.3 MiB/day, the kept raw trail (CLACOTO_JOURNAL_KEEP segments
    of CLACOTO_JOURNAL_MAX_BYTES) spans >= CLACOTO_JOURNAL_DAYS days — so the unified journal's own
    find.show / verdict history does not rotate away inside `TOOL_STATS_WINDOW_DAYS` (90)."""
    measured_bytes_per_day = 3.3 * 1024 * 1024
    horizon_bytes = clacoto_journal.CLACOTO_JOURNAL_DAYS * measured_bytes_per_day
    kept_bytes = clacoto_journal.CLACOTO_JOURNAL_KEEP * clacoto_journal.CLACOTO_JOURNAL_MAX_BYTES
    assert kept_bytes >= horizon_bytes
    assert clacoto_journal.CLACOTO_JOURNAL_DAYS >= 90        # the report window the page draws
    # the live segment stays above the session reader's 4 MiB tail (the documented layout invariant)
    assert clacoto_journal.CLACOTO_JOURNAL_MAX_BYTES > clacoto_journal.CLACOTO_JOURNAL_TAIL_BYTES


def test_rotate_size_trigger_keep_and_age(tmp_path, monkeypatch):
    """Rotation renames the over-cap live segment; keep caps the count; the age cap drops old ones."""
    _live(monkeypatch)
    path = tmp_path / 'events.jsonl'
    clacoto_journal_append('tool.run', {'n': 1}, path=str(path))
    got = clacoto_journal_rotate(path=str(path), max_bytes=0, keep=8)
    assert got['rotated'] and os.path.isfile(got['rotated']) and not path.exists()
    clacoto_journal_append('tool.run', {'n': 2}, path=str(path))
    assert len(clacoto_journal_load(path=str(path))) == 2          # reads across segments
    # keep=1 keeps only the newest rotated segment, the live one stays
    got = clacoto_journal_rotate(path=str(path), max_bytes=10**9, keep=1)
    assert got['rotated'] == '' and got['kept'] == 1
    # age cap: backdate the rotated segment, then rotate with days=1
    old = [p for p in tmp_path.glob('events-*.jsonl')][0]
    os.utime(old, (time.time() - 100 * 86400, time.time() - 100 * 86400))
    got = clacoto_journal_rotate(path=str(path), max_bytes=10**9, days=1)
    assert str(old) in got['dropped']
    assert len(clacoto_journal_load(path=str(path))) == 1          # only the live event remains


def test_rotate_lock_sidecar_and_no_double(tmp_path, monkeypatch):
    """Rotation holds a flock sidecar; a second rotate under the cap does not rename again."""
    _live(monkeypatch)
    path = tmp_path / 'events.jsonl'
    clacoto_journal_append('tool.run', {'n': 1}, path=str(path))
    clacoto_journal_rotate(path=str(path), max_bytes=0)
    assert (tmp_path / 'events.lock').is_file()
    clacoto_journal_append('tool.run', {'n': 2}, path=str(path))
    got = clacoto_journal_rotate(path=str(path), max_bytes=10**9)   # under the cap: no rename
    assert got['rotated'] == '' and path.is_file()


def test_tail_walks_segments_newest_first(tmp_path, monkeypatch):
    """The tail reads the newest bytes across segments and drops a partial first line."""
    _live(monkeypatch)
    path = tmp_path / 'events.jsonl'
    for i in range(6):
        clacoto_journal_append('tool.run', {'n': i}, path=str(path))
    clacoto_journal_rotate(path=str(path), max_bytes=0)            # first batch into a segment
    for i in range(6, 10):
        clacoto_journal_append('tool.run', {'n': i}, path=str(path))
    full = clacoto_journal_tail(path=str(path), nbytes=10**9)
    assert [e['payload']['n'] for e in full] == list(range(10))
    one_line = len(path.read_bytes().splitlines()[-1]) + 1         # a budget of ~two live lines
    small = clacoto_journal_tail(path=str(path), nbytes=one_line * 2)
    assert small and small[-1]['payload']['n'] == 9                # the newest event is present
    assert len(small) < len(full)
    assert clacoto_journal_tail(path=str(path), nbytes=0) == []


def test_normalize_row_renames_old_decision_and_stray_rows():
    """Old `gate.decision` rows read as `hook.decision` with the field moved to `hook`;
    old stray rows read as `hook.stray_file`; other rows pass through and the input is untouched."""
    decision = {'v': 1, 't': 1.0, 'kind': 'gate.decision', 'session': 's', 'project': 'p',
                'payload': {'gate': 'deploy', 'verdict': 'deny', 'event': 'PreToolUse',
                            'key': 'git', 'valve_used': ''}}
    got = clacoto_journal_normalize_row(decision)
    assert got['kind'] == 'hook.decision'
    assert got['payload']['hook'] == 'deploy' and 'gate' not in got['payload']
    assert decision['kind'] == 'gate.decision' and decision['payload']['gate'] == 'deploy'
    stray = {'v': 1, 't': 2.0, 'kind': 'gate.stray_file', 'session': 's', 'project': 'p',
             'payload': {'fact': 'cancel_once', 'key': '/repo/x.txt', 'root': '/repo',
                         'n': 1, 'files': ['/repo/x.txt']}}
    got = clacoto_journal_normalize_row(stray)
    assert got['kind'] == 'hook.stray_file' and got['payload'] == stray['payload']
    other = {'v': 1, 't': 3.0, 'kind': 'tool.run', 'session': 's', 'project': 'p',
             'payload': {'name': 'x_.x_y'}}
    assert clacoto_journal_normalize_row(other) is other
    assert clacoto_journal_normalize_row('not a row') == 'not a row'
    # a row already carrying both fields keeps the new one
    both = {'v': 1, 't': 4.0, 'kind': 'gate.decision', 'session': 's', 'project': 'p',
            'payload': {'gate': 'old-name', 'hook': 'new-name', 'verdict': 'deny'}}
    assert clacoto_journal_normalize_row(both)['payload']['hook'] == 'new-name'


def test_kinds_returns_a_fresh_copy():
    """The base-owned kinds come back with their text policy; mutating the copy leaves the source."""
    kinds = clacoto_journal_kinds()
    assert set(kinds) == {'tool.run', 'tool.find', 'tool.find_docs', 'tool.recipe',
                          'find.show', 'find.miss',
                          'find.choice',
                          'hook.timing', 'hook.decision', 'hook.stray_file', 'loop.verdict',
                          'loop.answer', 'deploy.integrate', 'deploy.release', 'machine.disk',
                          'machine.oom', 'machine.service',
                          'memory.draft', 'memory.trusted', 'memory.demoted', 'tests.run',
                          'tests.home_write', 'tests.memory', 'tests.coverage', 'docs.unchanged',
                          'lint.debt', 'lekalo14.check', 'setting.set', 'tests.slots.set'}
    assert kinds['find.miss']['human_fields'] == ('query', 'step', 'context')
    kinds['tool.run']['text_fields'] = ()
    assert clacoto_journal_kinds()['tool.run']['text_fields'] == ('name',)


def test_the_observability_kinds_journal_and_scrub(tmp_path, monkeypatch):
    """The step-2 kinds are appendable, and every string of their payload goes through redaction."""
    _live(monkeypatch)
    path = tmp_path / 'events.jsonl'

    for kind, payload in (
            ('hook.timing', {'event': 'PreToolUse:Bash', 'timings': {'a': 1.2}, 'total_ms': 3.4,
                             'budget_ms': 300.0, 'skipped': {'b': 'valve X is open'}}),
            ('hook.decision', {'hook': 'deploy', 'verdict': 'deny', 'event': 'PreToolUse',
                               'key': 'git', 'valve_used': ''}),
            ('hook.stray_file', {'fact': 'cancel_once', 'key': '/repo/x.txt', 'root': '/repo',
                                 'n': 1, 'files': ['/repo/x.txt']}),
            ('deploy.integrate', {'repo': 'demo', 'step': 'test', 'result': 'fail',
                                  'seconds': 2.5, 'ok': False, 'log': '/logs/demo-integrate.log'}),
            ('lint.debt', {'repo': 'demo', 'counts': {'search_line': 642, 'test_docstring': 1955}})):
        assert clacoto_journal_append(kind, payload, path=str(path))

    events = json.loads('[' + ','.join(
        one for one in path.read_text(encoding='utf-8').splitlines()) + ']')
    assert [one['kind'] for one in events] == ['hook.timing', 'hook.decision',
                                               'hook.stray_file', 'deploy.integrate', 'lint.debt']

    assert clacoto_journal_append('hook.decision', {'hook': 'x', 'key': '{"token": "sk-live-9"}'},
                                  path=str(path))
    assert 'sk-live-9' not in path.read_text(encoding='utf-8')      # the scrub reaches these kinds too


def test_usage_dual_write_keeps_legacy_bytes(tmp_path, monkeypatch):
    """tool_usage_log writes the legacy record byte-identical AND a tool.<kind> journal event."""
    from clacoto.tool_.tool_usage import tool_usage_log
    _live(monkeypatch)
    monkeypatch.setenv('CLACOTO_USAGE_PROBE', '1')
    legacy = tmp_path / 'usage.jsonl'
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(legacy))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    fixed = 1765900000.9
    monkeypatch.setattr(time, 'time', lambda: fixed)
    assert tool_usage_log('run', 'app', str(legacy), name='x_.x_y', rc=0, sec=1,
                          session='s1', cwd=str(tmp_path))
    expected = {'t': int(fixed), 'kind': 'run', 'project': 'app', 'synthetic': True,
                'origin': 'probe', 'cwd': str(tmp_path), 'name': 'x_.x_y', 'rc': 0, 'sec': 1,
                'session': 's1'}
    assert legacy.read_text(encoding='utf-8') == json.dumps(expected, ensure_ascii=False) + '\n'
    event = json.loads(journal.read_text(encoding='utf-8'))
    assert event['kind'] == 'tool.run' and event['t'] == fixed
    assert event['payload']['name'] == 'x_.x_y' and event['session'] == 's1'


def test_find_journal_dual_write_keeps_legacy_bytes(tmp_path, monkeypatch):
    """tool_find_journal_add writes the legacy record byte-identical AND a find.show event."""
    from clacoto.tool_.tool_find_journal import tool_find_journal_add
    _live(monkeypatch)
    monkeypatch.setenv('DSH_SESSION_ID', 's1')                     # a probe with a session still writes
    legacy = tmp_path / 'recipes.jsonl'
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('TOOL_FIND_JOURNAL_FILE', str(legacy))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    fixed = 1765900000.9
    monkeypatch.setattr(time, 'time', lambda: fixed)
    monkeypatch.setattr('clacoto.tool_.tool_find_journal.uuid.uuid4',
                        lambda: type('U', (), {'hex': '0123456789abcdef0123'})())
    monkeypatch.setattr('clacoto.clacoto.clacoto_hook_widgets.clacoto_hook_widgets_layer_version',
                        lambda: '1.2.3')
    step = {'text': 'q', 'lexical': 'x_.x_y', 'lexical_score': 1.0, 'confidence': 100.0,
            'affinity_moved': False, 'weak': False, 'verdict': 'confident'}
    norm = dict(step, cache='miss', memory='none', choices=[], ambiguous=False)
    assert tool_find_journal_add('q', 'flat', [step], saved_recipe=None, path=str(legacy))
    expected = {'t': fixed, 'session': 's1', 'cwd': os.getcwd(), 'kind': 'flat', 'query': 'q',
                'search_id': '0123456789abcdef', 'steps': [norm], 'saved_recipe': None,
                'cache': 'miss', 'memory': 'none', 'choices': [], 'ambiguous': False,
                'verdict': 'confident', 'layer_version': '1.2.3'}
    assert legacy.read_text(encoding='utf-8') == json.dumps(expected, ensure_ascii=False) + '\n'
    event = json.loads(journal.read_text(encoding='utf-8'))
    assert event['kind'] == 'find.show' and event['t'] == fixed and event['session'] == 's1'
    assert event['payload']['query'] == 'q' and event['payload']['steps'] == [norm]
    assert event['payload']['cache'] == 'miss' and event['payload']['memory'] == 'none'


def test_missing_dual_write_keeps_legacy_bytes(tmp_path, monkeypatch):
    """tool_missing_add writes the legacy line byte-identical AND a find.miss event with scrubbed context."""
    from clacoto.tool_.tool_missing import tool_missing_add
    _live(monkeypatch)
    legacy = tmp_path / 'missing.jsonl'
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('TOOL_MISSING_FILE', str(legacy))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    fixed = 1765900000.9
    monkeypatch.setattr(time, 'time', lambda: fixed)
    record = {'t': fixed, 'session': 's1', 'cwd': str(tmp_path), 'query': 'q',
              'steps': [{'text': 'q', 'lexical': None, 'reranker': None, 'reranker_score': None,
                         'reranker_none': True}]}
    monkeypatch.setattr('clacoto.tool_.tool_missing._context_of',
                        lambda *a, **k: 'pw={"api_password": "hunter2"}')
    monkeypatch.setattr('clacoto.tool_.tool_missing._project_of', lambda *a, **k: 'app')
    assert tool_missing_add(record, path=str(legacy)) == 1
    expected = {'t': fixed, 'session': 's1', 'project': 'app', 'cwd': str(tmp_path), 'query': 'q',
                'step': 'q', 'lexical': None,
                'context': 'pw={"api_password": "hunter2"}'}
    assert legacy.read_text(encoding='utf-8') == json.dumps(expected, ensure_ascii=False) + '\n'
    event = json.loads(journal.read_text(encoding='utf-8'))
    assert event['kind'] == 'find.miss' and event['project'] == 'app' and event['t'] == fixed
    assert 'hunter2' not in event['payload']['context'] and '•••' in event['payload']['context']


def test_dual_write_failure_does_not_break_legacy(tmp_path, monkeypatch):
    """A throwing unified journal leaves the legacy writer's answer and record untouched."""
    from clacoto.tool_.tool_usage import tool_usage_log
    _live(monkeypatch)
    legacy = tmp_path / 'usage.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(legacy))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'events.jsonl'))

    def _boom(*a, **k):
        raise RuntimeError('journal down')

    monkeypatch.setattr(clacoto_journal, 'clacoto_journal_append', _boom)
    assert tool_usage_log('run', 'app', str(legacy), name='x_.x_y', rc=0) is True
    assert json.loads(legacy.read_text(encoding='utf-8'))['name'] == 'x_.x_y'
    assert not (tmp_path / 'events.jsonl').exists()


def test_reader_cutover_equivalence_scripted_dual_write(tmp_path, monkeypatch):
    """A scripted dual-write sequence: every cut-over reader answers byte-identically from the
    unified-journal merge and from the legacy files alone (the read valve off)."""
    from clacoto.tool_ import tool_missing, tool_usage, tool_usage_session
    from clacoto.tool_.tool_find_journal import tool_find_journal_add, tool_find_journal_flat, tool_find_journal_load
    from clacoto.tool_.tool_missing import tool_missing_load
    from clacoto.tool_.tool_usage import tool_usage_load, tool_usage_log
    from clacoto.tool_.tool_usage_session import tool_usage_session_counts
    _live(monkeypatch)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.setenv('DSH_SESSION_ID', 's1')
    legacy_usage = tmp_path / 'usage.jsonl'
    legacy_recipes = tmp_path / 'recipes.jsonl'
    legacy_missing = tmp_path / 'missing.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(legacy_usage))
    monkeypatch.setenv('TOOL_FIND_JOURNAL_FILE', str(legacy_recipes))
    monkeypatch.setenv('TOOL_MISSING_FILE', str(legacy_missing))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'events.jsonl'))
    monkeypatch.setattr(tool_missing, '_project_of', lambda *a, **k: 'app')
    monkeypatch.setattr(tool_missing, '_context_of', lambda *a, **k: 'the human remark')
    clock = [1765900000.0]
    monkeypatch.setattr(time, 'time', lambda: clock[0])

    # the scripted sequence: runs, finds, a flat show, a chain show with a miss, a recipe,
    # a second session, and a synthetic probe find — all dual-written.
    tool_usage_log('run', 'app', name='a_.a_x', rc=0, sec=1, session='s1', cwd=str(tmp_path))
    clock[0] += 1
    tool_usage_log('find', 'app', query='paint fence', hits=['a_.a_x'], n=1, best=1.0, weak=False)
    clock[0] += 1
    tool_find_journal_flat('paint fence', [{'name': 'a_.a_x', 'weight': 1.0, 'confidence': 5.0}],
                           saved_recipe={'title': 'fence recipe', 'similarity': 0.8})
    clock[0] += 1
    miss_step = {'text': 'send a fax', 'lexical': None, 'lexical_score': None, 'reranker': None,
                 'reranker_score': None, 'reranker_none': True, 'affinity_moved': False, 'weak': True}
    tool_find_journal_add('send a fax', 'chain', [miss_step], saved_recipe=None)
    clock[0] += 1
    tool_usage_log('recipe', 'app', recipe='a_.chain:chain', root='/clacoto')
    clock[0] += 1
    monkeypatch.setenv('DSH_SESSION_ID', 's2')
    tool_usage_log('run', 'app', name='b_.b_y', rc=70, session='s2')
    monkeypatch.setenv('DSH_SESSION_ID', 's1')
    clock[0] += 1
    with tool_usage.tool_usage_synthetic_scope():
        tool_usage_log('find', 'app', query='probe query', hits=[])
    assert len(clacoto_journal_load()) == 9            # the journal really holds the sequence (the chain miss adds find.miss)

    def _bytes(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)

    def _both(read):
        """The reader's answer with the journal merge, then with the legacy files alone."""
        tool_usage_session._TOOL_USAGE_SESSION_COUNTS_CACHE.clear()
        merged = read()
        monkeypatch.setenv('CLACOTO_JOURNAL_READ', '0')
        tool_usage_session._TOOL_USAGE_SESSION_COUNTS_CACHE.clear()
        legacy = read()
        monkeypatch.delenv('CLACOTO_JOURNAL_READ')
        assert _bytes(merged) == _bytes(legacy)
        return merged

    events = _both(lambda: tool_usage_load())
    assert [e['kind'] for e in events] == ['run', 'find', 'recipe', 'run', 'find']
    assert events[-1]['synthetic'] is True             # the probe marking survived the projection
    _both(lambda: tool_usage_load(days=1))
    _both(lambda: tool_usage_load(project='app'))
    _both(lambda: tool_usage_load(project='absent'))
    counts = _both(lambda: tool_usage_session_counts())
    assert counts['s1']['runs'] == 1 and counts['s2']['failed'] == 1
    shows = _both(lambda: tool_find_journal_load())
    assert [r['query'] for r in shows] == ['paint fence', 'send a fax']
    _both(lambda: tool_find_journal_load(session='s1'))
    _both(lambda: tool_find_journal_load(since=shows[0]['t']))
    misses = _both(lambda: tool_missing_load())
    assert [r['step'] for r in misses] == ['paint fence', 'send a fax']
    assert misses[0]['context'] == 'the human remark'  # the legacy copy wins the tie — unscrubbed
    _both(lambda: tool_missing_load(days=1))
    _both(lambda: tool_missing_load(project='app'))


def test_legacy_projection_shapes_and_truncation():
    """The projection restores each legacy shape; a truncated payload or a foreign kind — None."""
    usage = clacoto_journal_legacy({'v': 1, 't': 1765900000.9, 'kind': 'tool.run', 'session': 's1',
                                    'project': 'app', 'cwd': '/append', 'synthetic': True, 'origin': 'probe',
                                    'payload': {'name': 'a_.a_x', 'rc': 0, 'cwd': '/caller'}})
    assert usage == {'t': 1765900000, 'kind': 'run', 'project': 'app', 'session': 's1',
                     'synthetic': True, 'origin': 'probe', 'cwd': '/caller', 'name': 'a_.a_x', 'rc': 0}
    find = clacoto_journal_legacy({'t': 1.5, 'kind': 'tool.find', 'session': '', 'project': 'app',
                                   'cwd': '/w', 'payload': {'query': 'q', 'hits': []}})
    assert find == {'t': 1, 'kind': 'find', 'project': 'app', 'cwd': '/w', 'query': 'q', 'hits': []}
    assert 'session' not in find                       # an empty session stays absent, as the legacy writer
    show = clacoto_journal_legacy({'t': 2.25, 'kind': 'find.show', 'session': 's1', 'cwd': '/w',
                                   'payload': {'kind': 'flat', 'query': 'q', 'steps': [], 'saved_recipe': None}})
    assert show == {'t': 2.25, 'session': 's1', 'cwd': '/w', 'kind': 'flat', 'query': 'q',
                    'steps': [], 'saved_recipe': None}
    miss = clacoto_journal_legacy({'t': 3.5, 'kind': 'find.miss', 'session': 's1', 'project': 'app',
                                   'cwd': '/append', 'payload': {'query': 'q', 'step': 's', 'cwd': '/row',
                                                                  'context': 'c'}})
    assert miss['cwd'] == '/row' and miss['t'] == 3.5 and miss['project'] == 'app'
    assert clacoto_journal_legacy({'t': 1, 'kind': 'tool.run', 'payload': {'truncated': True, 'bytes': 9}}) is None
    assert clacoto_journal_legacy({'t': 1, 'kind': 'hook.timing', 'payload': {}}) is None
    assert clacoto_journal_legacy({'t': 1, 'kind': 'tool.run'}) is None


def test_merge_dedupes_cross_source_and_keeps_within_source_duplicates():
    """The merge drops a journal row with a legacy twin (also one second older), keeps the rest;
    duplicates inside one source are not collapsed."""
    def key(r):
        return (r.get('kind'), int(r.get('t') or 0), str(r.get('name') or ''), str(r.get('session') or ''))

    legacy = [{'t': 100, 'kind': 'run', 'name': 'x', 'session': 's'},
              {'t': 100, 'kind': 'run', 'name': 'x', 'session': 's'},   # a genuine repeat — kept
              {'t': 50, 'kind': 'run', 'name': 'old', 'session': ''}]
    journal = [{'t': 100, 'kind': 'run', 'name': 'x', 'session': 's'},   # the dual-written twin — dropped
               {'t': 101, 'kind': 'run', 'name': 'x', 'session': 's'},   # the second-boundary twin — dropped
               {'t': 102, 'kind': 'run', 'name': 'x', 'session': 's'},   # journal-only — kept
               {'t': 60, 'kind': 'run', 'name': 'gap', 'session': ''}]   # a legacy gap the journal fills
    merged = clacoto_journal_merge(journal, legacy, key, slack=1)
    assert [(r['t'], r['name']) for r in merged] == [(50, 'old'), (60, 'gap'), (100, 'x'), (100, 'x'), (102, 'x')]
    exact = clacoto_journal_merge([{'t': 2.5, 'kind': 'flat', 'query': 'q', 'session': 's'}],
                                  [{'t': 2.5, 'kind': 'flat', 'query': 'q', 'session': 's'}],
                                  lambda r: (r['kind'], r['t'], r['session'], r['query']))
    assert len(exact) == 1                             # float families dedupe on the exact time


def test_append_never_raises_on_text_that_cannot_be_encoded(tmp_path, monkeypatch):
    """A lone surrogate is a ValueError inside the write; the caller only sees False."""
    monkeypatch.delenv('CLACOTO_JOURNAL_STRICT', raising=False)
    assert clacoto_journal_append('tool.run', {'name': 'x\ud800'},
                                  path=str(tmp_path / 'j.jsonl')) is False



# ── implementation details ──
def _live(monkeypatch):
    """Clear the kill switch and the markers a test controls itself; the suite is a probe by default."""
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.delenv('TOOL_USAGE_SYNTHETIC', raising=False)
    monkeypatch.delenv('DSH_SHELL', raising=False)
