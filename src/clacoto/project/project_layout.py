"""⚠ Deprecated alias: the layout reader moved to `clacoto.config_.config_root` (the core/tools split).

Search: project layout old name, layout reader deprecated alias, .clacoto folder names config.

The reader — the shipped `layout.json` (now in `clacoto/config_/`), the defaults, the
once-per-process cache — lives in `config_root` whole; the names here are the same
objects under the old names, so a consumer importing them from this module keeps
working. New code imports `config_.config_root` (`config_root_layout`,
`CONFIG_ROOT_LAYOUT_DEFAULTS`, `CONFIG_ROOT_LAYOUT_FILE`) — `docs/tool_pattern.md`.
"""
from clacoto.config_.config_root import (
    CONFIG_ROOT_LAYOUT_DEFAULTS as PROJECT_LAYOUT_DEFAULTS,
    CONFIG_ROOT_LAYOUT_FILE as PROJECT_LAYOUT_FILE,
    config_root_layout as project_layout,
)

__all__ = ['PROJECT_LAYOUT_DEFAULTS', 'PROJECT_LAYOUT_FILE', 'project_layout']
