# insta_ — an Instagram profile as an object of travel

Study a profile → decide "is it interesting" → take the frames. Without a browser and without
login: everything Instagram has been giving to an anonymous crawler since 2024.

## 1. What it gives to an anonymous user (measured live, 2026-09)

* a **profile** page under a crawler-UA — a Polaris dump: the card (`username`,
  `full_name`, `biography`, `follower_count`, `following_count`, `is_private`,
  `pk`) and post media with captions — `web_insta` parses that, the card — `insta_`;
* follower and following lists — **behind a wall**: `friendships/<pk>/…?__a=1`
  answers 401 `require_login` both under Googlebot and under app-UA (verified from clean
  residential IPs through a proxy) → `insta_followers`/`insta_following` return
  only the counter, `users: []` and `wall: True` — this is not a stub, it is the anonymous ceiling;
* tag and post pages for a crawler — a login stub without media: one must travel
  by a list of links to profiles, the link graph is not there for an anonymous user.

## 2. API (all async, `proxy` — an optional socks5/http address from `http_proxy_url`)

| Function | What it does |
|---------|-----------|
| `insta_profile(url, proxy)` | the profile card from the page dump |
| `insta_followers(url)` / `insta_following(url)` | counter + `wall: True` (the lists are a wall) |
| `insta_look(url, proxy, limit)` | a look-over: card + media (`web_insta_posts`) |
| `insta_pull(url, out, proxy, limit)` | whatever was caught — into a directory (`web_insta_download`) |

Media is not re-parsed here: a second parser of the dump would diverge from `web_insta`
at the very first edit — hence the import, not a copy.

## 3. CLI

```
python3 -m clacoto_tools.insta_.insta_ <profile> [--out directory] [--limit N] [--proxy socks5://…]
```

Without `--out` — a look-over (card, counters, first `limit` media), with `--out` —
a download. A proxy is useful when a direct exit hits 429: the channel is taken
as a string by `http_proxy_parse` (the short form `host:port:user:pass` is parsed too).

## 4. Rakes

* a regular UA gets a stub without media — only a crawler-UA gives the dump
  (details and dump parsing: `web_insta`);
* requests to Instagram love frequency: keep pauses between trips, the limiting
  429 differs from the walled 401 (`require_login`) — see §1, confusing them is not allowed:
  the first is cured by a pause or a proxy, the second is not cured anonymously by anything;
* card fields are taken by a window around `follower_count`: outside the window in the same dump
  the same names stand at every post, and a post's `full_name` without the window would
  leave in place of the profile's name.