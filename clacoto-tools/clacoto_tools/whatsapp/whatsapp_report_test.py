"""Tests for `whatsapp_report` — offline: PDF printing and the model are faked."""
import pytest

from clacoto_tools.whatsapp import whatsapp as wa
from clacoto_tools.whatsapp import whatsapp_report as m

LONG = 'Стоит отметить, что система осуществляет мониторинг платежей и 12 сценариев проверки'  # cyrillic-key: Russian humanize cliche under test (whatsapp_report)
HTML = f'<html><head><title>Отчёт</title></head><body><h2>Итоги</h2><p>{LONG}.</p></body></html>'  # cyrillic-key: Russian humanize cliche under test (whatsapp_report)


def test_pipeline_makes_unsent_draft_with_ascii_pdf(tmp_path):
    src = tmp_path / 'Ниши для ИИ.html'  # cyrillic-key: Russian humanize cliche under test (whatsapp_report)
    src.write_text(HTML, encoding='utf-8')
    got = m.whatsapp_report_prepare(str(src), '380501234567', text='Отчёт во вложении', call=_model)  # cyrillic-key: Russian humanize cliche under test (whatsapp_report)
    assert got['draft']['approved'] is False and got['draft']['sent'] is None
    assert got['pdf'].endswith('.pdf') and got['pdf'].rsplit('/', 1)[1].isascii() and got['changed'] == 1
    assert 'Стоит отметить' not in open(got['html'], encoding='utf-8').read()  # cyrillic-key: Russian humanize cliche under test (whatsapp_report)
    assert '<del>' in open(got['diff'], encoding='utf-8').read()
    assert got['draft']['files'] == [got['pdf']]


def test_no_humanize_keeps_text_and_skips_diff(tmp_path):
    src = tmp_path / 'r.html'
    src.write_text(HTML, encoding='utf-8')
    got = m.whatsapp_report_prepare(str(src), '380501234567', humanize=False)
    assert got['diff'] == '' and 'Стоит отметить' in open(got['html'], encoding='utf-8').read()  # cyrillic-key: Russian humanize cliche under test (whatsapp_report)


def test_missing_report_and_model_failure_stop_everything(tmp_path):
    with pytest.raises(ValueError):
        m.whatsapp_report_prepare(str(tmp_path / 'gone.html'), '380501234567')
    src = tmp_path / 'r.html'
    src.write_text(HTML, encoding='utf-8')
    with pytest.raises(RuntimeError):
        m.whatsapp_report_prepare(str(src), '380501234567', call=lambda t, s: (_ for _ in ()).throw(RuntimeError('the model is silent')))
    assert not (tmp_path / 'drafts').exists()   # no draft: an under-rewritten report never goes


@pytest.fixture(autouse=True)
def _fake(tmp_path, monkeypatch):
    monkeypatch.setattr(wa, 'WHATSAPP_DATA', tmp_path / 'drafts')
    import clacoto_tools.pdf_.pdf_ as pdf
    monkeypatch.setattr(pdf, 'pdf_print_html', lambda html, out, **k: open(out, 'wb').write(b'%PDF-1.4 x'))


def _model(text, system):
    return text.replace('Стоит отметить, что ', '')  # cyrillic-key: Russian humanize cliche under test (whatsapp_report)
