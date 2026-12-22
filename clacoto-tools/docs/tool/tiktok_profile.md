# tiktok_profile — TikTok handles, cards and people search without a login

> TikTok gives an anonymous visitor three things: whether a handle exists, the profile card and a search by name or city. `tiktok_profile` exposes all three without a login and without a captcha for the existence check.

Search: tiktok handle exists check, tiktok profile card without login, tiktok people search by name and city, tiktok oembed lookup

## 1. Purpose

`tiktok_exists(handles)` checks a list of handles through TikTok's oembed endpoint: a 200 with `author_name` means the profile exists; a 200 without `author_name` or a 400 means no such handle; any other status or timeout leaves the handle out of the dict, so “absent” is not the same as “no”. `tiktok_profile(handle)` reads the profile card through the browser container: it goes straight to `/@handle`, and only if that fails does it retry through `search/user?q=<handle>` and then the profile, because search never hands out the slider captcha. `tiktok_search(query)` returns candidate cards from the search page.

Use `tiktok_exists` for a batch of guesses, `tiktok_profile` for one confirmed handle and `tiktok_search` to find a person by name and city. The container session is created per call and dies at the end.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.tiktok.tiktok exists handle_one handle_two
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.tiktok.tiktok search 'name city' --proxy socks5://host:1080
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.tiktok.tiktok profile handle_one --browser http://browser:8000
```

`exists` takes one or more handles; `search` takes a query and optional `--proxy`/`--browser`; `profile` takes a handle and the same options. `--browser` overrides the container address from `.env`.

## 3. How it works

`tiktok_exists` sends one oembed request per handle and returns a dict of results; a 200 with `author_name` is alive, a 400 is absent, other answers are unknown. `tiktok_profile` opens `/@handle` first; if the page never shows `Followers`, it calls `_search_hit`, which opens `search/user?q=<handle>`, waits for the same marker and then opens `/@handle` again, reading a fresh snapshot. A visit that arrived from search survives the captcha that a direct visit can hit. The profile card has `name`, `bio`, `followers`, `following` and `videos`; `following` is often worth more than followers for a person's local graph. `videos` is 0 when the page says “not published”.

`tiktok_search` reads the search page's rendered text, not links: a card is `![Avatar for handle]`, name, handle and counters, and the parser keeps the handle, name, followers and likes. The page gives no href for a card because the click is handled in JavaScript. The profile page writes counters glued together (`148Following`), so its patterns use `\s*`, not `\s+`. Search returns a noisy short list of 6–12 candidates without scrolling; names close in letters can float above an exact match. Numbers with `K`/`M` are expanded (`24.5K` is 24,500). The transport is `browser_http`, the container address comes from `BROWSER_URL` or `--browser`, and the session is closed in `finally`.

## 4. Known problems

- **A search result is a candidate, not a verdict.** Ranking is not exactness; a matching name and city can still be another person. A search for an exact handle may not show it at all, while a direct visit does; a silent `found: False` after oembed said the handle is alive means a captcha, not a dead profile.
- **The profile route can still hit a captcha.** The search detour handles the common case; a flagged exit needs `--proxy`, which more often removes a captcha than repeating the visit from the same address.
- **A missing handle in the existence dict can be unknown, not false.** A 200 without `author_name` and a 400 become `False`; another status or a timeout is omitted from the dict.
- **The search parser depends on the card text.** Cards carry no href links; if TikTok changes the avatar/name/counter layout, the parser returns fewer candidates.
- **The container address must answer.** Without a reachable `--browser` or `BROWSER_URL`, search and profile cannot render.
- **The session is temporary.** A login or an open tab in another browser is not reused.
- **`videos` is not Likes.** A profile without videos writes `0Likes` and “has not published any videos”; a template on `videos` would fire on a tab's heading, so the zero is searched by the publication's text.
- **The oembed check is cheap but public-only.** It answers existence, not private or suspended status.
- **Rate limits apply to a batch.** Space the requests; the existence check is one request per handle.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f8b40b3e
tiktok        bfff988d
-->
