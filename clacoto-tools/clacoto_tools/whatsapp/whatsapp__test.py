"""Tests for `whatsapp_` (an add-on to `whatsapp_test.py`) — offline: bridge answer parsing, limits, CLI codes.

The "draft → ok → send" flow is covered in `whatsapp_test.py`; here is the rest:
what `_bridge` does with foreign stdout/stderr, draft-id addressing, the file
ceiling, draft file permissions and CLI exit codes. node is never run in tests.
"""
import json
import stat
import subprocess

import pytest

from clacoto_tools.whatsapp import whatsapp as m


# ————— _bridge: parsing the bridge answer —————

def test_bridge_takes_last_json_line_ignoring_logs(monkeypatch):
    """The bridge logs before json — the last `{` line wins, the rest is noise."""
    _stub_run(monkeypatch, stdout='connect ok\n{"ok": true, "stage": "pair"}\n{"ok": true, "me": "a@s.whatsapp.net"}\n')
    assert m.whatsapp_status() == {'ok': True, 'me': 'a@s.whatsapp.net'}


def test_bridge_without_node_says_so(monkeypatch):
    _stub_run(monkeypatch, raises=FileNotFoundError('node'))
    assert 'node' in m.whatsapp_status()['error']


def test_bridge_timeout_is_named_with_its_seconds(monkeypatch):
    _stub_run(monkeypatch, raises=subprocess.TimeoutExpired('node', m.WHATSAPP_TIMEOUT))
    got = m.whatsapp_status()
    assert got['ok'] is False and str(m.WHATSAPP_TIMEOUT) in got['error']


def test_bridge_silence_reports_stderr_tail(monkeypatch):
    _stub_run(monkeypatch, stdout='', stderr='Error: connect ECONNREFUSED')
    got = m.whatsapp_status()
    assert 'did not answer' in got['error'] and 'ECONNREFUSED' in got['error']


def test_bridge_missing_npm_deps_gets_install_hint(monkeypatch):
    """A fresh clone without `npm install` — the refusal says what to do, not bare stderr."""
    _stub_run(monkeypatch, stdout='', stderr="Error: Cannot find module 'baileys'")
    assert 'npm install' in m.whatsapp_status()['error']


def test_login_runs_bridge_and_returns_its_code(monkeypatch):
    calls = _stub_run(monkeypatch, rc=7)
    assert m.whatsapp_login() == 7
    argv, kw = calls[0]
    assert argv[:2] == ['node', str(m.WHATSAPP_BRIDGE)] and argv[2] == 'login'


# ————— draft: id addressing, limits, file rights —————

def test_draft_id_is_content_addressed_and_recreation_resets_approval(_data):
    """Same number+text+files — same id; a recreated draft is unapproved again."""
    first = m.whatsapp_draft('380501234567', text='Report', caption='Summary')
    m.whatsapp_approve(first['id'])
    same = m.whatsapp_draft('+380 50 123-45-67', text='Report', caption='Summary')
    assert same['id'] == first['id'] and m.whatsapp_show(same['id'])['approved'] is False
    other = m.whatsapp_draft('380501234567', text='Report 2', caption='Summary')
    assert other['id'] != first['id']


def test_file_heavier_than_limit_refused(_data, monkeypatch):
    monkeypatch.setattr(m, 'WHATSAPP_MAX_FILE', 8)
    heavy = _data / 'big.pdf'
    heavy.write_bytes(b'x' * 20)
    with pytest.raises(ValueError, match='heavier'):
        m.whatsapp_draft('380501234567', files=[str(heavy)])


def test_draft_file_saved_mode_0600(_data):
    draft = m.whatsapp_draft('380501234567', text='A secret for the client')
    mode = stat.S_IMODE((m.WHATSAPP_DATA / f"{draft['id']}.json").stat().st_mode)
    assert mode == 0o600   # the draft is client correspondence, not for outsiders


def test_missing_draft_named_by_id(_data):
    with pytest.raises(ValueError, match='no draft aaaaaaaaaa'):
        m.whatsapp_show('aaaaaaaaaa')


# ————— CLI: exit codes and output —————

def test_cli_draft_prints_json_and_exits_zero(_data, capsys):
    rc = m._cli(['draft', '380501234567', '--text', 'Good day'])
    assert rc == 0
    got = json.loads(capsys.readouterr().out)
    assert got['to'] == '380501234567' and got['approved'] is False


def test_cli_bad_number_exits_one_with_refusal(_data, capsys):
    assert m._cli(['draft', '12']) == 1
    assert 'refused' in capsys.readouterr().err


def test_cli_status_failure_exits_one(_data, monkeypatch, capsys):
    monkeypatch.setattr(m, '_bridge', lambda argv: {'ok': False, 'error': 'no connection'})
    assert m._cli(['status']) == 1
    assert 'no connection' in capsys.readouterr().out


def test_cli_send_of_missing_draft_exits_one(_data, capsys):
    assert m._cli(['send', 'a' * 10]) == 1
    assert 'no draft' in capsys.readouterr().err


def test_cli_listen_routes_and_maps_ok_to_exit_code(_data, monkeypatch, capsys):
    from clacoto_tools.whatsapp import whatsapp_listen as listen
    monkeypatch.setattr(listen, 'whatsapp_listen_start', lambda: {'ok': True, 'pid': 5})
    monkeypatch.setattr(listen, 'whatsapp_listen_stop', lambda: {'ok': False, 'error': 'no node'})
    assert m._cli(['listen', 'start']) == 0
    assert json.loads(capsys.readouterr().out)['pid'] == 5
    assert m._cli(['listen', 'stop']) == 1


def test_cli_inbox_prints_rows_with_media_mark(_data, monkeypatch, capsys):
    from clacoto_tools.whatsapp import whatsapp_inbox as inbox
    monkeypatch.setattr(inbox, 'whatsapp_inbox_read', lambda chat, limit: [
        {'when': '2026-12-05 10:00', 'dir': 'them', 'chat': '380501234567', 'name': 'Ivan',
         'text': 'Done?', 'media': {'type': 'image'}},
    ])
    assert m._cli(['inbox', '380501234567', '--limit', '5']) == 0
    line = capsys.readouterr().out.strip()
    assert line == '2026-12-05 10:00 them 380501234567 Ivan: Done? [image]'


def test_cli_without_command_exits_two(_data):
    with pytest.raises(SystemExit) as e:
        m._cli([])
    assert e.value.code == 2


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setattr(m, 'WHATSAPP_DATA', tmp_path / 'drafts')
    return tmp_path


def _stub_run(monkeypatch, *, stdout='', stderr='', raises=None, rc=0):
    """A subprocess.run substitute in the module: logs the call + canned output or exception."""
    calls = []

    def fake_run(argv, **kw):
        calls.append((argv, kw))
        if raises:
            raise raises
        return subprocess.CompletedProcess(argv, rc, stdout=stdout, stderr=stderr)
    monkeypatch.setattr(m.subprocess, 'run', fake_run)
    return calls
