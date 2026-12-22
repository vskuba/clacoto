# useragent_profiles — browser profiles, not a list of strings

> A site reads the whole set, not the `User-Agent`: a Chrome string with a Linux client hint, an empty language and no `Sec-Fetch-*` headers is more visible than no substitution. `useragent_profiles` hands over a consistent profile, headers included.

Search: consistent browser profile headers, user agent with matching client hints, browser fingerprint generator, profiles by traffic weight

## 1. Purpose

`useragent_profiles` has two layers. The directory: `useragent_list` returns all profiles (copies), `useragent_find(code)` finds one and returns an empty dictionary when absent, `useragent_pick(codes, rand)` chooses by live-traffic weights, and `useragent_headers(profile, referer)` returns the matching request headers. The generator: `useragent_make(family, rand)` builds a fresh consistent set, `useragent_make_headers`, `useragent_make_fingerprint` and `useragent_make_many` make a batch without repeats.

Use the directory for a repeatable guest and the generator when each card needs its own set. A profile is taken whole: string, platform, client hints, language, window, timezone.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.useragent_.useragent_make 5 --seed 42
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.useragent_.useragent_make 3 --family chrome-win --json
```

`count` is how many sets (default 5); `--family` restricts to one family; `--seed` makes the set repeatable; `--json` prints the whole sets. From Python:

```python
from clacoto_tools.useragent_.useragent_ import useragent_pick, useragent_headers
from clacoto_tools.useragent_.useragent_make import useragent_make

profile = useragent_pick(rand=None)
headers = useragent_headers(profile)
fresh = useragent_make(family='chrome-win')
```

## 3. How it works

A directory profile carries its own user agent, platform, client hints and language. `useragent_pick` uses weights, because Chrome on Windows is much more common than Firefox on Linux; equal shares would make every tenth guest a rarity. `useragent_headers` adds client hints only for a profile that has them: Safari and Firefox send none, and attaching them is the giveaway. The version in `Sec-CH-UA` must match the version in the string, because Chrome sends both and a site reconciles them. An empty profile returns empty headers, not a default.

The generator varies only what varies among people: browser major version, OS version, device model, language order and weights, window size, timezone. It never breaks the platform-string-hints link, never gives a non-Chromium browser `Sec-CH-UA`, never pairs a mobile string with a desktop window, and keeps the Chrome version inside `USERAGENT_MAKE_CHROME`, the window around the Chromium that stands in the browser's image. The minor part of Chrome's version is frozen. The fingerprint hashes the user agent, language, timezone and viewport, not the string alone. `useragent_make` with an empty family chooses by traffic shares; `useragent_make_many(count, taken, rand=...)` skips profiles in `taken`, and a shorter list means the combinations ran out.

`Accept-Language` comes from the profile's language order, with `en-US,en;q=0.9` as the fallback when the profile has none. `Accept-Encoding` is not substituted: the client sets it by what it can uncompress, and declaring `br` to a library without brotli delivers a body it cannot unfold. `Accept: text/html,…`, `Sec-Fetch-Dest: document`, `Sec-Fetch-Mode: navigate` and `Upgrade-Insecure-Requests` form the navigation set; the same set must not be hung on a live browser context, because Chromium does not send a subquery with a manually set `Sec-Fetch-*`. The browser pool filters those headers itself in `browser_pool._pool_headers`, which is why a browser session shows a shorter set. To a browser a profile is passed through `browser_pool_session_open(user_agent=…, extra_headers=…)`; headers are set on the context, not on a single query, so navigations and subqueries carry them. `Sec-CH-UA-Platform` is part of the set: a Chrome string with a Linux hint is a contradiction.

## 4. Known problems

- **Versions age.** A profile from two years ago looks like a browser that never updated; the directory is edited with code, and `USERAGENT_UPDATED_AT` shows whether it is due.
- **The generator is not a canvas or WebGL spoof.** It owns headers, not the browser fingerprint.
- **A generated version is tied to the real engine.** Editing the browser image requires editing the version window too.
- **An empty profile is not a default.** `useragent_headers({})` returns `{}`; check before sending a request.
- **A batch can run out.** `useragent_make_many` skips a collision after its tries; fewer rows than asked is expected at large counts.
- **The family must exist.** `useragent_make('unknown')` returns an empty dict.
- **A seed is for reproducibility, not security.** Use a fresh seed for real guests; a fixed seed repeats the same sets.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7e47f5f0
useragent     bf75592c
useragent_make d1d54d7d
-->
