"""The machine read: facts synced from a fake `journalctl` into the journal once.

Search: events section tests, fake journalctl machine events, OOM kill parse, service failure
parse, machine sync cursor, deterministic event key, machine journal read.
"""
import json

import pytest

from clacoto.api_.api_server import api_server_open
from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.event_.event_machine import (
    EVENT_MACHINE_MESSAGE_UNIT_FAILED, EVENT_MACHINE_MESSAGE_UNIT_RESTART_SCHEDULED,
    event_machine_installed_units, event_machine_sync)
from clacoto.event_.event_page import event_page_collect
from clacoto.token_.token_filter import TOKEN_FILTER_RATE
from clacoto.tool_.tool_stats_base import (TOOL_STATS_HOST_BUCKET, TOOL_STATS_LAYER_BUCKET,
                                           TOOL_STATS_OTHER_BUCKET)


import threading

import pytest as _pytest


def test_kernel_oom_kill_names_the_process_pid_limit_and_unit(tmp_path):
    """A real group OOM kill line: the task, its pid, `group` limit and the last part of
    `oom_memcg` (the unit that was killed). The other OOM lines of the same kill do not
    produce a second event; the section reads the written row from the journal."""
    kernel = [
        _entry(1_700_000_000.0,
               'oom-kill:constraint=CONSTRAINT_MEMCG,nodemask=(null),cpuset=user.slice,'
               'mems_allowed=0,oom_memcg=/user.slice/user-1000.slice/user@1000.service/'
               'app.slice/clacoto-tests-374844-1798156391510477931.scope,'
               'task_memcg=/user.slice/user-1000.slice/user@1000.service/app.slice/'
               'clacoto-tests-374844-1798156391510477931.scope,task=chrome,pid=420872,uid=1000'),
        _entry(1_700_000_001.0,
               'Memory cgroup out of memory: Killed process 420872 (chrome) '
               'total-vm:1518924900kB, anon-rss:272812kB'),
        _entry(1_700_000_002.0, 'chrome invoked oom-killer: gfp_mask=0x100cca, order=0'),
    ]
    found = _sync(tmp_path, kernel, [])
    assert len(found) == 1
    row = found[0]
    assert (row['t'], row['kind'], row['project']) == (
        1_700_000_000.0, 'machine.oom', TOOL_STATS_LAYER_BUCKET)
    assert _payload(row) == {'name': 'chrome', 'pid': 420872, 'limit': 'group',
                             'unit': 'clacoto-tests-374844-1798156391510477931.scope'}
    assert row['payload']['key']
    data, items = _section(tmp_path)
    (item,) = items['events'].values()
    assert item['title'] == 'chrome was killed: a test run reached the memory limit'
    assert item['level'] == 'bad' and item['project'] == TOOL_STATS_LAYER_BUCKET
    assert item['detail'] == ('pid 420872, unit '
                              'clacoto-tests-374844-1798156391510477931.scope')
    day = next(iter(data))
    assert data[day][TOOL_STATS_LAYER_BUCKET]['area_Memory'] == 1


def test_kernel_oom_kill_any_other_constraint_is_the_whole_machine(tmp_path):
    """`CONSTRAINT_NONE` (and any other constraint) is the whole machine; no `oom_memcg`
    means no unit."""
    kernel = [_entry(1_700_000_000.0,
                     'oom-kill:constraint=CONSTRAINT_NONE,nodemask=(null),cpuset=/,'
                     'mems_allowed=0,global_oom,task_memcg=/,task=node,pid=55,uid=1000')]
    found = _sync(tmp_path, kernel, [])
    assert _payload(found[0]) == {'name': 'node', 'pid': 55, 'limit': 'machine', 'unit': ''}


def test_kernel_read_asks_journalctl_for_the_oom_lines_not_the_newest_lines(tmp_path):
    """The kernel read filters with `--grep` (the OOM kill and disk patterns), it does not
    ask for the newest N lines of everything."""
    calls = []
    _sync(tmp_path, [], [], calls)
    kernel = next(argv for argv in calls if '-k' in argv)
    assert any(one.startswith('--grep=') and 'oom-kill:' in one for one in kernel)
    assert '-n' not in kernel


def test_oom_cause_is_named_in_words_and_the_probe_is_info(tmp_path):
    """A test-run scope says "a test run" in the layer's bucket; a probe is a deliberate
    probe at info (no alarm); any other unit is named, bad; the machine itself is the machine."""
    kernel = [
        _entry(1_700_000_000.0,
               'oom-kill:constraint=CONSTRAINT_MEMCG,oom_memcg=/user.slice/user-1000.slice/'
               'user@1000.service/app.slice/clacoto-tests-1-2.scope,task=chrome,pid=1,uid=1000'),
        _entry(1_700_000_001.0,
               'oom-kill:constraint=CONSTRAINT_MEMCG,oom_memcg=/user.slice/user-1000.slice/'
               'user@1000.service/app.slice/clacoto-probe-oom.scope,task=python,pid=2,uid=1000'),
        _entry(1_700_000_002.0,
               'oom-kill:constraint=CONSTRAINT_MEMCG,oom_memcg=/user.slice/user-1000.slice/'
               'user@1000.service/app.slice/run-p99-i1.scope,task=node,pid=3,uid=1000'),
        _entry(1_700_000_003.0,
               'oom-kill:constraint=CONSTRAINT_NONE,nodemask=(null),cpuset=/,'
               'mems_allowed=0,global_oom,task_memcg=/,task=bash,pid=4,uid=1000'),
    ]
    _sync(tmp_path, kernel, [])
    _, items = _section(tmp_path)
    rows = sorted(items['events'].values(), key=lambda one: one['t'])
    assert [(one['title'], one['level'], one['project']) for one in rows] == [
        ('chrome was killed: a test run reached the memory limit', 'bad',
         TOOL_STATS_LAYER_BUCKET),
        ('python was killed: a deliberate probe reached the memory limit', 'info',
         TOOL_STATS_LAYER_BUCKET),
        ('node was killed: a command with a limit reached the memory limit', 'bad',
         TOOL_STATS_OTHER_BUCKET),
        ('bash was killed: the machine ran out of memory', 'bad', TOOL_STATS_HOST_BUCKET),
    ]


def test_kernel_disk_lines_become_disk_events(tmp_path):
    """`No space left on device` and an `EXT4-fs` error are disk events, never command lines."""
    kernel = [_entry(1_700_000_000.0, 'EXT4-fs (sda1): error: No space left on device'),
              _entry(1_700_000_001.0, 'EXT4-fs (nvme0n1p2): error: detected unmounting')]
    found = _sync(tmp_path, kernel, [])
    assert [_payload(one) for one in found] == [
        {'device': 'sda1', 'what': 'no space left'},
        {'device': 'nvme0n1p2', 'what': 'filesystem error'}]


def test_user_service_events_match_message_id_and_installed_unit(tmp_path):
    """A service line is matched by the systemd MESSAGE_ID ("unit failed" or "restart
    scheduled") and by USER_UNIT in the installed units; the English MESSAGE text does not
    matter, a foreign unit is skipped, and another message id is not a service event."""
    user = [
        _user_entry(1_700_000_000.0,
                    "clacoto-example.service: Failed with result 'exit-code'.",
                    'clacoto-example.service', EVENT_MACHINE_MESSAGE_UNIT_FAILED),
        _user_entry(1_700_000_001.0,
                    'clacoto-example.service: Scheduled restart job, restart counter is at 10.',
                    'clacoto-example.service', EVENT_MACHINE_MESSAGE_UNIT_RESTART_SCHEDULED),
        _user_entry(1_700_000_002.0, 'clacoto-example.service: Started',
                    'clacoto-example.service', '39f53479d3a045ac8e11786248231fbf'),
        _user_entry(1_700_000_003.0, "other.service: Failed with result 'exit-code'.",
                    'other.service', EVENT_MACHINE_MESSAGE_UNIT_FAILED),
        _user_entry(1_700_000_004.0, 'Failed to start clacoto-example.service.',
                    'clacoto-example.service', ''),
    ]
    found = _sync(tmp_path, [], user, units={'clacoto-example.service'})
    assert found[0]['project'] == TOOL_STATS_LAYER_BUCKET
    assert [(one['t'], _payload(one)) for one in found] == [
        (1_700_000_000.0, {'unit': 'clacoto-example.service', 'state': 'failed'}),
        (1_700_000_001.0, {'unit': 'clacoto-example.service', 'state': 'restart_scheduled'})]
    _, items = _section(tmp_path)
    rows = sorted(items['events'].values(), key=lambda one: one['t'])
    assert [(one['title'], one['level']) for one in rows] == [
        ('clacoto-example.service failed', 'bad'),
        ('clacoto-example.service: restart scheduled', 'info')]


def test_user_read_asks_journalctl_by_message_id_and_installed_units(tmp_path):
    """The user read filters by the two systemd message ids and by the installed units."""
    calls = []
    _sync(tmp_path, [], [], calls, units={'clacoto-example.service'})
    user = next(argv for argv in calls if '--user' in argv)
    assert f'MESSAGE_ID={EVENT_MACHINE_MESSAGE_UNIT_FAILED}' in user
    assert f'MESSAGE_ID={EVENT_MACHINE_MESSAGE_UNIT_RESTART_SCHEDULED}' in user
    assert 'USER_UNIT=clacoto-example.service' in user
    assert '-n' not in user


def test_installed_units_come_from_the_user_unit_directory(tmp_path, monkeypatch):
    """The installed unit files are what systemd has, even when the service record was
    declared by a plugin installed outside this Python environment."""
    config = tmp_path / 'config'
    unit_dir = config / 'systemd' / 'user'
    unit_dir.mkdir(parents=True)
    for name in ('clacoto-example.service', 'ds-watch.service'):
        (unit_dir / name).write_text('[Unit]\n', encoding='utf-8')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(config))
    assert {'clacoto-example.service', 'ds-watch.service'} <= event_machine_installed_units()


def test_the_cursor_is_the_end_of_the_interval_not_the_last_event(tmp_path):
    """The first read looks back 10 days; the stored cursor is the end of the read interval,
    and it is the next read's `--since` even when the last event was earlier."""
    calls = []
    kernel = [_entry(1_700_000_000.0,
                     'oom-kill:constraint=CONSTRAINT_NONE,nodemask=(null),cpuset=/,'
                     'mems_allowed=0,global_oom,task_memcg=/,task=node,pid=55,uid=1000')]
    _sync(tmp_path, kernel, [], calls, since=0.0)
    assert f'--since=@{int(1_700_000_100 - 10 * 24 * 3600)}' in calls[0]    # now - 10 days
    assert json.loads((tmp_path / 'cache.json').read_text()) == {
        'since': 1_700_000_100.0}                                       # the interval end
    calls.clear()
    _sync(tmp_path, [], [], calls, now=1_700_000_200.0, since=0.0)
    assert '--since=@1700000100' in calls[0]


def test_two_syncs_in_a_row_write_each_event_once_and_keep_the_section(tmp_path):
    """A second sync over the same lines finds the deterministic keys and writes nothing; the
    section still shows the events because it reads the journal."""
    kernel = [
        _entry(1_700_000_000.0,
               'oom-kill:constraint=CONSTRAINT_MEMCG,oom_memcg=/user.slice/user-1000.slice/'
               'user@1000.service/app.slice/clacoto-tests-1-2.scope,task=chrome,pid=1,uid=1000'),
        _entry(1_700_000_001.0,
               'oom-kill:constraint=CONSTRAINT_MEMCG,oom_memcg=/user.slice/user-1000.slice/'
               'user@1000.service/app.slice/run-p99-i1.scope,task=node,pid=3,uid=1000'),
        _entry(1_700_000_001.0,                                        # the same line twice
               'oom-kill:constraint=CONSTRAINT_MEMCG,oom_memcg=/user.slice/user-1000.slice/'
               'user@1000.service/app.slice/run-p99-i1.scope,task=node,pid=3,uid=1000'),
    ]
    first = _sync(tmp_path, kernel, [])
    assert len(first) == 2
    assert len(clacoto_journal_load(str(tmp_path / 'journal.jsonl'), kind='event.note')) == 2
    second = _sync(tmp_path, kernel, [], now=1_700_000_200.0)
    assert second == []
    assert len(clacoto_journal_load(str(tmp_path / 'journal.jsonl'), kind='event.note')) == 2
    assert json.loads((tmp_path / 'cache.json').read_text()) == {'since': 1_700_000_200.0}
    data, items = _section(tmp_path)
    assert len(items['events']) == 2
    day = next(iter(data))
    assert data[day][TOOL_STATS_LAYER_BUCKET]['area_Memory'] == 1
    assert data[day][TOOL_STATS_OTHER_BUCKET]['area_Memory'] == 1


def test_a_kill_between_the_write_and_the_cursor_loses_nothing_and_duplicates_nothing(
        tmp_path, monkeypatch):
    """A build killed after the journal write and before the cursor save leaves the row but
    no cursor; the next build finds its key, writes nothing and still saves the cursor."""
    import clacoto.event_.event_machine as events
    kernel = [_entry(1_700_000_000.0,
                     'oom-kill:constraint=CONSTRAINT_NONE,nodemask=(null),cpuset=/,'
                     'mems_allowed=0,global_oom,task_memcg=/,task=node,pid=55,uid=1000')]
    real_save = events._event_machine_cursor_save

    def crash(cache, since):
        raise RuntimeError('killed before the cursor')

    monkeypatch.setattr(events, '_event_machine_cursor_save', crash)
    with pytest.raises(RuntimeError):
        _sync(tmp_path, kernel, [])
    assert not (tmp_path / 'cache.json').exists()
    assert len(clacoto_journal_load(str(tmp_path / 'journal.jsonl'),
                                    kind='event.note')) == 1
    monkeypatch.setattr(events, '_event_machine_cursor_save', real_save)
    written = _sync(tmp_path, kernel, [], now=1_700_000_200.0)
    assert written == []
    assert len(clacoto_journal_load(str(tmp_path / 'journal.jsonl'),
                                    kind='event.note')) == 1
    assert json.loads((tmp_path / 'cache.json').read_text()) == {'since': 1_700_000_200.0}


def test_no_journalctl_is_silently_nothing(tmp_path):
    """A missing `journalctl` or a silent user bus yields no events, no error."""
    def run(argv, timeout=10):
        raise FileNotFoundError('journalctl')
    assert event_machine_sync(journal_path=str(tmp_path / 'journal.jsonl'),
                              cache_path=str(tmp_path / 'cache.json'), run=run,
                              now=1_700_000_100.0, since=1_700_000_000.0,
                              units=set()) == []


@_pytest.fixture(autouse=True)
def _machine_api(tmp_path, monkeypatch):
    """A temp HOME and an API service writing the temp journal, so sync events go through it."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    TOKEN_FILTER_RATE.clear()
    server = api_server_open(0, journal_path=str(tmp_path / 'journal.jsonl'))
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02},
                              daemon=True)
    thread.start()
    monkeypatch.setenv('CLACOTO_API_PORT', str(server.server_address[1]))
    yield
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _entry(t: float, message: str, **fields) -> dict:
    """One kernel journal entry, shaped like `journalctl -k -o json` answers."""
    entry = {'__REALTIME_TIMESTAMP': str(int(t * 1e6)), 'MESSAGE': message,
             '_TRANSPORT': 'kernel', 'SYSLOG_IDENTIFIER': 'kernel'}
    entry.update(fields)
    return entry


def _user_entry(t: float, message: str, unit: str, message_id: str) -> dict:
    """One user-journal unit line: `_SYSTEMD_UNIT=user@1000.service`, `_COMM=systemd`, the
    unit in `USER_UNIT`, and a systemd `MESSAGE_ID`."""
    return {'__REALTIME_TIMESTAMP': str(int(t * 1e6)), 'MESSAGE': message,
            'MESSAGE_ID': message_id, 'USER_UNIT': unit, '_SYSTEMD_UNIT': 'user@1000.service',
            '_COMM': 'systemd'}


def _fake_journalctl(kernel: list, user: list, calls: list = None):
    """A `run(argv)` answering JSON lines for the kernel scope or the user scope."""
    def run(argv, timeout=10):
        if calls is not None:
            calls.append(list(argv))
        if '-k' in argv:
            return 0, '\n'.join(json.dumps(one) for one in kernel)
        return 0, '\n'.join(json.dumps(one) for one in user)
    return run


def _sync(tmp_path, kernel, user, calls=None, now=1_700_000_100.0, since=1_700_000_000.0,
          units=set()):
    """One machine sync against the temp journal and temp cache."""
    return event_machine_sync(journal_path=str(tmp_path / 'journal.jsonl'),
                              cache_path=str(tmp_path / 'cache.json'),
                              run=_fake_journalctl(kernel, user, calls),
                              now=now, since=since, units=units)


def _payload(row):
    """The synced payload without the deterministic key."""
    return {key: value for key, value in row['payload'].items() if key != 'key'}


def _section(tmp_path):
    """The section collect over the temp journal alone (no journalctl)."""
    journal = clacoto_journal_load(str(tmp_path / 'journal.jsonl'))
    data, items = {}, {}
    event_page_collect(journal, data, items)
    return data, items
