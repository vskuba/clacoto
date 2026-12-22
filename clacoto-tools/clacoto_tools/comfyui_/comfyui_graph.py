"""The graph before the queue: whether the farm takes it as is and whether the persona's copy is fresh.

Search: graph check before the queue, will the farm take this workflow, persona graph copy fresh against template
Documentation: comfyui_gen

Each of the two questions cost a run-shift: a graph made for flux rode with an
empty cond to an SDXL base and died after two tries; the persona's graph copy was
recreated from a half-fixed template — and rerunning the run healed not it, it
just kept silent until the check was done by hand. `comfyui_graph_check` answers
structurally: the class is declared, required inputs are given, a line from a
node gives the type the input expects, the file is absent in the loader's
enumerate — in words and BEFORE sending. Semantics (that a patch is not a u-net)
the check does not catch: for that — `comfyui_.comfyui_node`.

`comfyui_graph_stale` is the second question: the persona's copy of the template
is compared with the template silently and by content, not by mtime.

There is no knowledge of a concrete project here: graphs and addresses come from
the caller; the project markup (`_cls`, `__…__` markers) — both formats (and the
API `class_type`) read the same way.
"""
import json


def comfyui_graph_check(graph: dict | str, base: str = '') -> dict:
    """Whether the farm takes the graph as is; in words about each node that is wrong.

    Search: will the farm take the graph as is, graph node mismatches in words, validate a workflow against the farm

    Args:
        graph: dict (project markup `_cls`/`inputs` or API `class_type`) or a
            path to json.
        base: the ComfyUI address; empty — the `comfyui_node` default.

    Returns:
        {'fit': bool, 'nodes': [{'node', 'why'}]} — the checks are structural:
        the class is declared, a required input is given, a line from a node
        gives the expected type, a string file name is visible in the input's
        enumerate. Values with a `__…__` marker (the executor substitutes them)
        are not compared.
    """
    from clacoto_tools.comfyui_.comfyui_node import comfyui_node_info
    graph = _graph(graph)
    nodes = {key: value for key, value in graph.items() if isinstance(value, dict)}
    problems = []
    for key, node in nodes.items():
        cls = _node_class(node)
        if not cls:
            problems.append({'node': key, 'why': 'node without a class'})
            continue
        try:
            info = comfyui_node_info(cls, base)
        except ValueError as e:
            problems.append({'node': key, 'why': str(e)})
            continue
        contract = dict(info['required'])
        contract.update(info['optional'])
        given = node.get('inputs', {})
        # ⚠ Absence is asked only of REQUIRED inputs. The farm substitutes an
        # optional one itself, and demanding it means shouting "will not take"
        # where it will: the section's working graphs give neither `device` for
        # DualCLIPLoader nor `attn_mask` for ApplyPulidFlux — and go fine.
        # A tool that errs on the plainly good stops being read.
        # The type is still checked for all given ones — `contract` below is full.
        for name in info['required']:
            if name not in given:
                problems.append({'node': f'{key} ({cls})', 'why':
                                f'required input "{name}" is not given: the node expects '
                                f'{contract[name]["type"]}'})
        for name, value in given.items():
            if name not in contract:
                problems.append({'node': f'{key} ({cls})',
                                 'why': f'the node has no input "{name}"'})
                continue
            expected = ([contract[name]['type']]
                        if contract[name]['type'] != 'COMBO'
                        else contract[name].get('values', []))
            if isinstance(value, list) and value:
                src, idx = str(value[0]), int(value[1])
                if src not in nodes:
                    problems.append({'node': f'{key}.{name}', 'why':
                                    f'the line comes from node "{src}", and there is no such node'})
                    continue
                outs = _outputs(nodes[src], base) if src in nodes else []
                if not outs or idx >= len(outs):
                    problems.append({'node': f'{key}.{name}', 'why':
                                    f'"{src}" has no output {idx}'})
                    continue
                got = outs[idx] if outs[idx] else 'COMBO'
                if expected and got != 'COMBO' and got not in expected:
                    problems.append({'node': f'{key}.{name}', 'why':
                                    f'the input expects {"/".join(map(str, expected))}, '
                                    f'the line from "{src}" gives {got}'})
            elif isinstance(value, str) and '__' not in value:
                enum = contract[name].get('values') or []
                if enum and value not in enum:
                    problems.append({'node': f'{key}.{name}', 'why':
                                    f'the farm does not see the file "{value}"; it sees '
                                    f'{enum[:5]}{"…" if len(enum) > 5 else ""}'})
    return {'fit': not problems, 'nodes': problems}


def comfyui_graph_stale(template: dict | str, copy: dict | str) -> dict:
    """Whether the persona's graph copy is fresh: how exactly it differs from the template.

    Search: is the graph copy stale, how the persona graph differs from the template, drifted workflow detection

    Args:
        template, copy: dict or a path to json.

    Returns:
        {'same': bool, 'diffs': [{'node', 'field', 'in_template', 'in_copy'}]} —
        nodes defined in only one of the halves are differences too (`in_*` is
        empty where there is no node).
    """
    template, copy = _graph(template), _graph(copy)
    diffs = []
    for key in sorted(set(template) | set(copy)):
        if not (isinstance(template.get(key), dict) or isinstance(copy.get(key), dict)):
            continue
        if key not in template or key not in copy:
            diffs.append({'node': key, 'field': 'whole node',
                          'in_template': 'present' if key in template else '',
                          'in_copy': 'present' if key in copy else ''})
            continue
        node_t, node_c = template[key], copy[key]
        if _node_class(node_t) != _node_class(node_c):
            diffs.append({'node': key, 'field': 'class',
                          'in_template': _node_class(node_t),
                          'in_copy': _node_class(node_c)})
        fields = set(node_t.get('inputs', {})) | set(node_c.get('inputs', {}))
        for field in sorted(fields):
            val_t = node_t.get('inputs', {}).get(field, '')
            val_c = node_c.get('inputs', {}).get(field, '')
            if val_t != val_c:
                diffs.append({'node': key, 'field': field,
                              'in_template': val_t, 'in_copy': val_c})
    return {'same': not diffs, 'diffs': diffs}


# ── implementation details ──

def _node_class(node: dict) -> str:
    """The node's class in both markups: project (`_cls`) or API (`class_type`)."""
    return node.get('_cls') or node.get('class_type') or ''


def _graph(graph: dict | str) -> dict:
    """The graph as is or read from json by the path."""
    if isinstance(graph, str):
        with open(graph, encoding='utf-8') as f:
            return json.load(f)
    return graph


def _outputs(node: dict, base: str) -> list:
    """The node's output types from the same farm (to check a line)."""
    from clacoto_tools.comfyui_.comfyui_node import comfyui_node_info
    try:
        return comfyui_node_info(_node_class(node), base)['outputs']
    except ValueError:
        return []


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        description='the graph before the queue: whether the farm takes the graph as is '
                    '(check) and whether the copy of the persona is fresh (compare).')
    ap.add_argument('mode', choices=['check', 'compare'])
    ap.add_argument('graph', help='path to the graph json (check) or the copy')
    ap.add_argument('--template', default='', help='path to the template (compare)')
    ap.add_argument('--base', default='', help='the ComfyUI address')
    ns = ap.parse_args()
    if ns.mode == 'check':
        print(json.dumps(comfyui_graph_check(ns.graph, ns.base),
                         ensure_ascii=False, indent=1))
    else:
        print(json.dumps(comfyui_graph_stale(ns.template, ns.graph),
                         ensure_ascii=False, indent=1))
