"""Walking the Google Drive tree: the folder by name and everything under it.

Search: walking the google drive tree, the folder by name and everything under it, list files of a shared drive folder

Separate from the door (`google_drive_.py`) because it answers a different question.
The door knows "ask Drive"; the walk — "go deep and collect leaves with paths".

**Why a walk at all, and not a folder listing.** People arrange Drive folders, and
they do not arrange them flat: behind a folder named "photos folder" there usually
stands another level or two (`photo/`, and under it `public/` and `intim/`). Code
that asks only for direct children will see zero pictures there and honestly say
"no photos" — a refusal true in form and useless in substance. So the walk goes
deep, and the names of intermediate levels are not hardcoded: whoever arranged
them chose the names, and tomorrow they will add a third level.

⚠ **A leaf's path is the grouping.** Whoever displays the result usually needs not
"forty files" but "forty files arranged the way the human arranged them". So
every leaf carries a `path` from the entry point — one groups by it without
inventing categories.

The whole topic — `docs/google_drive.md`.
"""

import asyncio
import re

from clacoto.google_drive_.google_drive_ import (GOOGLE_DRIVE_FOLDER_MIME, google_drive_file,
                                         google_drive_list)

# The depth ceiling. Not the expected layout but a fuse: a folder shortcut pointing
# at an ancestor turns the walk into an endless one — and that does happen on
# shared drives.
GOOGLE_DRIVE_WALK_DEPTH = 6

# How a Drive id looks: Latin letters, digits, dash and underscore, and noticeably
# longer than a usual folder name. ⚠ This is not id validation but a decision
# "is it worth asking Drive by id": Drive itself gives the correct answer, and a
# long folder name without spaces just costs one extra question.
GOOGLE_DRIVE_ID_SHAPE = re.compile(r'[A-Za-z0-9_-]{15,}')

# The id inside a link copied from the address bar or the "Copy link" button. It is
# easier for a human to hand over the whole link than to cut the id out.
GOOGLE_DRIVE_ID_IN_URL = re.compile(
    r'(?:/folders/|/file/d/|/d/|[?&]id=)([A-Za-z0-9_-]{15,})')


async def google_drive_find(name: str, parent: str = '', key_path: str = '',
                            folders_only: bool = False) -> list[dict]:
    """Find a Drive entry by its exact name — the shared project folder, for instance.

    Search: find a drive entry by exact name, the shared project folder lookup, locate a file or folder in drive

    Args:
        name: the name as it looks for the human in Drive.
        parent: search only inside this folder (its `id`); empty — everywhere the
            account can see.
        key_path: the key path; empty — from settings.
        folders_only: folders only. Usually yes: one looks for an entry point, not a file.

    Returns:
        The list of matches, oldest first. There **can be several**: Drive allows
        namesakes in different places, and choosing the right one is the caller's
        job. Silently taking the first one here would be worse: the human would
        see someone else's files and not understand why.

    ⚠ **The name is searched exactly; with quotes inside — it is not searched.** An
    apostrophe in the name (`Anna's`) breaks the Drive condition; such names are
    found by walking the parent and comparing in Python. Rare case, but its
    refusal is inarticulate.
    """
    if "'" in name:
        raise RuntimeError(f'the name has an apostrophe, exact search is impossible: {name!r}')

    where = [f"name = '{name}'", 'trashed = false']
    if folders_only:
        where.append(f"mimeType = '{GOOGLE_DRIVE_FOLDER_MIME}'")
    if parent:
        where.append(f"'{parent}' in parents")
    return await google_drive_list(' and '.join(where), key_path=key_path,
                                   order_by='createdTime')


async def google_drive_folder(ref: str, parent: str = '', key_path: str = '') -> list[dict]:
    """The folder from whatever the human wrote: an id, a link to it, or a name.

    Search: drive folder from id link or name, resolve what the human pasted as a folder, entry point for a folder setting

    The entry point for a setting like "this shared folder". A human brings it three
    ways — a copied id, a link from the address bar, or the name the folder is
    labeled with — and all three end up here as one: a folder id fit for walking.

    Args:
        ref: an id (`1Example…`), a Drive link, or the exact folder name.
        parent: search only inside this folder (its `id`); empty — everywhere the
            account can see. ⚠ It narrows **the id too**: a folder with the right id but
            sitting elsewhere is not a match — otherwise the setting "the
            partner's folder inside the shared one" would silently take anything
            off the Drive.
        key_path: the key path; empty — from settings.

    Returns:
        The list of matches, as in `google_drive_find`: an id gives zero or one, a
        name — as many namesakes as were found. Empty — the account cannot see
        such a folder.

    ⚠ **The name is searched exactly first, then forgiving spaces.** People name the
    folders, and a live Drive confirms it: ` petrova_oksana` with a leading
    space, `Sokolova Raya  (me)` with a double one inside. Exact search misses
    the first of those, and a human who picked the name from a list they were
    shown sees "no such folder" and goes hunting a typo they never made.

    ⚠ The forgiving pass is **a walk of the folder list** (under `parent`, and without
    it — of everything visible), i.e. costlier than the exact one. That is why it
    stands second: on an exact name match it ends with the first query.
    """
    file_id = google_drive_id_of(ref)
    if file_id:
        row = await google_drive_file(file_id, key_path=key_path)
        if (row.get('mimeType') == GOOGLE_DRIVE_FOLDER_MIME
                and (not parent or parent in row.get('parents', []))):
            return [row]

    name = (ref or '').strip()
    if not name:
        return []

    # An apostrophe in the name breaks the Drive condition, and the exact search
    # throws on it. For such names the forgiving walk is not a fallback but the
    # only way.
    if "'" not in name:
        found = await google_drive_find(name, parent=parent, key_path=key_path,
                                        folders_only=True)
        if found:
            return found

    return await _folder_alike(name, parent, key_path)


def google_drive_id_of(ref: str) -> str:
    """The Drive id out of whatever the human copied: from a link, or it is one itself.

    Search: drive id from a link or a bare id, extract the folder identifier the human copied, what is the id of this drive url

    Args:
        ref: an id, a link to a folder or file, or a name — anything from the
            clipboard.

    Returns:
        The id as a string. **Empty means this is not an id** but a name: there is
        no reason to call Drive with it.
    """
    ref = (ref or '').strip()

    inside = GOOGLE_DRIVE_ID_IN_URL.search(ref)
    if inside:
        return inside.group(1)

    return ref if GOOGLE_DRIVE_ID_SHAPE.fullmatch(ref) else ''


async def google_drive_walk(folder_id: str, key_path: str = '',
                            depth_max: int = GOOGLE_DRIVE_WALK_DEPTH) -> list[dict]:
    """All files under a folder, at any depth, each with its own path.

    Search: all files under a drive folder at any depth, recursive drive listing with paths, everything inside a folder

    Args:
        folder_id: the `id` of the folder to start from.
        key_path: the key path; empty — from settings.
        depth_max: a fuse against looped shortcuts.

    Returns:
        The list of Drive entries, each with an added `path` field — the path from
        the entry point without its own name (`photo/public/anna.png`). Folders
        do not get into the list: they are not files but the road to them.

    ⚠ **An empty folder and an inaccessible one look the same** — an empty list.
    Nothing here can tell them apart, and that is no oversight: Drive answers the
    same way. Whoever shows the result to a human asks the door (see the header of
    `google_drive_.py`).
    """
    out: list[dict] = []
    await _walk_into(folder_id, '', out, key_path, max(depth_max, 1))
    return out


async def google_drive_walk_groups(folder_id: str, key_path: str = '',
                                   depth_max: int = GOOGLE_DRIVE_WALK_DEPTH) -> dict[str, list]:
    """The same tree, but laid out by folders at once — the dict key is the path.

    Search: drive tree grouped by folders, files laid out by folder paths, dictionary keyed by folder of a drive tree

    Needed where things are shown in groups: a human laid files out into folders,
    and the display order must repeat their layout, not a flat list.

    Returns:
        `{'photo/public': [entry, …], 'photo/intim': [...]}`. Files lying right in
        the entry point go under the empty key `''`.
    """
    groups: dict[str, list] = {}
    for item in await google_drive_walk(folder_id, key_path, depth_max):
        groups.setdefault(item['path'].rpartition('/')[0], []).append(item)
    return groups


def google_drive_walk_wait(folder_id: str, key_path: str = '') -> list[dict]:
    """The synchronous entrance to `google_drive_walk` — for scripts, CLI and tests.

    Search: synchronous drive tree walk, walk a drive folder for scripts and tests, wait for the whole drive listing
    """
    return asyncio.run(google_drive_walk(folder_id, key_path))


async def _folder_alike(name: str, parent: str, key_path: str) -> list[dict]:
    """Folders whose name matches the given one, ignoring edge spaces.

    The forgiving pass: a human invented the folder name, and an extra space at the
    start or a double one inside is their usual work, not a typo of the asker.
    """
    where = [f"mimeType = '{GOOGLE_DRIVE_FOLDER_MIME}'", 'trashed = false']
    if parent:
        where.append(f"'{parent}' in parents")

    rows = await google_drive_list(' and '.join(where), key_path=key_path)
    return [row for row in rows if row['name'].strip() == name]


async def _walk_into(folder_id: str, prefix: str, out: list,
                     key_path: str, depth_left: int) -> None:
    """One level of the walk: files into the list, folders — by recursion while depth remains."""
    children = await google_drive_list(f"'{folder_id}' in parents and trashed = false",
                                       key_path=key_path)
    for child in children:
        path = f'{prefix}/{child["name"]}' if prefix else child['name']
        if child['mimeType'] != GOOGLE_DRIVE_FOLDER_MIME:
            out.append({**child, 'path': path})
        elif depth_left > 1:
            await _walk_into(child['id'], path, out, key_path, depth_left - 1)


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Walk the Google Drive tree.')
    parser.add_argument('target', help='the shared folder name, its id, or a link to it')
    parser.add_argument('--key', default='', help='the JSON key path; empty — GOOGLE_DRIVE_KEY')
    parser.add_argument('--groups', action='store_true', help='lay the list out by folders')
    args = parser.parse_args()

    async def _main() -> None:
        found = await google_drive_folder(args.target, key_path=args.key)
        if not found:
            raise SystemExit(f'the folder "{args.target}" is not visible to the account — '
                             'check the name, the id, and "Share"')

        folder_id = found[0]['id']
        print(f'folder "{found[0]["name"]}" → {folder_id}')
        if len(found) > 1:
            print(f'⚠ {len(found)} namesakes found, the oldest taken')

        if args.groups:
            for where, items in (await google_drive_walk_groups(folder_id, args.key)).items():
                print(f'\n📁 {where or "."}  ({len(items)})')
                for item in items:
                    print(f'   {item["name"]}  {item["mimeType"]}  {item.get("size", "?")} B')
            return

        rows = await google_drive_walk(folder_id, args.key)
        if not rows:
            print('no files found (an empty folder or no access)')
        for row in rows:
            print(f'{row["path"]}  {row["mimeType"]}  {row.get("size", "?")} B  '
                  f'md5 {row.get("md5Checksum", "—")}')

    try:
        asyncio.run(_main())
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')
