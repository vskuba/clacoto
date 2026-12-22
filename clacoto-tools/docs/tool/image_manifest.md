# Image batch manifest — where a created frame came from

> Every created frame appends a line with time, hash and whatever origin the caller knows;
> finding a frame by name, hash, time window or origin field is one query.

Search: image batch manifest, where a file came from, find an image by hash or time, record seed workflow for a frame

## 1. Purpose

File names stay silent about seed, workflow and box. `image_manifest` writes a neighbouring
`manifest.json` when a frame is born and answers "where is this file from" later. It reads foreign
manifests without rewriting their shape: a list of lines and a `"1".."16"` dictionary both work.

## 2. How to run

```bash
python3 -m clacoto_tools.image_.image_manifest save shot.png --dest out/ \
    --origin '{"batch": "spring", "seed": 42, "workflow": "swap"}'
python3 -m clacoto_tools.image_.image_manifest find out/ --name shot --since 2026-01-01T00:00:00+00:00
python3 -m clacoto_tools.image_.image_manifest find out/ --sha a1b2c3d4
```

```python
from clacoto_tools.image_.image_manifest import image_manifest_save, image_manifest_find

image_manifest_save(['shot.png'], 'out/', batch='spring', seed=42, workflow='swap')
rows = image_manifest_find('out/', name='shot', sha='a1b2c3d4')
```

## 3. How it works

A line is `{file, t, sha}` plus the caller's fields. `t` is UTC ISO time; `sha` is the first
8 hex digits of the file hash. An existing line with the same `file` name is updated, not duplicated.
`find` filters by name (stem), hash prefix, ISO time window and any extra field; an empty manifest
gives an empty list, not an error. The CLI exposes only name, sha, since and until; extra field
filters are keyword arguments in Python. `find` accepts both the list and dict shapes;
`save` always writes the list shape.

## 4. Known problems

1. **A short hash is enough to tell frames apart**, but `--sha` matches a prefix, not a full hash.
2. **The manifest is edited in place.** Two writers at once lose one line; write from one batch at
   a time.
3. **The file name is the key.** Renaming a frame breaks the link to its line.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          bd46a0cf
image_manifest ff34a436
-->
