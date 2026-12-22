"""
The pip `cct`: the console_scripts twin of the plugin's `bin/cct`.

Search: pip console entry cct, run clacoto tools from command line, cct command dispatcher
Documentation: cct

`bin/cct` walks cwd for the project, puts the project's tools and the layer on
`PYTHONPATH` and runs `clacoto.project.project_tools --root <project>`. A console script has
no `PYTHONPATH` step and — measured — no cwd on `sys.path` at all: the layer's
`config` would win over the project's own. So this entry puts the project FIRST on
`sys.path` before importing anything from the project: the root itself (the project's
top-level packages — `config` above all) and its tool directories (`.clacoto/tools/`
and the inherited ones), exactly the places `bin/cct` prepends. The layer itself is a
plain installed package (`clacoto` in site-packages) — no path bootstrap is needed.

The root comes from `clacoto.project.project_root()` — under pip that is the cwd walk
(`CLACOTO_PROJECT_ROOT` override, `.clacoto/` then `.git` markers, never a directory
inside site-packages); the resolver is the layer's own module and imports nothing from
the project. Outside pip (a checkout, the plugin clone) the same entry works too: the
root comes by place — or, when the cwd stands outside the checkout (the code borrowed
by `PYTHONPATH`), by the cwd; putting it first changes no order that mattered.

    cct find "one-off database query"      # the same commands as bin/cct
    cct <short-name> [args…]
"""
import sys


def cct_main(argv=None) -> int:
    """The `cct` console entry: find the project, put it first, dispatch to project_tools.

    Search: start the cct console command, dispatch a tool by module name, put the project first on sys.path

    Args:
        argv: the arguments after the command name; empty — `sys.argv[1:]`.

    Returns:
        int: the dispatcher's return code, passed through as it is.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    from clacoto_tools.config_.config_root import config_root_project_root
    from clacoto.project.project import clacoto_tool_dirs
    root = config_root_project_root()
    _cct_project_first(root, clacoto_tool_dirs(root))
    from clacoto.project.project_tools import project_tools_main
    return project_tools_main(['--root', str(root), *argv])


def _cct_project_first(root, tool_dirs) -> None:
    """Put the project root and its tool directories at the front of `sys.path`, in order.

    A console script starts without cwd on the path; the project's own packages must come
    before the installed layer so they win any same-named import. Entries are moved, not
    duplicated: one already standing is removed first. The root goes first, the tool
    directories after it — the order `bin/cct` writes into `PYTHONPATH`.
    """
    entries = [str(root), *(str(one) for one in tool_dirs)]
    for entry in reversed(entries):
        while entry in sys.path:
            sys.path.remove(entry)
        sys.path.insert(0, entry)


if __name__ == '__main__':
    sys.exit(cct_main())
