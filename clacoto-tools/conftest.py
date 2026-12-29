"""The tools distribution adopts the shared test isolation itself: this file is the switch.

Session isolation — the temporary home, the clean console environment, the real-home watch, the
per-test cache reset and the per-worker memory report — lives once in
`clacoto_tools.tests_.tests_isolation`. A suite reaches it by NAMING it, never by finding the
package installed: an installed distribution used to load the plugin through a `pytest11` entry
point, and that silently switched the isolation on in every project of the machine where the
package happened to be installed. The entry point is gone; this line is the switch of this suite.

The line stands at module level and unconditional on purpose. Hidden inside `try:`/`if:` it is
skipped exactly on the machine where the package is absent — and there the suite would run against
the real home with a green report. `tests_isolation_adopt` (the `isolation` line of
`deploy_precheck`) reads this file and stops a deploy on such a branch; a suite whose conftest
cannot load the plugin simply refuses to start, which is the safe half.

The repository root owns the same line for the core suite (`/conftest.py`); running this member
from the repository root loads both and pytest dedupes them by name, so the line costs nothing
there and is load-bearing when the member is run on its own — `cd clacoto-tools && pytest`.

What the run gets, and what the suite must not do without it, is written in
`docs/tool/tests_isolation.md`; the OS-level line of defence, which holds even for a suite that
declares nothing, is `docs/tool/tests_sandbox.md`.
"""

pytest_plugins = ["clacoto_tools.tests_.tests_isolation"]
