"""Clacoto core: the layer's own machinery, the first inhabitant of the nested namespace.

The core/tools split (`docs/guide/clacoto.md`) separates what Clacoto does **to itself** —
tool search, projects, code checks, deploy — from the tools it offers. The core lives
here, `clacoto.clacoto.<pkg>`; tools stay at `src/clacoto/<pkg>/`. During the move the
old core packages (`tool_`, `project`, `code_`, `deploy_`, `cct`) answer to the name of
core where they stand; the boundary check treats both addresses as core.
"""


# Protect the machine's real settings file from tests, sandboxes and ad-hoc probes: the store
# owns the writer, this checkout owns the guard around it. Failure-soft so a tools-only import
# still works; the guard itself decides at write time whether this process is guarded.
try:
    from clacoto.clacoto.clacoto_settings_guard import clacoto_settings_guard_install
    clacoto_settings_guard_install()
except Exception:  # noqa: BLE001 — an import-time guard must never break the package
    pass
