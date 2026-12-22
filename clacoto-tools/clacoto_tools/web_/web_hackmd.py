"""A whole HackMD book in markdown: the table of contents → notes → index.md and all.md.

Search: save a whole hackmd book as markdown, hackmd notes to index and all file, export a hackmd book
Documentation: web_hackmd

A book's page (`https://hackmd.io/@user/bookname`) hands over only the table of contents,
and by hand it is walked like this: you saved the contents, for each link you appended
`/download`, got the note's raw markdown. A book has dozens of links, and bookmarks burn
out — here it is one call, the same mechanics.

The rakes that keep this from being one regex over the contents:
* a book's table of contents is also a note: the markdown lies at the same address with
  `/download`, while the page itself is HTML;
* a note's link in the contents comes in three shapes: a relative id
  (`(/191T4S03TUW3_BOSw7V5zg)`), with an anchor (`(/kmlhfCKWR_a6O6YIzgaKEg#anchor)` — the
  anchor we take off, it is a spot inside the note, not another note), and a full address
  with an encoded id (`https://hackmd.io/@user/<book>/%2F<noteId>` — `%2F` unpacks into `/`,
  and the note's id starts with a slash);
* one note turns up in the contents several times — we download it once, all the links in
  `index.md` lead to one file;
* a 404 is not cured by repeating (the note truly is gone), a network error and 429/5xx —
  are cured: the same order as in `web_links.py`, a repeat with a growing pause.

## What is here

* `web_hackmd_book` — a book into a directory: `NN-<slug>.md` per note, `index.md` (the
  contents with local links) and `all.md` (everything on one sheet — to feed a model).
* `web_hackmd_toc` — the markup of the contents: notes in the order they lie, without
  anchors and duplicates.

CLI:

    python -m web_.web_hackmd https://hackmd.io/@AcmeAsia/integrationdocs --out /tmp/book
"""
import argparse
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import httpx

# A browser UA without personal contacts: HackMD gives `/download` even to "curl", but with
# a generic string there is less chance of running into the stub filter (the neighbours'
# edge: `web_grab.py`).
WEB_HACKMD_UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                 '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
# a markdown link; `(?<!!)` — the pictures `![..](..)` are not notes
WEB_HACKMD_LINK = re.compile(r'(?<!!)\[([^\]]*)\]\(([^)\s]+)\)')
# a HackMD note id: a base64-like string; the old ids start with `/`
# (in links that is `%2F` at the start of the segment)
WEB_HACKMD_ID = re.compile(r'/?[A-Za-z0-9_-]{16,}')
# fenced code in the contents: link examples inside it are not notes
WEB_HACKMD_FENCE = re.compile(r'```.*?(```|$)', re.S)
WEB_HACKMD_TIMEOUT = 30.0
WEB_HACKMD_DELAY = 0.5  # politeness to a live site: a pause between the notes


def web_hackmd_book(url: str, out_dir: str, *, delay: float = WEB_HACKMD_DELAY,
                    timeout: float = WEB_HACKMD_TIMEOUT) -> list:
    """A HackMD book into a directory: each note's markdown + `index.md` + `all.md`.

    Search: export a hackmd book to a directory, every hackmd note as markdown, save the book with index and all

    Args:
        url: the book's address (`https://hackmd.io/@user/bookname`); the `/download`
            to it the module appends itself — no need to append it.
        out_dir: the directory to write into (it gets created).
        delay: the pause between the note requests, seconds.
        timeout: seconds per request.

    Returns:
        [{'title', 'note_id', 'path', 'bytes'}] over the notes in the contents' order;
        an unreached note has an empty `path` and zero `bytes` — the book must not fall
        apart because of one fetched-down page.

    Files: `NN-<slug>.md` per note (the numbering — the contents' order), `index.md` — the
    contents where the external links are swapped for local ones, and `all.md` — all the
    notes in a row with headlines and source addresses, so that the whole fits into a
    model's context. Links to other people's hosts in `index.md` stay as they were.
    """
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        raise ValueError(f'a full book address is expected, not "{url}"')
    base = f'{parts.scheme}://{parts.netloc}'
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    toc = _web_hackmd_get(f'{base}{parts.path.rstrip("/")}/download',
                          timeout).decode('utf-8', 'replace')
    notes = web_hackmd_toc(toc, parts.netloc)
    files: dict[str, str] = {}
    rows = []
    for n, note in enumerate(notes, 1):
        name = f'{n:02d}-{_web_hackmd_slug(note["title"], note["note_id"])}.md'
        addr = f'{base}/{quote(note["note_id"], safe="")}/download'
        try:
            body = _web_hackmd_get(addr, timeout)
            (out / name).write_bytes(body)
        except RuntimeError as err:
            print(f'skip {note["note_id"]}: {err}', file=sys.stderr)
            rows.append({'title': note['title'], 'note_id': note['note_id'],
                         'path': '', 'bytes': 0})
        else:
            files[note['note_id']] = name
            rows.append({'title': note['title'], 'note_id': note['note_id'],
                         'path': str(out / name), 'bytes': len(body)})
        time.sleep(delay)

    (out / 'index.md').write_text(_web_hackmd_local(toc, files, parts.netloc),
                                  encoding='utf-8')
    (out / 'all.md').write_text(
        '\n\n---\n\n'.join(
            f'# {r["title"]}\n\n> {base}/{quote(r["note_id"], safe="")}/download\n\n'
            f'{(out / files[r["note_id"]]).read_text(encoding="utf-8").strip()}'
            for r in rows if r['path']), encoding='utf-8')
    return rows


def web_hackmd_toc(md: str, host: str = 'hackmd.io') -> list:
    """The markup of a book's contents: [{'title', 'note_id'}] in the order they lie.

    Search: hackmd book table of contents, titles and note ids in order, list the notes of a hackmd book

    The three shapes of a note's link (`/id`, `/id#anchor`, `https://host/.../%2Fid`) are
    folded into one id; the anchors are taken off, the repeats removed (the first entry and
    its headline stay), fenced code and other people's hosts are not parsed.
    """
    out, seen = [], set()
    for m in WEB_HACKMD_LINK.finditer(WEB_HACKMD_FENCE.sub('', md)):
        note_id = _web_hackmd_note_id(m.group(2), host)
        if note_id and note_id not in seen:
            seen.add(note_id)
            out.append({'title': m.group(1).strip() or note_id,
                        'note_id': note_id})
    return out


# ── implementation details ──

def _web_hackmd_get(url: str, timeout: float, retries: int = 4) -> bytes:
    """A GET with repeats: outlast a network error and 429/5xx, do not repeat a 404.

    The same order as `_web_links_get`: an HTTP 4xx code is real (the note truly is gone),
    while a connect error and 429/5xx are more often throttling than death; before the
    verdict, `retries` passes with a growing pause.
    """
    why = ''
    for n in range(retries):
        if n:
            time.sleep(min(1.5 * 2 ** (n - 1), 8.0))
        try:
            r = httpx.get(url, headers={'User-Agent': WEB_HACKMD_UA},
                          follow_redirects=True, timeout=timeout)
        except httpx.HTTPError as err:
            why = type(err).__name__
            continue
        if r.status_code < 400:
            return r.content
        why = f'HTTP {r.status_code}'
        if r.status_code < 500 and r.status_code != 429:
            break
    raise RuntimeError(f'{url}: {why}')


def _web_hackmd_note_id(href: str, host: str) -> str:
    """The note id from a contents link; '' — this is not a note of the book.

    We take the path's last segment and unpack `%2F`: a relative `/id` gives `id`, a full
    address with `%2Fid` gives `/id`. The anchor (`#…`) is cut off by `urlsplit` before the
    path; someone else's host — not a note.
    """
    parts = urlsplit(href)
    if parts.netloc and parts.netloc != host \
            and not parts.netloc.endswith('.' + host):
        return ''
    note_id = unquote(parts.path.rsplit('/', 1)[-1])
    return note_id if WEB_HACKMD_ID.fullmatch(note_id) else ''


def _web_hackmd_local(toc: str, files: dict, host: str) -> str:
    """The contents with the note links swapped for local files.

    Other people's hosts and unreached notes (`files` without the id) stay as they were —
    `index.md` must read even without the network over the rest.
    """
    def sub(m):
        note_id = _web_hackmd_note_id(m.group(2), host)
        name = files.get(note_id, '') if note_id else ''
        return m.group(0) if not name else f'[{m.group(1)}]({name})'
    return WEB_HACKMD_LINK.sub(sub, toc)


def _web_hackmd_slug(title: str, note_id: str) -> str:
    """A file name from the headline: latin letters and dashes; empty — the note's id."""
    slug = re.sub(r'[^A-Za-z0-9]+', '-', title).strip('-').lower()[:48].rstrip('-')
    return slug or note_id.strip('/').strip('-') or 'note'


if __name__ == '__main__':
    _P = argparse.ArgumentParser(
        description='A whole HackMD book in markdown: the notes, index.md, all.md.')
    _P.add_argument('url', help="the book's address, https://hackmd.io/@user/bookname")
    _P.add_argument('--out', required=True, help='the directory to write into')
    _P.add_argument('--delay', type=float, default=WEB_HACKMD_DELAY,
                    help='the pause between the notes, seconds')
    _a = _P.parse_args()
    try:
        _rows = web_hackmd_book(_a.url, _a.out, delay=_a.delay)
    except (RuntimeError, ValueError) as err:
        sys.exit(f'hackmd: {err}')
    for _r in _rows:
        if not _r['path']:
            print(f'not downloaded: {_r["title"]} [{_r["note_id"]}]')
    print(f'{sum(1 for _r in _rows if _r["path"])} notes → {_a.out} '
          f'(index.md, all.md)')
    raise SystemExit(0 if all(_r['path'] for _r in _rows) else 1)
