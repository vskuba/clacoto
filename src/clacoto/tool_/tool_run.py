"""
Run a module as `python -m`, but tell a crash apart from a refusal: an unhandled exception — code 70.

Search: run a module telling crash from refusal, unhandled exception is code 70, run a tool and classify the exit
Documentation: tool_usage

Python exits with code 1 both for `SystemExit(1)` and for an unhandled exception, so the code alone
does not say whether the tool answered "no" (transaction not found, report not publishable) or fell
with a traceback. The stats journal (`tool_usage`) counts them differently: a refusal is a working
answer, a crash is a defect. Here the module goes through `runpy` as `__main__`; `SystemExit`
passes through as is (any code), an unhandled exception prints the usual traceback and exits
`TOOL_RUN_CRASH` (`EX_SOFTWARE` from `sysexits.h`). A missing dependency is not a traceback but one
line with the module name and the fix command (`pip install -r requirements.txt` of the layer);
the code is the same `TOOL_RUN_CRASH`. Ctrl-C — 130, like the shell.

    python3 -m tool_.tool_run dashboard_.dashboard_tx <uuid> --env stage
"""
import runpy
import sys
import traceback

from clacoto_tools.config_.config_root import config_root_layer_checkout

TOOL_RUN_CRASH = 70        # EX_SOFTWARE: an internal program error
TOOL_RUN_INTERRUPT = 130   # 128 + SIGINT, as in the shell
# The layer's requirements: the fix command for a missing dependency points at them.
# They live only in a checkout — a wheel ships none, so the constant is None there and
# the fix command names the package instead of a path into `lib/pythonX`.
TOOL_RUN_REQUIREMENTS = config_root_layer_checkout(__file__)
if TOOL_RUN_REQUIREMENTS is not None:
    TOOL_RUN_REQUIREMENTS = TOOL_RUN_REQUIREMENTS / 'requirements.txt'


def tool_run(module: str, argv: list) -> int:
    """
    Run the module as `python3 -m module argv…`; return the exit code, a crash is `TOOL_RUN_CRASH`.

    Search: run a module as python m and return exit code, crash is a distinct code, run a tool distinguishing crash from refusal

    Args:
        module: dot-name (`db_.db_query`).
        argv: the module's arguments without its name.
    """
    sys.argv = [module, *argv]
    try:
        runpy.run_module(module, run_name='__main__', alter_sys=True)
    except SystemExit as stop:
        code = stop.code
        if code is None:
            code = 0
        elif isinstance(code, int):
            pass
        else:
            print(code, file=sys.stderr)  # `SystemExit('error: …')` — the same way Python prints it
            code = 1
    except KeyboardInterrupt:
        _print_doc_line(module, sys.stderr)
        return TOOL_RUN_INTERRUPT
    except ModuleNotFoundError as miss:  # an environment without the dependency: one line instead of a traceback
        if TOOL_RUN_REQUIREMENTS is not None:
            fix = f'{sys.executable} -m pip install -r {TOOL_RUN_REQUIREMENTS}'
        else:
            fix = f'{sys.executable} -m pip install clacoto  (a wheel install ships no requirements.txt)'
        print(f'{module}: module "{miss.name}" not found — install the dependencies: {fix}',
              file=sys.stderr)
        _print_doc_line(module, sys.stderr)
        return TOOL_RUN_CRASH
    except Exception:  # noqa: BLE001 — the module's purpose: any unhandled exception = a crash
        traceback.print_exc()
        _print_doc_line(module, sys.stderr)
        return TOOL_RUN_CRASH
    else:
        code = 0

    if code == 0:
        if any(str(arg) in ('-h', '--help') for arg in argv):
            _print_doc_line(module, sys.stdout)
    else:
        _print_doc_line(module, sys.stderr)
    return code


def _print_doc_line(module: str, stream) -> None:
    """Print the module's docs/tool page line after its output; silently nothing when it has none."""
    try:
        from clacoto.tool_.tool_catalog import (tool_catalog_doc_line,
                                                tool_catalog_module_documentation)
        line = tool_catalog_doc_line(tool_catalog_module_documentation(module))
    except Exception:                 # noqa: BLE001 — the page line never changes the run answer
        line = ''
    if line:
        print(line, file=stream)


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print('usage: python3 -m tool_.tool_run <module> [args…]', file=sys.stderr)
        sys.exit(2)
    sys.exit(tool_run(sys.argv[1], sys.argv[2:]))
