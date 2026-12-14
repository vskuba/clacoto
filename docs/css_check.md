# CSS check — whether the style reaches the browser in full

> CSS has no exceptions. A broken file does not fall: the browser's parser throws
> away what it did not understand and goes on. No console error, no journal entry, no
> line in devtools — the rule simply did not apply. This module looks for exactly those
> breakages after which rules get lost.

## 1. Why a separate tool

The neighbor — `js_check` (`js_check.md`): that one is about the browser's parse of JS, this one about
the browser's parse of CSS. The need is the same and for the same reason — **silent loss**.
The difference is that JS at least dies with a `SyntaxError` in the console, while CSS reports
itself by nothing.

The measured case the module was written for. A comment's text went beyond `/* … */` by one line:

```css
   an edit in it changes every panel of the ecosystem. */
   ⚠ There is no width ceiling: the city grid picks up columns on the spot. */
.data-page { width: 100%; padding: 24px 20px; }
```

The parser swallowed `.data-page` whole. The page stood wider than the screen and without
scrolling, `getComputedStyle` showed `padding: 0px` with `24px 20px` explicitly set —
and for a week they looked in the wrong place, in the frame's container.

## 2. What is searched for

| Find | How it ends in the browser |
|---------|--------------------------|
| a comment not closed | the whole file tail is eaten |
| `*/` without a start | the comment tail is read as code, the next rule is thrown out |
| a `{` not closed | the file tail is taken as the block's body |
| an extra `}` | a block closed twice, further parsing runs shifted |

⚠ **This is not a linter.** Nothing here about unknown properties, order, or vendor
prefixes — stylelint exists for those, and it requires node and a config. Here: one worry, zero dependencies.

## 3. How to call

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto.css_.css_check <file>.css
PYTHONPATH=.clacoto/core python3 -m clacoto.css_.css_check <directory>            # tree walk
PYTHONPATH=.clacoto/core python3 -m clacoto.css_.css_check <directory> --pattern '*.css'
```

| Function | Contract |
|---------|----------|
| `css_check(path) -> dict` | `{'intact', 'what', 'where', 'chunk', 'rules'}`; for an intact file `what`/`where`/`chunk` are empty |
| `css_check_tree(root, pattern='*.css') -> list` | answers **for broken files only**; empty — all are intact |

⚠ `rules` — how many blocks were parsed. More useful than it seems: a file can be
"intact" and nearly empty, and if the rules suddenly halved, look in what assembles
it, not in the file itself.

## 4. ⚠⚠ Strings and comments are parsed in one pass

Not one after the other: `content: "/*"` is a valid string, and `/* "unclosed quote */`
is a valid comment. Parse them in two passes, and each lies at the other's input.
The same rakes are described for `sql_split` (`sql_split.md`) — there a copy that could not
handle comments diverged from the one that could, across 136 migration files of 232.

Hence also the order of checks inside the pass, and it is not permutable:
the comment is stronger than the string (`/* " */` — a comment), the string is stronger than
brackets (`content: "}"` does not close the bracket).

## 5. What the module deliberately does not do

**An unclosed string is not counted as a file breakage.** The browser reads it to the end of the
line and throws out one rule, not everything else; had we declared the whole tail broken,
one forgotten quote would give a false alarm on an intact file. That is why `_css_string_end`
exits on `\n` too.

## 6. Rakes

⚠ **The check does not replace the frame.** It answers "did the file arrive", not
"did the human see the right thing". Intact CSS with a wrong width stays intact CSS — that is
caught by a page snapshot (`web_shot.md`, `uvicorn_mirror`) and a
`getComputedStyle` measurement, not here.

⚠ Minified CSS is checked the same way, but its `chunk` is useless: the whole
sheet lies on one line, and the output is cut at `CSS_CHECK_CHUNK` characters.