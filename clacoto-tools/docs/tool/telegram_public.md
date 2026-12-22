# telegram_public — public Telegram previews without a token

> A public channel serves its feed over plain HTTP at `t.me/s/<channel>`. `telegram_public` reads the header and the posts without a bot token, an account or a trace among the subscribers.

Search: public telegram channel without token, read t.me channel feed, telegram channel creation date, telegram posts and mentions via http

## 1. Purpose

`telegram_public_info(channel, timeout)` returns the channel header: title, description, subscriber count and creation date when the page shows it. `telegram_public_posts(channel, pages, before, timeout)` returns posts with date, text, links and mentions, paging into the past with `before`. The CLI takes a channel and `--pages`.

Use it for reconnaissance of a competitor's or contractor's channel without an account. Private channels give no preview.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.telegram_.telegram_public durov
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.telegram_.telegram_public durov --pages 3
```

`channel` is a name or a `t.me` link; `--pages` walks that many pages of about twenty posts. From Python, `telegram_public_info` and `telegram_public_posts` take the same channel; the posts result carries `next`, the id to pass as `before` for the next page.

## 3. How it works

The module fetches `https://t.me/s/<name>` with a browser user agent and parses the HTML. The header comes from the `og:title`, `og:description` and the counter markup; the creation date comes from the “Channel created” plaque when present. Each post is matched by `data-post`, its `datetime` and the message text div; links are taken from `href` attributes and mentions from `@name` tokens. Dates are UTC, `text` has `<br>` and links parsed. Paging uses `?before=<id>`; pass `feed['next']` as `before` until `posts` empties.

A private channel and a typo look the same by eye: both give a stub without the feed marks, and the module returns `ok=False` with that parsing. About twenty posts come per page; `pages` is not capped and each page is one request with the `timeout` time limit, so for older material keep `pages` small and page with `before` and pauses.

No token or login is used; the page is a public preview. The account is not exposed, so reading does not appear among the subscribers.

## 4. Known problems

- **A private channel gives a stub.** No preview, no posts; a private channel and a typo look the same by eye, and both return `ok=False` with a parsing failure.
- **`pages` is not capped.** Each page is one request that can take up to the `timeout` time limit; for older material keep `pages` small and page with `before` and pauses.
- **The creation plaque is not on every channel.** An empty `created` means the page does not show it, not that the channel is undated; the `ts` of the oldest post that arrived gives an indirect ceiling.
- **About twenty posts per page.** Walk `pages` or use `next` with `before`; a large channel needs several calls.
- **The preview HTML can change.** The parser relies on the page's markup; a redesign breaks it.
- **The preview may lag the live channel.** The public page can be a few posts behind.
- **Be careful with pagination.** Each page is a request to Telegram's server; do not pull a whole channel in a tight loop.
- **The date is UTC.** Compare with other timestamps in the same zone.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6c83e8e5
telegram_public f14dbf26
-->
