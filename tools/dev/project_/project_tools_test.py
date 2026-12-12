"""`project_tools_test`: разрешение имён, делегирование поиска, журнал, scaffold, перенос раскладки.

Проект подменный: временный корень с `.clacoto/` и symlink `clacoto` на этот
репозиторий — так проверяется и механика диспетчера, и то, что развёрнутый
`cct` действительно запускается. Часть сюиты идёт на унаследованной
раскладке (`src/` + `bin/project_ai`): она обязана работать без переноса, а `migrate` —
переносить её целиком, включая вход. Имя входа общее во всех проектах, поэтому и имя
проекта для журнала берётся не из входа: по умолчанию — из имени корня, поверх —
`CLACOTO_NAME`. Общий слой ранжированием не участвует ни одной проверкой: здесь —
разрешение имён, делегирование и файлы.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from project_.project_ import CLACOTO_ARTIFACT_DIRS, CLACOTO_DIR, CLACOTO_ENTRY, \
    CLACOTO_TOOLS_NAME, CLACOTO_SUBMODULE_HOME, CLACOTO_TOOLS_DIR, PROJECT_LEGACY_ENTRY, \
    clacoto_tool_dirs, project_layout_legacy_notice
from project_.project_tools import (PROJECT_TOOLS_NAME_ENV, PROJECT_TOOLS_NS,
                                    PROJECT_TOOLS_SERVICES_FILE,
                                    project_tools_declaration, project_tools_find_class,
                                    project_tools_find_local, project_tools_index,
                                    project_tools_init, project_tools_init_namespace,
                                    project_tools_list_text, project_tools_main,
                                    project_tools_migrate, project_tools_migrate_plan,
                                    project_tools_project, project_tools_resolve,
                                    project_tools_run, project_tools_usage)

REPO = Path(__file__).resolve().parents[3]
TEMPLATE_ENTRY = (REPO / 'tools' / 'dev' / 'project_' / 'template' / 'bin.sh.tmpl').read_text(encoding='utf-8')

NOTICE = ('⚠ устаревшая раскладка: src/ и bin/project_ai → .clacoto/tools/ — '
          'project_.project_tools migrate --layout --from-src')


@pytest.fixture(autouse=True)
def _clean_project_name():
    """`project_tools_main` пишет `CLACOTO_NAME` в окружение процесса напрямую.

    `monkeypatch.delenv` ничего не запоминает, когда переменной нет, — и правку диспетчера
    не отменял бы: тесты травили бы подписью `acme` уже чужие проверки.
    """
    old = os.environ.pop(PROJECT_TOOLS_NAME_ENV, None)
    old_twin = os.environ.pop('PROJECT_AI_NAME', None)
    yield
    os.environ.pop(PROJECT_TOOLS_NAME_ENV, None)
    os.environ.pop('PROJECT_AI_NAME', None)
    for key, value in ((PROJECT_TOOLS_NAME_ENV, old), ('PROJECT_AI_NAME', old_twin)):
        if value is not None:
            os.environ[key] = value


def _project(tmp_path, name='acme'):
    """Корень новой раскладки: `.clacoto/hello_/hello_world.py` и `clacoto` на этот репозиторий."""
    root = _skeleton(tmp_path / name, CLACOTO_DIR)
    (root / 'clacoto').symlink_to(REPO)
    return root


def _legacy(tmp_path, name='old', git: bool = False):
    """Тот же проект в унаследованной раскладке: `src/` плюс вход `bin/project_ai` прежнего шаблона."""
    root = _skeleton(tmp_path / name, 'src')
    (root / 'clacoto').symlink_to(REPO)
    _entry(root, legacy=True)
    _write(root / 'conftest.py', f'''
        import sys
        from pathlib import Path

        ROOT = Path(__file__).resolve().parent
        for _p in (ROOT / 'src', ROOT / 'clacoto'):
            if _p.is_dir() and str(_p) not in sys.path:
                sys.path.insert(0, str(_p))
    ''')
    _write(root / 'src' / 'clacoto_' / 'clacoto_find.py', '''
        from pathlib import Path

        from project_.project_tools import project_tools_find_local, project_tools_index
        from tool_.tool_find_project import ToolFindProject, tool_find_project_main

        ROOT = Path(__file__).resolve().parents[4]


        class ClacotoFind(ToolFindProject):
            """Поиск подменного проекта: свои корни, без слоя."""

            def roots(self):
                return [ROOT / 'src']


        if __name__ == '__main__':
            tool_find_project_main(ClacotoFind)
    ''')
    if git:
        for cmd in (['init', '-q'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'add', '-A'],
                    ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'start']):
            subprocess.run(['git', *cmd], cwd=str(root), check=True, capture_output=True)
    return root


def _skeleton(root, tools_dir):
    """Корень с `hello_/hello_world.py` под выбранным каталогом инструментов."""
    (root / tools_dir / 'hello_').mkdir(parents=True)
    (root / tools_dir / 'hello_' / '__init__.py').write_text('', encoding='utf-8')
    _write(root / tools_dir / 'hello_' / 'hello_world.py', '''
        """Поздороваться с человеком и выбрать язык по имени — пример инструмента."""
        import sys


        def hello_world_greet(name):
            """По-русски — кириллическое имя, по-английски — остальное."""
            return f'Привет, {name}!'


        if __name__ == '__main__':
            print(hello_world_greet(sys.argv[1] if len(sys.argv) > 1 else 'мир'))
    ''')
    return root


def _entry(root, legacy: bool = False):
    """Точка входа шаблона: на новом месте — как есть, на старом — прежняя глубина и PYTHONPATH."""
    text = TEMPLATE_ENTRY
    rel = CLACOTO_ENTRY
    if legacy:
        # прежний вход AI-эпохи: глубина от bin/ и PYTHONPATH прежними корнями
        import re as _re
        text = (text.replace('/../..', '/..')
                .replace('export PYTHONPATH="$ROOT/.clacoto/src:$ROOT/.clacoto:'
                         '$ROOT/.clacoto/core:$ROOT/project_ai:$ROOT/src:$ROOT/clacoto:'
                         '$ROOT/py_modules${PYTHONPATH:+:$PYTHONPATH}"',
                         'export PYTHONPATH="$ROOT/src:$ROOT/clacoto${PYTHONPATH:+:$PYTHONPATH}"'))
        rel = PROJECT_LEGACY_ENTRY
    file = root / rel
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding='utf-8')
    file.chmod(0o755)
    return file


def _write(file, text):
    from textwrap import dedent
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(dedent(text).lstrip('\n'), encoding='utf-8')


def _run_root(root, argv, env=None):
    """`project_tools_main` от имени корня: PYTHONPATH — корни инструментов плюс слой."""
    old = list(sys.path)
    sys.path[:] = [str(root / CLACOTO_DIR), str(root / 'src'), str(root / 'clacoto'), *old]
    try:
        return project_tools_main(['--root', str(root), *argv])
    finally:
        sys.path[:] = old


def _subprocess_env(root, tmp_path):
    return {'HOME': str(tmp_path / 'home'), 'PATH': '/usr/bin:/bin',
            'CLACOTO_PYTHON': sys.executable}


def test_project_name_is_the_root_dir_by_default(tmp_path):
    root = _project(tmp_path)
    assert project_tools_project(root) == 'acme'
    assert project_tools_project(Path(str(root) + '/..')) == tmp_path.name


def test_project_name_env_wins(tmp_path, monkeypatch):
    root = _project(tmp_path)
    monkeypatch.setenv(PROJECT_TOOLS_NAME_ENV, 'sferum')
    assert project_tools_project(root) == 'sferum'


def test_project_name_legacy_env_still_wins(tmp_path, monkeypatch):
    """`.env` с прежней подписью `PROJECT_AI_NAME` после обновления слоя — всё ещё имя."""
    root = _project(tmp_path)
    monkeypatch.setenv('PROJECT_AI_NAME', 'sferum')
    assert project_tools_project(root) == 'sferum'


def test_resolve_short_full_and_dash(tmp_path):
    root = _project(tmp_path)
    assert project_tools_resolve('hello_world', root)['module'] == 'hello_.hello_world'
    assert project_tools_resolve('hello-world', root)['module'] == 'hello_.hello_world'
    # полное имя слоя — своим файлом в clacoto, без импорта
    assert project_tools_resolve('text_.text_cyrillic', root)['known']


def test_resolve_legacy_layout_without_migrate(tmp_path):
    """Унаследованный `src/` резолвится, пока переноса не было: совместимость — не милость."""
    root = _legacy(tmp_path)
    assert project_tools_resolve('hello_world', root)['module'] == 'hello_.hello_world'
    assert [Path(r).name for r in clacoto_tool_dirs(root)] == ['src']


def test_resolve_unknown_suggests(tmp_path):
    root = _project(tmp_path)
    got = project_tools_resolve('hello_worldz', root)
    assert not got['module'] and 'hello_world' in got['suggest']
    # опечатка в слоевом имени подсказывается полным именем
    assert any(s.endswith('text_cyrillic') for s in project_tools_resolve('text.text_cyrilic', root)['suggest'])


def test_resolve_layer_short_name(tmp_path):
    """Короткие имена слоя резолвятся: проекту не обязательно знать неймспейс слоя."""
    root = _project(tmp_path)
    assert project_tools_resolve('circleci_watch', root)['module'] == 'circleci_.circleci_watch'
    assert project_tools_resolve('text-cyrillic', root)['module'] == 'text_.text_cyrillic'


def test_resolve_project_wins_over_layer_same_name(tmp_path):
    """Своё имя проекта сильнее однофамильца слоя: корень — смысл точки входа."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'shop_' / 'circleci_watch.py', '''
        """Следить за своим circleci — инструмент проекта с именем слоя."""
    ''')
    assert project_tools_resolve('circleci_watch', root)['module'] == 'shop_.circleci_watch'


def test_resolve_layer_short_name_without_submodule(tmp_path):
    """Проект без symlink `clacoto`: короткие имена ищутся в слое, где живёт сам модуль."""
    root = tmp_path / 'bare'
    (root / CLACOTO_DIR).mkdir(parents=True)
    assert project_tools_resolve('circleci_watch', root)['module'] == 'circleci_.circleci_watch'


def test_resolve_layer_typo_suggests_short_name(tmp_path):
    """Опечатка в коротком имени слоя подсказывается и коротким именем слоя."""
    root = _project(tmp_path)
    assert 'circleci_watch' in project_tools_resolve('circleci_watc', root)['suggest']


def test_index_accepts_tools_dir_itself(tmp_path):
    """Опись строится и по корню, и по самому каталогу инструментов — перекрывать обход нечем."""
    root = _project(tmp_path)
    from_root = {r['module'] for r in project_tools_index(root)}
    from_dir = {r['module'] for r in project_tools_index(root / CLACOTO_DIR)}
    assert from_root == from_dir == {'hello_.hello_world'}


def test_declaration_found_from_tools_dir_root(tmp_path):
    """ROOT, вычисленный из `__file__` инструмента, после переезда указывает внутрь
    `.clacoto/tools/` — объявление находится и от такого корня."""
    root = _project(tmp_path)
    decl = root / CLACOTO_DIR / CLACOTO_TOOLS_DIR / PROJECT_TOOLS_NS / 'clacoto_services.py'
    _write(decl, 'X = 1\n')
    found = project_tools_declaration(root / CLACOTO_DIR / CLACOTO_TOOLS_DIR,
                                      PROJECT_TOOLS_SERVICES_FILE)
    assert found == decl


def test_index_skips_artifact_dirs(tmp_path):
    """Подпапки-артефакты (`report/`) — не инструменты: в опись и в находки им не место."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / CLACOTO_ARTIFACT_DIRS[0] / 'notes.py', '''
        """Заметки к прогонам — файл отчёта, не инструмент."""
    ''')
    assert {r['module'] for r in project_tools_index(root)} == {'hello_.hello_world'}
    assert project_tools_find_local('заметки к прогонам', root=root) == []
    assert 'notes' not in project_tools_list_text(root)


def test_resolve_from_records_touches_no_files(tmp_path):
    """С описью резолвер живёт по записям: короткое, дефис, суффикс `_`, подсказки — всё без диска."""
    records = project_tools_index(_project(tmp_path) / CLACOTO_DIR)
    assert project_tools_resolve('hello_world', records=records)['module'] == 'hello_.hello_world'
    assert project_tools_resolve('hello-world', records=records)['module'] == 'hello_.hello_world'
    assert 'hello_world' in project_tools_resolve('hello_worldz', records=records)['suggest']
    assert not project_tools_resolve('shop_.nothing', records=records)['known']


def test_resolve_records_short_name_with_trailing_underscore():
    """Короткое имя ловит и `flat_.py` — тот же трюк, что при файловом поиске."""
    records = [{'package': 'shop_', 'name': 'money_', 'module': 'shop_.money_',
                'path': '', 'summary': 'Обменять валюту курса на курс.', 'runnable': True,
                'broken': False}]
    assert project_tools_resolve('money', records=records)['module'] == 'shop_.money_'


def test_main_unknown_module_is_two(tmp_path, capsys):
    root = _project(tmp_path)
    assert _run_root(root, ['нет-такого']) == 2
    err = capsys.readouterr().err
    assert 'did you mean' in err and 'cct find' in err


def test_main_resolve_hook_renames_before_suggesting(tmp_path, capsys):
    """Хук `clacoto_resolve` называет нового хозяина имени — и запускает его, а не сдаётся."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'clacoto_' / 'clacoto_resolve.py', '''
        import sys


        def clacoto_resolve(name):
            """Инструмент переехал: `greet` был им, стал `hello_world`."""
            if name == 'greet':
                print('⚠ greet переименован в hello_world', file=sys.stderr)
                return 'hello_world'
            return None
    ''')
    assert _run_root(root, ['greet', 'Вася']) == 0
    out = capsys.readouterr()
    assert 'Привет, Вася!' in out.out and 'переименован' in out.err


def test_main_resolve_hook_failure_falls_to_suggest(tmp_path, capsys):
    """Сломанный хук не роняет диспетчер: заметка в stderr, подсказка — своим ходом."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'clacoto_' / 'clacoto_resolve.py',
           'raise RuntimeError("нет базы")\n')
    assert _run_root(root, ['hello_worldz']) == 2
    err = capsys.readouterr().err
    assert 'clacoto_resolve' in err and 'did you mean' in err


def test_main_runs_short_name_and_logs(tmp_path, monkeypatch, capsys):
    journal = tmp_path / 'usage.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(journal))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    root = _project(tmp_path)
    rc = _run_root(root, ['hello-world', 'Вася'])

    assert rc == 0 and 'Привет, Вася!' in capsys.readouterr().out
    events = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]
    run = [e for e in events if e['kind'] == 'run']
    assert run and run[-1]['project'] == 'acme' and run[-1]['name'] == 'hello_.hello_world'
    assert run[-1]['rc'] == 0 and run[-1]['sec'] >= 0


def test_main_journal_project_follows_env_name(tmp_path, monkeypatch, capsys):
    """Имя в журнале — `CLACOTO_NAME`, а не имя каталога: точка входа от проекта не зависит."""
    journal = tmp_path / 'usage.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(journal))
    monkeypatch.setenv(PROJECT_TOOLS_NAME_ENV, 'sferum')
    root = _project(tmp_path)
    assert _run_root(root, ['hello_world']) == 0
    capsys.readouterr()
    events = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]

    assert [e for e in events if e['kind'] == 'run'][-1]['project'] == 'sferum'


def test_main_run_captures_output(tmp_path, capsys):
    root = _project(tmp_path)
    # дефис в коротком имени — то же, что подчёркивание
    assert _run_root(root, ['hello-world']) == 0
    assert 'Привет, мир!' in capsys.readouterr().out


def test_main_init_rejects_old_name_flag(tmp_path):
    """Имени у `init` нет: прежний `--name` — ошибка разбора, а не молчаливый игнор."""
    with pytest.raises(SystemExit) as got:
        _run_root(tmp_path, ['init', '--name', 'acme'])

    assert got.value.code == 2


def test_list_text_marks_broken_and_empty_docstring(tmp_path):
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'misc_' / 'misc_nodoc.py', '''
        if __name__ == '__main__':
            pass
    ''')
    (root / CLACOTO_DIR / 'misc_' / 'misc_broken.py').write_text('def broken(:\n', encoding='utf-8')
    text = project_tools_list_text(root)
    assert 'hello_world' in text and 'запуск: cct hello_world' in text
    assert 'докстринг пуст' in text and 'не разбирается' in text
    assert 'hello_world_test' not in text      # тесты — не инструменты


def test_find_local_ranks_module_docstrings(tmp_path):
    root = _project(tmp_path)
    hits = project_tools_find_local('поздороваться по имени', root=root)
    assert hits and hits[0]['module'] == 'hello_.hello_world' and hits[0]['score'] > 0
    assert project_tools_find_local('сверить сертификат', root=root) == []


def test_find_local_reads_search_phrases_and_scores_coverage(tmp_path):
    """«Ищут словами» участвует в ранжировании: модуль находится по намерению, а не
    только по первой строке; и покрытие честное — одно слово в длинном запросе не кажется
    полным закрытием (иначе цепочка на мягких разделителях склеивается)."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'logs_' / 'logs_errors.py', '''
        """Ошибки в журнале: строки ERROR и номера заказов в них.

        Ищут словами: разбор журнала заказов; какие заказы падали.

            cct logs_errors
        """
        import sys


        if __name__ == '__main__':
            print(sys.argv)
    ''')

    hits = project_tools_find_local('разобрать упавший заказ', root=root)

    assert hits and hits[0]['module'] == 'logs_.logs_errors'
    assert 'разбор журнала заказов' in hits[0]['search']
    assert hits[0]['coverage'] < 1.0                       # слово совпало, запрос длиннее


def test_find_class_comes_from_fixed_namespace(tmp_path):
    """Класс поиска берётся из `.clacoto/clacoto_/clacoto_find.py`, имя входа — общее."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'clacoto_' / 'clacoto_find.py', '''
        from tool_.tool_find_project import ToolFindProject


        class ClacotoFind(ToolFindProject):
            """Поиск подменного проекта: только свои корни, без слоя."""

            def roots(self):
                return []
    ''')
    finder = project_tools_find_class(root)

    assert type(finder).__name__ == 'ClacotoFind'
    assert finder.entry() == 'cct find'


def test_find_class_of_one_root_survives_another_root(tmp_path):
    """Фиксированное имя модуля не должно подмешивать класс из чужого корня через `sys.modules`."""
    first, second = _project(tmp_path, 'first'), _project(tmp_path, 'second')
    for root, roots in ((first, f"root / '{CLACOTO_DIR}'"), (second, '')):
        _write(root / CLACOTO_DIR / 'clacoto_' / 'clacoto_find.py', f'''
            from pathlib import Path

            from tool_.tool_find_project import ToolFindProject

            root = Path({str(root)!r})


            class ClacotoFind(ToolFindProject):
                """Поиск своего корня — корень и назван."""

                def roots(self):
                    return [{roots}]
        ''')
    assert [Path(r).name for r in project_tools_find_class(first).roots()] == [CLACOTO_DIR]
    assert project_tools_find_class(second).roots() == []


def test_find_class_falls_back_to_default(tmp_path):
    root = _project(tmp_path)
    finder = project_tools_find_class(root)
    # имя входа общее: поиск без своего класса зовётся ровно так, как печатают подсказки
    assert finder.entry() == 'cct find'
    assert [Path(r).name for r in finder.roots()] == [CLACOTO_DIR]


def test_find_class_falls_back_to_default_on_legacy(tmp_path):
    """Без своего класса дефолтный поиск зовёт и унаследованный `src` — до переноса тоже."""
    finder = project_tools_find_class(_legacy(tmp_path))
    assert [Path(r).name for r in finder.roots()] == ['src']


def test_find_class_broken_file_falls_back(tmp_path, capsys):
    """Битый поисковый файл — не трейсбак: заметка и дефолтный поиск по корням инструментов."""
    root = _project(tmp_path)
    (root / CLACOTO_DIR / 'clacoto_').mkdir(parents=True)
    (root / CLACOTO_DIR / 'clacoto_' / 'clacoto_find.py').write_text('def broken(:\n',
                                                                              encoding='utf-8')
    finder = project_tools_find_class(root)

    assert finder.entry() == 'cct find'
    assert 'clacoto_find' in capsys.readouterr().err


def test_usage_filters_own_project(tmp_path):
    journal = tmp_path / 'usage.jsonl'
    lines = [{'t': 1, 'kind': 'run', 'project': 'acme', 'name': 'hello_.hello_world', 'rc': 0},
             {'t': 2, 'kind': 'run', 'project': 'other', 'name': 'db_.db_query', 'rc': 0}]
    journal.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in lines), encoding='utf-8')
    root = _project(tmp_path)
    text = project_tools_usage('acme', root, path=str(journal))
    assert 'hello_.hello_world' in text and 'db_.db_query' not in text
    assert 'журнал пуст' in project_tools_usage('empty', root, path=str(journal))


# ------------------------------------------------------------- раскладка


def test_layout_fresh_project_needs_no_notice(tmp_path):
    assert project_layout_legacy_notice(_project(tmp_path)) == ''


def test_layout_legacy_project_names_both_moves(tmp_path):
    root = _legacy(tmp_path)
    assert project_layout_legacy_notice(root) == NOTICE


def test_layout_fresh_layer_with_tools_is_silent(tmp_path):
    """Слой на месте, темы собраны в `tools/` — напоминать не о чем."""
    root = _skeleton(tmp_path / 'half', f'{CLACOTO_DIR}/tools')
    (root / 'clacoto').symlink_to(REPO)
    (root / CLACOTO_DIR / 'core').mkdir(parents=True)
    assert project_layout_legacy_notice(root) == ''


# ----------------------------------------------------------------- migrate


def test_migrate_plan_moves_src_with_from_src_flag(tmp_path):
    plan = project_tools_migrate_plan(_legacy(tmp_path, git=True), submodule=False, layout=True,
                                      from_src=True)
    shows = [what for _, _, what, _ in plan]
    assert any(s == 'git mv src .clacoto' for s in shows)
    assert any('git rm bin/project_ai' in s for s in shows)   # вход упразднён — снос, не перенос
    assert any(s.startswith('conftest.py') for s in shows)


def test_migrate_plan_leaves_src_without_the_flag(tmp_path):
    """src/ без --from-src — обычный код: папку не трогаем, переезжает только вход."""
    plan = project_tools_migrate_plan(_legacy(tmp_path, git=True), submodule=False, layout=True)
    shows = [what for _, _, what, _ in plan]
    assert not any('git mv src' in s for s in shows)
    assert any('git rm bin/project_ai' in s for s in shows)


def test_migrate_dry_run_touches_nothing(tmp_path):
    root = _legacy(tmp_path, git=True)
    before = (root / 'bin' / 'project_ai').read_bytes()
    text, rc = project_tools_migrate(root, submodule=False, layout=True,
                                     from_src=True)            # без --apply
    assert rc == 0 and '--apply' in text
    assert (root / 'src').is_dir() and (root / 'bin' / 'project_ai').read_bytes() == before
    assert not (root / CLACOTO_ENTRY).exists()


def test_migrate_apply_moves_tools_entry_and_edits_text(tmp_path):
    root = _legacy(tmp_path, git=True)
    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True,
                                     apply=True)
    assert rc == 0, text

    assert not (root / 'src').exists() \
        and (root / '.clacoto' / CLACOTO_TOOLS_NAME / 'hello_' / 'hello_world.py').is_file()
    # вход упразднён: `git rm`, пустой `bin/` исчезает вместе с файлом; нового входа нет
    assert not (root / PROJECT_LEGACY_ENTRY).exists() and not (root / 'bin').exists()
    assert not (root / CLACOTO_ENTRY).exists()
    assert f"ROOT / '{CLACOTO_DIR}'" in (root / 'conftest.py').read_text(encoding='utf-8')
    find = (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'clacoto_' / 'clacoto_find.py').read_text(encoding='utf-8')
    assert 'return clacoto_tool_dirs(ROOT)' in find
    assert find.count('clacoto_tool_dirs') == 2              # правка идемпотентна по импорту
    tracked = subprocess.run(['git', 'ls-files'], cwd=str(root), capture_output=True, text=True).stdout
    assert f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}/hello_/hello_world.py' in tracked.split()
    assert f'{PROJECT_LEGACY_ENTRY}' not in tracked.split()  # снесённый вход — вне индекса
    assert project_layout_legacy_notice(root) == ''

    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True,
                                     apply=True)                  # повторять нечего
    assert rc == 0 and 'переносить нечего' in text
    assert _run_root(root, ['hello_world', 'Вася']) is not None


def test_migrate_coexisting_roots_is_a_check_line(tmp_path):
    """`src/` рядом с `.clacoto/` — за человека не додумывается: план с предупреждением, rc 1."""
    root = _legacy(tmp_path, git=True)
    _skeleton(root, CLACOTO_DIR)
    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True,
                                     apply=True)
    assert rc == 1 and 'сольй' in text
    assert (root / 'src').is_dir()                              # никто не стал сливать папки сам


def _consumer(tmp_path, name='cons', where='py_modules'):
    """Проект-потребитель: git-репозиторий со submodule слоя по прежним путём `py_modules/`.

    Без symlink `clacoto` из `_legacy`: там symlink — будущая папка слоя, а в этом
    сюжете её переносит сам migrate, и коллизия была бы фиктивной.
    """
    root = tmp_path / name
    root.mkdir()
    _git(root, 'init', '-q')
    _git(root, 'config', 'user.name', 't')
    _git(root, 'config', 'user.email', 't@t')
    (root / 'README.md').write_text('PYTHONPATH=py_modules python3 -m project_.project_tools\n',
                                    encoding='utf-8')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'start')
    sub = tmp_path / 'layer_remote'
    sub.mkdir()
    _git(sub, 'init', '-qb', 'main')
    (sub / 'project_').mkdir()
    (sub / 'project_' / 'project_.py').write_text('# слой\n', encoding='utf-8')
    _git(sub, 'add', '-A')
    _git(sub, 'commit', '-qm', 'слой')
    _git(root, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', str(sub),
         where)
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'подмодуль')
    _git(root, '-c', 'protocol.file.allow=always', 'submodule', 'update', '--init', '-q')
    return root


def test_migrate_submodule_part_moves_folder_to_core(tmp_path):
    """Submodule-часть: `git mv py_modules .clacoto/core`, `.gitmodules`, ссылки в текстах;
    url не трогается, compat-симлинк по умолчанию не остаётся."""
    root = _consumer(tmp_path)
    url_before = next(line for line in (root / '.gitmodules').read_text(encoding='utf-8')
                      .splitlines() if line.strip().startswith('url'))
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 0, text
    assert (root / '.clacoto' / 'core' / 'project_' / 'project_.py').is_file()
    assert not (root / 'py_modules').exists() and not (root / 'clacoto').exists()
    gitmodules = (root / '.gitmodules').read_text(encoding='utf-8')
    assert 'path = .clacoto/core' in gitmodules and 'submodule ".clacoto/core"' in gitmodules
    assert next(line for line in gitmodules.splitlines()
                if line.strip().startswith('url')) == url_before   # бар тот же
    assert 'PYTHONPATH=.clacoto/core' in (root / 'README.md').read_text(encoding='utf-8')
    assert 'report/' in (root / '.clacoto' / '.gitignore').read_text(encoding='utf-8')
    staged = subprocess.run(['git', 'status', '--porcelain'], cwd=str(root),
                            capture_output=True, text=True).stdout
    assert not any(line.startswith('??') for line in staged.splitlines())   # мусора нет
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert 'переносить нечего' in text                                  # повтор — пустой


def _consumer_clacoto(tmp_path):
    """Проект канонической раскладки: submodule в `clacoto/`, контейнерные пути `/app/clacoto`."""
    root = _consumer(tmp_path, where='clacoto')
    (root / '.claude').mkdir()
    (root / '.claude' / 'docs-common').symlink_to('../clacoto/project_')
    (root / 'migrations').mkdir()
    (root / 'migrations' / '1.sql').write_text('-- clacoto/x.py\n', encoding='utf-8')
    (root / '.clacoto' / 'bin').mkdir(parents=True)      # вход прежней раскладки: слой в clacoto/
    (root / '.clacoto' / 'bin' / 'cct').write_text('PYTHONPATH="$ROOT/clacoto"\n', encoding='utf-8')
    (root / 'docker-compose.yml').write_text(
        'services:\n  app:\n    volumes:\n      - ./clacoto:/app/clacoto\n'
        '    environment:\n      - PYTHONPATH=/app/clacoto:$PYTHONPATH\n', encoding='utf-8')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'compose')
    return root


def test_migrate_submodule_from_clacoto_to_core(tmp_path):
    """`clacoto/` → `.clacoto/core/`: git mv, `.gitmodules`, `/app/…`, `./clacoto`, повтор пуст."""
    root = _consumer_clacoto(tmp_path)
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 0, text
    assert (root / '.clacoto' / 'core' / 'project_' / 'project_.py').is_file()
    assert not (root / 'clacoto').exists() and not (root / 'py_modules').exists()
    compose = (root / 'docker-compose.yml').read_text(encoding='utf-8')
    assert (root / '.claude' / 'docs-common').readlink() == Path('../.clacoto/core/project_')
    assert (root / '.claude' / 'docs-common' / 'project_.py').is_file()
    assert (root / 'migrations' / '1.sql').read_text(encoding='utf-8') == '-- clacoto/x.py\n'
    entry = (root / '.clacoto' / 'bin' / 'cct').read_text(encoding='utf-8')
    # вход упразднён: перенос слоя его не переписывает — снесёт migrate с раскладкой
    assert entry == 'PYTHONPATH="$ROOT/clacoto"\n'
    state = subprocess.run(['git', 'submodule', 'status'], cwd=str(root),
                           capture_output=True, text=True).stdout
    assert state and not state.startswith('-')                          # submodule подключён
    assert '- ./.clacoto/core:/app/.clacoto/core' in compose
    assert 'PYTHONPATH=/app/.clacoto/core' in compose
    gitmodules = (root / '.gitmodules').read_text(encoding='utf-8')
    assert 'path = .clacoto/core' in gitmodules and 'submodule ".clacoto/core"' in gitmodules
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert 'переносить нечего' in text                                  # повтор — пустой


def test_migrate_core_rules_keep_urls_and_new_paths(tmp_path):
    """Правила переезда: url репозитория и уже свежие пути — не правятся; `/app` — правится."""
    from project_.project_tools import _PROJECT_MIGRATE_CORE_RULES, _project_migrate_rewritten
    file = tmp_path / 'a.md'
    file.write_bytes(
        'https://github.com/vskuba/clacoto.git\nhttps://github.com/vskuba/clacoto/blob/x.md\n'
        'git clone https://github.com/vskuba/clacoto\n.clacoto/core/x\n./.clacoto/core\n'
        'PYTHONPATH=.clacoto/core python3\n/app/clacoto/x\n`clacoto`\npath = .clacoto/core\n'
        '[submodule ".clacoto/core"]\n'.encode())
    text, _ = _project_migrate_rewritten(file, _PROJECT_MIGRATE_CORE_RULES, tmp_path)
    assert text.splitlines() == [
        'https://github.com/vskuba/clacoto.git', 'https://github.com/vskuba/clacoto/blob/x.md',
        'git clone https://github.com/vskuba/clacoto', '.clacoto/core/x', './.clacoto/core',
        'PYTHONPATH=.clacoto/core python3', '/app/.clacoto/core/x', '`clacoto`',
        'path = .clacoto/core', '[submodule ".clacoto/core"]']


def test_migrate_core_rules_keep_library_name(tmp_path):
    """Голое `clacoto` — имя библиотеки и метка секции: правится только в пути, коде и команде."""
    from project_.project_tools import _PROJECT_MIGRATE_CORE_RULES, _project_migrate_rewritten
    same = ['<!-- clacoto:begin -->', 'без clacoto никак (clacoto): clacoto, и всё', '`clacoto` — имя',
            'git commit -m "clacoto: bump"']
    moved = {'git -C clacoto pull && git add clacoto': 'git -C .clacoto/core pull && git add .clacoto/core',
             "ROOT / 'clacoto'": "ROOT / '.clacoto/core'", 'COPY clacoto /app/clacoto':
             'COPY .clacoto/core /app/.clacoto/core', 'clacoto': '.clacoto/core',
             'PYTHONPATH=.:clacoto python3': 'PYTHONPATH=.:.clacoto/core python3',
             'pythonpath = .clacoto clacoto': 'pythonpath = .clacoto .clacoto/core',
             'git submodule update --init clacoto': 'git submodule update --init .clacoto/core'}
    file = tmp_path / 'a.md'
    file.write_text('\n'.join(same + list(moved)), encoding='utf-8')
    text, _ = _project_migrate_rewritten(file, _PROJECT_MIGRATE_CORE_RULES, tmp_path)
    assert text.split('\n') == same + list(moved.values())


def test_migrate_layout_rules_rewrite_absolute_cct_entry(tmp_path):
    """Вызов упразднённого входа путём: `<корень>/…` → `cd <корень> && cct`, чужой путь → `cct`;
    относительную форму и url-и правила раскладки оставляют как есть."""
    from project_.project_tools import _project_migrate_layout_rules, _project_migrate_rewritten
    root = tmp_path / 'proj'
    file = tmp_path / 'runbook.md'
    file.write_text(
        f'run `{root}/.clacoto/bin/cct logs -f`\n'
        'see `/srv/other/.clacoto/bin/cct deploy`\n'
        'in place `.clacoto/bin/cct list`\n'
        'link https://git.example/x/.clacoto/bin/cct\n', encoding='utf-8')
    text, diffs = _project_migrate_rewritten(file, _project_migrate_layout_rules(root), root)
    assert text.splitlines() == [
        f'run `cd {root} && cct logs -f`', 'see `cct deploy`', 'in place `cct list`',
        'link https://git.example/x/.clacoto/bin/cct']
    assert diffs, 'правки строк видны диффом — их перечисляет dry-run'


def test_migrate_rewrites_absolute_cct_and_skips_core(tmp_path):
    """Применение: строки `<корень>/.clacoto/bin/cct …` переписаны (в dry-run перечислены),
    `.clacoto/core/` — исходники слоя, там ни одной правки; повтор пуст."""
    root = _legacy(tmp_path, git=True)
    (root / 'docs').mkdir()
    (root / 'docs' / 'runbook.md').write_text(
        f'run: `{root}/.clacoto/bin/cct logs -f`\n', encoding='utf-8')
    core = root / CLACOTO_SUBMODULE_HOME / 'notes.md'      # слой: чужое дерево, не правим
    core.parent.mkdir(parents=True, exist_ok=True)
    core.write_text(f'`{root}/.clacoto/bin/cct logs`\n', encoding='utf-8')
    _git(root, 'add', '-A')
    _git(root, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'runbook')

    text, rc = project_tools_migrate(root, submodule=False, layout=True)
    assert rc == 0, text
    assert f'cd {root} && cct logs -f' in text             # dry-run перечислил строку
    before = core.read_text(encoding='utf-8')
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 0, text
    assert (root / 'docs' / 'runbook.md').read_text(encoding='utf-8') == \
        f'run: `cd {root} && cct logs -f`\n'
    assert core.read_text(encoding='utf-8') == before      # `.clacoto/core` не тронут
    text, rc = project_tools_migrate(root, submodule=False, layout=True)
    assert 'переносить нечего' in text                     # повтор — пусто, идемпотентно


def test_migrate_submodule_refuses_dirty_core_checkout(tmp_path):
    """Из `clacoto/` перенос так же боится грязного submodule — gitlink под защитой."""
    root = _consumer_clacoto(tmp_path)
    (root / 'clacoto' / 'project_' / 'project_.py').write_text('грязь\n', encoding='utf-8')
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 1 and ('незаконченных' in text or 'незакоммиченные' in text)
    assert (root / 'clacoto' / 'project_' / 'project_.py').is_file()
    assert not (root / '.clacoto' / 'core').exists()


def test_migrate_submodule_compat_link_keeps_old_path(tmp_path):
    """`--compat-link`: прежний путь `clacoto` остаётся симлинком на `.clacoto/core`, вне git."""
    root = _consumer(tmp_path)
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True,
                                     compat_link=True)
    assert rc == 0, text
    assert (root / 'clacoto').is_symlink()
    assert (root / 'clacoto' / 'project_' / 'project_.py').is_file()   # сквозь симлинк живой слой
    assert 'clacoto' in (root / '.git' / 'info' / 'exclude').read_text(encoding='utf-8')
    staged = subprocess.run(['git', 'status', '--porcelain'], cwd=str(root),
                            capture_output=True, text=True).stdout
    assert not any(line.startswith('??') for line in staged.splitlines())


def test_migrate_refuses_dirty_submodule_and_staged_index(tmp_path):
    """Грязный submodule и занятый индекс — перенос не начинается вовсе."""
    root = _consumer(tmp_path)
    (root / 'py_modules' / 'project_' / 'project_.py').write_text('грязь\n', encoding='utf-8')
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 1 and ('незаконченных' in text or 'незакоммиченные' in text)
    assert (root / 'py_modules' / 'project_' / 'project_.py').is_file()   # ничего не сдвинуто

    (root / 'py_modules' / 'project_' / 'project_.py').write_text('# слой\n', encoding='utf-8')
    (root / 'README.md').write_text('текст\n', encoding='utf-8')
    _git(root, 'add', 'README.md')
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 1 and 'стейдженные' in text
    assert (root / 'py_modules').is_dir() and not (root / 'clacoto').exists()


def test_migrate_leaves_unrelated_dirty_files_alone(tmp_path):
    """Чужая грязь не помеха: своё переписано, грязное не стейджится, не своё не тронуто."""
    root = _consumer(tmp_path)
    (root / 'notes.md').write_text('своя заметка\n', encoding='utf-8')          # чужое, не коммичено
    readme = root / 'README.md'
    readme.write_text(readme.read_text(encoding='utf-8') + 'заметка\n', encoding='utf-8')

    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0, text
    body = readme.read_text(encoding='utf-8')
    assert 'заметка' in body and 'py_modules' not in body                        # строка человека цела
    assert 'файл был изменён — переписан, но НЕ стейджен' in text
    status = subprocess.run(['git', 'status', '--porcelain'], cwd=str(root),
                            capture_output=True, text=True).stdout
    assert any(line.strip().endswith('README.md') and line[:2] == ' M'
               for line in status.splitlines())                                 # остался не стейджен
    assert (root / 'notes.md').read_text(encoding='utf-8') == 'своя заметка\n'
    assert Path('notes.md') in [Path(line[3:]) for line in status.splitlines()
                                if line.startswith('??')]

    text, rc = project_tools_migrate(root, apply=True)
    assert 'переносить нечего' in text                                           # повтор — пустой


def test_migrate_cli_verb(tmp_path, capsys):
    """Глагол `migrate` в диспетчере: без флага — только план, с `--apply` — выполняет."""
    root = _consumer(tmp_path)
    assert project_tools_main(['--root', str(root), 'migrate']) == 0
    assert 'план' in capsys.readouterr().out.lower()
    assert (root / 'py_modules').is_dir() and not (root / 'clacoto').exists()   # план — ничего не сдвинуто
    assert project_tools_main(['--root', str(root), 'migrate', '--apply']) == 0
    assert (root / '.clacoto' / 'core' / 'project_' / 'project_.py').is_file()


def test_migrate_rewrite_keeps_foreign_paths_and_crlf(tmp_path):
    from project_.project_tools import _PROJECT_MIGRATE_SUB_RULES, _project_migrate_rewritten
    file = tmp_path / 'a.md'
    file.write_bytes(f'~/code/py_modules/x\r\n/srv/py_modules/y\r\npy_modules/z\r\n'
                     f'{tmp_path}/py_modules/q\r\n$ROOT/py_modules\r\n'
                     'https://github.com/vskuba/py_modules.git\r\n`<корень>/py_modules`\r\n'.encode())
    text, _ = _project_migrate_rewritten(file, _PROJECT_MIGRATE_SUB_RULES, tmp_path)
    assert text.split('\r\n') == ['~/code/py_modules/x', '/srv/py_modules/y', 'clacoto/z',
                                  f'{tmp_path}/clacoto/q', '$ROOT/clacoto',
                                  'https://github.com/vskuba/clacoto.git', '`<корень>/clacoto`', '']


def test_migrate_never_touches_keys_or_symlinks(tmp_path):
    from project_.project_tools import _project_migrate_texts
    (tmp_path / '.env.local').write_text('PROJECT_AI_X=secret')
    (tmp_path / 'link.md').symlink_to('/etc/hostname')
    (tmp_path / 'a.md').write_text('x')
    assert _project_migrate_texts(tmp_path) == ['a.md']


def test_migrate_floor_rewrites_layer_addresses(tmp_path):
    """Проект на `.clacoto/core`: плоские адреса пакетов в текстах — в этажи; SQL — нет; повтор — пусто."""
    root = _skeleton(tmp_path / 'lay', CLACOTO_DIR)
    core = root / CLACOTO_SUBMODULE_HOME
    for d in ('tools/dev/tool_', 'hooks/claude_hook', 'scripts/claude_plugin', 'skills'):
        (core / d).mkdir(parents=True)
    (core / 'report_').mkdir()                       # плоский каталог ещё стоит — слой не переехал
    _write(root / 'run.sh', """
        cat "$PWD/.clacoto/core/tool_/tool_find.py"
        ln -s "$PWD/.clacoto/core/harness_skills/clacoto-first" .claude/skills/clacoto-first
        grep x .clacoto/core/claude_/hook/claude_hook_files.py .clacoto/core/report_/x.md
        cat .clacoto/core/claude_/claude_ext.py
        """)
    _write(root / 'migrations' / '0001_init.sql', 'INSERT INTO t VALUES (\'/app/.clacoto/core/tool_\');\n')
    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0, text
    run = (root / 'run.sh').read_text(encoding='utf-8')
    assert 'core/tools/dev/tool_/tool_find.py' in run and 'core/skills/clacoto-first' in run
    assert 'core/hooks/claude_hook/claude_hook_files.py' in run and 'harness_skills' not in run
    assert 'core/scripts/claude_plugin/claude_plugin_ext.py' in run and 'claude_ext' not in run
    assert '.clacoto/core/report_/x.md' in run       # куда переезжать — неизвестно, не трогаем
    assert "'/app/.clacoto/core/tool_'" in (root / 'migrations' / '0001_init.sql').read_text()
    text, rc = project_tools_migrate(root, apply=True)
    assert 'переносить нечего' in text                # идемпотентно


def test_migrate_conftest_gets_layer_import(tmp_path):
    """pytest-ini зовёт `.clacoto/core` — conftest обязан получить `import clacoto_path`."""
    root = _skeleton(tmp_path / 'ini', CLACOTO_DIR)
    _write(root / 'pytest.ini', """
        [pytest]
        pythonpath = . .clacoto/core
        """)
    _write(root / 'conftest.py', """
        import sys
        from pathlib import Path

        ROOT = Path(__file__).resolve().parent
        sys.path.insert(0, str(ROOT))
        """)
    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0, text
    conf = (root / 'conftest.py').read_text(encoding='utf-8')
    assert conf.index('import clacoto_path') > conf.index('sys.path.insert')
    assert conf.count('import clacoto_path') == 1
    text, rc = project_tools_migrate(root, apply=True)
    assert 'переносить нечего' in text


def test_migrate_creates_conftest_when_absent(tmp_path):
    """Нет conftest-а, а `pythonpath` зовёт слой — файл создают с одной строкой обвязки."""
    root = _skeleton(tmp_path / 'ini2', CLACOTO_DIR)
    _write(root / 'pytest.ini', """
        [pytest]
        pythonpath = .clacoto/core
        """)
    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0, text
    assert 'import clacoto_path' in (root / 'conftest.py').read_text(encoding='utf-8')


# ------------------------------------------------ migrate: внутренность src-переезда


def test_migrate_core_only_project_gets_find(tmp_path):
    """core-only проект: перенос слоя заводит поиск — без входа, примера и секции.

    Инструментов у проекта не было вовсе; оставить слой без declaration поиска после
    переноса нельзя — `cct` кладёт в PATH плагин, своего входа проект не заводит.
    Но `hello_`, `.env` и секцию CLAUDE.md перенос не навязывает — это работа `init`,
    её человек заводит сам, когда решает.
    """
    root = _consumer(tmp_path)
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 0, text
    assert not (root / CLACOTO_DIR / 'bin').exists()          # входа проект не заводит
    assert not (root / CLACOTO_ENTRY).exists()
    find = (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'clacoto_' / 'clacoto_find.py')
    assert 'class ClacotoFind(ToolFindProject)' in find.read_text(encoding='utf-8')
    assert not (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'hello_').exists()   # пример — не сюда
    assert not (root / 'CLAUDE.md').exists()                                  # и секция — не сюда
    staged = subprocess.run(['git', 'status', '--porcelain'], cwd=str(root),
                            capture_output=True, text=True).stdout
    assert not any(line.startswith('??') for line in staged.splitlines())   # новое — в индексе
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 0 and 'переносить нечего' in text                           # повтор — пустой


def test_migrate_apply_survives_module_moving_with_layer(tmp_path):
    """Core-only migrate изнутри слоя: шаблоны сняты до первого шага, перенос не падает.

    В живом проекте `migrate` исполняет код переносимого слоя — после `git mv clacoto
    .clacoto/core` шаблонов на прежнем пути уже нет. В процессе этого не поймать:
    модуль здесь загружен из REPO и не уезжает, поэтому перенос идёт subprocess-ом.
    """
    import shutil
    root = tmp_path / 'live'
    root.mkdir()
    _git(root, 'init', '-q')
    _git(root, 'config', 'user.name', 't')
    _git(root, 'config', 'user.email', 't@t')
    (root / 'README.md').write_text('PYTHONPATH=clacoto python3 -m project_.project_tools\n',
                                    encoding='utf-8')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'start')
    layer = tmp_path / 'layer'
    layer.mkdir()
    shutil.copytree(REPO / 'tools' / 'dev' / 'project_', layer / 'project_')
    (layer / '.gitignore').write_text('__pycache__/\n*.pyc\n', encoding='utf-8')
    _git(layer, 'init', '-qb', 'main')
    _git(layer, 'add', '-A')
    _git(layer, 'commit', '-qm', 'слой')
    _git(root, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', str(layer), 'clacoto')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'подмодуль')
    _git(root, '-c', 'protocol.file.allow=always', 'submodule', 'update', '--init', '-q')
    proc = subprocess.run([sys.executable, '-m', 'project_.project_tools', '--root', str(root),
                           'migrate', '--submodule', '--apply'], cwd=str(root),
                          env=dict(os.environ, PYTHONPATH=str(root / 'clacoto'),
                                   PYTHONDONTWRITEBYTECODE='1'),
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (root / CLACOTO_DIR / 'bin').exists()          # вход не заводился и не остался
    assert 'class ClacotoFind' in (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'clacoto_' /
                                   'clacoto_find.py').read_text(encoding='utf-8')


def test_migrate_roots_fix_bumps_levels_and_shows_the_rest(tmp_path):
    """Перенесённые .py: простая форма корня дотягивается ссылкой, остальное — file:line человеку."""
    root = _skeleton(tmp_path / 'roots', CLACOTO_DIR)
    _write(root / CLACOTO_DIR / 'db_' / 'db_query.py', '''
        """Запустить запрос к базе."""
        import os
        from pathlib import Path

        ROOT = Path(__file__).resolve().parents[2]
        HERE = Path(__file__).resolve().parent.parent
        OLD = os.path.dirname(os.path.dirname(__file__))
    ''')
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 1, text                                          # есть что проверить руками
    body = (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'db_' / 'db_query.py').read_text(encoding='utf-8')
    assert 'Path(__file__).resolve().parents[3]' in body           # путь к корню — той же ссылкой
    assert 'Path(__file__).resolve().parent.parent.parent' in body
    assert 'OLD = os.path.dirname(os.path.dirname(__file__))' in body    # непростую форму не трогали
    assert f'{CLACOTO_TOOLS_DIR}/db_/db_query.py:7 — корень вычислен не простой формой' in text
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 0 and 'переносить нечего' in text                  # повтор — пустой


def test_migrate_pytest_pythonpath_moves_bare_token(tmp_path):
    """pytest-ini: голый `.clacoto` в pythonpath становится `.clacoto/tools`; корень строки — при своём."""
    root = _skeleton(tmp_path / 'ini3', CLACOTO_DIR)
    _write(root / 'pytest.ini', """
        [pytest]
        pythonpath = . .clacoto
        """)
    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0, text
    assert 'pythonpath = . .clacoto/tools' in (root / 'pytest.ini').read_text(encoding='utf-8')
    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0 and 'переносить нечего' in text                  # правка однократна


def test_migrate_conftest_list_gains_src_and_root_ref_moves(tmp_path):
    """conftest: элементу списка добавляют пару `src`; путь в скобках — переписан; присваивание — целое."""
    root = _skeleton(tmp_path / 'conf', CLACOTO_DIR)
    _write(root / 'conftest.py', f'''
        import sys
        from pathlib import Path

        ROOT = Path(__file__).resolve().parent
        TOOLS = (ROOT / '{CLACOTO_DIR}')
        KEEP = Path('{CLACOTO_DIR}')
        for _p in (ROOT / '{CLACOTO_DIR}', ROOT / 'py_modules'):
            if _p.is_dir() and str(_p) not in sys.path:
                sys.path.insert(0, str(_p))
    ''')
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 0, text
    conf = (root / 'conftest.py').read_text(encoding='utf-8')
    assert "TOOLS = (ROOT / '.clacoto' / 'tools')" in conf             # путь в скобках — правило корня
    assert "ROOT / '.clacoto', ROOT / '.clacoto' / 'tools', ROOT / 'py_modules'" in conf
    assert "KEEP = Path('.clacoto')" in conf                            # не элемент списка — не тронуто
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 0 and 'переносить нечего' in text                     # повтор — пустой


def test_migrate_edited_entry_warns_and_stays_byte_for_byte(tmp_path):
    """Правленый руками вход раскладочная часть не затирает: предупреждение, rc 1, файл цел."""
    root = _skeleton(tmp_path / 'ent', CLACOTO_DIR)
    entry = root / CLACOTO_ENTRY
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(TEMPLATE_ENTRY.replace('$ROOT/.clacoto/tools:$ROOT/.clacoto', '$ROOT/.clacoto')
                     .replace('exec "$PY"', 'echo своё\nexec "$PY"'), encoding='utf-8')
    before = entry.read_bytes()
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 1 and 'правился руками' in text
    assert f'{CLACOTO_TOOLS_DIR}' in text and 'PYTHONPATH' in text
    assert entry.read_bytes() == before                                # не затёрт, не дописан
    assert (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'hello_' / 'hello_world.py').is_file()
    assert 'hello_' not in entry.read_text(encoding='utf-8')          # и правок в него не внесено


def _git(root, *args):
    subprocess.run(['git', *args], cwd=str(root), check=True, capture_output=True)


# ----------------------------------------------------------------- scaffold


def test_init_creates_and_is_idempotent(tmp_path):
    root = tmp_path / 'proj'
    root.mkdir()
    (root / 'CLAUDE.md').write_text('\n\n'.join(('# Проект', 'текст')) + '\n', encoding='utf-8')
    first = dict(project_tools_init(root))
    assert first[f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}/clacoto_/clacoto_find.py'] == 'created'
    assert first['CLAUDE.md'] == 'appended'
    assert not (root / CLACOTO_DIR / 'bin').exists()   # вход упразднён: `cct` кладёт в PATH плагин
    find = (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'clacoto_' / 'clacoto_find.py').read_text(encoding='utf-8')
    assert 'class ClacotoFind(ToolFindProject)' in find
    assert first[f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}/clacoto_/__init__.py'] == 'created'   # обвязка в пакете, не рядом с ним
    assert (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'clacoto_' / '__init__.py').exists()
    assert ('${CLACOTO_PYTHON:-${PROJECT_AI_PYTHON:-}}'
            in (REPO / 'bin' / 'cct').read_text(encoding='utf-8'))   # env-цепочка — в входе плагина
    assert 'CLACOTO_NAME' in (root / '.env.example').read_text(encoding='utf-8')
    assert '.venv' in (root / '.gitignore').read_text(encoding='utf-8')

    second = dict(project_tools_init(root))
    assert set(second.values()) == {'skipped'}
    assert (root / 'CLAUDE.md').read_text(encoding='utf-8').count('## Инструменты') == 1
    assert (root / '.gitignore').read_text(encoding='utf-8').count('.env.local') == 1
    # своё не перезаписывается: правка человека остаётся
    (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'hello_' / 'hello_world.py').write_text('# правка\n', encoding='utf-8')
    assert dict(project_tools_init(root))[f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}/hello_/hello_world.py'] == 'skipped'
    assert 'правка' in (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'hello_' / 'hello_world.py').read_text(encoding='utf-8')


def test_init_keeps_legacy_entry_where_it_stands(tmp_path):
    """Проект с прежним входом: scaffold не заводит нового — входов больше нет вовсе."""
    root = _skeleton(tmp_path / 'proj', 'src')
    _entry(root, legacy=True)
    report = dict(project_tools_init(root))
    assert CLACOTO_ENTRY not in report
    assert not (root / CLACOTO_ENTRY).exists()
    assert (root / PROJECT_LEGACY_ENTRY).is_file()      # и прежний не тронут: его сносит migrate


def test_init_namespace_glues_colliding_package(tmp_path):
    """Namespace совпал со слоем: glue вшит, повторная правка — уже skipped."""
    root = tmp_path / 'proj'
    (root / CLACOTO_DIR / 'text_').mkdir(parents=True)
    assert project_tools_init_namespace(root, 'text_') == (f'{CLACOTO_DIR}/text_/__init__.py', 'created')
    assert 'extend_path' in (root / CLACOTO_DIR / 'text_' / '__init__.py').read_text(encoding='utf-8')
    assert project_tools_init_namespace(root, 'text_') == (f'{CLACOTO_DIR}/text_/__init__.py', 'skipped')


def test_init_namespace_without_collision_touches_nothing(tmp_path):
    """Коллизии нет — файла как не было: правка ни при чём."""
    root = tmp_path / 'proj'
    (root / CLACOTO_DIR / 'shop_').mkdir(parents=True)
    assert project_tools_init_namespace(root, 'shop_') == (f'{CLACOTO_DIR}/shop_/__init__.py', 'skipped')
    assert not (root / CLACOTO_DIR / 'shop_' / '__init__.py').exists()


def test_init_namespace_appends_to_filled_init(tmp_path):
    """В обвязке чужой код — только дописка; содержимое остаётся байт в байт."""
    root = tmp_path / 'proj'
    (root / CLACOTO_DIR / 'text_').mkdir(parents=True)
    (root / CLACOTO_DIR / 'text_' / '__init__.py').write_text('import os\n', encoding='utf-8')
    assert project_tools_init_namespace(root, 'text_')[1] == 'appended'
    text = (root / CLACOTO_DIR / 'text_' / '__init__.py').read_text(encoding='utf-8')
    assert text.startswith('import os\n') and 'extend_path' in text


def test_init_scans_existing_namespaces(tmp_path):
    """`init` сам находит совпавшие пакеты в каталоге инструментов — искать их руками не нужно."""
    root = tmp_path / 'proj'
    (root / CLACOTO_DIR / 'text_').mkdir(parents=True)
    report = dict(project_tools_init(root))
    assert report[f'{CLACOTO_DIR}/text_/__init__.py'] == 'created'
    assert f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}/hello_/__init__.py' in report     # hello_ создан scaffold-ом, не glue'ом
    assert 'extend_path' not in (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'hello_' / '__init__.py').read_text(encoding='utf-8')


def test_namespace_glue_makes_both_halves_importable(tmp_path):
    """Механика glue: каталог инструментов первым — и свои модули, и слоевые импортируются одним пакетом."""
    root = tmp_path / 'proj'
    (root / CLACOTO_DIR / 'text_').mkdir(parents=True)
    (root / CLACOTO_DIR / 'text_' / 'text_own.py').write_text('VALUE = "своё"\n', encoding='utf-8')
    project_tools_init_namespace(root, 'text_')
    code = ('import text_.text_own, text_.text_cyrillic;'
            'print(text_.text_own.VALUE, text_.text_cyrillic.__name__)')
    done = subprocess.run(
        [sys.executable, '-c', code],
        env={'PYTHONPATH': f'{root / CLACOTO_DIR}{os.pathsep}{REPO}', 'HOME': str(tmp_path)},
        capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert 'своё' in done.stdout and 'text_.text_cyrillic' in done.stdout


def test_init_bin_end_to_end(tmp_path):
    root = tmp_path / 'proj'
    project_tools_init(root)
    (root / 'clacoto').symlink_to(REPO)
    env = _subprocess_env(root, tmp_path)

    def run(*args):
        # вход проекта упразднён: тот же набор команд — через `cct` плагина
        return subprocess.run([str(REPO / 'bin' / 'cct'), *args], cwd=str(root),
                              capture_output=True, text=True, env=env, timeout=120)

    listing = run('list')
    assert listing.returncode == 0 and 'hello_world' in listing.stdout
    assert 'запуск: cct hello_world' in listing.stdout
    greet = run('hello_world', 'Вася')
    assert greet.returncode == 0 and 'Привет, Вася!' in greet.stdout
    wrong = run('hello_word')
    assert wrong.returncode == 2 and 'did you mean' in wrong.stderr
    # полное имя слоя работает через тот же вход
    layer = run('text_.text_cyrillic', 'Привет')
    assert layer.returncode == 0
    # журнал за подписью имени каталога — имя входа от проекта не зависит
    usage = run('usage')
    assert usage.returncode == 0 and 'hello_world' in usage.stdout


def test_legacy_entry_end_to_end(tmp_path):
    """Старый `bin/project_ai` работает до переноса: глубина и PYTHONPATH прежние — и всё живо."""
    root = _legacy(tmp_path)
    done = subprocess.run([str(root / PROJECT_LEGACY_ENTRY), 'hello_world', 'Вася'],
                          capture_output=True, text=True,
                          env=_subprocess_env(root, tmp_path), timeout=120)
    assert done.returncode == 0 and 'Привет, Вася!' in done.stdout, done.stderr


# ------------------------------------------------------------- CLAUDE.md: секция слоя

NL = '\n'   # перевод строки отдельным токеном: `\n` вплотную к кириллице tool_typo читает как слипание


def _claude_body() -> str:
    """Текущий текст секции слоя — как его кладёт init, без правок теста."""
    from project_.project_tools import _project_tools_template
    return _project_tools_template('claude_section.md.tmpl').read_text(encoding='utf-8').rstrip('\n')


def test_claude_state_after_fresh_init_is_current(tmp_path):
    from project_.project_tools import project_tools_claude_state
    root = tmp_path / 'proj'
    root.mkdir()
    assert project_tools_claude_state(root) == (False, False)   # файла нет — секции нет
    project_tools_init(root)
    assert project_tools_claude_state(root) == (True, True)     # свежая секция — current


def test_claude_state_names_outdated_text(tmp_path):
    from project_.project_tools import (PROJECT_TOOLS_CLAUDE_BEGIN, PROJECT_TOOLS_CLAUDE_END,
                                        project_tools_claude_state)
    root = tmp_path / 'proj'
    root.mkdir()
    project_tools_init(root)
    file = root / 'CLAUDE.md'
    text = file.read_text(encoding='utf-8')
    start, end = text.index(PROJECT_TOOLS_CLAUDE_BEGIN), text.index(PROJECT_TOOLS_CLAUDE_END)
    file.write_text(text[:start] + PROJECT_TOOLS_CLAUDE_BEGIN + NL + NL + 'старые слова'
                    + NL + NL + text[end:], encoding='utf-8')
    assert project_tools_claude_state(root) == (True, False)    # есть, но устарела


def test_init_replaces_stale_section_between_markers(tmp_path):
    """Слоя между маркерами касаются, проекта — нет: вне маркеров файл остаётся байт в байт."""
    from project_.project_tools import PROJECT_TOOLS_CLAUDE_BEGIN, PROJECT_TOOLS_CLAUDE_END
    root = tmp_path / 'proj'
    root.mkdir()
    head = '# Проект «Ромашка»' + NL + NL + 'Своё вступление.' + NL + NL
    tail = NL + NL + '## Правила проекта' + NL + NL + 'Не трогать прод.' + NL
    (root / 'CLAUDE.md').write_text(head + PROJECT_TOOLS_CLAUDE_BEGIN + NL + NL + 'старый текст'
                                    + NL + NL + PROJECT_TOOLS_CLAUDE_END + tail, encoding='utf-8')
    assert dict(project_tools_init(root))['CLAUDE.md'] == 'replaced'
    have = (root / 'CLAUDE.md').read_text(encoding='utf-8')
    assert 'старый текст' not in have and 'Инструменты' in have
    assert have.startswith(head) and have.endswith(tail)       # текст проекта — байт в байт
    assert have.count(PROJECT_TOOLS_CLAUDE_BEGIN) == 1
    assert dict(project_tools_init(root))['CLAUDE.md'] == 'skipped'   # повтор — ни байта


def test_init_replaces_legacy_markerless_section(tmp_path):
    """Секция до маркеров: находится по заголовку, заменяется до следующего `## `, остальное живо."""
    root = tmp_path / 'proj'
    root.mkdir()
    (root / 'CLAUDE.md').write_text(
        '# Проект' + NL + NL + '## Инструменты: сначала поиск' + NL + NL + 'старые слова слоя'
        + NL + NL + '## Своё' + NL + NL + 'остальное не тронуть' + NL, encoding='utf-8')
    assert dict(project_tools_init(root))['CLAUDE.md'] == 'replaced'
    have = (root / 'CLAUDE.md').read_text(encoding='utf-8')
    assert 'старые слова слоя' not in have
    assert '# Проект' in have and '## Своё' + NL + NL + 'остальное не тронуть' in have
    assert have.count('## Инструменты') == 1                   # не дубль, а замена


def test_init_replaces_legacy_section_at_file_end(tmp_path):
    """Старая секция в конце файла (без следующей главы) — тоже заменяется, хвоста не остаётся."""
    root = tmp_path / 'proj'
    root.mkdir()
    (root / 'CLAUDE.md').write_text('# Проект' + NL + NL + '## Инструменты: сначала поиск'
                                    + NL + NL + 'старое' + NL, encoding='utf-8')
    assert dict(project_tools_init(root))['CLAUDE.md'] == 'replaced'
    assert 'старое' not in (root / 'CLAUDE.md').read_text(encoding='utf-8')


# --------------------------------------------------------------- scaffold: env и conftest


def test_init_layers_env_example_when_root_one_taken(tmp_path):
    """Laravel-сюжет: корневой `.env.example` занят проектом — пример ключей слоя уходит в `.clacoto/`."""
    root = tmp_path / 'proj'
    root.mkdir()
    (root / '.env.example').write_text('APP_KEY=\nDB_PASSWORD="секрет в кавычках"\n', encoding='utf-8')
    before = (root / '.env.example').read_bytes()
    report = dict(project_tools_init(root))
    assert report['.env.example'] == 'skipped'
    assert (root / '.env.example').read_bytes() == before       # чужой файл — байт в байт
    layered = (root / CLACOTO_DIR / '.env.example').read_text(encoding='utf-8')
    assert 'CLACOTO_NAME' in layered                        # ключи слоя — под .clacoto/


def test_conftest_ignores_the_layer_dir(tmp_path):
    """pytest из корня проекта не собирает тесты submodule-а: `collect_ignore` в conftest."""
    root = tmp_path / 'proj'
    root.mkdir()
    project_tools_init(root)
    have = (root / 'conftest.py').read_text(encoding='utf-8')
    assert "collect_ignore = ['.clacoto/core', 'clacoto', 'py_modules']" in have


def test_migrate_testpaths_keeps_tests_and_adds_tools(tmp_path):
    """pytest `testpaths` после переноса: `tests` остаётся (тесты в нём есть), темы — добавлены.

    Сюжет кассира: темы с тестами уехали в `.clacoto/tools/`, тесты проекта остались
    в `tests/`.pytest-ini, не тронутый переносом, собирает только `tests` — тесты тем
    молча перестают участвовать в прогоне.
    """
    root = _legacy(tmp_path, git=True)
    _write(root / 'pytest.ini', """
        [pytest]
        python_files = *_test.py
        testpaths = tests
    """)
    _write(root / 'tests' / 'smoke_test.py', 'def test_smoke():\n    assert True\n')
    _write(root / 'src' / 'hello_' / 'hello_helper_test.py', 'def test_helper():\n    assert True\n')

    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True, apply=True)
    assert rc == 0, text
    ini = (root / 'pytest.ini').read_text(encoding='utf-8')
    assert f'testpaths = tests {CLACOTO_TOOLS_DIR}' in ini
    assert f'{CLACOTO_DIR}/hello_' not in ini               # путь темы — каталогом, не темой

    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True,
                                     apply=True)
    assert rc == 0 and 'переносить нечего' in text
    assert f'testpaths = tests {CLACOTO_TOOLS_DIR}' in (root / 'pytest.ini').read_text(encoding='utf-8')


def test_migrate_testpaths_pyproject_drops_empty_tests(tmp_path):
    """`testpaths` в pyproject: пустой `tests` из списка уходит, каталог инструментов приходит."""
    root = _legacy(tmp_path, git=True)
    _write(root / 'pyproject.toml', '''
        [project]
        name = "acme"

        [tool.pytest.ini_options]
        testpaths = ["tests"]
    ''')
    _write(root / 'src' / 'hello_' / 'hello_helper_test.py', 'def test_helper():\n    assert True\n')

    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True, apply=True)
    assert rc == 0, text
    toml = (root / 'pyproject.toml').read_text(encoding='utf-8')
    assert f'testpaths = ["{CLACOTO_TOOLS_DIR}"]' in toml        # tests пуст — не держим
    assert '[tool.pytest.ini_options]' in toml and '[project]' in toml


def test_migrate_testpaths_without_tests_token_is_untouched(tmp_path):
    """Чужой `testpaths` (не про раскладку) — правим только допиской каталога, адреса чужие целы."""
    root = _legacy(tmp_path, git=True)
    _write(root / 'setup.cfg', '''
        [flake8]
        max-line-length = 120

        [tool:pytest]
        testpaths = packages/core/tests
    ''')
    _write(root / 'src' / 'hello_' / 'hello_helper_test.py', 'def test_helper():\n    assert True\n')
    (root / 'packages' / 'core' / 'tests').mkdir(parents=True)
    _write(root / 'packages' / 'core' / 'tests' / 'core_test.py', 'def test_core():\n    assert True\n')

    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True, apply=True)
    assert rc == 0, text
    cfg = (root / 'setup.cfg').read_text(encoding='utf-8')
    assert f'testpaths = packages/core/tests {CLACOTO_TOOLS_DIR}' in cfg
    assert 'max-line-length' in cfg
