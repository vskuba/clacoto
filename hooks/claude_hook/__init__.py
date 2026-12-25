"""The former address of the core hooks: they live in `clacoto.hook_.claude_hook`.

An add-on released before the move imports `claude_hook.<module>`; the row in the alias registry
names the day this address goes.

Search: former claude_hook address, old hook module import
"""
from clacoto.hook_ import claude_hook as _home

__path__ = list(_home.__path__)
