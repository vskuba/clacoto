"""Tests for the Time section: the rule table, the segment timeline, the overlaps, the buckets.

The classifier is a DATA table, so most of what is pinned here is the table read on fixtures: a
pytest command is `tests`, a configured subagent command is `subagent`, `git status` is `vcs`, a bare `ls` is
`shell`, an unknown tool is `other` — never dropped. The Bash rows are searched over the CLASSIFY
head — the command with its setup prefixes (`cd X &&`, `VAR=…;`, `timeout N`) cut — so a launch
that hides behind a scratchpad path still reads as what it is. The timeline is what makes the
numbers honest: every second between two
rows lands in ONE category (the parallel-call and background-job tests sum the buckets against the
wall span), a session left open past the cap stops the clock, and a subagent's own rows are skipped.
"""
import json
import os
import time

import pytest

from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.tool_stats_time import (TOOL_STATS_TIME_CACHE_V, TOOL_STATS_TIME_CATS,
                                          TOOL_STATS_TIME_CLS_HEAD_LEN, TOOL_STATS_TIME_COLS,
                                          TOOL_STATS_TIME_IDLE, TOOL_STATS_TIME_ORDER,
                                          TOOL_STATS_TIME_RULES, TOOL_STATS_TIME_SERIES,
                                          TOOL_STATS_TIME_SPAN, TOOL_STATS_TIME_WAIT_CAP,
                                          tool_stats_time_buckets, tool_stats_time_classify,
                                          tool_stats_time_cls_head, tool_stats_time_collect,
                                          tool_stats_time_head, tool_stats_time_norm_head,
                                          tool_stats_time_test_runs)

NOW = tool_stable_test_clock_now()
DAY = '2026-12-10'


def test_time_longest_keeps_the_top_ops_of_each_day():
    """The longest ops ship per DAY, not as one lifetime top list: a quiet day's longest
    survive beside a busy day's, capped per day, in descending seconds."""
    from clacoto.tool_.tool_stats_time import _time_longest, TOOL_STATS_TIME_OPS_PER_DAY
    from clacoto.tool_.tool_stats_base import tool_stats_base_day_key
    day1 = NOW - 86400 * 2
    day2 = NOW - 86400
    sessions = {'sess-1': {'ops': [[day1 + 100 * i, 100.0 + i, 0, f'cmd-{i}']
                                   for i in range(15)]
                           + [[day2 + 100 * i, 200.0 + i, 0, f'busy-{i}'] for i in range(15)]}}
    kept = _time_longest(sessions)['sess-1']
    by_day = {}
    for op in kept:
        by_day.setdefault(tool_stats_base_day_key(op[0]), []).append(op)
    assert set(by_day) == {tool_stats_base_day_key(day1), tool_stats_base_day_key(day2)}
    for day, ops in by_day.items():
        assert len(ops) == TOOL_STATS_TIME_OPS_PER_DAY
        assert [op[1] for op in ops] == sorted((op[1] for op in ops), reverse=True)
    assert by_day[tool_stats_base_day_key(day1)][0][3] == 'cmd-14'  # the day's own longest survives


# ── the classifier table ─────────────────────────────────────────────────────────────────────────

def test_classify_the_named_shapes():
    """Every row of the table answers on its own fixture; unknown tools fall to `other`."""
    from clacoto_tools.config_.config_setting import config_setting_set
    config_setting_set({'retro.channels': [
        {'name': 'toy', 'tool': 'Bash', 'out': '^toytask (new|ask)',
         'in': '^toytask (wait|answer)'}]})
    cases = [
        ('Read', '/home/u/proj/src/a.py', 'files'),
        ('Grep', 'pattern', 'files'),
        ('Edit', '/x', 'files'),
        ('WebFetch', 'https://x.dev', 'web'),
        ('WebSearch', 'query', 'web'),
        ('Agent', 'do the thing', 'subagent'),
        ('Task', 'subagent work', 'subagent'),
        ('AskUserQuestion', 'which one?', 'human'),
        ('Bash', 'pytest -q src/clacoto/tool_', 'tests'),
        ('Bash', '.venv/bin/python -m pytest -q', 'tests'),
        ('Bash', 'python -m clacoto_tools.tests_.tests_sandbox -- "pytest -q"', 'tests'),
        ('Bash', 'vendor/bin/phpunit --filter X', 'tests'),
        ('Bash', 'go test ./...', 'tests'),
        ('Bash', 'npm run test:unit', 'tests'),
        ('Bash', 'PYTHONPATH=. python -m clacoto.deploy_.deploy_integrate .', 'land'),
        ('Bash', 'cd ~/proj && git push origin master', 'land'),
        ('Bash', 'gh pr merge 41 --squash', 'land'),
        ('Bash', 'gh run watch 454212 --exit-status', 'land'),
        ('Bash', 'gh run view 45913920001 --json status', 'land'),
        ('Bash', 'python3 -m circleci_.circleci_watch --slug gh/x/y --branch dev', 'land'),
        ('Bash', 'PYTHONPATH=.clacoto/core python -m deploy_.deploy_precheck .', 'land'),
        ('Bash', 'bin/project_ai release_prod ship shop-api 1968', 'land'),
        ('Bash', '.venv/bin/cct release_.release_ land --branch b --watch', 'land'),
        ('Bash', 'sed -n 1,30p py_modules/deploy_/deploy_wait.py', 'shell'),
        ('Bash', 'bin/app find "дождаться выкладки пайплайн CircleCI" | sed -n 3,1p',  # cyrillic-key: Russian search query as classifier data (stats_time)
         'tools'),
        ('Bash', 'toytask wait card-7 --timeout 600', 'subagent'),
        ('Bash', 'PYTHONPATH=. python -m clacoto.tool_.job_output job-3', 'subagent'),
        ('Bash', 'python3 -m claude_.session.claude_session_goal round 80503a4e', 'subagent'),
        ('Bash', 'sleep 30; journalctl --user --since "-35s" --no-pager', 'tools'),
        ('Bash', 'until [ -f /x/out.png ]; do sleep 10; done; ls /x', 'poll'),
        ('Bash', 'tail -f /var/log/sys.log | grep -m1 ready', 'poll'),
        ('Bash', 'bash /tmp/x/scratchpad/chatwatch.sh 08:24', 'poll'),
        ('Bash', 'git status -sb | head -2', 'vcs'),
        ('Bash', 'git add a.py b.py && git commit -qm msg', 'vcs'),
        ('Bash', 'git log --oneline -1; git diff | head -150', 'vcs'),
        ('Bash', 'gh pr view 41 --json state', 'vcs'),
        ('Bash', 'cct find "check the deployment" | head', 'tools'),
        ('Bash', 'PYTHONPATH=. timeout 280 python -m mysql_.mysql_remote --rows "SELECT 1"',
         'tools'),
        ('Bash', 'docker exec shop_mysql mysql -N -e "SELECT NOW()"', 'tools'),
        ('Bash', 'bin/app logs rollout prod shop-apm --wait 600', 'tools'),
        ('Bash', 'pip install -r requirements.txt', 'build'),
        ('Bash', 'uv pip install pytest', 'build'),
        ('Bash', 'docker build -t img .', 'build'),
        ('Bash', 'cd web && npm ci', 'build'),
        ('Bash', 'make && make install', 'build'),
        ('Bash', 'curl -s https://api.x/v1/health', 'web'),
        ('Bash', 'ls -la; grep -c TODO src/*.py', 'shell'),
        ('Bash', 'git status', 'vcs'),
        ('Bash', 'cat notes.md | wc -l; sed -n 1,5p notes.md', 'shell'),
        ('mcp__server__anything', 'x', 'other'),
        ('NothingSuchTool', '', 'other'),
    ]
    bad = [(t, a, want, tool_stats_time_classify(t, a)) for t, a, want in cases
           if tool_stats_time_classify(t, a) != want]
    assert not bad, bad


def test_classify_reaches_through_the_setup_prefixes():
    """What the command DOES sits after `cd …&&`, `S=…;` and `timeout N` — the rules see it there."""
    from clacoto_tools.config_.config_setting import config_setting_set
    config_setting_set({'retro.channels': [
        {'name': 'toy', 'tool': 'Bash', 'out': '^toytask (new|ask)',
         'in': '^toytask (wait|answer)'}]})
    hidden = [
        # the scratchpad pattern: cd to a deep path, then the real work
        ('cd /tmp/claude-1000/-home-u-proj/80503a4e-0b02-4d5f-80aa-123a7ec4dfaa/scratchpad/wt && '
         'git push -q origin master', 'land'),
        # an env assignment chain, then a board launch whose --ask text is prose
        ('S=/tmp/claude-1000/proj/sess/scratchpad && toytask new "$PWD" "recon" '
         '--ask "Run the pytest suite and report"', 'subagent'),
        # a timeout wrapper over the sandbox test run
        ('cd ~/proj; set -a; . ./.env; set +a; timeout 1500 .venv/bin/pytest tests/ -q 2>&1 | tail',
         'tests'),
        # the CI watcher behind two prefixes
        ('cd /var/www/shop-api && timeout 900 bin/app circleci_.circleci_board --wait 2>&1 | tail',
         'land'),
        # mkdir the scratchpad dir, then the board launch
        ('mkdir -p /tmp/claude-1000/proj/sess/scratchpad/toy && toytask new /var/www "x" --ask y',
         'subagent'),
        # the CI poll loop hides behind the cd and answers land, not vcs, not wait
        ('cd ~/proj && for i in $(seq 1 60); do s=$(gh run list --limit 1 '
         '-q .[0].status 2>/dev/null); [ "$s" = completed ] && break; sleep 20; done; echo $s',
         'land'),
    ]
    bad = [(cmd, want, _cls(cmd)) for cmd, want in hidden if _cls(cmd) != want]
    assert not bad, bad


def test_cls_head_cuts_the_segments_keeps_the_rest():
    """The classify head: setup segments off (cd/env/wrapper), cut at 400 — an echo stays put."""
    assert tool_stats_time_cls_head({'command': 'cd /x && S=1 && timeout 9 pytest -q'}) == 'pytest -q'
    assert tool_stats_time_cls_head({'command': 'ls -la'}) == 'ls -la'
    assert tool_stats_time_cls_head(
        {'command': "export CLACOTO_RETRO_OUT='x; y'; cd /x && toytask new y"}) \
        == 'toytask new y'
    long_contract = 'x' * 1500
    assert tool_stats_time_cls_head(
        {'command': f"export CLACOTO_RETRO_OUT='{long_contract}'; fakeagent ask q"}) \
        == 'fakeagent ask q'
    assert tool_stats_time_cls_head({'file_path': '/x/y.py'}, '/x/y.py') == '/x/y.py'   # fallback
    long_head = tool_stats_time_cls_head({'command': 'cd /x && ' + 'a ' * 300})
    assert len(long_head) == TOOL_STATS_TIME_CLS_HEAD_LEN


def test_norm_head_the_grouping_key():
    """The top-N normaliser: prefixes off, first word(s), a subcommand kept for the named tools."""
    from clacoto_tools.config_.config_setting import config_setting_set
    config_setting_set({'retro.channels': [
        {'name': 'toy', 'tool': 'Bash', 'out': '^toytask (new|ask)',
         'in': '^toytask (wait|answer)'}]})
    assert tool_stats_time_norm_head('cd /home/u/proj && git status -sb') == 'git status'
    assert tool_stats_time_norm_head('cd X 2>/dev/null || mkdir -p /t; toytask wait c1') \
        == 'toytask wait'
    assert tool_stats_time_norm_head(
        'S=/tmp/scratch; PYTHONPATH=. python3 -m net_.net_who sweep') == 'python3 -m net_.net_who'
    assert tool_stats_time_norm_head('gh pr merge 41 --squash') == 'gh pr merge'
    assert tool_stats_time_norm_head('/home/u/.venv/bin/pytest -q') == 'pytest'
    assert tool_stats_time_norm_head('sleep 30; journalctl -n 5') == 'sleep'
    assert tool_stats_time_norm_head('') == ''
    # B4: shell syntax is a labelled bucket, never an operation the owner cannot act on.
    assert tool_stats_time_norm_head('for i in 1 2 3; do gh run watch 42; done') == 'shell token'
    assert tool_stats_time_norm_head(': # no-op') == 'shell token'
    assert tool_stats_time_norm_head('date +%s') == 'shell token'
    assert tool_stats_time_norm_head('run(){ echo hi; }') == 'shell token'
    assert tool_stats_time_norm_head('$PY -m tool_.tool_find x') == 'shell token'
    assert tool_stats_time_norm_head('set -e; python -m pytest -q') == 'shell token'
    assert tool_stats_time_norm_head('PYTHONPATH=. python -m pytest -q') == 'python -m pytest'


def test_classify_table_is_data_and_first_match_wins():
    """The table is a plain tuple of rows over the fixed category set; the order is the priority."""
    assert all(len(row) == 3 for row in TOOL_STATS_TIME_RULES)
    assert {row[2] for row in TOOL_STATS_TIME_RULES} <= set(TOOL_STATS_TIME_ORDER)
    assert TOOL_STATS_TIME_RULES[-1] == ('', '', 'other')      # the catch-all stands last
    # a backgrounded pytest is TEST work, not a subagent wait: the launch line names pytest and
    # nothing of the configured channel — only a line that IS a configured subagent call
    # (`toytask new … --ask "pytest…"`) reads as subagent, and that row stands before tests
    assert (TOOL_STATS_TIME_ORDER.index('tests')
            < TOOL_STATS_TIME_ORDER.index('subagent'))
    assert tool_stats_time_classify('Bash', 'pytest -q') == 'tests'
    # every category the donut shows is reachable from the table ('model' is a gap, never a row)
    assert ({row[2] for row in TOOL_STATS_TIME_RULES} | {'model'}) == set(TOOL_STATS_TIME_ORDER)


def test_generated_series_follow_the_table():
    """The widget rows are generated from the category table — one entry per category, in order."""
    assert [row['metric'] for row in TOOL_STATS_TIME_SERIES] == ['hr_' + c for c in TOOL_STATS_TIME_ORDER]
    assert [row['label'] for row in TOOL_STATS_TIME_CATS] == [
        TOOL_STATS_TIME_CATS[i]['label'] for i in range(len(TOOL_STATS_TIME_ORDER))]
    assert len({row['kind'] for row in TOOL_STATS_TIME_SERIES}) == len(TOOL_STATS_TIME_ORDER)
    assert len(TOOL_STATS_TIME_ORDER) <= 14       # the donut stays readable: a capped taxonomy


def test_head_reads_the_arguments_not_a_body():
    """The head is one line of the command/path, cut short — never a whole body."""
    assert tool_stats_time_head({'command': 'pytest -q\nmore\nlines'}) == 'pytest -q more lines'
    assert tool_stats_time_head({'file_path': '/a/b.py'}) == '/a/b.py'
    assert tool_stats_time_head({'content': 'x' * 300, 'command': 'ls'}) == 'ls'
    assert len(tool_stats_time_head({'command': 'x' * 400})) == 72


# ── the timeline ─────────────────────────────────────────────────────────────────────────────────

def test_tool_call_counts_its_own_gap(tmp_path):
    """A pytest run counts as tests for exactly its wall time; the rows around it count as model."""
    records, _ = _collect(tmp_path, [
        _prompt('run the suite', NOW),
        _assistant('Bash', {'command': 'pytest -q'}, NOW + 30, 'c1'),
        _result('c1', NOW + 130),
        _assistant('Bash', {'command': 'ls'}, NOW + 135, 'c2'),
        _result('c2', NOW + 140),
    ], sid='sess-call')
    tot = _totals(records)
    assert tot[TOOL_STATS_TIME_ORDER.index('tests')] == 100.0
    assert tot[TOOL_STATS_TIME_ORDER.index('shell')] == 5.0
    # the prompt → the first tool call, and the result → the next call: the model's clock
    assert tot[TOOL_STATS_TIME_ORDER.index('model')] == 35.0
    assert tot[TOOL_STATS_TIME_SPAN] == 140.0 - 0.0
    assert tot[TOOL_STATS_TIME_IDLE] == 0.0


def test_human_wait_is_capped_and_the_rest_is_idle(tmp_path):
    """A turn that ends and is answered the next day counts 30 minutes of wait, not a day."""
    records, _ = _collect(tmp_path, [
        _prompt('go', NOW),
        _assistant(None, None, NOW + 10, name='PushNotification'),      # a text-only turn end
        _prompt('and now?', NOW + 40000),
    ], sid='sess-wait')
    tot = _totals(records)
    assert tot[TOOL_STATS_TIME_ORDER.index('human')] == TOOL_STATS_TIME_WAIT_CAP
    assert tot[TOOL_STATS_TIME_IDLE] == 40000 - TOOL_STATS_TIME_WAIT_CAP - 10
    assert tot[TOOL_STATS_TIME_SPAN] + tot[TOOL_STATS_TIME_IDLE] == 40000.0


def test_parallel_calls_split_the_gap(tmp_path):
    """Two calls open at once share one gap: the sum is the wall time, never twice of it."""
    rows = [{'type': 'assistant', 'timestamp': _ts(NOW + 10), 'isSidechain': False,
             'message': {'content': [
                 {'type': 'tool_use', 'id': 'a', 'name': 'Read', 'input': {'file_path': '/x'}},
                 {'type': 'tool_use', 'id': 'b', 'name': 'Read', 'input': {'file_path': '/y'}}]}},
            _result('a', NOW + 30), _result('b', NOW + 30)]
    records, _ = _collect(tmp_path, rows, sid='sess-parallel')
    tot = _totals(records)
    assert tot[TOOL_STATS_TIME_ORDER.index('files')] == 20.0      # 10 s each, not 20 s each twice
    assert tot[TOOL_STATS_TIME_SPAN] == 20.0


def test_background_job_counts_only_the_wait_it_closes(tmp_path):
    """A backgrounded run is credited at its notification, under ITS OWN category."""
    rows = [_prompt('go', NOW),
            _assistant('Bash', {'command': 'pytest -q'}, NOW + 10, 'bg1', background=True),
            _result('bg1', NOW + 11),                                   # the launch answers at once
            _text(NOW + 12),                              # the model answers, then goes quiet
            {'type': 'user', 'timestamp': _ts(NOW + 312), 'isSidechain': False,
             'turnOrigin': 'task_notification', 'promptSource': 'system',
             'message': {'content': '<task-notification>\n<task-id>bg1</task-id>\n'
                                    '<tool-use-id>bg1</tool-use-id>\n</task-notification>'}},
            ]
    records, _ = _collect(tmp_path, rows, sid='sess-bg')
    tot = _totals(records)
    assert tot[TOOL_STATS_TIME_ORDER.index('tests')] == 300.0 + 1        # the notification's wait
    assert tot[TOOL_STATS_TIME_ORDER.index('model')] >= 1.0
    # the job was alive for 302 s and the session was NOT waiting for it for 302 s of model work:
    # the total never exceeds the wall span of the transcript
    assert tot[TOOL_STATS_TIME_SPAN] <= 312.0 + 1e-6


def test_a_suite_inside_another_call_is_tests(tmp_path):
    """The stretch of a landing in which the suite ran moves to `tests`; no sum changes."""
    rows = [_prompt('land it', NOW),
            _assistant('Bash', {'command': 'python -m clacoto.deploy_.deploy_integrate .'}, NOW + 10, 'c1'),
            _result('c1', NOW + 110),
            _text(NOW + 140)]
    before = _totals(_collect(tmp_path, rows, sid='sess-land')[0])
    # the second read takes the settled record of the cache: the run may be written after the parse
    records, _ = _collect(tmp_path, rows, sid='sess-land', runs=[[NOW + 30, NOW + 90], [NOW + 120, NOW + 130]])
    after, at = _totals(records), TOOL_STATS_TIME_ORDER.index
    assert (before[at('land')], before[at('tests')]) == (100.0, 0.0)
    assert (after[at('land')], after[at('tests')]) == (40.0, 60.0)
    assert after[at('model')] == before[at('model')], 'the model kept writing while the suite ran'
    assert after[TOOL_STATS_TIME_SPAN] == before[TOOL_STATS_TIME_SPAN] == sum(after[:TOOL_STATS_TIME_SPAN])
    hours = [sum(row[at('tests')] for row in one['hours'].values()) for one in records.values()]
    assert hours == [60.0], 'the hours say the same as the days'


def test_parallel_calls_give_their_share_to_the_suite(tmp_path):
    """Two calls that share a stretch give the suite its seconds once."""
    rows = [_assistant('Bash', {'command': 'sleep 40'}, NOW, 'a'), _assistant('Bash', {'command': 'ls'}, NOW, 'b'),
            _result('a', NOW + 40), _result('b', NOW + 40)]
    records, _ = _collect(tmp_path, rows, sid='sess-share', runs=[[NOW - 5, NOW + 20]])
    tot, at = _totals(records), TOOL_STATS_TIME_ORDER.index
    assert (tot[at('tests')], tot[at('poll')], tot[at('shell')]) == (20.0, 10.0, 10.0)


def test_test_runs_join_the_parallel_suites():
    """Overlapping suites of a session are one interval; other sessions and other kinds stay apart."""
    def run(session, end, seconds, kind='tests.run'):
        return {'kind': kind, 't': end, 'session': session, 'payload': {'seconds': seconds}}
    events = [run('a', 100, 50), run('a', 120, 40), run('a', 300, 10), run('b', 90, 5), run('', 90, 5),
              run('a', 500, 9, 'deploy.release')]
    assert tool_stats_time_test_runs(events) == {'a': [[50.0, 120.0], [290.0, 300.0]], 'b': [[85.0, 90.0]]}


def test_a_waiter_in_the_background_is_not_polling(tmp_path):
    """The wait a background `sleep` loop closes is background work; the same loop in front is polling."""
    loop = {'command': 'until [ -f /x ]; do sleep 5; done'}
    note = {'type': 'user', 'timestamp': _ts(NOW + 103), 'isSidechain': False, 'turnOrigin': 'task_notification',
            'message': {'content': '<task-notification>\n<tool-use-id>w</tool-use-id>\n</task-notification>'}}
    behind = _totals(_collect(tmp_path, [_assistant('Bash', loop, NOW, 'w', background=True), _result('w', NOW + 1),
                                         _text(NOW + 3), note], sid='sess-behind')[0])
    front = _totals(_collect(tmp_path, [_assistant('Bash', loop, NOW, 'w'), _result('w', NOW + 100)], sid='sess-front')[0])
    at = TOOL_STATS_TIME_ORDER.index
    assert (behind[at('subagent')], front[at('subagent')], front[at('poll')]) == (100.0, 0.0, 100.0)


def test_sidechain_rows_are_skipped(tmp_path):
    """A subagent's own rows inside the parent file do not add a second clock."""
    rows = [_prompt('go', NOW),
            _assistant('Agent', {'prompt': 'sub'}, NOW + 10, 'ag'),
            {'type': 'assistant', 'timestamp': _ts(NOW + 40), 'isSidechain': True,
             'message': {'content': [{'type': 'tool_use', 'id': 'x', 'name': 'Bash',
                                      'input': {'command': 'sleep 60'}}]}},
            {'type': 'user', 'timestamp': _ts(NOW + 100), 'isSidechain': True,
             'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'x'}]}},
            _result('ag', NOW + 110)]
    records, _ = _collect(tmp_path, rows, sid='sess-side')
    tot = _totals(records)
    assert tot[TOOL_STATS_TIME_ORDER.index('subagent')] == 100.0
    assert tot[TOOL_STATS_TIME_ORDER.index('shell')] == 0.0


def test_cache_skips_an_unchanged_file_and_follows_a_grown_one(tmp_path):
    """An unchanged transcript is not parsed again; appended rows continue from the offset."""
    rows = [_prompt('go', NOW), _assistant('Bash', {'command': 'ls'}, NOW + 10, 'c1'),
            _result('c1', NOW + 20)]
    records, cache_path = _collect(tmp_path, rows, sid='sess-cache')
    path = next(iter(json.loads(open(cache_path, encoding='utf-8').read())))
    state = json.loads(open(cache_path, encoding='utf-8').read())[path]
    assert state['v'] == TOOL_STATS_TIME_CACHE_V and state['offset'] > 0
    stamp = (state['mtime'], state['size'])
    # append: the new call counts, the old seconds do not double
    with open(path, 'a', encoding='utf-8') as out:
        out.write(json.dumps(_assistant('Bash', {'command': 'pytest -q'}, NOW + 30, 'c2')) + '\n')
        out.write(json.dumps(_result('c2', NOW + 90)) + '\n')
    os.utime(path, stamp)      # same mtime on purpose: size moved, the cache must re-stat it
    records = tool_stats_time_collect(since=0.0, cache_path=cache_path,
                                      index={'sess-cache': path})
    tot = _totals(records)
    assert tot[TOOL_STATS_TIME_ORDER.index('tests')] == 60.0
    assert tot[TOOL_STATS_TIME_ORDER.index('shell')] == 10.0


def test_buckets_per_day_project_and_hour(tmp_path):
    """The section buckets: additive hours per category, the hour profile, the ops item map."""
    rows = [_prompt('go', NOW),
            _assistant('Bash', {'command': 'pytest -q src/x_test.py'}, NOW + 60, 'c1'),
            _result('c1', NOW + 4260),
            _assistant('Bash', {'command': 'git push'}, NOW + 4300, 'c2'),
            _result('c2', NOW + 4420)]
    records, _ = _collect(tmp_path, rows, sid='sess-bucket')
    data, items = {}, {}
    tool_stats_time_buckets(records, data, items)
    day = time.strftime('%Y-%m-%d', time.localtime(NOW))
    # A transcript that names no folder at all is nobody's project: the one leftover bucket (20.12,
    # the project rule of the selector card) — its hours still count inside "All projects".
    bucket = data[day]['Other'] if 'Other' in data.get(day, {}) else None
    assert bucket, data.keys()
    assert abs(bucket['hr_tests'] - 4200.0 / 3600.0) < 0.01
    assert abs(bucket['hr_land'] - 120.0 / 3600.0) < 0.01
    assert abs(bucket['hr_total'] - 4420.0 / 3600.0) < 0.02
    assert 'hr_human' not in bucket      # a zero category is not embedded at all
    assert abs(bucket['hr_active'] - bucket['hr_total']) < 0.002
    assert bucket['sessions'] == ['sess-bucket']
    # the hour profile is keyed by the hour of the gap's START, its columns by the category order
    assert set(bucket['profile']) <= {f'{h:02d}' for h in range(24)}
    row = bucket['profile'][time.strftime('%H', time.localtime(NOW))]
    assert len(row) == len(TOOL_STATS_TIME_ORDER)
    # the ops table: one row per operation with its seconds and readable meta
    assert len(items['ops']) == 2
    land = next(meta for meta in items['ops'].values() if meta['cat_id'] == 'land')
    assert land['project'] == 'Other' and land['head'] == 'git push'
    assert 'when' in land and 'head' in land
    assert sorted(row[0] for row in data[day]['Other']['ops'].values()) == [120.0, 4200.0]
    # the duration lists feed the median tiles
    assert sorted(bucket['tool_durs']) == ['land', 'tests']


def test_project_resolves_from_the_transcript_cwd(tmp_path):
    """The session's project is the cwd resolved to its main repo, like every other section."""
    root = tmp_path / 'proj'
    root.mkdir()
    (root / '.git').mkdir()
    (root / '.clacoto' / 'tools').mkdir(parents=True)
    rows = [_prompt('go', NOW), _assistant('Bash', {'command': 'ls'}, NOW + 5, 'c1'),
            _result('c1', NOW + 15)]
    for row in rows:
        row['cwd'] = str(root)
    records, _ = _collect(tmp_path, rows, sid='sess-proj', project_root=str(tmp_path))
    assert records['sess-proj']['project'] == 'proj'
    data, items = {}, {}
    tool_stats_time_buckets(records, data, items)
    assert 'proj' in {p for day in data.values() for p in day}


def test_show_queries_hides_the_command_head(tmp_path):
    """The shareable page: a command head reduces to its top words."""
    rows = [_prompt('go', NOW),
            _assistant('Bash', {'command': 'pytest tests/test_rendering_pipeline.py'}, NOW + 5, 'c1'),
            _result('c1', NOW + 405)]
    records, _ = _collect(tmp_path, rows, sid='sess-privacy')
    data, items = {}, {}
    tool_stats_time_buckets(records, data, items, show_queries=False)
    head = next(iter(items['ops'].values()))['head']
    assert 'test_rendering_pipeline' not in head and 'pytest' in head


def test_no_prompt_or_answer_text_leaves_the_collector(tmp_path):
    """Privacy: the model carries categories, seconds and heads — never a conversation."""
    rows = [_prompt('the plan is to leak this sentence', NOW),
            _assistant('Bash', {'command': 'ls'}, NOW + 5, 'c1'),
            _result('c1', NOW + 15, text='the file listing body'),
            {'type': 'assistant', 'timestamp': _ts(NOW + 20), 'isSidechain': False,
             'message': {'content': [{'type': 'text', 'text': 'a secret answer'}]}}]
    records, _ = _collect(tmp_path, rows, sid='sess-quiet')
    blob = json.dumps(records)
    for leak in ('the plan is to leak', 'a secret answer', 'the file listing body'):
        assert leak not in blob
    data, items = {}, {}
    tool_stats_time_buckets(records, data, items)
    assert 'the plan is to leak' not in json.dumps({'d': data, 'i': items})


def test_collect_is_failure_soft(tmp_path):
    """A transcript that vanishes mid-read and a broken line never raise."""
    root = tmp_path / 'projects' / '-gone'
    root.mkdir(parents=True)
    path = root / 'gone.jsonl'
    path.write_text('{broken json\n' + json.dumps(_prompt('go', NOW)) + '\n', encoding='utf-8')
    records = tool_stats_time_collect(since=0.0, cache_path=str(tmp_path / 'c.json'),
                                      index={'gone': str(path)})
    assert records == {} or 'gone' in records          # either way: no exception


# ── the fixtures below, so every public test stands above the private helpers ────────────────


def test_project_uses_the_majority_cwd_not_the_first_row(tmp_path):
    """B1: a session that starts in repo A and lives in repo B counts under B."""
    a = tmp_path / 'proj-a'; a.mkdir(); (a / '.git').mkdir()
    (a / '.clacoto' / 'tools').mkdir(parents=True)
    b = tmp_path / 'proj-b'; b.mkdir(); (b / '.git').mkdir()
    (b / '.clacoto' / 'tools').mkdir(parents=True)
    rows = [_prompt('go', NOW), _assistant('Bash', {'command': 'ls'}, NOW + 5, 'c1'),
            _result('c1', NOW + 15)]
    rows[0]['cwd'] = str(a)                       # the first row is the poor witness
    for row in rows[1:]:
        row['cwd'] = str(b)
    records, cache = _collect(tmp_path, rows, sid='sess-majority', project_root=str(tmp_path))
    assert records['sess-majority']['project'] == 'proj-b'
    # B2: a cached raw label is re-resolved through the CURRENT bucket rule on the next read
    raw = json.loads(open(cache, encoding='utf-8').read())
    one = next(iter(raw.values()))
    one['project'] = 'Legacy (old core)'
    open(cache, 'w', encoding='utf-8').write(json.dumps(raw))
    records, _ = _collect(tmp_path, rows, sid='sess-majority', project_root=str(tmp_path),
                          cache='cache.json')
    assert records['sess-majority']['project'] == 'proj-b'
    assert TOOL_STATS_TIME_CACHE_V == 13


def test_heads_map_and_the_watcher_loop_stay_apart(tmp_path):
    """Model 31: the top command heads name the culprit; a 7 h polling session is a loop."""
    root = tmp_path / 'proj'; root.mkdir(); (root / '.git').mkdir()
    (root / '.clacoto' / 'tools').mkdir(parents=True)
    # a lead session: a 120 s pytest call (tests, head pytest)
    lead = [_prompt('go', NOW), _assistant('Bash', {'command': 'pytest -q'}, NOW + 10, 'c1'),
            _result('c1', NOW + 130)]
    for row in lead:
        row['cwd'] = str(root)
    records, _ = _collect(tmp_path, lead, sid='sess-lead', project_root=str(tmp_path))
    data, items = {}, {}
    tool_stats_time_buckets(records, data, items)
    day = time.strftime('%Y-%m-%d', time.localtime(NOW))
    b = data[day]['proj']
    assert b['hr_tests'] > 0 and b['hr_total'] > 0
    heads = b['heads']
    assert any(k.startswith('tests|pytest') and row[0] >= 100 for k, row in heads.items())
    assert items['heads'][next(k for k in heads if k.startswith('tests|pytest'))]['cat_id'] == 'tests'
    # a 7 h polling session: counted >= 6 h and poll share >= 70 % → background loop
    loop = [_prompt('watch', NOW), _assistant('Bash', {'command': 'sleep 30'}, NOW + 10, 'c9'),
            _result('c9', NOW + 7 * 3600 + 10)]
    for row in loop:
        row['cwd'] = str(root)
    records2, _ = _collect(tmp_path, loop, sid='sess-loop', project_root=str(tmp_path),
                           cache='loop.json')
    data2, items2 = {}, {}
    tool_stats_time_buckets(records2, data2, items2)
    bl = data2[day]['proj']
    assert bl['hr_loop'] >= 6.9 and bl['loops'] == 1
    assert not bl.get('hr_poll') and 'sess-loop' not in (bl.get('sessions') or [])
    assert 'sess-loop' in items2['loops_map']
    # the loop's hours also ride the hour buckets beside the day bucket (rolling 24 h)
    hour_loop = [b for k, by in data2.items() if 'T' in k for b in by.values()]
    assert hour_loop and all('loops_map' in b for b in hour_loop)
    assert sum(b['hr_loop'] for b in hour_loop) == pytest.approx(bl['hr_loop'], abs=0.01)
    # the lead metrics exclude the loop when both sessions are in one model
    records.update(records2)
    data3, items3 = {}, {}
    tool_stats_time_buckets(records, data3, items3)
    assert abs(data3[day]['proj']['hr_total'] - b['hr_total']) < 0.001

def _cls(command: str) -> str:
    """Classify a Bash command exactly as the collector does: over the prefix-stripped head."""
    return tool_stats_time_classify('Bash', tool_stats_time_cls_head({'command': command}))


def _ts(moment):
    """An epoch as the transcript writes it (ISO in UTC, milliseconds)."""
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(moment)) + '.000Z'


def _assistant(tool, args=None, moment=0.0, call_id='c1', background=False, name=None):
    """One assistant row with a single tool_use block."""
    tool = name or tool
    args = dict(args or {})
    if background:
        args['run_in_background'] = True
    return {'type': 'assistant', 'timestamp': _ts(moment), 'isSidechain': False,
            'message': {'content': [{'type': 'tool_use', 'id': call_id, 'name': tool,
                                     'input': args}]}}


def _result(call_id='c1', moment=0.0, text='ok'):
    """One user row carrying the tool_result that closes `call_id`."""
    return {'type': 'user', 'timestamp': _ts(moment), 'isSidechain': False,
            'message': {'content': [{'type': 'tool_result', 'tool_use_id': call_id,
                                     'content': text}]}}


def _text(moment=0.0):
    """An assistant row with no tool call: the turn ends here."""
    return {'type': 'assistant', 'timestamp': _ts(moment), 'isSidechain': False,
            'message': {'content': [{'type': 'text', 'text': 'done for now'}]}}


def _prompt(text, moment=0.0, origin='human', source='typed'):
    """A real human prompt row."""
    row = {'type': 'user', 'timestamp': _ts(moment), 'isSidechain': False,
           'message': {'content': text}}
    if origin:
        row['turnOrigin'] = origin
    if source:
        row['promptSource'] = source
    return row

def _collect(tmp_path, rows, sid='sess-a', cache='cache.json', project_root='', runs=None):
    """Run the collector over one synthetic transcript; returns (records, cache path)."""
    root = tmp_path / 'projects' / ('-' + sid)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f'{sid}.jsonl'
    with open(path, 'w', encoding='utf-8') as out:
        for row in rows:
            out.write(json.dumps(row) + '\n')
    cache_path = str(tmp_path / cache)
    records = tool_stats_time_collect(since=0.0, cache_path=cache_path, root=project_root,
                                      index={sid: str(path)},
                                      test_runs={sid: runs} if runs else None)
    return records, cache_path


def _totals(records):
    tot = [0.0] * TOOL_STATS_TIME_COLS
    for info in records.values():
        for row in info['rows'].values():
            for i, value in enumerate(row):
                tot[i] += float(value or 0)
    return tot


# ── model 32: majority cwd, re-resolved cache, heads, watcher loops ───────────────────────────
