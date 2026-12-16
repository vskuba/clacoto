"""Bytes of a Google Drive file: a downscaled thumbnail or the original.

Search: bytes of a google drive file, thumbnail or original of a drive file, downloading content from drive

Separate from the door and the walk, because here is the only place where content,
not metadata, leaves Drive — and the only one where the price matters.

**Thumbnail versus original is not a shade of quality but two orders of traffic.**
Measured on a live snapshot: the original `1768×2656` weighs 8,534,073 bytes, its own
400-wide thumbnail — 139,158. The difference is **61-fold**. A grid of forty tiles on
thumbnails costs ~5 MB, on originals — ~340 MB. So anything shown as a list must take
the thumbnail, and the original only when it was actually opened.

⚠ **A private file's thumbnail cannot be handed to the browser as a link.**
`thumbnailLink` needs our credentials and lives for hours; put into `<img src>` it
answers another user's browser with a login page. So thumbnails are proxied: the
server fetches the bytes and serves them through its own handler. The token stays
inside.

⚠ **A freshly uploaded file comes without `thumbnailLink`.** Drive does not draw
thumbnails at once. This is neither an error nor a reason to hide the file: such a
tile is a "thumbnail not ready yet" placeholder, and the next walk brings it to
life by itself.

The whole topic — `docs/google_drive.md`.
"""

import asyncio

from clacoto.google_drive_.google_drive_ import (GOOGLE_DRIVE_API, google_drive_token)
from clacoto.http_.http_pool import http_pool_client

# Thumbnail sizes worth asking for. Drive cuts any, but a mishmash of values tears
# the browser cache and Drive's own cache: the same tile requested as 399 and 400
# is two different pictures for both.
GOOGLE_DRIVE_THUMB_SIZES = (200, 400, 800, 1600)

# The thumbnail **by file id**, without a saved link. Captured live on 2026-10-01:
# `drive.google.com/thumbnail?id=…` leads away with `302` to here, and here the
# answer comes at once — `200 image/png`, exact size (`=s400` gives 266×400 for a
# 1768×2656 portrait). Without the token the same address answers `302`, so the
# file's privacy stands.
#
# ⚠ Why this is needed apart from `thumbnailLink`: that link lives for hours, there
# is nowhere to store it, and asking Drive for an entry per tile means forty extra
# queries per gallery opening. By id — zero extra.
GOOGLE_DRIVE_THUMB_BY_ID = 'https://lh3.googleusercontent.com/d/{file_id}=s{size}'


async def google_drive_bytes(file: dict | str, width: int = 0,
                             key_path: str = '') -> tuple[bytes, str]:
    """The content of a Drive file: a thumbnail of the given width, or the whole original.

    Search: content of a drive file, downscaled thumbnail of a given width, original bytes of a drive picture

    Args:
        file: the file entry from `google_drive_list`/`google_drive_walk` — or just
            its `id`: the thumbnail is taken by id too, without a saved link
            (`GOOGLE_DRIVE_THUMB_BY_ID`).
        width: the **long side** of the thumbnail, from `GOOGLE_DRIVE_THUMB_SIZES`.
            **Zero — the original**, at full size and for all the traffic.
        key_path: the key path; empty — from settings.

    Returns:
        `(bytes, content type)`. The type comes from Drive's answer, not from the
        file name: an extension lies more often than a header.

    Raises:
        RuntimeError: a width outside the set, Drive refused, or a login page came
            instead of bytes.

    ⚠ `width` caps the **long** side, not the width: for a 1768×2656 portrait the
    size 400 gives 266×400. That is Drive's `=s` suffix; a `=w` suffix would set
    the width and return 400×601 — twice the bytes where the tile is square
    anyway.

    ⚠ **Do not push whole video through yourself.** A video entry's thumbnail is its
    first frame, and it is right here; the file itself is tens of megabytes whose
    proper road is a link into Drive's viewer, not our channel.
    """
    if width and width not in GOOGLE_DRIVE_THUMB_SIZES:
        raise RuntimeError(f'thumbnail width not in the set {GOOGLE_DRIVE_THUMB_SIZES}: {width}')

    token = await google_drive_token(key_path)
    headers = {'Authorization': f'Bearer {token}'}

    async with http_pool_client(timeout=120, follow_redirects=False) as client:
        if width:
            response = await client.get(_thumb_url(file, width), headers=headers)
        else:
            file_id = file['id'] if isinstance(file, dict) else str(file)
            response = await client.get(f'{GOOGLE_DRIVE_API}/files/{file_id}',
                                        headers=headers,
                                        params={'alt': 'media', 'supportsAllDrives': 'true'})

    # A redirect to login is a refusal, not content. Without an explicit check the
    # caller would save the login form's HTML under a picture name and learn about
    # it only by opening a "broken" file.
    if response.status_code in (301, 302, 303, 307, 308):
        raise RuntimeError('Drive redirected to login — no access to the file')
    if response.status_code != 200:
        raise RuntimeError(f'Drive did not return the file ({response.status_code}): {response.text[:200]}')

    return response.content, response.headers.get('Content-Type', '')


def google_drive_bytes_wait(file: dict | str, width: int = 0,
                            key_path: str = '') -> tuple[bytes, str]:
    """The synchronous entrance to `google_drive_bytes` — for scripts, CLI and tests.

    Search: synchronous drive file download, drive bytes for scripts and tests, wait for the drive content
    """
    return asyncio.run(google_drive_bytes(file, width, key_path))


def _thumb_url(file: dict | str, width: int) -> str:
    """The thumbnail address of the wanted size — from a Drive entry or from an id alone.

    An entry carries `thumbnailLink` with its own suffix (`=s220`), and asking for a
    different size means **replacing** the suffix, not appending a second: Drive
    does not understand `=s220=s400` and answers with the old picture.

    An id is enough even without an entry — see `GOOGLE_DRIVE_THUMB_BY_ID`. This is
    the road the displayers take: they hold their own index, not a fresh Drive
    answer.
    """
    if isinstance(file, dict) and file.get('thumbnailLink'):
        return file['thumbnailLink'].split('=s')[0] + f'=s{width}'

    file_id = file['id'] if isinstance(file, dict) else str(file)
    return GOOGLE_DRIVE_THUMB_BY_ID.format(file_id=file_id, size=width)


if __name__ == '__main__':
    import argparse
    from pathlib import Path

    from clacoto.google_drive_.google_drive_walk import google_drive_folder, google_drive_walk

    parser = argparse.ArgumentParser(description='Fetch a file from Google Drive.')
    parser.add_argument('folder', help='the shared folder name, its id, or a link to it')
    parser.add_argument('name', help='the file name inside (a part of the name suffices)')
    parser.add_argument('--width', type=int, default=0,
                        help=f'thumbnail width {GOOGLE_DRIVE_THUMB_SIZES}; 0 — the original')
    parser.add_argument('--out', default='', help='where to save; empty — size only')
    parser.add_argument('--key', default='', help='the JSON key path; empty — GOOGLE_DRIVE_KEY')
    args = parser.parse_args()

    async def _main() -> None:
        found = await google_drive_folder(args.folder, key_path=args.key)
        if not found:
            raise SystemExit(f'error: the folder "{args.folder}" is not visible to the account')

        folder_id = found[0]['id']
        hit = [f for f in await google_drive_walk(folder_id, args.key) if args.name in f['name']]
        if not hit:
            raise SystemExit(f'error: no file containing "{args.name}" in the folder')

        raw, kind = await google_drive_bytes(hit[0], args.width, args.key)
        print(f'{hit[0]["path"]}: {len(raw)} B, {kind}')
        if args.out:
            Path(args.out).write_bytes(raw)
            print(f'saved: {args.out}')

    try:
        asyncio.run(_main())
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')
