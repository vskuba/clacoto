# Frontend Check Live — matrix, live page, eyesight, aspects, checklist

> A page is checked over three widths and data states, a live page is driven rather than
> shot, a vision model is the last judge and not a measuring instrument, and a finished
> element passes an open list of aspects before it is called done.

Search: three widths and data that break layout, check a live page with click, vision model as last judge, element acceptance aspects, checklist before frontend done

## 1. The matrix: three widths and data that break layout

A page is checked not once but over combinations — a combination costs one command:

- **widths**: narrow mobile (`360,800`), tablet (`768,1024`), wide (`1440,900`). Layout
  assembled at one width breaks at the other two — that is not a "rare case", that is the
  norm for a generated grid. Narrow is checked by **frame and pixel measurements**
  (`image_scan`, `image_layout`): the probe's numbers lie there — see the 500 px ceiling in
  [frontend check measure](frontend_check_measure.md) §3.
- **data**: empty, one record, many records, a very long line without spaces, a missing
  image, the error and loading states. How a state is supplied depends on who measures: for
  the frame (`web_shot`) — `--inject-js`, a script before `</body>`: a class, an attribute,
  an open popup; for numbers (`web_probe`) — `--seed-js`, seeding `localStorage` in
  `<head>`, before the page's scripts. The frame of a state the page reads at start is taken
  from a seed page (`pdf_seed_page(name, storage)` — writes the storage and navigates to
  the page) or by a `web_drive` run. The two slots and their order —
  [web shot](../../clacoto-tools/docs/tool/web_shot.md) §3 and
  [web probe](../../clacoto-tools/docs/tool/web_probe.md).
- **theme**: if there is a dark one — a separate run, not "the same spacings there".

The frames are gathered into one sheet for a human eye:

```bash
python3 -m clacoto_tools.image_.image_frames grid /tmp/ui/w360.png /tmp/ui/w768.png /tmp/ui/w1440.png \
    --out /tmp/ui/sheet.png --cols 3 --scale 0.5
```

## 2. A live page: the shot does not answer for dynamics

Under `virtual-time-budget` asynchronous chains never land: `FileReader` and `Image.onload`
never fire ([web shot](../../clacoto-tools/docs/tool/web_shot.md), rake 5). Therefore:

| What is checked | By what |
|-----------------|-----|
| markup and geometry at rest | `web_shot`, `web_probe` |
| behavior: click, feeding a file, asynchronous extra loading, console | `web_drive` (CDP, `--shot` gives a frame after the run) |
| an inline script's logic without a browser | `web_unit` (exit code 1 — there are failures) |
| a page behind a login form, a long session | `clacoto_tools.browser` — [browser page](../../clacoto-tools/docs/tool/browser_page.md) |
| a panel page that is not a separate file | `uvicorn_mirror` — [uvicorn mirror](../../clacoto-tools/docs/tool/uvicorn_mirror.md) |

The console is always read: `web_drive` collects `console`, exceptions, and
`Log.entryAdded`. A red error in the console with an outwardly intact page means some
handlers never attached — a frame will not show that.

## 3. The model's eyesight — the last judge

`ai.vision.ai_vision describe` answers what numbers do not catch: "the hierarchy is
broken", "the button does not look like a button", "the blocks do not group" — and the
"what can be done here and with what" question from
[frontend check](frontend_check.md) §2.6. And it does not answer "how many pixels" — in
coordinates and small details a vision model confidently lies
([ai vision](../../clacoto-tools/docs/tool/ai_vision.md)). The order: first the measure
page §§3–5, then the glance, and every claim of the model about size or position is
rechecked with a probe.

## 4. An element's acceptance — by aspects, not by eyes

A finished element is accepted not by a "looks like it works" glance but by a list of
aspects. The list is open — the table below is starting points, not an enumeration; every
aspect is measured by the rounds of the measure page: the answer is a number or a frame,
not an opinion. Aspects are applied even when they are silent: the goal is to foresee what
could be wrong, not to wait for someone else to see it.

| Aspect | What it digs out | Measured by |
|--------|----------------|------------|
| why it is and is it needed | a block replaced by another is not worth a single edit: first the purpose, out loud, before code | an answer in words; the roster [frontend check](frontend_check.md) §2.1, the questions §2.6 |
| does it work | a press gives a measurable effect (hidden, a counter, a node count), not only existence | a click via `web_drive` → `web_probe` before and after |
| does it sit there | flow order, neighboring blocks, sticky headers; a handle — its object ([frontend check](frontend_check.md) §2.2) | rects: coordinates against the expected zone |
| does it reach the eyes | reachable by scroll, intact without clipping, no `undefined` in captions | scroll to it and remeasure the rect; the frame ([frontend check measure](frontend_check_measure.md) §1, §5) |
| how the twins live | the same widget in other places and page states | a run over all selector matches, not one |
| is the surroundings the same | one thing broke — common code: who else reads this name | `code_impact` by name/class |

Do not mix up the order: "why" before everything — an unnecessary block is not worth any
subsequent check; "works" before "sits there" — a thing fixed in the wrong place is not
needed in your own; the twins and neighbors last, and all found ones are fixed at once —
under-treated copies live on to the next edit.

The probe checks itself before the verdict: a zero from a dead selector is indistinguishable
from a broken element. First make sure the selector picks nodes and that there are as many
of them as records in the data; then — that the zero is real.

## 5. Checklist before "done"

1. The "object → action → handle" roster is balanced over the finished frame: neither an
   action without a handle nor a handle without an action, a bulk action has a way to
   select ([frontend check](frontend_check.md) §2.1, §2.2).
2. The view answers to what is done with the data; the empty state says what to do next
   ([frontend check](frontend_check.md) §2.3, §2.6).
3. Free area does not neighbor a cut column: `free` is not larger than the deficit
   ([frontend check](frontend_check.md) §2.4).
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
14. Every edited element passed the §4 aspects — over all of its instances, not one.

An item nothing can close is named out loud: "did not check contrast", rather than
silently skipped.

## 6. Rakes

1. **"Checked in my head"** — nobody saw the render; the most frequent way to hand over a
   crooked page, and the only one that leaves no traces.
2. **The block is there, the handles are not** — the data is shown, but there is nothing to
   do with it: the function stayed in the task. Sought by the roster
   ([frontend check](frontend_check.md) §2.1), not by a glance.
3. **The handle is not at its object** — a button at the form's bottom acts on a card in
   the middle of the list; the user does not link them, and having linked them — presses
   the wrong one.
4. **Empty next to squeezed** — half the width is free, a column cuts the text: the layout
   handed the width to the wrong one, and an ellipsis does not cure it
   ([frontend check](frontend_check.md) §2.4).
5. **A frame only at the end** — unclear which of the edits broke the neighboring block; a
   rollback turns into a separate investigation.
6. **One width** — a grid assembled on the wide one gives a horizontal scrollbar on mobile;
   in the wide frame this is invisible.
7. **A probe at mobile width** — `web_probe`/`web_drive` raise the window to 500 px and give
   numbers from it: the requested 390 arrive as 500, silently and plausibly. `web_shot`
   meanwhile lays honest 390 — the frame and the probe at a narrow width diverge, and the
   frame is right.
8. **The scrollbar and the middle of an animation** — the viewport "slides" by 15 px, and a
   translucent layer lies with tone 233 instead of 255: `--hide-scrollbars` is built in,
   `--budget` is set deliberately ([web shot](../../clacoto-tools/docs/tool/web_shot.md),
   §2 and §4).
9. **`file://` without assets** — the page shot without pictures and fonts, the line metrics
   are wrong; local HTML is served by serving, it is built in.
10. **A probe instead of a shot and a shot instead of a probe** — the DOM knows nothing of
    tone and seams, pixels know nothing of `scrollWidth`; both rounds are needed.
11. **Virtual time ate the asynchrony** — an empty widget in a frame means not "broken" but
    "`web_shot` did not wait"; check with `web_drive`.
12. **Measuring by the mean color** — the background is measured by the mode; the mean is
    dragged by cards and text
    ([image tooling](../../clacoto-tools/docs/tool/image_tooling.md), §3.1).
13. **A vision model as a measuring instrument** — "the button is about centered" comes from
    it confidently and wrongly; numbers are taken by probe.
14. **The frames stayed in the repository** — proof for an hour turns into garbage forever;
    frames' place is a temporary directory.
15. **A zero from a dead selector** — a stale id gives "the element does not work" on a
    working element; the probe's output is right exactly as far as its selector is alive
    (§4).
16. **Fixed one instance** — the same class lives in N places, under-treated copies live on
    to the next edit; hence the "twins" and "surroundings" aspects (§4).

## 7. Why

A single width hides clipping and a single state hides empty-data defects; the matrix and a live drive show the page a user gets.

## 8. Example

❌ One 1440px shot of the populated page only.
✅ Check three widths with empty, one-record and many-record data; drive the live page and read the console.
