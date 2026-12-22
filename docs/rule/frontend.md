# Frontend Rules — server-side rendering of the admin panel

> Pages are assembled by a template engine on the server, JS is plain files without a build,
> dependencies sit locally. No bundler, no CDN.

Search: server side rendered admin panel, no build step template edit, page structure base template, menu registration map, shared js modules initialization

Acceptance of the finished page — [frontend check](frontend_check.md).

## 1. Why without a build

The admin panel is not a product but a tool. The absence of a build step means: a template
edit is visible after `F5`, and there is no pipeline that can break separately from the
application.

A practical consequence to always remember:

| What changed | Is an app restart needed |
|-------------|----------------------------|
| a template (`.html`) | no |
| statics (`.js`, `.css`) | no, but a browser cache reset is needed |
| server code | **yes** |

"Fixed it, did not apply" is almost always a forgotten restart.

## 2. Page structure

- **a base template** with blocks (`title`, `content`, `styles`, `scripts`) — a page inherits
  it and does not duplicate the boilerplate
- **HTML routes** separate from JSON routes (see [api](api.md))
- a page contains no business logic: it loads data from the API and draws it

## 3. Registration in the menu

If navigation is built from a "URL → section" map, then **a page missing from the map falls
out of the menu or lands in the wrong section**. This is not automation: added a page —
append it to the map. The checklist item below exists exactly because of these rakes.

## 4. Styles

There may be no shared class library — then styles are written **in the page itself**, and
that is a deliberate choice, not a gap: pages are independent, editing one does not break
others. The price — duplication.

Rules, if there is no library:

- do not start an "almost shared" class in one page hoping for reuse
- make shared only the primitives really needed everywhere (layout, table, form), and then —
  as an explicit shared file, not by copying
- fix in project documentation which of the two approaches is adopted

## 5. Dependencies — locally, no CDN

Libraries are laid into the repository's statics. Reasons: work without internet, no external
failure point, no leak of the fact of visiting the admin panel to a third party, version
reproducibility.

## 6. Shared JS modules

Recurring behavior (config loading, time formatting, a fetch wrapper, toasts, confirmations) —
into shared modules, not copy-pasted into each page.

**Initialization is mandatory.** A typical trap: a time-formatting module requires explicit
initialization (load the timezone), and **without it silently shows UTC**. There is no error,
the digits are there, they are wrong. Such modules are documented with a mandatory
initialization call, and a page without it counts as broken.

## 7. New-page checklist

1. The template inherits the base one; its own styles and scripts — in the matching blocks.
2. The HTML route is added to the pages module with a permission check.
3. **The URL is added to the menu map** (otherwise the page will not be in navigation).
4. Data comes from existing APIs; new endpoints — per [api](api.md).
5. The shared modules' initializations were called (timezone, config).
6. Checked under a limited role: elements requiring permissions are hidden **and** forbidden
   on the server (hiding a button is not protection).

## 8. Rakes

1. **A restart forgotten after a server-code edit** — "the changes did not apply"
2. **The page is not in the menu map** — unreachable from navigation
3. **The timezone initialization was not called** — time in UTC without a single console error
4. **Browser cache** — an old JS version, debugging a nonexistent bug
5. **Permissions checked only in the UI** — the endpoint stayed open
6. **A library from a CDN** — the admin panel does not work without internet and depends on
   someone else's host

## 9. Example

❌ A React bundle and a CDN script tag in the admin panel.
✅ A server-rendered template, plain local JS files, no build step.
