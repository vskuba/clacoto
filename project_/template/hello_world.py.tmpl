"""
Поздороваться с человеком и выбрать язык по имени — пример инструмента проекта.

Первая строка докстринга — то, по чему ищет `project_ai/bin/project_ai find "<словами>"`: стоять здесь
должны те слова, которыми задачу спросили бы. Правила те же, что у общего слоя:
`py_modules/docs/project_tools.md` и `py_modules/docs/code_rules.md`. Показан и главный
порядок проекта: своё — тонкая обёртка над готовым из py_modules (`text_cyrillic_has`),
а не новый код на `re`.

CLI:

    project_ai/bin/project_ai hello_world Вася
"""
import argparse
import sys

from text_.text_cyrillic import text_cyrillic_has


def hello_world_greet(name: str) -> str:
    """Поздороваться с человеком по имени: по-русски — кириллическое, по-английски — остальное."""
    return f'Привет, {name}!' if text_cyrillic_has(name) else f'Hello, {name}!'


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='hello_world', description='Поздороваться с человеком')
    ap.add_argument('name', nargs='?', default='мир', help='к кому обратиться')
    print(hello_world_greet(ap.parse_args(argv).name))
    return 0


if __name__ == '__main__':
    sys.exit(_main())
