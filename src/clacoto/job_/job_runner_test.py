"""Tests for running a job: answer forms, failures, timeout group kill, output tail and events.

Search: job runner tests, job last line JSON, job timeout kills child, job huge output limit,
job clean environment, job failure event once, job works again, job last 50 runs.
"""
import json
import os
import stat
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.job_.job_runner import (JOB_OUTPUT_MAX_BYTES, job_runner_apply_result,
                                     job_runner_apply_script_events, job_runner_env_clean, job_runner_execute,
                                     job_runner_parse_answer)
from clacoto.job_.job_schedule import (job_schedule_after_due, job_schedule_next,
                                       job_schedule_parse)
from clacoto.job_.job_store import (job_store_read, job_store_subject,
                                    job_store_trouble_is_open, job_store_update)
from clacoto.job_.job_validate import (job_validate_command, job_validate_definition,
                                       job_validate_name)


def test_schedule_parses_three_forms_and_refuses_bad_ones():
    """Checks schedule parses three forms and refuses bad ones."""
    assert job_schedule_parse('') is None and job_schedule_parse(None) is None
    assert job_schedule_parse('every 5 min')['seconds'] == 300
    assert job_schedule_parse('every 2 h')['seconds'] == 7200
    daily = job_schedule_parse('daily 05:00')
    assert daily['kind'] == 'daily' and daily['hour'] == 5 and daily['minute'] == 0
    for bad in ('every 0 min', 'every 1441 min', 'every 0 h', 'every 25 h',
                'daily 24:00', 'daily 05:60', 'weekly 1', 5):
        try:
            job_schedule_parse(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)
    assert job_schedule_next('every 5 min', 100.0) == 400.0
    assert job_schedule_next('', 100.0) is None
    # Missed slots collapse into once and stay on the grid.
    assert job_schedule_after_due('every 5 min', 100.0, 1000.0) == 1300.0
    assert job_schedule_after_due('daily 05:00', 100.0, 1000.0) > 1000.0


def test_definition_refuses_bad_fields_and_accepts_one_owned_executable(tmp_path, monkeypatch):
    """Checks definition refuses bad fields and accepts one owned executable."""
    good = _script(tmp_path / 'job.sh', '#!/bin/sh\necho ok\n')
    fields = job_validate_definition({'name': 'j1', 'title': 'A job',
                                      'command': [good, 'arg'], 'timeout': 5}, 'owner')
    assert fields['name'] == 'j1' and fields['schedule'] == ''
    for bad in ('', '.dot', 'a/b', 'has space', 'x' * 65, None):
        try:
            job_validate_name(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)
    bad_commands = [
        ['relative.sh'],
        [str(tmp_path / 'missing')],
        [str(tmp_path / 'job.sh'), ''],
        [good] * 65,
        'not a list',
        [],
    ]
    for command in bad_commands:
        try:
            job_validate_command(command)
        except ValueError:
            pass
        else:
            raise AssertionError(command)
    world = _script(tmp_path / 'world.sh', '#!/bin/sh\n')
    os.chmod(world, 0o707)
    for command in ([world], [str(tmp_path)]):
        try:
            job_validate_command(command)
        except ValueError:
            pass
        else:
            raise AssertionError(command)
    plain = _script(tmp_path / 'plain.sh', '#!/bin/sh\n')
    os.chmod(plain, 0o600)
    try:
        job_validate_command([plain])
    except ValueError:
        pass
    else:
        raise AssertionError('not executable accepted')
    from clacoto.job_ import job_validate as validate_module
    root = SimpleNamespace(st_mode=stat.S_IFREG | 0o755, st_uid=0)
    fake_os = SimpleNamespace(path=os.path, X_OK=os.X_OK, stat=lambda path: root,
                              access=lambda path, mode: True, getuid=lambda: 1000)
    monkeypatch.setattr(validate_module, 'os', fake_os)
    assert job_validate_command(['/bin/sh']) == ['/bin/sh']
    root_group_writable = SimpleNamespace(st_mode=stat.S_IFREG | 0o775, st_uid=0, st_gid=0)
    fake_os.stat = lambda path: root_group_writable
    try:
        job_validate_command(['/bin/sh'])
    except ValueError:
        pass
    else:
        raise AssertionError('root group-writable executable accepted')
    for body in (
        {'name': 'j', 'title': '', 'command': [good], 'timeout': 5},
        {'name': 'j', 'title': 't', 'command': [good], 'timeout': 0},
        {'name': 'j', 'title': 't', 'command': [good], 'timeout': 3601},
        {'name': 'j', 'title': 't', 'command': [good], 'timeout': True},
        {'name': 'j', 'title': 't', 'command': [good], 'timeout': 5, 'extra': 1},
        {'name': 'j', 'title': 't', 'command': [good]},
        {'name': 'j', 'title': 't', 'command': [good], 'timeout': 5, 'schedule': 'bad'},
    ):
        try:
            job_validate_definition(body, 'owner')
        except ValueError as bad:
            assert str(bad)
        else:
            raise AssertionError(body)


def test_a_group_writable_command_is_taken_only_from_the_users_own_group(tmp_path, monkeypatch):
    """A file writable for a group is safe while its owner is alone in that group."""
    from clacoto.job_ import job_validate as validate_module
    command = [_script(tmp_path / 'job.sh', '#!/bin/sh\n')]
    os.chmod(command[0], 0o775)
    gid = os.stat(command[0]).st_gid
    me = SimpleNamespace(pw_name='me', pw_uid=os.getuid(), pw_gid=gid)
    other = SimpleNamespace(pw_name='other', pw_uid=os.getuid() + 1, pw_gid=gid)
    cases = (([], [me], gid, True), (['me'], [me], gid, True), (['other'], [me], gid, False),
             ([], [me, other], gid, False), ([], [me], gid + 1, False))
    for members, users, first_group, accepted in cases:
        user = SimpleNamespace(pw_name='me', pw_uid=os.getuid(), pw_gid=first_group)
        monkeypatch.setattr(validate_module, 'pwd', SimpleNamespace(
            getpwuid=lambda uid, user=user: user, getpwall=lambda users=users: users))
        monkeypatch.setattr(validate_module, 'grp', SimpleNamespace(
            getgrgid=lambda one, members=members: SimpleNamespace(gr_mem=members)))
        try:
            answer = job_validate_command(command) == command
        except ValueError:
            answer = False
        assert answer is accepted, (members, users, first_group)


def test_answer_is_the_last_line_and_all_bad_answers_fail(tmp_path):
    """Checks answer is the last line and all bad answers fail."""
    good = job_runner_parse_answer(b'noise\n{"status":"ok","summary":"done","events":[]}\n  \n\n')
    assert good['status'] == 'ok' and good['summary'] == 'done'
    for output in (b'', b'\n  \n', b'not json', b'[]', b'{"status":"weird"}',
                   b'{"status":"ok","summary":5}', b'{"status":"ok","events":{}}',
                   b'{"status":"ok","events":[1]}'):
        try:
            job_runner_parse_answer(output)
        except ValueError:
            pass
        else:
            raise AssertionError(output)
    script = _script(tmp_path / 'status.sh',
                     '#!/bin/sh\necho \'{"status":"nothing","summary":"quiet","events":[]}\'\n')
    got = job_runner_execute(_job([script]))
    assert got['status'] == 'nothing' and got['summary'] == 'quiet'
    script = _script(tmp_path / 'silent.sh', '#!/bin/sh\nexit 0\n')
    got = job_runner_execute(_job([script]))
    assert got['status'] == 'failed' and 'no answer' in got['summary']
    script = _script(tmp_path / 'noisy.sh',
                     '#!/bin/sh\necho \'{"status":"ok","summary":"fine","events":[]}\'\nexit 2\n')
    got = job_runner_execute(_job([script]))
    assert got['status'] == 'failed' and 'exit code 2' in got['summary']
    script = _script(tmp_path / 'badjson.sh', '#!/bin/sh\necho nope\n')
    assert job_runner_execute(_job([script]))['status'] == 'failed'
    script = _script(tmp_path / 'failed.sh',
                     '#!/bin/sh\necho \'{"status":"failed","summary":"boom","events":[]}\'\n')
    got = job_runner_execute(_job([script]))
    assert got['status'] == 'failed' and got['summary'] == 'boom'
    script = _script(tmp_path / 'warned-good.sh',
                     '#!/bin/sh\necho \'{"status":"ok","summary":"fine","events":[]}\'\n'
                     'echo a warning on stderr >&2\n')
    got = job_runner_execute(_job([script]))
    assert got['status'] == 'ok' and got['summary'] == 'fine'
    script = _script(tmp_path / 'stderr-fail.sh',
                     '#!/bin/sh\necho first >&2\necho last warning >&2\nexit 3\n')
    got = job_runner_execute(_job([script]))
    assert got['status'] == 'failed' and 'exit code 3' in got['summary']
    assert 'last warning' in got['summary'] and 'first' not in got['summary']


def test_timeout_kills_the_whole_process_group_and_output_is_bounded(tmp_path):
    """Checks timeout kills the whole process group and output is bounded."""
    marker = tmp_path / 'child-alive'
    script = _script(
        tmp_path / 'fork.sh',
        '#!/bin/sh\n' f'(sleep 10; touch {marker}) &\n' 'sleep 10\n')
    got = job_runner_execute(_job([script], timeout=1))
    assert got['status'] == 'failed' and got['timed_out'] and 'timed out' in got['summary']
    import time
    time.sleep(1.2)
    assert not marker.exists(), 'the forked child survived the timeout'
    big = _script(
        tmp_path / 'big.sh',
        '#!/bin/sh\n' 'i=0\n' 'while [ $i -lt 5000 ]; do echo "line-$i-padding-padding"; i=$((i+1)); done\n'
        'echo \'{"status":"ok","summary":"last wins","events":[]}\'\n')
    got = job_runner_execute(_job([big], timeout=20))
    assert got['status'] == 'ok' and got['summary'] == 'last wins'
    assert JOB_OUTPUT_MAX_BYTES <= 256 * 1024
    tail = _script(tmp_path / 'depth.sh',
                   '#!/bin/sh\n' 'python3 -c "print(\'x\'*2000000)"\n'
                   'echo \'{"status":"ok","summary":"still last","events":[]}\'\n')
    got = job_runner_execute(_job([tail], timeout=20))
    assert got['status'] == 'ok' and got['summary'] == 'still last'


def test_child_environment_has_no_tokens_and_priority_is_lower(tmp_path, monkeypatch):
    """Checks child environment has no tokens and priority is lower."""
    monkeypatch.setenv('CLACOTO_API_TOKEN', 'secret-token')
    monkeypatch.setenv('MY_SECRET', 'secret-value')
    seen = tmp_path / 'seen.json'
    script = _script(
        tmp_path / 'env.py',
        '#!/usr/bin/env python3\n'
        'import json, os, sys\n'
        f'open({str(seen)!r}, "w").write(json.dumps({{"env": dict(os.environ), '
        '"nice": os.getpriority(os.PRIO_PROCESS, 0), "cwd": os.getcwd()}))\n'
        'print(json.dumps({"status": "ok", "summary": "seen", "events": []}))\n')
    got = job_runner_execute(_job([script]))
    assert got['status'] == 'ok'
    data = json.loads(seen.read_text())
    assert 'CLACOTO_API_TOKEN' not in data['env'] and 'MY_SECRET' not in data['env']
    assert data['env'].get('HOME') == os.environ.get('HOME')
    assert data['cwd'] == os.path.realpath(os.environ.get('HOME'))
    assert 'PATH' in data['env']
    assert data['nice'] > os.getpriority(os.PRIO_PROCESS, 0)
    assert 'CLACOTO_API_TOKEN' not in job_runner_env_clean()


def test_runs_keep_last_50_and_failure_event_repeats_only_once_then_works_again(tmp_path):
    """Checks runs keep last 50 and failure event repeats only once then works again."""
    path = _store_job(tmp_path, _job(['/bin/sh']))
    journal = tmp_path / 'events.jsonl'
    bad = job_runner_execute(_job([_script(tmp_path / 'bad.sh', '#!/bin/sh\nexit 4\n')]))
    first = job_runner_apply_result('owner', 'j', bad, journal_path=str(journal), now=200.0,
                             store_path=path)
    assert first['stored'] and not first['duplicate_failure']
    assert len(clacoto_journal_load(str(journal), kind='event.note')) == 1
    second = job_runner_apply_result('owner', 'j', bad, journal_path=str(journal), now=201.0,
                              store_path=path)
    assert second['duplicate_failure'] and second['event_ids'] == []
    assert len(clacoto_journal_load(str(journal), kind='event.note')) == 1
    other = job_runner_execute(_job([_script(tmp_path / 'other.sh', '#!/bin/sh\nexit 5\n')]))
    third = job_runner_apply_result('owner', 'j', other, journal_path=str(journal), now=202.0,
                             store_path=path)
    assert third['event_ids'] and not third['duplicate_failure'], (third, other, job_store_read(path))
    assert len(clacoto_journal_load(str(journal), kind='event.note')) == 2
    good = job_runner_execute(_job([_script(tmp_path / 'good.sh',
                                     '#!/bin/sh\necho \'{"status":"ok","summary":"fine","events":[]}\'\n')]))
    fourth = job_runner_apply_result('owner', 'j', good, journal_path=str(journal), now=203.0,
                              store_path=path)
    assert fourth['recovered'] and fourth['event_ids']
    rows = clacoto_journal_load(str(journal), kind='event.note')
    assert 'works again' in rows[-1]['payload']['title']
    assert rows[-1]['payload']['subject'] == job_store_subject('owner', 'j')
    assert rows[-1]['payload']['closes'] is True and rows[-1]['payload']['level'] == 'info'
    assert all(one['payload'].get('subject') == job_store_subject('owner', 'j') for one in rows)
    assert 'closes' not in rows[0]['payload']
    assert len(rows) == 3
    # Working again then failing again opens a new failure row under the same subject.
    base = max(bad['start'], other['start'], good['start']) + 10
    fifth = job_runner_apply_result('owner', 'j', dict(bad, start=base),
                                    journal_path=str(journal), now=base, store_path=path)
    assert fifth['event_ids'] and not fifth['recovered']
    rows = clacoto_journal_load(str(journal), kind='event.note')
    assert rows[-1]['payload']['level'] == 'bad'
    assert rows[-1]['payload']['subject'] == job_store_subject('owner', 'j')
    assert 'closes' not in rows[-1]['payload']
    sixth = job_runner_apply_result('owner', 'j', dict(good, start=base + 1),
                                    journal_path=str(journal), now=base + 1, store_path=path)
    assert sixth['recovered'] and sixth['event_ids']
    rows = clacoto_journal_load(str(journal), kind='event.note')
    assert rows[-1]['payload']['closes'] is True and len(rows) == 5
    for index in range(55):
        job_runner_apply_result('owner', 'j', good, journal_path=str(journal),
                         now=300.0 + index, store_path=path)
    stored = job_store_read(path)['owner']['j']
    assert len(stored['runs']) == 50
    assert stored['runs'][-1]['status'] == 'ok'
    assert stored['runs'][-1]['start'] == good['start']


def test_a_good_run_with_nothing_open_writes_no_closing_event(tmp_path):
    """No failure, no refused registration: a good run writes no closing event."""
    path = _store_job(tmp_path, _job(['/bin/sh']))
    journal = tmp_path / 'events.jsonl'
    good = job_runner_execute(_job([_script(tmp_path / 'good.sh',
                                     '#!/bin/sh\necho \'{"status":"ok","summary":"fine","events":[]}\'\n')]))
    result = job_runner_apply_result('owner', 'j', good, journal_path=str(journal), now=200.0,
                                     store_path=path)
    assert result['stored'] and not result['recovered'] and result['event_ids'] == []
    assert clacoto_journal_load(str(journal), kind='event.note') == []


def test_a_legacy_failing_job_closes_with_the_subject_and_closing_flag(tmp_path):
    """A failing job from before the trouble registry still writes one closing event."""
    job = _job(['/bin/sh'])
    job['failing'] = True
    job['last_failure'] = 'old failure'
    path = _store_job(tmp_path, job)
    journal = tmp_path / 'events.jsonl'
    good = {'start': 200.0, 'seconds': 0.1, 'status': 'nothing', 'summary': 'nothing to do'}
    result = job_runner_apply_result('owner', 'j', good, journal_path=str(journal), now=200.0,
                                     store_path=path)
    assert result['recovered'] and result['event_ids']
    row = clacoto_journal_load(str(journal), kind='event.note')[-1]['payload']
    assert row['subject'] == job_store_subject('owner', 'j') and row['closes'] is True
    assert job_store_read(path)['owner']['j']['failing'] is False


def test_two_job_subjects_do_not_mix_when_one_works_again(tmp_path):
    """Closing one subject leaves the other subject open."""
    path = _store_job(tmp_path, _job(['/bin/sh']), owner='a')
    job_b = dict(_job(['/bin/sh']), owner='b')
    def add_b(records):
        records.setdefault('b', {})['j'] = job_b
        return True, True
    job_store_update(add_b, path)
    journal = tmp_path / 'events.jsonl'
    bad = {'start': 100.0, 'seconds': 0.1, 'status': 'failed', 'summary': 'boom',
           'failure_key': 'boom'}
    good = {'start': 200.0, 'seconds': 0.1, 'status': 'ok', 'summary': 'fine'}
    for owner in ('a', 'b'):
        job_runner_apply_result(owner, 'j', bad, journal_path=str(journal), now=100.0,
                                store_path=path)
    assert job_store_trouble_is_open('a', 'j', store_path=path)
    assert job_store_trouble_is_open('b', 'j', store_path=path)
    first = job_runner_apply_result('a', 'j', good, journal_path=str(journal), now=200.0,
                                    store_path=path)
    assert first['recovered']
    rows = clacoto_journal_load(str(journal), kind='event.note')
    closing = [row['payload'] for row in rows if row['payload'].get('closes')]
    assert [row['subject'] for row in closing] == [job_store_subject('a', 'j')]
    assert job_store_trouble_is_open('a', 'j', store_path=path) is False
    assert job_store_trouble_is_open('b', 'j', store_path=path) is True
    second = job_runner_apply_result('b', 'j', good, journal_path=str(journal), now=201.0,
                                     store_path=path)
    assert second['recovered']
    rows = clacoto_journal_load(str(journal), kind='event.note')
    closing = [row['payload'] for row in rows if row['payload'].get('closes')]
    assert [row['subject'] for row in closing] == [job_store_subject('a', 'j'), job_store_subject('b', 'j')]


def test_two_fast_closing_runs_write_one_closing_event(tmp_path):
    """Two runs that finish at once write one closing event, not two."""
    path = _store_job(tmp_path, _job(['/bin/sh']))
    journal = tmp_path / 'events.jsonl'
    bad = {'start': 100.0, 'seconds': 0.1, 'status': 'failed', 'summary': 'boom',
           'failure_key': 'boom'}
    good = {'start': 200.0, 'seconds': 0.1, 'status': 'ok', 'summary': 'fine'}
    job_runner_apply_result('owner', 'j', bad, journal_path=str(journal), now=100.0,
                            store_path=path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda _: job_runner_apply_result('owner', 'j', good,
                                              journal_path=str(journal), now=200.0,
                                              store_path=path),
            range(2)))
    rows = clacoto_journal_load(str(journal), kind='event.note')
    closing = [row for row in rows if row['payload'].get('closes')]
    assert len(closing) == 1
    assert all(one['stored'] for one in results)
    assert sum(1 for one in results if one['recovered']) == 1
    assert len(job_store_read(path)['owner']['j']['runs']) == 3


def test_script_events_are_capped_at_20_and_carry_the_owner(tmp_path):
    """Checks script events are capped at 20 and carry the owner."""
    journal = tmp_path / 'events.jsonl'
    events = [{'area': 'Files', 'level': 'info', 'title': f'event {index}',
               'detail': '', 'project': '', 't': 10.0 + index} for index in range(25)]
    result = {'start': 10.0, 'status': 'ok', 'events': events, 'timed_out': False}
    ids = job_runner_apply_script_events('owner', result, journal_path=str(journal), now=100.0)
    assert len(ids) == 20
    rows = clacoto_journal_load(str(journal), kind='event.note')
    assert len(rows) == 20 and all(row['payload']['source'] == 'owner' for row in rows)


def _script(path: Path, text: str) -> str:
    path.write_text(text, encoding='utf-8')
    path.chmod(0o700)
    return str(path)


def _job(command, timeout=5):
    return {'command': command, 'timeout': timeout, 'name': 'j', 'owner': 'owner',
            'title': 'Job', 'schedule': '', 'created': 1.0, 'updated': 1.0,
            'next_due': None, 'runs': [], 'failing': False, 'last_failure': '',
            'last_start': None, 'last_status': ''}


def _store_job(tmp_path, job, owner='owner'):
    path = str(tmp_path / 'jobs.json')
    job = dict(job, owner=owner)
    job.setdefault('created', 1.0)
    job.setdefault('updated', 1.0)
    job.setdefault('next_due', None)
    job.setdefault('runs', [])
    job.setdefault('failing', False)
    job.setdefault('last_failure', '')
    job.setdefault('last_start', None)
    job.setdefault('last_status', '')
    job.setdefault('name', 'j')
    job.setdefault('title', 'Job')
    job.setdefault('schedule', '')

    def change(records):
        records.setdefault(owner, {})[job['name']] = job
        return True, True

    job_store_update(change, path)
    return path
