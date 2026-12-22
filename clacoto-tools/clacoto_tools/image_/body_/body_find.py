"""
A one-off round of searching for similar figures: sources → Instagram → a candidate rank.

Search: search for similar figures, find frames whose figure resembles the source, one round of body search
Documentation: image_body

No corpus: the passport of the source is computed once, each source hands out
posts (web_insta), posts are downloaded into a catalog, each candidate frame
gets its own passport and is checked against the source; a post with several
frames ranks by the average over its frames. The catalog is temporary by
default: a one-off run survives nothing, whatever might be indexed.

The source photos are optional: without them there is nothing to compare, and
then frames from the sources are returned as a list without a score
(`score: null`, `fields: []`) — the judge is the eye, not a guardian number.
The compare is switched on only by what came with the photo sources.
"""
import argparse
import asyncio
import contextlib
import json
import tempfile
from pathlib import Path

from clacoto_tools.image_.body_.body_ import body_passport
from clacoto_tools.image_.body_.body_compare import body_compare


async def body_find(photos: list[str], sources: list[str], out: str = '',
                    limit: int = 10, model_name: str = '',
                    concurrency: int = 6) -> dict:
    """Find frames in the sources whose figure resembles the sources' figure.

    Search: find frames with a resembling figure, search candidates by body similarity, rank frames by figure

    Args:
        photos: photo source files (the source passport is built from them);
            empty — nothing to compare, frames are returned as a list without a score
        sources: source URLs (Instagram profiles/posts — whatever web_insta reads)
        out: a catalog for downloaded candidates; empty — temporary (one-off run)
        limit: at most how many candidates to return
        model_name: a vision model with the service prefix; empty — the default
        concurrency: how many frames to download and read in parallel

    Returns:
        success: whether the rank was reached
        passport: the merged passport of the sources — an explanation of "what
            to look like"; without sources — empty, and `items` then come unranked
        conflicts: fields where the source frames disagreed
        items: [{pk, score, taken_at, files, fields, caveats}] ranked by
            similarity; fields — the candidate's per-field explanation before the human
        error: only when success=false
    """
    from clacoto_tools.web_.web_insta import web_insta_posts, web_insta_download

    src = None
    if photos:
        src = await body_passport(photos, model_name=model_name)
        if not src['success']:
            return {'success': False,
                    'error': f'the sources were not read: {src["error"]}'}

    with contextlib.ExitStack() as stack:
        dir_ = Path(out) if out else Path(
            stack.enter_context(tempfile.TemporaryDirectory(prefix='body_')))
        dir_.mkdir(parents=True, exist_ok=True)

        rows: list[dict] = []
        for url in sources:
            got = await web_insta_download(await web_insta_posts(url),
                                           str(dir_), concurrency)
            rows += [r for r in got if 'err' not in r]
        if not rows:
            return {'success': False, 'error': 'the sources gave not a single frame'}

        if src is None:
            # no sources — no passport, no compare, no vision reading of frames:
            # the list in feed order, the judge is the eye
            return {'success': True, 'passport': {}, 'conflicts': {},
                    'items': [{'pk': r['pk'] or Path(r['file']).stem,
                               'score': None, 'taken_at': r['taken_at'],
                               'files': [str(dir_ / r['file'])],
                               'fields': [], 'caveats': {}}
                              for r in rows[:limit]],
                    'skipped': []}

        sem = asyncio.Semaphore(concurrency)

        async def read(row: dict) -> dict:
            path = str(dir_ / row['file'])
            async with sem:
                r = await body_passport([path], model_name=model_name)
            cmp = body_compare(src['passport'], r['passport']) if r['success'] else None
            return {'file': path, 'pk': row.get('pk', ''),
                    'taken_at': row.get('taken_at', ''),
                    'cmp': cmp if cmp and cmp['score'] is not None
                    else (cmp or {'score': None}),
                    'error': r.get('error', '')}

        results = list(await asyncio.gather(*[read(r) for r in rows]))
        read_errors = [f"{r['file']}: {r['error']}" for r in results
                       if r['cmp']['score'] is None]

    per_pk: dict[str, list[dict]] = {}
    for r in results:
        if r['cmp']['score'] is not None:
            per_pk.setdefault(r['pk'] or r['file'], []).append(r)
    items = [{'pk': pk or cs[0]['pk'], 'score': round(
                  sum(c['cmp']['score'] for c in cs) / len(cs), 4),
              'taken_at': cs[0]['taken_at'], 'files': [c['file'] for c in cs],
              'fields': cs[0]['cmp']['fields'], 'caveats': cs[0]['cmp']['caveats']}
             for pk, cs in per_pk.items()]
    items.sort(key=lambda i: i['score'], reverse=True)
    return {'success': True, 'passport': src['passport'],
            'conflicts': src['conflicts'], 'items': items[:limit],
            'skipped': read_errors}


if __name__ == '__main__':
    p = argparse.ArgumentParser(
        description='A search over sources: source photos (optional) → passports '
                    '→ a candidate rank; without sources — the feed as is.')
    p.add_argument('photo', nargs='*', default=[],
                   help='photo source files; empty — a list without the compare')
    p.add_argument('--from-url', dest='from_url', action='append', required=True,
                   help='a source (Instagram profile/post); repeatable')
    p.add_argument('--out', default='', help='the candidate catalog; empty — temporary')
    p.add_argument('--limit', type=int, default=10, help='how many candidates to return')
    p.add_argument('--model', default='', help='a vision model with the service prefix')
    ns = p.parse_args()
    print(json.dumps(asyncio.run(body_find(
        ns.photo, ns.from_url, out=ns.out, limit=ns.limit,
        model_name=ns.model)), ensure_ascii=False, indent=1))
