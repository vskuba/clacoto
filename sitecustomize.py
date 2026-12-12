"""
Автодовод раскладки слоя до `PYTHONPATH` — режим (a), Docker и `bin/cct`.

Стоит корню слоя попасть в `PYTHONPATH`, как Python при старте сам импортирует этот
файл (это делает `site`): `clacoto_path` раскладывает `hooks/`, `scripts/` и `tools/<тема>/` по
`sys.path` — проектному коду правок не нужно.

Файл живёт по одному имени с чужим `sitecustomize` (например, системным от Ubuntu), а
виден бывает первым — поэтому дальше зовётся тот, что следующий по `sys.path`: чужие
делы `sitecustomize` не должны молча пропадать.

Ничего здесь не имеет права уронить интерпретатор: любой сбой — молчаливый пропуск,
загружается Python дальше как умел.
"""
import os
import sys

try:
    import clacoto_path  # noqa: F401  — сам раскладывает этажи при импорте
except Exception:
    pass

try:
    # Тот ли это sitecustomize, что видит site: вызываем следующий по пути, минуя себя.
    _here = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
    _rest = [entry for entry in sys.path
             if os.path.realpath(entry or os.getcwd()) != _here]
    # Кандидат ищем файлом (`importlib` на пустом месте не дорожим — старт дешевле),
    # а зовём уже через `PathFinder`: у чужого файла может быть свой loader.
    if any(os.path.isfile(os.path.join(entry, 'sitecustomize.py')) for entry in _rest):
        import importlib.machinery
        import importlib.util

        _spec = importlib.machinery.PathFinder.find_spec('sitecustomize', _rest)
        if _spec is not None and _spec.loader is not None:
            _other = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(_other)
except Exception:
    pass
