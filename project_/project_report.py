"""
Отчёт о сделанной задаче: spec JSON → проверка → markdown + PDF → публикация, наружу только по --yes.

«Собери отчёт по задаче» — раньше это был скрипт на каждый проект: картинки складывались
в одну папку, текст писался в comment.txt, публикация жила в том же файле и выстреливала
в живую задачу одним неверным флагом. Здесь механика общая, а адрес — проектная
объявленная: `ReportSpec` (шаги, картинки, стрелки на них) проверяется
`project_report_check` до первого наружного действия, рендерится в markdown и PDF
(печать — общий `pdf_.pdf_report`), а куда публиковать — решает `ReportPublisher`,
который проект объявляет сам в `project_ai/project_ai_/project_ai_report.py`
(`project_ai_report_publisher()`; правила по видам отчёта — `project_ai_report_rules()`).

    project_ai/bin/project_ai project_.project_report check spec.json
    project_ai/bin/project_ai project_.project_report render spec.json --out out/ --formats md,pdf
    project_ai/bin/project_ai project_.project_report publish spec.json --out out/ --yes

Слоя для Jira/Confluence тут нет намеренно: у каждого проекта своя площадка и свои
обязательные шаги; в слое живёт только переносимый `ReportFolderPublisher` — копия
в локальный каталог (для обкатки и для «опубликуй в папку»). Spec при сохранении
не перезаписывается никогда (тот же O_EXCL, что у следов прогонов), публикация —
только по явному `--yes`: наружу отчёт уходит один раз и читателям виден навсегда.
"""
import argparse
import json
import os
import shutil
import sys
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from project_.project_run_artifact import project_run_save
from project_.project_tools import (PROJECT_TOOLS_REPORT_FILE, PROJECT_TOOLS_NS, project_tools_declaration,
                                project_tools_load)

# Функции объявления проекта в `project_ai/project_ai_/project_ai_report.py`.
PROJECT_REPORT_PUBLISH_FN = 'project_ai_report_publisher'
PROJECT_REPORT_RULES_FN = 'project_ai_report_rules'


# ---------------------------------------------------------------------- модель

@dataclass
class ReportStep:
    """Один шаг отчёта: заголовок, текст, кадры и стрелки на них.

    Args:
        title: заголовок шага; по нему правила вида отчёта спрашивают обязательные.
        text: что на шаге сделано; пуст с пустым `shots` — отчёт не пройдёт проверку.
        shots: пути к картинкам (относительно файла spec или абсолютные).
        arrows: [{'shot': путь из `shots`, 'box': [x, y, w, h], 'label': подпись}] —
            при рендере рамка со стрелкой рисуются `image_.image_arrow` на копии кадра.
        highlights: короткие подписи-акценты, печатаются списком под текстом.
    """
    title: str = ''
    text: str = ''
    shots: list = field(default_factory=list)
    arrows: list = field(default_factory=list)
    highlights: list = field(default_factory=list)


@dataclass
class ReportSpec:
    """Отчёт: задача, автор, вид, шаги. JSON-форма — те же ключи, лишние — в `extra`.

    Args:
        title: заголовок отчёта.
        task: идентификатор задачи — непрозрачная строка, слой её не разбирает.
        author: кто отчёт пишет.
        kind: вид отчёта (`feature`, `bugfix`, …); правила по видам объявляет проект.
        steps: список `ReportStep`.
        extra: ключи JSON, которые слой не знает, — доезжают до файла как есть.
        base: каталог spec-файла (в JSON не пишется); по нему разрешаются относительные
            пути кадров, рендер из каталога публикации их не теряет.
    """
    title: str = ''
    task: str = ''
    author: str = ''
    kind: str = 'feature'
    steps: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)
    base: str = ''

    def to_dict(self) -> dict:
        """JSON-форма spec'а: dict с ключами `title`, `task`, `author`, `kind`, `steps`."""
        got = {'title': self.title, 'task': self.task, 'author': self.author,
               'kind': self.kind,
               'steps': [{'title': s.title, 'text': s.text, 'shots': list(s.shots),
                          'arrows': list(s.arrows), 'highlights': list(s.highlights)}
                         for s in self.steps]}
        got.update(self.extra)
        return got


_STEP_KEYS = ('title', 'text', 'shots', 'arrows', 'highlights')


def project_report_load(path: str) -> ReportSpec:
    """
    Прочитать spec отчёта из JSON-файла; относительные кадры привязать к его каталогу.

    Args:
        path: путь к spec.json.

    Returns:
        ReportSpec: шаги — `ReportStep`, незнакомые ключи — в `extra`.

    Raises:
        ValueError: файл не читается или это не JSON-объект.
    """
    file = Path(path)
    try:
        raw = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f'spec {path}: {exc}') from None
    if not isinstance(raw, dict):
        raise ValueError(f'spec {path}: ожидается JSON-объект')
    steps = []
    for one in raw.get('steps') or []:
        if not isinstance(one, dict):
            raise ValueError(f'spec {path}: шаг отчёта обязан быть объектом')
        steps.append(ReportStep(**{k: one.get(k) or [] if k in ('shots', 'arrows', 'highlights')
                                   else one.get(k, '') for k in _STEP_KEYS}))
    known = {'title', 'task', 'author', 'kind', 'steps'}
    return ReportSpec(title=raw.get('title', ''), task=str(raw.get('task', '')),
                      author=raw.get('author', ''), kind=raw.get('kind', 'feature'),
                      steps=steps, extra={k: v for k, v in raw.items() if k not in known},
                      base=str(file.resolve().parent))


def project_report_save(spec, path: str) -> Path:
    """
    Сохранить spec отчёта JSON-ом, не перезаписывая существующий файл (O_EXCL).

    Args:
        spec: `ReportSpec` или dict в JSON-форме.
        path: куда писать; каталог создаётся.

    Returns:
        Path: созданный файл.

    Raises:
        FileExistsError: файл уже есть — правки чужого spec'а затираются молча.
    """
    raw = spec.to_dict() if isinstance(spec, ReportSpec) else dict(spec)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(raw, ensure_ascii=False, indent=2) + '\n'
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise FileExistsError(f'{target} уже есть: spec не затирает чужие правки') from None
    with os.fdopen(fd, 'w') as handle:
        handle.write(text)
    return target


# --------------------------------------------------------------------- проверка

def project_report_check(spec, rules=None) -> list[str]:
    """
    Проверить отчёт до публикации: пустые шаги, пропавшие кадры, обязательные по виду.

    Args:
        spec: `ReportSpec` (пути кадров разрешаются относительно `spec.base`).
        rules: {kind: [заголовки обязательных шагов]} — из `project_ai_report_rules()`;
            вида нет в словаре — требований нет.

    Returns:
        list[str]: проблемные строки; пусто — отчёт можно публиковать.
    """
    problems = []
    if not spec.title.strip():
        problems.append('пустой заголовок отчёта')
    if not str(spec.task).strip():
        problems.append('не названа задача (`task`)')
    if not spec.author.strip():
        problems.append('не назван автор (`author`)')
    if not spec.steps:
        problems.append('в отчёте нет ни одного шага')
    seen = {}
    for number, step in enumerate(spec.steps, 1):
        if not step.title.strip():
            problems.append(f'шаг {number}: пустой заголовок')
        if not step.text.strip() and not step.shots:
            problems.append(f'шаг {number} ({step.title or "без имени"}): ни текста, ни кадров')
        shot_names = set()
        for shot in step.shots:
            file = _project_report_path(spec, shot)
            if not file.is_file():
                problems.append(f'шаг {number}: кадр не найден: {shot}')
            name = Path(str(shot)).name
            if name in shot_names or seen.setdefault(name, number) != number:
                problems.append(f'шаг {number}: имя кадра {name} занято другим кадром')
            shot_names.add(name)
        for arrow in step.arrows:
            if str(arrow.get('shot', '')) not in [str(s) for s in step.shots]:
                problems.append(f'шаг {number}: стрелка ссылается на кадр {arrow.get("shot")!r}, '
                                f'которого шаг не показывает')
            elif not arrow.get('box'):
                problems.append(f'шаг {number}: у стрелки нет box [x, y, w, h]')
    required = (rules or {}).get(spec.kind) or []
    titles = {step.title.strip().casefold() for step in spec.steps}
    for want in required:
        if str(want).strip().casefold() not in titles:
            problems.append(f'шаг «{want}» обязателен для вида отчёта {spec.kind!r}, в отчёте его нет')
    return problems


# ----------------------------------------------------------------------- рендер

def project_report_render(spec, out_dir: str, formats=('md', 'pdf')) -> dict:
    """
    Собрать файлы отчёта: кадры (со стрелками) — в подкаталог shots/, markdown, PDF — печать `pdf_report`.

    Args:
        spec: `ReportSpec`.
        out_dir: каталог публикации; пересоздаётся идемпотентно (свои артефакты
            перезаписываются, spec остаётся нетронутым).
        formats: что печатать; `'pdf'` идёт `pdf_.pdf_report.pdf_report_build`
            (нужен chrome), `'md'` — только markdown.

    Returns:
        dict: {'dir', 'md', 'pdf', 'shots': [пути]} — `pdf` пуст, когда формата нет.

    Raises:
        ValueError: кадр не найден на диске (рендер не рисует отчёт по несуществующим файлам).
    """
    out = Path(out_dir)
    shots_dir = out / 'shots'
    shots_dir.mkdir(parents=True, exist_ok=True)
    rendered_shots, copied = set(), {}
    for step in spec.steps:
        for shot in step.shots:
            source = _project_report_path(spec, shot)
            if not source.is_file():
                raise ValueError(f'кадр не найден: {shot}')
            target = shots_dir / source.name
            if str(shot) not in copied:
                shutil.copy2(source, target)
                copied[str(shot)] = target
            marks = [m for m in step.arrows if str(m.get('shot', '')) == str(shot)]
            if marks and str(shot) not in rendered_shots:
                from image_.image_arrow import image_arrows
                for m in marks:
                    if not m.get('box'):
                        raise ValueError(f'у стрелки на кадр {shot!r} нет box [x, y, w, h]')
                image_arrows(str(copied[str(shot)]),
                             [{'box': list(m['box']), 'label': m.get('label', '')} for m in marks])
                rendered_shots.add(str(shot))
    md_text = _project_report_md(spec, copied)
    md_path = out / 'report.md'
    md_path.write_text(md_text, encoding='utf-8')
    got = {'dir': str(out), 'md': str(md_path), 'pdf': '',
           'shots': [str(p) for p in sorted(copied.values())]}
    if 'pdf' in formats:
        from pdf_.pdf_ import pdf_chrome
        if pdf_chrome() is None:
            print('⚠ chrome для печати не найден — pdf не собран, markdown готов',
                  file=sys.stderr)
        else:
            from pdf_.pdf_report import pdf_report_build, pdf_report_summary
            built = pdf_report_build(str(out), str(out / 'report.pdf'))
            got['pdf'], got['pdf_ok'] = built['pdf'], built['ok']
            got['pdf_summary'] = pdf_report_summary(built)
    return got


def _project_report_md(spec, copied: dict) -> str:
    """markdown отчёта: шапка, нумерованные шаги, кадры фигурами, акценты списком."""
    lines = [f'# {spec.title}', '',
             f'Task: `{spec.task}` · Author: {spec.author} · Kind: {spec.kind}', '']
    for number, step in enumerate(spec.steps, 1):
        lines += [f'## {number}. {step.title}', '']
        if step.text.strip():
            lines += [step.text.strip(), '']
        for shot in step.shots:
            lines += [f'![{Path(str(shot)).name}](shots/{copied[str(shot)].name})', '']
        if step.highlights:
            lines += ['**Highlights:**'] + [f'- {h}' for h in step.highlights] + ['']
    return '\n'.join(lines)


def _project_report_path(spec, shot: str) -> Path:
    """Путь кадра: абсолют как есть, относительный — от каталога spec'а."""
    file = Path(str(shot))
    return file if file.is_absolute() else Path(spec.base or '.') / file


# ------------------------------------------------------------------ публикация

class ReportPublisher(ABC):
    """Куда уходит отчёт: проект объявляет своего издателя в `project_ai_report_publisher()`."""

    @abstractmethod
    def publish(self, spec, rendered: dict) -> str:
        """Опубликовать собранный отчёт; вернуть url, по которому он теперь виден."""


class ReportFolderPublisher(ReportPublisher):
    """Локальная папка как площадка: копия собранных файлов, url — `file://…/report.md`.

    Нужен для обкатки флоу без внешней площадки и для проектов, где «публикация» —
    это скинуть отчёт в расшаренный каталог. Каталог цели не перезаписывается:
    занято имя — к имени добавляется суффикс.
    """

    def __init__(self, folder: str):
        self.folder = Path(folder)

    def publish(self, spec, rendered: dict) -> str:
        slug = ''.join(c if c.isalnum() or c in '-_' else '-' for c in str(spec.task or spec.title))
        slug = slug.strip('-') or 'report'
        for attempt in range(5):
            suffix = '' if attempt == 0 else f'-{uuid.uuid4().hex[:4]}'
            dest = self.folder / f'{slug}-{time.strftime("%Y%m%d-%H%M%S")}{suffix}'
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(rendered['dir'], dest)
                break
            except FileExistsError:
                continue
        else:
            raise RuntimeError(f'в {self.folder} пять имён подряд заняты')
        return (dest / 'report.md').as_uri()


def project_report_publisher(root: str = '.'):
    """
    Издатель отчётов проекта из `project_ai/project_ai_/project_ai_report.py`; нет — None.

    Args:
        root: корень проекта.

    Returns:
        ReportPublisher либо None — проект не объявил `project_ai_report_publisher()`.
    """
    module = _project_report_module(root)
    factory = getattr(module, PROJECT_REPORT_PUBLISH_FN, None) if module else None
    return factory() if callable(factory) else None


def project_report_rules(root: str = '.') -> dict:
    """
    Обязательные шаги по видам отчёта: {kind: [заголовки]} из файла объявления проекта.

    Args:
        root: корень проекта.

    Returns:
        dict: пуст, если проект правил не объявил (`project_ai_report_rules()`).
    """
    module = _project_report_module(root)
    fn = getattr(module, PROJECT_REPORT_RULES_FN, None) if module else None
    return dict(fn()) if callable(fn) else {}


def _project_report_module(root: str):
    """Модуль объявления отчётов; нет файла — None, битый файл уже назван в stderr."""
    return project_tools_load(project_tools_declaration(Path(root), PROJECT_TOOLS_REPORT_FILE),
                              f'{PROJECT_TOOLS_NS}project_ai_report')


# ----------------------------------------------------------------------------

def _main(argv=None) -> int:
    """CLI: python3 -m project_.project_report check|render|publish <spec.json> [--yes]."""
    parser = argparse.ArgumentParser(
        prog='project_report', description='Отчёт о задаче: проверка, рендер, публикация')
    sub = parser.add_subparsers(dest='cmd', required=True)
    for cmd, help_text in (('check', 'проверить spec до публикации'),
                           ('render', 'собрать md/pdf из spec'),
                           ('publish', 'опубликовать собранный отчёт (нужен --yes)')):
        sp = sub.add_parser(cmd, help=help_text)
        sp.add_argument('spec', help='spec.json отчёта')
        if cmd != 'check':
            sp.add_argument('--out', default='', help='каталог артефактов; по умолчанию <spec>-out')
        if cmd != 'check':
            sp.add_argument('--formats', default='md,pdf', help='что печатать (md,pdf)')
        if cmd == 'publish':
            sp.add_argument('--yes', action='store_true', help='подтверждение наружу')
            sp.add_argument('--folder', default='', help='публикация в локальную папку '
                                                         '(когда проект не объявил издателя)')
        if cmd != 'check':
            sp.add_argument('--root', default='.', help='корень проекта')
    ns = parser.parse_args(argv)

    try:
        spec = project_report_load(ns.spec)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    problems = project_report_check(spec, project_report_rules(
        getattr(ns, 'root', '.')))
    if ns.cmd == 'check':
        if problems:
            print('\n'.join(f'❌ {p}' for p in problems))
            return 1
        print('✅ проблем нет')
        return 0
    out_dir = getattr(ns, 'out', '') or str(Path(ns.spec).resolve()) + '-out'
    if problems:
        print('публикация отказана: исправь, покажет `check`:\n' +
              '\n'.join(f'  ❌ {p}' for p in problems), file=sys.stderr)
        return 1
    try:
        rendered = project_report_render(spec, out_dir,
                                         formats=tuple(getattr(ns, 'formats', 'md').split(',')))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    print(f'отчёт собран: {rendered["dir"]}')
    if rendered['pdf']:
        print(rendered['pdf_summary'])
    if ns.cmd == 'render':
        return 0 if rendered.get('pdf_ok', True) else 1
    if not rendered.get('pdf_ok', True):
        print('не публикую: проверка PDF нашла проблемы — поправь и собери заново', file=sys.stderr)
        return 1
    if not ns.yes:
        print('не публикую: наружу отчёт уходит только по --yes', file=sys.stderr)
        return 2
    publisher = ReportFolderPublisher(ns.folder) if ns.folder else \
        project_report_publisher(getattr(ns, 'root', '.'))
    if publisher is None:
        print(f'издателя нет: объявь {PROJECT_TOOLS_NS}/project_ai_report.py::'
              f'{PROJECT_REPORT_PUBLISH_FN}() или укажи --folder', file=sys.stderr)
        return 2
    url = publisher.publish(spec, rendered)
    project_run_save({'task': spec.task, 'kind': spec.kind, 'url': url,
                      'rendered': rendered['dir']}, cmd='report-publish')
    print(f'опубликовано: {url}')
    return 0


if __name__ == '__main__':
    sys.exit(_main())
