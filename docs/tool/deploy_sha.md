# Static deploy to surge and the hash check

> A static report (a reconnaissance map) does not wait for `deploy_wait`: the question is
> shorter — **did the file arrive byte for byte**. The chain `npx surge` + curl +
> sha256 by hand is seven lines; the "pushed, but an old copy is served from cache" miss
> is caught only by comparing hashes.

## How

```python
from deploy_.deploy_sha import deploy_sha_push

r = deploy_sha_push('.tmp/wt/site', 'site.surge.sh')
r['ok']        # pushed and all hashes matched
r['files']     # [{'file','local','served','match','status'}] over the directory
r['pushed']    # the tail of surge's output
```

The check — over **all** files of the directory, not only the index; `npx surge`
runs under `npm_config_cache` next to the directory, fetch with `Accept-Encoding`.

```bash
PYTHONPATH=. python3 -m clacoto.deploy_.deploy_sha .tmp/wt/site site.surge.sh
```

⚠ Surge serves gzipped — the decoded form is compared; a raw comparison
of raw bytes lies over text. ⚠ Someone else's domain is in someone else's sandbox's power:
if one file mismatched — check whether the hosting touched it (favicon, 404 page).