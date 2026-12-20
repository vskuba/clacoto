"""Tests of the weights inventory and fetching — offline: files in tmp_path, network substituted.

Files are written for real (8-byte header length + JSON), so `file_check` works
with its own code, not a fake: it checks the empty file, the stub and the hash
itself. `urlretrieve` is substituted — we download from a tap function, not from
the network.
"""
import hashlib
import os
import struct

import pytest

import clacoto_tools.comfyui_.comfyui_model as model_mod
from clacoto_tools.comfyui_.comfyui_model import comfyui_model_get, comfyui_model_present

# The safetensors header: 8 bytes of length + JSON; then — an arbitrary body.
ST_HEAD = b'{"meta":{}}'


# ————— comfyui_model_present —————

def test_present_lists_file_with_size_and_intact(tmp_path):
    """A whole file under the pattern: name, weight, intact=True, empty why."""
    f = _st(tmp_path / 'visionViT-H_fp16.safetensors')
    got = comfyui_model_present(str(tmp_path), '*ViT*')
    assert got['total'] == 1
    [row] = got['found']
    assert row == {'file': 'visionViT-H_fp16.safetensors', 'bytes': f.stat().st_size,
                   'intact': True, 'why': '', 'dest': ''}


def test_present_flags_empty_file_as_stub(tmp_path):
    """A 0-byte empty file — intact=False with the word \"empty file\" (that very stub)."""
    (tmp_path / 'lorap_last.safetensors').write_bytes(b'')
    [row] = comfyui_model_present(str(tmp_path), '*.safetensors')['found']
    assert row['intact'] is False and row['why'] == 'placeholder'


def test_present_flags_short_file_as_truncated(tmp_path):
    """The file is shorter than the safetensors header promises — \"stub\"."""
    p = tmp_path / 'cut.safetensors'
    p.write_bytes(struct.pack('<Q', 4096) + ST_HEAD)
    [row] = comfyui_model_present(str(tmp_path), '*.safetensors')['found']
    assert row['intact'] is False and row['why'].startswith('stump')


def test_present_pattern_excludes_other_files(tmp_path):
    """Only matching names fall under the pattern, the order is sorted."""
    _st(tmp_path / 'a_vit.safetensors')
    _st(tmp_path / 'z_vit.safetensors')
    _st(tmp_path / 'clip.safetensors')
    (tmp_path / 'notes.txt').write_text('x')
    got = comfyui_model_present(str(tmp_path), '*vit*')
    assert [f['file'] for f in got['found']] == ['a_vit.safetensors', 'z_vit.safetensors']
    assert got['total'] == 2


def test_present_shows_symlink_destination(tmp_path):
    """Symlink: dest is the link's target, integrity counts by the target file."""
    _st(tmp_path / 'real.safetensors')
    (tmp_path / 'ViT.H.14.safetensors').symlink_to('real.safetensors')
    rows = {f['file']: f for f in comfyui_model_present(str(tmp_path), '*.safetensors')['found']}
    assert rows['ViT.H.14.safetensors']['dest'] == 'real.safetensors'
    assert rows['ViT.H.14.safetensors']['intact'] is True


def test_alias_created_pointing_to_first_intact(tmp_path):
    """No alias, a whole file exists — the symlink is pulled in, status \"created\"."""
    _st(tmp_path / 'a_source.safetensors')
    got = comfyui_model_present(str(tmp_path), '*.safetensors', alias='ViT.H.14.safetensors')
    assert got['alias']['status'] == 'created'
    assert got['alias']['target'] == 'a_source.safetensors'
    link = tmp_path / 'ViT.H.14.safetensors'
    assert link.is_symlink() and os.readlink(link) == 'a_source.safetensors'


def test_alias_already_exists_left_alone(tmp_path):
    """The symlink is already there — nobody touches it, status \"was\"."""
    _st(tmp_path / 'a_source.safetensors')
    _st(tmp_path / 'b_other.safetensors')
    (tmp_path / 'alias.safetensors').symlink_to('b_other.safetensors')
    got = comfyui_model_present(str(tmp_path), '*.safetensors', alias='alias.safetensors')
    assert got['alias'] == {'name': 'alias.safetensors', 'target': 'b_other.safetensors',
                            'status': 'was'}
    assert os.readlink(tmp_path / 'alias.safetensors') == 'b_other.safetensors'


def test_alias_without_intact_file_reports_nothing_to_link(tmp_path):
    """Under the pattern only broken ones — the alias is not created, status in words."""
    (tmp_path / 'empty.safetensors').write_bytes(b'')
    got = comfyui_model_present(str(tmp_path), '*.safetensors', alias='alias.safetensors')
    assert got['alias']['status'] == 'no whole file'
    assert not (tmp_path / 'alias.safetensors').exists()


def test_alias_absent_when_not_requested(tmp_path):
    """Empty alias — the `alias` section is empty, the file part is unaffected."""
    _st(tmp_path / 'x.safetensors')
    assert comfyui_model_present(str(tmp_path), '*.safetensors')['alias'] == {}


def test_get_renames_downloaded_intact_file(tmp_path, monkeypatch):
    """The whole thing downloaded — the file is in place under the wanted name, .part is gone."""
    folder = tmp_path / 'models'
    blob = struct.pack('<Q', len(ST_HEAD)) + ST_HEAD + b'w' * 16
    _crane(monkeypatch, lambda dst: open(dst, 'wb').write(blob))
    got = comfyui_model_get(str(folder), 'https://hf/x/model.safetensors')
    assert got['intact'] is True and got['bytes'] == len(blob)
    assert got['file'] == str(folder / 'model.safetensors')
    assert (folder / 'model.safetensors').is_file()
    assert not (folder / 'model.safetensors.part').exists()


def test_get_name_defaults_to_last_url_segment(tmp_path, monkeypatch):
    """No name given — the last URL segment is taken."""
    folder = tmp_path / 'm'
    _crane(monkeypatch, lambda dst: open(dst, 'wb').write(struct.pack('<Q', len(ST_HEAD)) + ST_HEAD))
    got = comfyui_model_get(str(folder), 'https://hf/repo/resolve/main/flux-dev.safetensors')
    assert got['file'] == str(folder / 'flux-dev.safetensors')


def test_get_explicit_name_wins_over_url(tmp_path, monkeypatch):
    """A given name — the file lands under it, even if the URL calls it differently."""
    folder = tmp_path / 'm'
    _crane(monkeypatch, lambda dst: open(dst, 'wb').write(struct.pack('<Q', len(ST_HEAD)) + ST_HEAD))
    got = comfyui_model_get(str(folder), 'https://hf/repo/main/whatever.safetensors',
                            name='ViT-H.safetensors')
    assert os.path.basename(got['file']) == 'ViT-H.safetensors'


def test_get_size_mismatch_rejected_without_touching_folder(tmp_path, monkeypatch):
    """The size did not match — intact=False in words, the target file is absent."""
    folder = tmp_path / 'm'
    _crane(monkeypatch, lambda dst: open(dst, 'wb').write(b'x' * 10))
    got = comfyui_model_get(str(folder), 'https://hf/x/f.bin', size=999)
    assert got['intact'] is False and got['file'] == '' and 'size' in got['why']
    assert not (folder / 'f.bin').exists()


def test_get_hash_mismatch_rejected(tmp_path, monkeypatch):
    """The hash does not match — a word about the hash, the file does not get into play."""
    folder = tmp_path / 'm'
    _crane(monkeypatch, lambda dst: open(dst, 'wb').write(b'x' * 10))
    got = comfyui_model_get(str(folder), 'https://hf/x/f.bin',
                            sha256='ff' * 32)
    assert got['intact'] is False and 'hash' in got['why']


def test_get_download_exception_cleans_partial(tmp_path, monkeypatch):
    """The download threw midway — the .part stub is removed, why says \"did not download\"."""
    folder = tmp_path / 'm'

    def half_then_die(dst):
        open(dst, 'wb').write(b'x' * 5)
        raise OSError('connection reset')

    _crane(monkeypatch, half_then_die)
    got = comfyui_model_get(str(folder), 'https://hf/x/f.bin')
    assert got['intact'] is False and got['file'] == ''
    assert 'did not download' in got['why'] and not (folder / 'f.bin.part').exists()


def test_get_sha256_match_passes(tmp_path, monkeypatch):
    """A matching sha256 — integrity confirmed by hash, not only by size."""
    folder = tmp_path / 'm'
    blob = struct.pack('<Q', len(ST_HEAD)) + ST_HEAD + b'data'
    _crane(monkeypatch, lambda dst: open(dst, 'wb').write(blob))
    got = comfyui_model_get(str(folder), 'https://hf/x/f.bin',
                            sha256=hashlib.sha256(blob).hexdigest())
    assert got['intact'] is True


def test_get_failed_check_removes_partial_file(tmp_path, monkeypatch):
    """A stub that failed the check must not stay in the folder (docstring)."""
    folder = tmp_path / 'm'
    _crane(monkeypatch, lambda dst: open(dst, 'wb').write(b''))
    got = comfyui_model_get(str(folder), 'https://hf/x/f.bin')
    assert got['intact'] is False
    assert not (folder / 'f.bin.part').exists()


def _st(path, body: bytes = b'\x00' * 8):
    """A whole .safetensors: the header length, the JSON head, the body."""
    path.write_bytes(struct.pack('<Q', len(ST_HEAD)) + ST_HEAD + body)
    return path


def _junk(path, n=4):
    """A stub under the same extension: not safetensors at all."""
    path.write_bytes(b'\x01' * n)
    return path


# ————— comfyui_model_get —————

def _crane(monkeypatch, writer):
    """The `urlretrieve` substitute: `writer(dst)` writes (or throws) to the target path."""
    def fake(url, dst):
        writer(dst)
    monkeypatch.setattr(model_mod.urllib.request, 'urlretrieve', fake)
