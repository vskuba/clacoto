# deploy_sha — push a static site and prove it arrived byte for byte

> A static report (a reconnaissance map) does not wait for `deploy_wait`: the question is
> shorter — **did the file arrive byte for byte**. The chain `npx surge` + curl +
> sha256 by hand is seven lines; the "pushed, but an old copy is served from cache" miss
> is caught only by comparing hashes.

Search: surge static deploy hash check, pushed but cache serves old page, verify deployed files
match, static report to surge, deploy_sha_push python

## 1. Purpose and commands

```python
from deploy_.deploy_sha import deploy_sha_push

r = deploy_sha_push('.tmp/wt/site', 'site.surge.sh')
r['ok']        # pushed and all hashes matched
r['files']     # [{'file','local','served','match','status'}] over the directory
r['pushed']    # the tail of surge's output
```

```bash
PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_sha .tmp/wt/site site.surge.sh
```

## 2. How it works

The check runs over **all** files of the directory, not only the index; `npx surge` runs under
`npm_config_cache` next to the directory, and the fetch asks for `Accept-Encoding` so served and
local forms are comparable. A surge run gets 180 seconds, each file fetch — the `timeout`
argument, 60 by default. An empty directory never matches: `ok` is false when nothing was
pushed, with an empty mismatch list.

## 3. Known problems

* Surge serves gzipped — the decoded form is compared; comparing raw bytes lies about text.
* Someone else's domain is in someone else's sandbox's power: if one file mismatched, check
  whether the hosting touched it (favicon, 404 page).

## 4. Adjacent

Whether the running service is already on the new code — `deploy_.deploy_wait` and
`deploy_.deploy_proof` (change markers in the live loop), the deploy gate territory, not this page.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          984fce9d
deploy_proof  ac0652f0
deploy_sha    462aa1b7
deploy_wait   8d6cdda9
-->
