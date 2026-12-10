"""
Поиск логов проекта: где искать среду — решает LogSource, бэкенды — чужие (opensearch_, файлы).

«Найди ошибки заказа в логах стейджа» — раньше ответ жил в трёх местах: индекс OpenSearch в
одном скрипте, путь к файлу — в другом, cookie — в третьем. `LogSource` описывает источник
логов один раз в `project_ai/project_ai_/project_ai_logs.py` (какая среда, где лежит, чем
авторизоваться, чем фильтровать сервис), а `project_logs_search` только спрашивает его и
делегает общему бэкенду: `opensearch_.opensearch_hits` для OpenSearch, чтение файла — для
`kind='file'`. Своих клиентов Dashboards или парсеров файла слой не заводит.

    project_ai/bin/project_ai project_.project_logs "order AND timeout" --env stage --service orders
    project_ai/bin/project_ai project_.project_logs "5xx" --env prod --since 2h --limit 20

Cookie сессии за SSO обновляют не руками: браузер «Copy as cURL» →
`project_logs_curl_cookie(curl_text)` разбирает текст на url/заголовки/cookie; значений
наружу модуль не печатает никогда.

`kind='command'` — точка расширения: исполнителя в слое нет, его объявляет сам файл
`project_ai/project_ai_/project_ai_logs.py` (см. docstring `LogSource`).
"""
import argparse
import json
import os
import re
import sys
import dataclasses
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from project_.project_env import project_env_host, project_env_registry
from project_.project_keys import project_key
from project_.project_tools import (PROJECT_TOOLS_LOGS_FILE, PROJECT_TOOLS_NS,
                                    project_tools_declaration, project_tools_load)

# Роль хоста Dashboards в EnvRegistry: откуда берут url, когда шаблон не задан.
PROJECT_LOGS_ROLE = 'opensearch'
# `1h`, `30m`, `2d`, `45s` — окно поиска для файлов; OpenSearch понимает их сам как `now-…`.
PROJECT_LOGS_DURATION = re.compile(r'^(\d+)([smhd])$')
_PROJECT_LOGS_UNIT = {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}
# Что считается «без фильтра»: для файла и для Lucene — одинаковые заглушки.
PROJECT_LOGS_WILDCARD = ('all', '*', '')


@dataclass(frozen=True)
class LogSource:
    """Источник логов: где искать среду, чем авторизоваться и чем резать по сервису.

    Args:
        kind: `'file'` (читать файл), `'opensearch'` (делегат `opensearch_`),
            `'command'` — точка расширения, слой его не выполняет.
        env: какая среда этим источником закрывается; пусто — любая (подходит последней).
        path: `file`: путь, шаблоны `{env}` и `{name}` (сервис).
        index_template: `opensearch`: индекс, шаблоны `{env}`/`{name}`.
        url_template: `opensearch`: адрес Dashboards, шаблон `{env}`; пусто — роль
            `opensearch` из реестра сред.
        auth_key: `opensearch`: поле ключа cookie по конвенции `<PREFIX>_<ENV>_<поле>`;
            пусто — конфиг по умолчанию самого бэкенда (`.env.local`).
        auth_saml_key: `opensearch`: поле второй половины SAML-сессии, если установка
            требует пару cookie.
        service_filter: `file`: подстрока строки лога; `opensearch`: фрагмент Lucene
            с `{name}` (`serviceName:"{name}"`). Берут из `ServiceRegistry.log_filter`.
    """
    kind: str = 'file'
    env: str = ''
    path: str = ''
    index_template: str = ''
    url_template: str = ''
    auth_key: str = ''
    auth_saml_key: str = ''
    service_filter: str = ''


def project_logs_search(query: str, env: str, service: str = '', since: str = '1h',
                        limit: int = 100, sources=None, env_reg=None,
                        root: str = '.') -> list[dict]:
    """
    Найти записи в логах среды: источник ищет LogSource, данные отдаёт чужой бэкенд.

    Ищут словами: найти ошибки в логах стейджа; логи сервиса за час; поиск по логам.

    Args:
        query: подстрока для `file` (регистронезависимо), Lucene-строка для `opensearch`;
            `all`/`*` — без фильтра.
        env: среда.
        service: сервис в любом из имён (`project_service`); пусто — все сервисы.
        since: окно: `1h`/`30m`/`2d`, `now-…`, ISO-дата или пусто.
        limit: не больше записей (для файла — хвост).
        sources: список `LogSource`; пусто — подгрузить из `project_ai/project_ai_/project_ai_logs.py`.
        env_reg: реестр сред (url/ключи); пусто — из `project_ai/project_ai_/project_ai_env.py`.
        root: корень проекта.

    Returns:
        list[dict]: хиты как у `opensearch_hits` — `{index, id, ts, _source}`; у файла
            `_source` — `{'line': …}`; в порядке от старых к новым, хвостом `limit`.

    Raises:
        ValueError: источник среды не найден, файла нет, url/ключ не собрались, или
            `kind='command'` (расширение — на стороне проекта).
    """
    sources = sources if sources is not None else project_logs_sources(root)
    source = _project_logs_pick(sources, env)
    if source.kind == 'file':
        return _project_logs_file_hits(source, env, service, query, since, limit)
    if source.kind == 'opensearch':
        return _project_logs_os_hits(source, env, service, query, since, limit,
                                     env_reg, root)
    raise ValueError(f"kind {source.kind!r} слой не выполняет: 'command' — точка "
                     f"расширения, выполнитель объявляет сам файл {PROJECT_TOOLS_LOGS_FILE}")


def project_logs_sources(root: str = '.') -> list[LogSource]:
    """
    Источники логов из `project_ai/project_ai_/project_ai_logs.py`, в порядке объявления; нет файла — [].

    Args:
        root: корень проекта.

    Returns:
        list[LogSource]: экземпляры `LogSource` из пространства имён модуля.
    """
    module = project_tools_load(project_tools_declaration(Path(root), PROJECT_TOOLS_LOGS_FILE),
                                f'{PROJECT_TOOLS_NS}project_ai_logs')
    if module is None:
        return []
    # isinstance не годится: под диспетчером модуль живёт в двух копиях (`__main__` и
    # импорт), и объявленный экземпляр построен копией импорта — сверяем по полям.
    return [value for value in vars(module).values()
            if type(value).__name__ == 'LogSource'
            and {f.name for f in dataclasses.fields(value)} >= {'kind', 'env', 'path'}]


def project_logs_curl_cookie(curl_text: str) -> dict:
    """
    Разобрать «Copy as cURL» из браузера на url, заголовки и cookie — сессия за SSO.

    Ищут словами: вытащить куки из curl; обновить сессию дашборда из браузера;
    распарсить copy as curl.

    Args:
        curl_text: текст команды из F12 → Network → Copy as cURL; кавычки `'`, `"`,
            `$'…'` и переносы строки backslash-ом разбираются.

    Returns:
        dict: `{'url', 'headers', 'cookies'}`; заголовки — в нижнем регистре, cookie —
            пары из заголовка `Cookie:` и аргументов `-b`/`--cookie`. jar-файл под `-b`
            не читается — его просто нет в результате.
    """
    tokens = _project_logs_shell_words(curl_text)
    url, headers, cookies = '', {}, {}
    for word, nxt in zip(tokens, tokens[1:] + ['']):
        if word in ('-H', '--header'):
            name, _, value = nxt.partition(':')
            name = name.strip().lower()
            headers[name] = value.strip()
            if name == 'cookie':
                cookies.update(_project_logs_cookie_pairs(value))
        elif word in ('-b', '--cookie') and '=' in nxt:
            cookies.update(_project_logs_cookie_pairs(nxt))
        elif word in ('--url',) and nxt.startswith('http'):
            url = nxt
        elif not url and nxt.startswith('http'):
            url = nxt.strip('\'"')
    return {'url': url, 'headers': headers, 'cookies': cookies}


# ------------------------------------------------------------------- разборы

def _project_logs_pick(sources: list, env: str):
    """Источник среды: первый с совпавшим env; если env не задан — любой без env."""
    for src in sources:
        if src.env == env:
            return src
    for src in sources:
        if not src.env:
            return src
    known = ', '.join(sorted({s.env or 'любая' for s in sources})) or 'пусто'
    raise ValueError(f'источника логов среды {env!r} нет; объявлено: {known} '
                     f'({PROJECT_TOOLS_LOGS_FILE})')


def _project_logs_file_hits(source, env, service, query, since, limit) -> list[dict]:
    """Файл: строки с подстрокой запроса и фильтра сервиса, свежих `since`, хвост limit."""
    path = Path(source.path.format(env=env, name=service)).expanduser()
    if not path.is_file():
        raise ValueError(f'файла логов нет: {path} (источник kind=file среды {env!r})')
    needle = '' if query in PROJECT_LOGS_WILDCARD else query.casefold()
    filter_str = (source.service_filter.format(name=service).casefold()
                  if source.service_filter and service else '')
    window = _project_logs_window(since)
    cutoff = None if window is None else datetime.now() - timedelta(seconds=window)
    hits = []
    for line in path.read_text(errors='replace').splitlines():
        if needle and needle not in line.casefold():
            continue
        if filter_str and filter_str not in line.casefold():
            continue
        ts = _project_logs_line_ts(line)
        if cutoff and ts and ts < cutoff:
            continue
        hits.append({'index': str(path), 'id': '', 'ts': ts.isoformat() if ts else '',
                     '_source': {'line': line}})
    return hits[-limit:] if limit else hits


def _project_logs_os_hits(source, env, service, query, since, limit, env_reg, root) -> list[dict]:
    """OpenSearch: индекс и url из источника, делегат `opensearch_.opensearch_hits`."""
    from opensearch_.opensearch_ import opensearch_hits  # поздно: слой нужен не всем

    env_reg = env_reg if env_reg is not None else project_env_registry(root)
    cookies = {}
    if source.auth_key:
        cookies['security_authentication'] = _project_logs_auth(env_reg, env, source.auth_key, root)
    if source.auth_saml_key:
        cookies['security_authentication_saml1'] = _project_logs_auth(
            env_reg, env, source.auth_saml_key, root)
    if cookies:
        if source.url_template:
            url = source.url_template.format(env=env)
        elif env_reg is not None:
            url = project_env_host(env_reg, env, PROJECT_LOGS_ROLE, scheme=True)
        else:
            raise ValueError(f'url Dashboards негде взять: задай url_template источника '
                             f'или реестр сред с ролью {PROJECT_LOGS_ROLE!r}')
        cfg = {'file': '', 'url': url.rstrip('/'), 'strategy': _project_logs_strategy(),
               'cookies': cookies}
    else:
        cfg = None                                       # конфиг по умолчанию бэкенда
    fragment = (source.service_filter.format(name=service)
                if source.service_filter and service else '')
    if fragment and query not in PROJECT_LOGS_WILDCARD:
        query = f'({query}) AND {fragment}'
    elif fragment:
        query = fragment
    time_from = f'now-{since}' if PROJECT_LOGS_DURATION.match(since) else since
    index = source.index_template.format(env=env, name=service)
    return opensearch_hits(index, query, env=cfg, time_from=time_from or None, size=limit)


def _project_logs_strategy() -> str:
    """Id стратегии поиска — настройка установки, не секрет; берётся из окружения."""
    return os.environ.get('OPENSEARCH_STRATEGY', '')


def _project_logs_auth(env_reg, env: str, field: str, root) -> str:
    """Cookie по конвенции `<PREFIX>_<ENV>_<поле>`; без реестра — поле как полное имя."""
    if env_reg is not None:
        return project_key(env_reg.key_prefix, env, field, root=str(root) if root != '.' else '')
    from project_.project_keys import project_keys
    value = str(project_keys(str(root) if root != '.' else '').get(field.upper(), ''))
    if not value:
        raise ValueError(f'ключа {field.upper()} нет в файлах .env/.env.local')
    return value


def _project_logs_window(since: str):
    """Окно в секундах: `1h`/`now-1h`/ISO-дата; не разобралось — None (не фильтровать)."""
    text = str(since or '').strip()
    if text.startswith('now-'):
        text = text[4:]
    if m := PROJECT_LOGS_DURATION.match(text):
        return int(m.group(1)) * _PROJECT_LOGS_UNIT[m.group(2)]
    try:
        return (datetime.now() - datetime.fromisoformat(text)).total_seconds()
    except ValueError:
        return None


_PROJECT_LOGS_TS = re.compile(r'^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})')


def _project_logs_line_ts(line: str):
    """Метка времени строки лога с начала строки; нет — None (строку не выбрасываем)."""
    if m := _PROJECT_LOGS_TS.match(line):
        try:
            return datetime.fromisoformat(m.group(1).replace(' ', 'T'))
        except ValueError:
            return None
    return None


def _project_logs_cookie_pairs(blob: str) -> dict:
    """`a=1; b=2` → {a: '1', b: '2'}; части без `=` пропускают (jar-путь — не пара)."""
    pairs = {}
    for part in blob.split(';'):
        name, sep, value = part.partition('=')
        if sep and name.strip():
            pairs[name.strip()] = value.strip()
    return pairs


_PROJECT_LOGS_WORD = re.compile(
    r"\$'(?P<dq>(?:[^'\\]|\\.)*)'"
    r"|'(?P<sq>(?:[^'\\]|\\.)*)'"
    r"|\"(?P<dq2>(?:[^\"\\]|\\.)*)\""
    r"|(?P<plain>[^\s'\"$]+)"
    r'|(?P<dollar>\$[^\s]*)'
    r'|(?P<ch>\S)')


def _project_logs_shell_words(text: str) -> list:
    """Токены curl-команды: переносы строк backslash-ом свёрнуты, кавычки сняты."""
    text = re.sub(r'\\+\n\s*', ' ', text)
    words = []
    for m in _PROJECT_LOGS_WORD.finditer(text):
        if m.group('dq') is not None:
            words.append(_project_logs_unescape(m.group('dq')))
        elif m.group('sq') is not None:
            words.append(m.group('sq').replace("'\\''", "'"))
        elif m.group('dq2') is not None:
            words.append(_project_logs_unescape(m.group('dq2')))
        elif m.group('plain') is not None:
            words.append(m.group('plain'))
        elif m.group('dollar') is not None:
            words.append(m.group('dollar'))
        else:
            words.append(m.group('ch'))
    return words


def _project_logs_unescape(text: str) -> str:
    """Экраны `$'…'` и `"…"`: \\n, \\r, \\t, \\', \\", \\\\."""
    return (text.replace('\\n', '\n').replace('\\r', '\r').replace('\\t', '\t')
                .replace("\\'", "'").replace('\\"', '"').replace('\\\\', '\\'))


def _main(argv=None) -> int:
    """CLI: найти запрос в логах среды и напечатать хиты; 0 — нашлось, 1 — пусто, 2 — ошибка."""
    parser = argparse.ArgumentParser(
        prog='project_ai/bin/project_ai project_.project_logs',
        description='поиск логов проекта: источник и среда — из LogSource, бэкенд — opensearch_/файл')
    parser.add_argument('query', nargs='?', default='all', help='подстрока (file) или Lucene (opensearch)')
    parser.add_argument('--env', default='', help='среда из источника логов')
    parser.add_argument('--service', default='', help='сервис из реестра сервисов')
    parser.add_argument('--since', default='1h', help='окно: 1h / 30m / 2d / ISO-дата')
    parser.add_argument('--limit', type=int, default=100, help='максимум записей')
    parser.add_argument('--json', action='store_true', help='хиты целиком, JSON-строками')
    parser.add_argument('--root', default='.', help='корень проекта')
    ns = parser.parse_args(argv)
    try:
        hits = project_logs_search(ns.query, ns.env, service=ns.service, since=ns.since,
                                   limit=ns.limit, root=str(Path(ns.root).resolve()))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    for hit in hits:
        if ns.json:
            print(json.dumps(hit, ensure_ascii=False))
        else:
            line = hit['_source'].get('line') or hit['_source'].get('message', '')
            print(f"{hit['ts']}  {line or hit['_source']}")
    print(f'— {len(hits)} записей', file=sys.stderr)
    return 0 if hits else 1


if __name__ == '__main__':
    sys.exit(_main())
