"""Resolve a cherry-pick conflict that lies wholly in generated docs by regenerating it.

Search: regenerate generated docs to resolve a conflict, cherry-pick conflict in generated
blocks, resolve about page conflict, env registry conflict regeneration, generated content
conflict, regenerate instead of rebasing by hand.
Documentation: deploy_integrate

In a busy integration loop almost every landing conflicts in GENERATED content only: the
about-glance count strip, the hook-check table rendered from `CLACOTO_HOOK_CHECKS`, the env
registry page — both sides regenerated the same block from their own code, and the pick sees
"both sides changed the same lines". The content is nobody's hand work: the layer knows how
to render it again from the merged tree. This module is the integrate loop's regeneration
step (`deploy_integrate` passes it to `git_.git_pick` as the `regen` callback):

1. every unmerged file must be generated content the layer can render — a whole generated
   page (`DEPLOY_REGEN_PAGES`, the packaged About mirror) or a file of the docs-block
   registry (`docs_blocks.DOCS_BLOCKS`) whose EVERY conflict hunk lies inside a registered
   block of that file; anything else refuses (None), and the pick aborts as before;
2. the conflict markers are stripped keeping the ours side (the block body is about to be
   re-rendered anyway), then the generators run IN the integration worktree, on its own
   code: `docs_blocks --docs --only <files>` for the blocks, the page module's `--docs` for
   the whole pages, and the packaged About mirror is synced from the checkout page;
3. the regenerated files are returned for staging; no marker may survive in any of the
   originally unmerged files, or the whole attempt refuses.

Nothing is staged, committed or continued here — `git_.git_pick` owns that, and the checks
after the pick are the safety net. A generator that fails or a conflict outside generated
content leaves the decision to the original conflict report: the run stops, a human looks.

⚠ The generator list comes from the existing registries, not a hand-kept file list: the
block files from `docs_blocks.DOCS_BLOCKS`, the packaged mirror from `docs_about`. Only the
two whole pages have no registry of their own yet and are named here with their generator
module — the same command their headers tell a human to run.
"""
import os
import subprocess
import sys

from pathlib import Path

from clacoto.docs_.docs_about import (DOCS_ABOUT_PACKAGED, DOCS_ABOUT_PAGE,
                                      docs_about_packaged_sync)
from clacoto.docs_.docs_blocks import DOCS_BLOCKS, docs_blocks_begin, docs_blocks_end
from clacoto.docs_.docs_paths import CLACOTO_DOCS_DIR, CLACOTO_TOOLS_DOCS_DIR
from clacoto_tools.git_.git_command import git_command_ask

# The whole generated pages and the module whose `--docs` prints them: the page is generated
# from the RUNNING code's registry, so the generator must run on the worktree's own code.
DEPLOY_REGEN_PAGES = (
    (f'{CLACOTO_TOOLS_DOCS_DIR}/reference/env_registry.md', 'clacoto_tools.config_.config_env'),
    (f'{CLACOTO_DOCS_DIR}/reference/alias_registry.md', 'clacoto.clacoto.clacoto_alias'),
)

# One generator run's ceiling, seconds: the renderers walk the tree with ast and os only,
# so a run is fast; a hang must not hold the integration loop.
DEPLOY_REGEN_TIMEOUT = 300.0


def deploy_regen_conflicts(repo, python=None) -> list:
    """Regenerate the generated docs of a conflicted pick; the files regenerated, or None.

    Search: regenerate generated docs to resolve a conflict, resolve a pick conflict in
    generated blocks, regenerate the about page and env registry after a cherry-pick.

    Args:
        repo: the integration worktree with a cherry-pick in progress.
        python: the interpreter for the generator runs; None — this process's one.

    Returns:
        The sorted list of regenerated files (the conflicted generated files, plus the
        packaged About mirror when it changed), or None when the conflicts are not wholly
        regenerable — a conflict outside generated content, a hunk outside a registered
        block, a failed generator, a surviving marker. None means "not my job": the caller
        aborts the pick and reports the conflict as before.

    ⚠ Writes only the generated files of the conflicted pick; nothing is staged or
    committed. On a refusal after some writes the caller's abort restores the branch.
    """
    root = Path(repo).resolve()
    files = git_command_ask(root, 'diff', '--name-only', '--diff-filter=U').splitlines()
    if not files:
        return None
    blocks = _blocks_by_file()
    pages = dict(DEPLOY_REGEN_PAGES)
    block_files, page_files = [], []
    for file in files:
        try:
            text = (root / file).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            text = ''
        marked = any(line.startswith('<<<<<<<') for line in text.splitlines())
        if file in pages or file == DOCS_ABOUT_PACKAGED:
            page_files.append(file)                     # a whole generated page: render it over
        elif file in blocks:
            if marked:
                if not _inside_registered(text, blocks[file]):
                    return None
                block_files.append(file)
        elif marked:
            return None                                 # a conflict in hand-written content
    if not block_files and not page_files:
        return None
    packaged = root / DOCS_ABOUT_PACKAGED
    before = packaged.read_bytes() if packaged.is_file() else None
    env = _regen_env(root)
    python = python or sys.executable
    regenerated = []
    if block_files:
        for file in block_files:
            path = root / file
            path.write_text(_strip_markers(path.read_text(encoding='utf-8')), encoding='utf-8')
        rc, _, _ = _run([python, '-m', 'clacoto.docs_.docs_blocks', '--docs',
                         '--root', str(root), '--only', *block_files], root, env)
        if rc != 0:
            return None
        regenerated.extend(block_files)
    for file in page_files:
        if file == DOCS_ABOUT_PACKAGED:
            continue                                    # the mirror is synced from the page
        rc, out, _ = _run([python, '-m', pages[file], '--docs'], root, env)
        if rc != 0:
            return None
        (root / file).write_text(out, encoding='utf-8')
        regenerated.append(file)
    if DOCS_ABOUT_PAGE in block_files or DOCS_ABOUT_PACKAGED in page_files:
        docs_about_packaged_sync(root)
    after = packaged.read_bytes() if packaged.is_file() else None
    if after != before:
        regenerated.append(DOCS_ABOUT_PACKAGED)
    for file in files:
        try:
            text = (root / file).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            return None
        if any(line.startswith('<<<<<<<') for line in text.splitlines()):
            return None
    return sorted(set(regenerated))


def deploy_regen_pages_and_blocks(repo, python=None) -> list:
    """Regenerate every whole page and registered block over the tree; the files that changed.

    Search: force regenerate generated docs, refresh alias env about pages after a counters fix,
    regenerate generated documentation blocks.

    The conflict-free sibling of `deploy_regen_conflicts`: no cherry-pick is in progress, the
    tree simply moved under the generators (a shared counter was repaired, a declaration
    landed) and everything rendered from it must catch up — the env/alias pages first (the
    block renderers may read them), then `docs_blocks --docs` for the registered blocks, which
    also syncs the packaged About mirror. Runs on the tree's OWN code, the same subprocess
    route as the conflict path. A tree without the docs engine regenerates nothing.
    """
    root = Path(repo).resolve()
    if not (root / 'src' / 'clacoto' / 'docs_' / 'docs_blocks.py').is_file():
        return []
    env = _regen_env(root)
    python = python or sys.executable
    before = _porcelain_files(root)
    for file, module in DEPLOY_REGEN_PAGES:
        rc, out, _err = _run([python, '-m', module, '--docs'], root, env)
        if rc != 0:
            continue
        path = root / file
        try:
            current = path.read_text(encoding='utf-8') if path.is_file() else None
        except (OSError, UnicodeDecodeError):
            current = None
        if current != out:
            path.write_text(out, encoding='utf-8')
    _run([python, '-m', 'clacoto.docs_.docs_blocks', '--docs', '--root', str(root)], root, env)
    return sorted(set(_porcelain_files(root)) - set(before))


def deploy_regen_output(repo, module: str, python=None) -> tuple:
    """What a page generator of `repo` prints with `--docs`, run on the code of `repo` itself.

    Search: render a generated page from a worktree's own code, generator output of a branch.

    Args:
        repo: the tree whose code renders the page.
        module: the generator module, `clacoto_tools.config_.config_env`.
        python: the interpreter; None — this process's one.

    Returns:
        (return code, stdout, stderr).
    """
    root = Path(repo).resolve()
    return _run([python or sys.executable, '-m', module, '--docs'], root, _regen_env(root))


def _porcelain_files(root: Path) -> list:
    """The dirty paths of a checkout, tracked changes and new files alike."""
    tracked = git_command_ask(root, 'diff', '--name-only')
    untracked = git_command_ask(root, 'ls-files', '--others', '--exclude-standard')
    return [one for one in (*tracked.splitlines(), *untracked.splitlines()) if one]


def _blocks_by_file() -> dict:
    """The docs-block registry grouped by file: {rel: (block names)} — the regenerable blocks."""
    out = {}
    for rel, name, _render in DOCS_BLOCKS:
        out.setdefault(rel, []).append(name)
    return out


def _inside_registered(text: str, names) -> bool:
    """Whether every conflict hunk of the working text lies inside a registered block.

    The working file carries the merge markers; a hunk qualifies when it opens inside one
    of the file's registered blocks and closes inside the same one, and no block marker of
    its own falls inside a hunk (a conflicted marker means the block structure itself is
    disputed — not a regeneration job).
    """
    begins = {docs_blocks_begin(name) for name in names}
    ends = {docs_blocks_end(name) for name in names}
    current = None                                      # the registered block we are inside
    conflict = None                                     # the block at the hunk's start
    for line in text.splitlines():
        stripped = line.strip()
        if conflict is not None:
            if stripped in begins or stripped in ends:
                return False
            if line.startswith('>>>>>>>'):
                if current != conflict:
                    return False
                conflict = None
            continue
        if line.startswith('<<<<<<<'):
            if current is None:
                return False
            conflict = current
        elif stripped in begins:
            current = stripped
        elif stripped in ends:
            current = None
    return conflict is None


def _strip_markers(text: str) -> str:
    """The text with every conflict hunk replaced by its ours side — the body is re-rendered."""
    out = []
    side = None
    for line in text.splitlines(keepends=True):
        if line.startswith('<<<<<<<'):
            side = 'ours'
        elif side is not None:
            if line.startswith('>>>>>>>'):
                side = None
            elif line.rstrip('\r\n') == '=======':
                side = 'theirs'
            elif line.startswith('|||||||'):
                side = 'base'
            elif side == 'ours':
                out.append(line)
        else:
            out.append(line)
    return ''.join(out)


def _regen_env(root: Path) -> dict:
    """The generator environment: the worktree's own code, the running layer only as a fallback.

    The inherited `PYTHONPATH`/`PYTHONHOME`/`VIRTUAL_ENV` never reach a generator — a path
    pointing at another checkout would render the wrong tree. When the worktree carries the
    core package (`src/clacoto/clacoto` or `src/clacoto/cct.py`), its `src` is the ONLY layer on the path: the `clacoto_tools.path`
    bootstrap reorders `sys.path` at startup, and a running-layer `src` left on the path as a
    fallback lands ABOVE the worktree's demoted `src`, so the generator would import the
    pre-merge running code and render the wrong registry (the alias-page drift the integrate
    loop hit). Only a repo WITHOUT the core — a namespace-only fake tree — falls back to the
    running layer, the same trick the layer's default check commands use. The installed tools
    distribution stays importable through the interpreter's own site-packages.
    """
    env = {key: value for key, value in os.environ.items()
           if key not in ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV', 'CLACOTO_PATH_ROOT')}
    tools = root / 'clacoto-tools'
    if ((root / 'src' / 'clacoto' / 'clacoto').is_dir()
            or (root / 'src' / 'clacoto' / 'cct.py').is_file()):
        paths = [str(root / 'src')]
        if tools.is_dir():
            paths.append(str(tools))
        paths.append(str(root))
        env['PYTHONPATH'] = ':'.join(paths)
        return env
    layer_src = str(Path(__file__).resolve().parents[1].parent)
    paths = [layer_src]
    if (Path(layer_src).parent / 'clacoto-tools').is_dir():
        paths.append(str(Path(layer_src).parent / 'clacoto-tools'))
    paths.extend((str(root / 'src'), str(root)))
    env['PYTHONPATH'] = ':'.join(paths)
    return env


def _run(argv: list, cwd: Path, env: dict) -> tuple:
    """One generator run: (return code, stdout, stderr); a timeout or OS refusal is a failure."""
    try:
        done = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, text=True,
                              timeout=DEPLOY_REGEN_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return 1, '', 'could not run the generator'
    return done.returncode, done.stdout or '', done.stderr or ''
