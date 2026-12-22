"""Collection state: from the manifest journal — a verdict on what is closed and what to finish.

Search: collection state from the manifest journal, which persona frames are closed, what to finish in the batch
Documentation: comfyui_gen

comfyui_gen writes the manifest as a journal of lines (one line per frame), while
the question about the collection is a state question: how many scenes are
already closed, which are scored and with what score, which frames are missing
entirely. The verdict is built from the persona's two files: scenes.dataset.json
(what should be) and collection/manifest.json (what is already generated).
"""
import json
from pathlib import Path


def comfyui_collection_status(persona_dir):
    """A line verdict on the persona's collection: closed, weak, no frames.

    Search: is the persona collection closed, collection verdict in one line, weak or missing frames of the batch

    persona_dir — the persona's catalog: scenes.dataset.json lies nearby, the
    lines in collection/manifest.json are placed by comfyui_gen. A scene with a
    face counts as closed only on a pass line; failed ones show with the best
    score — finish them off with seed+1000; a faceless one counts as closed on
    any line (there is never a score there).
    """
    d = Path(persona_dir)
    man = json.loads((d / 'collection' / 'manifest.json').read_text(encoding='utf-8'))
    scenes = json.loads((d / 'scenes.dataset.json').read_text(encoding='utf-8'))
    by_scene = {}
    for r in man:
        by_scene.setdefault(r['scene'], []).append(r)
    done, weak, gone = [], [], []
    for s in scenes:
        rows = by_scene.get(s['id'], [])
        scored = [r['score'] for r in rows if r.get('score') is not None]
        if not rows:
            gone.append(s['id'])
        elif not s.get('face_on', True) or any(r.get('pass') for r in rows):
            done.append(f"{s['id']} {max(scored):.2f}" if scored else s['id'])
        elif scored:
            weak.append(f"{s['id']} (best {max(scored):.2f})")
        else:
            weak.append(f"{s['id']} (no score)")
    return (f"the collection closed {len(done)}/{len(scenes)}"
            + (f"; finish off seed+1000: {', '.join(weak)}" if weak else '')
            + (f"; frames missing entirely: {', '.join(gone)}" if gone else ''))


if __name__ == '__main__':
    import argparse
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('persona_dir', help='the persona catalog: scenes.dataset.json + collection/')
    print(comfyui_collection_status(**vars(a.parse_args())))
