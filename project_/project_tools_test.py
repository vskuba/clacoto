"""`project_tools_test`: разрешение имён, делегирование поиска, журнал, идемпотентность scaffold.

Проект подменный: временный корень с `src/` и symlink `py_modules` на этот репозиторий —
так проверяется и механика диспетчера, и то, что развёрнутый `bin/project_ai` действительно
запускается. Имя входа общее во всех проектах, поэтому и имя проекта для журнала берётся не
из входа: по умолчанию — из имени корня, поверх — `PROJECT_AI_NAME`. Общий слой ранжированием
не участвует ни в одной проверке: здесь — разрешение имён, делегирование и файлы.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from project_.project_tools import (PROJECT_TOOLS_NAME_ENV, project_tools_find_class,
                                    project_tools_find_local, project_tools_index,
                                    project_tools_init, project_tools_init_namespace,
                                    project_tools_list_text, project_tools_main,
                                    project_tools_project, project_tools_resolve,
                                    project_tools_run, project_tools_usage)

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _clean_project_name():
    """`project_tools_main` пишет `PROJECT_AI_NAME` в окружение процесса напрямую.

    `monkeypatch.delenv` ничего не запоминает, когда переменной нет, — и правку диспетчера
    не отменял бы: тесты травили бы подписью `acme` уже чужие проверки.
    """
    old = os.environ.pop(PROJECT_TOOLS_NAME_ENV, None)
    yield
    os.environ.pop(PROJECT_TOOLS_NAME_ENV, None)
    if old is not None:
        os.environ[PROJECT_TOOLS_NAME_ENV] = old


def _project(tmp_path, name='acme'):
    """Корень проекта с `src/hello_/hello_world.py` и `py_modules` на этот репозиторий."""
    root = tmp_path / name
    (root / 'src' / 'hello_').mkdir(parents=True)
    (root / 'src' / 'hello_' / '__init__.py').write_text('', encoding='utf-8')
    _write(root / 'src' / 'hello_' / 'hello_world.py', '''
        """Поздороваться с человеком и выбрать язык по имени — пример инструмента."""
        import sys


        def hello_world_greet(name):
            """По-русски — кириллическое имя, по-английски — остальное."""
            return f'Привет, {name}!'


        if __name__ == '__main__':
            print(hello_world_greet(sys.argv[1] if len(sys.argv) > 1 else 'мир'))
    ''')
    (root / 'py_modules').symlink_to(REPO)
    return root


def _write(file, text):
    from textwrap import dedent
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(dedent(text).lstrip('\n'), encoding='utf-8')


def _run_root(root, argv, env=None):
    """`project_tools_main` от имени корня: PYTHONPATH — src проекта плюс слой."""
    old = list(sys.path)
    sys.path[:] = [str(root / 'src'), str(root / 'py_modules'), *old]
    try:
        return project_tools_main(['--root', str(root), *argv])
    finally:
        sys.path[:] = old


def test_project_name_is_the_root_dir_by_default(tmp_path):
    root = _project(tmp_path)
    assert project_tools_project(root) == 'acme'
    assert project_tools_project(Path(str(root) + '/..')) == tmp_path.name


def test_project_name_env_wins(tmp_path, monkeypatch):
    root = _project(tmp_path)
    monkeypatch.setenv(PROJECT_TOOLS_NAME_ENV, 'sferum')
    assert project_tools_project(root) == 'sferum'


def test_resolve_short_full_and_dash(tmp_path):
    root = _project(tmp_path)
    assert project_tools_resolve('hello_world', root)['module'] == 'hello_.hello_world'
    assert project_tools_resolve('hello-world', root)['module'] == 'hello_.hello_world'
    # полное имя слоя — своим файлом в py_modules, без импорта
    assert project_tools_resolve('text_.text_cyrillic', root)['known']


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
    _write(root / 'src' / 'shop_' / 'circleci_watch.py', '''
        """Следить за своим circleci — инструмент проекта с именем слоя."""
    ''')
    assert project_tools_resolve('circleci_watch', root)['module'] == 'shop_.circleci_watch'


def test_resolve_layer_short_name_without_submodule(tmp_path):
    """Проект без symlink `py_modules`: короткие имена ищутся в слое, где живёт сам модуль."""
    root = tmp_path / 'bare'
    (root / 'src').mkdir(parents=True)
    assert project_tools_resolve('circleci_watch', root)['module'] == 'circleci_.circleci_watch'


def test_resolve_layer_typo_suggests_short_name(tmp_path):
    """Опечатка в коротком имени слоя подсказывается и коротким именем слоя."""
    root = _project(tmp_path)
    assert 'circleci_watch' in project_tools_resolve('circleci_watc', root)['suggest']


def test_index_accepts_src_dir_itself(tmp_path):
    """Опись строится и по корню, и по самому `src` — проекту нечем перекрывать обход."""
    root = _project(tmp_path)
    from_root = {r['module'] for r in project_tools_index(root)}
    from_src = {r['module'] for r in project_tools_index(root / 'src')}
    assert from_root == from_src == {'hello_.hello_world'}


def test_resolve_from_records_touches_no_files(tmp_path):
    """С описью резолвер живёт по записям: короткое, дефис, суффикс `_`, подсказки — всё без диска."""
    records = project_tools_index(_project(tmp_path) / 'src')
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
    assert 'did you mean' in err and 'bin/project_ai find' in err


def test_main_resolve_hook_renames_before_suggesting(tmp_path, capsys):
    """Хук `project_ai_resolve` называет нового хозяина имени — и запускает его, а не сдаётся."""
    root = _project(tmp_path)
    _write(root / 'src' / 'project_ai_' / 'project_ai_resolve.py', '''
        import sys


        def project_ai_resolve(name):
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
    _write(root / 'src' / 'project_ai_' / 'project_ai_resolve.py', 'raise RuntimeError("нет базы")\n')
    assert _run_root(root, ['hello_worldz']) == 2
    err = capsys.readouterr().err
    assert 'project_ai_resolve' in err and 'did you mean' in err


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
    """Имя в журнале — `PROJECT_AI_NAME`, а не имя каталога: точка входа от проекта не зависит."""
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
    _write(root / 'src' / 'misc_' / 'misc_nodoc.py', '''
        if __name__ == '__main__':
            pass
    ''')
    (root / 'src' / 'misc_' / 'misc_broken.py').write_text('def broken(:\n', encoding='utf-8')
    text = project_tools_list_text(root)
    assert 'hello_world' in text and 'запуск: bin/project_ai hello_world' in text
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
    _write(root / 'src' / 'logs_' / 'logs_errors.py', '''
        """Ошибки в журнале: строки ERROR и номера заказов в них.

        Ищут словами: разбор журнала заказов; какие заказы падали.

            bin/project_ai logs_errors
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
    """Класс поиска берётся из `src/project_ai_/project_ai_find.py`, имя входа — общее."""
    root = _project(tmp_path)
    _write(root / 'src' / 'project_ai_' / 'project_ai_find.py', '''
        from tool_.tool_find_project import ToolFindProject


        class ProjectAiFind(ToolFindProject):
            """Поиск подменного проекта: только свои корни, без слоя."""

            def roots(self):
                return []
    ''')
    finder = project_tools_find_class(root)

    assert type(finder).__name__ == 'ProjectAiFind'
    assert finder.entry() == 'bin/project_ai find'


def test_find_class_of_one_root_survives_another_root(tmp_path):
    """Фиксированное имя модуля не должно подмешивать класс из чужого корня через `sys.modules`."""
    first, second = _project(tmp_path, 'first'), _project(tmp_path, 'second')
    for root, roots in ((first, "root / 'src'"), (second, '')):
        _write(root / 'src' / 'project_ai_' / 'project_ai_find.py', f'''
            from pathlib import Path

            from tool_.tool_find_project import ToolFindProject

            root = Path({str(root)!r})


            class ProjectAiFind(ToolFindProject):
                """Поиск своего корня — корень и назван."""

                def roots(self):
                    return [{roots}]
        ''')
    assert [Path(r).name for r in project_tools_find_class(first).roots()] == ['src']
    assert project_tools_find_class(second).roots() == []


def test_find_class_falls_back_to_default(tmp_path):
    root = _project(tmp_path)
    finder = project_tools_find_class(root)
    # имя входа общее: поиск без своего класса зовётся ровно так, как печатают подсказки
    assert finder.entry() == 'bin/project_ai find'
    assert [Path(r).name for r in finder.roots()] == ['src']


def test_find_class_broken_file_falls_back(tmp_path, capsys):
    """Битый поисковый файл — не трейсбак: заметка и дефолтный поиск по `src`."""
    root = _project(tmp_path)
    (root / 'src' / 'project_ai_').mkdir(parents=True)
    (root / 'src' / 'project_ai_' / 'project_ai_find.py').write_text('def broken(:\n', encoding='utf-8')
    finder = project_tools_find_class(root)

    assert finder.entry() == 'bin/project_ai find'
    assert 'project_ai_find' in capsys.readouterr().err


def test_usage_filters_own_project(tmp_path):
    journal = tmp_path / 'usage.jsonl'
    lines = [{'t': 1, 'kind': 'run', 'project': 'acme', 'name': 'hello_.hello_world', 'rc': 0},
             {'t': 2, 'kind': 'run', 'project': 'other', 'name': 'db_.db_query', 'rc': 0}]
    journal.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in lines), encoding='utf-8')
    root = _project(tmp_path)
    text = project_tools_usage('acme', root, path=str(journal))
    assert 'hello_.hello_world' in text and 'db_.db_query' not in text
    assert 'журнал пуст' in project_tools_usage('empty', root, path=str(journal))


# ----------------------------------------------------------------- scaffold


def test_init_creates_and_is_idempotent(tmp_path):
    root = tmp_path / 'proj'
    root.mkdir()
    (root / 'CLAUDE.md').write_text('\n\n'.join(('# Проект', 'текст')) + '\n', encoding='utf-8')
    first = dict(project_tools_init(root))
    assert first['bin/project_ai'] == 'created' and first['CLAUDE.md'] == 'appended'
    assert (root / 'bin' / 'project_ai').stat().st_mode & 0o111         # исполняемый
    find = (root / 'src' / 'project_ai_' / 'project_ai_find.py').read_text(encoding='utf-8')
    assert 'class ProjectAiFind(ToolFindProject)' in find
    assert first['src/project_ai_/__init__.py'] == 'created'      # обвязка в пакете, не рядом с ним
    assert (root / 'src' / 'project_ai_' / '__init__.py').exists()
    assert '${PROJECT_AI_PYTHON:-}' in (root / 'bin' / 'project_ai').read_text(encoding='utf-8')
    assert 'PROJECT_AI_NAME' in (root / '.env.example').read_text(encoding='utf-8')
    assert '.venv' in (root / '.gitignore').read_text(encoding='utf-8')

    second = dict(project_tools_init(root))
    assert set(second.values()) == {'skipped'}
    assert (root / 'CLAUDE.md').read_text(encoding='utf-8').count('## Инструменты') == 1
    assert (root / '.gitignore').read_text(encoding='utf-8').count('.env.local') == 1
    # своё не перезаписывается: правка человека остаётся
    (root / 'src' / 'hello_' / 'hello_world.py').write_text('# правка\n', encoding='utf-8')
    assert dict(project_tools_init(root))['src/hello_/hello_world.py'] == 'skipped'
    assert 'правка' in (root / 'src' / 'hello_' / 'hello_world.py').read_text(encoding='utf-8')


def test_init_namespace_glues_colliding_package(tmp_path):
    """Namespace совпал со слоем: glue вшит, повторная правка — уже skipped."""
    root = tmp_path / 'proj'
    (root / 'src' / 'text_').mkdir(parents=True)
    assert project_tools_init_namespace(root, 'text_') == ('src/text_/__init__.py', 'created')
    assert 'extend_path' in (root / 'src' / 'text_' / '__init__.py').read_text(encoding='utf-8')
    assert project_tools_init_namespace(root, 'text_') == ('src/text_/__init__.py', 'skipped')


def test_init_namespace_without_collision_touches_nothing(tmp_path):
    """Коллизии нет — файла как не было: правка ни при чём."""
    root = tmp_path / 'proj'
    (root / 'src' / 'shop_').mkdir(parents=True)
    assert project_tools_init_namespace(root, 'shop_') == ('src/shop_/__init__.py', 'skipped')
    assert not (root / 'src' / 'shop_' / '__init__.py').exists()


def test_init_namespace_appends_to_filled_init(tmp_path):
    """В обвязке чужой код — только дописка; содержимое остаётся байт в байт."""
    root = tmp_path / 'proj'
    (root / 'src' / 'text_').mkdir(parents=True)
    (root / 'src' / 'text_' / '__init__.py').write_text('import os\n', encoding='utf-8')
    assert project_tools_init_namespace(root, 'text_')[1] == 'appended'
    text = (root / 'src' / 'text_' / '__init__.py').read_text(encoding='utf-8')
    assert text.startswith('import os\n') and 'extend_path' in text


def test_init_scans_existing_namespaces(tmp_path):
    """`init` сам находит совпавшие пакеты в `src` — искать их руками не нужно."""
    root = tmp_path / 'proj'
    (root / 'src' / 'text_').mkdir(parents=True)
    report = dict(project_tools_init(root))
    assert report['src/text_/__init__.py'] == 'created'
    assert 'src/hello_/__init__.py' in report          # hello_ создан scaffold-ом, не glue'ом
    assert 'extend_path' not in (root / 'src' / 'hello_' / '__init__.py').read_text(encoding='utf-8')


def test_namespace_glue_makes_both_halves_importable(tmp_path):
    """Механика glue: `src` первым — и свои модули, и слоевые импортируются одним пакетом."""
    root = tmp_path / 'proj'
    (root / 'src' / 'text_').mkdir(parents=True)
    (root / 'src' / 'text_' / 'text_own.py').write_text('VALUE = "своё"\n', encoding='utf-8')
    project_tools_init_namespace(root, 'text_')
    code = ('import text_.text_own, text_.text_cyrillic;'
            'print(text_.text_own.VALUE, text_.text_cyrillic.__name__)')
    done = subprocess.run(
        [sys.executable, '-c', code],
        env={'PYTHONPATH': f'{root / "src"}{os.pathsep}{REPO}', 'HOME': str(tmp_path)},
        capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert 'своё' in done.stdout and 'text_.text_cyrillic' in done.stdout


def test_init_bin_end_to_end(tmp_path):
    root = tmp_path / 'proj'
    project_tools_init(root)
    (root / 'py_modules').symlink_to(REPO)
    env = {'HOME': str(tmp_path / 'home'), 'PATH': '/usr/bin:/bin',
           'PROJECT_AI_PYTHON': sys.executable}

    def run(*args):
        return subprocess.run([str(root / 'bin' / 'project_ai'), *args], capture_output=True,
                              text=True, env=env, timeout=120)

    listing = run('list')
    assert listing.returncode == 0 and 'hello_world' in listing.stdout
    assert 'запуск: bin/project_ai hello_world' in listing.stdout
    greet = run('hello_world', 'Вася')
    assert greet.returncode == 0 and 'Привет, Вася!' in greet.stdout
    wrong = run('hello_word')
    assert wrong.returncode == 2 and 'did you mean' in wrong.stderr
    # полное имя слоя работает через тот же bin
    layer = run('text_.text_cyrillic', 'Привет')
    assert layer.returncode == 0
    # журнал за подписью имени каталога — имя входа от проекта не зависит
    usage = run('usage')
    assert usage.returncode == 0 and 'proj' in usage.stdout
