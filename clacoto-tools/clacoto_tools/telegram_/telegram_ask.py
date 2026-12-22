"""Exchange messages with a bot from a live account: ask, then wait for the reply.

Search: talk to a bot from a live account, send a message to a bot and wait for the reply, telegram bot api cannot answer so ask as a user
Documentation: telegram_ask

You cannot register a Bot API client for someone else's bot, and many bots
(registries, search, service support) live only in a regular chat and answer
text with text. This uses the same authorized Telethon client as
`telegram_session`, but with a different role: not collecting subscribers but
holding a dialogue — send a line and collect everything the bot replied with
(usually several messages: a card, text buttons, links).

Call order: `telegram_ask_start` (the "count from here" mark), then
`telegram_ask_send` (send and wait). The bot's reply does not arrive as a single
message or instantly — we wait up to `wait` seconds, but once `idle` seconds
pass after the first reply with nothing new arriving, the chat is considered
silent: registry bots finish thinking via long-poll rather than holding the
connection.

⚠ One client for many requests: the account has a single session, and requests
to a bot cost more than ordinary reading — keep a `pause` between them,
otherwise the account catches a flood-wait and replies stop arriving entirely.
"""

import argparse
import asyncio
import json
from pathlib import Path

from clacoto_tools.config_.config_ import config_get

# How long to wait for a reply overall and how much silence counts as the end of
# the reply. A registry bot on the free tier answers within seconds, but a card
# of several messages arrives in bursts; 4 seconds of silence after the first
# message already means the reply is complete.
TELEGRAM_ASK_WAIT = 40.0
TELEGRAM_ASK_IDLE = 4.0
TELEGRAM_ASK_PAUSE = 3.0


async def telegram_ask_start(client, bot: str) -> int:
    """Return the "count from here" mark: id of the last message in the chat with the bot.

    Search: mark where the chat with the bot ends now, last message id in the bot chat, count replies from here
    """
    return await _telegram_ask_last_id(client, bot)


async def telegram_ask_send(client, bot: str, text: str, wait: float = TELEGRAM_ASK_WAIT,
                            idle: float = TELEGRAM_ASK_IDLE, mark: int = 0,
                            cap: int = 40) -> dict:
    """Send `text` to the bot and collect its reply; returns `{ok, replies, error}`.

    Search: send text to a bot and collect its replies, ask a telegram bot from the account, wait for the bot answer with idle cap

    `replies` — [{date, text}] strictly new ones (after `mark`; `mark` = 0 — count
    from the moment of the call). Silence of `idle` after the first new message =
    the reply has settled; nothing arrived within `wait` —
    `{ok: False, error: 'no reply'}`: this is not a transport failure, the bot may
    have hit a rate limit — the decision belongs to the reader.

    Args:
        client: authorized client from `telegram_session_start`.
        bot: bot username without @.
        text: query line.
        wait: total seconds to wait for the reply.
        idle: seconds of silence after the first message that count as a finished reply.
        mark: id to count new messages from (see `telegram_ask_start`).
        cap: maximum messages to collect in one exchange.
    """
    chat = await client.get_entity(bot)
    sent = await client.send_message(chat, text)
    since = max(mark, sent.id)
    replies: list[dict] = []
    last_hit = asyncio.get_running_loop().time()
    deadline = last_hit + wait
    while asyncio.get_running_loop().time() < deadline:
        room = cap - len(replies)
        if room <= 0:
            break
        await asyncio.sleep(2)
        ids = [m.id async for m in client.iter_messages(chat, limit=room, min_id=since)]
        if ids:
            new = []
            async for m in client.iter_messages(chat, ids=sorted(ids)):
                new.append({'id': m.id, 'date': str(m.date), 'text': m.text or ''})
            fresh = [r for r in new if not any(r['id'] == s['id'] for s in replies)]
            if fresh:
                replies.extend(fresh[:room])
                last_hit = asyncio.get_running_loop().time()
                if len(replies) >= cap:
                    break
        if replies and asyncio.get_running_loop().time() - last_hit >= idle:
            break
    replies.sort(key=lambda r: r['id'])
    return {'ok': bool(replies), 'replies': replies,
            'error': '' if replies else 'no reply'}


async def _telegram_ask_last_id(client, bot: str) -> int:
    chat = await client.get_entity(bot)
    async for m in client.iter_messages(chat, limit=1):
        return m.id
    return 0


async def _run(bot: str, queries: list[str], out_dir: str,
               pause: float = TELEGRAM_ASK_PAUSE) -> dict:
    from clacoto_tools.telegram_.telegram_session import telegram_session_start

    client = await telegram_session_start(
        config_get('TELEGRAM_PHONE'), int(config_get('TELEGRAM_API_ID')),
        config_get('TELEGRAM_API_HASH'), config_get('TELEGRAM_SESSION'))
    done = []
    try:
        for query in queries:
            replies = await telegram_ask_send(client, bot, query)
            if out_dir:
                name = ''.join(c if c.isalnum() else '_' for c in query)[:60]
                Path(out_dir).mkdir(parents=True, exist_ok=True)
                Path(out_dir, f'{name}.json').write_text(
                    json.dumps({'query': query, **replies}, ensure_ascii=False, indent=1),
                    encoding='utf-8')
            print(f"{'ok ' if replies['ok'] else '!! '} {query!r}: "
                  f"{len(replies['replies'])} replies", flush=True)
            done.append({'query': query, 'ok': replies['ok'], 'replies': replies['replies']})
            await asyncio.sleep(pause)
    finally:
        await client.disconnect()
    return {'asked': len(done), 'silent': sum(1 for d in done if not d['ok'])}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='exchange queries with a bot from an account')
    parser.add_argument('--bot', default='opendatauabot', help='bot username without @')
    parser.add_argument('--query', action='append', default=[], help='query line, repeat for several')
    parser.add_argument('--file', default='', help='file with queries, one per line')
    parser.add_argument('--out-dir', default='', help='folder for replies (one json per query)')
    parser.add_argument('--pause', type=float, default=TELEGRAM_ASK_PAUSE)
    args = parser.parse_args()
    qs = args.query + (Path(args.file).read_text(encoding='utf-8').splitlines()
                       if args.file else [])
    summary = asyncio.run(_run(args.bot, [q for q in qs if q.strip()], args.out_dir, args.pause))
    print(f"queries {summary['asked']}, no reply {summary['silent']}")
