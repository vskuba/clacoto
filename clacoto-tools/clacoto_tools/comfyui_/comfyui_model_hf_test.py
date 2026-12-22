"""Tests of the HF file expectation — offline: the tree-API is substituted, no network.

The listing parse is checked: the exact path match, the fallback by file name,
lfs.oid as sha256, the resolve link with the quoted path. Separately — the word
on an API failure and the Bearer header for gated repos.
"""
import json

import clacoto_tools.comfyui_.comfyui_model_hf as hf_mod
from clacoto_tools.comfyui_.comfyui_model_hf import comfyui_model_hf_expect


def test_lfs_file_gives_url_size_and_sha(monkeypatch):
    """An lfs file: exact path, size and sha from lfs.oid, the resolve link assembled."""
    _api(monkeypatch, [{'path': 'sd_xl.safetensors', 'size': 6938000000,
                        'lfs': {'oid': 'a' * 64, 'size': 6938000000}}])
    got = comfyui_model_hf_expect('stabilityai/sd_xl', 'sd_xl.safetensors')
    assert got == {'url': 'https://huggingface.co/stabilityai/sd_xl/resolve/'
                         'main/sd_xl.safetensors',
                   'bytes': 6938000000, 'sha256': 'a' * 64, 'why': ''}


def test_matched_by_tail(monkeypatch):
    """No exact path — a match by file name in any repo folder will do."""
    _api(monkeypatch, [{'path': 'diffusers/pytorch/weight.safetensors',
                        'size': 10, 'lfs': {'oid': 'b' * 64}}])
    got = comfyui_model_hf_expect('repo/x', 'weight.safetensors')
    assert got['sha256'] == 'b' * 64 and got['bytes'] == 10


def test_exact_path_wins_over_tail_match(monkeypatch):
    """One name in two folders — the record with the exact path is taken, not the first met."""
    _api(monkeypatch, [{'path': 'sub/model.safetensors', 'size': 1,
                        'lfs': {'oid': 'old'}},
                       {'path': 'model.safetensors', 'size': 2,
                        'lfs': {'oid': 'fresh'}}])
    got = comfyui_model_hf_expect('r', 'model.safetensors')
    assert got['sha256'] == 'fresh' and got['bytes'] == 2


def test_non_lfs_file_warns_size_only(monkeypatch):
    """A small file outside lfs: sha is empty, why warns to check only the size."""
    _api(monkeypatch, [{'path': 'tiny.bin', 'size': 512}])
    got = comfyui_model_hf_expect('r', 'tiny.bin')
    assert got['sha256'] == '' and got['bytes'] == 512
    assert 'outside lfs' in got['why']


def test_absent_file_named_with_repo_and_ref(monkeypatch):
    """The file is absent in the listing — a word with the name, repo and ref; the fields are empty."""
    _api(monkeypatch, [{'path': 'other.bin', 'size': 1}])
    got = comfyui_model_hf_expect('r', 'ghost.safetensors', ref='v2')
    assert got['url'] == '' and got['bytes'] == 0
    assert 'ghost.safetensors' in got['why'] and 'r@v2' in got['why']


def test_api_failure_words_not_traceback(monkeypatch):
    """HTTPError from the API — the fields are empty, why starts with \"the HF API is silent\"."""
    _api(monkeypatch, raises=OSError('401 Unauthorized'))
    got = comfyui_model_hf_expect('private/repo', 'f.safetensors')
    assert got['url'] == '' and got['bytes'] == 0 and got['sha256'] == ''
    assert got['why'].startswith('the HF API is silent') and '401' in got['why']


def test_token_rides_as_bearer_header(monkeypatch):
    """Token given — the request carries Authorization: Bearer; without it — no header."""
    seen = _api(monkeypatch, [])
    comfyui_model_hf_expect('r', 'f', token='secret-tok')
    assert seen[0].get_header('Authorization') == 'Bearer secret-tok'
    comfyui_model_hf_expect('r', 'f')
    assert seen[1].get_header('Authorization') is None


def test_ref_and_quoted_path_in_api_and_urls(monkeypatch):
    """The ref is in the API address; the path with a space in the resolve link — quoted."""
    seen = _api(monkeypatch, [{'path': 'a b/f.bin', 'size': 4, 'lfs': {'oid': 'c'}}])
    got = comfyui_model_hf_expect('org/r', 'a b/f.bin', ref='rev%42')
    assert '/tree/rev%42?recursive=true' in seen[0].full_url
    assert got['url'].endswith('a%20b/f.bin')


def _api(monkeypatch, listing=None, raises=None):
    """The `urlopen` substitute: returns `listing` as the HF tree (or throws `raises`).

    Returns the list of Request objects the network was called with.
    """
    seen = []

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps(listing).encode()

    def fake(req, timeout=None):
        seen.append(req)
        if raises:
            raise raises
        return _Resp()

    monkeypatch.setattr(hf_mod.urllib.request, 'urlopen', fake)
    return seen
