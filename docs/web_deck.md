# A deck whole: every slide in a frame, nothing cut off in a frame

> Seven slides by eye is "the first looks fine". A table on the second is
> longer than the viewport by eighty pixels without a single error in the console, and
> a "further" button after an edit keeps silent seven times in a row. A `web_deck_check` walks
> the whole deck itself: navigation, geometry, a frame — per slide, and says where exactly
> to blow. The tool is `.clacoto/core/web_/web_deck.py`, the CLI:
> `python3 -m web_.web_deck file.html`.

## 1. Now

```bash
PYTHONPATH=. python3 -m web_.web_deck .claude/docs/shop_network_map.html
#   слайд 1: ок виден=1                      ("slide 1: ok visible=1")
#   слайд 2: 🔴 виден=2 вылезает на 180px вниз, 0px вбок   ("visible=2 sticks out 180px down, 0px sideways")
#   …
#   7 слайд(ов), кадры: /tmp/deck_…          ("7 slide(s), frames: /tmp/deck_…")
```

the rc — the number of problem slides (0 — the deck is accepted), PNG frames — one per slide,
in a directory, the path in the output. The viewport by default is 1280×720 (`--size`), without frames
— `--no-shots` (then faster).

## 2. What a slide's line is about

* `виден=N` ("visible=N") — which slide really opened after the navigation; a different number —
  the navigation is broken (a click branch), or the deck walks by a hash (the branch is not it).
* `вылезает на Npx вниз` ("sticks out Npx down") — the bottom drawn edge of the leaves against the viewport.
* `бок дока раздут, рисунка там нет` ("the doc's side is swollen, there is no picture there") — a `scrollHeight` bigger than a frame, and there is
  nothing to draw there: a phantom box (a leftover of an `svg height:auto`), not a layout defect.

## Pitfalls

1. **the navigation is searched by two conventions**: a global `show(k)`, otherwise clicks on
   a `<body>`. A deck with a hash-navigation will get into the click branch and show the wrong slide —
   an edit on its own side: give the deck a `show(k)` or edit the call.
2. **a verdict by the bottom edge of the leaves, not by the document**: empty boxes swell a
   `scrollHeight` by hundreds of px without adding a single pixel into a frame; by a document
   such slides forever "climb". A `phantom` tells them apart honestly.
3. **the console and the networks — are not here**: they go to a `web_drive`; here are the geometry and a frame,
   "visually clean" is still decided by a human (or an `image_*` comparison).
