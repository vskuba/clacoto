"""
Markdown-отчёт в PDF: печать через headless Chrome с проверкой вёрстки.

Ищут словами: отчёт в PDF; собрать PDF из markdown; распечатать отчёт.

Механика — py_modules, `pdf_/pdf_report`: после печати страницы проверяются
на пустоту, запрещённые значения — по тексту PDF.

    project_ai/bin/project_ai report_pdf reports/summary.md            # → reports/summary.pdf
    project_ai/bin/project_ai report_pdf reports/summary.md --out out/summary.pdf
"""
import argparse
import sys
from pathlib import Path

from pdf_.pdf_report import pdf_report_build, pdf_report_summary

REPORT_ROOT = Path(__file__).resolve().parents[2]


def report_pdf_render(src: str, out: str = '') -> dict:
    """Собрать PDF из markdown-источника; вернуть сводку `pdf_report_build`.

    Args:
        src: путь к .md (или каталогу с `report.md`) относительно корня проекта.
        out: куда положить PDF; пусто — рядом с источником.
    """
    source = REPORT_ROOT / src
    out_pdf = str(REPORT_ROOT / out) if out else str(source.with_suffix('.pdf'))
    return pdf_report_build(str(source), out_pdf)


def main(argv=None) -> int:
    """CLI: markdown → PDF; наружу путь, проблемы проверки по одной и вердикт."""
    ap = argparse.ArgumentParser(description='Отчёт markdown → PDF')
    ap.add_argument('src')
    ap.add_argument('--out', default='')
    ns = ap.parse_args(argv if argv is not None else sys.argv[1:])
    done = report_pdf_render(ns.src, out=ns.out)
    print(pdf_report_summary(done))
    return 0 if done['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
