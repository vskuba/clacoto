# web_deck — check every slide of a deck

> A deck that looks fine on the first slide can spill a table on the second without a console error. `web_deck` walks the whole deck: navigation, geometry, a frame per slide and a verdict per slide.

Search: check every slide of an html deck, deck slide overflow check, screenshot each slide of a deck, slide deck acceptance

## 1. Purpose

`web_deck_check` opens a deck HTML file, walks every slide, measures whether the content fits the viewport and takes a frame. It reports `visible=N`, spills in pixels and a phantom-box note, with one line per slide. The exit code is the number of problem slides; zero means accepted.

Use it after editing a deck or before presenting it. It checks geometry and frames, not console or network; those belong to `web_drive`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_deck ./deck.html
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_deck ./deck.html --size 1280,720 --out /tmp/deck
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_deck ./deck.html --no-shots
```

`--size W,H` sets the viewport (default 1280×720); `--out DIR` is the frame directory (it must
exist — Chrome writes into it directly, and a missing one makes every slide an error); `--no-shots`
skips the PNGs. From Python, `web_deck_check(deck, size, shots, out_dir, chrome)` returns the
per-slide verdict: `{'ok', 'deck', 'slides', 'size', 'out', 'rows'}`, each row with `k`,
`visible`, `fits`, `content_bottom`, `overflow` (`down`/`right`), `phantom`, `shot` and `error`.
Frames are named `slide-NN.png` (1-based) in the output directory.

## 3. How it works

The checker opens the deck, finds navigation through a global `show(k)` or, if absent, clicks on the body to advance. It measures the drawn bottom edge of the leaves against the viewport and distinguishes a real spill from a phantom box: a `scrollHeight` larger than the frame with nothing drawn there (a leftover of `svg height:auto`). A frame per slide goes to the output directory; the printed line names the slide and the problem. `fits` allows two pixels of slack on the bottom and on the right.

## 4. Known problems

- **A hash-navigated deck takes the click branch.** Without `show(k)`, the checker clicks the body and may show the wrong slide; add `show(k)` or adapt the call.
- **A phantom box is not a layout defect.** Read the `phantom` note; do not cut content that is not drawn.
- **Console and network errors are not checked.** Use `web_drive` for those; a clean geometry run is not a clean page.
- **A visual verdict is still human.** The frame is evidence; a color, seam or contrast judgment is not made by this tool.
- **A deck that blocks body clicks cannot be walked.** The checker relies on the deck's navigation contract.
- **A deck that re-opens slide 1 on `DOMContentLoaded` resets the walk.** The navigation runs, then the handler puts slide 1 back; every row reads `visible=1`.
- **The default viewport may not be the presentation viewport.** Pass `--size` to match the screen.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c8e7ebb5
web_deck      0c3b95b5
-->
