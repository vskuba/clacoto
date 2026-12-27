"""Universal tools layer used by the Clacoto core.

Search: clacoto_tools package, universal tools layer, tools version.

The regular package folder `clacoto_tools/` holds the universal tool packages; imports use the
canonical `clacoto_tools.<pkg>` addresses. Nothing heavy is imported here: the version is a
constant and each tool package loads its own dependencies on demand.
"""

__version__ = '1.0.12'

__all__ = ['__version__']
