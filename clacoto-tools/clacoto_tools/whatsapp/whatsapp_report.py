"""
A report to the client in one command: HTML → plain-language text → PDF → WhatsApp draft.

Search: client report in one command, html to plain text to pdf to whatsapp draft, report ready for the client without sending
Documentation: whatsapp_send

Gluing three ready parts: `text_humanize` (bureaucratese and filler removed, numbers and
markup verified), `pdf_print_html` (the HTML report into a PDF — a phone opens PDF more
reliably) and `whatsapp_draft`. The command **stops at the draft**: sending to the client
is a separate step after the human's explicit "ok" (`whatsapp_approve` → `whatsapp_send`),
because model-rewritten text is read with eyes before it leaves under your name.

All stages lie next to the result (`--out-dir`): the source stays untouched, the rewritten
HTML, a "before / after" page (`text_humanize_diff`) for reviewing edits, and the PDF.

    python -m whatsapp_.whatsapp_report report.html 380501234567 --text "Good day! The report is attached."

⚠ The rewrite is chosen by AI: before "ok" open the "before / after" page — losing meaning
is not caught by counting numbers and tags. Without a rewrite (the report is proofread) — `--no-humanize`.
⚠ Report styles with external files (`<link href=…>`) must lie next to the HTML, or in the PDF
fonts and layout fall back to the defaults.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

WHATSAPP_REPORT_FILE_STEM_MAX = 60


def whatsapp_report_prepare(src_html: str, to: str, text: str = '', caption: str = '', out_dir: str = '',
                            humanize: bool = True, lang: str = 'ru', workers: int = 4, call=None) -> dict:
    """Build the client report and file the draft; return {'draft', 'pdf', 'html', 'diff', 'changed'}.

    Search: build the client report and file the draft, humanize print and stage the whatsapp message, pdf and plain text report for the client

    Sends nothing: the human is shown `draft` (number, text, PDF name) and `diff`; after "ok" —
    `whatsapp_approve(draft['id'])` and `whatsapp_send(draft['id'])`.
    `call` replaces the rewriting model (tests). Any stage failure raises; a silently
    unsoftened report (no rewrite) never goes: for that there is an explicit `humanize=False`.
    """
    from clacoto_tools.pdf_.pdf_ import pdf_print_html
    from clacoto_tools.whatsapp.whatsapp import whatsapp_draft
    src = Path(src_html).resolve()
    if not src.is_file() or src.stat().st_size == 0:
        raise ValueError(f'report not found or empty: {src}')
    work = Path(out_dir).resolve() if out_dir else src.parent / f'{src.stem}_whatsapp'
    work.mkdir(parents=True, exist_ok=True)
    _copy_neighbours(src, work)
    page, diff, changed = work / src.name, None, 0
    shutil.copyfile(src, page)
    if humanize:
        from clacoto_tools.text_.text_humanize import text_humanize
        from clacoto_tools.text_.text_humanize_diff import text_humanize_diff_html
        got = text_humanize(src.read_text(encoding='utf-8'), lang=lang, fmt='html', workers=workers, call=call)
        page = work / f'{src.stem}.human.html'
        page.write_text(got['text'], encoding='utf-8')
        changed = got['changed']
        diff = work / f'{src.stem}.diff.html'
        diff.write_text(text_humanize_diff_html(src.read_text(encoding='utf-8'), got['text'])['html'],
                        encoding='utf-8')
    pdf = work / (_ascii_stem(src.stem) + '.pdf')
    pdf_print_html(str(page), str(pdf))
    if not pdf.is_file() or pdf.stat().st_size == 0:
        raise RuntimeError(f'the PDF did not come out: {pdf}')
    draft = whatsapp_draft(to, text=text, files=[str(pdf)], caption=caption)
    return {'draft': draft, 'pdf': str(pdf), 'html': str(page), 'diff': str(diff) if diff else '',
            'changed': changed}


# ── private ──


def _copy_neighbours(src: Path, work: Path) -> None:
    """Report styles and images sit next to the HTML (`a_data/…`, `*_files/`): into the work folder — together with it."""
    for item in src.parent.iterdir():
        if item.is_dir() and item != work and item.name in ('a_data', f'{src.stem}_files', 'assets', 'img'):
            shutil.copytree(item, work / item.name, dirs_exist_ok=True)


def _ascii_stem(stem: str) -> str:
    """A file name for WhatsApp: Latin letters, digits, `_` and `-`; Cyrillic in an attachment name breaks display for some clients."""
    from clacoto_tools.i18n_.i18n_ import i18n_translit
    clean = ''.join(ch if ch.isalnum() or ch in '-_' else '_' for ch in i18n_translit(stem))
    clean = ''.join(ch for ch in clean if ch.isascii()).strip('_') or 'report'
    return clean[:WHATSAPP_REPORT_FILE_STEM_MAX]


def _cli(argv=None):
    ap = argparse.ArgumentParser(prog='python -m whatsapp_.whatsapp_report',
                                 description='report to the client: humanizer → PDF → WhatsApp draft (sending separate)')
    ap.add_argument('src', help='the HTML report')
    ap.add_argument('to', help='the number in digits, 380501234567')
    ap.add_argument('--text', default='', help='the message with the file')
    ap.add_argument('--caption', default='', help='the caption under the file')
    ap.add_argument('--out-dir', default='')
    ap.add_argument('--no-humanize', action='store_true', help='send the report as is, without rewriting')
    ap.add_argument('--workers', type=int, default=4)
    ns = ap.parse_args(argv)
    try:
        got = whatsapp_report_prepare(ns.src, ns.to, ns.text, ns.caption, ns.out_dir,
                                      humanize=not ns.no_humanize, workers=ns.workers)
    except (ValueError, RuntimeError, OSError) as exc:
        print(f'refused: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(got, ensure_ascii=False, indent=1))
    print(f"\nDraft {got['draft']['id']} is ready, NOT sent. Edit review: {got['diff'] or '—'}\n"
          f"Send after \"ok\": python -m whatsapp_.whatsapp_ approve {got['draft']['id']} && "
          f"python -m whatsapp_.whatsapp_ send {got['draft']['id']}", file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(_cli())
