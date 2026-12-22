# Public telegram previews: a channel's feed without a token

> A public channel opens with plain HTTP: `t.me/s/<channel>` — the same
> text a logged-in one sees, without an account, a bot, or traces among the subscribers.
> We read the posts' dates, links, mentions, and the channel's creation date.

## How

```python
from telegram_.telegram_public import telegram_public_info, telegram_public_posts

info = telegram_public_info('durov')        # {'title','subscribers','created',…}
feed = telegram_public_posts('durov', pages=3)
for p in feed['posts']:
    p['ts'], p['text'], p['links'], p['mentions']
# feed['next'] — the id to keep paging from on the next visit
```

`pages` — ~20 posts per page; page with `before=feed['next']` until
`posts` empties. Dates are UTC, `text` — with `<br>` and links parsed.

```bash
PYTHONPATH=. python3 -m clacoto_tools.telegram_.telegram_public durov --pages 2
```

## Pitfalls

1. **A private channel is indistinguishable from a typo by eye** — both give a stub without
   `tgme_widget_message`; the module returns `ok=False` with this parsing.
2. **The "Channel created" plate may be absent on the page** — `created=''` does
   not mean the channel has no date; an indirect ceiling is given by the `ts` of the oldest
   post that arrived.
3. **~20 posts per page and no hints about a limit** — `pages>10`
   turn into a polite timeout; for old stuff page with `before` and pauses.
