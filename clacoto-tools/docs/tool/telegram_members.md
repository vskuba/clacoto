# telegram_members — a Telegram account session and channel subscriber numbers

> A channel's subscriber list is not in the Bot API. `telegram_members` signs in through MTProto, lists the account's dialogs and collects the subscribers whose phone number is visible.

Search: telegram channel subscriber phone numbers, sign in telegram via mtproto, telegram account dialogs, telethon session login

## 1. Purpose

`telegram_session_start(phone, api_id, api_hash, session, code, code_file, password)` returns an authorized Telethon client; `telegram_session_me(client)` says which account it is. `telegram_dialogs_list(client, kind)` returns the account's dialogs filtered by kind. `telegram_members_phones(client, channels, limit)` returns subscriber rows with a visible phone number. `telegram_ask_start(client, bot)` and `telegram_ask_send(client, bot, text, …)` run a dialogue with someone else's bot from the account, with a “count from here” mark and `{ok, replies, error}`; silence is `ok: False`, not an exception.

Use it when a subscriber list is needed and the account is already allowed to see it. The CLI has `telegram_session`, `telegram_dialogs`, `telegram_members` and `telegram_ask`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.telegram_.telegram_session \
  --phone +380501234567 --api-id 12345 --api-hash HASH --session /tmp/tg --code 12345
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.telegram_.telegram_dialogs \
  --phone +380501234567 --api-id 12345 --api-hash HASH --session /tmp/tg --kind channel,megagroup
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.telegram_.telegram_members \
  --phone +380501234567 --api-id 12345 --api-hash HASH --session /tmp/tg @channel --limit 200
```

`--session` is the path without `.session`; `--code` is the code from the app, or `--code-file` is a file where it will be written; `--password` is the 2FA password. `telegram_dialogs` takes `--kind`; `telegram_members` takes one or more channels and `--limit` (0 means all).

## 3. How it works

`telegram_session_start` opens a Telethon client with the session path and signs in. If the session is already alive, no code is asked; on the first sign-in it takes `--code`, or waits for `--code-file` up to the configured timeout, and asks for the 2FA password when enabled. `telegram_session_me` returns the account's id, username, name, phone and bot flag.

`telegram_dialogs_list` iterates `get_dialogs()` and filters by kind (`channel`, `megagroup`, `group`, `user`). `telegram_members_phones` calls `iter_participants` on each channel and keeps users whose `phone` is filled; a channel gives at most about the last 10,000 subscribers, the MTProto ceiling. The result is `{rows, failed}`: a channel that tears is listed in `failed`, not a refusal of the whole collection. Each row carries `{phone, first_name, last_name, middle_name, operator_code}`; `middle_name` is always empty because Telegram does not know patronymics. A bot token cannot see a subscriber list at all; only an authorized user account can, and only where the channel or privacy settings allow it.

The confirmation code arrives in the Telegram application of the number. `--code-file` lets a one-off login run without a terminal: the process waits for the file, the owner writes the code into it and the login continues.

## 4. Known problems

- **The Bot API gives no subscriber list.** A bot token is not a substitute for an MTProto account session.
- **A subscriber's phone is visible only if they opened it.** The silent majority is behind Telegram's privacy setting; the privacy setting does not distinguish “hidden” from “no number”, and that is not a tool failure.
- **A channel returns at most about 10,000 subscribers.** That is the MTProto ceiling, not a page limit; a larger channel needs another source.
- **A registry bot can throttle silently.** `ok: False` with a live account is often a rate limit on the bot's side, not the transport; keep a pause between queries and repeat on the next visit, not by reloading.
- **Someone else's channel needs the account to be an admin.** A channel the account merely follows may refuse the participant list.
- **The session file is the account key.** Do not commit it or copy it to a shared machine.
- **A first sign-in needs the code and possibly 2FA.** `--code-file` exists for a code that arrives later; `--code` is for a code already in hand.
- **Telegram can impose a flood wait.** Space the calls and do not retry immediately.
- **Telethon is a heavy dependency.** It is imported lazily; a missing package fails at the call.
- **The account's own number is not the subscribers' data.** `telegram_session_me` describes the collector, not the list.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          377f90e0
telegram_dialogs 04a5d6bd  unverified
telegram_members 80ffd5f5  unverified
telegram_session 304d8ac7  unverified
-->
