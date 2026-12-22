# The figure's passport — categorical fields instead of pixels

> A figure is matched not by embedding but by passport: a vision model fills a closed
> field dictionary (`body_passport`), several sources are merged by mode, candidates
> from sources are ranked by field matching (`body_compare`, `body_find`) — with
> a "what exactly matched" explanation a person can dispute with their eyes.

Search: figure passport from photos, compare body passports, rank similar figures, describe a body from pictures

## 1. Purpose

Match a figure by a categorical passport filled by a vision model, not by embedding.

## 2. Commands

```bash
PYTHONPATH=. python3 -m clacoto_tools.image_.body_.body_ photo.jpg            # the passport
PYTHONPATH=. python3 -m clacoto_tools.image_.body_.body_compare p1.json p2.json   # match
PYTHONPATH=. python3 -m clacoto_tools.image_.body_.body_find --from-url <source page> photo.jpg
```

## 3. How it works

### 3.1 Why a passport, not a vector

- **A passport never has height.** From one frame, height is always an invented
  quantity: the frame has no scale. All one can honestly state — categorical
  relations (shoulders↔hips, legs↔torso), and only when the frame shows them.
- **Pixel proportions lie harder than the figure itself:** camera tilt, focal
  length, and crop change the "silhouette" more than the real difference between people.
- **Explainability matters more than cosine precision.** "The silhouette matched, the
  fullness is adjacent" a person reads and disputes; cos 0.93 — not.

### 3.2 What lies where

| File | Function | Why |
|------|---------|-------|
| `body_.py` | `body_passport(paths, model_name)` (async; `body_passport_wait` is the sync entry) | photo(s) → JSON passport; frames merge by mode, a field dispute — "not visible" |
| `body_compare.py` | `body_compare(a, b)` | two passports → score 0..1 + a field explanation; adjacent values of an ordered series — half the weight |
| `body_find.py` | `body_find(photos, sources, ...)` | a one-off round: passport → sources (web_insta) → candidate passports → rank; `photos` optional — without source photos there is no passport and no matching, the feed goes as is (`score: None`), the judge is the eyes |

Reliance on the ready: reading a frame — `ai_vision_describe` (data-URI, JPEG),
sources — `web_insta_*` (a polaris dump under a crawler-UA, without a browser).
Qdrant is deliberately not attached: the run is one-off, there is no corpus.

The field dictionaries are English (`hourglass`, `slim`, `not visible`…); the vision
prompt asks for these values verbatim. Passports saved with the old Russian values
still load and compare: `body_compare` maps both sides on read
(`BODY_LEGACY_VALUES` / `body_legacy_normalize` in `body_.py`). The map is value-wise
and keeps the row order, so ordered neighbors keep their half weight; unknown
values pass through untouched.

## 4. Known problems

1. **The model answers in prose, not JSON** — the task demands "JSON ONLY", but
   the ```json faceting and the preamble "Sure, here…" must be trimmed (`_body_json` takes
   the object from the first `{` to the last `}`) and unfamiliar fields dropped silently:
   a model asking for "height_cm" is already asking to invent height.
2. **A portrait frame must not punish a candidate** — a field invisible from one
   side drops out of the matching, its weight is redistributed; otherwise every selfie account
   seems "unlike" by 40% simply from unseen hips.
3. **A source dispute is not an average.** Two photos with different silhouettes give "not visible"
   and an entry in conflicts, not an averaged invention: a silent plausible
   invention costs more than an honest "undetermined".
4. **A frame costs money** (tool/ai_vision.md §3.4): each candidate frame — a separate
   model turn, therefore `body_find` reads in parallel (semaphore) and caps
   the output with `limit`, rather than an endless sweep of the dump.
5. **Instagram links are short-lived and signed by IP/UA** — download and write to file
   at once, reusing the url later is impossible; sha256 dedup of content makes
   a repeated run cheap (what is already downloaded is not re-downloaded).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          36697be7
body          ce347d55
body_compare  e6b1184d
body_find     73d1e56c
-->
