# insta_profile — an Instagram profile as a travel subject

> Study a profile first, download only what is interesting. `insta_profile` reads the anonymous Polaris card and counters; the media parser lives in `web_insta`.

Search: study an instagram profile without login, instagram profile card and counters, instagram profile biography and media, instagram follower count anonymous

## 1. Purpose

`insta_profile(url)` returns the profile card: `username`, `full_name`, `biography`, `follower_count`, `following_count`, `is_private` and `pk`. `insta_followers` and `insta_following` return `{'username', 'count', 'users': [], 'wall': True}` — the counter, not names. `insta_look(url, proxy='', limit=0)` returns `{'profile', 'media_total', 'media'}` with the card and the first media rows; `insta_pull(url, out, proxy='', limit=0)` downloads the media into a directory through `web_insta_download`. The page dump and media parser are `web_insta` (`web_insta.md`); this module adds the card and the look-then-pull order. The URL may be a link or an `@name`.

Use it to decide whether a profile is worth downloading. Follower and following lists are not available to an anonymous crawler.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.insta_.insta_ https://www.instagram.com/example/ --what look
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.insta_.insta_ https://www.instagram.com/example/ --what followers
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.insta_.insta_ https://www.instagram.com/example/ --out /tmp/insta --limit 20
```

`--what` selects `look` (card and media, default), `profile` (card only), `followers` or `following`; `--out` downloads the media; `--limit` caps the media (0 means all); `--proxy` sets the exit as an httpx proxy URL (for example `http://user:pass@host:port` or `socks5://host:1080`); the short form `host:port:user:pass` is not accepted by httpx. From Python, `insta_profile`, `insta_followers`, `insta_following`, `insta_look` and `insta_pull` are async.

## 3. How it works

The fetch uses `WEB_INSTA_UA`, a search-engine user agent, because a normal browser agent receives a login stub; the client has a 30-second timeout, follows redirects and passes the proxy. The profile page contains a Polaris dump with the card and post media. The card parser searches 3000 characters on each side of `"follower_count"`, so the `full_name` of the first post in the same dump is not taken for the profile's name. The media candidates are read by `web_insta` from the profile page dump (a second fetch); the same proxy is passed to that fetch and to the media download, because the signed URLs stay bound to the exit. A follower or following call returns the counter; a list request to `friendships/<pk>/…?__a=1` is a 401 `require_login` for an anonymous crawler under Googlebot and an app user agent alike (measured from clean residential exits through a proxy), so the module does not try to page through names. `insta_look` always fetches media; `--what profile` is the one-request card. `insta_pull` downloads the signed media URLs promptly, since they expire and are bound to the request.

## 4. Known problems

- **Follower and following names are behind a login wall.** The counters are available; the lists are not.
- **Tag and post pages for a crawler are a login stub.** Travel by a list of profile links, not by a link graph.
- **The dump is served only to a crawler user agent.** A plain request sees the wall; use the module's request.
- **A private profile gives no media.** The card may still show the counters and the private flag.
- **Signed media URLs expire.** Download immediately; reusing a URL later gives a 403.
- **The route may hit a rate limit.** Use `--proxy` for another exit and do not pound a profile. A 429 is cured by a pause or a proxy; the 401 `require_login` wall is not cured anonymously by anything, and confusing the two wastes the proxy rotation.
- **The card is a snapshot, not an audit.** Counters move; record the time with the row.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b2157f0f
insta         33de5686
-->
