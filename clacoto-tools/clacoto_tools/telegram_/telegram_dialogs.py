"""Account dialogs: where the account belongs and what that makes visible.

Search: where a telegram account belongs, dialogs of the account, what chats and channels is my session in
Documentation: telegram_members

Someone else's channel does not give up subscribers until the account is an
admin there, while your own chat does; collecting numbers from platforms starts
with the question "what do I actually see". Iterating `get_dialogs()` with a
kind filter — every collector wrote these lines by hand again; here they are
written once.
"""
import argparse
import asyncio

from clacoto_tools.json_.json_out import json_out


async def telegram_dialogs_list(client, kind: str = '') -> list:
    """List of dialogs the account belongs to; filter by kind, names intact.

    Search: list of dialogs the account belongs to, channels and chats of the session, account memberships filtered by kind

    Args:
        client: authorized TelegramClient (see `telegram_session_start`).
        kind: comma-separated kinds to keep: 'channel' (broadcast channel),
            'megagroup' (group up to 200,000), 'group' (small chat), 'user'
            (private chat); empty — all.

    Returns:
        [{'name': title or name, 'username': with '@' or '', 'id': id of the
        wrapper, 'kind': one of the kinds above, 'entity': the Telethon object
        itself — usable in `iter_participants`/`get_entity` without name
        resolution}]

    ⚠ Empty with a live account is not a failure: other people's channels stay
    silent until the account is an admin there (`ChatAdminRequiredError` in
    `iter_participants`) — the list is what the account can **see**, not what it
    can read to the end.
    """
    want = {k.strip() for k in kind.split(',') if k.strip()}
    rows = []
    for dialog in await client.get_dialogs():
        entity = dialog.entity
        # kind — by the Telethon class, not by incidental attributes: a User's
        # username and phone are exactly the ones that can be empty
        if type(entity).__name__ == 'User':
            kind_of = 'user'
        elif getattr(entity, 'broadcast', False):
            kind_of = 'channel'
        elif getattr(entity, 'megagroup', False):
            kind_of = 'megagroup'
        else:
            kind_of = 'group'
        if want and kind_of not in want:
            continue
        rows.append({'name': getattr(entity, 'title', '') or getattr(entity, 'first_name', '')
                     or str(entity),
                     'username': getattr(entity, 'username', '') or '',
                     'id': getattr(entity, 'id', None), 'kind': kind_of,
                     'entity': entity})
    return rows


if __name__ == '__main__':
    p = argparse.ArgumentParser(
        description='Account dialogs filtered by kind: what the collector can see.')
    p.add_argument('--kind', default='',
                   help='kinds, comma-separated: channel,megagroup,group,user (empty — all)')
    p.add_argument('--phone', required=True, help='account number (intact session — will not ask)')
    p.add_argument('--api-id', required=True)
    p.add_argument('--api-hash', required=True)
    p.add_argument('--session', required=True, help='path to the session file without .session')
    p.add_argument('--code', default='', help='login code, if the session turned out not intact')
    p.add_argument('--code-file', default='', help='file the code will be placed into')
    ns = p.parse_args()

    async def _run():
        from clacoto_tools.telegram_.telegram_session import telegram_session_start
        client = await telegram_session_start(ns.phone, ns.api_id, ns.api_hash, ns.session,
                                             code=ns.code, code_file=ns.code_file)
        return await telegram_dialogs_list(client, ns.kind)

    rows = asyncio.run(_run())
    # entity is not needed in the printout: it is an object, not a number — it would only be noise
    print(json_out([{k: v for k, v in row.items() if k != 'entity'} for row in rows]))
