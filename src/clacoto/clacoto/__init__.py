"""Clacoto core: the layer's own machinery, the first inhabitant of the nested namespace.

The core/tools split (`docs/clacoto.md`) separates what Clacoto does **to itself** —
tool search, projects, code checks, deploy — from the tools it offers. The core lives
here, `clacoto.clacoto.<pkg>`; tools stay at `src/clacoto/<pkg>/`. During the move the
old core packages (`tool_`, `project`, `code_`, `deploy_`, `cct`) answer to the name of
core where they stand; the boundary check treats both addresses as core.
"""
