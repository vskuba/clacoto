"""Отчёты shop-ops: площадка — локальная папка, правила по видам — свои.

Публикация наружу только по `--yes`; в стенде «площадка» — `reports/published`,
url — `file://` на собранное. Правила вида говорят, какие шаги обязаны быть в
отчёте, — их проверяет `project_report_check`, а не читатель.

    bin/project_ai project_.project_report publish report.json --yes
"""
from pathlib import Path

from project_.project_report import ReportFolderPublisher

ROOT = Path(__file__).resolve().parents[2]


def project_ai_report_publisher():
    return ReportFolderPublisher(str(ROOT / 'reports' / 'published'))


def project_ai_report_rules():
    return {
        'audit': ('Что нашли',),
        'release': ('Что сделали', 'Проверка'),
    }
