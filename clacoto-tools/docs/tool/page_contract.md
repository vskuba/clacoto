# page_contract — check the keys a page reads against the router's answer

> A field can stay in the response with nobody reading it, or the JS can read a key the server stopped sending. `page_contract` compares the literal keys on both sides and names the dead fields and the unfetched ones.

Search: compare router response keys with js, dead response fields, js reads a missing key, handler and page contract

## 1. Purpose

`page_contract` compares string literals: the keys the router puts into response dicts and the keys its JavaScript reads (`r['key']`). It returns `only_server` (returned and never read), `only_js` (read but not returned) and `both` (the matched count), each key with file and line places. The CLI prints the two gaps and exits with the gap count.

Use it after adding, moving or removing a field. It reads text, not types; a computed key or a helper alias is outside the check.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.page_.page_contract --router app/routes.py --js static/app.js
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.page_.page_contract --router routes/*.py --js static/*.js
```

`--router` and `--js` each accept one or more files. `--both` prints the matched keys too (sorted, first three places on each side); without it only the two gaps are printed. From Python, `page_contract(router, js)` returns the dict.

## 3. How it works

The router side matches a quoted key followed by `:` or by `] =` (a dict literal or an assignment). The JS side matches a quoted key inside square brackets. A key present on both sides counts in `both`; a key only on the server is a dead contract; a key only in JS is either moved or read from a different router. Several router or JS files are merged, and the location keeps the file name and line.

The comparison is textual on purpose: it catches the literals both layers are written with, not a dynamic property or a value shape. A route that reads a key from the request is not a response key and is ignored. A key used in several files is one entry with several places, of which the printout shows the first three.

## 4. Known problems

- **A computed key is invisible.** `r[prefix + 'name']` is not a literal; the tool cannot see it.
- **A dotted read is not a read.** `data.total` never matches — only the bracket form counts, so a page written in dot style reports every server key as dead.
- **A key can be shared by two routes.** A match does not prove the same endpoint; check the file and line.
- **A dead server key is not always a bug.** A field kept for an older client still shows as `only_server`; the tool names it, the owner decides.
- **A JS read in a different router shows as `only_js`.** Point `--js` at the page that calls the checked router.
- **The check is text, not a type or a shape.** A key with the wrong value type still matches.
- **The exit code is the gap count capped at 125.** Use it as a check, but read the lines for the places.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          65615e46
page_contract dbb11ac9
-->
