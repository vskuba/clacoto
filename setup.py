"""
The build hook: one `clacoto/` directory in site-packages, not a hundred top-level packages.

The layer's packages live on floors (`tools/<topic>/`, `hooks/`, `scripts/`), so a flat
install would scatter 90+ top-level names into site-packages. Instead the wheel ships
the whole tree under ONE directory (`clacoto/`) plus `clacoto.pth` at the wheel root:
the path line puts `site-packages/clacoto` on `sys.path`, the import line runs the boot
(`clacoto_boot`), which lays the floors after the existing entries — the same runtime
as the submodule + `PYTHONPATH` mode. The custom `build_py` below does the copying;
this file itself is not shipped.

The shipped tree: `tools/ hooks/ scripts/ docs/ config/` plus the root modules and data
(`clacoto_path.py`, `clacoto_boot.py`, `clacoto_cct.py`, `requirements*.txt`,
`.spell-allow`). Excluded: tests (`*_test.py`, `tests/`, `conftest.py`), plugin-only
files (`skills/`, `.claude-plugin/`, `.claude/`, the root `bin/` launcher — the console
script replaces it), `sitecustomize.py` (a top-level `sitecustomize` in site-packages
would hijack the system one; the `.pth` replaces it — see `clacoto_boot.py`),
`node_modules`, `__pycache__`, `.venv`. The sdist follows the same rules through
MANIFEST.in.

Dependencies come from the requirements files themselves — the single source, pins as
written: `requirements.txt` → dependencies, the four halves → extras (`tools`, `doc`,
`vision`, `rerank`), `-r` includes resolved and the core pins not repeated.

`pip install -e` is refused with a pointer to the dev-mode writer: setuptools' editable
path never runs this hook (measured), so an editable install would silently lay no floors.
"""
import os
import re
import sys

# The source tree this hook copies from — the directory holding this file. The PEP 517
# backend execs this file without the project directory on sys.path, so the boot module
# import below needs the root put there first (the same bootstrap the layer files use).
SOURCE_ROOT = os.path.dirname(os.path.abspath(__file__))
if SOURCE_ROOT not in sys.path:
    sys.path.insert(0, SOURCE_ROOT)

from setuptools import setup                                    # noqa: E402
from setuptools.command.build_py import build_py                # noqa: E402
from setuptools.command.editable_wheel import editable_wheel    # noqa: E402

from clacoto_boot import CLACOTO_BOOT_PTH, clacoto_boot_pth_text  # noqa: E402
# The shipped directories: the whole layer tree under its own names.
SHIP_DIRS = ('tools', 'hooks', 'scripts', 'docs', 'config')
# The shipped root files: the layout resolver, the boot, the console entry, the data.
SHIP_ROOT_FILES = ('clacoto_path.py', 'clacoto_boot.py', 'clacoto_cct.py', '.spell-allow',
                   'requirements.txt', 'requirements-tools.txt', 'requirements-doc.txt',
                   'requirements-vision.txt', 'requirements-rerank.txt')
# Directory names never shipped, at any depth: tests, foreign dependencies, caches.
SKIP_DIRS = {'tests', 'node_modules', '__pycache__', '.venv', '.git'}
# File names never shipped: the root test bootstrap (tests are `*_test.py`, below too).
SKIP_FILES = {'conftest.py'}
# The extras halves — the requirements files beyond the core, one extra per file.
EXTRA_HALVES = ('tools', 'doc', 'vision', 'rerank')


class ClacotoBuildPy(build_py):
    """Copy the shipped tree into `build_lib/clacoto` and write `clacoto.pth` at the wheel root."""

    def run(self):
        self.mkpath(self.build_lib)
        target = os.path.join(self.build_lib, 'clacoto')
        for rel in _shipped_files():
            dest = os.path.join(target, rel)
            self.mkpath(os.path.dirname(dest))
            self.copy_file(os.path.join(SOURCE_ROOT, rel), dest)
        with open(os.path.join(self.build_lib, CLACOTO_BOOT_PTH), 'w', encoding='utf-8') as fh:
            fh.write(clacoto_boot_pth_text('clacoto'))


class ClacotoEditableRefused(editable_wheel):
    """Refuse `pip install -e`: the editable path never runs the build hook, so no floors."""

    def run(self):
        raise SystemExit(
            'clacoto does not support pip install -e: setuptools editable installs never '
            'run the layer build hook, so no floors would be laid and imports would die. '
            'Dev mode instead: PYTHONPATH=<checkout> python3 -m project_.project_venv '
            'pth-install --venv <venv> (remove: pth-remove). See docs/clacoto.md, §2.')


def _shipped_files():
    """Relative paths of the shipped tree: the root files plus the five directories, pruned."""
    for name in SHIP_ROOT_FILES:
        if os.path.isfile(os.path.join(SOURCE_ROOT, name)):
            yield name
    for top in SHIP_DIRS:
        for base, dirs, files in os.walk(os.path.join(SOURCE_ROOT, top)):
            dirs[:] = sorted(d for d in dirs
                             if d not in SKIP_DIRS and not d.startswith('.'))
            for name in sorted(files):
                if name in SKIP_FILES or name.endswith(('_test.py', '.pyc')):
                    continue
                yield os.path.relpath(os.path.join(base, name), SOURCE_ROOT)


def _requirements_lines(name, core=()):
    """Requirement lines of a file: comments dropped, `-r` includes resolved, core not repeated."""
    out = []
    with open(os.path.join(SOURCE_ROOT, name), encoding='utf-8') as fh:
        for raw in fh:
            line = re.split(r'\s+#', raw.strip(), maxsplit=1)[0].strip()
            if not line or line.startswith('#'):
                continue
            if line.startswith('-r '):
                out.extend(_requirements_lines(line[3:].strip(), core))
                continue
            if line not in out and line not in core:
                out.append(line)
    return out


_DEPENDENCIES = _requirements_lines('requirements.txt')

setup(
    cmdclass={'build_py': ClacotoBuildPy, 'editable_wheel': ClacotoEditableRefused},
    install_requires=_DEPENDENCIES,
    extras_require={half: _requirements_lines(f'requirements-{half}.txt', _DEPENDENCIES)
                    for half in EXTRA_HALVES},
)
