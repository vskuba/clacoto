"""Sign in to Telegram via MTProto: an authorized account session — without it subscribers are invisible.

Search: sign in to telegram via mtproto, authorized telethon session, telegram login for subscribers
Documentation: telegram_members

The Bot API does not give a channel's subscriber list at all: "who is
subscribed and what their number is" is visible only from MTProto (Telethon),
and even there a number is visible only if the subscriber opened it to others
in their privacy settings. This is the sign-in: a one-time login with a code
from the Telegram app and a session so the next call does not ask for a code.
"""
import argparse
import asyncio
import json
import time
from pathlib import Path

# How many seconds to wait for the owner to put the received code into the
# file. Login is a one-time affair; waiting is an option, not the rule: the
# code can be passed directly in `code`, and then nobody waits for anybody.
TELEGRAM_SESSION_CODE_TIMEOUT = 600

_TELEGRAM_SESSION_CODE_POLL = 2


async def telegram_session_start(phone: str, api_id: int, api_hash: str,
                                session: str, code: str = '',
                                code_file: str = '', password: str = '',
                                code_timeout: float = TELEGRAM_SESSION_CODE_TIMEOUT):
    """Sign in to Telegram under an account and return an already authorized Telethon client.

    Search: sign in to a telegram account, telethon client with code and password, reuse the session if it is alive

    A session exists on disk and is alive — no code is needed at all; login with
    your own session passes silently. A code is needed on the first sign-in:
    `code` — a ready code right now, or `code_file` — path to a file where the
    owner will put the code from the Telegram app (we wait up to `code_timeout`
    seconds).

    Args:
        phone: account number of the +380… form — the code arrives there.
        api_id and api_hash: app keys from my.telegram.org.
        session: path to the session file without extension — `.session` is appended itself.
        code: code from the app; if given, the file is not waited for.
        code_file: path to the file the code will arrive in.
        password: 2FA password, if enabled on the account.
        code_timeout: how many seconds to wait for `code_file`.

    Returns:
        telethon.TelegramClient: authorized client — awaited by
        telegram_members_phones and any other MTProto call.

    ⚠ The session file is a key to the account: it does not go into the
    repository, but leaking the file equals leaking the account — it is read
    the same way it is written.
    """
    from telethon import TelegramClient  # heavy dependency — lazy

    client = TelegramClient(str(Path(session).with_suffix('')), int(api_id), api_hash)
    await client.start(
        phone=phone,
        password=lambda: password,
        code_callback=lambda: _telegram_session_code(code, code_file, code_timeout),
    )
    return client


async def telegram_session_me(client) -> dict:
    """Whom the session belongs to: id, name, username and number of the account itself.

    Search: whom the telegram session belongs to, my id username and phone, which account is logged in

    Returns:
        dict: {id, username, first_name, last_name, phone, bot} — about the
        collecting account itself, not subscribers; fields the account lacks are empty.
    """
    me = await client.get_me()
    return {
        'id': me.id,
        'username': getattr(me, 'username', None) or '',
        'first_name': me.first_name or '',
        'last_name': me.last_name or '',
        'phone': getattr(me, 'phone', None) or '',
        'bot': bool(getattr(me, 'bot', False)),
    }


def _telegram_session_code(code: str, code_file: str, timeout: float) -> str:
    """Code ready — it is the answer; otherwise wait for the file the owner will put it in.

    We wait with a synchronous sleep: the callback is called from inside
    `start()`, when the code request has already been sent and the whole
    process is busy only waiting for this code.
    """
    if code:
        return code
    if not code_file:
        raise RuntimeError('neither code nor code_file: nothing to sign in with')
    path = Path(code_file)
    waited = 0.0
    while waited < timeout:
        if path.is_file():
            text = path.read_text(encoding='utf-8').strip()
            if text:
                return text
        time.sleep(_TELEGRAM_SESSION_CODE_POLL)
        waited += _TELEGRAM_SESSION_CODE_POLL
    raise TimeoutError(f'code never appeared in {path} within {timeout:g} s')


if __name__ == '__main__':
    p = argparse.ArgumentParser(
        description='Sign in to Telegram under an account: session for MTProto and account summary.')
    p.add_argument('--phone', required=True, help='account number the code will arrive to')
    p.add_argument('--api-id', required=True, help='api_id of the app from my.telegram.org')
    p.add_argument('--api-hash', required=True, help='api_hash of the app')
    p.add_argument('--session', required=True, help='path to the session file without .session')
    p.add_argument('--code', default='', help='code from the app right now')
    p.add_argument('--code-file', default='', help='file the code will be put into later')
    p.add_argument('--password', default='', help='2FA password, if enabled')
    ns = p.parse_args()
    cli = asyncio.run(telegram_session_start(
        ns.phone, ns.api_id, ns.api_hash, ns.session,
        code=ns.code, code_file=ns.code_file, password=ns.password))
    print(json.dumps(asyncio.run(telegram_session_me(cli)), ensure_ascii=False, indent=1))
