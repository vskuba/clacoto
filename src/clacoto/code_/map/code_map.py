"""
Code → schema: entities, links and action logic as a picture — in any language (tree-sitter).

Against "vibe coding": the developer does not read the code but watches what the code **does** — which external
systems it calls, which data it writes and who reads it later, where it throws and where it drops
a check result. There are no functions on the schema: own calls are expanded, actions go outside.

    PYTHONPATH=.clacoto/core python -m code_.map.code_map processors/Payco --out /tmp/payco_map
    # → index.html (Mermaid + findings), artifact.html (for a claude.ai artifact), model.json, *.mmd;
    #   --png — a page frame via web_shot

Pipeline: `code_map_parse` (facts by language) → `code_map_model` (scenarios, data) →
`code_map_check` (findings) → `code_map_render` (Mermaid, page). Internals and pitfalls —
`docs/code_map.md`.
"""
import argparse
import json
import os
import sys
from pathlib import Path

from clacoto.code_.map.code_map_check import code_map_check
from clacoto.code_.map.code_map_describe import CODE_MAP_DESCRIBE_FOLDER, code_map_describe, code_map_describe_group
from clacoto.code_.map.code_map_model import code_map_model
from clacoto.code_.map.code_map_parse import code_map_parse
from clacoto.code_.map.code_map_render import (code_map_render_data, code_map_render_overview,
                                       code_map_render_page)


# Where the page goes when no directory is given: `~/code-maps/<folder name>/index.html`.
CODE_MAP_HOME = Path(os.environ.get('CODE_MAP_HOME') or Path.home() / 'code-maps')


def code_map(paths: list, out: str = '', title: str = '', png: bool = False, describe: bool = False) -> dict:
    """
    Build an HTML page from a code folder where the code logic is visible as schemas for a person who
    does not read code: a file tree, what each function does in plain words, steps with arrows
    and "yes/no" branches, problems right on the steps. The command is `code-map <folder>` (terminal) or
    `/code-map <folder>` (Claude Code, with page publication).

    Search: code visualization; code flowchart; code to diagram; code map; visualize code logic;
    explain code in plain words; what the code does; check AI-generated code.

    Args:
        paths: files or directories with code.
        out: result directory (created); empty — `CODE_MAP_HOME/<first path name>`.
        title: page title; empty — the first path name.
        png: capture a page frame (`web_shot`, Mermaid from CDN) into `index.png`.
        describe: plain-language essence of functions, files and folders by a local model (`code_map_describe`,
            with a cache); without it schemas are built from parse facts.

    Returns:
        {'page', 'model', 'scenarios', 'findings': [...], 'png'?}
    """
    facts = code_map_parse(paths)
    model = code_map_model(facts)
    findings = code_map_check(model)
    root = os.path.commonpath([str(Path(path).resolve()) for path in paths])
    if describe:
        model['plain'] = code_map_plain(model, facts, root)
    name = title or Path(paths[0]).resolve().name
    target = Path(out) if out else CODE_MAP_HOME / name
    target.mkdir(parents=True, exist_ok=True)
    page = target / 'index.html'
    page.write_text(code_map_render_page(model, findings, f'Code schema: {name}', root, facts=facts),
                    encoding='utf-8')
    (target / 'artifact.html').write_text(code_map_render_page(model, findings, f'Code schema: {name}', root,
                                                               fragment=True, facts=facts), encoding='utf-8')
    (target / 'model.json').write_text(json.dumps({'model': model, 'findings': findings}, ensure_ascii=False,
                                                  indent=1), encoding='utf-8')
    (target / 'data.mmd').write_text(code_map_render_data(model), encoding='utf-8')
    (target / 'overview.mmd').write_text(code_map_render_overview(model, findings), encoding='utf-8')
    result = {'page': str(page), 'model': str(target / 'model.json'), 'scenarios': len(model['scenarios']),
              'files': facts['files'], 'langs': facts['langs'], 'findings': findings}
    if png:
        from clacoto.web_.web_shot import web_shot_capture     # the browser is needed only for the frame
        shot = web_shot_capture(str(page), str(target / 'index.png'), size=(1400, 9000), virtual_time_ms=8000)
        result['png'] = shot['file']
    return result


def code_map_plain(model: dict, facts: dict, root: str) -> dict:
    """Plain-language essence: functions (with their place in the system), then files, folders and all code.

    Returns:
        {'funcs': {id: description}, 'files': {path: essence}, 'dirs': {folder: essence}} — paths relative to `root`.
    """
    funcs = model.get('funcs') or []
    contexts = code_map_plain_contexts(model, root)
    busy = [func for func in facts['funcs'] if func['id'] in contexts]
    plain = code_map_describe(busy, contexts=contexts)
    by_id = {func['id']: func for func in funcs}
    for fid, item in plain.items():
        code_map_plain_align(item, by_id[fid])
    files = {}
    for func in funcs:
        if func['id'] in plain:
            files.setdefault(_rel(func['file'], root), {})[f"{func['name']}()"] = plain[func['id']]['summary']
    file_sums = {path: code_map_describe_group(parts, f'file {Path(path).name}') for path, parts in files.items()}
    dir_sums = {}
    name = Path(root).name
    # Folders — from the deepest to the root: its parts are its own files and already described subfolders; the essence —
    # why they are together (the unifying trait and links), not a retelling of the parts.
    prefixes = sorted({'/'.join(Path(path).parts[:depth]) for path in file_sums
                       for depth in range(len(Path(path).parts))}, key=lambda p: -len(Path(p).parts) if p else 0)
    for prefix in prefixes:
        parts, members = {}, {}
        for path, text in file_sums.items():
            child = code_map_plain_child(path, prefix)
            if child:
                members[path] = child
                parts.setdefault(child, text if '/' not in child else dir_sums.get(_join(prefix, child.rstrip('/')), ''))
        links = code_map_plain_links(model, root, members)
        extra = ('Links (who calls whom): ' + '; '.join(links)) if links else 'No links between the parts.'
        dir_sums[prefix] = code_map_describe_group(parts, f'folder {prefix or name} (part of program {name})',
                                                   system=CODE_MAP_DESCRIBE_FOLDER, extra=extra)
    return {'funcs': plain, 'files': file_sums, 'dirs': dir_sums}


def code_map_plain_align(plain: dict, func: dict) -> dict:
    """Cross-check model step kinds against parse facts on the same lines — the model confuses the kind.

    "Saves to the database" without a storage write on those lines is a data write; "calls an
    external system" without a trip outside is a hand-off (02.12: "collects request fields" was marked
    by the model as a save). Facts outrank: the kind is corrected, the step text is not.
    """
    for step in plain.get('steps') or []:
        kinds = {act['kind'] for act in func['acts'] if act['line'] in step['lines']}
        if step['kind'] == 'save' and not kinds & {'db', 'queue'}:
            step['kind'] = 'write'
        elif step['kind'] == 'send' and 'external' not in kinds:
            step['kind'] = 'call'
        elif step['kind'] in ('call', 'write', 'read') and 'external' in kinds:
            step['kind'] = 'send'
        elif step['kind'] != 'save' and 'db' in kinds and 'external' not in kinds:
            step['kind'] = 'save'
    return plain


def code_map_plain_child(path: str, prefix: str) -> str:
    """Immediate part of folder `prefix` that contains the file: `ApiManager.php` or `Request/`."""
    inner = path[len(prefix) + 1:] if prefix else path
    if prefix and not path.startswith(prefix + '/'):
        return ''
    head = inner.split('/')[0]
    return head + '/' if '/' in inner else head


def code_map_plain_links(model: dict, root: str, members: dict) -> list:
    """Links between folder parts: "A calls B" by function calls (members: file → part)."""
    by_id = {func['id']: func for func in model.get('funcs') or []}
    seen = []
    for func in model.get('funcs') or []:
        source = members.get(_rel(func['file'], root))
        for act in func['acts']:
            target = by_id.get(act.get('target') or '') if act['kind'] == 'call' else None
            other = members.get(_rel(target['file'], root)) if target else None
            if source and other and other != source and f'{source} calls {other}' not in seen:
                seen.append(f'{source} calls {other}')
    return seen


def _join(prefix: str, name: str) -> str:
    return f'{prefix}/{name}' if prefix else name


def code_map_plain_contexts(model: dict, root: str) -> dict:
    """Place of each function with actions in the system — for the model: without the goal the essence is unclear."""
    funcs = model.get('funcs') or []
    by_id = {func['id']: func for func in funcs}
    callers = {}
    for func in funcs:
        for act in func['acts']:
            if act['kind'] == 'call' and act.get('target') in by_id:
                callers.setdefault(act['target'], set()).add(_who(func))
    scenarios = {}
    for scenario in model['scenarios']:
        for fid in {step['via'] for step in scenario['steps']} | {scenario['id']}:
            scenarios.setdefault(fid, []).append(scenario['label'])
    out = {}
    for func in funcs:
        if not func['acts']:
            continue
        rel = _rel(func['file'], root)
        calls = sorted({_who(by_id[act['target']]) for act in func['acts']
                        if act['kind'] == 'call' and act.get('target') in by_id})
        rows = [f'Program: {Path(root).name}. File: {rel}.' + (f' Class: {func["cls"]}.' if func['cls'] else ''),
                'Called by: ' + (', '.join(sorted(callers.get(func['id'], ())))
                                   or ('external framework (this is an entry point)' if func['entry'] else 'unknown')),
                'Calls: ' + (', '.join(calls) or 'nothing from this program')]
        if scenarios.get(func['id']):
            rows.append('Participates in scenarios: ' + ', '.join(sorted(set(scenarios[func['id']]))))
        out[func['id']] = '\n'.join(rows)
    return out


def _who(func: dict) -> str:
    return f"{func['cls']}.{func['name']}()" if func['cls'] else f"{func['name']}()"


def _rel(path: str, root: str) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except ValueError:
        return path


def _main() -> int:
    parser = argparse.ArgumentParser(description='code → schema of entities and actions (Mermaid + findings)')
    parser.add_argument('paths', nargs='+', help='files or directories with code')
    parser.add_argument('--out', default='', help='result directory; default ~/code-maps/<folder name>')
    parser.add_argument('--title', default='', help='title; default the folder name')
    parser.add_argument('--png', action='store_true', help='capture a page frame into index.png')
    parser.add_argument('--no-describe', action='store_true', help='without plain-language essence (local model)')
    args = parser.parse_args()
    missing = [path for path in args.paths if not Path(path).exists()]
    if missing:
        print(f'error: no such path: {", ".join(missing)}', file=sys.stderr)
        return 2
    result = code_map(args.paths, args.out, args.title, args.png, not args.no_describe)
    print(f"files {result['files']} ({', '.join(result['langs']) or '—'}), scenarios {result['scenarios']}, "
          f"findings {len(result['findings'])}")
    for item in result['findings'][:15]:
        print(f"  [{item['level']}] {item['text']} — {item['file']}:{item['line']}")
    print(result['page'])
    return 0


if __name__ == '__main__':
    sys.exit(_main())
