"""`project_tools_test`: разрешение имён, делегирование поиска, журнал, идемпотентность scaffold.

Проект подменный: временный корень с `src/` и symlink `py_modules` на этот репозиторий —
так проверяется и механика диспетчера, и то, что сгенерированный `bin/<имя>` действительно
запускается. Общий слой ранжированием не участвует ни в одной проверке: здесь — разрешение
имён, делегирование и файлы.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from project_.project_tools import (project_tools_find_class, project_tools_find_local,
                                    project_tools_index, project_tools_init,
                                    project_tools_list_text, project_tools_main,
                                    project_tools_names, project_tools_resolve,
                                    project_tools_run, project_tools_usage)

REPO = Path(__file__).resolve().parents[1]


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
        return project_tools_main(argv)
    finally:
        sys.path[:] = old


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


def test_main_unknown_module_is_two(tmp_path, capsys):
    root = _project(tmp_path)
    assert _run_root(root, ['--name', 'acme', '--root', str(root), 'нет-такого']) == 2
    err = capsys.readouterr().err
    assert 'did you mean' in err and 'bin/acme find' in err


def test_main_runs_short_name_and_logs(tmp_path, monkeypatch, capsys):
    journal = tmp_path / 'usage.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(journal))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    root = _project(tmp_path)
    rc = _run_root(root, ['--name', 'acme', '--root', str(root), 'hello-world', 'Вася'])
    assert rc == 0 and 'Привет, Вася!' in capsys.readouterr().out
    events = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]
    run = [e for e in events if e['kind'] == 'run']
    assert run and run[-1]['project'] == 'acme' and run[-1]['name'] == 'hello_.hello_world'
    assert run[-1]['rc'] == 0 and run[-1]['sec'] >= 0


def test_main_run_captures_output(tmp_path, capsys):
    root = _project(tmp_path)
    # дефис в коротком имени — то же, что подчёркивание
    assert _run_root(root, ['--name', 'acme', '--root', str(root), 'hello-world']) == 0
    assert 'Привет, мир!' in capsys.readouterr().out


def test_list_text_marks_broken_and_empty_docstring(tmp_path):
    root = _project(tmp_path)
    _write(root / 'src' / 'misc_' / 'misc_nodoc.py', '''
        if __name__ == '__main__':
            pass
    ''')
    (root / 'src' / 'misc_' / 'misc_broken.py').write_text('def broken(:\n', encoding='utf-8')
    text = project_tools_list_text('acme', root)
    assert 'hello_world' in text and 'запуск: bin/acme hello_world' in text
    assert 'докстринг пуст' in text and 'не разбирается' in text
    assert 'hello_world_test' not in text      # тесты — не инструменты


def test_find_local_ranks_module_docstrings(tmp_path):
    root = _project(tmp_path)
    hits = project_tools_find_local('поздороваться по имени', root=root)
    assert hits and hits[0]['module'] == 'hello_.hello_world' and hits[0]['score'] > 0
    assert project_tools_find_local('сверить сертификат', root=root) == []


def test_find_delegates_to_project_class(tmp_path):
    root = _project(tmp_path)
    root = root.parent / 'delta'      # имя проекта = имя модуля поиска: delta_.delta_find
    root.mkdir()
    (root / 'py_modules').symlink_to(REPO)
    _write(root / 'src' / 'delta_' / 'delta_find.py', '''
        from tool_.tool_find_project import ToolFindProject


        class DeltaFind(ToolFindProject):
            """ПоискDelta: только свои корни, без слоя."""

            def roots(self):
                return []

            def entry(self):
                return 'bin/delta find'
    ''')
    old = list(sys.path)
    sys.path.insert(0, str(root / 'src'))
    try:
        finder = project_tools_find_class('delta', root)
        assert type(finder).__name__ == 'DeltaFind'
        assert project_tools_find_class('delta', root).entry() == 'bin/delta find'
    finally:
        sys.path[:] = old


def test_find_class_falls_back_to_default(tmp_path):
    root = _project(tmp_path)
    finder = project_tools_find_class('zeta-unseen', root)
    # имя в entry — как дано: точка входа называется ровно так, как её зовут
    assert finder.entry() == 'bin/zeta-unseen find'
    assert [Path(r).name for r in finder.roots()] == ['src']


def test_usage_filters_own_project(tmp_path):
    journal = tmp_path / 'usage.jsonl'
    lines = [{'t': 1, 'kind': 'run', 'project': 'acme', 'name': 'hello_.hello_world', 'rc': 0},
             {'t': 2, 'kind': 'run', 'project': 'other', 'name': 'db_.db_query', 'rc': 0}]
    journal.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in lines), encoding='utf-8')
    root = _project(tmp_path)
    text = project_tools_usage('acme', root, path=str(journal))
    assert 'hello_.hello_world' in text and 'db_.db_query' not in text
    assert 'журнал пуст' in project_tools_usage('empty', root, path=str(journal))


def test_names_forms():
    assert project_tools_names('my-tool') == {'name': 'my-tool', 'py': 'my_tool',
                                             'Name': 'MyTool', 'NAME': 'MY_TOOL'}


# ----------------------------------------------------------------- scaffold


def test_init_creates_and_is_idempotent(tmp_path):
    root = tmp_path / 'proj'
    root.mkdir()
    (root / 'CLAUDE.md').write_text('\n\n'.join(('# Проект', 'текст')) + '\n', encoding='utf-8')
    first = dict(project_tools_init('acme', root))
    assert first['bin/acme'] == 'created' and first['CLAUDE.md'] == 'appended'
    assert (root / 'bin' / 'acme').stat().st_mode & 0o111        # исполняемый
    find = (root / 'src' / 'acme_' / 'acme_find.py').read_text(encoding='utf-8')
    assert 'class AcmeFind(ToolFindProject)' in find and "'bin/acme find'" in find
    assert '${ACME_PYTHON:-}' in (root / 'bin' / 'acme').read_text(encoding='utf-8')

    second = dict(project_tools_init('acme', root))
    assert set(second.values()) == {'skipped'}
    assert (root / 'CLAUDE.md').read_text(encoding='utf-8').count('## Инструменты') == 1
    assert (root / '.gitignore').read_text(encoding='utf-8').count('.env.local') == 1
    # своё не перезаписывается: правка человека остаётся
    (root / 'src' / 'hello_' / 'hello_world.py').write_text('# правка\n', encoding='utf-8')
    assert project_tools_init('acme', root)[3][1] == 'skipped'
    assert 'правка' in (root / 'src' / 'hello_' / 'hello_world.py').read_text(encoding='utf-8')


def test_init_bin_end_to_end(tmp_path):
    root = tmp_path / 'proj'
    project_tools_init('acme', root)
    (root / 'py_modules').symlink_to(REPO)
    env = {'HOME': str(tmp_path / 'home'), 'PATH': '/usr/bin:/bin',
           'ACME_PYTHON': sys.executable}

    def run(*args):
        return subprocess.run([str(root / 'bin' / 'acme'), *args], capture_output=True,
                              text=True, env=env, timeout=120)

    listing = run('list')
    assert listing.returncode == 0 and 'hello_world' in listing.stdout
    greet = run('hello_world', 'Вася')
    assert greet.returncode == 0 and 'Привет, Вася!' in greet.stdout
    wrong = run('hello_word')
    assert wrong.returncode == 2 and 'did you mean' in wrong.stderr
    # полный имя слоя работает через тот же bin
    layer = run('text_.text_cyrillic', 'Привет')
    assert layer.returncode == 0
