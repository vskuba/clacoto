"""Dependencies from the requirements files — the single source, pins as written.

The package itself is declared in `pyproject.toml` (standard src layout, `packages.find`
under `src/`); this hook only feeds the dynamic `dependencies` / `optional-dependencies`:
`requirements.txt` → dependencies, the four halves → extras (`tools`, `doc`, `vision`,
`rerank`), `-r` includes resolved and duplicate pins dropped. The base requirements map onto
the `clacoto-tools` distribution and its extras; the requirements files stay beside this one
so a project's docker can still install them by path.
"""
import os
import re

from setuptools import setup

# The directory holding this file and the requirements files.
SOURCE_ROOT = os.path.dirname(os.path.abspath(__file__))
# The extras halves — the requirements files beyond the core, one extra per file.
EXTRA_HALVES = ('tools', 'doc', 'vision', 'rerank', 'dev')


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
    install_requires=_DEPENDENCIES,
    extras_require={half: _requirements_lines(f'requirements-{half}.txt', _DEPENDENCIES)
                    for half in EXTRA_HALVES},
)
