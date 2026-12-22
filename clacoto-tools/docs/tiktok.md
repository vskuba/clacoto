# tiktok_ — TikTok without a login

Three things TikTok gives to an anonymous one, and nothing more: whether a handle is alive,
what is in the profile card, whom the search by name/city finds.

## 1. Channels (measured live, 2026-10)

* **oembed** (`/oembed?url=…/@handle`) — works from the host without a browser: a `200`
  with an `author_name` — the profile is alive, a `400` — there is no such handle; a batch of hypotheses is checked
  in seconds, this is `tiktok_exists`;
* **the profile page** — only through a browser container; from addresses TikTok
  knows, a direct `/@handle` catches a slider captcha — it survives only for
  one who came from `search/user?q=`, which is why `tiktok_profile`, on an empty
  direct visit, repeats it through the search (`_search_hit`);
* **the user search** (`/search/user?q=`) is drawn in before your eyes,
  you must wait by a sign (`Followers`), not by a pause; the cards give links
  **without href** (the click is hung on a handler) — they read the page's text, where
  a candidate's line looks like `![Avatar for handle]`, the name, the handle, a counter.

The page writes counters glued (`148Following`) — the templates are `\s*`, not `\s+`.
The search's output is noisy and short (6–12 candidates, without scrolling): names
close in letters float above an exact match — this is a candidate
list, not a verdict.

## 2. API (the transport is `browser_http`, the container's address from `BROWSER_URL`)

| Function | What it does |
|---------|-----------|
| `tiktok_exists(handles)` | `{handle: True/False}` through oembed, without a browser |
| `tiktok_search(query, proxy, browser)` | candidates `[{handle, name, followers, likes}]` |
| `tiktok_profile(handle, proxy, browser)` | a card `{name, bio, followers, following, videos}`; `videos=0` — "has not published" |

`proxy` — when the host's address is already burned; `browser` — the container's address, when
the `.env` was not found (from the host this is a forwarded port, not a docker name).

## 3. CLI

```bash
python3 -m clacoto_tools.tiktok.tiktok exists a shop_77 handle_x
python3 -m clacoto_tools.tiktok.tiktok search "John Krakow" --browser http://127.0.0.1:8014
python3 -m clacoto_tools.tiktok.tiktok profile webshop24
```

## 4. Pitfalls

* a `search/user` by an exact handle may **not show** it (ranking), while a
  direct goto — will show it; a silent `found: False` after "the handle is alive by
  oembed" means a captcha, not the profile's death — look at `exists`;
* a captcha lives on an address: changing a proxy (`proxy` on the functions) removes it more often
  than a repeat visit with the same address;
* `videos` is not Likes: on a profile without videos it writes `0Likes` and
  "has not published any videos"; a template on `videos` would have fired on
  a tab's heading, which is why the zero is searched by the publication's text.
