"""
Архитектурные паттерны кода — отчёт в той же форме, что и code_map: инстансы паттернов как сценарии.

Одна папка с кодом → страница, где видно **устройство**, а не логику: какие паттерны каталога
(`code_pattern_catalog`) найдены, где они живут (класс и строка), по каким признакам определены и
что не дотянуло до инстанса (подсказки). Вверху главной колонки — видимый блок «Найденные
паттерны» (`_code_pattern_extra`): имя, уверенность, классы, **блок-схема состава**
(`code_pattern_render_diagram` — Mermaid: контекст, контракт, реализации и связи) и улики каждого
инстанса — человек видит их, не раскрывая ничего. У имени каждого паттерна — иконка ⓘ: наведение
показывает описание паттерна из каталога (`desc`). Дерево файлов, схемы и находки рисует общий
рендер `code_map_render` — отчёт выглядит как карта кода, только сценарии в нём это паттерны.

    PYTHONPATH=.clacoto/core python -m code_.pattern.code_pattern src/App --out /tmp/patterns --png
    # → index.html (дерево + схемы паттернов), artifact.html (фрагмент для артефакта),
    #   model.json, patterns.json; --json — инстансы и подсказки в stdout; --png — кадр страницы

Конвейер: `code_map_parse` (факты) + исходники → `code_pattern_detect` (инстансы и подсказки) →
модель в форме code_map (сценарии = инстансы) → `code_map_render_page` (та же страница, что и у
code_map). Каталог паттернов и признаки — `docs/code_pattern.md`.
"""
import argparse
import html
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

from code_.map.code_map_model import code_map_model
from code_.map.code_map_parse import code_map_parse
from code_.map.code_map_render import code_map_render_page
from code_.map.code_map_render_tree import CODE_MAP_RENDER_TREE_IDE
from code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG
from code_.pattern.code_pattern_detect import code_pattern_detect, _CodePatternCtx
from code_.pattern.code_pattern_render import code_pattern_render_diagram
from project_.project_ import CLACOTO_DIR, project_git


# Переопределение каталога отчёта из окружения — как у tool_stats; без него путь
# строит `_code_pattern_target`: `.clacoto/report/` проекта, вне раскладки — `~/.cache`.
CODE_PATTERN_HOME_ENV = 'CODE_PATTERN_HOME'
# Категория каталога — словами, как в доке: ключ `category` записи каталога.
CODE_PATTERN_CATEGORIES = {'creational': 'создающие', 'structural': 'структурные',
                           'behavioral': 'поведенческие', 'architectural': 'архитектурные'}
# Уверенность инстанса — словами; класс бейджа — уровень, цвета как у находок.
CODE_PATTERN_CONFIDENCE = {'high': 'высокая', 'medium': 'средняя'}
# Подсказка бейджа: что значит уверенность детектора (не оценка качества кода).
CODE_PATTERN_CONFIDENCE_WHY = {
    'high': 'Уверенность детектора: высокая — нашлась сильная улика '
            '(структура паттерна или конфиг контейнера).',
    'medium': 'Уверенность детектора: средняя — совпали две средние улики '
              '(имя и структурный признак); по одной средней инстанс не засчитывается.',
}
# Описание паттерна по id — подсказка title у иконки ⓘ рядом с именем в шапке группы.
CODE_PATTERN_DESCS = {entry['id']: entry['desc'] for entry in CODE_PATTERN_CATALOG}


def _code_pattern_target(root: Path, name: str) -> Path:
    """Каталог отчёта по умолчанию: `.clacoto/report/<имя>` корня разбора; в репозитории
    без `.clacoto` — `~/.cache/clacoto/report/<проект>/<имя>` (папку раскладки не заводим,
    `project_ai/` — никогда). `CODE_PATTERN_HOME` перекрывает всё."""
    env = os.environ.get(CODE_PATTERN_HOME_ENV, '')
    if env:
        return Path(os.path.expanduser(env)) / name
    if (root / CLACOTO_DIR).is_dir():
        return root / CLACOTO_DIR / 'report' / name
    return Path.home() / '.cache' / 'clacoto' / 'report' / root.name / name


def code_pattern(paths: list, out: str = '', title: str = '', png: bool = False) -> dict:
    """
    Найти в папке с кодом архитектурные паттерны и собрать отчёт в форме карты кода: инстансы
    паттернов — сценарии страницы, подсказки — находки, файлы и функции — дерево как у code_map.

    Ищут словами: архитектурные паттерны; паттерны проектирования; какие паттерны в коде; найти
    паттерны в папке; gof; design patterns; architectural patterns; detect patterns in code;
    pattern report; code structure patterns.

    Args:
        paths: файлы или каталоги с кодом.
        out: каталог результата (создаётся); пусто — `.clacoto/report/<имя>` разобранного
            корня, вне раскладки — `~/.cache/clacoto/report/<проект>/<имя>`.
        title: заголовок страницы; пусто — имя первого пути.
        png: снять кадр страницы (`web_shot`) в `index.png`.

    Returns:
        {'page', 'model', 'patterns', 'instances', 'hints', 'files', 'langs', 'png'?}
    """
    facts = code_map_parse(paths)
    texts = _code_pattern_texts(facts)
    found = code_pattern_detect(facts, texts)
    model = _code_pattern_model(code_map_model(facts), found)
    findings = _code_pattern_findings(found)
    root = os.path.commonpath([str(Path(path).resolve()) for path in paths])
    name = title or Path(paths[0]).resolve().name
    target = Path(out) if out else _code_pattern_target(Path(root), name)
    target.mkdir(parents=True, exist_ok=True)
    page = target / 'index.html'
    extra = _code_pattern_extra(found, facts, texts, root)
    page.write_text(code_map_render_page(model, findings, f'Паттерны кода: {name}', root, facts=facts,
                                         extra=extra, dirs=False),
                    encoding='utf-8')
    (target / 'artifact.html').write_text(code_map_render_page(model, findings, f'Паттерны кода: {name}', root,
                                                               fragment=True, facts=facts, extra=extra,
                                                               dirs=False),
                                          encoding='utf-8')
    (target / 'model.json').write_text(json.dumps({'model': model, 'findings': findings}, ensure_ascii=False,
                                                  indent=1), encoding='utf-8')
    (target / 'patterns.json').write_text(
        json.dumps({'catalog': len(CODE_PATTERN_CATALOG), 'instances': found['instances'],
                    'hints': found['hints']}, ensure_ascii=False, indent=1), encoding='utf-8')
    result = {'page': str(page), 'model': str(target / 'model.json'), 'patterns': str(target / 'patterns.json'),
              'instances': len(found['instances']), 'hints': len(found['hints']),
              'files': facts['files'], 'langs': facts['langs']}
    if png:
        from web_.web_shot import web_shot_capture     # браузер нужен только для кадра
        shot = web_shot_capture(str(page), str(target / 'index.png'), size=(1400, 9000), virtual_time_ms=8000)
        result['png'] = shot['file']
    return result


def _code_pattern_texts(facts: dict) -> dict:
    """Исходники разобранных файлов {путь: текст} — для регулярных признаков детектора.

    Нечитаемый файл (двоичный, кодировка) молча пропускается: признаки по тексту для него нет,
    имена классов и методов из фактов разбора остаются.
    """
    texts = {}
    for path in facts.get('paths') or []:
        try:
            texts[path] = Path(path).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
    return texts


def _code_pattern_model(model: dict, found: dict) -> dict:
    """Модель в форме code_map: сценарии — инстансы паттернов, ключи не передаются, endpoints — якоря.

    Шаг инстанса — подсказка-доказательство (вид `external`, якорь — имя класса): рендер показывает
    «в функции ИмяКласса()» и дерево файлов. Функции классов-якорей помечаются входными (`entry`),
    чтобы дерево подчёркивало найденные классы.
    """
    anchors = {name for item in found['instances'] for name in item['classes']}
    scenarios, endpoints = [], {}
    used = set()
    for index, item in enumerate(found['instances']):
        anchor = item['classes'][0] if item['classes'] else Path(item['file']).stem
        # Идентификатор сценария = id первой функции класса-якоря: дерево файлов берёт из него
        # «занятые» функции (см. code_map_render_tree_index), иначе файлы паттернов — пустые.
        class_funcs = (func['id'] for func in model['funcs'] if func['cls'] == anchor)
        scenario_id = next((func_id for func_id in class_funcs if func_id not in used), f'{anchor}#{index}')
        used.add(scenario_id)
        scenarios.append({'id': scenario_id, 'label': f"{item['name_ru']} ({item['confidence']})",
                          'file': item['file'], 'line': item['line'],
                          'steps': [{'kind': 'external', 'label': cue['text'], 'file': cue['file'],
                                     'line': cue['line'], 'conds': [], 'caught': False, 'via': anchor}
                                    for cue in item['evidence']]})
        endpoints.setdefault(anchor, []).append({'scenario': scenario_id, 'file': item['file'],
                                                 'line': item['line']})
    model['scenarios'] = scenarios
    model['keys'] = {}
    model['endpoints'] = endpoints
    for func in model['funcs']:
        if func['cls'] in anchors:
            func['entry'] = True
    return model


def _code_pattern_findings(found: dict) -> list:
    """Находки для рендера из подсказок детектора: warn/minor на якоре паттерна.

    Поле `scenario` — метка инстанса на том же якоре (файл+строка), если инстанс там есть: обзор
    раскрашивает сценарий по худшей находке его метки. Иначе пустая строка — подсветка не нужна.
    """
    labels = {(item['file'], item['line']): f"{item['name_ru']} ({item['confidence']})"
              for item in found['instances']}
    return [{'kind': 'pattern', 'level': hint['level'],
             'scenario': labels.get((hint['file'], hint['line']), ''),
             'text': hint['text'], 'file': hint['file'], 'line': hint['line']}
            for hint in found['hints']]


def _code_pattern_extra(found: dict, facts: dict, texts: dict, root: str) -> str:
    """Видимый блок «Найденные паттерны» — в начало главной колонки страницы (`extra` рендера).

    Без него дефолтный вид страницы показывает только карточки файлов: имена паттернов,
    уверенность, классы и улики живут в JSON-скрипте данных и человеку не видны. Группировка —
    по паттерну: шапка несёт имена, категорию и иконку ⓘ с описанием паттерна подсказкой title,
    карточки под ней — инстансы (бейдж уверенности, якорь со ссылкой в IDE, классы-чипы,
    реализации контрактов, улики со ссылками).
    """
    instances = found['instances']
    if not instances:
        return ''
    ctx = _CodePatternCtx(facts, texts)
    # Шапка: какой проект/репозиторий/ветка разобраны — без неё видно только имя папки.
    top = project_git(root, 'rev-parse', '--show-toplevel') or root
    remote = project_git(root, 'config', '--get', 'remote.origin.url')
    branch = project_git(root, 'rev-parse', '--abbrev-ref', 'HEAD')
    repo_icon = ('<svg class="pattern-repo-ico" width="14" height="14" viewBox="0 0 16 16" '
                 'aria-hidden="true"><path fill="currentColor" d="M2 2.5A2.5 2.5 0 0 1 4.5 0h8.75a.75.75 0 0 1 '
                 '.75.75v12.5a.75.75 0 0 1-.75.75h-2.5a.75.75 0 0 1 0-1.5h1.75v-2h-8a1 1 0 0 0-.714 1.7.75.75 0 1 '
                 '1-1.072 1.05A2.495 2.495 0 0 1 2 11.5Zm10.5-1h-8a1 1 0 0 0-1 1v6.708A2.486 2.486 0 0 1 4.5 9h8ZM5 '
                 '12.25a.25.25 0 0 1 .25-.25h3.5a.25.25 0 0 1 .25.25v3.25a.25.25 0 0 1-.4.2l-1.45-1.087a.25.25 0 0 '
                 '0-.3 0L5.4 15.7a.25.25 0 0 1-.4-.2Z"/></svg>')
    repo_head = ('<div class="pattern-repo"><span class="pattern-project">'
                 + html.escape(Path(top).name) + '</span>'
                 + ' · <span class="pattern-repo-url" title="репозиторий: '
                 + html.escape(remote or '—', quote=True) + '">' + repo_icon
                 + html.escape(remote or '—') + '</span>'
                 + ' · <span class="pattern-branch">ветка: ' + html.escape(branch or '—')
                 + '</span></div>')
    # Род из исходников (`extends`+`implements`) в форме фактов: по нему схема рисует реализации.
    rfacts = {'classes': {name: cls['parents'] for name, cls in ctx.classes.items()}}
    groups = {}
    for item in instances:
        groups.setdefault(item['id'], []).append(item)
    cards = []
    for items in groups.values():
        first = items[0]
        head = ('<div class="pattern-head"><span class="pattern-name">'
                + html.escape(first['name_en']) + '</span><span class="pattern-ru">'
                + html.escape(first['name_ru']) + '</span><span class="pattern-cat">'
                + html.escape(CODE_PATTERN_CATEGORIES.get(first['category'], first['category']))
                + '</span><span class="pattern-info" title="'
                + html.escape(CODE_PATTERN_DESCS.get(first['id'], ''), quote=True) + '">ⓘ</span></div>')
        cards.append('<div class="pattern">' + head
                     + ''.join(_code_pattern_card(item, ctx, root, rfacts) for item in items) + '</div>')
    sub = f'инстансов {len(instances)}, паттернов {len(groups)}'
    if found['hints']:
        sub += f', подсказок {len(found["hints"])} — они в карточках файлов'
    return ('<section class="patterns" id="patterns" aria-labelledby="patterns-h">' + repo_head
            + '<h2 id="patterns-h">'
            'Найденные паттерны: всего ' + sub + '</h2>' + ''.join(cards) + '</section>')


def _code_pattern_card(item: dict, ctx: '_CodePatternCtx', root: str, rfacts: dict = None) -> str:
    """Карточка инстанса: бейдж уверенности, якорь, классы, блок-схема состава, реализации, улики.

    Схема (`code_pattern_render_diagram`) — в `<pre class="mermaid">`: на странице её рисует
    JS отрисовки статичных блоков (`code_map_render_tree`), во фрагменте без скрипта Mermaid
    остаётся видимым исходник схемы — это документированный вид артефакта.
    """
    rel = _code_pattern_rel(item['file'], root)
    why = CODE_PATTERN_CONFIDENCE_WHY.get(item['confidence'], '')
    levels = ', '.join(e.get('level', '') for e in item.get('evidence') or [])
    conf_title = html.escape(f'{why} Улики этого инстанса: {levels}.', quote=True)
    top = (f'<div class="pattern-top"><span class="pattern-conf {item["confidence"]}" '
           f'title="{conf_title}">'
           f'{CODE_PATTERN_CONFIDENCE.get(item["confidence"], item["confidence"])}</span>'
           + _code_pattern_link(item['file'], item['line'], f'{Path(rel).name}:{item["line"]}'))
    chips = ''.join(f'<span class="pattern-chip">{html.escape(name)}</span>' for name in item['classes'])
    diagram = code_pattern_render_diagram(item, rfacts)
    return ('<div class="pattern-card">' + top
            + ('</div><div class="pattern-cls">' + chips if chips else '')
            + '</div>'
            + (f'<div class="pattern-diagram"><pre class="mermaid">{html.escape(diagram)}</pre></div>'
               if diagram else '')
            + _code_pattern_impls(item, ctx)
            + '<ul class="pattern-ev">' + ''.join(
                f'<li>{html.escape(cue["text"])} {_code_pattern_link(cue["file"], cue["line"])}</li>'
                for cue in item['evidence']) + '</ul></div>')


def _code_pattern_impls(item: dict, ctx: '_CodePatternCtx') -> str:
    """Реализации контрактов инстанса в разобранном дереве: состав стратегии или декоратора виден целиком.

    Контракт — имя из классов инстанса или предок его класса; род читается тем же механизмом,
    что и детекция (`_CodePatternCtx`: `extends`/`implements` из исходника — грабля 5 дока).
    Строку даём только когда реализации нашлись в дереве.
    """
    rows, seen = [], set()
    for name in item['classes']:
        cls = ctx.classes.get(name)
        for base in [name] + (list(cls['parents']) if cls else []):
            if base in seen:
                continue
            seen.add(base)
            if not ctx.contract(base):
                continue
            concrete = sorted(other for other in ctx.implementors(base) if other not in item['classes'])
            if not concrete:
                continue
            rows.append('<div class="pattern-cls"><span class="pattern-en">реализации «' + html.escape(base)
                        + '»:</span>' + ''.join(
                            f'<span class="pattern-chip">{html.escape(other)}</span>'
                            + _code_pattern_link(ctx.classes[other]['file'], ctx.classes[other]['line'])
                            for other in concrete if other in ctx.classes) + '</div>')
    return ''.join(rows)


def _code_pattern_link(file: str, line: int, text: str = '') -> str:
    """Ссылка в IDE как в дереве файлов: `CODE_MAP_RENDER_TREE_IDE?file=…&line=…` на строке `line`."""
    href = f'{CODE_MAP_RENDER_TREE_IDE}?file={quote(file, safe="")}&line={line}'
    return (f'<a class="ln" target="_blank" rel="noopener" title="открыть в IDE" '
            f'href="{html.escape(href, quote=True)}">{html.escape(text or f":{line}")}</a>')


def _code_pattern_rel(path: str, root: str) -> str:
    """Путь к файлу словами от корня разбора; вне корня — как есть."""
    try:
        return str(Path(path).relative_to(root)) if root else path
    except ValueError:
        return path


def _main() -> int:
    parser = argparse.ArgumentParser(description='архитектурные паттерны кода — отчёт в форме code_map')
    parser.add_argument('paths', nargs='+', help='файлы или каталоги с кодом')
    parser.add_argument('--out', default='', help='каталог результата; по умолчанию '
                    '<проект>/.clacoto/report/<имя папки>, вне раскладки — ~/.cache/clacoto/report')
    parser.add_argument('--title', default='', help='заголовок; по умолчанию имя папки')
    parser.add_argument('--png', action='store_true', help='снять кадр страницы в index.png')
    parser.add_argument('--json', action='store_true', help='инстансы и подсказки JSON в stdout')
    args = parser.parse_args()
    missing = [path for path in args.paths if not Path(path).exists()]
    if missing:
        print(f'ошибка: нет такого пути: {", ".join(missing)}', file=sys.stderr)
        return 2
    result = code_pattern(args.paths, args.out, args.title, args.png)
    if args.json:
        data = json.loads(Path(result['patterns']).read_text(encoding='utf-8'))
        print(json.dumps({'instances': data['instances'], 'hints': data['hints']}, ensure_ascii=False, indent=1))
    print(f"файлов {result['files']} ({', '.join(result['langs']) or '—'}), инстансов {result['instances']}, "
          f"подсказок {result['hints']}")
    print(result['page'])
    return 0


if __name__ == '__main__':
    sys.exit(_main())