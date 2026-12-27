"""`systemd_status_get` tests: parsing `systemctl show` and the answer fields — offline.

`systemctl` and `ssh_x` are replaced; the real logic is checked: parsing the
`Key=value` format (with `=` inside a value), numeric fields, "memory not
accounted" as `None`, the state of a nonexistent unit and error paths.
"""
import subprocess

import clacoto_tools.ssh_.ssh_x as ssh_mod
import clacoto_tools.systemd_.systemd_status as mod
from clacoto_tools.systemd_.systemd_status import SYSTEMD_MEMORY_UNSET, SYSTEMD_STATUS_PROPS


# ————— parsing the machine format —————

def test_parse_keeps_equals_inside_value():
    """A value with its own `=` (a unit description) is not cut in half."""
    fields = mod._parse('Description=App shell = daemon\nActiveState=active\n')
    assert fields['Description'] == 'App shell = daemon'
    assert fields['ActiveState'] == 'active'


def test_parse_skips_junk_and_strips():
    """Lines without `=` set aside, whitespace tails removed, empty — an empty dict."""
    assert mod._parse('ActiveState= active \nNoEquals\n\n') == {'ActiveState': 'active'}
    assert mod._parse('') == {} and mod._parse(None) == {}


def test_number_garbage_becomes_zero():
    """A numeric field without a value or with junk — 0, not an exception."""
    assert mod._number('42') == 42
    assert mod._number(None) == 0 and mod._number('') == 0
    assert mod._number('n/a') == 0


def test_memory_unset_sentinel_is_none_not_huge():
    """`-1` as an unsigned number — "memory not accounted", i.e. None."""
    assert mod._memory(str(SYSTEMD_MEMORY_UNSET)) is None
    assert mod._memory('0') is None and mod._memory(None) is None
    assert mod._memory('1048576') == 1048576


# ————— answer fields from a local show —————

def test_local_argv_lists_every_property(monkeypatch):
    """argv has `systemctl show UNIT` and one `--property=` per poll field."""
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _fake_run(seen))
    mod.systemd_status_get('app.service')
    argv = seen[0]
    assert argv[:3] == ['systemctl', 'show', 'app.service']
    assert argv[3:] == [f'--property={p}' for p in SYSTEMD_STATUS_PROPS]


def test_user_scope_flag_before_show(monkeypatch):
    """`--user` — the user manager: the flag stands before `show`."""
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _fake_run(seen))
    mod.systemd_status_get('svc.service', user=True)
    assert seen[0][:3] == ['systemctl', '--user', 'show']


def test_fields_map_from_show_output(monkeypatch):
    """Full show output: state/sub/enabled/pid/restarts and memory in bytes."""
    raw = ('ActiveState=active\nSubState=running\nUnitFileState=enabled\n'
           'MainPID=4242\nMemoryCurrent=1048576\nNRestarts=7\n'
           'Description=App shell = daemon\n')
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _fake_run(seen, output=raw))
    out = mod.systemd_status_get('app.service')
    assert out['code'] == 0 and out['error'] == ''
    assert (out['state'], out['sub'], out['enabled']) == ('active', 'running', 'enabled')
    assert out['pid'] == 4242 and out['memory'] == 1048576
    assert out['restarts'] == 7 and out['description'] == 'App shell = daemon'


def test_memory_outside_accounting_is_none(monkeypatch):
    """GB10 norm: MemoryCurrent without a value — `memory: None`, not zero and not a giant."""
    raw = f'ActiveState=active\nMainPID=5\nMemoryCurrent={SYSTEMD_MEMORY_UNSET}\n'
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _fake_run(seen, output=raw))
    assert mod.systemd_status_get('svc.service')['memory'] is None


def test_restart_counter_visible_while_state_lies(monkeypatch):
    """An "active" unit restarting every minute is visible via restarts."""
    raw = 'ActiveState=active\nSubState=running\nNRestarts=23\n'
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _fake_run(seen, output=raw))
    out = mod.systemd_status_get('looping.service')
    assert out['state'] == 'active' and out['restarts'] == 23


def test_unknown_unit_state_is_unknown(monkeypatch):
    """No unit — empty output: state `unknown`, pid 0, memory None, restarts 0."""
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run', _fake_run(seen, output=''))
    out = mod.systemd_status_get('nope.service')
    assert out['state'] == 'unknown' and out['sub'] == 'unknown'
    assert out['pid'] == 0 and out['memory'] is None and out['restarts'] == 0
    assert out['enabled'] == '' and out['description'] == ''


def test_systemctl_missing_is_named(monkeypatch):
    """A machine without systemd: `systemctl not found`, not a traceback."""
    def missing(argv, **kwargs):
        raise FileNotFoundError('systemctl')

    monkeypatch.setattr(mod.subprocess, 'run', missing)
    out = mod.systemd_status_get('svc.service')
    assert out['code'] == -1 and 'not found' in out['error']
    assert out['state'] == 'unknown'


def test_systemctl_hang_returns_timeout_error(monkeypatch):
    """Ceiling exhausted: code -1 and the seconds named in error."""
    def hang(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, timeout=7.5)

    monkeypatch.setattr(mod.subprocess, 'run', hang)
    out = mod.systemd_status_get('svc.service', timeout=7.5)
    assert out['code'] == -1 and '7.5' in out['error']
    assert out['state'] == 'unknown'


def test_nonzero_exit_keeps_code_and_error(monkeypatch):
    """rc and stderr arrive as is — emptiness ≠ "the unit is alive"."""
    seen = []
    monkeypatch.setattr(mod.subprocess, 'run',
                        _fake_run(seen, output='', code=1, error='Failed to show property'))
    out = mod.systemd_status_get('ghost.service')
    assert out['code'] == 1 and out['error'] == 'Failed to show property'


# ————— several units in one call —————

def test_units_get_asks_all_units_in_one_show_call():
    """One `systemctl --user show` call carries every unit and the fields with a timestamp."""
    seen = []
    output = ('Id=one.service\nLoadState=loaded\nActiveState=active\nSubState=running\n'
              'StateChangeTimestamp=@1700000000\n\n'
              'Id=two.timer\nLoadState=loaded\nActiveState=active\nSubState=waiting\n'
              'StateChangeTimestamp=@1700000100\n')

    def fake(argv, **kwargs):
        seen.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, output, '')

    found = mod.systemd_status_units_get(
        ['one.service', 'two.timer'], user=True, timeout=5.0, runner=fake)
    assert len(seen) == 1
    argv, kwargs = seen[0]
    assert argv[:3] == ['systemctl', '--user', 'show']
    assert 'one.service' in argv and 'two.timer' in argv
    assert kwargs['timeout'] == 5.0
    assert found['one.service']['state'] == 'active'
    assert found['one.service']['sub'] == 'running'
    assert found['one.service']['since'] == 1700000000.0
    assert found['two.timer']['state'] == 'active'
    assert found['two.timer']['sub'] == 'waiting'
    assert found['two.timer']['since'] == 1700000100.0


def test_units_get_missing_systemctl_returns_unknown_for_every_unit():
    """A machine without systemctl gives unknown rows, never raises."""
    def missing(argv, **kwargs):
        raise FileNotFoundError('systemctl')

    found = mod.systemd_status_units_get(['one.service', 'two.timer'], user=True,
                                         timeout=5.0, runner=missing)
    assert set(found) == {'one.service', 'two.timer'}
    for row in found.values():
        assert row['state'] == 'unknown' and row['since'] is None
        assert row['code'] == -1 and 'not found' in row['error']


# ————— trip to the farm —————

def test_remote_script_shows_props_with_instance_name(monkeypatch):
    """On the farm — the same show in one line; an instance with the at sign arrives as is."""
    seen = []
    monkeypatch.setattr(ssh_mod, 'ssh_x', _fake_ssh(seen, output='ActiveState=active\n'))
    out = mod.systemd_status_get('app@home.service', host='example.net')
    [host, script, kwargs] = seen[0]
    assert host == 'example.net' and kwargs['timeout']
    assert script.startswith('systemctl show app@home.service ')
    assert '--property=NRestarts' in script and '--property=MemoryCurrent' in script
    assert out['state'] == 'active' and out['code'] == 0


def test_remote_user_flag_before_show(monkeypatch):
    """A user unit on the farm: `--user` before `show`."""
    seen = []
    monkeypatch.setattr(ssh_mod, 'ssh_x', _fake_ssh(seen))
    mod.systemd_status_get('svc.service', host='example.net', user=True)
    assert seen[0][1].startswith('systemctl --user show svc.service ')


def test_remote_error_passes_through(monkeypatch):
    """A trip error is not hidden: code and error as in ssh_x, state — unknown."""
    seen = []
    monkeypatch.setattr(ssh_mod, 'ssh_x',
                        _fake_ssh(seen, output='', code=255, error='ssh: connect failed'))
    out = mod.systemd_status_get('svc.service', host='example.net')
    assert out['code'] == 255 and out['error'] == 'ssh: connect failed'
    assert out['state'] == 'unknown'


def _fake_run(seen, output='', code=0, error=''):
    """systemctl fake: returns the given stdout, records argv."""
    def fake(argv, **kwargs):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, code, output, error)
    return fake


def _fake_ssh(seen, output='', code=0, error=''):
    """Trip to the farm: the script is recorded, the answer is the given dict."""
    def fake(host, script, **kwargs):
        seen.append((host, script, kwargs))
        return {'code': code, 'output': output, 'error': error}
    return fake
