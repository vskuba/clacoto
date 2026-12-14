"""
The pip activation boot: what `clacoto.pth` runs at interpreter start.

The wheel puts ONE directory into site-packages (`clacoto/` — the layer tree) and
`clacoto.pth` next to it. The `.pth` carries two lines: a path line that puts
`site-packages/clacoto` on `sys.path` (the same place the layer root holds on
`PYTHONPATH` today), then `import clacoto_boot` — this file. The import lays the
floors (`hooks/`, `scripts/`, `tools/<topic>/`) through `clacoto_path` and installs
the same-name merge finder; the floors stand AFTER the existing entries, so the
project's own packages stay primary (`import config` finds the project's `config`).

Nothing here may raise: a broken layer must not break the interpreter. The whole
activation is one guarded import — `clacoto_path` is startup-cheap by design (only
`os`/`sys` at import), and a repeated import is a no-op.

`sitecustomize.py` is deliberately NOT shipped in the wheel: a top-level
`sitecustomize` inside site-packages would hijack (or race) the system one in every
interpreter of the machine. The `.pth` import line replaces it for the pip mode; the
checkout keeps `sitecustomize.py` for the `PYTHONPATH`/submodule mode, where the layer
root is on the path by the variable and no foreign `sitecustomize` is displaced.

The same two-line text activates a dev checkout (`project_.project_venv pth-install`
writes it with the checkout path instead of the relative `clacoto` line):
`clacoto_boot_pth_text` is the one place the format lives.
"""

# The activation file's name in site-packages — one name for the wheel and the dev mode.
CLACOTO_BOOT_PTH = 'clacoto.pth'
# The executable .pth line: `site` runs it at startup; the import does the whole setup.
CLACOTO_BOOT_LINE = 'import clacoto_boot'


def clacoto_boot_pth_text(path_line: str) -> str:
    """The two-line `clacoto.pth` text: a path line, then the boot import.

    Args:
        path_line: the layer root as the `.pth` path line — the relative `clacoto`
            for the wheel (`site` resolves it against the `.pth`'s own directory,
            site-packages), an absolute checkout path for the dev mode.

    Returns:
        str: the file content, newline-terminated.
    """
    return f'{path_line}\n{CLACOTO_BOOT_LINE}\n'


# The activation itself: one guarded import. `clacoto_path` lays the floors and installs
# the merge finder at import. Any failure is a silent skip — the interpreter carries on
# without the layer, never with a traceback at startup.
try:
    import clacoto_path  # noqa: F401,E402  — lays out the layers itself on import
except Exception:
    pass
