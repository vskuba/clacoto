"""
Architectural code patterns — a report in the same form as code_map: pattern instances as scenarios.

One code folder → a page showing **structure**, not logic: which catalog patterns
(`code_pattern_catalog`) were found, where they live (class and line), by which signs they were detected and
what fell short of an instance (hints). At the top of the main column — a visible "Found
patterns" block (`_code_pattern_extra`): name, confidence, classes, a **composition flowchart**
(`code_pattern_render_diagram` — Mermaid: context, contract, implementations and links) and the evidence of each
instance — a person sees them without expanding anything. Next to each pattern name — an ⓘ icon: hovering
shows the pattern description from the catalog (`desc`). The file tree, schemas and findings are drawn by the common
`code_map_render` renderer — the report looks like a code map, only its scenarios are patterns.

    PYTHONPATH=.clacoto/core python -m code_.pattern.code_pattern src/App --out /tmp/patterns --png
    # → index.html (tree + pattern schemas), artifact.html (a fragment for an artifact),
    #   model.json, patterns.json; --json — instances and hints to stdout; --png — a page frame

Pipeline: `code_map_parse` (facts) + sources → `code_pattern_detect` (instances and hints) →
a model in code_map form (scenarios = instances) → `code_map_render_page` (the same page as
code_map). The pattern catalog and signs — `docs/code_pattern.md`.
"""
import argparse
import html
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

from clacoto.code_.map.code_map_model import code_map_model
from clacoto.code_.map.code_map_parse import code_map_parse
from clacoto.code_.map.code_map_render import code_map_render_page
from clacoto.code_.map.code_map_render_tree import CODE_MAP_RENDER_TREE_IDE
from clacoto.code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG
from clacoto.code_.pattern.code_pattern_detect import code_pattern_detect, _CodePatternCtx
from clacoto.code_.pattern.code_pattern_render import code_pattern_render_diagram
from clacoto.project_.project_ import CLACOTO_DIR, project_git


# Report catalog override from the environment — like tool_stats; without it the path
# is built by `_code_pattern_target`: the project's `.clacoto/report/`, outside the layout — `~/.cache`.
CODE_PATTERN_HOME_ENV = 'CODE_PATTERN_HOME'
# Catalog category in words, as in the doc: the `category` key of a catalog entry.
CODE_PATTERN_CATEGORIES = {'creational': 'creational', 'structural': 'structural',
                           'behavioral': 'behavioral', 'architectural': 'architectural'}
# Instance confidence in words; the badge class is the level, colors as for findings.
CODE_PATTERN_CONFIDENCE = {'high': 'high', 'medium': 'medium'}
# Badge tooltip: what detector confidence means (not a code quality score).
CODE_PATTERN_CONFIDENCE_WHY = {
    'high': 'Detector confidence: high — a strong piece of evidence was found '
            '(pattern structure or container config).',
    'medium': 'Detector confidence: medium — two medium pieces of evidence matched '
              '(a name and a structural sign); one medium alone does not count as an instance.',
}
# Pattern description by id — the title tooltip of the ⓘ icon next to the name in the group header.
CODE_PATTERN_DESCS = {entry['id']: entry['desc'] for entry in CODE_PATTERN_CATALOG}


def _code_pattern_target(root: Path, name: str) -> Path:
    """Default report catalog: `.clacoto/report/<name>` of the parse root; in a repository
    without `.clacoto` — `~/.cache/clacoto/report/<project>/<name>` (we do not create the layout folder,
    `project_ai/` — never). `CODE_PATTERN_HOME` overrides everything."""
    env = os.environ.get(CODE_PATTERN_HOME_ENV, '')
    if env:
        return Path(os.path.expanduser(env)) / name
    if (root / CLACOTO_DIR).is_dir():
        return root / CLACOTO_DIR / 'report' / name
    return Path.home() / '.cache' / 'clacoto' / 'report' / root.name / name


def code_pattern(paths: list, out: str = '', title: str = '', png: bool = False) -> dict:
    """
    Find architectural patterns in a code folder and build a report in code map form: pattern
    instances — page scenarios, hints — findings, files and functions — the tree as in code_map.

    Search: architectural patterns; design patterns; which patterns are in the code; find patterns
    in a folder; gof; detect patterns in code;
    pattern report; code structure patterns.

    Args:
        paths: files or directories with code.
        out: result directory (created); empty — `.clacoto/report/<name>` of the parsed
            root, outside the layout — `~/.cache/clacoto/report/<project>/<name>`.
        title: page title; empty — the first path name.
        png: capture a page frame (`web_shot`) into `index.png`.

    Returns:
        {'page', 'model', 'patterns', 'instances', 'hints', 'files', 'langs', 'png'?}
    """
    facts = code_map_parse(paths)
    texts = _code_pattern_texts(facts)
    found = code_pattern_detect(facts, texts)
    model = _code_pattern_model(code_map_model(facts), found)
    findings = _code_pattern_findings(found)
    root = os.path.commonpath([str(Path(path).resolve()) for path in paths])
    name = title or Path(paths[0]).resolve().name
    target = Path(out) if out else _code_pattern_target(Path(root), name)
    target.mkdir(parents=True, exist_ok=True)
    page = target / 'index.html'
    extra = _code_pattern_extra(found, facts, texts, root)
    page.write_text(code_map_render_page(model, findings, f'Code patterns: {name}', root, facts=facts,
                                         extra=extra, dirs=False),
                    encoding='utf-8')
    (target / 'artifact.html').write_text(code_map_render_page(model, findings, f'Code patterns: {name}', root,
                                                               fragment=True, facts=facts, extra=extra,
                                                               dirs=False),
                                          encoding='utf-8')
    (target / 'model.json').write_text(json.dumps({'model': model, 'findings': findings}, ensure_ascii=False,
                                                  indent=1), encoding='utf-8')
    (target / 'patterns.json').write_text(
        json.dumps({'catalog': len(CODE_PATTERN_CATALOG), 'instances': found['instances'],
                    'hints': found['hints']}, ensure_ascii=False, indent=1), encoding='utf-8')
    result = {'page': str(page), 'model': str(target / 'model.json'), 'patterns': str(target / 'patterns.json'),
              'instances': len(found['instances']), 'hints': len(found['hints']),
              'files': facts['files'], 'langs': facts['langs']}
    if png:
        from clacoto.web_.web_shot import web_shot_capture     # the browser is needed only for the frame
        shot = web_shot_capture(str(page), str(target / 'index.png'), size=(1400, 9000), virtual_time_ms=8000)
        result['png'] = shot['file']
    return result


def _code_pattern_texts(facts: dict) -> dict:
    """Sources of parsed files {path: text} — for the detector regex signs.

    An unreadable file (binary, encoding) is silently skipped: no text signs for it,
    class and method names from parse facts remain.
    """
    texts = {}
    for path in facts.get('paths') or []:
        try:
            texts[path] = Path(path).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
    return texts


def _code_pattern_model(model: dict, found: dict) -> dict:
    """Model in code_map form: scenarios — pattern instances, no keys passed, endpoints — anchors.

    An instance step is an evidence cue (kind `external`, anchor — the class name): the render shows
    "in function ClassName()" and the file tree. Functions of anchor classes are marked as entries (`entry`)
    so the tree highlights the found classes.
    """
    anchors = {name for item in found['instances'] for name in item['classes']}
    scenarios, endpoints = [], {}
    used = set()
    for index, item in enumerate(found['instances']):
        anchor = item['classes'][0] if item['classes'] else Path(item['file']).stem
        # Scenario id = id of the first function of the anchor class: the file tree takes the
        # "busy" functions from it (see code_map_render_tree_index), otherwise pattern files are empty.
        class_funcs = (func['id'] for func in model['funcs'] if func['cls'] == anchor)
        scenario_id = next((func_id for func_id in class_funcs if func_id not in used), f'{anchor}#{index}')
        used.add(scenario_id)
        scenarios.append({'id': scenario_id, 'label': f"{item['name_ru']} ({item['confidence']})",
                          'file': item['file'], 'line': item['line'],
                          'steps': [{'kind': 'external', 'label': cue['text'], 'file': cue['file'],
                                     'line': cue['line'], 'conds': [], 'caught': False, 'via': anchor}
                                    for cue in item['evidence']]})
        endpoints.setdefault(anchor, []).append({'scenario': scenario_id, 'file': item['file'],
                                                 'line': item['line']})
    model['scenarios'] = scenarios
    model['keys'] = {}
    model['endpoints'] = endpoints
    for func in model['funcs']:
        if func['cls'] in anchors:
            func['entry'] = True
    return model


def _code_pattern_findings(found: dict) -> list:
    """Findings for the render from detector hints: warn/minor on the pattern anchor.

    The `scenario` field is the instance label on the same anchor (file+line) if an instance is there: the overview
    colors the scenario by the worst finding of its label. Otherwise an empty string — no highlight needed.
    """
    labels = {(item['file'], item['line']): f"{item['name_ru']} ({item['confidence']})"
              for item in found['instances']}
    return [{'kind': 'pattern', 'level': hint['level'],
             'scenario': labels.get((hint['file'], hint['line']), ''),
             'text': hint['text'], 'file': hint['file'], 'line': hint['line']}
            for hint in found['hints']]


def _code_pattern_extra(found: dict, facts: dict, texts: dict, root: str) -> str:
    """Visible "Found patterns" block — at the top of the page main column (render `extra`).

    Without it the default page view shows only file cards: pattern names,
    confidence, classes and evidence live in the JSON data script and are invisible to a person. Grouping —
    by pattern: the header carries names, category and an ⓘ icon with the pattern description as a title tooltip,
    cards under it — instances (confidence badge, anchor with an IDE link, class chips,
    contract implementations, evidence with links).
    """
    instances = found['instances']
    if not instances:
        return ''
    ctx = _CodePatternCtx(facts, texts)
    # Header: which project/repository/branch was parsed — without it only the folder name is visible.
    top = project_git(root, 'rev-parse', '--show-toplevel') or root
    remote = project_git(root, 'config', '--get', 'remote.origin.url')
    branch = project_git(root, 'rev-parse', '--abbrev-ref', 'HEAD')
    repo_icon = ('<svg class="pattern-repo-ico" width="14" height="14" viewBox="0 0 16 16" '
                 'aria-hidden="true"><path fill="currentColor" d="M2 2.5A2.5 2.5 0 0 1 4.5 0h8.75a.75.75 0 0 1 '
                 '.75.75v12.5a.75.75 0 0 1-.75.75h-2.5a.75.75 0 0 1 0-1.5h1.75v-2h-8a1 1 0 0 0-.714 1.7.75.75 0 1 '
                 '1-1.072 1.05A2.495 2.495 0 0 1 2 11.5Zm10.5-1h-8a1 1 0 0 0-1 1v6.708A2.486 2.486 0 0 1 4.5 9h8ZM5 '
                 '12.25a.25.25 0 0 1 .25-.25h3.5a.25.25 0 0 1 .25.25v3.25a.25.25 0 0 1-.4.2l-1.45-1.087a.25.25 0 0 '
                 '0-.3 0L5.4 15.7a.25.25 0 0 1-.4-.2Z"/></svg>')
    repo_head = ('<div class="pattern-repo"><span class="pattern-project">'
                 + html.escape(Path(top).name) + '</span>'
                 + ' · <span class="pattern-repo-url" title="repository: '
                 + html.escape(remote or '—', quote=True) + '">' + repo_icon
                 + html.escape(remote or '—') + '</span>'
                 + ' · <span class="pattern-branch">branch: ' + html.escape(branch or '—')
                 + '</span></div>')
    # Lineage from sources (`extends`+`implements`) in facts form: by it the schema draws implementations.
    rfacts = {'classes': {name: cls['parents'] for name, cls in ctx.classes.items()}}
    groups = {}
    for item in instances:
        groups.setdefault(item['id'], []).append(item)
    cards = []
    for items in groups.values():
        first = items[0]
        head = ('<div class="pattern-head"><span class="pattern-name">'
                + html.escape(first['name_en']) + '</span><span class="pattern-ru">'
                + html.escape(first['name_ru']) + '</span><span class="pattern-cat">'
                + html.escape(CODE_PATTERN_CATEGORIES.get(first['category'], first['category']))
                + '</span><span class="pattern-info" title="'
                + html.escape(CODE_PATTERN_DESCS.get(first['id'], ''), quote=True) + '">ⓘ</span></div>')
        cards.append('<div class="pattern">' + head
                     + ''.join(_code_pattern_card(item, ctx, root, rfacts) for item in items) + '</div>')
    sub = f'instances {len(instances)}, patterns {len(groups)}'
    if found['hints']:
        sub += f', hints {len(found["hints"])} — they are in the file cards'
    return ('<section class="patterns" id="patterns" aria-labelledby="patterns-h">' + repo_head
            + '<h2 id="patterns-h">'
            'Found patterns: total ' + sub + '</h2>' + ''.join(cards) + '</section>')


def _code_pattern_card(item: dict, ctx: '_CodePatternCtx', root: str, rfacts: dict = None) -> str:
    """Instance card: confidence badge, anchor, classes, composition flowchart, implementations, evidence.

    The schema (`code_pattern_render_diagram`) — in `<pre class="mermaid">`: on the page it is drawn by
    the static-block rendering JS (`code_map_render_tree`), in the fragment without the Mermaid script
    the schema source stays visible — that is the documented artifact view.
    """
    rel = _code_pattern_rel(item['file'], root)
    why = CODE_PATTERN_CONFIDENCE_WHY.get(item['confidence'], '')
    levels = ', '.join(e.get('level', '') for e in item.get('evidence') or [])
    conf_title = html.escape(f'{why} Evidence of this instance: {levels}.', quote=True)
    top = (f'<div class="pattern-top"><span class="pattern-conf {item["confidence"]}" '
           f'title="{conf_title}">'
           f'{CODE_PATTERN_CONFIDENCE.get(item["confidence"], item["confidence"])}</span>'
           + _code_pattern_link(item['file'], item['line'], f'{Path(rel).name}:{item["line"]}'))
    chips = ''.join(f'<span class="pattern-chip">{html.escape(name)}</span>' for name in item['classes'])
    diagram = code_pattern_render_diagram(item, rfacts)
    return ('<div class="pattern-card">' + top
            + ('</div><div class="pattern-cls">' + chips if chips else '')
            + '</div>'
            + (f'<div class="pattern-diagram"><pre class="mermaid">{html.escape(diagram)}</pre></div>'
               if diagram else '')
            + _code_pattern_impls(item, ctx)
            + '<ul class="pattern-ev">' + ''.join(
                f'<li>{html.escape(cue["text"])} {_code_pattern_link(cue["file"], cue["line"])}</li>'
                for cue in item['evidence']) + '</ul></div>')


def _code_pattern_impls(item: dict, ctx: '_CodePatternCtx') -> str:
    """Contract implementations of the instance in the parsed tree: the composition of a strategy or decorator is visible whole.

    A contract is a name from the instance classes or an ancestor of its class; lineage is read by the same mechanism
    as detection (`_CodePatternCtx`: `extends`/`implements` from the source — pitfall 5 of the doc).
    The row is given only when implementations were found in the tree.
    """
    rows, seen = [], set()
    for name in item['classes']:
        cls = ctx.classes.get(name)
        for base in [name] + (list(cls['parents']) if cls else []):
            if base in seen:
                continue
            seen.add(base)
            if not ctx.contract(base):
                continue
            concrete = sorted(other for other in ctx.implementors(base) if other not in item['classes'])
            if not concrete:
                continue
            rows.append('<div class="pattern-cls"><span class="pattern-en">implementations of "' + html.escape(base)
                        + '":</span>' + ''.join(
                            f'<span class="pattern-chip">{html.escape(other)}</span>'
                            + _code_pattern_link(ctx.classes[other]['file'], ctx.classes[other]['line'])
                            for other in concrete if other in ctx.classes) + '</div>')
    return ''.join(rows)


def _code_pattern_link(file: str, line: int, text: str = '') -> str:
    """IDE link as in the file tree: `CODE_MAP_RENDER_TREE_IDE?file=…&line=…` at line `line`."""
    href = f'{CODE_MAP_RENDER_TREE_IDE}?file={quote(file, safe="")}&line={line}'
    return (f'<a class="ln" target="_blank" rel="noopener" title="open in IDE" '
            f'href="{html.escape(href, quote=True)}">{html.escape(text or f":{line}")}</a>')


def _code_pattern_rel(path: str, root: str) -> str:
    """File path in words from the parse root; outside the root — as is."""
    try:
        return str(Path(path).relative_to(root)) if root else path
    except ValueError:
        return path


def _main() -> int:
    parser = argparse.ArgumentParser(description='architectural code patterns — a report in code_map form')
    parser.add_argument('paths', nargs='+', help='files or directories with code')
    parser.add_argument('--out', default='', help='result directory; default '
                    '<project>/.clacoto/report/<folder name>, outside the layout — ~/.cache/clacoto/report')
    parser.add_argument('--title', default='', help='title; default the folder name')
    parser.add_argument('--png', action='store_true', help='capture a page frame into index.png')
    parser.add_argument('--json', action='store_true', help='instances and hints as JSON to stdout')
    args = parser.parse_args()
    missing = [path for path in args.paths if not Path(path).exists()]
    if missing:
        print(f'error: no such path: {", ".join(missing)}', file=sys.stderr)
        return 2
    result = code_pattern(args.paths, args.out, args.title, args.png)
    if args.json:
        data = json.loads(Path(result['patterns']).read_text(encoding='utf-8'))
        print(json.dumps({'instances': data['instances'], 'hints': data['hints']}, ensure_ascii=False, indent=1))
    print(f"files {result['files']} ({', '.join(result['langs']) or '—'}), instances {result['instances']}, "
          f"hints {result['hints']}")
    print(result['page'])
    return 0


if __name__ == '__main__':
    sys.exit(_main())