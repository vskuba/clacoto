"""Тесты `tool_find` на корнях проекта: метки, строка запуска, ранг, карта (без сети).

Фикстуры — временные деревья: `proj/src/` (проектный корень, чьи подкаталоги —
namespace-ы) и `pym/` (поддельный общий слой). Настоящий clacoto в этих тестах
не сканируется, кроме контрактного вызова из CLI и нескольких замеров на живом
репозитории: они держат те формулировки, из-за которых поиск правился.
"""
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tool_.tool_find import (TOOL_FIND_LIMIT, TOOL_FIND_ROOTS_ENV, tool_find,
                             tool_find_card, tool_find_map, tool_find_semantic_needed,
                             tool_find_text)
import tool_.tool_find as tf_module
import tool_.tool_find_steps as steps_module

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def project(tmp_path):
    """Проектный корень `proj/src` с namespace-ами `ci_` и `db_` и `bin/cai` рядом."""
    base = tmp_path / 'proj'
    _write(base / 'src/ci_/acme_ci_which.py', '''
        def acme_ci_which(repo):
            """Показать, какой CI собирает этот репозиторий."""
    ''')
    _write(base / 'src/db_/db_query.py', '''
        def db_query(sql):
            """Разовый запрос к базе."""
    ''')
    _write(base / 'bin/cai', '#!/bin/sh\n')
    (base / '.git').mkdir()  # git toplevel: по нему авто-поиск находит `src` сам
    return base / 'src'


@pytest.fixture
def layer(tmp_path):
    """Поддельный общий слой `shared/pym` с одним namespace."""
    base = tmp_path / 'shared' / 'pym'
    _write(base / 'ns_/ns_thing.py', '''
        def ns_thing(x):
            """Ровно ничего полезного."""
    ''')
    return base


@pytest.fixture(autouse=True)
def _no_env_roots(monkeypatch):
    """Переменная окружения чужой машины не должна подмешивать свои корни в тесты."""
    monkeypatch.delenv(TOOL_FIND_ROOTS_ENV, raising=False)


@pytest.fixture(autouse=True)
def _no_cwd_project(tmp_path, monkeypatch):
    """Авто-корень смотрит в cwd: тесты не подбирают git toplevel, откуда их запустили."""
    monkeypatch.chdir(tmp_path)


def _write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body), encoding='utf-8')


def test_project_hit_found_with_tag_and_run(project, layer):
    """Находка своего корня помечена корнем; вход упразднён, `bin/cai` — не примета
    перехода: модуль зовётся как обычный пакет."""
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['root'] == 'proj/src'
    assert hit['run'] == 'python3 -m ci_.acme_ci_which'


def test_run_line_is_python3_m_without_bin_cai(project, layer):
    """Без `bin/cai` рядом с корнем модуль зовут как обычный пакет."""
    (project.parent / 'bin/cai').unlink()
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['run'] == 'python3 -m ci_.acme_ci_which'


def test_run_line_names_any_single_bin_script(project, layer):
    """Одинокий скрипт в `bin` точкой входа не считается: строка — `python3 -m`."""
    (project.parent / 'bin/cai').unlink()
    _write(project.parent / 'bin/proj', '#!/bin/sh\n')
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['run'] == 'python3 -m ci_.acme_ci_which'


def test_run_line_prefers_namespace_dispatcher_among_scripts(project, layer):
    """Полумигрированный проект: `.clacoto/bin/cct` — примета перехода, зовём `cct`."""
    _write(project.parent / 'bin/cai', '#!/bin/sh\nexec python -m tool_.tool_find "$@"\n')
    _write(project.parent / '.clacoto/bin/cct',
           '#!/bin/sh\nexec python3 -m project_.project_tools --root . "$@"\n')
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['run'] == 'cct ci_.acme_ci_which'


def test_run_line_is_python3_m_when_bin_ambiguous(project, layer):
    """Скрипты в `bin` без узнаваемых имён входа ничего не меняют: `python3 -m`."""
    _write(project.parent / 'bin/cai', '#!/bin/sh\nexec python -m tool_.tool_find "$@"\n')
    _write(project.parent / 'bin/zzz', '#!/bin/sh\nexec python -m tool_.tool_recipe_show\n')
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['run'] == 'python3 -m ci_.acme_ci_which'


def test_run_line_of_layer_submodule_uses_project_entry(tmp_path):
    """Submodule-раскладка: слой под `.clacoto/core` — строка запуска ведёт от `cct`."""
    mods = tmp_path / 'proj/.clacoto/core'
    _write(mods / 'tool_/tool_x.py', 'def tool_x():\n    """Открыть портал."""\n')
    assert tf_module._bin_runner(mods) == 'cct'


def test_run_line_prefers_the_common_entry_name(project, layer):
    """`bin/project_ai` — примета перехода: строка запуска уже общая, `cct`."""
    (project.parent / 'bin/cai').unlink()
    _write(project.parent / 'bin/project_ai',
           '#!/bin/sh\nexec python3 -m project_.project_tools --root . "$@"\n')
    _write(project.parent / 'bin/zzz', '#!/bin/sh\nexec python -m tool_.tool_recipe_show\n')
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    hit = next(h for h in hits if h['name'] == 'acme_ci_which')
    assert hit['run'] == 'cct ci_.acme_ci_which'


def test_runner_argument_beats_bin_folder(project, layer):
    """Поисковый класс назвал точку входа — берут её, до `bin` дела нет."""
    assert tf_module._run(project, 'ci_/acme_ci_which.py', runner='cct') == \
        'cct ci_.acme_ci_which'


def test_env_roots_reach_tool_find_without_code_changes(project, layer, monkeypatch):
    """`TOOL_FIND_ROOTS` читается самой функцией: хукам правок не нужно."""
    monkeypatch.setenv(TOOL_FIND_ROOTS_ENV, str(project))
    hits = tool_find('какой репозиторий', root=layer)
    assert any(h['name'] == 'acme_ci_which' for h in hits)


def test_same_root_from_cli_and_env_counted_once(project, layer, monkeypatch):
    """Один путь из `--root` и из переменной — один корень, а не дубль описи."""
    monkeypatch.setenv(TOOL_FIND_ROOTS_ENV, str(project))
    chart = tool_find_map(root=layer, roots=[project])
    assert [part['tag'] for part in chart['roots']].count('proj/src') == 1


def test_tie_prefers_project_root(tmp_path):
    """При равном весе находка проектного корня идёт выше такой же из общего слоя."""
    same = '''
        def db_query(sql):
            """Разовый запрос к базе."""
    '''
    project = tmp_path / 'proj/src'
    layer = tmp_path / 'shared/pym'
    _write(project / 'db_/db_query.py', same)
    _write(layer / 'db_/db_query.py', same)

    hits = tool_find('разовый запрос к базе', root=layer, roots=[project])
    assert hits[0]['root'] == 'proj/src'
    assert hits[0]['score'] == hits[1]['score']
    assert hits[1]['root'].endswith('/pym')


def test_missing_and_empty_roots_warn_once_not_raise(tmp_path, layer, capsys):
    """Нет корня или он пуст — одна строка предупреждения, выдача из остального цела."""
    empty = tmp_path / 'empty'
    empty.mkdir()
    hits = tool_find('полезного', root=layer, roots=[tmp_path / 'ghost', empty])

    err = capsys.readouterr().err
    assert err.count('Roots skipped') == 1
    assert 'ghost' in err and str(empty) in err
    assert any(h['name'] == 'ns_thing' for h in hits)


def test_declaration_only_root_is_quiet(tmp_path, layer, capsys):
    """Корень с одним объявлением поиска — молчание: core-only проекту не о чем предупреждать.

    `.clacoto/tools` заведён переносом ради `clacoto_/clacoto_find.py`; тем в проекте
    ещё нет. Пустой корень без объявлений — по-прежнему ошибка раскладки, ему
    предупреждение сохраняется (он в `test_missing_and_empty_roots_warn_once_not_raise`).
    """
    declared = tmp_path / 'declared'
    empty = tmp_path / 'empty'
    _write(declared / 'clacoto_' / 'clacoto_find.py', '"""Поиск проекта."""\n')
    empty.mkdir()

    hits = tool_find('полезного', root=layer, roots=[declared, empty])

    err = capsys.readouterr().err
    assert str(declared) not in err          # объявленный корень — не «пустой»
    assert str(empty) in err and 'Roots skipped' in err   # а настоящий пустой — по-прежнему
    assert any(h['name'] == 'ns_thing' for h in hits)


def test_map_lists_namespaces_per_root(project, layer):
    """`--map` раскладывает namespace-ы по корням, а не сваливает в одну кучу."""
    chart = tool_find_map(root=layer, roots=[project])
    by_tag = {part['tag']: part['namespaces'] for part in chart['roots']}
    assert by_tag['proj/src'] == [('ci_', 1, 0), ('db_', 1, 0)]
    assert by_tag['shared/pym'] == [('ns_', 1, 0)]


def test_without_roots_records_keep_old_shape(layer):
    """Без дополнительных корней записи ровно прежние: ни `root`, ни `run`."""
    hits = tool_find('полезного', root=layer)
    assert hits
    assert all('root' not in h and 'run' not in h for h in hits)
    chart = tool_find_map(root=layer)
    assert chart['namespaces'] == [('ns_', 1, 0)]


def test_contract_cli_from_project_dir(project, tmp_path):
    """Контракт: `cd <project> && PYTHONPATH=src:clacoto python3 -m tool_.tool_find --root src`."""
    proc = subprocess.run(
        [sys.executable, '-m', 'tool_.tool_find', '--root', 'src', 'какой репозиторий'],
        cwd=project.parent, env={'PYTHONPATH': f'src:{REPO}', 'TOOL_USAGE_OFF': '1'},
        capture_output=True, text=True, timeout=120)

    assert proc.returncode == 0, proc.stderr
    assert 'ci_/acme_ci_which.py' in proc.stdout
    assert '[proj/src]' in proc.stdout
    assert 'python3 -m ci_.acme_ci_which' in proc.stdout


@pytest.mark.skipif(sys.platform == 'win32', reason='нет /dev/zero')
def test_device_symlink_in_root_is_not_read(project, layer):
    """Ссылка на устройство внутри корня не выкачивает память: опись читает обычные файлы."""
    (project / 'ghost_').mkdir()
    (project / 'ghost_/zero.py').symlink_to('/dev/zero')
    hits = tool_find('какой репозиторий', root=layer, roots=[project])
    assert any(h['name'] == 'acme_ci_which' for h in hits)


def test_roots_single_string_is_not_split(project, layer):
    """Один корень, переданный строкой, — путь, а не список букв пути."""
    hits = tool_find('какой репозиторий', root=layer, roots=str(project))
    assert any(h['name'] == 'acme_ci_which' for h in hits)


def test_namespace_named_like_a_py_modules_one_is_not_swallowed(tmp_path):
    """Namespace с именем, которое есть и в общем слое (`deploy_`), не тонет в дубле.

    Так индексировался корень проекта в проверке со стороны `bin/cai`: `ci_` пропадал,
    когда корень терялся до обхода (строка `roots` перебиралась посимвольно). Проверка
    держит и это: путь `where` в двух корнях одинаков — но в выдаче обе копии.
    """
    same = '''
        def deploy_query(sql):
            """Разовый запрос к базе проекта."""
    '''
    project = tmp_path / 'proj/src'
    layer = tmp_path / 'shared/pym'
    _write(project / 'deploy_/deploy_query.py', same)  # имя namespace есть и в clacoto
    _write(layer / 'deploy_/deploy_query.py', same)

    hits = tool_find('разовый запрос к базе', root=layer, roots=[project])
    copies = [h for h in hits if h['name'] == 'deploy_query']
    assert len(copies) == 2
    assert copies[0]['root'] == 'proj/src'
    assert copies[1]['root'].endswith('/pym')
    assert copies[0]['where'] == copies[1]['where'] == 'deploy_/deploy_query.py'

    hits = tool_find('разовый запрос к базе', root=layer, roots=str(project))
    assert len([h for h in hits if h['name'] == 'deploy_query']) == 2


# ————— доводка лексического совпадения: фразы, окончания, синонимы, тесты —————


def test_search_phrase_line_outranks_plain_mention(tmp_path):
    """Строка «Ищут словами: …» весит больше, чем то же слово просто в описании."""
    layer = tmp_path / 'pym'
    _write(layer / 'aa_/aa_grinder.py', '''
        def aa_grinder(doc):
            """Измельчитель бумаги.

            Ищут словами: перетереть макулатуру.
            """
    ''')
    _write(layer / 'bb_/bb_waste.py', '''
        def bb_waste(doc):
            """Макулатура как она есть."""
    ''')

    hits = tool_find('перетереть макулатуру', root=layer)
    assert [h['name'] for h in hits[:2]] == ['aa_grinder', 'bb_waste']


def test_stemming_matches_forms_without_common_index():
    """Падеж и лицо — то же слово: после снятия окончания корни равны."""
    from tool_.tool_find import _kinship, _stem

    assert _stem('подключиться') == 'подключи'
    assert _kinship('вкладку', 'вкладки') == 1.0
    assert _kinship('зависшую', 'зависшая') == 1.0
    assert _kinship('закрыть', 'закрывается') >= 0.85  # чередование корней — начало общее


def test_synonym_group_links_words_without_common_root(tmp_path):
    """«Зависшую» находит «не отвечают»: между ними нет ни одного общего корня."""
    layer = tmp_path / 'pym'
    _write(layer / 'cz_/cz_check.py', '''
        def cz_check(page):
            """Проверить вкладки, которые не отвечают."""
    ''')

    hits = tool_find('зависшую вкладку браузера', root=layer)
    assert hits[0]['name'] == 'cz_check'
    assert hits[0]['coverage'] > 0.3  # synonym coverage counts discounted: warning stays honest


def test_test_function_stays_out_and_lends_no_weight(tmp_path):
    """Тест из выдачи убран, и модуль его словами не находится: только своим докстрингом."""
    layer = tmp_path / 'pym'
    _write(layer / 'qz_/qz_do.py', '''
        def qz_do(page):
            """Делает дело молча — описание ничего не обещает."""
    ''')
    _write(layer / 'qz_/qz_do_test.py', '''
        def test_qz_do_closes_stuck():
            """Зависшая вкладка закрывается, живая остаётся."""
    ''')

    hits = tool_find('зависшая вкладка закрывается', root=layer)
    names = [h['name'] for h in hits]
    assert not [h for h in hits if h['name'].startswith('test_')
                or h['where'].endswith('_test.py')]
    assert 'qz_do' not in names  # слова теста модулю не передаются (замер §6.1)

    shown = tool_find('зависшая вкладка закрывается', root=layer, tests=True)
    assert 'test_qz_do_closes_stuck' in [h['name'] for h in shown]


def test_pytest_named_test_file_stays_out(tmp_path):
    """Файл `test_*.py` — тест при любом имени функции: ни в выдаче, ни в весах."""
    layer = tmp_path / 'pym'
    _write(layer / 'qz_/qz_do.py', '''
        def qz_do(page):
            """Делает дело молча — описание ничего не обещает."""
    ''')
    _write(layer / 'qz_/test_qz_do.py', '''
        def answers_are_keyed_by_targets():
            """Зависшая вкладка закрывается, живая остаётся."""
    ''')

    hits = tool_find('зависшая вкладка закрывается', root=layer)
    assert not [h for h in hits if h['where'].endswith('test_qz_do.py')]

    shown = tool_find('зависшая вкладка закрывается', root=layer, tests=True)
    assert 'answers_are_keyed_by_targets' in [h['name'] for h in shown]


# ————— живые формулировки на настоящем репозитории: из-за них и правился поиск —————


def test_stuck_tab_query_leads_to_the_real_closer():
    """«Закрыть зависшую вкладку браузера» ведёт к функции, а не к тесту про неё."""
    hits = tool_find('закрыть зависшую вкладку браузера')

    assert 'browser_cdp_unstick' in [h['name'] for h in hits[:3]]
    assert not [h for h in hits if h['name'].startswith('test_')
                or h['where'].endswith('_test.py')]


def test_cdp_connect_query_covers_unstick_and_meet():
    """«Подключиться к Chrome по CDP и прочитать страницу» — про браузер, не про adb.

    В тройке обе части запроса: подключение по CDP — `browser_cdp_unstick`, чтение
    страницы — `browser_tab_open`/`browser_tab_read`, которые и подключаются к живому
    Chrome по порту, и читают страницу. `browser_cdp_unresponsive` — диагностика
    связи, не чтение: он сразу за тройкой (а в шаге цепочки «подключение» — в «ещё»).
    """
    hits = tool_find('подключиться к Chrome по CDP и прочитать страницу')
    top = [h['name'] for h in hits[:3]]

    assert 'browser_cdp_unstick' in top
    assert any(h in ('browser_tab_open', 'browser_tab_read') for h in top)
    assert 'browser_cdp_unresponsive' in [h['name'] for h in hits[:4]]
    assert not [h for h in top if h.startswith('adb_')]
    assert any(h['where'].endswith('browser_/browser_meet.py') for h in hits)


def test_meet_query_leads_with_join():
    """«Войти в Google Meet и включить субтитры» — первым идёт сам вход."""
    hits = tool_find('войти в Google Meet и включить субтитры')
    assert hits[0]['name'] == 'browser_meet_join'


def test_whisper_query_stays_honest_about_a_missing_tool():
    """Whisper-распознавания в слое нет: запрос не должен уверенно (≥90%) находить чужое; микрофон без распознавания в тройку не попадает."""
    hits = tool_find('распознавание речи whisper')

    assert not hits or hits[0]['coverage'] < 0.9
    assert 'microphone_create_microphone' not in [h['name'] for h in hits[:3]]


# ————— авто-корень, заголовок, вес в скобках, ё, служебные точки (ретро 1201) —————


def test_auto_root_from_cwd_when_no_roots_given(layer, tmp_path, monkeypatch):
    """Ни `--root`, ни переменной: поиск сам берёт `src` git toplevel-а от cwd."""
    proj = tmp_path / 'auto'
    _write(proj / 'src/dash_/dash_login.py', '''
        def dash_login(env):
            """Войти в дашборд и вернуть профиль с кукой сессии."""
    ''')
    (proj / '.git').mkdir()
    monkeypatch.chdir(proj)

    hits = tool_find('войти в дашборд', root=layer)
    hit = next(h for h in hits if h['name'] == 'dash_login')
    assert hit['root'] == 'auto/src'
    assert hit['run'] == 'python3 -m dash_.dash_login'
    assert hits[0] is hit  # свой корень виден без наводящих аргументов, а не где-нибудь


def test_given_or_env_roots_switch_off_autodiscovery(project, layer, tmp_path, monkeypatch):
    """Раз корни переданы — cwd своего проекта не подмешивается: порядок решает человек."""
    proj = tmp_path / 'auto'
    _write(proj / 'src/dash_/dash_login.py', '''
        def dash_login(env):
            """Войти в дашборд и вернуть профиль с кукой сессии."""
    ''')
    (proj / '.git').mkdir()
    monkeypatch.chdir(proj)

    hits = tool_find('войти в дашборд', root=layer, roots=[project])
    assert not any(h['name'] == 'dash_login' for h in hits)

    monkeypatch.setenv(TOOL_FIND_ROOTS_ENV, str(project))
    hits = tool_find('войти в дашборд', root=layer)
    assert not any(h['name'] == 'dash_login' for h in hits)


def test_autodiscovery_quiet_without_git_or_namespaces(layer, tmp_path, monkeypatch, capsys):
    """Каталог без git или без `src` с namespace-ами — молчание, не предупреждение."""
    plain = tmp_path / 'plain'
    (plain / '.git').mkdir(parents=True)
    (plain / 'src' / 'tools').mkdir(parents=True)  # `src` есть, namespace-ов в нём нет
    monkeypatch.chdir(plain)
    assert all('root' not in h for h in tool_find('полезного', root=layer))

    (tmp_path / 'nogit').mkdir()
    monkeypatch.chdir(tmp_path / 'nogit')
    hits = tool_find('полезного', root=layer)
    assert hits and all('root' not in h for h in hits)  # один общий слой, выдача как раньше
    assert 'Roots skipped' not in capsys.readouterr().err


def test_dot_dir_copies_are_not_indexed(layer):
    """Копия модуля под `.claude/worktrees` в выдаче не дублирует оригинал.

    Чужие выкладки той же библиотеки (рабочие деревья git) — не инструменты:
    обход срезает любую папку с точки, дублей `claude_/…` из них не набирается.
    """
    _write(layer / 'ns_/.claude/worktrees/br_/ns_/ns_thing.py', '''
        def ns_thing(x):
            """Ровно ничего полезного."""
    ''')

    hits = tool_find('полезного', root=layer)
    copies = [h for h in hits if h['name'] == 'ns_thing']
    assert len(copies) == 1
    assert not any('.claude' in h['where'] for h in hits)


def test_cli_from_project_without_root_prints_roots_and_weights(project):
    """Контракт ретро-лога: из проекта без `--root` виден свой `src`, корни — в заголовке.

    Числа в скобках — `weight`, он же ключ порядка: обязан идти по убыванию, иначе
    «67% третьей после 64%» читается как сломанная сортировка.
    """
    proc = subprocess.run(
        [sys.executable, '-m', 'tool_.tool_find', 'какой репозиторий CI'],
        cwd=project.parent, env={'PYTHONPATH': str(REPO), 'TOOL_USAGE_OFF': '1'},
        capture_output=True, text=True, timeout=120)

    assert proc.returncode == 0, proc.stderr
    head = proc.stdout.splitlines()[0]
    assert head.startswith('Search roots:') and '[proj/src]' in head
    assert 'ci_/acme_ci_which.py' in proc.stdout
    assert 'python3 -m ci_.acme_ci_which' in proc.stdout
    weights = [float(n) for n in re.findall(r'\(weight ([\d.]+)\)', proc.stdout)]
    assert weights and weights == sorted(weights, reverse=True)


def test_weight_orders_the_hits(layer, tmp_path):
    """Порядок выдачи — по убыванию `weight`, того же числа, что печатает CLI."""
    _write(layer / 'ns2_/ns2_echo.py', '''
        def ns2_echo(x):
            """Кивает вскользь.

            Упомянут один раз полезного — веса поля не набегает.
            """
    ''')
    hits = tool_find('полезного', root=layer)
    assert hits and all('weight' in h for h in hits)
    assert [h['weight'] for h in hits] == sorted((h['weight'] for h in hits), reverse=True)


def test_yo_folds_to_ye_in_query_and_inventory(layer):
    """`отчета` находит `отчёт`: клавиша `ё` не условие поиска — ни в корпусе, ни в запросе.

    Слово запроса без записи в ru→en карте — перевод не подменяет исходные токены, и
    точность совпадения проверяет само сложение `ё`→`е` на обеих сторонах.
    """
    _write(layer / 'ns2_/ns2_report.py', '''
        def ns2_report(x):
            """Чертёж линии."""
    ''')
    hits = tool_find('чертёж', root=layer)   # ё в запросе — сложение ждёт и в корпусе
    hit = next(h for h in hits if h['name'] == 'ns2_report')
    assert hit['coverage'] == 1.0


def test_rare_word_outweighs_the_frequent_one(layer):
    """Редкое слово запроса — признак, частое — фон: вклад совпадения весится редкостью.

    Слова без записи в ru→en карте — перевод не подменяет токены запроса, и редкость
    решает порядок сама: «схема» одна на опись, «таблица» — шесть.
    """
    for n in range(1, 7):                                  # «таблица» — частое: шесть записей
        _write(layer / f'q_/q{n}_tab.py', f'''
            def q{n}_tab(x):
                """Таблица значений в чате."""
        ''')
    _write(layer / 'z_/z_schem.py', '''
        def z_schem(x):
            """Схема потока данных."""                           # «схема» — одна запись на опись
    ''')

    hits = tool_find('таблица схема', root=layer)
    assert hits[0]['name'] == 'z_schem'                 # редкое слово вынесло схему наверх


def test_word_rarity_is_one_for_all_its_forms(layer):
    """Редкость — у слова запроса, а не у формы: записи, подошедшие одному слову
    разными формами, не расталкиваются частотой этих форм — порядок равных где-то
    решает алфавит, а не то, какая падежная форма где чаще встретилась."""
    _write(layer / 'a_/a_form.py', '''
        def a_form(x):
            """Картинка в файл."""                       # форма «картинка» — одна запись
    ''')
    _write(layer / 'b_/b_form.py', '''
        def b_form(x):
            """Картинкой в чат."""                       # форма «картинкой» — частая
    ''')
    for n in range(1, 6):
        _write(layer / f'z_/z{n}_form.py', f'''
            def z{n}_form(x):
                """Картинкой в тему."""
        ''')

    hits = tool_find('картинка', root=layer)
    a = next(h for h in hits if h['name'] == 'a_form')
    b = next(h for h in hits if h['name'] == 'b_form')
    assert a['score'] == pytest.approx(b['score'])     # множитель один на оба совпадения
    assert hits.index(a) < hits.index(b)               # и равные не переставляет df форм


def test_pronoun_is_not_a_search_word(layer):
    """Местоимение — не слово: по одному «они» опись молчит, и в запросе оно веса не даёт."""
    _write(layer / 'a_/a_cache.py', '''
        def a_cache(x):
            """Они, они, они — просто кэш."""
    ''')
    _write(layer / 'b_/b_cache.py', '''
        def b_cache(x):
            """Просто кэш."""
    ''')

    assert tool_find('они', root=layer) == []          # одно местоимение — пустая рука
    hits = tool_find('кэш они', root=layer)
    a = next(h for h in hits if h['name'] == 'a_cache')
    b = next(h for h in hits if h['name'] == 'b_cache')
    assert a['score'] == pytest.approx(b['score'])     # «они» в докстринге не тянет вверх


def test_cli_multi_step_answers_chain(monkeypatch, capsys):
    """Общий CLI — тот же закон, что у проектного входа: многошаговый запрос — цепочка, не мешок слов."""
    calls = _cli_layer(monkeypatch, {'базе': [_rec('db_query', 'db_/db_query.py')],
                                     'консоль': [_rec('browser_open', 'browser_/browser_open.py', 4.0)]})

    tf_module.main(['разовый', 'запрос', 'к', 'базе', 'потом', 'открыть', 'консоль'])

    out = capsys.readouterr().out
    assert calls == ['разовый запрос к базе', 'открыть консоль']  # не единым запросом
    assert 'Chain of 2 steps' in out and '→ db_query' in out and '→ browser_open' in out
    assert '--flat' in out  # про плоский список сказано под цепочкой


def test_cli_flat_flag_skips_chain(monkeypatch, capsys):
    """`--flat` — старое поведение на том же запросе: цепочка не строится, ищется весь запрос."""
    calls = _cli_layer(monkeypatch, {'базе': [_rec('db_query', 'db_/db_query.py')]})

    tf_module.main(['разовый', 'запрос', 'к', 'базе', 'потом', 'открыть', 'консоль', '--flat'])

    out = capsys.readouterr().out
    assert calls == ['разовый запрос к базе потом открыть консоль']
    assert 'Chain' not in out and '🔧 db_/db_query.py:db_query' in out


def _cli_layer(monkeypatch, by_word):
    """Подменный CLI-слой: выдача по слову запроса; `main` и цепочка вызывают только её."""
    calls: list[str] = []

    def fake(query, limit=TOOL_FIND_LIMIT, root=None, roots=None, tests=False):
        calls.append(query)
        for word, hits in by_word.items():
            if word in query:
                return [dict(hit) for hit in hits]
        return []

    monkeypatch.setattr(tf_module, 'tool_find', fake)
    monkeypatch.setattr(tf_module, '_roots', lambda extra=None, root=None:
                        ([{'base': 'pym', 'tag': 'pym', 'default': True, 'records': []}], []))
    # Связанность областей — тесты `tool_find_steps`; здесь проверяется вход, а не выбор.
    monkeypatch.setattr(steps_module, 'tool_find_affinity',
                        lambda roots=None, journal=None: {'pairs': {}})
    # Смысловой добор — заглушкой: этим тестам нужен вход и выдача, а не модель;
    # свои проверки обеих веток добора подменяют его сами и считают вызовы.
    monkeypatch.setattr(tf_module, 'tool_find_semantic_hits', lambda *a, **k: [])
    monkeypatch.setattr(steps_module, 'tool_find_semantic_hits', lambda *a, **k: [])
    return calls


def _rec(name, where, weight=5.0):
    """Запись находки общего слоя — та форма, что отдаёт `tool_find()`."""
    return {'kind': 'func', 'where': where, 'name': name, 'summary': f'Tool {name}',
            'text': '', 'search': '', 'cli': False, 'line': 1,
            'score': weight, 'coverage': 1.0, 'weight': weight}


def test_card_shows_top_three_and_counts_the_rest():
    """Карточка — верхние три строкой каждой, остальные честным счётчиком со ссылкой на `--all`."""
    found = [_rec(f'cap_{n}', f'cap_/cap_{n}.py', weight=10.0 - n) for n in range(7)]

    lines = tool_find_card(found).splitlines()

    assert len(lines) == 4                                   # три находки + счётчик
    assert lines[0].startswith('  🔧 cap_/cap_0.py:cap_0')
    assert 'Tool cap_0' in lines[0]                     # причиной — первая строка докстринга
    assert lines[3] == '  4 more — `--all`'
    assert all('cap_4' not in line for line in lines)        # нижние не показываются


def test_card_of_short_list_has_no_counter():
    """Находок не больше трёх — счётчика нет: врать про «ещё» нечем."""
    lines = tool_find_card([_rec('one', 'o_/one.py'), _rec('two', 't_/two.py')])

    assert 'more' not in lines and len(lines.splitlines()) == 2


def test_card_keeps_kind_and_mark_marks():
    """Карточка — та же шапка, что у списка: 🔧/📄, `[CLI]`, корень и ⚠ зависимостей на месте."""
    func = _rec('pdf_pages', 'pdf_/pdf_.py')
    func.update(cli=True, root='proj/src', missing=('pypdf',))
    topic = {'kind': 'topic', 'where': 'docs/pdf_.md', 'name': '', 'summary': 'About pdf',
             'weight': 2.0, 'score': 2.0, 'coverage': 1.0}

    text = tool_find_card([func, topic])

    assert '🔧 pdf_/pdf_.py:pdf_pages  [CLI]  ⚠ missing pypdf  [proj/src]' in text
    assert '📄 docs/pdf_.md' in text


def test_cli_default_prints_card_and_all_prints_list(monkeypatch, capsys):
    """Обычный вызов — карточка со счётчиком, `--all` — прежний список; журнал — по всему списку."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    calls = _cli_layer(monkeypatch, {'кэш': [_rec(f'k_{n}', f'k_/k_{n}.py', weight=9.0 - n)
                                             for n in range(5)]})

    tf_module.main(['нужен', 'кэш'])

    out = capsys.readouterr().out
    assert '2 more — `--all`' in out and '🔧 k_/k_4.py:k_4' not in out
    assert calls == ['нужен кэш']

    tf_module.main(['нужен', 'кэш', '--all'])

    out = capsys.readouterr().out
    assert 'ещё' not in out and '🔧 k_/k_4.py:k_4' in out


# ————— ленивый смысловой добор —————


def test_semantic_needed_weighs_the_gate():
    """Порог добора: зван, когда находок меньше карточки или ответ слаб; форс — всегда."""
    strong = [_rec(f'g_{n}', f'g_/g_{n}.py') for n in range(3)]
    assert not tool_find_semantic_needed(strong)              # карточка полна и уверена — бережём модель
    assert tool_find_semantic_needed(strong[:2])              # полупустая карточка — добор добирает
    shy = [dict(hit, coverage=0.2, weight=1.0) for hit in strong]
    assert tool_find_semantic_needed(shy)                     # уверенности нет — добор позван
    assert tool_find_semantic_needed(strong, forced=True)     # явный зов не спорит с порогом
    assert tool_find_semantic_needed([], forced=True)         # и на пустой выдаче тоже


def test_semantic_needed_treats_local_hits_as_covered():
    """У местной находки покрытия нет — оно считается полным: добор не позван по умолчанию."""
    local = [{k: v for k, v in _rec(f'l_{n}', f'l_/l_{n}.py').items() if k != 'coverage'}
             for n in range(3)]
    assert not tool_find_semantic_needed(local)


def test_cli_skips_semantic_and_hints_on_strong_card(monkeypatch, capsys):
    """Сильная карточка: добор не позван вовсе — вместо блока одна строка подсказки."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    _cli_layer(monkeypatch, {'кэш': [_rec(f'k_{n}', f'k_/k_{n}.py', weight=9.0 - n)
                                      for n in range(5)]})
    asked = []
    monkeypatch.setattr(tf_module, 'tool_find_semantic_hits',
                        lambda *a, **k: asked.append(1) or [])

    tf_module.main(['нужен', 'кэш'])

    out = capsys.readouterr().out
    assert asked == [] and 'by meaning — `--sem`' in out


def test_cli_sem_and_all_force_semantic_on_strong_card(monkeypatch, capsys):
    """`--sem` и `--all` зовут добор даже на сильную карточку; подсказка тогда не к месту."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    _cli_layer(monkeypatch, {'кэш': [_rec(f'k_{n}', f'k_/k_{n}.py', weight=9.0 - n)
                                      for n in range(5)]})
    asked = []
    monkeypatch.setattr(tf_module, 'tool_find_semantic_hits',
                        lambda *a, **k: asked.append(1) or [])

    tf_module.main(['нужен', 'кэш', '--sem'])

    out = capsys.readouterr().out
    assert len(asked) == 1 and 'by meaning' not in out

    tf_module.main(['нужен', 'кэш', '--all'])

    out = capsys.readouterr().out
    assert len(asked) == 2 and 'by meaning' not in out


def test_cli_weak_card_calls_semantic_without_flag(monkeypatch, capsys):
    """Две находки — карточка полупуста: добор позван сам, подсказка не печатается."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    _cli_layer(monkeypatch, {'кэш': [_rec('k_0', 'k_/k_0.py'), _rec('k_1', 'k_/k_1.py')]})
    asked = []
    monkeypatch.setattr(tf_module, 'tool_find_semantic_hits',
                        lambda *a, **k: asked.append(1) or [])

    tf_module.main(['нужен', 'кэш'])

    out = capsys.readouterr().out
    assert len(asked) == 1 and 'by meaning' not in out


def test_cli_disabled_semantic_stays_out_of_sight(monkeypatch, capsys):
    """Смысл выключен env-ом: ни добора, ни подсказки про него — выдача как до всякого смысла."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')
    _cli_layer(monkeypatch, {'кэш': [_rec(f'k_{n}', f'k_/k_{n}.py', weight=9.0 - n)
                                      for n in range(5)]})
    asked = []
    monkeypatch.setattr(tf_module, 'tool_find_semantic_hits',
                        lambda *a, **k: asked.append(1) or [])

    tf_module.main(['нужен', 'кэш'])

    out = capsys.readouterr().out
    assert asked == [] and 'by meaning' not in out

def test_map_namespaces_collapse_floors(tmp_path):
    """Карта сворачивает этажи: `tools/<тема>/pkg/`, `hooks/<pkg>/`, `scripts/<pkg>/`
    (и прежний `harness/pkg/`) показаны как `<pkg>`."""
    base = tmp_path / 'core'
    _write(base / 'tools/web/browser_/browser_tab.py', """
        \"\"\"Вкладки.\"\"\"
        def browser_tab_open(x):
            \"\"\"Открыть вкладку.\"\"\"
            return x
    """)
    _write(base / 'hooks/claude_hook/claude_hook_boot.py', """
        \"\"\"Запуск хука.\"\"\"
        def claude_hook_boot_hook(x):
            \"\"\"Сработает.\"\"\"
            return x
    """)
    _write(base / 'scripts/claude_plugin/claude_plugin_boot.py', """
        \"\"\"Запуск плагина.\"\"\"
        def claude_plugin_boot_hook(x):
            \"\"\"Сработает.\"\"\"
            return x
    """)
    _write(base / 'harness/pager_/pager_boot.py', """
        \"\"\"Прежний этаж.\"\"\"
        def pager_boot_hook(x):
            \"\"\"Сработает.\"\"\"
            return x
    """)

    chart = tool_find_map(root=base)

    assert [name for name, _, _ in chart['namespaces']] == [
        'browser_', 'claude_hook', 'claude_plugin', 'pager_']


def test_equal_weights_keep_floorless_word_order(tmp_path):
    """Равные веса разрешаются путём без этажей: `browser_` прежде `pager_`,
    кто бы из них на каком этаже ни лежал."""
    base = tmp_path / 'core'
    _write(base / 'tools/web/browser_/browser_tab.py', """
        \"\"\"Вкладки.\"\"\"
        def browser_tab_open(x):
            \"\"\"Открыть окно.\"\"\"
            return x
    """)
    _write(base / 'harness/pager_/pager_tab.py', """
        \"\"\"Страницы.\"\"\"
        def pager_tab_open(x):
            \"\"\"Открыть окно.\"\"\"
            return x
    """)

    hits = tool_find('открыть окно', root=base, limit=50)

    assert [h['name'] for h in hits] == ['browser_tab_open', 'pager_tab_open']
