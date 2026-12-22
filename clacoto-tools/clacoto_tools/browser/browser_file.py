"""Files: slip your own into a form field and take the downloaded one back.

Search: upload into a form field and take the download back, browser file transfer, files in and out of the page
Documentation: browser_file

Without it a scenario hits a wall at the most ordinary place: upload a photo to
a profile, attach a document, download an export. You can't click `<input type="file">` —
the browser would open a system file picker, which the container has neither
nor anyone to drive.

Both sides work with **the file system of the container where the browser lives**, and
that is the main thing to know about them. The path `/app/data/photo.jpg` in a scenario step
is a path inside the browser container, not on a person's machine and not on that
server the request came from. A file gets there via a shared volume or the very same
download.

⚠ **The downloaded file's name arrives from the site, i.e. from a stranger.** It passes through
`_safe_name`: directories are dropped whole, and of the remainder only letters,
digits and three signs survive. Otherwise `../../app/main.py` in a `Content-Disposition`
header would be written over our own code — one line of code of difference, system-wide
consequences.
"""

import os
import re
import time

from clacoto_tools.config_.config_ import config_get
from clacoto_tools.logging_.logging_ import logger_info

# Where downloads land. Its own folder, not the system `/tmp`: files live between
# scenario steps, and a system-dir cleaner would sweep them out from under our feet.
BROWSER_FILE_DIR = config_get('BROWSER_DOWNLOAD_DIR', '/tmp/browser_download')

# How many files we take per upload. A `multiple` field happens, but nobody loads
# loaded by the dozens, and the path list arrives as a comma-separated string — a typo in
# it must not turn into a hundred disk accesses.
BROWSER_FILE_UPLOAD_LIMIT = 10

# How long we wait for a download to start. The "Export" button makes the server compute a report, and
# half a minute here is not margin but the normal time of such an answer.
BROWSER_FILE_DOWNLOAD_TIMEOUT_MS = 60000

# What we replace everything that must not be in a file name with. `\w` with the Unicode flag:
# sites hand out files named in their own language ("отчёт.pdf"), and normalizing those to
# `_______.pdf` would mean losing the one thing that tells these files apart.
BROWSER_FILE_NAME_RE = re.compile(r'[^\w.-]+', re.UNICODE)

BROWSER_FILE_NAME_LIMIT = 100


async def browser_file_upload(page, selector: str, paths: str,
                              timeout_ms: int = 10000) -> dict:
    """
    Drops a file (or several) into the file-picker field.

    Search: drop files into the file picker field, upload a file in the browser, set the file input

    Args:
        page: the Playwright page.
        selector: an `input[type=file]` — or whatever opens the picker (a button,
            a caption, a picture). Figuring out which one it is is not needed here: see below.
        paths: a path inside the browser container; several — comma-separated.
        timeout_ms: how long to wait for the element itself.

    Returns:
        dict: `files` — names of what was slipped in, `count`, `chooser` — whether a
        picker window had to be caught.

    Raises:
        FileNotFoundError: the file is not on the container's disk. We check **before** addressing
            the page: Playwright answers a nonexistent path with a multiline
            error about the call itself, from which nothing follows.

    ⚠ **Two different paths to one goal, and the page picks, not us.** A neat
    form has a real `<input type="file">`, and files are simply assigned to it —
    no click, no window, reliable. In a form with a picture instead of a button the real
    `input` is hidden or created by the click, and there is nobody to assign to: then the only way is to click
    and catch the picker window (`expect_file_chooser`). We try the first way first —
    it doesn't depend on the markup — and only if the element turns out not to be a field, we go the second way.
    """
    files = _paths_check(paths)

    locator = page.locator(selector)
    kind = await _element_kind(locator, timeout_ms)

    if kind == 'file-input':
        await locator.set_input_files(files, timeout=timeout_ms)
        logger_info(f'[browser] files uploaded: {len(files)} into {selector[:60]}')
        return {'files': [os.path.basename(path) for path in files],
                'count': len(files), 'chooser': False}

    # The file picker is caught **before** the click, not after: the page manages to open
    # and close it faster than control returns here, and subscribing after the fact
    # would see nothing.
    async with page.expect_file_chooser(timeout=timeout_ms) as info:
        await locator.click(timeout=timeout_ms)
    chooser = await info.value
    await chooser.set_files(files)

    logger_info(f'[browser] files uploaded via picker: {len(files)}')

    return {'files': [os.path.basename(path) for path in files],
            'count': len(files), 'chooser': True}


async def browser_file_download(page, selector: str = '',
                                timeout_ms: int = BROWSER_FILE_DOWNLOAD_TIMEOUT_MS,
                                directory: str = '') -> dict:
    """
    Clicks whatever downloads a file and takes the file for ourselves.

    Search: click what downloads and take the file, capture a browser download, download a file from the page

    Args:
        page: the Playwright page.
        selector: what to click. Empty — don't click anything, just wait: sometimes
            the download is started by the previous step or by the page itself on a timer.
        timeout_ms: how long to wait for the download to start.
        directory: where to put it; empty — `BROWSER_FILE_DIR`.

    Returns:
        dict: `name` — the file name, `path` — where it landed, `size` — bytes, `url` —
        where it came from, `suggested` — what the site called it (before name cleanup).

    Raises:
        TimeoutError: the download never started. That is exactly what a broken
            scenario looks like: the button clicked, but there is no file — the site answered with an
            error page instead of a file.

    ⚠ **Wait from before you started waiting, not from after you clicked.** `expect_download` is placed around
    the click because a small file finishes downloading before `click()` returns, and
    a subscription after the click would miss the event entirely.

    ⚠ **The file exists while the page lives.** Playwright keeps downloads in a
    temporary directory and throws them out with the context; `save_as` moves it into
    our folder, and only then can the path be handed to anyone.
    """
    directory = directory or BROWSER_FILE_DIR
    os.makedirs(directory, exist_ok=True)

    try:
        async with page.expect_download(timeout=timeout_ms) as info:
            if selector:
                await page.locator(selector).click(timeout=timeout_ms)
        download = await info.value
    except Exception as e:
        raise TimeoutError(f'download did not start: {str(e).splitlines()[0]}')

    suggested = str(download.suggested_filename or 'download')
    name = _safe_name(suggested)
    path = os.path.join(directory, f'{int(time.time())}_{name}')

    await download.save_as(path)
    size = os.path.getsize(path) if os.path.exists(path) else 0

    logger_info(f'[browser] downloaded {name}: {size} bytes')

    return {'name': name, 'path': path, 'size': size,
            'url': str(download.url or ''), 'suggested': suggested[:BROWSER_FILE_NAME_LIMIT]}


def _paths_check(paths: str) -> list[str]:
    """A string of paths → a list of existing files. Emptiness and junk are trimmed here."""
    files = [item.strip() for item in str(paths or '').split(',') if item.strip()]
    if not files:
        raise ValueError('upload: not a single file given')
    if len(files) > BROWSER_FILE_UPLOAD_LIMIT:
        raise ValueError(f'upload: more than {BROWSER_FILE_UPLOAD_LIMIT} files at a time is not taken')

    missing = [path for path in files if not os.path.isfile(path)]
    if missing:
        raise FileNotFoundError(
            f'no file in the browser container: {", ".join(missing[:3])}')

    return files


async def _element_kind(locator, timeout_ms: int) -> str:
    """`file-input` — a real file-picker field, `other` — everything else.

    We wait for the element right here: both paths below begin by addressing it, and a
    separate wait in each would double the step's timeout.
    """
    await locator.first.wait_for(state='attached', timeout=timeout_ms)

    try:
        return await locator.first.evaluate(
            '(el) => (el.tagName === "INPUT" && (el.type || "").toLowerCase() === "file")'
            '        ? "file-input" : "other"')
    except Exception:
        return 'other'


def _safe_name(name: str) -> str:
    """
    A file name that came from the site — turned into a safe name.

    Directories are dropped whole (`basename`), then only what a file
    name actually consists of survives. An empty result after cleaning becomes `download`: a file
    without a name has nowhere to be put, and raising here means losing what was already downloaded.
    """
    name = os.path.basename(str(name or '').strip())
    name = BROWSER_FILE_NAME_RE.sub('_', name).strip('._')

    return (name or 'download')[:BROWSER_FILE_NAME_LIMIT]
