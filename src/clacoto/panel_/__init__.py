"""The panel skeleton has moved: `clacoto/panel_/` → `dashboard/src/panel/`.

The package is deliberately left empty — for a single line in the error. Without
it, the import raises `ModuleNotFoundError: No module named 'panel_'`, which
reads like a broken checkout: people go and re-download the submodule. With it,
it is obvious that things moved.

## Why it moved

The repository boundary runs along the subject matter, not the language:
`clacoto` is tools you use from anywhere (database, HTTP, ssh, browser),
`dashboard` is whole panel pages together with their Python. The panel
skeleton — login, users, settings, backup, static file serving — is the latter:
verified, not a single cron, worker or bot in any of the three projects calls
it, only the web process.

While it sat here, a split emerged: the settings knobs in the layer, the
settings page itself in the scaffold — exactly the "shared page incomplete in
each repository" problem the rule change was meant to eliminate.

## What a project that ends up here should do

```python
# was
from panel_.panel_auth import panel_auth_need
# now
from dashboard.src.panel.panel_auth import panel_auth_need
```

Function and constant names **did not change** — only the path. The rename is
mechanical:

    grep -rl 'panel_\\.panel_' --include=*.py . | xargs sed -i \\
        's/panel_\\.panel_/dashboard.src.panel.panel_/g'

⚠ The `dashboard` submodule pointer moves along with this — the modules live
there. Order: first `dashboard` (already pushed), then the imports, then deploy.
"""

raise ImportError(
    'panel_ moved to dashboard/src/panel: the import became '
    '`from dashboard.src.panel.panel_auth import ...` (same names, only the '
    'path changed). Details and the rename command are in this file\'s docstring.'
)
