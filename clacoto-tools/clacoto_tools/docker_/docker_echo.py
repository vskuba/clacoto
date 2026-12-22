"""The live code of the container: whether the file the started panel runs is the right one.

Search: does the container see my edit, is the file mounted or baked into the image, which code the started container runs
Documentation: docker_compose

After a python edit the panel is restarted — but which code did it bring up? Is the directory
mounted or is the image built with a copy of the edits — a question that each time was caught
by hand: `docker compose exec -T <service> grep -c 'edit mark' /app/...`. This
function states it as a number of matching lines: 0 — the container does not see the edit, the
import and the restart will not help, the edit was not live.

The counts are lines, not occurrences: the answer must be a number that is visible by eye
in the list, not yet another trace.
"""
from clacoto_tools.docker_.compose_x import compose_x


def docker_echo(path, must, *, service, app_dir='/app') -> dict:
    """How many lines of the file inside the service contain each edit mark.

    Search: count the edit marks inside the container file, check the live code of the container, is my edit visible to the service

    Args:
        path: the file path in the project (the one that was edited).
        must: the edit marks — the strings that must live in the file of the
            container (`['ge=1', 'steps']`).
        service: the name of the compose-stack service that runs this code
            (`app_uvicorn`, `app_photo_gen`, …).
        app_dir: the root of the code in the container (`/app`).

    Returns:
        {'file': path, 'service': service, 'matches': {mark: number}};
        the number is matching lines, and a file the container does not have gets null.
    """
    inside = f"{app_dir.rstrip('/')}/{path.lstrip('/')}"
    counts = {}
    for m in must:
        r = compose_x(service, ['grep', '-c', '-e', m, inside])
        counts[m] = int(r['output'].strip() or 0) if r['code'] in (0, 1) \
            and r['output'].strip().isdigit() else None
    return {'file': path, 'service': service, 'matches': counts}


if __name__ == '__main__':
    import argparse
    import json
    ap = argparse.ArgumentParser(
        description='How many lines contain each edit mark in the file inside the '
                    'service: 0 — the container does not see the edit.')
    ap.add_argument('path', help='the file path in the project (the one that was edited)')
    ap.add_argument('--must', action='append', default=[], required=True,
                    metavar='mark', help='an edit string, repeatable')
    ap.add_argument('--service', required=True,
                    help='the name of the service that runs this code')
    ns = ap.parse_args()
    out = docker_echo(ns.path, ns.must, service=ns.service)
    print(json.dumps(out, ensure_ascii=False))
    # The return code — how many marks the container did NOT see (null also counts as unseen).
    raise SystemExit(min(sum(1 for v in out['matches'].values() if not v), 125))