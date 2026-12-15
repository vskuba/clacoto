# html_translate — translating an HTML report with a local model, section by section

> Translate html report to russian / html translation with local llm: a report
> lives with `<code>`, JSON, URLs, uuids and product names — ordinary machine
> translation breaks them together with the markup; here a local model translates
> piece by piece, and after each piece the tag multiset and the `<img>` count are
> matched against the original.

## 1. Order of work

`html_translate(src, out, lang='ru')` — the file arrived, the file is translated (by default
next to it, `<name>.<lang>.html`). Inside — `html_translate_html`: the head with styles
and everything after `</body>` do not participate at all, `<body>` is cut by `re.split` before each
`<h2>` (a section = a piece = a request), each piece goes to the model
(`html_translate_local`: material via stdin, instruction as an argument,
`-s system -t 6000 --timeout 600`), and after the answer it is checked by markup.
The `lang` attribute of `<html>` is set to the target language. The translator is replaced
by the `call(text, system)` argument — the tests live without the binary.

## 2. Text guard

The system prompt forbids touching tags, attributes, `<code>`, JSON, URLs, uuids,
numbers, currency codes, field names, commit hashes and the words PASS / FAIL; outward —
only the piece's HTML, the code fencing is removed. The `--glossary terms.txt` dictionary
(a JSON object or line by line `term = translation`) sets fixed
correspondences, `--keep HeroPayments` — words that must not be translated.

## 3. Matching after each piece

If the tag multiset does not match (opening and closing counted separately)
or the `<img>` count — the piece is requested again; if it does not match even then —
RuntimeError with a list of differences. A silently mistranslated report is worse than a crashed one:
a lost `</ul>` in the middle of a report is not found by eye.

## 4. Rakes

- ⚠ Cut by `(?=<h2[\s>])`, not by `<h2>`: a heading with a class
  (`<h2 class=…>`) would otherwise leave whole into the previous piece, and the section
  boundary is lost.
- ⚠ An edit silently breaks Cyrillic with letters from Latin — before committing
  run `python3 -m clacoto.tool_.tool_typo`; the prompt is English-Russian, alphabet mixing here
  is cheaper than it seems.
- ⚠ The local model is slow: a piece may think for minutes, `--timeout 600` is set
  for that; the binary is picked by `ai_local_bin()` from `~/.claude/bin`, outward — `LLM_LOCAL_BIN`.
- ⚠ `src` is a hint, not a check: the model sees the piece's text but does not know
  where it was translated from; languages mixed in the source it will translate as is —
  that is fixing the source, not the prompt.