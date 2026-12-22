# Browser probe — page reconnaissance for a scenario

> A scenario is written from the live page, not from a guess from its HTML. The quick
> order form lies in a modal that is not in the source code at all: it arrives
> with a separate request after a click.

## 1. Why

It answers the question "**what to call this by in the scenario**": the element's role, its label and a
ready selector. The page text (`read`) answers a different question — "what
a human sees" — and is useless for a scenario.

```python
from browser_.browser_probe import browser_probe_page

got = await browser_probe_page(
    'https://shop.example/product/',
    steps=[{'action': 'click', 'selector': '.btn-fastorder'},
           {'action': 'wait_ms', 'value': '3000'}],
    selector='#modal-quickorder')

# [{'role': 'textbox', 'name': 'Your name', 'selector': '#contact-name'}, …]
```

## 2. ⚠⚠ `selector` is not a convenience, but a necessity

A snapshot of a shop page **gets cut** by the container at around the sixtieth
element. Without a root, menus and the footer land in the answer, and the form in the modal — does not:
the steps worked, the modal opened, but the reconnaissance showed the navigation. It looks
like "the tool does not see the form", although it sees it exactly the same as everything
else — just not this far.

The root is taken from the modal's markup (`#modal-quickorder`, `.popup`, `form`).

## 3. ⚠ Steps are part of the question

Half of the forms do not exist before a click. Therefore `steps` are executed **before**
the snapshot and in the same session: a modal opened by a step must still be
on screen by the time of the snapshot.

⚠ Navigation to the page is added on its own — the function received an address, so it also
opens it. The first version waited for `goto` from the caller and fell with "Locator.click:
Timeout" on an empty tab; it looked like a wrong selector.

## 4. ⚠ Roles, not tags

`<div contenteditable>` is also an input field, an `<a>` with a handler is also a button.
The accessibility snapshot sees them as a human and a screen reader see them;
parsing by tag names gets this wrong regularly.

## 5. The refusal comes as a field

`error` in the response, not an exception: the reconnaissance is called from the panel's page, and a foreign
site is not obliged to answer. Dropping on this the handle means showing a human
a five-hundred instead of "the site did not answer".

## 6. It closes the session itself

Via `browser_session_close`. A thrown-away session is a Chromium tab until
the container restarts; two dozen of them eat its memory, and it looks
like "the browser suddenly became slow".