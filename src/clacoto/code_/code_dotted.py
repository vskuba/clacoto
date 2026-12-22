"""The dotted name of an AST node — an attribute chain read as `sys.exit`.

Search: dotted name of an ast node, attribute chain to dotted string, call target name from a syntax tree, resolve a dotted path in an ast, ast function name extraction
Documentation: code_change

Two tools needed the same walk: core's `code_lint` matches calls against a name
table, patterns' `deps_py` reads dotted references out of a module. The walk
lives here once — an attribute chain becomes the dotted text it spells, a bare
name stays itself, and anything else has no name to say, answering empty.

## ⚠ Only a chain rooted in a `Name` is a name

`f().x` and `a[0].b` end on a node that is not a name — a result, an element —
and answer empty: there is no dotted identity to match. A method chain rooted in
a variable (`self.store.save`) is a name; that is what callers match against.
"""
import ast


def code_dotted_name(node) -> str:
    """`sys.exit` for an attribute chain, the bare name for a name, `` for anything else.

    Search: dotted name of an ast node, attribute chain to dotted text, ast call target dotted path

    Args:
        node: an `ast` expression node — `ast.Call.func` of a call is the usual
            input; anything outside a name-rooted attribute chain, `None` included,
            is not a name.

    Returns:
        str: the dotted text the chain spells (`sys.exit`, `self.store.save`), the
        id of a bare name, `` for everything else.
    """
    parts = []

    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value

    if isinstance(node, ast.Name):
        parts.append(node.id)

        return '.'.join(reversed(parts))

    return ''
