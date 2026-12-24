# browser_file — upload into a form field and take a download back

> A browser cannot click a native file picker. `browser_file` slips a file into the page's file input and captures the file a click downloads, both on the browser container's file system.

Search: upload a file into a browser form, download a file from a page, handle file input in playwright, browser file transfer container path

## 1. Purpose

`browser_file` handles the two file edges of a page: `browser_file_upload` puts one or more files into an `input[type=file]` (or clicks a button that opens the picker) and `browser_file_download` clicks a download trigger and saves the resulting file. Both paths refer to files inside the browser container, not on the person's machine.

Use it when a scenario must attach a photo or a document, or when a click exports a report.

## 2. Commands

```python
from clacoto_tools.browser.browser_file import browser_file_upload, browser_file_download

uploaded = await browser_file_upload(page, 'input[type=file]', '/tmp/photo.jpg')
downloaded = await browser_file_download(page, '#export', timeout_ms=60000,
                                         directory='/tmp/browser_download')
```

`paths` may be a comma-separated list, up to 10 files at a time; `timeout_ms` bounds the element and the download — 10 s for the upload and 60 s for the download by default; `directory` is where the downloaded file lands.

## 3. How it works

Upload first tries to assign the file directly to a real `input[type=file]`. If the element is a button or a hidden input created on click, it clicks and catches the file chooser with Playwright's `expect_file_chooser`. It checks that the file exists on the container before touching the page: a missing file raises `FileNotFoundError`, an empty path list raises `ValueError`, and a list of more than ten raises `ValueError` too. Download waits for the download event, takes the file and sanitizes the name the site supplied: directories are dropped, only letters, digits and `.-_` survive, and the result is capped at 100 characters; a download that never starts raises `TimeoutError`.

The default download directory is `BROWSER_DOWNLOAD_DIR` (usually `/tmp/browser_download`). The saved file is named with a unix-time prefix, `1730000000_report.csv`, and the answer's `suggested` carries the site's original name. The module is called from a scenario or from a script with a live page.

## 4. Known problems

- **The path is inside the browser container.** `/tmp/photo.jpg` is not the caller's `/tmp/photo.jpg`; mount the file or download it first.
- **The downloaded name comes from the site.** It is sanitized, but the extension may still be unexpected; check the returned path, not the name you hoped for.
- **A download may start after a server-side delay.** The default wait is sixty seconds; a report generated on demand needs it.
- **Several files are comma-separated.** A comma in a path is not supported; upload one file or use a path without commas.
- **An upload button may open a picker, not be an input.** The module tries both paths, but a custom widget that never uses an `input` cannot be driven.
- **The file chooser may be blocked by a dialog.** Close a cookie or consent dialog before uploading.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          90248707
browser_file  cb7e8409
-->
