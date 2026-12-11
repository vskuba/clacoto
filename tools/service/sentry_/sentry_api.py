"""
Sentry HTTP API (v0): регион организации, issues, теги, события — без ручного тыка в эндпоинты.

Модуль родился там, где нужно смотреть поток ошибок чужого проекта извне его:
ловушки API описаны так, что с ходу не найдёшь, а выглядят они как сломанный
эндпоинт. Карта ловушек — в docstring, она и есть половина ценности модуля.

## Карта API (проверено живыми запросами, 2026-12-10)

* **Организация живёт в регионе.** `GET https://sentry.io/api/0/organizations/`
  отдаёт организации с `links.regionUrl` (например `https://us.sentry.io`), и
  все org-scoped вызовы обязаны идти на
  `<regionUrl>/api/0/organizations/<org>/…`. На `de.sentry.io` американская
  организация не нашлась вовсе — список вернулся `[]`, и это выглядит как
  «токен не видит организаций», а это просто чужой регион. Считает и помнит
  регион `sentry_api_region` (кэш на процесс).
* **Авторизация** — заголовок `Authorization: Bearer <token>`.
* **Read-only токен на записи даёт 403** `{"detail":"You do not have permission
  to perform this action."}` — проверено на `PUT /organizations/<org>/issues/<id>/`:
  resolve требует scope `event:write`. `sentry_api_issue_resolve` поднимает
  `SentryForbidden` с объяснением scope, а не голый 403.
* **Issue по короткому id**: `GET /organizations/<org>/issues/?query=<SHORT-ID>
  &shortIdLookup=1&project=-1` — список, берётся первый; пустой — issue нет.
* **Топ issues**: `GET /organizations/<org>/issues/?query=is:unresolved
  &statsPeriod=72h&sort=freq&limit=N&project=<id|-1>`; у items — `id`,
  `shortId`, `title`, `culprit`, `count` (строка!), `userCount`, `firstSeen`,
  `lastSeen`, `level`, `project.slug`.
* **Теги issue**: `GET /organizations/<org>/issues/<id>/tags/?limit=N` → список
  `{key, topValues:[{value,count}]}`.
* **Последнее событие**: `GET /organizations/<org>/issues/<id>/events/latest/` →
  `entries[type=exception].data.values[].{type,value,stacktrace.frames[]
  {filename,lineNo,function}}`; `tags` — список `{key,value}`.
* **Счётчики событий (Discover)**: `GET /organizations/<org>/events/?field=release
  &field=issue&field=count()&query=<q>&project=<id>&start=<ISO>&end=<ISO>` →
  `{"data":[{"release":…, "issue":"SHORT-ID", "issue.id":…, "count()": N}]}`;
  пустое окно → `data: []`. ⚠ считаются только принятые события: rate-limited
  не сохраняются и в счётчик не попадают.
* **Resolve**: `PUT /organizations/<org>/issues/<id>/` телом `{"status":
  "resolved"}` или `{"status":"resolved","statusDetails":{"inRelease":"<release>"}}`.
* **Проекты**: `GET /organizations/<org>/projects/` → `[{slug, id}]`.

## Что здесь есть

* `sentry_api_token` — токен из окружения или `~/.config/sentry_token`.
* `sentry_api_request` — запрос к API; params списком пар ради повтора `field=`.
* `sentry_api_region` — base-адрес региона организации (кэш на процесс).
* `sentry_api_projects` — проекты организации (`slug`, `id`).
* `sentry_api_issue` — карточка issue по короткому id (`<PROJECT>-123`).
* `sentry_api_issues_top` — топ issues по частоте за окно.
* `sentry_api_issue_tags` — теги issue с частыми значениями.
* `sentry_api_issue_latest` — последнее событие: исключение, фреймы, теги.
* `sentry_api_event_counts` — счётчики событий за окно (Discover).
* `sentry_api_issue_resolve` — resolve issue, в т.ч. как fixed in release.
* `sentry_api_format_issues` — топ issues читаемыми строками.

CLI:

    python -m sentry_.sentry_api top --org <org> --project <id|-1> --period 24h --limit 15
    python -m sentry_.sentry_api issue <SHORT-ID> --org <org> [--tags] [--latest]
    python -m sentry_.sentry_api counts --org <org> --project <id> --start <ISO> --end <ISO>
    python -m sentry_.sentry_api resolve <SHORT-ID> --org <org> [--in-release vX]
    python -m sentry_.sentry_api projects --org <org>

⚠ Модуль не знает ни одного проекта: организации, id проектов и имена — только
аргументами; в примерах `<org>`, `<project>` — заглушки, не реальные значения.
"""
import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from tool_.tool_cli import ToolArgumentParser

BASE = 'https://sentry.io/api/0'

# Кэш «org -> base-адрес региона» на процесс: регион у организации не меняется,
# а без кэша каждый org-scoped вызов спрашивал бы /organizations/ заново.
_ORG_REGIONS: dict[str, str] = {}


class SentryError(RuntimeError):
    """HTTP-отказ Sentry: код, адрес и кусок тела — потомок RuntimeError, чтобы
    старые `except RuntimeError` не разъехались, а новые читатели различали коды."""

    def __init__(self, code: int, url: str, body: str = ''):
        super().__init__(f'{code} {url}: {body}')
        self.code = code
        self.url = url
        self.body = body


class SentryForbidden(SentryError):
    """403: токен принят, но прав (scope) на действие нет. У write-вызовов к
    issues (resolve) read-only токен даёт именно это — сообщение объясняет scope,
    иначе 403 читают как «сломанный эндпоинт» и идут править url."""

    def __init__(self, code: int, url: str, body: str = ''):
        super().__init__(code, url, body)
        self.args = (f'{self.args[0]}\n→ прав нет: изменять issues требует scope'
                     ' event:write; перечитай токен в настройках организации',)


class SentryNotFound(SentryError):
    """404: нет такого пути или объекта (org, project, issue) — чаще всего чужой
    регион: на `de.sentry.io` американскую организацию не видно вовсе."""


def sentry_api_token(env_var: str = 'SENTRY_API_TOKEN') -> str:
    """Токен Sentry: из переменной `env_var`, иначе из `~/.config/sentry_token`.

    Raises:
        RuntimeError: токена нет ни там, ни там.
    """
    tok = os.environ.get(env_var, '').strip()
    if tok:
        return tok
    path = os.path.expanduser('~/.config/sentry_token')
    if os.path.exists(path):
        return open(path).read().strip()
    raise RuntimeError(f'токена Sentry нет: задай {env_var} или ~/.config/sentry_token')


def sentry_api_request(method: str, url_or_path: str, params: dict | list | None = None,
                       body: dict | None = None, token: str | None = None,
                       base: str = BASE, timeout: float = 30):
    """Запрос к Sentry API; возвращает разобранный JSON (пустое тело → {}).

    Args:
        method: 'GET', 'PUT', …
        url_or_path: полный адрес либо путь после `base` (`organizations/<org>/issues/`).
        params: query-параметры: dict (пустые значения отбрасываются) или список
            пар — только список передаёт повторяющиеся ключи вроде
            `field=release&field=issue`, dict их не умеет.
        body: JSON-тело (для PUT/POST).
        token: перебивает `sentry_api_token`.
        base: адрес API региона; см. `sentry_api_region`.

    Raises:
        SentryForbidden: 403 — не хватает scope у токена (потомок RuntimeError).
        SentryNotFound: 404.
        SentryError: прочие HTTP-отказы.
    """
    tok = token or sentry_api_token()
    pairs = ([(k, v) for k, v in params.items() if v not in (None, '')]
             if isinstance(params, dict) else (params or []))
    url = (url_or_path if str(url_or_path).startswith('http')
           else f'{base}/{str(url_or_path).lstrip("/")}')
    if pairs:
        url += ('&' if '?' in url else '?') + urllib.parse.urlencode(pairs, doseq=True)
    req = urllib.request.Request(
        url, data=json.dumps(body).encode() if body is not None else None,
        method=method.upper(),
        headers={'Authorization': f'Bearer {tok}', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as err:
        cls = {403: SentryForbidden, 404: SentryNotFound}.get(err.code, SentryError)
        raise cls(err.code, url, err.read().decode(errors='replace')[:300]) from None
    return json.loads(raw) if raw.strip() else {}


def sentry_api_region(org: str, token: str | None = None) -> str:
    """Base-адрес API региона организации, напр. `https://us.sentry.io/api/0`.

    Регион берётся из `links.regionUrl` глобального `GET /organizations/` и
    помнится на процесс: в чужом регионе организация не видна (список `[]`),
    и это выглядит как отказ токена, а не как чужой регион.

    Raises:
        SentryError: HTTP-отказ.
        RuntimeError: организации нет среди видимых токену.
    """
    if org not in _ORG_REGIONS:
        found = [o for o in sentry_api_request('GET', 'organizations/', token=token)
                 if o.get('slug') == org]
        if not found:
            raise RuntimeError(f'организация {org} не видна за этим токеном'
                               ' (список организаций пуст или без неё)')
        host = (found[0].get('links') or {}).get('regionUrl')
        _ORG_REGIONS[org] = f'{host.rstrip("/")}/api/0' if host else BASE
    return _ORG_REGIONS[org]


def sentry_api_projects(org: str, token: str | None = None,
                        base: str | None = None) -> list:
    """Проекты организации: `[{slug, id}, …]`."""
    return sentry_api_request('GET', f'organizations/{org}/projects/', token=token,
                              base=base or sentry_api_region(org, token))


def sentry_api_issue(org: str, short_id: str, token: str | None = None,
                     base: str | None = None) -> dict:
    """Карточка issue по короткому id (`<PROJECT>-123`) — поиск по всей организации.

    Raises:
        RuntimeError: issue с таким коротким id нет.
    """
    found = sentry_api_request('GET', f'organizations/{org}/issues/',
                               {'query': short_id, 'shortIdLookup': 1, 'project': -1},
                               token=token, base=base or sentry_api_region(org, token))
    if not found:
        raise RuntimeError(f'issue {short_id} в организации {org} не найден')
    return found[0]


def sentry_api_issues_top(org: str, project: str | int = -1, period: str = '24h',
                          query: str = 'is:unresolved', limit: int = 15,
                          token: str | None = None, base: str | None = None) -> list:
    """Топ issues по частоте (`sort=freq`) за окно `period` (`24h`, `72h`, `7d`).

    Args:
        project: id проекта или -1 — по всем.
        period: окно статистики, формат Sentry (`24h`, `7d`, `30d`).

    Returns:
        Карточки issues: `id`, `shortId`, `title`, `culprit`, `count` (строка),
        `userCount`, `firstSeen`, `lastSeen`, `level`, `project.slug`;
        построчный вывод — `sentry_api_format_issues`.
    """
    return sentry_api_request('GET', f'organizations/{org}/issues/',
                              {'query': query, 'statsPeriod': period, 'sort': 'freq',
                               'limit': limit, 'project': project},
                              token=token, base=base or sentry_api_region(org, token))


def sentry_api_issue_tags(org: str, issue_id, keys: tuple = (), limit: int = 8,
                          token: str | None = None, base: str | None = None) -> dict:
    """Теги issue с частыми значениями: `{key: [(значение, сколько раз), …]}`.

    Args:
        keys: оставить только эти теги; пусто — все, что вернул API.
    """
    got = sentry_api_request('GET', f'organizations/{org}/issues/{issue_id}/tags/',
                             {'limit': limit}, token=token,
                             base=base or sentry_api_region(org, token))
    return {t['key']: [(v.get('value'), int(v.get('count') or 0))
                       for v in t.get('topValues') or ()]
            for t in got if not keys or t.get('key') in keys}


def sentry_api_issue_latest(org: str, issue_id, token: str | None = None,
                            base: str | None = None) -> dict:
    """Последнее событие issue: `{title, message, exception, tags}`.

    Returns:
        `exception` — список `{'type', 'value', 'frames'}`, `frames` — кортежи
        `(filename, lineNo, function)`, последние 12 (нижняя часть стека);
        `tags` — dict `{key: value}`; `message` — текст message-entry, если он
        есть (для чисто исключительных событий — '').
    """
    ev = sentry_api_request('GET', f'organizations/{org}/issues/{issue_id}/events/latest/',
                            token=token, base=base or sentry_api_region(org, token))
    exceptions, message = [], ''
    for entry in ev.get('entries') or ():
        data = entry.get('data') or {}
        if entry.get('type') == 'exception':
            for val in data.get('values') or ():
                exceptions.append({
                    'type': val.get('type', ''),
                    'value': val.get('value', ''),
                    'frames': [(f.get('filename', ''), f.get('lineNo'), f.get('function', ''))
                               for f in (val.get('stacktrace') or {}).get('frames') or ()][-12:],
                })
        elif entry.get('type') == 'message':
            message = data.get('formatted') or data.get('message') or ''
    return {'title': ev.get('title', ''), 'message': message, 'exception': exceptions,
            'tags': {t.get('key'): t.get('value') for t in ev.get('tags') or ()}}


def sentry_api_event_counts(org: str, project, start: str, end: str, query: str = '',
                            fields: tuple = ('release', 'issue'),
                            token: str | None = None, base: str | None = None) -> list:
    """Счётчики событий за окно (Discover): `[{<поля>, 'count': N}, …]`.

    Args:
        project: id проекта.
        start, end: границы окна в ISO (`2026-12-01T00:00:00`).
        fields: что группировать (`release`, `issue`, …); счётчик добавляется сам.

    ⚠ Считаются только принятые события: rate-limited Sentry не хранит, и в
    счётчик они не попадают — расхождение с «сколько было» объясняется так.
    """
    params = [('field', f) for f in fields] + [('field', 'count()')]
    if query:
        params.append(('query', query))
    params += [('project', project), ('start', start), ('end', end)]
    got = sentry_api_request('GET', f'organizations/{org}/events/', params,
                             token=token, base=base or sentry_api_region(org, token))
    return [{**{f: row.get(f) for f in fields}, 'count': row.get('count()')}
            for row in got.get('data') or ()]


def sentry_api_issue_resolve(org: str, issue_id, in_release: str = '',
                             token: str | None = None, base: str | None = None) -> dict:
    """Resolve issue; с `in_release` — как resolved в релизе.

    Raises:
        SentryForbidden: у токена нет scope `event:write` (read-only токен записи
            не делает) — в сообщении назван требуемый scope.
    """
    body = {'status': 'resolved'}
    if in_release:
        body['statusDetails'] = {'inRelease': in_release}
    return sentry_api_request('PUT', f'organizations/{org}/issues/{issue_id}/',
                              body=body, token=token,
                              base=base or sentry_api_region(org, token))


def sentry_api_format_issues(rows: list) -> str:
    """Топ issues строками: `count users firstSeen lastSeen project shortId | culprit | title`."""
    out = []
    for r in rows:
        proj = r.get('project')
        slug = proj.get('slug', '') if isinstance(proj, dict) else (proj or '')
        out.append(f"{int(r.get('count') or 0):>6} {int(r.get('userCount') or 0):>4}"
                   f" {str(r.get('firstSeen', ''))[:16]} {str(r.get('lastSeen', ''))[:16]}"
                   f" {slug} " + ' | '.join([r.get('shortId') or '',
                                            (r.get('culprit') or '')[:60],
                                            (r.get('title') or '')[:110]]))
    return '\n'.join(out)


def _num(value, default: int = 0) -> int:
    """Число из строки CLI; мусор — `default`."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _cli(argv=None):
    ap = ToolArgumentParser(description=__doc__.split('\n')[1])
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--org', required=True, help='слаг организации; регион найдёт сам')
    common.add_argument('--token-env', default='SENTRY_API_TOKEN',
                        help='переменная с токеном; иначе ~/.config/sentry_token')
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('top', parents=[common], help='топ issues по частоте')
    p.add_argument('--project', default='-1', help='id проекта или -1 (все)')
    p.add_argument('--period', default='24h', help='окно статистики: 24h, 72h, 7d…')
    p.add_argument('--limit', type=int, default=15)
    p.add_argument('--query', default='is:unresolved')

    p = sub.add_parser('issue', parents=[common], help='карточка issue по SHORT-ID')
    p.add_argument('short_id', help='короткий id вида <PROJECT>-123')
    p.add_argument('--tags', action='store_true', help='дополнить тегами с частыми значениями')
    p.add_argument('--latest', action='store_true', help='дополнить исключением и фреймами')

    p = sub.add_parser('counts', parents=[common], help='счётчики событий за окно (Discover)')
    p.add_argument('--project', required=True, help='id проекта')
    p.add_argument('--start', required=True, help='начало окна, ISO')
    p.add_argument('--end', required=True, help='конец окна, ISO')
    p.add_argument('--query', default='')
    p.add_argument('--fields', default='release,issue', help='через запятую')

    p = sub.add_parser('resolve', parents=[common], help='resolve issue по SHORT-ID')
    p.add_argument('short_id', help='короткий id вида <PROJECT>-123')
    p.add_argument('--in-release', default='', help='resolve как fixed in release')

    sub.add_parser('projects', parents=[common], help='проекты организации')

    a = ap.parse_args(argv)
    tok = sentry_api_token(a.token_env)
    base = sentry_api_region(a.org, tok)

    if a.cmd == 'top':
        rows = sentry_api_issues_top(a.org, project=_num(a.project, -1), period=a.period,
                                     query=a.query, limit=a.limit, token=tok, base=base)
        print(sentry_api_format_issues(rows))
    elif a.cmd == 'issue':
        card = sentry_api_issue(a.org, a.short_id, token=tok, base=base)
        print(f"{card.get('id')} {card.get('shortId')} [{card.get('level')}] "
              f"count={card.get('count')} users={card.get('userCount')} "
              f"{str(card.get('title', ''))[:110]}")
        if a.tags:
            for key, values in sentry_api_issue_tags(a.org, card['id'],
                                                     token=tok, base=base).items():
                print(f'  {key}: ' + ', '.join(f'{v} ({n})' for v, n in values))
        if a.latest:
            last = sentry_api_issue_latest(a.org, card['id'], token=tok, base=base)
            for text in ([last['message'] or last['title']]
                         + [f"{e['type']}: {e['value']}" for e in last['exception']]):
                print(f'  {str(text)[:160]}')
            for e in last['exception']:
                for file, line, func in e['frames']:
                    print(f'    {file}:{line} in {func}')
    elif a.cmd == 'counts':
        rows = sentry_api_event_counts(a.org, _num(a.project, -1), a.start, a.end,
                                       query=a.query,
                                       fields=tuple(f for f in a.fields.split(',') if f),
                                       token=tok, base=base)
        for row in rows:
            print(' '.join(f'{k}={row[k]}' for k in row))
    elif a.cmd == 'resolve':
        card = sentry_api_issue(a.org, a.short_id, token=tok, base=base)
        res = sentry_api_issue_resolve(a.org, card['id'], in_release=a.in_release,
                                       token=tok, base=base)
        print(f"{a.short_id} → {res.get('status')}")
    else:
        for pr in sentry_api_projects(a.org, token=tok, base=base):
            print(f"{pr.get('slug')}\t{pr.get('id')}")


if __name__ == '__main__':
    _cli()
