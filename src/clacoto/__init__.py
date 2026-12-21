"""Clacoto: the shared tool layer, one importable package."""

# The core is a regular package again: install the compatibility alias finder before a caller
# can ask for a moved old address. The tools dependency is named directly; a missing tools
# distribution is reported by the imports that need it, never by package import itself.
try:
    from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_install
    clacoto_alias_path_install()
except Exception:                        # noqa: BLE001 — package import must stay failure-soft
    pass
