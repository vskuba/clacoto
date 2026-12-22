"""Tests of the graph check before the queue — offline: the node catalog is substituted, no network.

`comfyui_node_info` is replaced with a dict of contracts, so the check's words are
about the graph's structure, not the live farm. The second block is
`comfyui_graph_stale`: comparing the persona's copy with the template by content,
pure logic without network.
"""
import json

import clacoto_tools.comfyui_.comfyui_node as node_mod
from clacoto_tools.comfyui_.comfyui_graph import comfyui_graph_check, comfyui_graph_stale

# The fake catalog needs only this: the loader gives MODEL/VAE, the sampler expects MODEL.
CATALOG = {
    'LoadCheckpoint': {'node': 'LoadCheckpoint',
                       'required': {'ckpt_name': {'type': 'COMBO',
                                                 'values': ['sd.safetensors']}},
                       'optional': {}, 'outputs': ['MODEL', 'CLIP', 'VAE']},
    'LoadVae': {'node': 'LoadVae', 'required': {'vae_name': {'type': 'COMBO',
                                                             'values': ['v.safetensors']}},
                'optional': {}, 'outputs': ['VAE']},
    'Sampler': {'node': 'Sampler',
                'required': {'model': {'type': 'MODEL'}, 'seed': {'type': 'INT'}},
                'optional': {'denoise': {'type': 'FLOAT'}}, 'outputs': ['LATENT']},
}


# ————— comfyui_graph_check —————

def test_good_graph_fits_silently(monkeypatch, tmp_path):
    """The required is given, the line gives MODEL, the file is in enumerate — `fit: True` without words."""
    _farm(monkeypatch)
    graph = {'1': {'_cls': 'LoadCheckpoint', 'inputs': {'ckpt_name': 'sd.safetensors'}},
             '2': {'_cls': 'Sampler', 'inputs': {'model': ['1', 0], 'seed': '42'}}}
    assert comfyui_graph_check(graph) == {'fit': True, 'nodes': []}


def test_api_class_type_format_reads_same(monkeypatch):
    """The API form (`class_type`) reads the same as the project one (`_cls`)."""
    _farm(monkeypatch)
    graph = {'1': {'class_type': 'LoadCheckpoint',
                   'inputs': {'ckpt_name': 'sd.safetensors'}},
             '2': {'class_type': 'Sampler', 'inputs': {'model': ['1', 0], 'seed': '1'}}}
    assert comfyui_graph_check(graph)['fit'] is True


def test_graph_loaded_from_json_path(monkeypatch, tmp_path):
    """A path to json instead of dict — read from disk by the same call."""
    _farm(monkeypatch)
    p = tmp_path / 'graph.json'
    p.write_text(json.dumps({'1': {'_cls': 'Sampler',
                                   'inputs': {'model': 'MODEL', 'seed': '1'}}}),
                 encoding='utf-8')
    assert comfyui_graph_check(str(p))['fit'] is True


def test_missing_required_input_named(monkeypatch):
    """A required input is not given — a word about it and the expected type."""
    _farm(monkeypatch)
    res = comfyui_graph_check({'1': {'_cls': 'Sampler', 'inputs': {'model': 'MODEL'}}})
    assert res['fit'] is False
    assert 'required input "seed" is not given' in _why(res)
    assert 'INT' in _why(res)


def test_absent_optional_input_is_not_a_problem(monkeypatch):
    """An optional input is not given — the farm will substitute it; we stay silent (a working graph)."""
    _farm(monkeypatch)
    res = comfyui_graph_check({'1': {'_cls': 'Sampler',
                                     'inputs': {'model': 'M', 'seed': '1'}}})
    assert res == {'fit': True, 'nodes': []}


def test_unknown_input_of_that_node_rejected(monkeypatch):
    """An input is given that such a node does not have — we shout, not silently ignore."""
    _farm(monkeypatch)
    res = comfyui_graph_check({'1': {'_cls': 'Sampler', 'inputs': {'seed': '1',
                                                                   'model': 'MODEL',
                                                                   'weird': 5}}})
    assert 'the node has no input "weird"' in _why(res)


def test_line_wrong_type_named_both_sides(monkeypatch):
    """The line gives the wrong type — the words carry both the expected and the arrived one."""
    _farm(monkeypatch)
    graph = {'1': {'_cls': 'LoadVae', 'inputs': {'vae_name': 'v.safetensors'}},
             '2': {'_cls': 'Sampler', 'inputs': {'model': ['1', 0], 'seed': '1'}}}
    res = comfyui_graph_check(graph)
    assert 'the input expects MODEL, the line from "1" gives VAE' in _why(res)


def test_line_to_undeclared_node_flagged(monkeypatch):
    """A line to a nonexistent node — both the node and the input are named."""
    _farm(monkeypatch)
    res = comfyui_graph_check({'2': {'_cls': 'Sampler',
                                     'inputs': {'model': ['9', 0], 'seed': '1'}}})
    assert "2.model" in ' '.join(p['node'] for p in res['nodes'])
    assert 'the line comes from node "9", and there is no such node' in _why(res)


def test_marker_values_not_checked(monkeypatch):
    """The executor substitutes the value with the `__…__` marker — too early to compare."""
    _farm(monkeypatch)
    graph = {'1': {'_cls': 'LoadCheckpoint', 'inputs': {'ckpt_name': '__MODEL__'}},
             '2': {'_cls': 'Sampler', 'inputs': {'model': ['1', 0], 'seed': '__SEED__'}}}
    assert comfyui_graph_check(graph) == {'fit': True, 'nodes': []}


def test_file_absent_from_enumerate_lists_first_five(monkeypatch):
    """The file is absent in the loader's enumerate — "will not take" with a list of what is visible."""
    _farm(monkeypatch)
    res = comfyui_graph_check({'1': {'_cls': 'LoadCheckpoint',
                                     'inputs': {'ckpt_name': 'other.safetensors'}}})
    assert 'the farm does not see the file "other.safetensors"' in _why(res)
    assert 'sd.safetensors' in _why(res)


def test_unknown_class_reported_not_raised(monkeypatch):
    """The class is absent on the farm — the node lands in the problems list, no exception."""
    _farm(monkeypatch)
    res = comfyui_graph_check({'1': {'_cls': 'GhostNode', 'inputs': {}}})
    assert res['fit'] is False and 'not declared' in _why(res)


def test_node_without_class_flagged(monkeypatch):
    """A node without `_cls`/`class_type` — "node without a class", no further checks."""
    _farm(monkeypatch)
    res = comfyui_graph_check({'1': {'inputs': {'seed': '1'}}})
    assert _why(res) == 'node without a class'


def test_combo_input_accepts_line_of_listed_type(monkeypatch):
    """A COMBO input: a line typed from the value list — good (e.g. MODEL in LoRA)."""
    combo = dict(CATALOG, Loader={'node': 'Loader', 'required': {}, 'optional': {},
                                  'outputs': ['MODEL']})
    combo['Sampler'] = dict(CATALOG['Sampler'],
                            required={'model': {'type': 'COMBO', 'values': ['MODEL', 'CONDITIONING']},
                                      'seed': {'type': 'INT'}})
    _farm(monkeypatch, combo)
    graph = {'1': {'_cls': 'Loader', 'inputs': {}},
             '2': {'_cls': 'Sampler', 'inputs': {'model': ['1', 0], 'seed': '1'}}}
    assert comfyui_graph_check(graph)['fit'] is True


def test_combo_input_rejects_line_of_other_type(monkeypatch):
    """A COMBO input: a line typed outside the value list — the same mismatch wording."""
    combo = dict(CATALOG, Sampler=dict(
        CATALOG['Sampler'],
        required={'model': {'type': 'COMBO', 'values': ['CONDITIONING']},
                  'seed': {'type': 'INT'}}))
    _farm(monkeypatch, combo)
    graph = {'1': {'_cls': 'LoadCheckpoint', 'inputs': {'ckpt_name': 'sd.safetensors'}},
             '2': {'_cls': 'Sampler', 'inputs': {'model': ['1', 0], 'seed': '1'}}}
    res = comfyui_graph_check(graph)
    assert 'the input expects CONDITIONING, the line from "1" gives MODEL' in _why(res)


def test_both_problems_reported_together(monkeypatch):
    """Two nodes with different ailments — both named, not just the first met."""
    _farm(monkeypatch)
    res = comfyui_graph_check({'1': {'_cls': 'Sampler', 'inputs': {'model': 'MODEL'}},
                               '2': {'_cls': 'Ghost', 'inputs': {}}})
    assert len(res['nodes']) == 2


# ————— comfyui_graph_stale —————

def test_identical_copy_is_not_stale(tmp_path):
    """Copy = template — `same: True`, an empty diff list."""
    g = {'1': {'_cls': 'Sampler', 'inputs': {'seed': '__SEED__'}}}
    assert comfyui_graph_stale(g, json.loads(json.dumps(g))) == {'same': True, 'diffs': []}


def test_replaced_value_makes_copy_stale(tmp_path):
    """A value was moved by hand — the diff names the node, the input and both sides."""
    template = {'1': {'_cls': 'Sampler', 'inputs': {'seed': '1'}}}
    copy = {'1': {'_cls': 'Sampler', 'inputs': {'seed': '1001'}}}
    res = comfyui_graph_stale(template, copy)
    assert res['same'] is False
    [d] = res['diffs']
    assert d['node'] == '1' and d['field'] == 'seed'
    assert d['in_template'] == '1' and d['in_copy'] == '1001'


def test_class_difference_detected(tmp_path):
    """The node's class changed — this is a diff, marked by the `class` field."""
    res = comfyui_graph_stale({'1': {'_cls': 'Sampler', 'inputs': {}}},
                              {'1': {'_cls': 'KSamplerAdvanced', 'inputs': {}}})
    assert res['same'] is False
    assert res['diffs'][0]['field'] == 'class'
    assert res['diffs'][0]['in_template'] == 'Sampler'
    assert res['diffs'][0]['in_copy'] == 'KSamplerAdvanced'


def test_missing_node_lists_whole_loss(tmp_path):
    """A node is absent in the copy — the `field` says "whole node", the copy is empty."""
    res = comfyui_graph_stale({'1': {'_cls': 'Sampler', 'inputs': {}},
                               '2': {'_cls': 'VAEDecode', 'inputs': {}}},
                              {'1': {'_cls': 'Sampler', 'inputs': {}}})
    assert res['same'] is False
    [d] = res['diffs']
    assert d['node'] == '2' and d['field'] == 'whole node'
    assert d['in_template'] == 'present' and d['in_copy'] == ''


def test_extra_input_in_copy_detected(tmp_path):
    """The copy has an extra input — the diff is about it, the template side is empty."""
    res = comfyui_graph_stale({'1': {'_cls': 'Sampler', 'inputs': {'seed': '1'}}},
                              {'1': {'_cls': 'Sampler',
                                     'inputs': {'seed': '1', 'extra': 7}}})
    [d] = res['diffs']
    assert d['field'] == 'extra' and d['in_template'] == '' and d['in_copy'] == 7


def test_non_dict_sections_are_ignored(tmp_path):
    """Service non-dict sections (`_meta` as a string) do not breed false diffs."""
    res = comfyui_graph_stale({'1': {'_cls': 'S', 'inputs': {}}, 'title': 'a'},
                              {'1': {'_cls': 'S', 'inputs': {}}, 'title': 'b'})
    assert res['same'] is True


def _farm(monkeypatch, catalog=None):
    """The `comfyui_node_info` substitute: the contract from `catalog`, `ValueError` for foreign ones."""
    catalog = CATALOG if catalog is None else catalog

    def fake(name, base=''):
        if name not in catalog:
            raise ValueError(f'the node {name} is not declared on the farm')
        return catalog[name]

    monkeypatch.setattr(node_mod, 'comfyui_node_info', fake)


def _why(res):
    return ' | '.join(p['why'] for p in res['nodes'])
