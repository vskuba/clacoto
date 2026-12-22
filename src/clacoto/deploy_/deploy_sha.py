"""Deploying static files to surge and checking by hash: what was pushed is what is served.

Search: static site deploy check by hash, surge deploy sha256 comparison, verify the pushed file is what is served
Documentation: deploy_sha

`deploy_wait` and `deploy_proof` watch the live backend; a static site (an
exploration map, a report) has a different and shorter question: **did the file
arrive byte for byte**. By hand this is always the same seven-line chain:
`npx surge` with an npm cache bypass, then curl and sha256 of the local against
the served one — and the miss "pushed, but the old one is served from cache" is
caught only by this comparison. Here the chain is one call; the check goes over
all files of the directory, not only the index.

## What is here

* `deploy_sha_push` — push the directory to surge and compare each file's sha256
  with the served one.

⚠ Surge serves gzip — fetch with `Accept-Encoding` and compare the decoded;
comparing raw bytes bare is a lie for text files.
⚠ A foreign domain belongs to a foreign sandbox: a hash mismatch for one file —
check whether its hosting touched it (favicon, 404 page).
"""
import hashlib
import os
import subprocess

import httpx


def deploy_sha_push(directory: str, host: str, *, timeout: float = 60.0) -> dict:
    """Push the directory to surge and compare the served sha256 with the local one.

    Search: push directory to surge, compare served hash with the local file, deploy static files by sha256

    Args:
        directory: the local directory (flat or with subfolders).
        host: the deploy domain (`site.surge.sh`).
        timeout: seconds per file fetch.

    Returns:
        {'ok': pushed and everything matched, 'pushed': surge output in words,
         'files': [{'file','local','served'|'', 'match': bool,
                    'status': http-code|0}],
         'error': in words (empty on success)}
    """
    pushed, err = _sha_surge(directory, host)
    if err:
        return {'ok': False, 'pushed': pushed, 'files': [], 'error': err}
    files = []
    for root, _, names in os.walk(directory):
        for name in sorted(names):
            full = os.path.join(root, name)
            rel = os.path.relpath(full, directory).replace(os.sep, '/')
            local = hashlib.sha256(open(full, 'rb').read()).hexdigest()
            served, status = _sha_fetch(host, rel, timeout)
            files.append({'file': rel, 'local': local, 'served': served,
                          'status': status,
                          'match': bool(served) and served == local})
    bad = [f for f in files if not f['match']]
    return {'ok': bool(files) and not bad, 'pushed': pushed, 'files': files,
            'error': '' if not bad else
            'mismatch: ' + ', '.join(f['file'] for f in bad)}


def _sha_surge(directory: str, host: str) -> tuple:
    """One npx surge run; output by the tail, error in words."""
    env = dict(os.environ)
    cache = os.path.join(os.path.dirname(os.path.abspath(directory)),
                         '.npmcache')
    env['npm_config_cache'] = cache
    os.makedirs(cache, exist_ok=True)
    try:
        r = subprocess.run(['npx', '--yes', 'surge', directory, host],
                           capture_output=True, text=True, timeout=180, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        return '', f'{type(e).__name__}'
    out = (r.stdout or '') + (r.stderr or '')
    if r.returncode != 0:
        return out[-300:], f'surge returned {r.returncode}'
    return out[-300:], ''


def _sha_fetch(host: str, rel: str, timeout: float) -> tuple:
    """Fetch the file from the deploy (gzip-aware) → (sha256|'', http-code)."""
    try:
        r = httpx.get(f'https://{host}/{rel}', timeout=timeout,
                      follow_redirects=True, headers={'Accept-Encoding':
                                                      'gzip, deflate'},
                      proxy=None)
        if r.status_code != 200:
            return '', r.status_code
        return hashlib.sha256(r.content).hexdigest(), r.status_code
    except httpx.HTTPError:
        return '', 0


if __name__ == '__main__':
    import argparse

    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('directory')
    _P.add_argument('host')
    _C = _P.parse_args()
    _res = deploy_sha_push(_C.directory, _C.host)
    for _f in _res['files']:
        print(f"{'=' if _f['match'] else 'X'} {_f['file']:<28} "
              f"{_f['local'][:12]}… served={_f['served'][:12] or '—'}… "
              f"[{_f['status']}]")
    print('ERR' if _res['error'] else 'ok', _res['error'],
          _res['pushed'].strip().splitlines()[-1:] or '')
    raise SystemExit(0 if _res.get('ok') else 1)
