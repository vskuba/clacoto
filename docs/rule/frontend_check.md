# Frontend Check — acceptance of an interface written blind

> Whoever writes the markup does not see it: the model hands over HTML and CSS without
> receiving a single frame back, and to it "looks right" means "the syntax is valid".
> Therefore the layout is not done until a frame is taken and the numbers are counted.
> The first round matters more than the other three: a perfectly aligned block you cannot
> use is a defect entirely.

Search: acceptance of an interface written blind, object action handle roster, is this element needed on the page, view chosen for the data, free space next to clipped column

The check goes in four rounds: **the function is sound** (every object has an action, the
action has a handle, and the handle sits at the object), **the markup landed** (rects from
the DOM — `web_probe`), **the geometry matched** (arithmetic over coordinates, not the
eye), **the frame is clean** (tone, borders, palette — `web_shot` + `image_*`). The model's
eyesight is the last judge, not the first.

The page's device (templates, routes, menu, shared modules) — [frontend](frontend.md); here
only the acceptance of the result. The tools are described in
[web shot](../../clacoto-tools/docs/tool/web_shot.md),
[image tooling](../../clacoto-tools/docs/tool/image_tooling.md),
[image scan](../../clacoto-tools/docs/tool/image_scan.md) and
[image layout](../../clacoto-tools/docs/tool/image_layout.md) — this page says **in what
order to call them and what counts as proof**.

## 1. Why "looked at the code — correct" is not a check

CSS errs not in syntax but in the result: the rule is valid, and the block slipped away.
The typical defect set of a generated page is not visible in the source at all — it is
visible only in the render:

| Defect | How it looks in code | How it looks in the frame |
|--------|---------------------|-----------------------|
| text did not fit in the card | `overflow: hidden` — normal | cut off mid-word |
| columns drifted by 3 px | the neighbors have different `padding` | the row "shakes" |
| spacings not from the scale | `14px`, `18px`, `22px` mixed | there is no rhythm, and no reason is visible |
| an element stuck past the viewport | `width: 100%` + `padding` | a horizontal scrollbar |
| a block under the sticky header | `position: sticky` without `padding-top` | the first card is half hidden |
| the palette smeared | 30 shades of gray in the file | a "dirty" look without a single explicit error |

Hence two rules whose violation zeroes all further work:

1. **A layout edit without a taken frame is a hypothesis, not work.** Handing over a
   hypothesis as a result is forbidden.
2. **One edit — one frame.** Three edits in a row and one frame at the end do not say which
   of them helped and which broke the neighboring block.

The same gap exists a level higher: in code you see the block was added, and you do not
see that it cannot be used — the files are shown, but there is no way to download them.
That is a defect not of layout but of the feature's composition, and it is caught earlier
than pixels — §2.

## 2. Round one — the function: is the element needed and what drives it

Pixels align neatly both around a block nobody needs and around a file list from which a
file cannot be downloaded. So before layout and before frames, a different thing is taken
apart: what objects are on the page, what is done with them and with what.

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
  leads to a dead end. This is not "an extra element", this is a false promise, and it
  costs more than a missing button.

An empty "where" cell means "the place is not chosen", not "somewhere": the place is part
of the decision, not decoration.

### 2.2 The handle sits where its object is

The criterion is measurable, not a matter of taste: **from the handle's place it is visible
what it acts on**.

| Action's scope | Place | Check by numbers (measure page §§ 3–4) |
|------------------|-------|---------------------------|
| one element | inside its card or row | closer to its own object than to a neighboring like one |
| the whole list | in the list's header or a panel above it | the handle's rect outside all cards, aligned to the list's edge |
| the whole page or form | a permanent panel at the bottom/top | the rect does not slide when the content scrolls |

Hence two frequent failures too: a bulk action without a way to select the bulk ("delete
selected" without checkboxes), and an object's handle moved out to a common footer —
pressing it, the user does not know what it applies to.

### 2.3 The view is chosen for what is done with the data

| Data | Expected view | What to check in the frame |
|--------|-------------------------|------------------------|
| many like images | a gallery of equal-size previews | previews, not originals in a stream; opening the original; a caption and an action for each |
| numbers and attributes people compare | a table | numbers right-aligned, a header visible on scroll, sorting where they compare |
| heterogeneous records people skim | a list of cards | the key field visible without expanding |
| one record | a form or the whole card | nothing hidden behind a tab without need |

Checked not by arguing but by measurement: the page's height divided by the number of
elements. Twenty 800 px pictures in a column is not a gallery but a stream, and twenty
screens of scrolling to review ten files.

### 2.4 Density: empty next to squeezed is a layout defect

What in a review sounds like "crooked": half the width is empty, and a column cuts the
text. Both ends are measured with one probe:

```bash
python3 -m clacoto_tools.web_.web_probe page.html --size 1000,600 --probe-js "
  const row = document.querySelector('.row');
  const used = [...row.children].reduce((s, e) => s + e.getBoundingClientRect().width, 0);
  const tight = [...row.querySelectorAll('*')].filter(e => e.scrollWidth > e.clientWidth + 1);
  return {free: Math.round(row.clientWidth - used),
          tight: tight.map(e => ({el: e.className, deficit: e.scrollWidth - e.clientWidth}))}"
# {"free": 720, "tight": [{"el": "col-a", "deficit": 321}]}
```

**If `free` is larger than any `deficit`, the layout is at fault, not the text.** It is
cured by redistributing widths, not by a small font and not by an ellipsis: 720 free pixels
next to a column cutting 321 is not "a long name", it is width handed out wrong.

The reverse case — a twelve-column table squeezed to mobile width: there widths will no
longer help, the view changes (cards, hiding secondary columns, scrolling the table
itself, not the page).

### 2.5 The data is real, not drawn

A perfect frame is also drawn by a page showing a stub instead of data. The handle's answer
keys against the keys the JS reads:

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
4. What does the block show without data, with one record, with a thousand, on error? The
   empty state is functionality too: it says what to do next, rather than showing
   emptiness.
5. What breaks if the element is removed? **"Nothing" means remove it.**

The round's last check is with someone else's eyes, and a vision model suits it:

```bash
python3 -m clacoto_tools.ai_.vision.ai_vision describe /tmp/ui/after.png \
    "list what actions can be performed on this page and with exactly what"
```

The model's list is matched against the §2.1 roster. Did not find a handle — a user will
not find it either; named an action that does not exist — the element promises not what it
is.

## 3. The rounds after the function

- **Measure:** the base frame, round zero `html_scan`, round two markup numbers, round
  three geometry, round four frame — [frontend check measure](frontend_check_measure.md).
- **Live and acceptance:** the matrix of widths and data, a live page, the model's eyesight,
  the element aspects, the checklist and the rakes — [frontend check live](frontend_check_live.md).

## 4. Example

❌ "The HTML looks right" with no frame and no DOM numbers.
✅ Take the base frame, read `web_probe` rects, count the geometry, then inspect the frame.
