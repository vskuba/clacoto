"""Checks for clacoto_journal: the envelope, redaction, rotation, the readers, and the
dual-write bridge that keeps every legacy record byte-identical."""
import json
import os
import time

import pytest

from clacoto.clacoto import clacoto_journal
from clacoto.clacoto.clacoto_journal import (CLACOTO_JOURNAL_LINE_BYTES, CLACOTO_JOURNAL_VERSION,
                                             clacoto_journal_append, clacoto_journal_kinds,
                                             clacoto_journal_load, clacoto_journal_rotate,
                                             clacoto_journal_tail)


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


def test_kinds_returns_a_fresh_copy():
    """The base-owned kinds come back with their text policy; mutating the copy leaves the source."""
    kinds = clacoto_journal_kinds()
    assert set(kinds) == {'tool.run', 'tool.find', 'tool.recipe', 'find.show', 'find.miss',
                          'hook.timing', 'gate.decision', 'gate.stray_file', 'deploy.integrate'}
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
            ('gate.decision', {'gate': 'deploy', 'verdict': 'deny', 'event': 'PreToolUse',
                               'key': 'git', 'valve_used': ''}),
            ('gate.stray_file', {'fact': 'cancel_once', 'key': '/repo/x.txt', 'root': '/repo',
                                 'n': 1, 'files': ['/repo/x.txt']}),
            ('deploy.integrate', {'repo': 'demo', 'step': 'test', 'result': 'fail',
                                  'seconds': 2.5, 'ok': False, 'log': '/logs/demo-integrate.log'})):
        assert clacoto_journal_append(kind, payload, path=str(path))

    events = json.loads('[' + ','.join(
        one for one in path.read_text(encoding='utf-8').splitlines()) + ']')
    assert [one['kind'] for one in events] == ['hook.timing', 'gate.decision',
                                               'gate.stray_file', 'deploy.integrate']

    assert clacoto_journal_append('gate.decision', {'gate': 'x', 'key': '{"token": "sk-live-9"}'},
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
    step = {'text': 'q', 'lexical': 'x_.x_y', 'lexical_score': 1.0, 'reranker': None,
            'reranker_score': None, 'reranker_none': False, 'affinity_moved': False, 'weak': False}
    assert tool_find_journal_add('q', 'flat', [step], saved_recipe=None, path=str(legacy))
    expected = {'t': fixed, 'session': 's1', 'cwd': os.getcwd(), 'kind': 'flat', 'query': 'q',
                'steps': [step], 'saved_recipe': None}
    assert legacy.read_text(encoding='utf-8') == json.dumps(expected, ensure_ascii=False) + '\n'
    event = json.loads(journal.read_text(encoding='utf-8'))
    assert event['kind'] == 'find.show' and event['t'] == fixed and event['session'] == 's1'
    assert event['payload']['query'] == 'q' and event['payload']['steps'] == [step]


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
                'step': 'q', 'lexical': None, 'reranker': None, 'reranker_score': None,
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


# ── implementation details ──

def _live(monkeypatch):
    """Clear the kill switch and the markers a test controls itself; the suite is a probe by default."""
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.delenv('TOOL_USAGE_SYNTHETIC', raising=False)
    monkeypatch.delenv('DSH_SHELL', raising=False)