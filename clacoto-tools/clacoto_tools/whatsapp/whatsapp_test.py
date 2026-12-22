"""Tests for `whatsapp_` — offline: the bridge is faked, nothing goes to WhatsApp."""
import pytest

from clacoto_tools.whatsapp import whatsapp as m


def test_send_refused_until_approved(_data):
    draft = m.whatsapp_draft('+380 50 123-45-67', text='Good day')
    assert draft['to'] == '380501234567' and draft['approved'] is False
    assert 'not approved' in m.whatsapp_send(draft['id'])['error'] and _data == []
    m.whatsapp_approve(draft['id'])
    assert m.whatsapp_send(draft['id'])['ok'] and len(_data) == 1


def test_second_send_of_same_draft_is_refused(_data):
    draft = m.whatsapp_draft('380501234567', text='Report ready')
    m.whatsapp_approve(draft['id'])
    m.whatsapp_send(draft['id'])
    assert 'already sent' in m.whatsapp_send(draft['id'])['error'] and len(_data) == 1


def test_a_rewritten_file_is_another_draft_and_loses_the_approval(_data, tmp_path):
    """The human approved the bytes they saw: new bytes under the old name are neither sent nor approved."""
    report = tmp_path / 'report.pdf'
    report.write_bytes(b'first')
    draft = m.whatsapp_draft('380501234567', files=[str(report)])
    m.whatsapp_approve(draft['id'])
    report.write_bytes(b'second')
    assert 'changed' in m.whatsapp_send(draft['id'])['error'] and _data == []
    again = m.whatsapp_draft('380501234567', files=[str(report)])
    assert again['id'] != draft['id'] and again['approved'] is False


def test_failed_send_not_marked_sent(monkeypatch):
    draft = m.whatsapp_draft('380501234567', text='Hello')
    m.whatsapp_approve(draft['id'])
    monkeypatch.setattr(m, '_bridge', lambda argv: {'ok': False, 'error': 'a drop'})
    assert not m.whatsapp_send(draft['id'])['ok'] and m.whatsapp_show(draft['id'])['sent'] is None


def test_bad_input_refused_early(tmp_path):
    with pytest.raises(ValueError, match='number'):
        m.whatsapp_draft('123', text='x')
    with pytest.raises(ValueError, match='empty message'):
        m.whatsapp_draft('380501234567')
    empty = tmp_path / 'r.pdf'
    empty.write_bytes(b'')
    with pytest.raises(ValueError, match='not found or empty'):
        m.whatsapp_draft('380501234567', files=[str(empty)])


def test_files_and_caption_reach_bridge(tmp_path, _data):
    pdf = tmp_path / 'report.pdf'
    pdf.write_bytes(b'%PDF-1.4 x')
    draft = m.whatsapp_draft('380501234567', text='Report', files=[str(pdf)], caption='Summary')
    m.whatsapp_approve(draft['id'])
    m.whatsapp_send(draft['id'])
    argv = _data[0]
    assert argv[:3] == ['send', '--to', '380501234567'] and '--file' in argv and '--caption' in argv


def test_bad_draft_id_refused():
    with pytest.raises(ValueError):
        m.whatsapp_show('../../etc/passwd')


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setattr(m, 'WHATSAPP_DATA', tmp_path / 'drafts')
    calls = []
    monkeypatch.setattr(m, '_bridge', lambda argv: calls.append(argv) or {'ok': True, 'to': 'x', 'ids': ['A1']})
    return calls
