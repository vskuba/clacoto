"""The farm's node contracts: what a node requires, returns and which files it sees.

Search: farm node contracts, what a node requires and returns, which files the loader sees
Documentation: comfyui_gen

A graph made for one base silently rides into the queue with a cond from another:
for flux an empty cond worked, SDXL demands a pooled tensor — and the run dies
after two mounted tries with the words `KSampler: 'pooled_output'`, not before
sending. The same class of questions to a foreign graph without a run: is it a
u-net or a patch (a patch outputs MODEL_PATCH, and `UNETLoader` does not cook
it), is the file name visible in the loader's enumerate, which type does the
needed input expect. All answers are in the farm's /object_info; here they come
in one call instead of a urllib heredoc per node.

There is no knowledge of a concrete project here: the node name and the farm
address come from the caller.
"""
import json
import urllib.error
import urllib.request

# The farm is local by default — as in `comfyui_gen`; the caller gives a foreign address.
COMFYUI_NODE_BASE = 'http://127.0.0.1:8188'


def comfyui_node_info(name: str, base: str = '') -> dict:
    """The node's contract from the farm: inputs with types and enumerate files, outputs.

    Search: contract of a comfyui node, node inputs types and enumerate files, what a node takes and outputs

    Args:
        name: the class name (`SUPIRApply`, `CheckpointLoaderSimple`, …).
        base: the ComfyUI address; empty — `COMFYUI_NODE_BASE`.

    Returns:
        {'node': str, 'required': {name: input}, 'optional': {name: input},
        'outputs': [types]}, where an input is {'type': str|[], 'values': [] (if
        an enumerate file; else ''), 'default': what exists}. For enum inputs
        'values' is that very list: it shows the file is visible to the loader
        without a run. `ValueError` in words — if the farm has no such node:
        checking a graph with a foreign farm silently would have been a lie.
    """
    base = base or COMFYUI_NODE_BASE
    url = f'{base}/object_info/{urllib.request.quote(name)}'
    with urllib.request.urlopen(url, timeout=15) as r:
        body = json.load(r)
    node = body.get(name)
    if node is None:
        raise ValueError(f'the node "{name}" is not declared on the farm {base}; '
                         'ask the name from /object_info in full')
    inputs = {'required': {}, 'optional': {}}
    for label in ('required', 'optional'):
        for field, v in (node.get('input', {}).get(label, {}) or {}).items():
            kind = v[0] if isinstance(v, list) and v else v
            extra = v[1] if isinstance(v, list) and len(v) > 1 and v[1] else {}
            entry = ({'type': kind, 'values': []} if isinstance(kind, str)
                     else {'type': 'COMBO', 'values': kind})
            if 'default' in extra:
                entry['default'] = extra['default']
            inputs[label][field] = entry
    return {'node': name, 'outputs': node.get('output', []), **inputs}


def comfyui_node_sees(name: str, file: str, base: str = '') -> dict:
    """Whether the loader sees this file (the name in the enumerate of its inputs) — without a run.

    Search: does the loader see this file, file in the enumerate of node inputs, can the node pick this checkpoint without a run

    Args:
        name: the loader node's class name.
        file: the file name, as it is written in the graph's input.
        base: the ComfyUI address; empty — `COMFYUI_NODE_BASE`.

    Returns:
        {'visible': bool, 'input': the input name, 'values': the enumerate
        length} — it shows exactly where the name was found; if not found,
        `input` is empty.
    """
    info = comfyui_node_info(name, base)
    for label in ('required', 'optional'):
        for field, entry in info[label].items():
            if file in entry.get('values', []):
                return {'visible': True, 'input': field,
                        'values': len(entry['values'])}
    return {'visible': False, 'input': '', 'values': 0}


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        description='the node contract from the farm: inputs with types and files, outputs.')
    ap.add_argument('node', help='the node class (`SUPIRApply`, …)')
    ap.add_argument('--base', default='', help='the ComfyUI address (empty — local)')
    ap.add_argument('--sees', default='', help='the file: whether the loader sees it')
    ns = ap.parse_args()
    if ns.sees:
        print(json.dumps(comfyui_node_sees(ns.node, ns.sees, ns.base),
                         ensure_ascii=False))
    else:
        print(json.dumps(comfyui_node_info(ns.node, ns.base),
                         ensure_ascii=False, indent=1))
