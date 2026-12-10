"""Тесты `code_pattern`: отчёт паттернов в форме code_map — файлы, страница, модель.

Сниппеты во временных файлах доказывают полный конвейер: parse → detect → модель → рендер.
Проверяется контракт отчёта (index.html с именами паттернов и деревом файлов, artifact.html —
фрагмент без `<html>`, model.json со сценариями-инстансами, patterns.json с каталогом на 57),
а не внутренности рендера — его форма уже покрыта тестами code_map.
"""
import json
from pathlib import Path

import pytest

pytest.importorskip('tree_sitter_language_pack')

from code_.pattern.code_pattern import code_pattern  # noqa: E402

PHP_FIXTURE = '''<?php
interface ShipmentStrategy { public function cost(float $w): float; }
class FlatRate implements ShipmentStrategy {
    public function cost(float $w): float { return 5.0; }
}
class Weighted implements ShipmentStrategy {
    public function cost(float $w): float { return $w * 2.0; }
}
class ShippingCalculator {
    private ShipmentStrategy $strategy;
    public function __construct(ShipmentStrategy $strategy) { $this->strategy = $strategy; }
    public function quote(float $w): float { return $this->strategy->cost($w); }
}

class OrderRepository {
    private array $rows = [];
    public function save(object $order): void { $this->rows[] = $order; }
    public function find(int $id): ?object { return $this->rows[$id] ?? null; }
    public function all(): array { return $this->rows; }
}

class Logger {
    private static ?Logger $instance = null;
    public static function getInstance(): Logger {
        if (self::$instance === null) { self::$instance = new Logger(); }
        return self::$instance;
    }
}
'''


def _report(tmp_path: Path) -> dict:
    """Собрать отчёт по сниппету и вернуть результат + пути к артефактам."""
    src = tmp_path / 'src'
    src.mkdir()
    (src / 'shipping.php').write_text(PHP_FIXTURE, encoding='utf-8')
    out = tmp_path / 'report'
    result = code_pattern([str(src)], str(out))
    return {'result': result, 'out': out}


def test_report_files_written(tmp_path):
    """Отчёт пишет четыре файла; patterns.json несёт каталог на 57 и инстансы."""
    report = _report(tmp_path)
    out = report['out']
    for name in ('index.html', 'artifact.html', 'model.json', 'patterns.json'):
        assert (out / name).exists(), f'нет файла {name}'
    patterns = json.loads((out / 'patterns.json').read_text(encoding='utf-8'))
    assert patterns['catalog'] == 57
    assert patterns['instances'], 'ожидались инстансы паттернов'
    assert report['result']['instances'] == len(patterns['instances'])
    assert report['result']['hints'] == len(patterns['hints'])


def test_report_model_scenarios(tmp_path):
    """Модель в форме code_map: сценарии — инстансы, ключи не передаются, endpoints — якоря."""
    report = _report(tmp_path)
    model = json.loads((report['out'] / 'model.json').read_text(encoding='utf-8'))['model']
    assert model['scenarios'], 'ожидались сценарии-инстансы'
    for scenario in model['scenarios']:
        assert scenario['label'] and scenario['id']
        assert scenario['steps'], f'у сценария {scenario["id"]} нет шагов'
        for step in scenario['steps']:
            assert step['kind'] == 'external' and step['via']
    assert model['keys'] == {}
    assert model['endpoints'], 'ожидались якоря endpoints'


def test_page_contains_patterns_and_tree(tmp_path):
    """Страница показывает имена паттернов, уверенность, файлы и дерево — как карта кода."""
    report = _report(tmp_path)
    page = Path(report['result']['page']).read_text(encoding='utf-8')
    assert 'Паттерны кода' in page, 'нет заголовка отчёта'
    for name in ('Стратегия', 'Одиночка', 'Репозиторий'):
        assert name in page, f'на странице нет имени паттерна {name}'
    assert 'shipping.php' in page, 'на странице нет дерева файлов'
    assert 'ShippingCalculator' in page, 'на странице нет класса-якоря'


def test_page_patterns_block_visible_outside_data(tmp_path):
    """Блок «Найденные паттерны» — в видимой разметке до JSON-скрипта: имена, чипы, улики со ссылками.

    Грабель прошлого вида: имена паттернов жили только в `<script id="code-map-data">`, и
    дефолтная страница показывала лишь карточки файлов. Здесь — разметка до скрипта данных.
    """
    report = _report(tmp_path)
    page = Path(report['result']['page']).read_text(encoding='utf-8')
    visible = page.split('<script type="application/json"')[0]
    assert 'Найденные паттерны' in visible and 'class="patterns"' in visible
    assert 'Стратегия' in visible and 'Strategy' in visible, 'имени паттерна нет в видимой разметке'
    assert 'pattern-chip">ShippingCalculator<' in visible, 'класса-носителя нет в видимой разметке'
    assert 'pattern-conf high' in visible, 'бейджа уверенности нет'
    assert 'FlatRate' in visible and 'Weighted' in visible, 'реализаций контракта нет — состав не виден'
    assert 'http://localhost:63342/api/file?file=' in visible and '&amp;line=' in visible, \
        'улик со ссылками в IDE нет'


def test_artifact_has_patterns_block(tmp_path):
    """Фрагмент для артефакта несёт тот же видимый блок паттернов."""
    report = _report(tmp_path)
    artifact = Path(report['result']['page']).parent.joinpath('artifact.html').read_text(encoding='utf-8')
    assert 'Найденные паттерны' in artifact


def test_page_pattern_info_icon(tmp_path):
    """У имени паттерна — иконка ⓘ: title содержит описание из каталога, рядом с именем в шапке."""
    import html
    from code_.pattern.code_pattern import CODE_PATTERN_DESCS
    from code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG
    assert len(CODE_PATTERN_DESCS) == len(CODE_PATTERN_CATALOG) == 57
    report = _report(tmp_path)
    page = Path(report['result']['page']).read_text(encoding='utf-8')
    visible = page.split('<script type="application/json"')[0]
    assert '.pattern-info {' in page, 'стиля иконки нет в CSS'
    descs = {entry['name_ru']: entry['desc'] for entry in CODE_PATTERN_CATALOG}
    for name in ('Стратегия', 'Одиночка', 'Репозиторий'):
        title = html.escape(descs[name], quote=True)
        assert f'<span class="pattern-info" title="{title}">ⓘ</span>' in visible, \
            f'у «{name}» нет иконки ⓘ с описанием'
        en = next(e['name_en'] for e in CODE_PATTERN_CATALOG if e['name_ru'] == name)
        head = visible.split(f'<span class="pattern-name">{en}</span>')[1][:400]
        assert 'pattern-info' in head, f'иконка ⓘ у «{name}» стоит не рядом с именем'


def test_no_dir_overview_and_confidence_title(tmp_path):
    """Обзор папок выключен (дерево слева уже показывает файлы); бейдж уверенности объясняет себя."""
    import json as _json
    report = _report(tmp_path)
    page = Path(report['result']['page']).read_text(encoding='utf-8')
    data = _json.loads(page.split('<script type="application/json" id="code-map-data">')[1]
                       .split('</script>')[0].replace('<\\/', '</'))
    assert all(not card.get('views') for card in data['dirs'].values())
    assert 'pattern-conf high" title="' in page or 'pattern-conf medium" title="' in page
    assert 'Уверенность детектора' in page
    assert 'репозиторий:' in page and 'ветка:' in page  # шапка проекта сверху; папка — только в дереве
    assert 'pattern-branch' in page and 'pattern-repo-ico' in page
    assert 'папка:' not in page


def test_artifact_is_fragment(tmp_path):
    """Артефакт — фрагмент для вставки: без `<html>`, но с телом отчёта."""
    report = _report(tmp_path)
    artifact = Path(report['result']['page']).parent.joinpath('artifact.html').read_text(encoding='utf-8')
    assert '<html' not in artifact, 'артефакт не должен быть целой страницей'
    assert artifact.strip(), 'артефакт пуст'


# ————— страница в браузере: статичные схемы рисуются, конвейер code_map не задет —————
#
# Зонд (`web_probe`) гоняет headless Chrome на копии страницы, у которой URL Mermaid заменён на
# заведомо отсутствующий файл — сети тест не требует и ждёт не CDN, а подставной `window.mermaid`
# из seed'а. Тот же контракт, что у настоящего: `initialize`, `render(id, text) → {svg}`,
# `run({nodes})` — рисует переданные узлы.

_STUB_MERMAID = '''
window.__jserr = [];
window.addEventListener('error', function (e) { if (e instanceof ErrorEvent) { window.__jserr.push(String(e.message)); } }, true);
window.__calls = {run: 0, render: 0, kinds: []};
window.mermaid = {
  initialize: function (cfg) { window.__init = cfg; },
  run: function (opts) {
    window.__calls.run++;
    opts.nodes.forEach(function (n) {
      window.__calls.kinds.push(n.closest('.pattern-diagram') ? 'extra' : 'other');
      n.innerHTML = '<svg></svg>';
    });
    return Promise.resolve();
  },
  render: function (id) { window.__calls.render++; return Promise.resolve({svg: '<svg id="' + id + '"></svg>'}); }
};
'''


def _probe_page(tmp_path: Path) -> Path:
    """Копия index.html без CDN-тэга Mermaid (заменён на отсутствующий файл) — чтобы зонд был офлайн."""
    from code_.map.code_map_render import CODE_MAP_RENDER_MERMAID
    page = Path(_report(tmp_path)['result']['page'])
    copy = page.parent / 'probe.html'
    copy.write_text(page.read_text(encoding='utf-8').replace(CODE_MAP_RENDER_MERMAID, './mermaid-absent.js'),
                    encoding='utf-8')
    return copy


def test_page_diagrams_become_svg(tmp_path):
    """Страница в браузере: extra-схемы становятся SVG, хук зовёт run один раз и только по extra-узлам.

    Грабель прошлого вида: хук требовал `window.mermaid` в свою синхронную секунду и при
    незагруженном тэге оставлял схемы текстом навсегда. Здесь: mermaidReady догоняет загрузку,
    `run` вызван ровно раз, узлы — только из `.pattern-diagram`. Обзор папок выключен
    (`dirs=False`), поэтому своих видов у страницы паттернов нет; конвейер вкладок code_map
    проверяется тестами code_map_render_test.
    """
    from web_.web_probe import web_probe
    probe = _probe_page(tmp_path)
    got = web_probe(str(probe), '''
        await new Promise(function (r) { setTimeout(r, 300); });
        var pres = Array.prototype.slice.call(document.querySelectorAll('.pattern-diagram pre.mermaid'));
        return {
          jserr: window.__jserr, init: window.__init || null, runCalls: window.__calls.run,
          renderCalls: window.__calls.render, kinds: window.__calls.kinds,
          svgOf: pres.map(function (p) { return !!p.querySelector('svg'); }),
          viewSvg: !!document.querySelector('.logic svg')
        };
    ''', seed_js=_STUB_MERMAID)
    assert not got['jserr'], f'страница сыпет JS-ошибками: {got["jserr"]}'
    assert got['init'] == {'startOnLoad': False, 'securityLevel': 'strict'}, \
        'initialize должен выключать автозапуск: иначе pre.mermaid прогонится вторым разом'
    assert got['svgOf'] and all(got['svgOf']), f'extra-схемы не дорисовались до SVG: {got["svgOf"]}'
    assert got['runCalls'] == 1 and set(got['kinds']) == {'extra'}, \
        f'хук должен звать run один раз и только по extra-узлам: {got}'
    # Конвейер вкладок code_map проверяется своими тестами code_map_render_test; здесь страница
    # паттернов с выключенным обзором папок (dirs=False) своих видов не имеет — только extra-схемы.
    assert got['renderCalls'] == 0 and not got['viewSvg'], 'у страницы паттернов не должно быть обзора папок'


def test_page_survives_without_mermaid(tmp_path):
    """Без Mermaid страница живёт: ни Uncaught ReferenceError, ни мусора — схемы остаются исходником.

    Грабель прошлого вида: тэг Mermaid не дошёл (сеть/CDN) — и следующая строка
    `mermaid.initialize(...)` роняла всю страницу ReferenceError'ом, а статичные блоки навечно
    оставались текстом. Теперь инициализация под `if (window.mermaid)`, схемы — читаемый исходник.
    """
    from web_.web_probe import web_probe
    probe = _probe_page(tmp_path)
    got = web_probe(str(probe), '''
        await new Promise(function (r) { setTimeout(r, 300); });
        var pres = Array.prototype.slice.call(document.querySelectorAll('.pattern-diagram pre.mermaid'));
        return {
          jserr: window.__jserr,
          raw: pres.map(function (p) { return !p.querySelector('svg') && p.textContent.indexOf('flowchart') >= 0; }),
          tree: !!document.querySelector('.tree')
        };
    ''', seed_js='window.__jserr=[]; window.addEventListener("error", '
                'function (e) { if (e instanceof ErrorEvent) { window.__jserr.push(String(e.message)); } }, true);')
    assert not got['jserr'], f'без Mermaid страница упала: {got["jserr"]}'
    assert got['tree'], 'дерево не собралось — JS страницы умер'
    assert got['raw'] and all(got['raw']), 'без Mermaid схемы обязаны остаться читаемым исходником'