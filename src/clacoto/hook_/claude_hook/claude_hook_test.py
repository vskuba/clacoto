"""Tests for the Claude Code hook wrapper: input, exit codes, session journal, transcript parsing.

The input is a `StringIO` instead of stdin, transcripts and journals are files in `tmp_path`, `zstd` and
the process tree are swapped: no network, no live harness, no internal state. The contract is checked:
broken input and own breakage of the checkpoint **pass** the call, a remark is code `2`
with text in `stderr`, an unrelated tool is an instant exit without the check.
"""
import io
import json
import sys

import pytest

from clacoto.hook_.claude_hook import claude_hook as hook

UUID = 'e1b5b2cc-09f8-40e2-9295-fd8893da7643'


# ————— input parsing —————

class TestInput:
    def test_valid_json_object_is_returned(self, monkeypatch):
        _stdin(monkeypatch, json.dumps({'tool_name': 'Edit', 'cwd': '/p'}))
        assert hook.claude_hook_input() == {'tool_name': 'Edit', 'cwd': '/p'}

    def test_empty_stdin_is_empty_dict(self, monkeypatch):
        """Not a byte — an empty dict, not `None`: the wrapper decides to pass on it."""
        _stdin(monkeypatch, '')
        assert hook.claude_hook_input() == {}

    def test_broken_json_is_empty_dict(self, monkeypatch):
        _stdin(monkeypatch, '{"tool_name": ')
        assert hook.claude_hook_input() == {}

    def test_undecodable_bytes_are_empty_dict(self, monkeypatch):
        monkeypatch.setattr(sys, 'stdin', _boom(UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'bad')))
        assert hook.claude_hook_input() == {}

    def test_read_error_is_empty_dict(self, monkeypatch):
        monkeypatch.setattr(sys, 'stdin', _boom(OSError('stdin closed')))
        assert hook.claude_hook_input() == {}


# ————— "is this the right tool" —————

class TestToolMatch:
    def test_name_matched_ignoring_case(self):
        """Claude calls `Edit`, another harness — `edit`: one checkpoint for both harnesses."""
        assert hook.claude_hook_is_tool('edit', ('Write', 'Edit'))
        assert hook.claude_hook_is_tool('WRITE', ['write'])
        assert not hook.claude_hook_is_tool('Bash', ('Write', 'Edit'))

    def test_empty_name_never_matches(self):
        """An empty name is not our case: that is what unparsed input looks like."""
        for name in ('', None, 0, {}):
            assert not hook.claude_hook_is_tool(name, ('Edit', '')), name

    def test_wanted_reads_name_from_hook_input(self):
        assert hook.claude_hook_wanted({'tool_name': 'Edit'}, ('Edit',))
        assert not hook.claude_hook_wanted({'tool_input': {}}, ('Edit',))
        assert not hook.claude_hook_wanted(None, ('Edit',))


# ————— exit code contract —————

class TestRun:
    def test_note_blocks_and_goes_to_stderr(self, monkeypatch, capsys):
        _stdin(monkeypatch, json.dumps({'tool_name': 'Edit'}))
        assert hook.claude_hook_run(['Edit'], lambda data: 'check the brackets') == hook.CLAUDE_HOOK_BLOCK
        assert 'check the brackets' in capsys.readouterr().err

    def test_empty_note_passes_quietly(self, monkeypatch, capsys):
        _stdin(monkeypatch, json.dumps({'tool_name': 'Edit'}))
        assert hook.claude_hook_run(['Edit'], lambda data: '') == hook.CLAUDE_HOOK_PASS
        assert capsys.readouterr().err == ''

    def test_other_tool_exits_without_running_the_check(self, monkeypatch):
        called = []
        _stdin(monkeypatch, json.dumps({'tool_name': 'Bash'}))
        code = hook.claude_hook_run(['Edit'], lambda data: called.append(1) or 'text')
        assert (code, called) == (hook.CLAUDE_HOOK_PASS, [])

    def test_single_tool_may_be_given_as_a_string(self, monkeypatch):
        """`claude_hook_run('Bash', ...)` — the same list of one name, not per character."""
        _stdin(monkeypatch, json.dumps({'tool_name': 'Bash'}))
        assert hook.claude_hook_run('Bash', lambda data: 'a') == hook.CLAUDE_HOOK_BLOCK

    def test_broken_check_passes_the_call_and_says_so(self, monkeypatch, capsys):
        """⚠⚠ Own breakage has no right to forbid everything: code 0, but the text is visible."""

        def look(data):
            raise RuntimeError('no journal')

        _stdin(monkeypatch, json.dumps({'tool_name': 'Edit'}))
        assert hook.claude_hook_run(['Edit'], look) == hook.CLAUDE_HOOK_PASS
        err = capsys.readouterr().err
        assert 'hook failed, call allowed' in err and 'no journal' in err

    def test_check_receives_the_whole_parsed_input(self, monkeypatch, capsys):
        """The check sees both `tool_input` and the service fields — the wrapper parses the JSON."""
        _stdin(monkeypatch, json.dumps({'tool_name': 'Edit', 'cwd': '/p',
                                        'tool_input': {'file_path': '/a.py'}}))
        assert hook.claude_hook_run(['Edit'], lambda d: f"{d['cwd']} {d['tool_input']['file_path']}") \
            == hook.CLAUDE_HOOK_BLOCK
        assert '/p /a.py' in capsys.readouterr().err

    def test_parsed_data_skips_stdin(self, monkeypatch, capsys):
        """A hook on several events reads the pipe once itself and hands the parsed input over."""
        monkeypatch.setattr(sys, 'stdin', _boom(OSError('stdin must not be read twice')))
        assert hook.claude_hook_run(['Edit'], lambda d: d['cwd'],
                                    data={'tool_name': 'Edit', 'cwd': '/p'}) == hook.CLAUDE_HOOK_BLOCK
        assert '/p' in capsys.readouterr().err


class TestStopRun:
    def test_stop_blocks_the_turn_end_with_note(self, monkeypatch, capsys):
        _stdin(monkeypatch, json.dumps({'session_id': 's', 'stop_hook_active': False}))
        assert hook.claude_hook_stop_run(lambda data: 'finish it up') == hook.CLAUDE_HOOK_BLOCK
        assert 'finish it up' in capsys.readouterr().err

    def test_stop_without_input_passes_without_checking(self, monkeypatch):
        called = []
        _stdin(monkeypatch, 'not json')
        assert hook.claude_hook_stop_run(lambda data: called.append(1) or 'a') == hook.CLAUDE_HOOK_PASS
        assert called == []

    def test_broken_check_lets_the_turn_end(self, monkeypatch, capsys):
        def look(data):
            raise KeyError('stop_hook_active')

        _stdin(monkeypatch, json.dumps({'session_id': 's'}))
        assert hook.claude_hook_stop_run(look) == hook.CLAUDE_HOOK_PASS
        assert 'hook failed, turn released' in capsys.readouterr().err

    def test_parsed_data_skips_stdin(self, monkeypatch, capsys):
        """The same one-read contract for an event without a tool name."""
        monkeypatch.setattr(sys, 'stdin', _boom(OSError('stdin must not be read twice')))
        assert hook.claude_hook_stop_run(lambda d: d['session_id'],
                                         data={'session_id': 's'}) == hook.CLAUDE_HOOK_BLOCK
        assert 's' in capsys.readouterr().err


# ————— session journal: transcript and harness extensions —————

class TestJournalPath:
    def test_stated_transcript_path_wins(self, tmp_path, monkeypatch):
        """The path arrived in the input — the extension is not even called when it exists."""
        asked = []
        monkeypatch.setattr(hook.claude_plugin_ext, 'claude_plugin_ext_first',
                            lambda prefix, name, *a, **k: asked.append((prefix, name)) or '')
        data = {'transcript_path': str(tmp_path / 'a.jsonl'), 'session_id': UUID}
        assert hook.claude_hook_journal_path(data) == str(tmp_path / 'a.jsonl')
        assert asked == []

    def test_without_transcript_extension_asked(self, monkeypatch):
        """The bridge gives no `transcript_path` — the extension point (`journal`) fetches the file."""
        seen = []

        def fake(prefix, name, *args, **kw):
            seen.append((prefix, name, args, kw))

            return '/x/session.v1.jsonl.zstd'

        monkeypatch.setattr(hook.claude_plugin_ext, 'claude_plugin_ext_first', fake)
        assert hook.claude_hook_journal_path({'session_id': UUID}) == '/x/session.v1.jsonl.zstd'
        assert seen == [(hook.claude_plugin_ext.CLAUDE_PLUGIN_EXT_HOOK, 'journal', (UUID,), {'default': ''})]

    def test_without_extensions_says_no_history(self, monkeypatch):
        """Neither transcript nor extension — "today without history", silently and without throwing."""
        monkeypatch.setattr(hook.claude_plugin_ext, 'claude_plugin_ext_modules', lambda prefix='': [])

        for session_id in ('', None, UUID, 'session-no-such'):
            assert hook.claude_hook_journal_path({'session_id': session_id}) == '', session_id


# ————— reading the transcript tail —————

class TestTranscriptRows:
    def test_last_records_in_order(self, tmp_path):
        path = _rows_file(tmp_path, [json.dumps({'i': n}) for n in range(5)])
        assert hook.claude_hook_transcript_rows(path, 3) == [{'i': 2}, {'i': 3}, {'i': 4}]

    def test_limit_above_file_size_returns_everything(self, tmp_path):
        path = _rows_file(tmp_path, [json.dumps({'i': n}) for n in range(2)])
        assert hook.claude_hook_transcript_rows(path, 50) == [{'i': 0}, {'i': 1}]

    def test_zero_and_negative_limit_read_nothing(self, tmp_path):
        """A negative slice would return the whole tail: megabytes instead of nothing."""
        path = _rows_file(tmp_path, [json.dumps({'i': n}) for n in range(3)])
        for limit in (0, -3):
            assert hook.claude_hook_transcript_rows(path, limit) == [], limit

    def test_broken_line_skipped_others_kept(self, tmp_path):
        path = _rows_file(tmp_path, ['{"i": 1}', '}{ broken', '{"i": 2}'])
        assert hook.claude_hook_transcript_rows(path, 10) == [{'i': 1}, {'i': 2}]

    def test_short_file_keeps_its_first_line(self, tmp_path, monkeypatch):
        monkeypatch.setattr(hook, 'CLAUDE_HOOK_TAIL_BYTES', 1024)
        path = _rows_file(tmp_path, [json.dumps({'i': n}) for n in range(3)])
        assert hook.claude_hook_transcript_rows(path, 10)[0] == {'i': 0}

    def test_cut_inside_a_line_drops_the_partial_one(self, tmp_path, monkeypatch):
        """Landed mid-line — its tail does not parse and is dropped silently."""
        monkeypatch.setattr(hook, 'CLAUDE_HOOK_TAIL_BYTES', 20)
        path = _rows_file(tmp_path, [json.dumps({'i': n}) for n in range(5)])
        assert hook.claude_hook_transcript_rows(path, 10) == [{'i': 3}, {'i': 4}]

    def test_missing_file_is_empty(self, tmp_path):
        assert hook.claude_hook_transcript_rows(str(tmp_path / 'missing.jsonl'), 10) == []

    def test_zstd_journal_unpacked_by_external_tool(self, monkeypatch):
        """The compressed bridge journal — unpacked into a pipe, the path goes as an argument, not a shell string."""
        calls = []

        class Got:
            stdout = b'{"i": 1}\n{"i": 2}\n'

        def run(cmd, **kw):
            calls.append((cmd, kw))
            return Got()

        monkeypatch.setattr(hook.subprocess, 'run', run)
        assert hook.claude_hook_transcript_rows('/j/session.v2.jsonl.zstd', 10) == [{'i': 1}, {'i': 2}]
        cmd, kw = calls[0]
        assert 'zstd -dc' in cmd[2] and cmd[0] == 'sh' and cmd[-2] == '/j/session.v2.jsonl.zstd'
        assert kw['check'] is False and kw['timeout'] == hook.CLAUDE_HOOK_ZSTD_TIMEOUT

    def test_zstd_without_the_binary_stays_silent(self, monkeypatch):
        def run(cmd, **kw):
            raise FileNotFoundError('zstd')

        monkeypatch.setattr(hook.subprocess, 'run', run)
        assert hook.claude_hook_transcript_rows('/j/session.v1.jsonl.zstd', 10) == []

    def test_zstd_partial_first_line_dropped_like_plain(self, tmp_path, monkeypatch):
        """The "we landed mid-line" mark is computed for the unpacked tail too."""
        monkeypatch.setattr(hook, 'CLAUDE_HOOK_TAIL_BYTES', 1)

        class Got:
            stdout = b'{"i": 1}\n{"i": 2}\n'

        monkeypatch.setattr(hook.subprocess, 'run', lambda cmd, **kw: Got())
        assert hook.claude_hook_transcript_rows(str(tmp_path / 's.jsonl.zstd'), 10) == [{'i': 2}]

    def test_zstd_tail_cut_uses_requested_tail_size(self, monkeypatch):
        """A requested tail smaller than the global default still drops the unpacked first line."""
        monkeypatch.setattr(hook, 'CLAUDE_HOOK_TAIL_BYTES', 1024)

        class Got:
            stdout = b'{"i": 1}\n{"i": 2}\n'

        monkeypatch.setattr(hook.subprocess, 'run', lambda cmd, **kw: Got())
        assert hook.claude_hook_transcript_rows('/j/session.v3.jsonl.zstd', 10, tail=1) == [{'i': 2}]


# ————— parsing records into tool calls —————

class TestToolCalls:
    def test_claude_row_yields_tool_use_parts(self):
        rows = [{'type': 'assistant', 'timestamp': '2026-09-25T11:49:26.264Z',
                 'message': {'content': [{'type': 'text', 'text': 'thinking'},
                                         {'type': 'tool_use', 'name': 'Edit',
                                          'input': {'file_path': '/a.py'}}]}}]
        assert hook.claude_hook_tool_calls(rows) == [
            {'name': 'Edit', 'input': {'file_path': '/a.py'}, 'at': '2026-09-25T11:49:26.264Z'}]

    def test_bridge_row_is_one_line_with_arguments_as_json_string(self):
        rows = [{'type': 'tool/call', 'time': '2026-09-25T12:00:00Z',
                 'data': {'name': 'edit', 'arguments': '{"file_path":"/a.py"}'}}]
        assert hook.claude_hook_tool_calls(rows) == [
            {'name': 'edit', 'input': {'file_path': '/a.py'}, 'at': '2026-09-25T12:00:00Z'}]

    def test_both_forms_keep_transcript_order(self):
        rows = [{'type': 'tool/call', 'data': {'name': 'read', 'arguments': '{}'}},
                {'message': {'content': [{'type': 'tool_use', 'name': 'Edit', 'input': {}}]}}]
        assert [one['name'] for one in hook.claude_hook_tool_calls(rows)] == ['read', 'Edit']

    def test_service_rows_and_odd_shapes_skipped(self):
        """Service rows (`file-history-*`, `system`) and a non-dict record — silently skipped."""
        rows = [None, 'a row', {}, {'type': 'file-history-snapshot'},
                {'message': None}, {'message': {'content': 'not a list'}},
                {'message': {'content': [{'type': 'text', 'text': 'no call'}]}}]
        assert hook.claude_hook_tool_calls(rows) == []
        assert hook.claude_hook_tool_calls(None) == []

    def test_bridge_arguments_dict_or_garbage(self):
        rows = [{'type': 'tool/call', 'data': {'name': 'a', 'arguments': {'x': 1}}},
                {'type': 'tool/call', 'data': {'name': 'b', 'arguments': 'not json'}},
                {'type': 'tool/call', 'data': {'name': 'c'}}]
        assert [one['input'] for one in hook.claude_hook_tool_calls(rows)] == [{'x': 1}, {}, {}]

    def test_row_without_time_has_empty_stamp(self):
        rows = [{'type': 'tool/call', 'data': {'name': 'a', 'arguments': {}}}]
        assert hook.claude_hook_tool_calls(rows)[0]['at'] == ''


# ————— the claude process that started the hook —————

class TestClaudePid:
    @pytest.fixture
    def proc(self, monkeypatch):
        """Process tree and comm files stand in: `/proc` of the live host is not read."""
        stage = {'chain': [], 'comm': {}, 'unreadable': set()}

        def ancestors(pid, depth=16, root='/proc'):
            return list(stage['chain'])

        def fake_open(path, *args, **kw):
            pid = int(path.split('/')[2])
            if pid in stage['unreadable']:
                raise OSError('no access')
            return io.StringIO(stage['comm'][pid])

        monkeypatch.setattr('clacoto_tools.proc_.proc_ps.proc_ps_ancestors', ancestors)
        monkeypatch.setattr(hook, 'open', fake_open, raising=False)
        return stage

    def test_nearest_claude_ancestor_wins(self, proc):
        proc['chain'] = [5, 7, 9]
        proc['comm'] = {5: 'bash\n', 7: 'claude\n', 9: 'systemd\n'}
        assert hook.claude_hook_claude_pid() == 7

    def test_claude_code_variant_name_counts(self, proc):
        proc['chain'] = [7]
        proc['comm'] = {7: 'claude-code\n'}
        assert hook.claude_hook_claude_pid() == 7

    def test_no_claude_ancestor_is_zero(self, proc):
        proc['chain'] = [5, 7]
        proc['comm'] = {5: 'python3.14\n', 7: 'node\n'}
        assert hook.claude_hook_claude_pid() == 0

    def test_dead_ancestor_skipped_not_fatal(self, proc):
        """An ancestor may have died between the tree snapshot and reading comm — the chain goes on."""
        proc['chain'] = [5, 7]
        proc['comm'] = {7: 'claude\n'}
        proc['unreadable'] = {5}
        assert hook.claude_hook_claude_pid() == 7

    def test_empty_chain_is_zero(self, proc):
        proc['chain'] = []
        assert hook.claude_hook_claude_pid() == 0


# ————— the shape of a hook: what the `__main__` shim leans on —————

class TestCli:
    """`claude_hook_cli` — the pipe in, the answer out, the code; a hook function has none of it.

    Search: hook shim answer to the pipe, hook exit code of a show and a hook, hook valve mutes
    """

    SHOW = {'event': 'PostToolUse', 'kind': 'show', 'budget_ms': 50}
    CARD = {'event': 'PreToolUse', 'kind': 'gate', 'valve': 'CLAUDE_GATE_TEST_PASS', 'budget_ms': 50}

    def test_silent_answer_is_nothing_on_the_pipe_and_zero(self, monkeypatch, capsys):
        """The ordinary path of a show hook: an empty answer — no byte, no remark, code 0."""
        _stdin(monkeypatch, json.dumps({'tool_name': 'Bash'}))
        assert hook.claude_hook_cli(lambda event: {}, self.SHOW) == hook.CLAUDE_HOOK_PASS
        said = capsys.readouterr()
        assert said.out == '' and said.err == ''

    def test_an_answer_reaches_stdout_as_json(self, monkeypatch, capsys):
        """What a hook has to say travels as the answer object on `stdout`, not as text on stderr."""
        _stdin(monkeypatch, json.dumps({'tool_name': 'Bash'}))
        code = hook.claude_hook_cli(lambda event: {'systemMessage': 'a recipe fits'}, self.SHOW)
        assert code == hook.CLAUDE_HOOK_PASS
        assert json.loads(capsys.readouterr().out) == {'systemMessage': 'a recipe fits'}

    def test_a_block_in_the_answer_is_stderr_and_code_two(self, monkeypatch, capsys):
        """A denied call — the reason on stderr and code 2; code 1 is not used by a hook at all."""
        _stdin(monkeypatch, json.dumps({'tool_name': 'Bash'}))
        answer = {'permissionDecision': 'deny', 'permissionDecisionReason': 'no such path'}
        assert hook.claude_hook_cli(lambda event: answer, self.CARD) == hook.CLAUDE_HOOK_BLOCK
        said = capsys.readouterr()
        assert 'no such path' in said.err
        assert json.loads(said.out) == answer

    def test_the_valve_mutes_its_own_hook_only(self, monkeypatch, capsys):
        """With its env set a hook is not even called; a show ignores the valve — it stops nothing."""
        called = []
        monkeypatch.setenv('CLAUDE_GATE_TEST_PASS', '1')
        _stdin(monkeypatch, json.dumps({'tool_name': 'Bash'}))
        assert hook.claude_hook_cli(
            lambda event: called.append(1) or {'decision': 'block', 'reason': 'x'}, self.CARD) \
            == hook.CLAUDE_HOOK_PASS
        assert called == []

    def test_the_new_spelling_mutes_an_old_declared_hook(self, monkeypatch, capsys):
        """A card declaring `CLAUDE_GATE_TEST_PASS` is muted by `CLAUDE_HOOK_TEST_PASS` in the env."""
        called = []
        monkeypatch.setenv('CLAUDE_HOOK_TEST_PASS', '1')
        _stdin(monkeypatch, json.dumps({'tool_name': 'Bash'}))
        assert hook.claude_hook_cli(
            lambda event: called.append(1) or {'decision': 'block', 'reason': 'x'}, self.CARD) \
            == hook.CLAUDE_HOOK_PASS
        assert called == []

    def test_a_broken_hook_passes_the_call_and_says_so(self, monkeypatch, capsys):
        """Own breakage is never a cancelled call: a line in stderr and code 0 (`docs/rule/pattern_hook.md`)."""
        def broken(event):
            raise RuntimeError('no journal to write')

        _stdin(monkeypatch, json.dumps({'tool_name': 'Bash'}))
        assert hook.claude_hook_cli(broken, self.SHOW) == hook.CLAUDE_HOOK_PASS
        assert 'hook failed, call allowed' in capsys.readouterr().err

    def test_a_pipe_that_is_not_an_object_is_an_empty_event(self, monkeypatch):
        """A scalar on the pipe, a list, no byte — the hook is handed an empty dict, never a crash."""
        seen = []

        for text in ('', 'null', '"a string"', '[1, 2]', 'not json at all'):
            _stdin(monkeypatch, text)
            assert hook.claude_hook_cli(lambda event: seen.append(event) or {}, self.SHOW) \
                == hook.CLAUDE_HOOK_PASS

        assert seen == [{}, {}, {}, {}, {}]

    def test_said_reads_the_keys_the_event_names_its_decision_with(self):
        """`PreToolUse` answers with `permissionDecision`, the rest — with `decision`; `continue` is not a stop."""
        assert hook.claude_hook_said({'permissionDecision': 'deny', 'permissionDecisionReason': 'a'}) == 'a'
        assert hook.claude_hook_said({'decision': 'BLOCK', 'reason': 'b'}) == 'b'
        assert hook.claude_hook_said({'permissionDecision': 'allow', 'permissionDecisionReason': 'c'}) == ''
        assert hook.claude_hook_said({'decision': 'block'}) != ''   # a stop without a reason still says why
        assert hook.claude_hook_said({'continue': False, 'systemMessage': 'note'}) == ''
        assert hook.claude_hook_said({}) == ''


def _stdin(monkeypatch, text):
    """The hook's stdin with ready text (or text that cannot be read)."""
    monkeypatch.setattr(sys, 'stdin', io.StringIO(text))


def _boom(kind):
    """Stdin that falls when read — what a broken pipe looks like."""

    class _Broken:
        def read(self):
            raise kind

    return _Broken()


def _rows_file(tmp_path, rows, name='session.jsonl'):
    """A `.jsonl` in a temporary directory: lines as they are, broken ones included."""
    path = tmp_path / name
    path.write_text(''.join(f'{row}\n' for row in rows), encoding='utf-8')
    return str(path)