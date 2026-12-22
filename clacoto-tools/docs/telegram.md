# telegram_ — subscribers of channels with an open number

Channel → subscriber list → `{phone, first_name, last_name, middle_name,
operator_code}` rows into the number database. The Bot API does not give a subscriber list at all —
only MTProto (Telethon) under a live account, and the number is visible only to those for whom it is
opened by privacy settings.

## 1. What MTProto gives (verified live)

* a channel's member list is available only to an authorized user
  account: `iter_participants` gives `User` objects whose `phone` is filled
  **only when the subscriber opened the number**; a bot token does not see the list at all;
* a channel gives no more than the last ~10,000 subscribers — the MTProto ceiling;
* `middle_name` does not happen: Telegram does not know patronymics, the field is always empty.

## 2. API (everything async)

| Function | What it does |
|---------|-----------|
| `telegram_session_start(phone, api_id, api_hash, session, code, code_file, password)` | log in under an account, return an authorized client; with a live session no code is needed |
| `telegram_session_me(client)` | whom the session is issued to: the account's id, name, number |
| `telegram_members_phones(client, channels, limit)` | `{rows, failed}`: subscriber rows with a visible number (+380…, the operator separately); a torn channel — into `failed`, not a refusal of the collection |
| `telegram_ask_start(client, bot)` / `telegram_ask_send(client, bot, text, …)` | a dialogue with someone else's bot from under an account: the "count from here" mark and `{ok, replies, error}` — all the bot's new lines in answer to a query; silence — `ok: False`, not an exception |

## 3. CLI

```
python3 -m clacoto_tools.telegram_.telegram_session  --phone … --api-id … --api-hash … --session path [--code …|--code-file …]
python3 -m clacoto_tools.telegram_.telegram_members  @channel… --phone … --api-id … --api-hash … --session path [--limit N]
python3 -m clacoto_tools.telegram_.telegram_ask --bot opendatauabot --query "…" [--file queries.txt] [--out-dir folder]
```

The confirmation code arrives into the Telegram application of this number; `--code-file` —
so that a one-off login does not demand a terminal: the process waits for a file, the owner puts the
code into it, the login continues.

## 4. Pitfalls

1. **The `.session` file is a key to the account**: it does not go into the repository, a leak of the file
   equals a leak of the account.
2. Subscribers "with an open number" are a small share; the absence of a number for the majority is
   not caught in any way: Telegram's privacy does not tell "the number is hidden" from "there is none".
3. Telethon is a heavy dependency, connected lazily inside functions: the module's import
   without an installed `telethon` will pass, but the call will fall.
4. A registry bot throttles silently: `ok: False` with a live account is almost always
   a rate-limit on the bot's side, not the transport; what helps is a `pause` retention between
   queries and a repeat of the same query on the next visit, not a blind reload.
