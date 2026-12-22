# page_wire — check that a page exists in route, template and navigation

> A new page is wired in three places: a route in the router, a template file and an entry in the navigation. A forgotten place is silent; `page_wire` reports the hole per page.

Search: check route template and navigation for a page, forgotten menu entry for a page, every route has a template, new page wiring check

## 1. Purpose

`page_wire_check` reads router files, extracts each route's URL and template literal, and checks whether the template file exists and whether the URL appears in the navigation file. It returns `[{'url', 'template', 'file', 'nav'}]`; the CLI prints a check mark per page and a hole wherever a boolean is false.

Use it when adding a page or after moving a template. It is project-agnostic: pass the router, template directory and navigation file.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.page_.page_wire app/routers --templates app/templates --nav app/templates/header.html
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.page_.page_wire app/main.py,app/admin.py --templates app/templates --nav app/templates/header.html
```

The positional `routers` is a file or directory, or a comma-separated list; `--templates` is the template directory (default `templates`); `--nav` is the navigation file. From Python, `page_wire_check(routers, template_dir, nav_file)` returns the rows.

## 3. How it works

For each route decorator (`get`, `post`, `put`, `delete`) the parser takes the URL and the `.html` template literal from the function body — the first such literal, so a body that mentions two templates is judged by the first. The boundary is the next route decorator, not a character window: a long docstring does not drop a route, and a module-level literal after the last route is not paired with it. The template check is a file existence test under the template directory; the navigation check looks for the URL as a quoted literal in the navigation file.

A route with no template literal gets no row: it may be an API route, not a page. The CLI prints `template=✓` or `template=NO`, and the same for `nav`, with a leading check or cross per page. A hole never sets a non-zero exit code — the mark is the verdict; only a broken call exits with a message (`error: …`, code 1), which is what a missing `--nav` file is.

## 4. Known problems

- **A computed template path is not matched.** The parser wants a literal ending in `.html`; a helper that builds the name dynamically is invisible.
- **A dynamic navigation entry is not matched.** The URL must appear as a quoted literal in the navigation file.
- **The navigation test is a substring search.** A URL inside a commented-out menu line, or inside any other quoted string of that file, reads as an entry that exists.
- **An API route without a template is skipped.** That is intentional, but it means a page route whose template literal is missing is also invisible.
- **A template can exist under a different name.** The check tests the literal, not a human alias.
- **A wrong routers path is silent.** A file or directory that does not exist simply gives no rows and exit 0, while a missing `--nav` file stops the run with an error.
- **The check is static.** It does not render the page or click the menu; use `web_drive` for a live check.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0259a01c
page_wire     db5fb669
-->
