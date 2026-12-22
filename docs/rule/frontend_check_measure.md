# Frontend Check Measure — base frame, DOM numbers, geometry, the frame

> The base frame is taken before the first edit; then round zero checks the page loads
> what it calls, round two reads the numbers from the DOM, round three counts the geometry,
> and round four measures the frame that the DOM does not know.

Search: take a base frame before edit, page has enough of what it loads, measure element rects from the dom, geometry arithmetic not the eye, frame tone seams borders

## 1. The base frame is taken before the first edit

`web_shot` is called **before** the edit and after it, at the same size:

```bash
python3 -m clacoto_tools.web_.web_shot page.html --out /tmp/ui/before.png --size 390,844
# … the edit …
python3 -m clacoto_tools.web_.web_shot page.html --out /tmp/ui/after.png  --size 390,844
python3 -m clacoto_tools.image_.image_ diff /tmp/ui/before.png /tmp/ui/after.png
python3 -m clacoto_tools.image_.image_pair diff-rows /tmp/ui/before.png /tmp/ui/after.png
```

`image_ diff` answers "where the frames diverged by zones", `image_pair diff-rows` —
"which rows are touched": an edit of one card that grazed the footer is visible in the very
first row. Without a base frame the phrase "it got better" is confirmed by nothing, and the
broken thing nearby is discovered by the customer.

Frames live in a temporary directory (`/tmp/ui/…`), not in the repository: it is proof for
the duration of the work, not a project artifact.

## 2. Round zero — the page has enough of what it loads

Before measuring, make sure the page is alive at all. The check is static and costs half a
second. The scanner graduated with its domain into an extension plugin
([ecosystem](../guide/ecosystem.md)); where the plugin is installed it is found by name
through the extension's tool roots; the scanner's module is `html_scan`:

```bash
cct <scanner> <templates…> \
  --globals data/uvicorn/public,dashboard \
  --templates data/uvicorn/template,dashboard/template
# 🔴 admin/e2e.html: calls loadTz() but does not include tz.js
```

⚠⚠ **It catches a breakage nothing else in this file sees.** A page calls `loadTz()`,
while `tz.js` declared it, included in `base.html` of only one project. Next door the page
did not work **at all**: the layout drew, columns forever in "Loading…", the log clean,
one `ReferenceError` in the console. Neither a frame, nor measurements, nor `js_check` take
this: each file is intact by itself, only their set on the page does not match. The frame
meanwhile lies most convincingly — it reads as "loads slowly".

⚠ It answers not with an "unknown name" but with **the file name that cures**: providers
are collected from `window.X =` and top-level functions of plain scripts. A name nobody
provides is not a find — that is a browser API.

⚠ `--templates` is mandatory where pages live by inheritance: a script is included by the
parent, and without resolving `{% extends %}` the check would declare "not included" on
every legitimate page.

## 3. Round two — the markup landed: numbers from the DOM

Of the tools the probe goes first, not the shot: `web_probe` answers **where the page put
the element**, in exact numbers and without inspecting pixels.

```bash
python3 -m clacoto_tools.web_.web_probe page.html --size 520,844 --rect 'header' --rect '.card' --rect '#total'
# {'header': {'x': 0, 'y': 0, 'width': 520, 'height': 18}, '.card': …, '#total': None}
```

⚠️ **The probe does not give widths below 500 px.** `web_probe` (and `web_drive`) raise the
browser window to a minimum of 500 and silently measure it: the requested `390,844` give
`innerWidth: 500` — the numbers will come plausible and wrong (verified: 360 → 500, 450 →
500, 520 → 520). Mobile width is checked by **frame**: `web_shot` lays a narrow viewport
honestly (a 390 frame is layout at 390, not a crop from 500). Numbers — from 520 up.

What is read from the answer:

- **`None` — the element did not render.** Not "hidden" but not found: the selector lies
  or the script fell before inserting the node.
- **`width` or `height` = 0** — the node is there, the content is not: an empty container
  at the widget's place cannot be told from "data still loading" by eye.
- **`--rect` takes the first match** (`querySelector`), so a list of cards is measured by
  the probe's body, not by ten selectors:

```bash
python3 -m clacoto_tools.web_.web_probe page.html --size 520,844 --probe-js "
  return [...document.querySelectorAll('.card')].map(e => {
    const r = e.getBoundingClientRect();
    return {x: r.x, y: r.y, w: r.width, h: r.height, text: e.textContent.trim().length};
  })"
```

The number of elements in the answer is matched with the number of records in the data: a
page that drew three cards out of five looks flawless in the frame.

## 4. Round three — geometry: arithmetic, not the eye

The eye catches drift from ~4 px and does not catch a systematic skew. You must count with
the numbers from §3:

| Question | Counted by | Defect |
|--------|---------------|--------|
| a column aligned | all the row's `x` equal | the neighbors' different `padding`/`border` |
| a row of one height | all `h` equal | a card stretches by its own content |
| spacings from the scale | coordinate differences multiple of the step (4 or 8) | "fitted by eye" `14px`, `22px` |
| nothing stuck out | `x + w <= viewport width` | a horizontal page scrollbar |
| blocks did not overlap | the rects do not intersect | an element under the sticky header |

Two probes worth running on every page:

```bash
# 1. what stuck past the viewport's right edge
python3 -m clacoto_tools.web_.web_probe page.html --size 520,844 --probe-js "
  return {page: document.documentElement.scrollWidth - innerWidth,
          who: [...document.querySelectorAll('*')]
            .filter(e => e.getBoundingClientRect().right > innerWidth + 1)
            .map(e => e.tagName + (e.className ? '.' + e.className : ''))}"

# 2. where the content did not fit into its own block
python3 -m clacoto_tools.web_.web_probe page.html --size 520,844 --probe-js "
  return [...document.querySelectorAll('*')]
    .filter(e => e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1)
    .map(e => ({el: e.tagName + '.' + e.className,
                clipped: getComputedStyle(e).overflow !== 'visible',
                w: [e.scrollWidth, e.clientWidth], h: [e.scrollHeight, e.clientHeight]}))"
# [{"el": "DIV.card clip", "clipped": true, "w": [317, 116], "h": [34, 34]}]
```

The second probe distinguishes two different defects: `clipped: true` — **the text is cut**
(the user will not see it), `clipped: false` — **the content stuck out** and will ride over
the neighbor. The first is already visible in `page > 0` — a horizontal scrollbar at
mobile width is not forgiven by anything.

## 5. Round four — the frame: what the DOM does not know

The DOM does not know whether the text is readable, whether there is a seam, and how many
paints are in the layout. This is measured over the shot:

| Question | Command | Why this way |
|--------|---------|------------|
| the palette did not smear | `image_ literals page.css` | a CSS color roster with lightness and occurrence counts: two near-identical grays in the list — that is two grays, not "a shade" |
| the background under text | `image_ measure shot.png --box 0.1,0.2,0.9,0.3` | the window's mode (frame fractions), not the mean: cards and text drag the mean |
| the content's real extents | `image_scan bbox shot.png` | only this tells an empty block with a background from a block with content |
| the block's border in place | `image_layout edge shot.png --band … --axis y` | the border is sought by the gradient's maximum; a threshold gives a fake edge on a rounding |
| a seam, a step, an extra line | `image_ seam shot.png`, `image_ rect-seams shot.png` | 1 px lighter than the background is invisible to the eye and stays in production |
| the frame is the promised one | `image_ stroke shot.png --rect x0,y0,x1,y1` | the kernel's width, the color by mode, the corner radius — against what the CSS says |

⚠️ **There is no WCAG contrast here** — neither a function nor a CLI. The Rec.601
lightness of `image_ measure` and `image_ literals` catches the gross ("light gray on
white"), the formal 4.5:1 threshold is computed separately and by hand. The gap is named
so it is not substituted for an accessibility check.

The interface's texts are checked by the same command as the repository's prose:

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo        # a letter swapped from another alphabet in a template
```

A Latin `c` in a Russian template word is never visible — neither in a frame nor in a
review, and a search over a page containing it does not work.

## 6. Why

The DOM and the frame answer different questions; the base frame and the arithmetic catch what either one alone misses.

## 7. Example

❌ One after-shot with no before frame and no rect numbers.
✅ Before frame, `web_probe` rects, geometry arithmetic, after frame.
