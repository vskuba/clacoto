"""
Сводка алертов Slack-канала: какой алерт, по чему, когда впервые и сколько раз повторился.

Родилась на разборе DLQ (2026-11): время, когда сообщение легло в DLQ,
нашлось только по первому `FIRING` в истории канала, а всё, что после, —
суточные повторы Alertmanager того же самого состояния. Читать это глазами в
канале нельзя: один пост `[FIRING:2]` несёт два разных алерта (две очереди), у
elastalert текст лежит не в `text`, а в `attachments[].text`.

## Что здесь

* `slack_alerts_bot_token` — bot-токен из env-файла; протух — освежает по
  refresh-токену (`oauth.v2.access`) и пишет обе новые половины обратно в файл.
  ⚠ refresh-токен одноразовый: ответ всегда несёт новый, и он сохраняется
  раньше, чем используется access-токен.
* `slack_alerts_history` — `conversations.history` канала постранично (`next_cursor`).
* `slack_alerts_events` — посты → события: `[FIRING:N] Имя` разбирается на N
  алертов по блокам `*Alert:*`, предмет — очередь (`Queue: \\`x\\``) либо значения
  в обратных кавычках первой строки блока. У прочих ботов (elastalert) имя —
  заголовок вложения, предмет — `\\`…\\``-значения первой строки текста. Каждое
  событие несёт ещё `sender` (username либо bot_profile.name, может быть '') и
  `text` — до трёх строк тела алерта со ссылками, свёрнутыми в подписи.
* `slack_alerts_summary` — группировка по (имя, предмет): первый и последний
  FIRING, число повторов, RESOLVED.
* `slack_alerts_event_lines` — события → строки ленты: строка события и, если не
  `brief`, до трёх отступленных строк с отправителем и телом алерта.

Все времена в выводе — UTC; строки сводки и ленты печатаются под шапкой
`время UTC` (`SLACK_ALERTS_UTC_HEADER`), сами значения времени не смещаются.

⚠ PII: в алертах elastalert бывают письма клиентов и PAN в `data:` запросов.
Сводка берёт только заголовки и значения в обратных кавычках первой строки;
лента событий добавляет до трёх строк тела, каждая режется до ~160 символов —
полные тела сообщений наружу не попадают.

## Env-файл

    SLACK_BOT_TOKEN=xoxe.xoxb-…            # живёт ~12 ч (token rotation)
    SLACK_BOT_TOKEN_EXPIRES_AT=1794950000  # epoch конца жизни
    SLACK_REFRESH_TOKEN=xoxe-1-…           # одноразовый
    SLACK_CLIENT_ID=… / SLACK_CLIENT_SECRET=…
    SLACK_CHANNEL_ALERTS_CRITICAL=C0123456789

CLI:

    python -m slack_.slack_alerts --env-file /var/www/<проект>/.env.local \\
        --channel-var SLACK_CHANNEL_ALERTS_CRITICAL --days 14
    python -m slack_.slack_alerts --env-file … --channel C0123456789 --events   # лента событий
    python -m slack_.slack_alerts --env-file … --events --brief                 # лента без тел алертов
"""
import argparse
import datetime
import pathlib
import re
import time

from slack_.slack_ import slack_api_call

SLACK_ALERTS_API_BASE = 'https://slack.com/api'  # bot-токен: slack.com/api, не api.slack.com
SLACK_ALERTS_PAGE = 200
SLACK_ALERTS_REFRESH_MARGIN = 300  # освежать за 5 минут до конца жизни
SLACK_ALERTS_TITLE_RE = re.compile(r'^\[(FIRING|RESOLVED)(?::\d+)?\]\s*(\S+)')
SLACK_ALERTS_BLOCK_RE = re.compile(r'\*Alert:\*')
SLACK_ALERTS_QUEUE_RE = re.compile(r'Queue:\s*`([^`]+)`')
SLACK_ALERTS_TICK_RE = re.compile(r'`([^`]+)`')
SLACK_ALERTS_LINK_RE = re.compile(r'<[^>|]*\|([^>]*)>|<([^>]*)>')
SLACK_ALERTS_SUBJECT_MAX = 80
SLACK_ALERTS_BODY_LINES = 3    # строк тела алерта в ленте событий максимум
SLACK_ALERTS_BODY_MAX = 160    # символов на строку тела (длиннее — «…»)
SLACK_ALERTS_UTC_HEADER = 'время UTC'  # шапка вывода: времена не смещены, это UTC


def slack_alerts_bot_token(env_file: str, now: float | None = None) -> str:
    """Живой bot-токен из env-файла; протух — refresh и запись обратно в файл.

    Args:
        env_file: путь к env-файлу с ключами SLACK_* (см. докстринг модуля).
        now: текущее epoch-время (для тестов); None — time.time().

    Returns:
        access-токен.
    """
    env = _env_read(env_file)
    now = time.time() if now is None else now
    expires = int(env.get('SLACK_BOT_TOKEN_EXPIRES_AT') or 0)
    if env.get('SLACK_BOT_TOKEN') and now < expires - SLACK_ALERTS_REFRESH_MARGIN:
        return env['SLACK_BOT_TOKEN']
    got, err = slack_api_call('oauth.v2.access', params={
        'client_id': env.get('SLACK_CLIENT_ID', ''),
        'client_secret': env.get('SLACK_CLIENT_SECRET', ''),
        'grant_type': 'refresh_token',
        'refresh_token': env.get('SLACK_REFRESH_TOKEN', ''),
    }, base=SLACK_ALERTS_API_BASE)
    if err or not isinstance(got, dict) or not got.get('ok'):
        raise RuntimeError(f"refresh bot-токена не удался: {err or (got or {}).get('error')}")
    _env_write(env_file, {
        'SLACK_BOT_TOKEN': got['access_token'],
        'SLACK_REFRESH_TOKEN': got['refresh_token'],
        'SLACK_BOT_TOKEN_EXPIRES_AT': str(int(now + int(got.get('expires_in') or 0))),
    })
    return got['access_token']


def slack_alerts_history(token: str, channel: str, oldest: float = 0, limit: int = 1000) -> list:
    """Сообщения канала (свежие сверху) постранично до `limit` штук.

    Args:
        token: bot-токен.
        channel: id канала (`C0123456789`).
        oldest: epoch-граница снизу; 0 — без границы.
        limit: максимум сообщений всего.
    """
    messages, cursor = [], ''
    while len(messages) < limit:
        params = {'channel': channel, 'limit': str(min(SLACK_ALERTS_PAGE, limit - len(messages)))}
        if oldest:
            params['oldest'] = f'{oldest:.6f}'
        if cursor:
            params['cursor'] = cursor
        got, err = slack_api_call('conversations.history', token, params, base=SLACK_ALERTS_API_BASE)
        if err or not isinstance(got, dict) or not got.get('ok'):
            raise RuntimeError(f"conversations.history: {err or (got or {}).get('error')}")
        messages.extend(got.get('messages') or [])
        cursor = (got.get('response_metadata') or {}).get('next_cursor') or ''
        if not cursor:
            break
    return messages


def slack_alerts_events(messages: list) -> list:
    """Посты канала → события [{'ts','state','name','subject','text','sender'}] по времени вверх.

    `[FIRING:2] Имя` с двумя блоками `*Alert:*` даёт два события; state —
    FIRING/RESOLVED или '' (не Alertmanager). Берутся только посты ботов:
    реплики людей и служебные `channel_join` — не алерты, и их текст наружу не идёт.
    Каждое событие несёт `sender` — имя отправителя (username либо bot_profile.name,
    может быть '') — и `text`: до трёх строк тела алерта (описание, Queue,
    Num messages), ссылки свёрнуты в подписи, строки обрезаны до ~160 символов.
    """
    events = []
    for msg in messages:
        if not (msg.get('bot_id') or msg.get('subtype') == 'bot_message'):
            continue
        ts = float(msg.get('ts') or 0)
        sender = _slack_alerts_sender(msg)
        for att in _slack_alerts_attachments(msg):
            events.extend(_events_of(ts, att.get('title') or att.get('fallback') or '',
                                     att.get('text') or '', sender, att.get('fields') or []))
    return sorted(events, key=lambda e: e['ts'])


def slack_alerts_summary(events: list) -> list:
    """События → [{'name','subject','first','last','fired','resolved','state'}], свежие сверху."""
    groups: dict = {}
    for ev in events:
        row = groups.setdefault((ev['name'], ev['subject']), {
            'name': ev['name'], 'subject': ev['subject'], 'first': ev['ts'], 'last': ev['ts'],
            'fired': 0, 'resolved': 0, 'state': ''})
        row['first'], row['last'] = min(row['first'], ev['ts']), max(row['last'], ev['ts'])
        if ev['state'] == 'RESOLVED':
            row['resolved'] += 1
        else:
            row['fired'] += 1
        row['state'] = ev['state']
    return sorted(groups.values(), key=lambda r: r['last'], reverse=True)


def slack_alerts_format_ts(ts: float) -> str:
    """epoch → 'MM-DD HH:MM' UTC."""
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime('%m-%d %H:%M')


def slack_alerts_event_lines(events: list, brief: bool = False) -> list:
    """События → строки ленты: на событие строка «время состояние имя предмет»,
    а при `brief=False` ещё до трёх отступленных строк с отправителем и телом алерта.

    Args:
        events: события из slack_alerts_events (по времени вверх).
        brief: True — старая однострочная форма без тела алерта.
    """
    lines = []
    for ev in events:
        lines.append(f"{slack_alerts_format_ts(ev['ts'])}  {ev['state'] or '-':<8} "
                     f"{ev['name']:<50} {ev['subject']}")
        if brief:
            continue
        head = f"{ev['sender']}: " if ev.get('sender') else ''
        for text in (ev.get('text') or [])[:SLACK_ALERTS_BODY_LINES]:
            lines.append(f'    {head}{text}')
    return lines


def _events_of(ts: float, title: str, text: str, sender: str = '', fields: list | None = None) -> list:
    """Одно вложение → события: блоки `*Alert:*` у Alertmanager, иначе одно.

    У каждого события — `sender` и до трёх строк тела `text` (поля вложения и
    строки текста, ссылки свёрнуты в подписи). Состояние ищется и в заголовке
    вложения, и в первой строке текста (посты без вложений, только blocks).
    """
    title = _plain(title).strip()
    head = SLACK_ALERTS_TITLE_RE.match(title)
    if not head and not title:
        first = _plain(text).strip().splitlines()
        head = SLACK_ALERTS_TITLE_RE.match(first[0]) if first else None
    if head:
        state, name = head.group(1), head.group(2)
        blocks = SLACK_ALERTS_BLOCK_RE.split(text)[1:] or [text]
        return [{'ts': ts, 'state': state, 'name': name, 'subject': _subject(b),
                 'text': _slack_alerts_body(b, fields), 'sender': sender} for b in blocks]
    first = _plain(text).strip().splitlines()[:1]
    name = title or (first[0][:SLACK_ALERTS_SUBJECT_MAX] if first else '?')
    return [{'ts': ts, 'state': '', 'name': name, 'subject': _subject(text if title else ''),
             'text': _slack_alerts_body(text, fields), 'sender': sender}]


def _slack_alerts_attachments(msg: dict) -> list:
    """Вложения сообщения; без них тело — секции blocks либо голый text."""
    if msg.get('attachments'):
        return msg['attachments']
    blocks = _slack_alerts_blocks(msg.get('blocks'))
    if blocks:
        return blocks
    return [{'title': '', 'text': msg.get('text') or ''}]


def _slack_alerts_blocks(blocks: list) -> list:
    """blocks → псевдовложение: header-блок заголовок, остальные секции — через строку."""
    title, texts = '', []
    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        text = ((block.get('text') or {}).get('text') or '').strip()
        if not text:
            continue
        if block.get('type') == 'header' and not title:
            title = text
        else:
            texts.append(text)
    return [{'title': title, 'text': '\n'.join(texts)}] if title or texts else []


def _slack_alerts_sender(msg: dict) -> str:
    """Имя отправителя поста: username (Alertmanager, elastalert) либо bot_profile.name."""
    if msg.get('username'):
        return str(msg['username'])
    profile = msg.get('bot_profile') if isinstance(msg.get('bot_profile'), dict) else {}
    return str(profile.get('name') or '')


def _slack_alerts_body(text: str, fields: list) -> list:
    """Тело алерта → до трёх строк: поля вложения как «Заголовок: значение» и строки
    текста; ссылки свёрнуты в подписи, повторы убраны, строка режется до ~160 символов."""
    lines = []
    for field in fields or []:
        if isinstance(field, dict) and (field.get('title') or field.get('value')):
            lines.append(f"{field.get('title') or ''}: {field.get('value') or ''}".strip(': '))
    lines.extend(line for line in _plain(text).splitlines() if line.strip())
    out, seen = [], set()
    for line in lines:
        line = ' '.join(line.split())
        if len(line) > SLACK_ALERTS_BODY_MAX:
            line = line[:SLACK_ALERTS_BODY_MAX - 1] + '…'
        if line and line not in seen:
            seen.add(line)
            out.append(line)
        if len(out) >= SLACK_ALERTS_BODY_LINES:
            break
    return out


def _subject(block: str) -> str:
    """Предмет алерта: очередь, иначе `…`-значения первой непустой строки."""
    queue = SLACK_ALERTS_QUEUE_RE.search(block)
    if queue:
        return queue.group(1)
    lines = [line for line in _plain(block).splitlines() if line.strip()]
    ticks = SLACK_ALERTS_TICK_RE.findall(lines[0]) if lines else []
    return ' '.join(ticks)[:SLACK_ALERTS_SUBJECT_MAX]


def _plain(text: str) -> str:
    """Slack-разметку ссылок `<url|текст>` → текст, `<url>` → url."""
    return SLACK_ALERTS_LINK_RE.sub(lambda m: m.group(1) or m.group(2) or '', text or '')


def _env_read(env_file: str) -> dict:
    """KEY=VALUE env-файла в dict (комментарии и пустые строки пропускаются)."""
    out = {}
    for line in pathlib.Path(env_file).read_text().splitlines():
        m = re.match(r'^([A-Z_][A-Z0-9_]*)=(.*)$', line.strip())
        if m:
            out[m.group(1)] = m.group(2)
    return out


def _env_write(env_file: str, values: dict) -> None:
    """Заменить значения ключей в env-файле на месте; отсутствующие дописать в конец."""
    path = pathlib.Path(env_file)
    text = path.read_text()
    for key, value in values.items():
        text, n = re.subn(rf'^{key}=.*$', lambda _m: f'{key}={value}', text, count=1, flags=re.M)
        if not n:
            text = text.rstrip('\n') + f'\n{key}={value}\n'
    path.write_text(text)


def _main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('--env-file', required=True)
    ap.add_argument('--channel', default='', help='id канала')
    ap.add_argument('--channel-var', default='SLACK_CHANNEL_ALERTS_CRITICAL',
                    help='ключ env-файла с id канала (если --channel пуст)')
    ap.add_argument('--days', type=float, default=14)
    ap.add_argument('--limit', type=int, default=1000)
    ap.add_argument('--events', action='store_true', help='ленту событий вместо сводки')
    ap.add_argument('--brief', action='store_true', help='лента одной строкой, без тела алерта')
    args = ap.parse_args()
    channel = args.channel or _env_read(args.env_file).get(args.channel_var, '')
    if not channel:
        raise SystemExit(f'нет id канала: --channel или {args.channel_var} в {args.env_file}')
    try:
        token = slack_alerts_bot_token(args.env_file)
        messages = slack_alerts_history(token, channel, time.time() - args.days * 86400, args.limit)
    except RuntimeError as exc:
        raise SystemExit(f'ошибка: {exc}')
    events = slack_alerts_events(messages)
    if not events:  # пустота неотличима от поломки — тишину называем словами
        print(f'алертов за {args.days:g} дн. нет (канал {channel})')
        return
    print(SLACK_ALERTS_UTC_HEADER)  # времена ниже — UTC, без смещения на локальную зону
    if args.events:
        for line in slack_alerts_event_lines(events, brief=args.brief):
            print(line)
        return
    for row in slack_alerts_summary(events):
        print(f"{slack_alerts_format_ts(row['first'])} .. {slack_alerts_format_ts(row['last'])}  "
              f"fired={row['fired']:<3} resolved={row['resolved']:<3} {row['state'] or '-':<8} "
              f"{row['name']:<50} {row['subject']}")


if __name__ == '__main__':
    _main()
