"""Node contract tests — offline: `/object_info` is substituted, the network is untouched.

The farm's live answer format is parsed: a list of strings is a file enumerate, a
list of non-strings is a COMBO with values, a dict as the second element —
`default`. Separately the word on an unknown node is checked: lying "the node
exists" would have meant silently running a foreign graph.
"""
import io
import json

import pytest

import clacoto_tools.comfyui_.comfyui_node as node_mod
from clacoto_tools.comfyui_.comfyui_node import comfyui_node_info, comfyui_node_sees


def test_string_input_type_has_no_enumerate(monkeypatch):
    """A type string (`MODEL`, `INT`) — an input with empty `values`: there is no file there."""
    _farm(monkeypatch, {'KSampler': {'input': {
        'required': {'seed': ['INT', {'default': 0}]},
        'optional': {'control_after_generate': ['randomize']}},
        'output': ['LATENT']}})
    info = comfyui_node_info('KSampler', 'http://farm:8188')
    assert info['node'] == 'KSampler'
    assert info['outputs'] == ['LATENT']
    assert info['required']['seed'] == {'type': 'INT', 'values': [], 'default': 0}
    # a value outside the list is the type itself: the farm returned a scalar default without wrapping
    assert info['optional']['control_after_generate'] == {'type': 'randomize', 'values': []}


def test_list_input_becomes_combo_with_values(monkeypatch):
    """A list of strings is an enumerate: type COMBO, the files are visible without a run."""
    _farm(monkeypatch, {'CheckpointLoaderSimple': {'input': {
        'required': {'ckpt_name': [['sd_xl.safetensors', 'flux.safetensors']]}},
        'output': ['MODEL', 'CLIP', 'VAE']}})
    info = comfyui_node_info('CheckpointLoaderSimple')
    entry = info['required']['ckpt_name']
    assert entry['type'] == 'COMBO'
    assert entry['values'] == ['sd_xl.safetensors', 'flux.safetensors']


def test_unknown_node_raises_with_words(monkeypatch):
    """No node on the farm — a `ValueError` in words, not an empty contract."""
    _farm(monkeypatch, {})
    with pytest.raises(ValueError) as e:
        comfyui_node_info('SUPIRApply', 'http://farm:8188')
    assert 'SUPIRApply' in str(e.value) and 'not declared' in str(e.value)


def test_node_without_inputs_section_gives_empty_contract(monkeypatch):
    """A node without the `input` section — empty required/optional, outputs in place."""
    _farm(monkeypatch, {'SomeNode': {'output': ['MODEL']}})
    info = comfyui_node_info('SomeNode')
    assert info['required'] == {} and info['optional'] == {}
    assert info['outputs'] == ['MODEL']


def test_url_joins_base_and_quotes_node_name(monkeypatch):
    """Address: base + `/object_info/`, the node name with a space is quoted."""
    seen = _farm(monkeypatch, {'Dual CLIP Loader': {'input': {}}})
    comfyui_node_info('Dual CLIP Loader', 'http://10.0.0.5:8188')
    assert seen == ['http://10.0.0.5:8188/object_info/Dual%20CLIP%20Loader']


def test_empty_base_falls_back_to_local_farm(monkeypatch):
    """Empty base — the module's default local farm."""
    seen = _farm(monkeypatch, {'AnyNode': {'input': {}}})
    comfyui_node_info('AnyNode')
    assert seen == [f'{node_mod.COMFYUI_NODE_BASE}/object_info/AnyNode']


def test_sees_finds_file_in_required_enumerate(monkeypatch):
    """The file is in a required input — visible, the input named and the enumerate length."""
    _farm(monkeypatch, {'LoraLoader': {'input': {
        'required': {'lora_name': [['a.safetensors', 'b.safetensors']]}}}})
    assert comfyui_node_sees('LoraLoader', 'b.safetensors') == \
        {'visible': True, 'input': 'lora_name', 'values': 2}


def test_sees_checks_optional_after_required(monkeypatch):
    """The file is only in an optional input — still visible, the input named correctly."""
    _farm(monkeypatch, {'Loader': {'input': {
        'required': {'ckpt_name': ['sd.safetensors']},
        'optional': {'extra_name': [['x.safetensors']]}}}})
    assert comfyui_node_sees('Loader', 'x.safetensors') == \
        {'visible': True, 'input': 'extra_name', 'values': 1}


def test_sees_says_no_for_absent_file(monkeypatch):
    """The file is in no enumerate — `visible: False` and an empty input."""
    _farm(monkeypatch, {'Loader': {'input': {
        'required': {'ckpt_name': [['sd.safetensors']]}}}})
    assert comfyui_node_sees('Loader', 'other.safetensors') == \
        {'visible': False, 'input': '', 'values': 0}


class _Resp:
    """The `/object_info` answer: a context manager with JSON inside."""

    def __init__(self, body):
        self._body = io.BytesIO(json.dumps(body).encode('utf-8'))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body.read()


def _farm(monkeypatch, body):
    """The `urlopen` substitute: returns `body`; returns the list of requested addresses."""
    seen = []

    def fake(url, timeout=None):
        seen.append(url)
        return _Resp(body)

    monkeypatch.setattr(node_mod.urllib.request, 'urlopen', fake)
    return seen
