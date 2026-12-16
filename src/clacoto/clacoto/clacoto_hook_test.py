


"""Checks for the core hook dispatcher: order and kinds, the first deny, one merged JSON.

The checks themselves are replaced by stubs registered under fake module names — here the
wiring of the dispatcher is verified (whom it calls, in what order, what it prints), not the
subject of every check; those have their own tests. The end of the file runs the migrated
events live, through `hooks/hook.sh`, on a fake project and a temporary HOME.

Search: core dispatcher tests, checks order kinds deny merge
"""


import io


import json


import os


import subprocess


import sys


import types


from pathlib import Path


import pytest


from clacoto.clacoto import clacoto_hook as ch


ROOT = Path(__file__).resolve().parents[3]     # the checkout root: hooks/hook.sh lives there


def test_parse_target_splits_event_and_matcher():
    """`Event[:matcher]` becomes the table's key; anything that is not a target — None."""
    assert ch.clacoto_hook_parse_target('Stop') == ('Stop', '')
    assert ch.clacoto_hook_parse_target('PostToolUse:Write|Edit|MultiEdit') \
        == ('PostToolUse', 'Write|Edit|MultiEdit')
    for foreign in ('', 'pre-bash', 'hooks/claude_hook/x.py', 'A:b:c', 'Bash!'):   # 'session' fits the shape, the table rejects it — see `is_target`
        assert ch.clacoto_hook_parse_target(foreign) is None, foreign


def test_is_target_answers_only_for_registered_rows():
    """A row of the events table is a wiring argument; an unregistered event — not."""
    assert ch.clacoto_hook_is_target('Stop')
    assert ch.clacoto_hook_is_target('PostToolUse:Write|Edit|MultiEdit')
    assert not ch.clacoto_hook_is_target('SessionEnd')          # the shape fits, the row is absent
    assert not ch.clacoto_hook_is_target('pre-bash')


def test_target_checks_and_names():
    """The checks of a target come in the table's order; the names are the wiring strings."""
    assert ch.clacoto_hook_target_checks('Stop') == ('stray_file',)
    assert ch.clacoto_hook_target_checks('SessionEnd') == ()
    assert set(ch.clacoto_hook_target_names()) == \
        {f'{event}:{matcher}' if matcher else event for event, matcher in ch.CLACOTO_HOOK_EVENTS}


def test_merge_joins_context_and_message_first_deny_wins():
    """Contexts and messages join with \\n; the second deny is dropped with its reason."""
    merged = ch.clacoto_hook_answer_merge('UserPromptSubmit', [
        {'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'additionalContext': 'one'}},
        {'additionalContext': 'two', 'systemMessage': 'say this'},
        {'decision': 'block', 'reason': 'the first stop'},
        {'decision': 'block', 'reason': 'the second stop'},
        {'systemMessage': 'and this'}])

    assert merged['hookSpecificOutput']['additionalContext'] == 'one\ntwo'
    assert merged['systemMessage'] == 'say this\nand this'
    assert merged['decision'] == 'block' and merged['reason'] == 'the first stop'


def test_merge_keeps_one_form_pretooluse_denies_inside():
    """One output form per call (#31658): `PreToolUse` carries its deny inside hookSpecificOutput.

    Search: one output form hookSpecificOutput, pretooluse deny shape
    """
    merged = ch.clacoto_hook_answer_merge('PreToolUse', [
        {'permissionDecision': 'deny', 'permissionDecisionReason': 'search first'}])

    assert merged == {'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
        'permissionDecisionReason': 'search first'}}


def test_merge_other_events_carry_the_top_level_decision():
    """The events whose docs keep the top-level form keep it — no flat context ever leaves."""
    merged = ch.clacoto_hook_answer_merge('PostToolUse', [
        {'decision': 'block', 'reason': 'look at the batch'}])

    assert merged == {'decision': 'block', 'reason': 'look at the batch'}
    assert 'hookSpecificOutput' not in merged
    assert ch.clacoto_hook_answer_merge('Stop', [{}]) == {}


@pytest.fixture
def fake(monkeypatch):
    """A sandbox for the tables: fake checks registered under fake module names.

    `fake.add(name, kind=..., calls=..., answer=..., raises=..., budget=..., tools=...,
    valve=...)` and `fake.event(event, matcher, *names)` — the tables say everything.
    """
    return _Fake(monkeypatch)


def test_records_and_gates_in_table_order_shows_last(fake):
    """Shows answer after everything else — they speak about what the checks decided.

    Search: dispatcher order records gates first shows last
    """
    fake.add('late_record', kind='record').add('quiet_gate').add('speaker', kind='show') \
        .event('UserPromptSubmit', '', 'speaker', 'quiet_gate', 'late_record')

    outcome = ch.clacoto_hook_run('UserPromptSubmit', '', {'hook_event_name': 'UserPromptSubmit'})

    assert fake.calls == ['quiet_gate', 'late_record', 'speaker']
    assert outcome['skipped'] == {} and outcome['answer'] == {}


def test_gate_answer_speaks_and_record_silent(fake):
    """A gate's block reason reaches the merged answer; a silent record adds nothing."""
    fake.add('journal', kind='record').add('stopper',
                                           answers={'decision': 'block', 'reason': 'stop here'}) \
        .event('Stop', '', 'journal', 'stopper')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    assert outcome['answer'] == {'decision': 'block', 'reason': 'stop here'}
    assert fake.calls == ['journal', 'stopper']


def test_first_deny_stops_gates_and_shows_records_still_run(fake):
    """The first deny wins: later gates and shows are skipped, the bookkeeping still goes.

    Search: first deny wins gates skipped records still run
    """
    fake.add('before_record', kind='record') \
        .add('denier', answers={'decision': 'block', 'reason': 'the first'}) \
        .add('after_record', kind='record') \
        .add('later_gate', answers={'decision': 'block', 'reason': 'too late'}) \
        .add('explainer', kind='show', answers={'systemMessage': 'why it stopped'}) \
        .event('UserPromptSubmit', '', 'before_record', 'denier', 'after_record',
               'later_gate', 'explainer')

    outcome = ch.clacoto_hook_run('UserPromptSubmit', '', {'hook_event_name': 'UserPromptSubmit'})

    assert fake.calls == ['before_record', 'denier', 'after_record']       # no gate, no show after the deny
    assert outcome['answer'] == {'decision': 'block', 'reason': 'the first'}
    assert outcome['skipped']['later_gate'] == 'the event is already stopped'
    assert outcome['skipped']['explainer'] == 'the event is already stopped'


def test_record_never_skipped_even_when_the_budget_is_spent(fake):
    """An overspent event may lose its show — a record is not skipped: journals stay complete.

    Search: record never skipped budget spent show skipped
    """
    import time

    def slow(data):
        fake.calls.append('slow')
        time.sleep(0.02)
        return {}

    slow_module = types.ModuleType('fake_check_slow')
    setattr(slow_module, 'check_slow', slow)
    fake._monkeypatch.setitem(sys.modules, 'fake_check_slow', slow_module)
    fake._monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, 'slow',
                              {'file': 'hooks/claude_hook/fake/slow.py', 'module': 'fake_check_slow',
                               'func': 'check_slow', 'tools': ('Write',), 'kind': 'gate', 'budget_ms': 0})
    fake.add('journal', kind='record', budget_ms=0, tools=('Write',)) \
        .add('speaker', kind='show', answers={'systemMessage': 'late wisdom'}, budget_ms=0,
             tools=('Write',)) \
        .event('PostToolUse', 'Write', 'slow', 'journal', 'speaker')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Write',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Write',
                                   'tool_input': {'file_path': 'a.py'}})

    assert fake.calls == ['slow', 'journal']
    assert outcome['skipped']['speaker'] == 'the event budget is spent'


def test_tool_events_filter_by_the_check_tools(fake):
    """PostToolUse carries a tool — a check of other tools is not imported at all."""
    fake.add('write_only', tools=('Write',), answers={'systemMessage': 'written'}) \
        .event('PostToolUse', 'Write|Edit', 'write_only')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Write|Edit',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Read',
                                   'tool_input': {}})

    assert fake.calls == [] and outcome['answer'] == {}
    assert outcome['skipped']['write_only'] == 'not its tool'


def test_event_mismatch_passes_in_silence(fake):
    """The row of the table is a statement of wiring; wrong stdin means the wiring is not about it."""
    fake.add('any_check', answers={'decision': 'block', 'reason': 'should not speak'}) \
        .event('Stop', '', 'any_check')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'PostToolUse'})

    assert fake.calls == [] and outcome['answer'] == {}


def test_check_crash_is_one_line_and_the_event_goes_on(fake, capsys):
    """A broken check stumbles alone: one line in stderr, the checks after it answer.

    Search: check crash isolation stderr one line dispatcher
    """
    fake.add('broken', raises=RuntimeError('check fell over')) \
        .add('sound', answers={'systemMessage': 'the sound one'}) \
        .event('Stop', '', 'broken', 'sound')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})
    err = capsys.readouterr().err

    assert err.count('check fell over') == 1 and err.count('\n') >= 1
    assert outcome['answer'] == {'systemMessage': 'the sound one'}
    assert outcome['skipped']['broken'].startswith('RuntimeError')


def test_valve_releases_the_check_before_import(monkeypatch, fake, capsys):
    """An open valve means the module is not imported: a released check costs nothing.

    Search: valve before import released check costs nothing
    """
    entry = {'file': 'hooks/claude_hook/fake/valved.py', 'module': 'no_such_module_zz9',
             'func': 'check_valved', 'tools': (), 'kind': 'gate', 'budget_ms': 100,
             'valve': 'CLAUDE_GATE_VALVED_FAKE_PASS'}
    monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, 'valved', entry)
    fake.event('Stop', '', 'valved')
    monkeypatch.setenv(entry['valve'], '1')

    outcome = ch.clacoto_hook_run('Stop', '', {'hook_event_name': 'Stop'})

    assert outcome['skipped']['valved'] == 'valve CLAUDE_GATE_VALVED_FAKE_PASS is open'
    assert capsys.readouterr().err == ''            # the crash line would mean it imported anyway


def test_command_valve_form_releases_too(monkeypatch, fake):
    """The `NAME=1 command` prefix releases the check — the same valve, the command form."""
    entry = {'file': 'hooks/claude_hook/fake/valved.py', 'module': 'no_such_module_zz9',
             'func': 'check_valved', 'tools': ('Bash',), 'kind': 'gate', 'budget_ms': 100,
             'valve': 'CLAUDE_GATE_VALVED_FAKE_PASS'}
    monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, 'valved', entry)
    fake.event('PostToolUse', 'Bash', 'valved')

    outcome = ch.clacoto_hook_run('PostToolUse', 'Bash',
                                  {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash',
                                   'tool_input': {'command': 'CLAUDE_GATE_VALVED_FAKE_PASS=1 make test'}})

    assert 'is open' in outcome['skipped']['valved']


def test_main_prints_one_json_and_exits_zero(fake, monkeypatch, capsys):
    """The whole contract on stdout: one JSON object, code 0 — the decision rides inside.

    Search: dispatcher main one json stdout exit code
    """
    fake.add('journal', kind='record').add('stopper',
                                          answers={'decision': 'block', 'reason': 'prompt eaten'}) \
        .event('UserPromptSubmit', '', 'journal', 'stopper')
    _feed(monkeypatch, {'hook_event_name': 'UserPromptSubmit', 'prompt': '/tool-stats'})

    assert ch.clacoto_hook_main(['UserPromptSubmit']) == 0

    out = capsys.readouterr().out

    assert out.count('\n') == 1
    assert json.loads(out) == {'decision': 'block', 'reason': 'prompt eaten'}


def test_main_silent_events_print_nothing(fake, monkeypatch, capsys):
    """Nothing to say — not even an empty object: hooks pay for stdout too."""
    fake.add('journal', kind='record').event('Stop', '', 'journal')
    _feed(monkeypatch, {'hook_event_name': 'Stop'})

    assert ch.clacoto_hook_main(['Stop']) == 0
    assert capsys.readouterr().out == ''
    assert fake.calls == ['journal']


def test_main_unknown_target_and_broken_pipe_are_quiet_zero(monkeypatch, capsys):
    """Not our target, an unparsable pipe, a dispatcher that crashed — all silent zeros."""
    for argv, raw in ((['pre-bash'], b''), (['Stop'], b'{broken'), (['Stop'], b'["not a dict"]')):
        monkeypatch.setattr(sys, 'stdin', _Pipe(raw))

        assert ch.clacoto_hook_main(argv) == 0
        assert capsys.readouterr().out == ''


def test_main_timing_env_prints_the_line(fake, monkeypatch, capsys):
    """`CLACOTO_HOOK_TIMING=1` — one stderr line with the per-check and total milliseconds.

    Search: dispatcher timing line stderr CLACOTO_HOOK_TIMING
    """
    fake.add('journal', kind='record').event('Stop', '', 'journal')
    _feed(monkeypatch, {'hook_event_name': 'Stop'})
    monkeypatch.setenv(ch.CLACOTO_HOOK_TIMING_ENV, '1')

    assert ch.clacoto_hook_main(['Stop']) == 0

    err = capsys.readouterr().err

    assert 'clacoto_hook Stop:' in err and 'journal=' in err and 'total=' in err


def test_checks_table_is_self_consistent():
    """Files exist, functions are the stems, modules follow the paths, kinds and valves are shaped.

    Search: checks table consistency files stems modules kinds
    """
    for name, entry in ch.CLACOTO_HOOK_CHECKS.items():
        assert name in entry['func'], (name, entry['func'])
        assert entry['module'].endswith(entry['func']), name
        assert (ROOT / entry['file']).is_file(), entry['file']
        assert entry['kind'] in ('gate', 'record', 'show'), name
        assert entry['budget_ms'] > 0, name
        card = _card_of(entry['file'])
        assert entry['budget_ms'] == card['budget_ms'], (name, 'budget mirrors the HOOK card')
        assert entry.get('valve', '') == card.get('valve', ''), (name, 'valve mirrors the card')


def test_events_rows_match_the_hooks_json():
    """The events table is the one registration: hooks.json says exactly these targets.

    Search: events table matches hooks.json migrated targets
    """
    wired = json.loads((ROOT / 'hooks' / 'hooks.json').read_text(encoding='utf-8'))

    targets = {one.split('/')[-1] if '/' in one else one
               for groups in wired['hooks'].values() for group in groups
               for hook in group['hooks'] for one in hook.get('args', [])}

    assert set(ch.clacoto_hook_target_names()) <= targets
    for (event, matcher), names in ch.CLACOTO_HOOK_EVENTS.items():
        assert names, (event, matcher)
        for name in names:
            entry = ch.CLACOTO_HOOK_CHECKS[name]
            if event in ch.CLACOTO_HOOK_TOOL_EVENTS and entry['tools']:
                tokens = set(matcher.split('|'))
                assert set(entry['tools']) <= tokens, (name, matcher)


# --- live: the migrated events through `hooks/hook.sh`, a fake project, a temp HOME ---


def test_live_user_prompt_submit_answers_with_one_json(tmp_path):
    """`/tool-stats` on the prompt: one process, one JSON, the prompt is eaten as a block.

    Search: hook.sh user prompt submit live dispatcher one json tool stats
    """
    payload = {'hook_event_name': 'UserPromptSubmit', 'prompt': '/tool-stats',
               'session_id': 't', 'transcript_path': str(tmp_path / 't.jsonl')}
    got, _ = _live(tmp_path, 'UserPromptSubmit', payload)
    out = got.stdout.decode()

    assert out.count('\n') <= 1, 'one process — at most one JSON'
    answer = json.loads(out or '{}')
    assert answer.get('decision') == 'block', 'the command never reaches the session'
    assert 'hookSpecificOutput' in answer or 'reason' in answer


def test_live_plain_prompt_and_stop_pass_in_silence(tmp_path):
    """A plain prompt and a Stop: the records ran, nothing to say — silence and code 0."""
    got, _ = _live(tmp_path, 'UserPromptSubmit',
                   {'hook_event_name': 'UserPromptSubmit', 'prompt': 'hello',
                    'session_id': 't', 'transcript_path': str(tmp_path / 't.jsonl')})
    assert got.stdout.decode().strip() == ''

    got, _ = _live(tmp_path, 'Stop', {'hook_event_name': 'Stop', 'stop_hook_active': False,
                                      'session_id': 't', 'transcript_path': str(tmp_path / 't.jsonl')})
    assert got.stdout.decode().strip() == ''


def test_live_post_tool_use_write_answers_for_its_matcher(tmp_path):
    """The `Write|Edit|MultiEdit` target answers for every tool its matcher names.

    Search: hook.sh post tool use multiedit live dispatcher
    """
    for tool in ('Write', 'Edit', 'MultiEdit'):
        got, _ = _live(tmp_path, 'PostToolUse:Write|Edit|MultiEdit',
                       {'hook_event_name': 'PostToolUse', 'tool_name': tool,
                        'tool_input': {'file_path': str(tmp_path / 'one.py'),
                                       'content': 'print(1)\n', 'edits': []},
                        'session_id': 't', 'transcript_path': str(tmp_path / 't.jsonl')})
        assert got.returncode == 0
        json.loads(got.stdout.decode() or '{}')       # stdout, if any, is one JSON object


def test_live_timing_env_prints_the_line(tmp_path):
    """The timing switch works through the whole route — hook.sh passes the environment."""
    got, _ = _live(tmp_path, 'Stop', {'hook_event_name': 'Stop', 'session_id': 't'},
                   env={'CLACOTO_HOOK_TIMING': '1'})
    assert 'clacoto_hook Stop:' in got.stderr.decode()


def test_live_valve_releases_the_whole_event(tmp_path):
    """Both valves open — the migrated prompt event is silent, the processes import nothing."""
    got, _ = _live(tmp_path, 'UserPromptSubmit',
                   {'hook_event_name': 'UserPromptSubmit', 'prompt': 'hello', 'session_id': 't'},
                   env={'CLAUDE_GATE_STRAY_FILE_PASS': '1'})
    assert got.stdout.decode().strip() == '' and got.returncode == 0


class _Fake:
    def __init__(self, monkeypatch):
        self.calls = []
        self._monkeypatch = monkeypatch

    def add(self, name, kind='gate', answers=None, raises=None, budget_ms=100, tools=(), valve=''):
        entry = {'file': f'hooks/claude_hook/fake/{name}.py', 'module': f'fake_check_{name}',
                 'func': f'check_{name}', 'tools': tuple(tools), 'kind': kind,
                 'budget_ms': budget_ms}
        if valve:
            entry['valve'] = valve
        module = types.ModuleType(entry['module'])

        def run(data, name=name, answers=answers, raises=raises):
            self.calls.append(name)
            if raises is not None:
                raise raises
            return dict(answers or {})

        setattr(module, entry['func'], run)
        self._monkeypatch.setitem(sys.modules, entry['module'], module)
        self._monkeypatch.setitem(ch.CLACOTO_HOOK_CHECKS, name, entry)
        return self

    def event(self, event, matcher='', *names):
        self._monkeypatch.setitem(ch.CLACOTO_HOOK_EVENTS, (event, matcher), tuple(names))
        return self


def _feed(monkeypatch, data: dict):
    monkeypatch.setattr(sys, 'stdin', _Pipe(json.dumps(data).encode('utf-8')))


class _Pipe:
    """A stdin that only answers `buffer.read()` — the shape `clacoto_hook_main` uses."""

    def __init__(self, raw: bytes):
        self.buffer = io.BytesIO(raw)


def _card_of(rel: str) -> dict:
    """The `HOOK` card of a check file, read by ast — importing the whole floor here is too dear."""
    import ast

    tree = ast.parse((ROOT / rel).read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                getattr(one, 'id', '') == 'HOOK' for one in node.targets):
            return ast.literal_eval(node.value)

    raise AssertionError(f'{rel} has no HOOK card')


def _live(tmp_path, target, payload, env=None):
    """One real call: `bash hooks/hook.sh <target>` from a fake project, a private HOME."""
    home = tmp_path / 'home'
    project = tmp_path / 'project'
    (home / '.claude').mkdir(parents=True, exist_ok=True)
    (project / '.clacoto').mkdir(parents=True, exist_ok=True)
    (project / '.git').mkdir(exist_ok=True)                # a git root of its own, not this checkout's
    full = {'HOME': str(home), 'PATH': '/usr/bin:/bin',
            'CLAUDE_PLUGIN_OPTION_PYTHON': sys.executable, 'TMPDIR': str(tmp_path)}
    full.update(env or {})
    base = dict(os.environ)
    base.clear()
    base.update(full)

    got = subprocess.run(['bash', str(ROOT / 'hooks' / 'hook.sh'), target],
                         input=json.dumps(payload).encode(), capture_output=True,
                         cwd=str(project), env=base, timeout=120)

    assert b'Traceback' not in got.stderr, got.stderr
    assert got.returncode == 0, got.stderr
    return got, project
