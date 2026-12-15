"""`project_layout_test`: the old layout names are the tool-side reader's objects.

The reader itself moved to `config_.config_root` (the core/tools split); its scenes —
the file, the cache, the name guard — live in `config_/config_root_test.py`. Here only
the proof that the deprecated door re-exports the very same objects.
"""
from clacoto.config_ import config_root
from clacoto.project import project_layout


def test_alias_reexports_the_reader():
    """The deprecated layout door re-exports the reader function and constants themselves."""
    assert project_layout.project_layout is config_root.config_root_layout
    assert project_layout.PROJECT_LAYOUT_DEFAULTS is config_root.CONFIG_ROOT_LAYOUT_DEFAULTS
    assert project_layout.PROJECT_LAYOUT_FILE == config_root.CONFIG_ROOT_LAYOUT_FILE


def test_alias_reads_the_shipped_config():
    """Reading through the deprecated door gives the shipped defaults."""
    assert project_layout.project_layout() == config_root.CONFIG_ROOT_LAYOUT_DEFAULTS
