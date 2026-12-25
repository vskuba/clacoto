# CSS check — whether the style reaches the browser whole

> Finds the breakages after which the browser silently drops CSS rules: an unclosed comment, a stray
> `*/`, a missing `{` or an extra `}`. CSS reports nothing when it discards a rule.

Search: unclosed css comment, css braces balance, css rule silently dropped, css syntax check before commit

## 1. Purpose

CSS has no exceptions: the browser's parser throws away what it did not understand and continues without
a console error, a journal line or a devtools line — the rule simply did not apply. This tool looks for
the breakages that make rules disappear. Its
neighbor `clacoto-tools` `js_check` answers the same question for JS; JS at least dies with a
`SyntaxError` in the console, while CSS reports itself by nothing.

A comment that ran past `/* … */` by one line made the parser swallow `.data-page { width: 100%;
padding: 24px 20px; }` whole. The page stood wider than the screen, and `getComputedStyle` reported
`padding: 0px` although `24px 20px` was explicitly set; the cause was looked for in the frame's
container for a week.

## 2. Commands

```bash
python3 -m clacoto_tools.css_.css_check path/to/file.css
python3 -m clacoto_tools.css_.css_check path/to/directory
python3 -m clacoto_tools.css_.css_check path/to/directory --pattern '*.css'
```

`css_check(path) -> dict` returns `{'intact', 'what', 'where', 'chunk', 'rules'}`; for an intact file
`what`, `where` and `chunk` are empty. `css_check_tree(root, pattern='*.css') -> list` returns broken
files only (empty means all are intact). `rules` is how many blocks were parsed: a file can look
intact and nearly empty, so a sudden halving points at whatever assembles the file.

## 3. How it works

| Finding | What happens in the browser |
|---|---|
| a comment not closed | the whole file tail is eaten |
| `*/` without a start | the comment tail is read as code and the next rule is thrown out |
| a `{` not closed | the file tail becomes the block body |
| an extra `}` | a block closes twice and later parsing shifts |

Strings and comments are parsed in one pass, not one after the other: `content: "/*"` is a valid string
and `/* "unclosed quote */` is a valid comment. Parsing two passes makes each lie inside the other's
input. The check order inside the pass is not permutable: the comment is stronger than the string
(`/* " */` is a comment), and the string is stronger than brackets (`content: "}"` does not close the
block). The same rakes are described for `sql_split` in `clacoto-tools/docs/tool/sql_split.md`.

An unclosed string is deliberately not a file breakage: the browser reads it to the end of the line and
throws out one rule, not the whole tail. Declaring the file broken would give a false alarm on an intact
sheet; `_css_string_end` exits on `\n` too. A `url(...)` token is skipped whole, so comment markers or
quotes inside it are address text, not CSS syntax.

This is not a linter: it says nothing about unknown properties, order or vendor prefixes. Stylelint
covers those and needs node and a config; this check has one worry and zero dependencies.

## 4. Known problems

- **The check does not replace the frame.** It answers "did the file arrive", not "did the human see the
  right thing". Intact CSS with a wrong width stays intact CSS; that is caught by a page snapshot
  (`clacoto-tools/docs/tool/web_shot.md`, `clacoto-tools/docs/tool/uvicorn_mirror.md`) and a
  `getComputedStyle` measurement.
- **Minified CSS gives a useless chunk.** The whole sheet lies on one line and the output is cut at
  `CSS_CHECK_CHUNK` characters.
- **An unclosed string is not reported as a file breakage** by design; check the computed style when a
  single rule has no effect.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          29f5e0c7
css_check     d00c48c9  unverified
-->
