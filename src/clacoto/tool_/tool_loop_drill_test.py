"""Checks for tool_loop_drill: the step table on a passing and a broken chain, drill isolation.

The sessions are always stubbed — no test in this file starts a real model. The stub writes the
records a real Claude Code session would leave (a weak find, a miss line, a created tool, the
verdict event) into the drill's own stores, so every step is judged by the same readers that judge
a live run.
"""
import json
import os
import time
import uuid
from pathlib import Path

from clacoto.tool_ import tool_loop_drill as D

NEED = 'summarize yesterday deploys'
TOOL_MODULE = 'deploy_.deploy_summarize'


def test_drill_project_is_created_marked_and_isolated(tmp_path):
    """The throwaway project carries git, a README, the layer's setup and the drill marker."""
    ctx = D.tool_loop_drill_create(NEED, base=str(tmp_path))
    try:
        root = Path(ctx['root'])
        assert (root / '.git').is_dir() and (root / 'README.md').is_file()
        assert (root / '.clacoto' / 'tools').is_dir()
        marker = json.loads(Path(ctx['paths']['marker']).read_text(encoding='utf-8'))
        assert marker['drill'] is True and marker['need'] == NEED
        assert marker['project'] == ctx['name'].startswith('drill-') or ctx['name']
        assert ctx['env'][D.TOOL_LOOP_DRILL_ENV] == '1'
        for key in D.TOOL_LOOP_DRILL_STORE_ENV:
            assert str(ctx['env'][key]).startswith(str(root)), key
        # A real `claude` needs its own home for credentials: the session overlay never moves HOME.
        assert 'HOME' not in ctx['env']
        assert ctx['env']['DSH_SHELL'] == '' and ctx['env']['CLACOTO_USAGE_PROBE'] == ''
        assert ctx['env']['TOOL_FIND_MEMORY'] == '0'
        assert Path(ctx['env']['DSH_HOME']).is_relative_to(root)
    finally:
        assert D.tool_loop_drill_cleanup(ctx) is True


def test_drill_settings_lower_maturity_in_the_project_store_only(tmp_path):
    """The drill writes its own settings store; the user's settings path is never redirected to."""
    ctx = D.tool_loop_drill_create(NEED, base=str(tmp_path))
    try:
        values = json.loads(Path(ctx['paths']['settings']).read_text(encoding='utf-8'))['values']
        assert values['loop.create_min_occurrences'] == 3
        assert values['loop.create_min_sessions'] == 2
        assert values['loop.create_min_days'] == 1
        assert values['loop.create_mode'] == 'auto'
        assert Path(ctx['env']['CLACOTO_SETTINGS_FILE']) == Path(ctx['paths']['settings'])
        real = Path.home() / '.config' / 'clacoto' / 'settings.json'
        assert not str(ctx['env']['CLACOTO_SETTINGS_FILE']).startswith(str(real.parent))
    finally:
        D.tool_loop_drill_cleanup(ctx)


def test_passing_chain_reports_every_step(tmp_path):
    """A session stub that leaves the whole trail: every step passes and the table says PASS."""
    report = _run(tmp_path, _chain_sessions(create_tool=True, journal_verdict=True,
                                            final_finds_tool=True))
    statuses = {one['id']: one['status'] for one in report['steps']}
    assert set(statuses) == {one['id'] for one in D.TOOL_LOOP_DRILL_STEPS}
    assert all(value == 'pass' for value in statuses.values()), statuses
    assert report['passed'] is True and report['first_fail'] == ''
    table = D.tool_loop_drill_table(report)
    assert 'RESULT: PASS' in table
    assert 'verdict' in table and 'miss' in table


def test_broken_chain_names_the_first_failing_step(tmp_path):
    """Searches and misses only: the chain stops where the loop created nothing."""
    report = _run(tmp_path, _chain_sessions(create_tool=False, journal_verdict=False,
                                           final_finds_tool=False))
    statuses = {one['id']: one['status'] for one in report['steps']}
    assert statuses['miss'] == 'pass' and statuses['candidate'] == 'pass'
    assert statuses['matured'] == 'pass'
    assert statuses['verdict'] == 'skip', 'an absent loop.verdict event is tolerated, not failed'
    assert statuses['created'] == 'fail' and statuses['found'] == 'fail'
    assert report['passed'] is False and report['first_fail'] == 'created'
    detail = next(one['detail'] for one in report['steps'] if one['id'] == 'created')
    assert 'the loop created nothing' in detail
    assert 'RESULT: FAIL at `created`' in D.tool_loop_drill_table(report)
    verdict_row = next(one for one in report['steps'] if one['id'] == 'verdict')
    assert 'verdict not journaled' in verdict_row['detail']


def test_silent_sessions_fail_at_the_miss_step(tmp_path):
    """A runner that records nothing: the first broken link is the miss itself."""
    report = _run(tmp_path, lambda prompt, cwd, env, session_id: {'rc': 1, 'error': 'no cct'})
    statuses = {one['id']: one['status'] for one in report['steps']}
    assert statuses['setup'] == 'pass' and statuses['settings'] == 'pass'
    assert report['first_fail'] == 'miss', statuses
    miss = next(one for one in report['steps'] if one['id'] == 'miss')
    assert 'did not finish cleanly' in miss['detail']


def test_drill_records_stay_out_of_the_machine_stores(tmp_path, monkeypatch):
    """Isolation: the machine's usage journal and event journal hold no drill record at all."""
    machine = tmp_path / 'machine'
    machine.mkdir()
    usage = machine / 'usage.jsonl'
    journal = machine / 'events.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(usage))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    projects = machine / 'projects.json'
    monkeypatch.setenv('CLACOTO_PROJECTS_FILE', str(projects))
    report = _run(tmp_path, _chain_sessions(create_tool=True, journal_verdict=True,
                                           final_finds_tool=True), keep=True)
    assert report['passed'] is True
    isolation = next(one for one in report['steps'] if one['id'] == 'isolation')
    assert isolation['status'] == 'pass', isolation['detail']
    assert not usage.exists() and not journal.exists() and not projects.exists()
    root = Path(report['root'])
    drill_journal = root / '.clacoto' / 'journal' / 'events.jsonl'
    rows = [json.loads(line) for line in drill_journal.read_text(encoding='utf-8').splitlines()]
    assert rows and all(str(row.get('project', '')).startswith('drill-') for row in rows)
    label = report['project']
    events = [json.loads(line) for line in
              (root / '.clacoto' / 'journal' / 'usage.jsonl').read_text().splitlines()]
    assert events and all(event['project'] == label for event in events)


def test_session_error_reports_the_json_api_error_not_the_stderr_banner(tmp_path):
    """The JSON stdout carries the real provider failure; the stderr banner is not the cause."""
    stdout = json.dumps({'is_error': True, 'api_error_status': 400,
                         'result': 'Credit balance is too low'})
    stderr = ('\u26a0 claude.ai connectors are disabled because ANTHROPIC_API_KEY is set\n')
    script = _error_claude(tmp_path / 'fake-claude', stdout=stdout, stderr=stderr, rc=1)
    runner = D.tool_loop_drill_runner(claude=str(script), timeout=60)
    answer = runner('any prompt', str(tmp_path), {}, str(uuid.uuid4()))
    assert answer['rc'] == 1
    assert answer['error'] == '400 Credit balance is too low'
    report = D.tool_loop_drill_run(NEED, sessions=1, base=str(tmp_path), ask_verdict=False,
                                   runner=runner)
    miss = next(one for one in report['steps'] if one['id'] == 'miss')
    assert '400 Credit balance is too low' in miss['detail']
    assert 'claude.ai connectors' not in miss['detail']
    assert report['session_log'][0]['error'] == '400 Credit balance is too low'


def test_session_error_falls_back_to_the_last_meaningful_stderr_line(tmp_path):
    """Without JSON `is_error`, the last real stderr line wins and is capped at 400 chars."""
    long_line = 'request failed: ' + 'x' * 500
    stderr = ('first line\n'
              '\u26a0 claude.ai connectors are disabled because ANTHROPIC_API_KEY is set\n'
              '\n'
              f'{long_line}\n')
    script = _error_claude(tmp_path / 'fake-claude', stdout='not json\n', stderr=stderr, rc=1)
    runner = D.tool_loop_drill_runner(claude=str(script), timeout=60)
    answer = runner('any prompt', str(tmp_path), {}, str(uuid.uuid4()))
    assert answer['rc'] == 1
    assert answer['error'] == long_line[:D.TOOL_LOOP_DRILL_ERROR_CAP]
    assert len(answer['error']) == D.TOOL_LOOP_DRILL_ERROR_CAP
    assert 'claude.ai connectors' not in answer['error']


def test_login_auth_drops_anthropic_variables_from_sessions_only(tmp_path, monkeypatch, capsys):
    """The auth override gets a report note; --login-auth removes the vars from session env only."""
    for key in D.TOOL_LOOP_DRILL_AUTH_ENV:
        monkeypatch.setenv(key, 'secret-' + key)
    trace = tmp_path / 'trace.json'
    script = _fake_claude(tmp_path / 'fake-claude', trace)
    report = D.tool_loop_drill_run(NEED, sessions=1, base=str(tmp_path), ask_verdict=False,
                                   runner=D.tool_loop_drill_runner(claude=str(script), timeout=60))
    calls = json.loads(trace.read_text(encoding='utf-8'))
    assert calls[0]['env']['ANTHROPIC_API_KEY'] == 'secret-ANTHROPIC_API_KEY'
    assert D.TOOL_LOOP_DRILL_AUTH_NOTE in report['notes']
    assert D.TOOL_LOOP_DRILL_AUTH_NOTE in D.tool_loop_drill_table(report)

    trace2 = tmp_path / 'trace2.json'
    script2 = _fake_claude(tmp_path / 'fake-claude-2', trace2)
    code = D.tool_loop_drill_main(['run', '--need', NEED, '--sessions', '1', '--no-verdict',
                                   '--login-auth', '--claude', str(script2),
                                   '--base', str(tmp_path), '--json'])
    assert code == 1
    report2 = json.loads(capsys.readouterr().out)
    calls2 = json.loads(trace2.read_text(encoding='utf-8'))
    for key in D.TOOL_LOOP_DRILL_AUTH_ENV:
        assert calls2[0]['env'][key] == ''
        assert os.environ[key] == 'secret-' + key, 'the caller environment is untouched'
    assert D.TOOL_LOOP_DRILL_AUTH_NOTE not in report2['notes']


def test_default_runner_starts_the_executable_once_per_session(tmp_path):
    """The default runner: `claude -p <prompt> --output-format json --session-id <id>`, drill env on."""
    trace = tmp_path / 'trace.json'
    script = _fake_claude(tmp_path / 'fake-claude', trace)
    report = D.tool_loop_drill_run(NEED, sessions=1, base=str(tmp_path), ask_verdict=False,
                                   runner=D.tool_loop_drill_runner(claude=str(script), timeout=60))
    calls = json.loads(trace.read_text(encoding='utf-8'))
    assert len(calls) == 2, 'one miss session plus the final find session'
    for call in calls:
        assert '-p' in call['argv'] and '--output-format' in call['argv']
        assert call['argv'][call['argv'].index('--output-format') + 1] == 'json'
        assert '--session-id' in call['argv']
        allowed = call['argv'][call['argv'].index('--allowedTools') + 1].split(',')
        assert {'Bash(cct:*)', 'Bash(python:*)', 'Write', 'Edit'} <= set(allowed)
        assert call['argv'][call['argv'].index('--permission-mode') + 1] == 'acceptEdits'
        assert call['env']['CLACOTO_DRILL'] == '1'
        assert Path(call['env']['TOOL_USAGE_FILE']).is_relative_to(Path(report['root']))
        assert call['env']['CLAUDE_CODE_SESSION_ID']
        assert Path(call['cwd']) == Path(report['root'])
    assert report['first_fail'] == 'miss', 'a stub claude that only echoes JSON proves nothing else'


def test_the_hook_is_asked_directly_when_it_journaled_nothing(tmp_path):
    """The verdict step can put the question to the creation hook instead of reading the journal."""
    ctx = D.tool_loop_drill_create(NEED, base=str(tmp_path))
    try:
        runner = _chain_sessions(create_tool=False, journal_verdict=False, final_finds_tool=False)
        sessions = [runner(D.tool_loop_drill_prompts(NEED)['miss'], ctx['root'], ctx['env'],
                           str(uuid.uuid4())) for _ in range(3)]
        assert len(sessions) == 3
        with D._drill_environment(ctx['env']):
            decisions = D._drill_related(D._drill_candidates(ctx), NEED)
            assert decisions and D._drill_matured_decision(decisions[0])
            answer = D.tool_loop_drill_verdict(ctx)
        # The drill lowered the thresholds and cleared the inherited probe markers, so the matured
        # candidate is offerable: the hook answers with a block that names the suggested tool.
        assert answer['reason'] == 'fired', answer
        assert answer['fired'] is True and 'project tool candidate' in answer['detail']
    finally:
        D.tool_loop_drill_cleanup(ctx)


def test_the_direct_ask_leaves_a_verdict_line_on_a_journalizing_base(tmp_path):
    """Where the hook journals its verdicts, asking it directly produces journaled evidence."""
    ctx = D.tool_loop_drill_create(NEED, base=str(tmp_path))
    try:
        stub = _chain_sessions(create_tool=False, journal_verdict=False, final_finds_tool=False)
        for _ in range(3):
            stub(D.tool_loop_drill_prompts(NEED)['miss'], ctx['root'], ctx['env'], str(uuid.uuid4()))
        with D._drill_environment(ctx['env']):
            assert not D._drill_rows_of_kind(ctx, ('loop.verdict',))
            passed, detail, skipped = D._drill_verdict_line(ctx, ask_verdict=True)
        assert skipped is False, detail
        assert passed is True and 'fired' in detail, detail
        assert 'asked directly' in detail, detail
        assert 'thresholds 3/2/1' in detail, detail
        # The machine's other inputs are kept out of the drill's report: the hook saw one candidate
        # — the drill's own intent — not the thousands of card-retro rows of the machine.
        assert 'seen 1, matured 1' in detail, detail
        assert 'summarize_yesterday' in detail, detail
    finally:
        D.tool_loop_drill_cleanup(ctx)


def test_cli_run_prints_the_table_and_answers_with_a_code(tmp_path, capsys):
    """`run --need … --claude <stub>` prints the table; a broken chain answers 1, no subcommand 2."""
    script = _fake_claude(tmp_path / 'fake-claude', tmp_path / 'trace.json')
    code = D.tool_loop_drill_main(['run', '--need', NEED, '--sessions', '1', '--no-verdict',
                                   '--claude', str(script), '--base', str(tmp_path), '--json'])
    assert code == 1
    report = json.loads(capsys.readouterr().out)
    assert [one['id'] for one in report['steps']] == [one['id'] for one in D.TOOL_LOOP_DRILL_STEPS]
    assert report['first_fail'] == 'miss'
    assert D.tool_loop_drill_main([]) == 2


def test_default_runner_resume_continues_the_same_session(tmp_path):
    """`resume=True` passes `--resume <session-id>`, not a second `--session-id`."""
    trace = tmp_path / 'trace.json'
    script = _fake_claude(tmp_path / 'fake-claude', trace)
    runner = D.tool_loop_drill_runner(claude=str(script), timeout=60)
    session = str(uuid.uuid4())
    answer = runner('create the project tool', str(tmp_path), {}, session, resume=True)
    assert answer['rc'] == 0
    argv = json.loads(trace.read_text(encoding='utf-8'))[0]['argv']
    assert '--resume' in argv and argv[argv.index('--resume') + 1] == session
    assert '--session-id' not in argv


def test_auto_mode_resumes_the_last_miss_session_with_the_create_reason(tmp_path):
    """A weak shared-layer hit stays a CREATE; the auto reason resumes the same session, it creates."""
    need = 'count markdown headings per level in a file'
    module = 'markdown_.markdown_heading_level'
    calls = []
    state = {'created': False}

    def run(prompt, cwd, env, session_id, resume=False):
        calls.append({'prompt': prompt, 'cwd': cwd, 'session_id': session_id,
                      'resume': resume})
        final = 'I need this again' in prompt
        if final:
            _log_find(env, cwd, session_id, need,
                      hits=[module] if state['created'] else [],
                      weak=not state['created'], verdict='confident' if state['created'] else 'none')
            if state['created']:
                _journal_append(env, cwd, session_id, 'find.show',
                                {'query': need, 'kind': 'flat', 'verdict': 'confident',
                                 'choices': [{'tool': module, 'label': 'markdown_heading_level'}]})
            else:
                _journal_append(env, cwd, session_id, 'find.miss',
                                {'query': need, 'step': 'find a tool', 'verdict': 'none'})
            return {'rc': 0, 'session_id': session_id, 'stdout': json.dumps({})}
        if resume:
            _create_named_tool(cwd, module)
            state['created'] = True
            _log_find(env, cwd, session_id, need, hits=[module], weak=False,
                      verdict='confident')
            return {'rc': 0, 'session_id': session_id, 'stdout': json.dumps({})}
        # The miss session sees the shared layer's markdown tool at 0.9 (a weak hit), no project tool.
        _log_find(env, cwd, session_id, need, hits=['clacoto.docs_.docs_blocks'], weak=True)
        _journal_append(env, cwd, session_id, 'find.miss',
                        {'query': need, 'step': 'find a tool', 'verdict': 'none'})
        return {'rc': 0, 'session_id': session_id, 'stdout': json.dumps({})}

    report = D.tool_loop_drill_run(need, sessions=3, base=str(tmp_path), runner=run,
                                   ask_verdict=True)
    statuses = {one['id']: one['status'] for one in report['steps']}
    assert all(value == 'pass' for value in statuses.values()), statuses
    assert report['passed'] is True, report
    miss_calls = [one for one in calls if not one['resume']
                  and 'I need this again' not in one['prompt']]
    auto_calls = [one for one in calls if one['resume']]
    assert len(miss_calls) == 3
    assert len(auto_calls) == 1
    assert auto_calls[0]['session_id'] == miss_calls[-1]['session_id']
    assert 'Create the project tool directly' in auto_calls[0]['prompt']
    assert 'markdown_heading_level' in auto_calls[0]['prompt']
    candidate = next(one for one in report['steps'] if one['id'] == 'candidate')
    assert candidate['status'] == 'pass' and 'count file heading level markdown per' in candidate['detail']


def test_verdict_is_asked_again_after_the_final_search(tmp_path):
    """A stale none-matured Stop line does not hide a candidate that matures in the final session.

    The hook is asked after the miss sessions to offer the auto turn; the last session adds the
    third occurrence, so the verdict must be evaluated again once its rows exist. The same
    decisions engine counts the candidate on both sides.
    """
    state = {'n': 0}

    def run(prompt, cwd, env, session_id):
        state['n'] += 1
        final = 'I need this again' in prompt
        if final or state['n'] >= 2:
            _log_find(env, cwd, session_id, NEED, hits=[], weak=True, verdict='weak')
        return {'rc': 0, 'session_id': session_id,
                'stdout': json.dumps({'session_id': session_id})}

    report = D.tool_loop_drill_run(NEED, sessions=3, base=str(tmp_path), runner=run,
                                   ask_verdict=True)
    statuses = {one['id']: one['status'] for one in report['steps']}
    verdict = next(one for one in report['steps'] if one['id'] == 'verdict')
    candidate = next(one for one in report['steps'] if one['id'] == 'candidate')
    assert statuses['verdict'] == 'pass', verdict['detail']
    assert 'fired' in verdict['detail']
    assert 'seen 1, matured 1' in verdict['detail']
    assert 'occurrences 3, sessions 3' in candidate['detail']


def test_split_miss_check_rejects_glued_and_accepts_confident_steps():
    """The split check judges the chain's verdicts and the per-step identity, not the glued query."""
    chain = {'chain_id': 'cid-1', 'query': 'find a then find b then write c',
             'steps': [{'text': 'find a', 'verdict': 'confident', 'step_index': 1},
                       {'text': 'find b', 'verdict': 'weak', 'step_index': 2},
                       {'text': 'write c', 'verdict': 'agent', 'step_index': 3,
                        'agent': True}]}
    expected = ['find a', 'find b', 'agent: write c']
    proper = {'query': chain['query'], 'chain_id': 'cid-1', 'step_index': 2,
              'step': 'find b'}
    glued = {'query': chain['query'], 'step': chain['query']}
    ok, detail = D._drill_split_miss_detail(chain, [proper, glued], expected)
    assert ok is False and 'glued phrase leaked' in detail
    ok, detail = D._drill_split_miss_detail(chain, [proper], expected)
    assert ok is True, detail
    ok, detail = D._drill_split_miss_detail(
        chain, [{'query': chain['query'], 'step': 'find b'}], expected)
    assert ok is False and 'without chain id and step index' in detail


def test_auto_continuation_is_skipped_when_the_loop_already_created_the_tool(tmp_path):
    """A session whose own Stop hook produced the tool is not asked or resumed again."""
    report = _run(tmp_path, _chain_sessions(create_tool=True, journal_verdict=True,
                                            final_finds_tool=True), ask_verdict=True)
    assert report['passed'] is True
    phases = [one['phase'] for one in report['session_log']]
    assert phases.count('auto') == 0
    assert phases.count('miss') == 3 and phases.count('final') == 1


def _create_named_tool(cwd: str, module: str) -> None:
    """A named project tool and its test, for a stub whose auto turn creates it."""
    package, name = module.split('.', 1)
    folder = Path(cwd) / '.clacoto' / 'tools' / package
    folder.mkdir(parents=True, exist_ok=True)
    (folder / '__init__.py').write_text('', encoding='utf-8')
    (folder / f'{name}.py').write_text(
        '"""Count markdown headings per level in a file.\n\n'
        'Search: count markdown headings per level in a file\n"""\n\n\n'
        f'def {name}_run(path: str) -> dict:\n'
        '    """Count the markdown headings by level."""\n'
        '    return {}\n', encoding='utf-8')
    (folder / f'{name}_test.py').write_text(
        '"""Checks for the markdown heading counter."""\n\n'
        f'from {package}.{name} import {name}_run\n\n\n'
        f'def test_{name}_exists():\n'
        '    assert isinstance({name}_run("README.md"), dict)\n'.format(name=name),
        encoding='utf-8')


def _run(tmp_path, runner, sessions=3, keep=False, ask_verdict=False):
    """One drill over a stub runner, in a project under the test directory (nothing is kept)."""
    return D.tool_loop_drill_run(NEED, sessions=sessions, keep=keep, base=str(tmp_path),
                                 runner=runner, ask_verdict=ask_verdict)


def _chain_sessions(create_tool: bool, journal_verdict: bool, final_finds_tool: bool):
    """Build the stub runner: a scripted session that leaves exactly the evidence asked for."""
    state = {'n': 0}

    def run(prompt, cwd, env, session_id):
        state['n'] += 1
        final = 'I need this again' in prompt
        _log_find(env, cwd, session_id, NEED, hits=[] if not final or not final_finds_tool
                  else [TOOL_MODULE], weak=not final_finds_tool or not final)
        _journal_append(env, cwd, session_id, 'find.miss',
                        {'query': NEED, 'step': f'find a tool for {NEED}', 'verdict': 'none'})
        if not final and create_tool and state['n'] >= 3:
            _journal_append(env, cwd, session_id, 'loop.verdict',
                            {'reason': 'fired', 'fired': True, 'seen': 1, 'matured': 1,
                             'mode': 'auto', 'name': 'deploy_summarize', 'scope': 'project',
                             'threshold_occurrences': 3, 'threshold_sessions': 2,
                             'threshold_days': 1})
            _create_tool(cwd)
            _log_find(env, cwd, session_id, NEED, hits=[TOOL_MODULE], weak=False,
                      verdict='confident')
        if final and final_finds_tool:
            _journal_append(env, cwd, session_id, 'find.show',
                            {'query': NEED, 'kind': 'flat', 'verdict': 'confident',
                             'choices': [{'tool': TOOL_MODULE, 'label': 'deploy_summarize'}]})
        return {'rc': 0, 'session_id': session_id, 'stdout': json.dumps({'session_id': session_id})}

    return run


def _log_find(env, cwd, session_id, query, hits, weak=True, verdict='none'):
    """Append one weak (or found) `find` record, legacy half and journal half alike."""
    stamp = time.time()
    legacy = {'t': int(stamp), 'kind': 'find', 'project': env['CLACOTO_NAME'],
              'session': session_id, 'cwd': str(cwd), 'query': query, 'hits': list(hits),
              'n': len(hits), 'best': 0.9 if hits else 0.0, 'weak': weak, 'verdict': verdict,
              'top_weight': 1.0}
    _append_line(Path(env['TOOL_USAGE_FILE']), legacy)
    payload = {key: value for key, value in legacy.items() if key not in ('t', 'kind', 'project')}
    _append_line(Path(env['CLACOTO_JOURNAL_FILE']),
                 _envelope('tool.find', payload, session_id, env, cwd, stamp))


def _journal_append(env, cwd, session_id, kind, payload):
    """Append one event of a non-usage kind (miss / show / verdict) to the drill's journal."""
    _append_line(Path(env['CLACOTO_JOURNAL_FILE']),
                 _envelope(kind, payload, session_id, env, cwd, time.time()))


def _envelope(kind, payload, session_id, env, cwd, stamp):
    """A journal envelope in the shape `clacoto_journal_append` writes."""
    return {'v': 1, 't': stamp, 'kind': kind, 'session': session_id,
            'project': env['CLACOTO_NAME'], 'cwd': str(cwd), 'payload': payload}


def _append_line(target: Path, row: dict) -> None:
    """Append one JSONL line, creating the parent directory."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + '\n')


def _create_tool(cwd: str) -> None:
    """The tool the loop is supposed to create: a module with its test next door."""
    package = Path(cwd) / '.clacoto' / 'tools' / 'deploy_'
    package.mkdir(parents=True, exist_ok=True)
    (package / '__init__.py').write_text('', encoding='utf-8')
    (package / 'deploy_summarize.py').write_text(
        '"""Summarize yesterday deploys.\n\n'
        'Search: summarize yesterday deploys, deploy summary of the day before\n"""\n\n\n'
        'def deploy_summarize_run(day: str = "yesterday") -> str:\n'
        '    """Summarize the deploys of a day.\n\n'
        '    Search: summarize deploys of a day\n    """\n'
        '    return day\n', encoding='utf-8')
    (package / 'deploy_summarize_test.py').write_text(
        '"""Checks for deploy_summarize: the day comes back."""\n\n'
        'from deploy_.deploy_summarize import deploy_summarize_run\n\n\n'
        'def test_deploy_summarize_names_the_day():\n'
        '    """The requested day is returned."""\n'
        '    assert deploy_summarize_run("yesterday") == "yesterday"\n', encoding='utf-8')


def _fake_claude(spot: Path, trace: Path) -> Path:
    """A stand-in `claude`: records how it was called and answers with a JSON result line."""
    spot.write_text(
        '#!/usr/bin/env python3\n'
        'import json, os, sys\n'
        f'trace = {str(trace)!r}\n'
        'row = {"argv": sys.argv[1:], "cwd": os.getcwd(),\n'
        '       "env": {key: os.environ.get(key, "") for key in\n'
        '               ("CLACOTO_DRILL", "TOOL_USAGE_FILE", "CLAUDE_CODE_SESSION_ID",\n'
        '                "CLACOTO_JOURNAL_FILE", "CLACOTO_SETTINGS_FILE", "HOME",\n'
        '                "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",\n'
        '                "ANTHROPIC_BASE_URL")}}\n'
        'old = []\n'
        'if os.path.exists(trace):\n'
        '    old = json.loads(open(trace).read() or "[]")\n'
        'open(trace, "w").write(json.dumps(old + [row]))\n'
        'print(json.dumps({"is_error": False, "result": "NONE", "session_id":\n'
        '                  os.environ.get("CLAUDE_CODE_SESSION_ID", "")}))\n', encoding='utf-8')
    spot.chmod(0o755)
    return spot


def _error_claude(spot: Path, stdout: str = '', stderr: str = '', rc: int = 1) -> Path:
    """A stand-in `claude` that prints the given streams and exits with the given code."""
    spot.write_text(
        '#!/usr/bin/env python3\n'
        'import sys\n'
        f'sys.stdout.write({stdout!r})\n'
        f'sys.stderr.write({stderr!r})\n'
        f'raise SystemExit({int(rc)})\n', encoding='utf-8')
    spot.chmod(0o755)
    return spot
