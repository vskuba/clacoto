# Browser Page — what you can ask an open page

> Five different questions to a live page, and one answer each: what is written here (for
> the model), how it looks (an image), what changed here (an observer), why it does not
> work (the console), how to log in without a browser (the login state). None of them is
> replaced by the others.
>
> ⚠️ **The key word is "live".** A question to a page that does not exist yet (take a frame by
> URL, ask a fresh page for its `getBoundingClientRect`) is solved cheaper and without
> sessions: `tool/web_shot.md`. Come here for a page you have already logged into and keep
> open.

The service's layout — `tool/browser_control.md`, scenario steps — `tool/browser_scenario.md`.
The modules here **get by without FastAPI**: they are called from a scenario, from a script, and from a
foreign process. The HTTP handles over them are assembled separately, in one file.

## 1. Text for the model: `browser_read`

Three ways to hand a page to an LLM, and two of them are bad.

| Way | Why it does not do |
|--------|-------------------|
| HTML | hundreds of kilobytes of markup, of which a dozen and a half lines are meaningful |
| accessibility tree | answers "what to click here", not "what is written here" |
| **visible text with structure** | what a human sees: headings, items, field values |

Headings stay headings (`##`), list items stay items (`- `), form fields
show their value. The walk is manual, not via `innerText`: the latter gives a flat
sheet where a heading is indistinguishable from a paragraph.

⚠ **Hidden content is dropped on purpose.** A page keeps templates of future messages in its markup,
preparations of modal windows and menus that are not on screen. If they got into the text, the model
would answer to what a human did not see. Visibility is known only to the browser
(`getComputedStyle`) — in the markup it is not there in any form, so the parsing goes **inside the
page**.

**The password field's value is not shown even here**: the text leaves into a request to the model and into
the journal, and what was typed into such a field has no place there.

Narrowing the reading root (`main`, `.chat`) is cheaper than cutting by character count: the site's footer
is not needed to the models in any volume.

## 2. Image: `browser_capture`

| Question | Answer |
|--------|-------|
| "what tab is this" | pool thumbnail: the whole window, small, from the cache, downscaled (not cropped) |
| "how does this card look" | a cutout by selector, at natural size |
| "what is below the screen" | the whole page, with scrolling |
| "save as a document" | PDF: the text stays text, the page split is left to the browser |

Everything is returned as a `data:` string, not a file: a snapshot usually travels on further in the same response (in
particular through a proxy that carries JSON as-is), and often straight into a
vision model, which accepts only `data:` URIs.

⚠ **A snapshot costs a full render of the page.** The thumbnail is therefore cached and never
shot on its own: the session list refresh cycle does not touch it, only the button shoots anew.
Per-task snapshots are not cached — they are looked at one at a time.

PDF works **only in headless mode** — so the call itself is built; in a regular window
the browser answers with a refusal, and it arrives in the error field.

## 3. DOM observer: `browser_watch`

⚠ **This is what the browser was moved into a separate process for, and lives for weeks.** Everything
else works on request: we asked — the page answered. The observer, on the contrary,
is silent for hours, and then reports that a message arrived in the chat, a row appeared in the list,
the button's text changed. Polling the same thing with a scenario once a minute would mean
paying a full run for the answer "nothing changed".

It counts changes with `MutationObserver` inside the page — from Python only the result is visible,
not the fact of the change: to notice a new row by polling, it would have to be compared with
the previous snapshot, running the whole markup over the bridge on every check. Records accumulate on
the Python side: the page lives until the first navigation, and the observation must outlive it.

⚠ **Changes arrive in batches.** One click on a foreign site births dozens of mutations, and a
live chat — hundreds per minute. A batch every third of a second instead of a message per mutation —
the difference between a working observer and a bridge stuffed with service traffic.

Records are taken by polling, and **what is taken is erased by default**: they ask "what is
new", not "what was there in total" — otherwise the same message would arrive at every
poll, and the caller would have no way to tell it from a real repeat.

What helps against noise:

- **narrow the root** (`.chat-list` instead of `body`): watching behind the message list
   is meaningful, watching the whole page together with its animation — almost not;
- **do not count attributes** (this is the default): they change on every mouse move
   (`class="hover"`), and the useful part is lost in this stream;
- **empty insertions are not recorded**: a service wrapper, a spacer, a comment —
   the observation is of the content, not of the tree as such.

An arrived message **usually has no stable selector**, and this is normal: there are a dozen rows with the same
class on the page. The observer does not need uniqueness — the question is "where
changed", not "what to click" — therefore the record carries a mark of the place (a tag with a pair of
classes), not an empty string.

## 4. Page journal: `browser_console`

Three different streams, and they must not be confused:

| Stream | What it speaks about |
|-------|---------------|
| `console` | what the page printed itself |
| `pageerror` | an exception nobody caught — **the most valuable**: after it the page is usually not fully drawn, and any step over it will fall |
| `requestfailed` | the request did not happen at all (unlike a 500, which the page got and somehow digested) |

The journal is started either **for a scenario run** (goes out with the run) or **for a session**
(lives while the window is watched) — the state is therefore returned to the caller, not kept in a
module dict: a shared registry would force these two to share one set of records, and the run
would carry away the window's journal.

For a session the journal is set **on all its pages and on those that pop up later**: the error
happens exactly in the window that opened itself — a login form, payment, chat.

Selection by text and by kinds (`error,pageerror`) goes **over what was collected**: writing can be
wide, parsing narrow.

## 5. Login without a browser: `browser_cookie`

The login state (`storage_state` — cookies and `localStorage`) the pool can return and accept
back; the next session opens already authorized. Here — three things that were missing in
this circle.

**Survive a restart.** The session registry lives in memory, the login dies with the process.
Passing a login form costs tens of seconds and sometimes a code from an email. The state is
saved as a file, and the session is created by the **name** of that file — so the caller does not
have to carry foreign cookies through itself: it knows the name, and the login itself does not leave
the browser process.

**Leave the browser.** Network interception says which request the page uses to do its job;
the answer is useless until there is a way to repeat the request on behalf of the same session. The `Cookie`
header for a regular HTTP client is assembled by the browser's own rules: domain (otherwise a foreign
cookie would leave, and with it a foreign session), path, the `secure` flag, expiry. There is also an export to
the `cookies.txt` format — for those requests that our code does not make.

**Know when the login will die.** "The scenario suddenly stopped working" almost always means
"the login expired yesterday". The expiry is counted by the **earliest** cookie: the session is usually held by one,
and its death means logout, no matter how long the rest have to live. Session cookies are counted
separately — those that die with the context closing, and the file will not save them.

⚠ **A file with the login equals a password.** It logs in without a password and without a second factor:
file rights — owner only, the directory — next to the secrets, such a file is never
given outward — neither by an API response nor into a journal. The handle returning the `Cookie` header lives
behind a token and is meant for its own code.

**After that the login lives without a browser already** — this is `tool/http_heartbeat.md`'s job: a shared
client, cookie per request, a hit on a timer. The cookie selection there is its own and deliberately softer (by
second-level domain, without path and expiry): a site sets cookies sometimes on `site.com`, sometimes on
`www.site.com`, and the browser's strict rules would leave the heartbeat without the needed one. Two
implementations of the selection — a known duplicate; they should be merged with a check on a live site, not
alongside something else.

**The state name comes with the request**, therefore directories from it are discarded entirely:
`../` in the name would mean writing anywhere. Letters of any alphabet remain —
a human names states in their own language, and reducing such a name to an empty string would mean
refusing the record.

## Pitfalls

1. **HTML in the request to the model** — half the attention goes to classes and `<div>`, and it still does not fit
   the limit
2. **Hidden markup in the page text** — the model answers to what a human did not see
3. **Polling the page with a scenario once a minute instead of an observer** — a full run for the answer
   "nothing changed"
4. **Watching the whole `body`** — animation and tooltips drown the useful part
5. **An observer enabled before parsing the markup** — the observation root does not exist yet, and
   `MutationObserver` has nowhere to hang: the observation silently does not survive a reload
6. **A repeated poll without erasing** — the same message arrives every time
7. **A console journal shared by the run and the window** — the run carries away the records the
   human was watching
8. **A file with the login in a shared volume** — this is a handed-out password, only without a second factor
9. **An expired cookie in the header** — the server will answer "you are not logged in", and you will have to deal with
   the symptom