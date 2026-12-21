# image_sbi — searching by photo without accounts

"Where else is this picture on the web" for an anonymous user: the file flies onto a host,
each engine's link is opened by a browser container, the output is read as a
page.

## 1. Channels (measured live, 2026-10)

* **catbox** (`image_sbi_host`) — a host without keys and login; exactly a URL is needed:
  all anonymous handles of reverse search (`imgurl=`, `rpt=imageview&url=`,
  `uploadbyurl?url=`) take a picture **by link**, and a form upload the container
  cannot perform (no JS-eval) — the multipart request to catbox
  replaces the form;
* **bing** (`iss=sbi&imgurl=`) — finds well by merchandise and object, by
  a face it gives general themes (clothes, background); social-network links in the output are the value,
  the rest is aggregator noise;
* **yandex** (`rpt=imageview&url=`) — the most honest of all: an empty answer it writes
  in words («не найдено», `Find an image: пусто`), not with a captcha; recognizing
  the theme — by the `##` heading («В розыске», APB) — that is what `note` shows;
* **lens** (`uploadbyurl?url=`) — the strongest on faces from a normal
  address, but from datacenter exits and many resident proxies it goes to
  `/sorry` — that is `blocked`.

## 2. Statuses — different answers, not "all empty"

| status | what it means | what to do |
|--------|-----------|------------|
| `ok` | there is output (`note` — the theme or the first sign) | look at `links` and the theme |
| `nothing` | the engine said "empty" in its own words | the direction is closed |
| `blocked` | captcha/`/sorry` on this address | change the exit (`http_proxy`), not the direction |
| `error` | the question was not asked (the host was silent, the page is dead) | retry |

Confusing `nothing` and `blocked` is the most expensive mistake here: the first closes
the direction, the second means "we have not asked yet".

## 3. API and CLI

| Function | What it does |
|---------|-----------|
| `image_sbi_host(src)` | the file to catbox, a link (or '' — the host is silent) |
| `image_sbi_search(src, engines, browser)` | `{engine: {status, note, links}}`; `src` — a file or a link |

```bash
python3 -m clacoto_tools.media_.image_.image_sbi face.jpg                       # all three engines
python3 -m clacoto_tools.media_.image_.image_sbi face.jpg --host-only           # just upload
python3 -m clacoto_tools.media_.image_.image_sbi https://files.catbox.moe/x.jpg --engines yandex
```

## 4. Rakes

* facecheck and the like (a file into a JS dropzone) — not here: the container does not do
  a file upload into a dropzone without JS-eval, this direction is not fixed here;
* catbox stores forever and without a key — **do not upload what must not
  be exposed**; your own host is preferable when there is one;
* Yandex requires the picture to open by link directly
  (content-type `image/*`, no redirect to a page) — catbox fulfills
  this, hosts with a "viewing page" do not;
* bing's and lens's output loads for seconds — `wait` by the `Image` sign,
  an impatient reading gives an empty page and a false `error`.