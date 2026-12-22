"""The detached worker entry for the creation loop's per-project verdict.

Search: loop verdict worker, background creation report worker, loop verdict worker entry,
compute matured candidates background process.
Documentation: tool_loop

`python -m clacoto.tool_.tool_loop_worker --root <project> --project <label>` builds the
project's verdict record, stores it atomically with its timestamp and releases the project
worker lock. A build failure stores an error record (so the next Stop journals the failure
instead of waiting forever) and exits non-zero. The entry is self-contained; a future common
hook background worker can call `tool_loop_verdict_compute` directly.
"""
import argparse
import sys
import time

from clacoto.clacoto.clacoto_background import clacoto_background_lock_release
from clacoto.tool_.tool_loop_verdict import (TOOL_LOOP_VERDICT_LOCK_STALE_S,
                                             tool_loop_verdict_compute,
                                             tool_loop_verdict_lock_path,
                                             tool_loop_verdict_save)


def tool_loop_worker_main(argv=None) -> int:
    """Parse the worker arguments, compute and store the verdict, release the lock.

    Search: loop verdict worker entry, detached background report worker, compute and store verdict.
    """
    parser = argparse.ArgumentParser(prog='clacoto.tool_.tool_loop_worker')
    parser.add_argument('--root', required=True)
    parser.add_argument('--project', default='')
    args = parser.parse_args(argv)
    now = time.time()
    root = args.root
    code = 0
    try:
        tool_loop_verdict_compute(root, args.project, now=now)
    except Exception as bad:  # noqa: BLE001 — the worker records its failure, never crashes silently
        code = 1
        print(f'{type(bad).__name__}: {bad}', file=sys.stderr)
        try:
            tool_loop_verdict_save(root, {
                'schema': 1, 'root': root, 'project': args.project, 'computed_t': now,
                'ok': False, 'error': f'{type(bad).__name__}: {bad}', 'seen': 0,
                'threshold': {}, 'threshold_warning': '', 'candidates': []})
        except Exception:  # noqa: BLE001 — an unwritable cache is already a failed run
            pass
    finally:
        clacoto_background_lock_release(str(tool_loop_verdict_lock_path(root)),
                                        TOOL_LOOP_VERDICT_LOCK_STALE_S, check_pid=True)
    return code


if __name__ == '__main__':
    raise SystemExit(tool_loop_worker_main())
