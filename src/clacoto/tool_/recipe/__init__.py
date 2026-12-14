"""Stored recipes of the tool search: a task in words → a ready chain of functions.

A recipe is personal: it lives in a JSONL of the `.recipe/` folder in the root of the current
project (the folder ignores itself, it never goes into git), is searched before the lexical
output of `tool_find` and prints as a separate block on top.
"""