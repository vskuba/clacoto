"""The two documentation folders of the layer and the one lookup over them.

Search: docs folders, where layer documentation lives, core and tools docs path.
Documentation: docs_blocks

The universal tools were split out of the core, and their pages moved with the code to
`clacoto-tools/docs/`; the core pages stay in `docs/`. Programs that read layer documentation
ask this module for the folders instead of spelling them again: the path definition lives in
one place, and both trees are found where a layer checkout has them.
"""
import re
from pathlib import Path

CLACOTO_DOCS_DIR = 'docs'
CLACOTO_TOOLS_DOCS_DIR = 'clacoto-tools/docs'
CLACOTO_DOCS_DIRS = (CLACOTO_DOCS_DIR, CLACOTO_TOOLS_DOCS_DIR)
CLACOTO_DOCS_INDEX = 'readme.md'


def docs_paths_indexes() -> tuple:
    """The docs index files of both folders, repo-relative.

    Search: docs index files, readme files of the two docs folders, topic indexes.

    Returns:
        tuple[str, ...]: `docs/readme.md` and `clacoto-tools/docs/readme.md`.
    """
    return tuple(f'{folder}/{CLACOTO_DOCS_INDEX}' for folder in CLACOTO_DOCS_DIRS)


def docs_paths_page(base, name: str, folder: str = ''):
    """The first existing page `name` under the core or tools docs folder.

    Search: find a docs page, read a layer documentation file, locate the env registry page.

    Args:
        base: the layer tree root.
        name: the page path inside a docs folder, e.g. `reference/env_registry.md`.
        folder: restrict to one folder (`docs` or `clacoto-tools/docs`); empty — both.

    Returns:
        Path | None: the existing page, or None when neither folder has it.
    """
    folders = (folder,) if folder else CLACOTO_DOCS_DIRS
    for one in folders:
        path = Path(base) / one / name
        if path.is_file():
            return path
    return None


def docs_paths_index_page_stems(root) -> dict:
    """The page stems each docs index names — table entries and links to sibling pages.

    Search: docs index pages, which pages belong to a docs folder, docs page ownership.

    Args:
        root: the layer tree root.

    Returns:
        dict[str, set[str]]: `{folder: {stem, ...}}` for both docs folders.
    """
    root = Path(root)
    found = {}
    for folder in CLACOTO_DOCS_DIRS:
        index = root / folder / CLACOTO_DOCS_INDEX
        try:
            text = index.read_text(encoding='utf-8')
        except OSError:
            found[folder] = set()
            continue
        stems = {Path(name).stem for name in
                 re.findall(r'^\|\s*`([^`]+\.md)`\s*\|', text, re.M)}
        for target in re.findall(r'\[[^\]]*\]\(([^)#\s]+\.md)(?:#[^)]*)?\)', text):
            if target.startswith(('..', '/')) or '://' in target:
                continue
            stems.add(Path(target).stem)
        stems.discard(CLACOTO_DOCS_INDEX[:-3])
        found[folder] = stems
    return found


def docs_paths_page_home(root, stem: str) -> str:
    """Which docs folder owns a page — by module stems and the two docs indexes.

    Search: docs page home, which package a docs page belongs to, page in the other package.

    Cheap and conservative: a page whose stem matches an existing non-test module stem in
    `src/clacoto` or `clacoto-tools/clacoto_tools`, or that one docs index names, belongs
    with that folder. A page whose name gives no single owner (a rule, a guide, a shared
    topic) returns an empty string and is left alone.

    Args:
        root: the layer tree root.
        stem: the page file stem without `.md`.

    Returns:
        str: `docs`, `clacoto-tools/docs`, or `''` when the name gives no single owner.
    """
    root = Path(root)
    if stem in ('readme', '__init__', 'conftest'):
        return ''
    owners = set()
    for folder, source in ((CLACOTO_DOCS_DIR, root / 'src' / 'clacoto'),
                           (CLACOTO_TOOLS_DOCS_DIR, root / 'clacoto-tools' / 'clacoto_tools')):
        if not source.is_dir():
            continue
        if any(path.is_file() and path.stem.rstrip('_') == stem and not path.name.endswith('_test.py')
               and path.name != 'conftest.py'
               for path in source.rglob('*.py')):
            owners.add(folder)
    for folder, stems in docs_paths_index_page_stems(root).items():
        if stem in stems:
            owners.add(folder)
    return next(iter(owners)) if len(owners) == 1 else ''
