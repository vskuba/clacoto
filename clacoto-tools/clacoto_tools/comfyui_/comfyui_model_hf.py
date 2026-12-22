"""What a weight file asks from HF: size and sha256 from the repo API — before downloading.

Search: what a weight file expects from hugging face, expected size and sha256 before download, hf repo file metadata without fetching
Documentation: comfyui_gen

`comfyui_model_get` matches the downloaded against the expectation, but for two
evenings running the expectation came from curl: the repo tree-API, `lfs.oid`,
plus "Invalid username or password" from someone else's machine — so they
downloaded blind, and a stub with a tail that arrived was recognized only after
the fact. Here that pair of numbers — {'bytes', 'sha256'} — comes in one call,
exactly in the form `comfyui_model_get` expects.

There is no knowledge of a concrete project here: the repo and the path to the
file come from the caller.
"""
import json
import urllib.error
import urllib.request

HF_API = 'https://huggingface.co/api'


def comfyui_model_hf_expect(repo: str, file: str, *, ref: str = 'main',
                          token: str = '') -> dict:
    """The expectation of a file from an HF repo: download url, size, sha256 (lfs oid).

    Search: expected url size and sha of a hf file, hugging face lfs oid of a weight, verify a checkpoint against the repo

    Args:
        repo: the HF repository (`Comfy-Org/stable-diffusion-v1-5-archive`, …).
        file: the path to the file in the repo (`sd_xl_base_1.0.safetensors`, …).
        ref: branch/revision; empty — main.
        token: Bearer for private/gated repos (empty — without it).

    Returns:
        {'url': the resolve link, 'bytes': int, 'sha256': str, 'why': str} —
        `sha256` is empty for small files outside lfs (they have no hash in the
        API, the size is there); on an API failure the fields are empty and
        there is a word in 'why'.
    """
    url = f'{HF_API}/models/{repo}/tree/{ref}?recursive=true'
    req = urllib.request.Request(url)
    if token:
        req.add_header('Authorization', f'Bearer {token}')
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            listing = json.load(r)
    except Exception as e:
        return {'url': '', 'bytes': 0, 'sha256': '', 'why': f'the HF API is silent: {e}'}
    tail = file.rsplit('/', 1)[-1]
    entry = next((f for f in listing if f.get('path') == file), None) or next(
        (f for f in listing if f.get('path', '').rsplit('/', 1)[-1] == tail), None)
    if entry is None:
        return {'url': '', 'bytes': 0, 'sha256': '',
                'why': f'the file "{file}" is not in {repo}@{ref}'}
    return {'url': f'https://huggingface.co/{repo}/resolve/{ref}/'
            + urllib.request.quote(file),
            'bytes': entry.get('size', 0),
            'sha256': (entry.get('lfs') or {}).get('oid', ''),
            'why': '' if entry.get('lfs') else
            'the file is outside lfs — no sha in the API, check only the size'}


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        description='what a weight file asks from HF: size and sha256 before download — '
                    'exactly in the form comfyui_model_get expects.')
    ap.add_argument('repo', help='the HF repo')
    ap.add_argument('file', help='the path to the file in the repo')
    ap.add_argument('--ref', default='main', help='branch/revision')
    ap.add_argument('--token', default='', help='Bearer for gated repos')
    ns = ap.parse_args()
    print(json.dumps(comfyui_model_hf_expect(ns.repo, ns.file, ref=ns.ref,
                                           token=ns.token), ensure_ascii=False))
