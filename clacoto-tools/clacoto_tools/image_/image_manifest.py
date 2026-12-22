"""
A batch passport at birth: every created frame appends where it came from.

Search: image batch manifest, where a file came from seed workflow, find image by hash name time.
Documentation: image_manifest

"Restore yesterday's formula" once cost an hour of digging git log and /tmp:
file names stay silent, seed/workflow/box lived only in the writer's head. The
module plugs the hole from both sides: when a file is created a line with time,
batch, seed, workflow and pointers goes to the neighbouring manifest.json, and
"where is this file from" is one query by hash, name or time window.

It reads foreign manifests without rewriting them: a list of lines (photos) and
a "1".."16" dict (source) are the common shapes; what already lies there is edited.
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

MANIFEST = 'manifest.json'
IMAGE_MANIFEST_SHA = 8   # of the hash is enough: name+hash tell a batch's frames apart


def image_manifest_save(files, dest, **origin):
    """Append/update the passport lines; return them. The file is edited in place.

    Search: append or update passport lines in place, save image passport entries, update the manifest file

    A line: {file, t (UTC, ISO), sha} plus whatever the caller passes by keys
    (batch, seed, workflow, box, kps …). An existing line with the same name is
    updated with the caller's fields, not doubled.
    """
    rows, man = _read(dest)
    by_name = {r.get('file'): r for r in rows}
    done = []
    for f in map(Path, files):
        rec = by_name.get(f.name)
        if rec is None:
            rec = {'file': f.name}
            rows.append(rec)
        rec.update({'t': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                    'sha': _sha(f), **origin})
        done.append(rec)
    man.parent.mkdir(parents=True, exist_ok=True)
    man.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + '\n')
    return done


def image_manifest_find(target, name='', sha='', since='', until='', **fields):
    """Passport lines by name, hash, time (ISO) or origin fields; silent on empty.

    Search: passport lines by name hash time or origin, find manifest entries, search the image manifest
    """
    rows, _ = _read(target)
    out = []
    for r in rows:
        if name and Path(str(r.get('file', ''))).stem != Path(name).stem:
            continue
        if sha and not str(r.get('sha', '')).startswith(sha):
            continue
        t = str(r.get('t', ''))
        if since and t and t < since:
            continue
        if until and t and t > until:
            continue
        if any(r.get(k) != v for k, v in fields.items()):
            continue
        out.append(r)
    return out


def _sha(path, n=IMAGE_MANIFEST_SHA):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:n]


def _read(target):
    """The manifest as a list of lines: the dict form ("1".."16") collapses to lines."""
    p = Path(target)
    man = p if p.name == MANIFEST else p / MANIFEST
    if not man.exists():
        return [], man
    raw = json.loads(man.read_text())
    return (list(raw.values()) if isinstance(raw, dict) else raw), man


if __name__ == '__main__':
    ap = ToolArgumentParser(prog='image_manifest',
                                 description='batch passport: save/find')
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('save', help='append lines when creating files')
    s.add_argument('files', nargs='+')
    s.add_argument('--dest', required=True, help='a directory or a manifest')
    s.add_argument('--origin', default='{}', help='JSON of passport fields')
    f_ = sub.add_parser('find', help='where a file is from: hash/name/window/fields')
    f_.add_argument('target', help='a directory with manifest.json or the manifest itself')
    f_.add_argument('--name', default='')
    f_.add_argument('--sha', default='')
    f_.add_argument('--since', default='')
    f_.add_argument('--until', default='')
    ns = ap.parse_args()
    if ns.cmd == 'save':
        got = image_manifest_save(ns.files, ns.dest, **json.loads(ns.origin))
    else:
        got = image_manifest_find(ns.target, name=ns.name, sha=ns.sha,
                                 since=ns.since, until=ns.until)
    print(json.dumps(got, ensure_ascii=False, indent=1))
