"""Channel and chat subscribers with a visible phone number: rows for a phone database.

Search: channel subscribers with visible phone numbers, phone rows from a telegram channel, who subscribes to the channel and shows a number
Documentation: telegram_members

Only collection here: signing in is in `telegram_session`, where to save is up
to the caller, and what a number looks like canonically is in
`phone_.phone_country`. Telegram does not open the subscriber list to everyone
or everywhere: someone else's channel stays silent until the account is an
admin there, while chats the account is enrolled in give up the list on their
own. Even then only a few show a number — those whose privacy settings leave it
open: the silent majority is behind that wall, and this is not a failure but
Telegram.
"""
import argparse
import asyncio
import json

from clacoto_tools.phone_.phone_country import phone_parse


async def telegram_members_phones(client, channels: list, limit: int = 0) -> dict:
    """Read channel subscribers and return rows of those whose phone number is visible.

    Search: read channel members with a phone number, subscribers whose number is visible, phone database from a channel

    Args:
        client: authorized TelegramClient (see `telegram_session_start`).
        channels: what to read — `@name`, `t.me/name` links or entities from
            `client.get_dialogs()` (the account's own chats); can be mixed.
        limit: first N subscribers per channel; 0 — as many as the channel gives.

    Returns:
        dict: {'rows': [{'phone', 'first_name', 'last_name', 'middle_name',
        'operator_code', 'username', 'channel'}], 'failed': [{'channel', 'err'}]} —
        numbers normalized to the +380XXXXXXXXX form; `middle_name` always empty:
        Telegram knows no patronymics; for non-Ukrainian numbers `operator_code`
        is empty; duplicate numbers across channels are not repeated — the first
        occurrence wins; a channel that cannot be resolved or found goes into
        `failed` instead of failing the whole collection; a subscriber without a
        visible number does not enter `rows` at all.

    ⚠ Telegram does not open the subscriber list to everyone or everywhere:
    someone else's channel stays silent until the account is an admin there;
    chats the account is enrolled in give up the list on their own. And still
    the list does not go beyond ~10,000 subscribers — the MTProto ceiling:
    "all subscribers" of a large channel are unreachable.
    """
    rows, failed, seen = [], [], set()
    for channel in channels:
        # a string is edited by hand (a typo there — not a traceback), an entity
        # arrives from get_dialogs ready-made: the chat name is taken from it
        if isinstance(channel, str):
            name = channel.strip().rstrip('/').split('/')[-1].removeprefix('@')
        else:
            name = getattr(channel, 'title', '') or str(channel)
        try:
            entity = await client.get_entity(channel)
            async for user in client.iter_participants(entity, limit or None):
                if getattr(user, 'self', False) or not getattr(user, 'phone', None):
                    continue
                parsed = phone_parse(user.phone)
                if not parsed['phone'] or parsed['phone'] in seen:
                    continue
                seen.add(parsed['phone'])
                rows.append({
                    'phone': parsed['phone'],
                    'first_name': user.first_name or '',
                    'last_name': user.last_name or '',
                    'middle_name': '',
                    'operator_code': parsed['operator_code'],
                    'username': getattr(user, 'username', None) or '',
                    'channel': name,
                })
        except Exception as exc:
            # a failed channel must not bury the rest: channel names are edited
            # by hand, and one typo is a row in the report, not a traceback
            failed.append({'channel': name, 'err': f'{type(exc).__name__}: {exc}'})
    return {'rows': rows, 'failed': failed}


if __name__ == '__main__':
    p = argparse.ArgumentParser(
        description='Channel subscribers with a visible number: rows for a phone database.')
    p.add_argument('channel', nargs='+', help='channels: @name or t.me/name links')
    p.add_argument('--phone', required=True, help='account number (session already intact — will not ask)')
    p.add_argument('--api-id', required=True)
    p.add_argument('--api-hash', required=True)
    p.add_argument('--session', required=True, help='path to the session file without .session')
    p.add_argument('--code', default='', help='login code, if the session turned out not intact')
    p.add_argument('--code-file', default='', help='file the code will be placed into')
    p.add_argument('--limit', type=int, default=0, help='first N subscribers per channel (0 — all)')
    ns = p.parse_args()

    async def _run():
        from clacoto_tools.telegram_.telegram_session import telegram_session_start
        client = await telegram_session_start(ns.phone, ns.api_id, ns.api_hash, ns.session,
                                             code=ns.code, code_file=ns.code_file)
        return await telegram_members_phones(client, ns.channel, ns.limit)

    print(json.dumps(asyncio.run(_run()), ensure_ascii=False, indent=1))
