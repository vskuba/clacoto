# User agent — browser profiles, not a list of strings

> Substituting a random `User-Agent` is little. A site looks not at the string but at the
> **set**: Chrome on Windows showed up, but `Sec-CH-UA-Platform` says
> "Linux", `Accept-Language` is empty, there are no `Sec-Fetch-*` at all — that is not a human.
> Such a guest is more noticeable than one with no substitution at all.

## 1. How to call it

```python
from useragent_.useragent_ import useragent_pick, useragent_headers

profile = useragent_pick(['chrome-win', 'safari-iphone'])   # by shares
headers = useragent_headers(profile, referer='https://shop.local/')
```

| Function | Contract |
|---------|----------|
| `useragent_list()` | all the reference's profiles (copies) |
| `useragent_find(code)` | a profile by code; absent — an empty dictionary |
| `useragent_pick(codes, rand)` | a profile by shares; `codes` narrows the choice |
| `useragent_headers(profile, referer)` | headers consistent with the profile |

## 2. ⚠⚠ Client hints — only to those who send them

`Sec-CH-UA` exists in the Chromium family and **does not** in Safari and Firefox.
Assigning them to Safari means giving yourself away by the very thing you covered yourself with.

The version in `Sec-CH-UA` is obliged to match the version in the string: Chrome sends both, and a
site reconciling them sees a forgery instantly.

## 3. ⚠⚠ `Accept-Encoding` is not substituted

The client itself sets it — by what it can uncompress. Declare `br`, and a library without
brotli — and the server will send a compressed body that will not unfold: the page will arrive
as binary garbage. It was caught on a live search: after the headers' substitution, the parse that
used to find fifteen products began finding zero.

## 3.1 ⚠⚠ The set is taken from navigation — a browser will not do for it whole

`Accept: text/html,…`, `Sec-Fetch-Dest: document`, `Sec-Fetch-Mode: navigate`,
`Upgrade-Insecure-Requests` are meaningful where **every query is itself a
navigation**: `http_`, `web_peek`, parsing a page without a browser. This is the
ordinary case, and for it the set is assembled.

You **cannot** give the same set whole to a live browser: the headers are hung on the
context, that is, on every style and script, and Chromium does not send a subquery with a manually set
`Sec-Fetch-*` at all. The browser pool filters this itself
(`browser_pool._pool_headers`), and calling it as before is — correct; it is
worth knowing why the session shows not the whole set. The parse and the measurement —
`tool/browser_control.md`, §2.1.

## 4. ⚠ Shares, not evenly

Chrome on Windows is two thirds of live traffic, Firefox on Linux is a rarity. An
even choice gives a set where every tenth guest sits on a rarity, and this is
visible in any analytics.

## 5. ⚠ Versions age

Chrome comes out once a month; a profile from two years ago looks like a person who
has not updated their browser for two years. The date of the last edit — `USERAGENT_UPDATED_AT`.

## 6. The generator: its own fingerprint to each

Seven ready profiles are seven identical guests. `useragent_make` assembles a
**unique set**: the browser's version, the device's model, the order of languages,
the window's size, the timezone.

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.useragent_.useragent_make 5 --seed 7
```

| Function | Contract |
|---------|----------|
| `useragent_make(family, rand)` | one set; an empty family — by traffic shares |
| `useragent_make_many(count, taken, rand)` | a batch without repeats; `taken` — what already exists |
| `useragent_make_fingerprint(shape)` | a hash of the set: a string, a language, a window, a timezone |

### ⚠⚠ Not everything varies

A random set gives an impossible guest: Chrome on an iPhone, Safari with a
`Sec-CH-UA`, a mobile string with a 1920×1080 window. Such a fingerprint is unique — and
is recognized as fake instantly, that is, worse than a repeating one.

| What varies | What never varies |
|-------------|------------------------|
| the browser's major version | the "platform ↔ string ↔ hints" link |
| the OS version, the device's model | the presence of `Sec-CH-UA` in non-Chromium |
| the order and weights of languages | mobility with a desktop window |
| the window's size, the timezone | the minor part of Chrome's version (frozen) |

### ⚠⚠ The version is tied to the real engine

`USERAGENT_MAKE_CHROME` is a window of versions around the Chromium that stands in the browser's
image. To declare 155 when the engine is 151 means to lie about yourself to whoever reconciles
the string with the behavior: the set of supported capabilities differs between versions, and
checking it from a page costs nothing. **You edit the browser's image, edit this
window too.**

### ⚠ A repeat is exhaustion, not an error

There is a finite number of combinations. `useragent_make_many` will return fewer than asked, and
this is an honest "found no new ones" answer: the caller sees the difference by the list's length.

## 7. What is not here

No substitution of the canvas fingerprint, fonts, and WebGL. The `User-Agent` string says whom
the guest called itself, the fingerprint — whom it turned out to be. The module answers for the first.

⚠ To a browser a profile is passed through `browser_pool_session_open(user_agent=…,
extra_headers=…)`. The headers are set on the **context**, not on the query: both navigations and the
page's subqueries must carry them, otherwise the very first XHR will leave with the image's defaults.
