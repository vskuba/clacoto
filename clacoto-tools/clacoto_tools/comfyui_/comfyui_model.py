"""Inventory and fetching of weights: what lies under the pattern, whether it is whole, whether HF delivers.

Search: weights inventory and fetching on the farm, which files lie under the pattern, is the checkpoint intact
Documentation: comfyui_gen

The loader plugin has its own name pattern: the graph calls `ViT.H.14*s32B*b79K`
while on disk the file lies under the source repository's name — the method
starts and silently draws the wrong thing until someone thinks to check the
listing and pull a symlink alias. And 0-byte stubs have already hung the
trainer: "the file exists" does not mean "the file is whole". Here both
questions live in one pair of functions: look (pattern → files, size,
integrity, where the symlink points, the missing alias is pulled in) and fetch
(a file from HF is checked BEFORE it gets into play; a broken stub does not stay
in the folder).

There is no knowledge of a concrete project here: the folder, pattern and URL
come from the caller. On the farm the same functions work over `ssh_x` — the
inventory script travels as is.
"""
import glob as glob_
import os
import urllib.request


def comfyui_model_present(models_dir: str, pattern: str, *,
                        alias: str = '') -> dict:
    """Which weights under the pattern lie there and whether they are whole; pulls in the missing alias symlink.

    Search: which weights match the pattern, are the checkpoint files intact, missing alias symlink for the loader

    Args:
        models_dir: the weights folder (`/opt/ComfyUI/models/clip_vision`, …).
        pattern: the name pattern (`*ViT.H.14*s32B*`); globs over file names.
        alias: the symlink name that must point at the first whole file found;
            created if absent. Empty — nothing is created.

    Returns:
        {'found': [{'file', 'bytes', 'intact', 'why', 'dest'}], 'total': int,
        'alias': {'name', 'target', 'status'}}: `dest` — what the symlink points
        at (empty for a regular file), `status` — 'was', 'created' or 'no whole
        file'. Integrity is checked by `file_check`: an empty file, a stub, a
        header that does not match the extension.
    """
    from clacoto_tools.file_.file_check import file_check
    found = []
    for path in sorted(glob_.glob(os.path.join(models_dir, pattern))):
        chk = file_check(path)
        found.append({'file': os.path.basename(path), 'bytes': chk['bytes'],
                      'intact': chk['intact'], 'why': chk['why'],
                      'dest': (os.readlink(path)
                               if os.path.islink(path) else '')})
    alias_info = {}
    if alias:
        path = os.path.join(models_dir, alias)
        whole = next((f for f in found if f['intact']), None)
        if os.path.islink(path):
            alias_info = {'name': alias, 'target': os.readlink(path), 'status': 'was'}
        elif whole:
            tmp = path + '.tmp'
            try:
                os.symlink(whole['file'], tmp)
                os.replace(tmp, path)
                alias_info = {'name': alias, 'target': whole['file'], 'status': 'created'}
            except OSError as e:
                alias_info = {'name': alias, 'target': whole['file'],
                              'status': f'not created: {e}'}
        else:
            alias_info = {'name': alias, 'target': '',
                          'status': 'no whole file'}
    return {'found': found, 'total': len(found), 'alias': alias_info}


def comfyui_model_get(folder: str, url: str, *, name: str = '', size: int = 0,
                    sha256: str = '') -> dict:
    """Download a weight into the folder and check integrity BEFORE it gets into play.

    Search: download a weight into the folder, fetch a checkpoint and verify integrity, get model file before play

    It downloads into a temporary file, `file_check` verifies it (the safetensors
    header, size, hash — whatever is set), only a whole one is renamed; the stub
    is deleted and leaves in the answer as a word, instead of staying in the
    folder pretending to be a model.

    Args:
        folder: the weights folder on this machine.
        url: the link to the file (a resolve/main of the repository — a named
            file, not a card).
        name: the file name; empty — the last URL segment.
        size: the expected size, if known (0 — do not check).
        sha256: the expected hash (empty — do not check).

    Returns:
        {'intact': bool, 'file': path, 'bytes': int, 'why': str} — on a failure
        the file is not there.
    """
    from clacoto_tools.file_.file_check import file_check
    name = name or url.rsplit('/', 1)[-1]
    path = os.path.join(folder, name)
    tmp = path + '.part'
    os.makedirs(folder, exist_ok=True)
    try:
        urllib.request.urlretrieve(url, tmp)
    except Exception as e:
        if os.path.exists(tmp):
            os.remove(tmp)
        return {'intact': False, 'file': '', 'bytes': 0,
                'why': f'did not download: {e}'}
    chk = file_check(tmp, size, sha256)
    if chk['intact']:
        os.replace(tmp, path)
    else:
        # we remove the stub that failed the check: the docstring promises that on
        # a failure the file is not there, not that it lies around pretending to be a model
        os.remove(tmp)
    return {'intact': chk['intact'], 'file': path if chk['intact'] else '',
            'bytes': chk['bytes'], 'why': chk['why']}


if __name__ == '__main__':
    import argparse
    import json
    ap = argparse.ArgumentParser(
        description='inventory and fetching of weights: what lies under the pattern and '
                    'whether it is whole; or download into the folder and check before use.')
    ap.add_argument('mode', choices=['present', 'download'],
                    help='"present" — the listing under the pattern, "download" — fetch it')
    ap.add_argument('dir', help='the weights folder')
    ap.add_argument('pattern', help='a glob pattern (present) or the file name (download)')
    ap.add_argument('--alias', default='', help='the alias symlink name for "present"')
    ap.add_argument('--url', default='', help='where to download from for "download"')
    ap.add_argument('--size', type=int, default=0, help='the expected size')
    ap.add_argument('--sha', default='', help='the expected sha256')
    ns = ap.parse_args()
    if ns.mode == 'present':
        print(json.dumps(comfyui_model_present(ns.dir, ns.pattern,
                                            alias=ns.alias),
                         ensure_ascii=False, indent=2))
    else:
        print(json.dumps(comfyui_model_get(ns.dir, ns.url, name=ns.pattern,
                                         size=ns.size, sha256=ns.sha),
                         ensure_ascii=False))
