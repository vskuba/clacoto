# web_hackmd — save a whole HackMD book as markdown

> A HackMD book page gives only its table of contents. `web_hackmd` walks the contents, downloads every note's markdown, and writes the notes plus `index.md` and `all.md`.

Search: save a hackmd book as markdown, download hackmd notes, export hackmd book to files, hackmd table of contents

## 1. Purpose

`web_hackmd` turns a HackMD book (`https://hackmd.io/@user/bookname`) into a directory: one `NN-<slug>.md` per note, `index.md` with local links and `all.md` with everything on one sheet. `web_hackmd_toc` returns the contents markup as note ids and titles.

Use it to archive a book or feed its text to a model. It uses HTTP and markdown downloads, not a browser.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_hackmd https://hackmd.io/@user/bookname --out /tmp/book
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_hackmd https://hackmd.io/@user/bookname --out /tmp/book --delay 1.5
```

`--out` is the destination directory; `--delay` is the pause between notes (0.5 s by default).
The exit code is 1 when at least one note was not downloaded. `web_hackmd_toc(md, host)` returns
the parsed table of contents as `{'title', 'note_id'}` rows; `web_hackmd_book(url, out_dir,
delay, timeout)` does the download.

## 3. How it works

The book page's contents are themselves a note: the page is HTML, while the same address with `/download` returns markdown. The parser handles three link shapes: a relative note id, a relative id with an anchor (the anchor is a spot inside the note, not another note) and a full address with an encoded id (`%2F` becomes `/`). A note id must be at least 16 base64-like characters; fenced code in the contents is not parsed. A note that appears several times in the contents is downloaded once; all links in `index.md` point to the same file.

Any `4xx` except 429 is final (a 404 is not cured by repeating); a network error, 429 or 5xx is retried up to 4 attempts with a growing pause. Each note is written with a numbered prefix (`NN-`) and a latin slug (up to 48 characters, the note id when the title yields none), and `all.md` concatenates them in contents order under a `# title` header with the source download address. A note that did not download keeps an empty `path` in the result instead of failing the book.

## 4. Known problems

- **A private book needs a login.** The downloader uses the public `/download` address; a restricted book answers a login page.
- **A deleted note stays deleted.** A 404 is not retried; the contents may still list it.
- **Rate limiting slows a large book.** Use `--delay`; the retry covers a transient 429, not a sustained block.
- **The contents order is the book order.** Notes are numbered by that order, not by title; a reorder changes the prefixes.
- **An anchor is not a separate note.** It is kept as a spot inside the note; do not expect a file per heading.
- **The output is markdown, not the rendered page.** A HackMD plugin or a diagram rendered on the site may not survive the export.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          dea98b30
web_hackmd    4659c8f2
-->
