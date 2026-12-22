# Frontend Check Rules — acceptance of an interface written blind

> Whoever writes the markup does not see it: the model hands over HTML and CSS without receiving
> a single frame back, and to it "looks right" means "the syntax is valid". Therefore the layout is
> not done until a frame is taken and the numbers are counted. The check goes in four rounds: **the
> function is sound** (every object has an action, the action has a handle, and the handle sits at
> the object), **the markup landed** (rect's from the DOM — `web_probe`), **the geometry matched**
> (arithmetic over coordinates, not the eye), **the frame is clean** (tone, borders, palette —
> `web_shot` + `image_*`). The first round matters more than the other three: a perfectly aligned
> block you cannot use is a defect entirely. The model's eyesight is the last judge, not the first.

The page's device (templates, routes, menu, shared modules) — `rule/frontend.md`;
here only the acceptance of the result. The tools are described in `clacoto-tools/docs/tool/web_shot.md`,
`clacoto-tools/docs/tool/image_tooling.md`, `clacoto-tools/docs/tool/image_scan.md`, `clacoto-tools/docs/tool/image_layout.md` — this page says
**in what order to call them and what counts as proof**.

## 1. Why "looked at the code — correct" is not a check

CSS errs not in syntax but in the result: the rule is valid, and the block slipped away.
The typical defect set of a generated page is not visible in the source at all —
it is visible only in the render:

| Defect | How it looks in code | How it looks in the frame |
|--------|---------------------|-----------------------|
| text did not fit in the card | `overflow: hidden` — normal | cut off mid-word |
| columns drifted by 3 px | the neighbors have different `padding` | the row "shakes" |
| spacings not from the scale | `14px`, `18px`, `22px` mixed | there is no rhythm, and no reason is visible |
| an element stuck past the viewport | `width: 100%` + `padding` | a horizontal scrollbar |
| a block under the sticky header | `position: sticky` without `padding-top` | the first card is half hidden |
| the palette smeared | 30 shades of gray in the file | a "dirty" look without a single explicit error |

Hence two rules whose violation zeroes all further work:

1. **A layout edit without a taken frame is a hypothesis, not work.** Handing over a hypothesis
   as a result is forbidden.
2. **One edit — one frame.** Three edits in a row and one frame at the end do not say
   which of them helped and which broke the neighboring block.

The same gap exists a level higher: in code you see the block was added, and you do not see
that it cannot be used — the files are shown, but there is no way to download them. That is a defect
not of layout but of the feature's composition, and it is caught earlier than pixels — § 2.

## 2. Round one — the function: is the element needed and what drives it

Pixels align neatly both around a block nobody needs and around a file list
from which a file cannot be downloaded. So before layout and before frames,
a different thing is taken apart: what objects are on the page, what is done with them and with what.

### 2.1 An "object → action → handle" roster

One row per page object; filled before the work and reread over the finished frame:

| Object | What is done with it | With what | Where the handle |
|--------|------------------|-----|-----------|
| a file list | add | an "Upload" button | above the list, in its header |
| a file in the list | download, delete | the row's icons | in the file's row |
| selected files | delete in bulk | a button + checkboxes | the list's panel, appears on selection |

The roster reads both ways, and both ways give a defect:

- **an action without a handle** — the task has the function, in the frame it cannot be
  used: "the files are displayed", and that is all;
- **a handle without an action** — a button changes nothing, duplicates a neighbor, or
  leads to a dead end. This is not "an extra element", this is a false promise, and it costs
  more than a missing button.

An empty "where" cell means "the place is not chosen", not "somewhere": the place is
part of the decision, not decoration.

### 2.2 The handle sits where its object is

The criterion is measurable, not a matter of taste: **from the handle's place it is visible what
it acts on**.

| Action's scope | Place | Check by numbers (§§ 4–5) |
|------------------|-------|---------------------------|
| one element | inside its card or row | closer to its own object than to a neighboring like one |
| the whole list | in the list's header or a panel above it | the handle's rect outside all cards, aligned to the list's edge |
| the whole page or form | a permanent panel at the bottom/top | the rect does not slide when the content scrolls |

Hence two frequent failures too: a bulk action without a way to select the bulk
("delete selected" without checkboxes), and an object's handle moved out to a common
footer — pressing it, the user does not know what it applies to.

### 2.3 The view is chosen for what is done with the data

| Data | Expected view | What to check in the frame |
|--------|-------------------------|------------------------|
| many like images | a gallery of equal-size previews | previews, not originals in a stream; opening the original; a caption and an action for each |
| numbers and attributes people compare | a table | numbers right-aligned, a header visible on scroll, sorting where they compare |
| heterogeneous records people skim | a list of cards | the key field visible without expanding |
| one record | a form or the whole card | nothing hidden behind a tab without need |

Checked not by arguing but by measurement: the page's height divided by the number
of elements. Twenty 800 px pictures in a column is not a gallery but a stream, and
twenty screens of scrolling to review ten files.

### 2.4 Density: empty next to squeezed is a layout defect

What in a review sounds like "crooked": half the width is empty, and a column
cuts the text. Both ends are measured with one probe:

```bash
python3 -m clacoto_tools.web_.web_probe page.html --size 1000,600 --probe-js "
  const row = document.querySelector('.row');
  const used = [...row.children].reduce((s, e) => s + e.getBoundingClientRect().width, 0);
  const tight = [...row.querySelectorAll('*')].filter(e => e.scrollWidth > e.clientWidth + 1);
  return {free: Math.round(row.clientWidth - used),
          tight: tight.map(e => ({el: e.className, deficit: e.scrollWidth - e.clientWidth}))}"
# {"free": 720, "tight": [{"el": "col-a", "deficit": 321}]}
```

**If `free` is larger than any `deficit`, the layout is at fault, not the text.** It is cured
by redistributing widths, not by a small font and not by an ellipsis: 720 free
pixels next to a column cutting 321 is not "a long name", it is
width handed out wrong.

The reverse case — a twelve-column table squeezed to mobile width:
there widths will no longer help, the view changes (cards, hiding
secondary columns, scrolling the table itself, not the page).

### 2.5 The data is real, not drawn

A perfect frame is also drawn by a page showing a stub instead of data. The handle's answer keys against the keys the JS reads:

```bash
PYTHONPATH=. python3 -m clacoto_tools.page_.page_contract --router routes.py --js static/page.js
```

A dead field (the server gives it — nobody reads it) and an untaken key (the page waits —
the server does not give it) are equally mute: in the frame it is empty where a value
should be, and the culprit is not the layout.

### 2.6 The questions that close the round

1. Why is this block on the page — which user question does it close?
2. What will the user do here first, and with exactly what?
3. Where will they find it without knowing the page?
4. What does the block show without data, with one record, with a thousand, on error?
   The empty state is functionality too: it says what to do next, rather than
   showing emptiness.
5. What breaks if the element is removed? **"Nothing" means remove it.**

The round's last check is with someone else's eyes, and a vision model suits it:

```bash
python3 -m clacoto_tools.ai_.vision.ai_vision describe /tmp/ui/after.png \
    "list what actions can be performed on this page and with exactly what"
```

The model's list is matched against the § 2.1 roster. Did not find a handle — a
user will not find it either; named an action that does not exist — the element promises not what it
is.

## 3. The base frame is taken before the first edit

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
first row. Without a base frame the phrase "it got better" is confirmed by nothing, and
the broken thing nearby is discovered by the customer.

Frames live in a temporary directory (`/tmp/ui/…`), not in the repository: it is
proof for the duration of the work, not a project artifact.

## 3.1 Round zero — the page has enough of what it loads

Before measuring, make sure the page is alive at all. The check is static and costs half a
second. The scanner graduated with its domain into an extension plugin (`guide/ecosystem.md`);
where the plugin is installed it is found by name through the extension's tool roots:

```bash
cct html_scan <templates…> \
  --globals data/uvicorn/public,dashboard \
  --templates data/uvicorn/template,dashboard/template
# 🔴 admin/e2e.html: calls loadTz() but does not include tz.js
```

⚠⚠ **It catches a breakage nothing else in this file sees.** A page
called `loadTz()`, while `tz.js` declared it, included in `base.html` of only
one project. Next door the page did not work **at all**: the layout drew,
columns forever in "Loading…", the log clean, one `ReferenceError` in the
console. Neither a frame, nor measurements, nor `js_check` take this: each file
is intact by itself, only their set on the page does not match. The frame meanwhile lies
most convincingly — it reads as "loads slowly".

⚠ It answers not with an "unknown name" but with **the file name that cures**: providers
are collected from `window.X =` and top-level functions of plain scripts. A name
nobody provides is not a find — that is a browser API.

⚠ `--templates` is mandatory where pages live by inheritance: a script is included by
the parent, and without resolving `{% extends %}` the check would declare "not
included" on every legitimate page.

## 4. Round two — the markup landed: numbers from the DOM

Of the tools the probe goes first, not the shot: `web_probe` answers **where the page put the
element**, in exact numbers and without inspecting pixels.

```bash
python3 -m clacoto_tools.web_.web_probe page.html --size 520,844 --rect 'header' --rect '.card' --rect '#total'
# {'header': {'x': 0, 'y': 0, 'width': 520, 'height': 18}, '.card': …, '#total': None}
```

⚠️ **The probe does not give widths below 500 px.** `web_probe` (and `web_drive`) raise the
browser window to a minimum of 500 and silently measure it: the requested `390,844` give
`innerWidth: 500` — the numbers will come plausible and wrong (verified:
360 → 500, 450 → 500, 520 → 520). Mobile width is checked by **frame**:
`web_shot` lays a narrow viewport honestly (a 390 frame is layout at 390, not
a crop from 500). Numbers — from 520 up.

What is read from the answer:

- **`None` — the element did not render.** Not "hidden" but not found: the selector lies
  or the script fell before inserting the node.
- **`width` or `height` = 0** — the node is there, the content is not: an empty container
  at the widget's place cannot be told from "data still loading" by eye.
- **`--rect` takes the first match** (`querySelector`), so a list of
  cards is measured by the probe's body, not by ten selectors:

```bash
python3 -m clacoto_tools.web_.web_probe page.html --size 520,844 --probe-js "
  return [...document.querySelectorAll('.card')].map(e => {
    const r = e.getBoundingClientRect();
    return {x: r.x, y: r.y, w: r.width, h: r.height, text: e.textContent.trim().length};
  })"
```

The number of elements in the answer is matched with the number of records in the data: a page
that drew three cards out of five looks flawless in the frame.

## 5. Round three — geometry: arithmetic, not the eye

The eye catches drift from ~4 px and does not catch a systematic skew. You must count
with the numbers from § 4:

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

## 6. Round four — the frame: what the DOM does not know

The DOM does not know whether the text is readable, whether there is a seam, and how many paints are in the layout.
This is measured over the shot:

| Question | Command | Why this way |
|--------|---------|------------|
| the palette did not smear | `image_ literals page.css` | a CSS color roster with lightness and occurrence counts: two near-identical grays in the list — that is two grays, not "a shade" |
| the background under text | `image_ measure shot.png --box 0.1,0.2,0.9,0.3` | the window's mode (frame fractions), not the mean: cards and text drag the mean |
| the content's real extents | `image_scan bbox shot.png` | only this tells an empty block with a background from a block with content |
| the block's border in place | `image_layout edge shot.png --band … --axis y` | the border is sought by the gradient's maximum; a threshold gives a fake edge on a rounding |
| a seam, a step, an extra line | `image_ seam shot.png`, `image_ rect-seams shot.png` | 1 px lighter than the background is invisible to the eye and stays in production |
| the frame is the promised one | `image_ stroke shot.png --rect x0,y0,x1,y1` | the kernel's width, the color by mode, the corner radius — against what the CSS says |

⚠️ **There is no WCAG contrast here** — neither a function nor a CLI. The Rec.601
lightness of `image_ measure` and `image_ literals` catches the gross ("light gray on white"),
the formal 4.5:1 threshold is computed separately and by hand. The gap is named so it is
not substituted for an accessibility check.

The interface's texts are checked by the same command as the repository's prose:

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo        # a letter swapped from another alphabet in a template
```

A Latin `c` in a Russian template word is never visible — neither in a frame nor in a
review, and a search over a page containing it does not work.

## 7. The matrix: three widths and data that breaks layout

A page is checked not once but over combinations — a combination costs one
command:

- **widths**: narrow mobile (`360,800`), tablet (`768,1024`), wide
  (`1440,900`). Layout assembled at one width breaks at the other
  two — that is not a "rare case", that is the norm for a generated grid. Narrow
  is checked by **frame and pixel measurements** (`image_scan`,
  `image_layout`): the probe's numbers lie there — see the 500 px ceiling in § 4.
- **data**: empty, one record, many records, a very long line without
  spaces, a missing image, the error and loading states. How a state is supplied
  depends on who measures: for the frame (`web_shot`) — `--inject-js`,
  a script before `</body>`: a class, an attribute, an open popup; for numbers (`web_probe`) —
  `--seed-js`, seeding `localStorage` in `<head>`, before the page's scripts. The frame
  of a state the page reads at start is taken from a seed page
  (`pdf_seed_page(name, storage)` — writes the storage and navigates to the page) or by a
  `web_drive` run. The two slots and their order — `clacoto-tools/docs/tool/web_shot.md`, § 3, § 5 and
  rake 8.
- **theme**: if there is a dark one — a separate run, not "the same spacings there".

The frames are gathered into one sheet for a human eye:

```bash
python3 -m clacoto_tools.image_.image_frames grid /tmp/ui/w360.png /tmp/ui/w768.png /tmp/ui/w1440.png \
    --out /tmp/ui/sheet.png --cols 3 --scale 0.5
```

## 8. A live page: the shot does not answer for dynamics

Under `virtual-time-budget` asynchronous chains never land: `FileReader` and
`Image.onload` never fire (`clacoto-tools/docs/tool/web_shot.md`, rake 5). Therefore:

| What is checked | By what |
|-----------------|-----|
| markup and geometry at rest | `web_shot`, `web_probe` |
| behavior: click, feeding a file, asynchronous extra loading, console | `web_drive` (CDP, `--shot` gives a frame after the run) |
| an inline script's logic without a browser | `web_unit` (exit code 1 — there are failures) |
| a page behind a login form, a long session | `browser_` — `clacoto-tools/docs/tool/browser_page.md` |
| a panel page that is not a separate file | `uvicorn_mirror` — a copy as the source for probe/shot |

The console is always read: `web_drive` collects `console`, exceptions, and
`Log.entryAdded`. A red error in the console with an outwardly intact page means
some handlers never attached — a frame will not show that.

## 9. The model's eyesight — the last judge

`ai.vision.ai_vision describe` answers what numbers do not catch: "the hierarchy is
broken", "the button does not look like a button", "the blocks do not group" — and the
"what can be done here and with what" question from § 2.6. And it does not answer
"how many pixels" — in coordinates and small details a vision model
confidently lies (`clacoto-tools/docs/tool/ai_vision.md`). The order: first §§3.4–3.6, then the glance, and
every claim of the model about size or position is rechecked with a probe.

## 10. An element's acceptance — by aspects, not by eyes

A finished element is accepted not by a "looks like it works" glance but by a list of aspects.
The list is open — the table below is starting points, not an enumeration; every aspect
is measured by the rounds of §§ 4–6: the answer is a number or a frame, not an opinion. Aspects are applied even
when they are silent: the goal is to foresee what could be wrong, not to wait
for someone else to see it.

| Aspect | What it digs out | Measured by |
|--------|----------------|------------|
| why it is and is it needed | a block replaced by another is not worth a single edit: first the purpose, out loud, before code | an answer in words; the roster § 2.1, the questions § 2.6 |
| does it work | a press gives a measurable effect (hidden, a counter, a node count), not only existence | a click via `web_drive` → `web_probe` before and after |
| does it sit there | flow order, neighboring blocks, sticky headers; a handle — its object (§ 2.2) | rect's: coordinates against the expected zone |
| does it reach the eyes | reachable by scroll, intact without clipping, no `undefined` in captions | scroll to it and remeasure the rect; the frame (§ 3, § 6) |
| how the twins live | the same widget in other places and page states | a run over all selector matches, not one |
| is the surroundings the same | one thing broke — common code: who else reads this name | `code_impact` by name/class |

Do not mix up the order: "why" before everything — an unnecessary block is not worth any
subsequent check; "works" before "sits there" — a thing fixed in the wrong place is
not needed in your own; the twins and neighbors last, and all found ones are fixed at once —
under-treated copies live on to the next edit.

The probe checks itself before the verdict: a zero from a dead selector is indistinguishable from
a broken element. First make sure the selector picks nodes and that there are as many of them as
records in the data; then — that the zero is real.

## 11. Checklist before "done"

1. The "object → action → handle" roster is balanced over the finished frame: neither an action
   without a handle nor a handle without an action, a bulk action has a way to select
   (§ 2.1, § 2.2).
2. The view answers to what is done with the data; the empty state says
   what to do next (§ 2.3, § 2.6).
3. Free area does not neighbor a cut column: `free` is not larger
   than the deficit (§ 2.4).
4. The frame was taken **after** the last edit, not after the one before it.
5. `before`/`after` are compared — no grazed neighboring block.
6. `--rect` over the key nodes: not one `None`, not one zero width.
7. The number of drawn elements = the number of records in the data.
8. The "stuck past the edge" probe: `page` = 0, the list empty.
9. The "did not fit" probe: `clipped: true` — only where clipping is intended.
10. A row's coordinates: the `x`'s match, the `h`'s match, the spacings multiple of the scale step.
11. Three widths shot, the sheet assembled, the "empty" and "long line" states are there.
12. `image_ literals` — the palette did not smear; `image_ seam` — no seams.
13. The console is clean (`web_drive`), `tool_typo` is silent.
14. Every edited element passed the § 10 aspects — over all of its instances,
    not one.

An item nothing can close is named out loud: "did not check contrast", rather than
silently skipped.

## Rakes

1. **"Checked in my head"** — nobody saw the render; the most frequent way to hand over
   a crooked page, and the only one that leaves no traces.
2. **The block is there, the handles are not** — the data is shown, but there is nothing to do with it:
   the function stayed in the task. Sought by the § 2.1 roster, not by a glance.
3. **The handle is not at its object** — a button at the form's bottom acts on a card in
   the middle of the list; the user does not link them, and having linked them — presses the wrong one.
4. **Empty next to squeezed** — half the width is free, a column cuts the text:
   the layout handed the width to the wrong one, and an ellipsis does not cure it (§ 2.4).
5. **A frame only at the end** — unclear which of the edits broke the neighboring block;
   a rollback turns into a separate investigation.
6. **One width** — a grid assembled on the wide one gives a horizontal
   scrollbar on mobile; in the wide frame this is invisible.
7. **A probe at mobile width** — `web_probe`/`web_drive` raise the window to
   500 px and give numbers from it: the requested 390 arrive as 500, silently and
   plausibly. `web_shot` meanwhile lays honest 390 — the frame and the probe at a narrow
   width diverge, and the frame is right.
8. **The scrollbar and the middle of an animation** — the viewport "slides" by 15 px, and
   a translucent layer lies with tone 233 instead of 255: `--hide-scrollbars` is built in,
   `--budget` is set deliberately (`clacoto-tools/docs/tool/web_shot.md`, § 2 and § 4).
9. **`file://` without assets** — the page shot without pictures and fonts, the line
   metrics are wrong; local HTML is served by serving, it is built in.
10. **A probe instead of a shot and a shot instead of a probe** — the DOM knows nothing of tone and seams,
    pixels know nothing of `scrollWidth`; both rounds are needed.
11. **Virtual time ate the asynchrony** — an empty widget in a frame means not
    "broken" but "`web_shot` did not wait"; check with `web_drive`.
12. **Measuring by the mean color** — the background is measured by the mode; the mean is dragged by cards and
    text (`clacoto-tools/docs/tool/image_tooling.md`, §3.1).
13. **A vision model as a measuring instrument** — "the button is about centered" comes from it
    confidently and wrongly; numbers are taken by probe.
14. **The frames stayed in the repository** — proof for an hour turns into
    garbage forever; frames' place is a temporary directory.
15. **A zero from a dead selector** — a stale id gives "the element does not work"
    on a working element; the probe's output is right exactly as far as its
    selector is alive (§ 10).
16. **Fixed one instance** — the same class lives in N places, under-treated
    copies live on to the next edit; hence the "twins" and "surroundings" aspects (§ 10).