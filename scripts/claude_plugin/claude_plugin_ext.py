"""Точки расширения: чужие модули ищутся по имени на `sys.path`, без реестра и переменных.

Clacoto не знает ни про один конкретный харнес: вместо импорта конкретного пакета
он обходит `sys.path` и ищет импортируемые модули с именем по префиксу —
`claude_session_ext_*` для панелей и таблиц сессий, `claude_hook_ext_*` для хуков.
Нашёл — зовёт их документированные функции (см. `docs/claude_plugin_ext.md`); нет модуля,
или он упал на импорте, или функция бросила — нейтральное поведение по умолчанию.
За расширение отвечает тот, чей этаж лёг на `sys.path`: запускатель плагина сам
решает, какие точки расширения увидят его процессы.

⚠ Обход — по фактическому `sys.path` и без кэша результата: путь живёт весь прогон
(`conftest`-ы и запускатели дописывают этажи на лету), а хук — процесс на секунду;
цена кэша — устаревший список на ровно одном прогоне. (Проверка `find_spec`-ом по
заранее известному списку имён не годится: тогда clacoto знал бы имена расширений.)
"""
import importlib
import pkgutil
import sys

# Семьи модулей расширения: имя модуля = префикс + имя харнеса, `claude_session_ext_<имя>`.
CLAUDE_PLUGIN_EXT_SESSION = 'claude_session_ext_'
CLAUDE_PLUGIN_EXT_HOOK = 'claude_hook_ext_'


def claude_plugin_ext_modules(prefix: str = CLAUDE_PLUGIN_EXT_SESSION) -> list:
    """Модули `prefix*`, видимые на `sys.path`, — в алфавитном порядке имени.

    Один обход `pkgutil.iter_modules` по всем этажам сразу: имя ищется префиксом,
    а не списком кандидатов, — неизвестное clacoto расширение найдётся само.
    Модуль, который не импортируется (сломан, нет зависимостей), пропускается:
    расширение не имеет права валить вызывающего.
    """
    names = set()

    for entry in sys.path:
        try:
            # Префикс — сами: `iter_modules` своим `prefix` не фильтрует, а клеит его
            # к найденному имени (он для пакетов вида `pkg.`). Тестовые модули (`*_test`)
            # отсекаем: под префикс они попадают, а расширению в панели и хуке место
            # не в pytest-фикстурах.
            names.update(name for _, name, _ in pkgutil.iter_modules([entry])
                         if name.startswith(prefix) and not name.startswith('__')
                         and not name.endswith('_test'))
        except (OSError, ValueError, ImportError):      # этаж недоступен, кривой path hook
            continue

    modules = []

    for name in sorted(names):
        try:
            modules.append(importlib.import_module(name))
        except Exception:                              # noqa: BLE001 — чужой код, любые ломки
            continue

    return modules


def claude_plugin_ext_call(prefix: str, name: str, *args, **kwargs) -> list:
    """Результаты функции `name` каждого модуля семьи `prefix`; порядок — по имени модуля.

    Модуль без такой функции пропускается; модуль, бросивший на вызове, тоже:
    расширению, которое вышло из строя, место в нейтральном поведении по умолчанию,
    а не в падении хука или панели.
    """
    out = []

    for module in claude_plugin_ext_modules(prefix):
        func = getattr(module, name, None)

        if func is None:
            continue

        try:
            out.append(func(*args, **kwargs))
        except Exception:                              # noqa: BLE001 — см. докстринг
            continue

    return out


def claude_plugin_ext_first(prefix: str, name: str, *args, default=None, **kwargs):
    """Первый непустой результат `name` среди модулей семьи; нет — `default`.

    Для функций-значков и подписей, где ответ одного расширения и есть ответ.
    """
    for value in claude_plugin_ext_call(prefix, name, *args, **kwargs):
        if value:
            return value

    return default


def claude_plugin_ext_any(prefix: str, name: str, *args, **kwargs) -> bool:
    """Истинно, если хоть одно расширение ответило истиной (пороги, разрешения)."""
    return any(claude_plugin_ext_call(prefix, name, *args, **kwargs))


def claude_plugin_ext_merge(prefix: str, name: str, *args, default=None, **kwargs) -> dict:
    """Слитые словарные результаты `name`: позже модуля по алфавиту — перезаписывает.

    Для колонок таблиц и весов, где каждое расширение добавляет своё.
    """
    out = dict(default or {})

    for value in claude_plugin_ext_call(prefix, name, *args, **kwargs):
        if isinstance(value, dict):
            out.update(value)

    return out


if __name__ == '__main__':
    # Что видно на текущем sys.path: имя расширения и откуда файл — отладка этажей
    # и запускателей. Пусто — расширений нет, поведение везде нейтральное.
    for _family in (CLAUDE_PLUGIN_EXT_SESSION, CLAUDE_PLUGIN_EXT_HOOK):
        for _module in claude_plugin_ext_modules(_family):
            print(f'{_module.__name__}: {getattr(_module, "__file__", "?")}')
