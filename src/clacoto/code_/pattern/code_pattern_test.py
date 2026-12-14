"""Tests for `code_pattern`: the pattern report in code_map form — files, page, model.

Snippets in temporary files prove the full pipeline: parse → detect → model → render.
The report contract is checked (index.html with pattern names and a file tree, artifact.html —
a fragment without `<html>`, model.json with instance scenarios, patterns.json with the 57-entry catalog),
not the render internals — its form is already covered by code_map tests.
"""
import json
from pathlib import Path

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto.code_.pattern.code_pattern import code_pattern  # noqa: E402

PHP_FIXTURE = '''<?php
interface ShipmentStrategy { public function cost(float $w): float; }
class FlatRate implements ShipmentStrategy {
    public function cost(float $w): float { return 5.0; }
}
class Weighted implements ShipmentStrategy {
    public function cost(float $w): float { return $w * 2.0; }
}
class ShippingCalculator {
    private ShipmentStrategy $strategy;
    public function __construct(ShipmentStrategy $strategy) { $this->strategy = $strategy; }
    public function quote(float $w): float { return $this->strategy->cost($w); }
}

class OrderRepository {
    private array $rows = [];
    public function save(object $order): void { $this->rows[] = $order; }
    public function find(int $id): ?object { return $this->rows[$id] ?? null; }
    public function all(): array { return $this->rows; }
}

class Logger {
    private static ?Logger $instance = null;
    public static function getInstance(): Logger {
        if (self::$instance === null) { self::$instance = new Logger(); }
        return self::$instance;
    }
}
'''


def _report(tmp_path: Path) -> dict:
    """Build a report from a snippet and return the result + artifact paths."""
    src = tmp_path / 'src'
    src.mkdir()
    (src / 'shipping.php').write_text(PHP_FIXTURE, encoding='utf-8')
    out = tmp_path / 'report'
    result = code_pattern([str(src)], str(out))
    return {'result': result, 'out': out}


def test_report_files_written(tmp_path):
    """The report writes four files; patterns.json carries the 57-entry catalog and instances."""
    report = _report(tmp_path)
    out = report['out']
    for name in ('index.html', 'artifact.html', 'model.json', 'patterns.json'):
        assert (out / name).exists(), f'no file {name}'
    patterns = json.loads((out / 'patterns.json').read_text(encoding='utf-8'))
    assert patterns['catalog'] == 57
    assert patterns['instances'], 'pattern instances expected'
    assert report['result']['instances'] == len(patterns['instances'])
    assert report['result']['hints'] == len(patterns['hints'])


def test_report_model_scenarios(tmp_path):
    """Model in code_map form: scenarios — instances, no keys passed, endpoints — anchors."""
    report = _report(tmp_path)
    model = json.loads((report['out'] / 'model.json').read_text(encoding='utf-8'))['model']
    assert model['scenarios'], 'instance scenarios expected'
    for scenario in model['scenarios']:
        assert scenario['label'] and scenario['id']
        assert scenario['steps'], f'scenario {scenario["id"]} has no steps'
        for step in scenario['steps']:
            assert step['kind'] == 'external' and step['via']
    assert model['keys'] == {}
    assert model['endpoints'], 'endpoint anchors expected'


def test_page_contains_patterns_and_tree(tmp_path):
    """The page shows pattern names, confidence, files and the tree — like a code map."""
    report = _report(tmp_path)
    page = Path(report['result']['page']).read_text(encoding='utf-8')
    assert 'Code patterns' in page, 'no report title'
    for name in ('Strategy', 'Singleton', 'Repository'):
        assert name in page, f'pattern name {name} missing from the page'
    assert 'shipping.php' in page, 'no file tree on the page'
    assert 'ShippingCalculator' in page, 'no anchor class on the page'


def test_page_patterns_block_visible_outside_data(tmp_path):
    """The "Found patterns" block — in visible markup before the JSON script: names, chips, evidence with links.

    Pitfall of the previous view: pattern names lived only in `<script id="code-map-data">`, and
    the default page showed only file cards. Here — markup before the data script.
    """
    report = _report(tmp_path)
    page = Path(report['result']['page']).read_text(encoding='utf-8')
    visible = page.split('<script type="application/json"')[0]
    assert 'Found patterns' in visible and 'class="patterns"' in visible
    assert 'Strategy' in visible, 'pattern name missing from visible markup'
    assert 'pattern-chip">ShippingCalculator<' in visible, 'carrier class missing from visible markup'
    assert 'pattern-conf high' in visible, 'no confidence badge'
    assert 'FlatRate' in visible and 'Weighted' in visible, 'no contract implementations — composition invisible'
    assert 'http://localhost:63342/api/file?file=' in visible and '&amp;line=' in visible, \
        'no evidence with IDE links'


def test_artifact_has_patterns_block(tmp_path):
    """The artifact fragment carries the same visible patterns block."""
    report = _report(tmp_path)
    artifact = Path(report['result']['page']).parent.joinpath('artifact.html').read_text(encoding='utf-8')
    assert 'Found patterns' in artifact


def test_page_pattern_info_icon(tmp_path):
    """Next to the pattern name — an ⓘ icon: title contains the catalog description, beside the name in the header."""
    import html
    from clacoto.code_.pattern.code_pattern import CODE_PATTERN_DESCS
    from clacoto.code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG
    assert len(CODE_PATTERN_DESCS) == len(CODE_PATTERN_CATALOG) == 57
    report = _report(tmp_path)
    page = Path(report['result']['page']).read_text(encoding='utf-8')
    visible = page.split('<script type="application/json"')[0]
    assert '.pattern-info {' in page, 'icon style missing from CSS'
    descs = {entry['name_ru']: entry['desc'] for entry in CODE_PATTERN_CATALOG}
    for name in ('Strategy', 'Singleton', 'Repository'):
        title = html.escape(descs[name], quote=True)
        assert f'<span class="pattern-info" title="{title}">ⓘ</span>' in visible, \
            f'"{name}" has no ⓘ icon with a description'
        en = next(e['name_en'] for e in CODE_PATTERN_CATALOG if e['name_ru'] == name)
        head = visible.split(f'<span class="pattern-name">{en}</span>')[1][:400]
        assert 'pattern-info' in head, f'the ⓘ icon of "{name}" is not beside the name'


def test_no_dir_overview_and_confidence_title(tmp_path):
    """Folder overview is off (the left tree already shows files); the confidence badge explains itself."""
    import json as _json
    report = _report(tmp_path)
    page = Path(report['result']['page']).read_text(encoding='utf-8')
    data = _json.loads(page.split('<script type="application/json" id="code-map-data">')[1]
                       .split('</script>')[0].replace('<\\/', '</'))
    assert all(not card.get('views') for card in data['dirs'].values())
    assert 'pattern-conf high" title="' in page or 'pattern-conf medium" title="' in page
    assert 'Detector confidence' in page
    assert 'repository:' in page and 'branch:' in page  # project header on top; the folder — only in the tree
    assert 'pattern-branch' in page and 'pattern-repo-ico' in page
    assert 'folder:' not in page


def test_artifact_is_fragment(tmp_path):
    """The artifact is a fragment for embedding: without `<html>`, but with the report body."""
    report = _report(tmp_path)
    artifact = Path(report['result']['page']).parent.joinpath('artifact.html').read_text(encoding='utf-8')
    assert '<html' not in artifact, 'the artifact must not be a whole page'
    assert artifact.strip(), 'the artifact is empty'


# ————— page in a browser: static schemas are drawn, the code_map pipeline is untouched —————
#
# The probe (`web_probe`) runs headless Chrome on a page copy whose Mermaid URL is replaced with
# a deliberately missing file — the test needs no network and waits not for the CDN but for a stub `window.mermaid`
# from the seed. The same contract as the real one: `initialize`, `render(id, text) → {svg}`,
# `run({nodes})` — draws the given nodes.

_STUB_MERMAID = '''
window.__jserr = [];
window.addEventListener('error', function (e) { if (e instanceof ErrorEvent) { window.__jserr.push(String(e.message)); } }, true);
window.__calls = {run: 0, render: 0, kinds: []};
window.mermaid = {
  initialize: function (cfg) { window.__init = cfg; },
  run: function (opts) {
    window.__calls.run++;
    opts.nodes.forEach(function (n) {
      window.__calls.kinds.push(n.closest('.pattern-diagram') ? 'extra' : 'other');
      n.innerHTML = '<svg></svg>';
    });
    return Promise.resolve();
  },
  render: function (id) { window.__calls.render++; return Promise.resolve({svg: '<svg id="' + id + '"></svg>'}); }
};
'''


def _probe_page(tmp_path: Path) -> Path:
    """A copy of index.html without the Mermaid CDN tag (replaced with a missing file) — so the probe is offline."""
    from clacoto.code_.map.code_map_render import CODE_MAP_RENDER_MERMAID
    page = Path(_report(tmp_path)['result']['page'])
    copy = page.parent / 'probe.html'
    copy.write_text(page.read_text(encoding='utf-8').replace(CODE_MAP_RENDER_MERMAID, './mermaid-absent.js'),
                    encoding='utf-8')
    return copy


def test_page_diagrams_become_svg(tmp_path):
    """Page in a browser: extra schemas become SVG, the hook calls run once and only on extra nodes.

    Pitfall of the previous view: the hook demanded `window.mermaid` in its synchronous second and with
    an unloaded tag left the schemas as text forever. Here: mermaidReady catches up with loading,
    `run` is called exactly once, nodes — only from `.pattern-diagram`. Folder overview is off
    (`dirs=False`), so the patterns page has no views of its own; the code_map tab pipeline
    is checked by code_map_render_test.
    """
    from clacoto.web_.web_probe import web_probe
    probe = _probe_page(tmp_path)
    got = web_probe(str(probe), '''
        await new Promise(function (r) { setTimeout(r, 300); });
        var pres = Array.prototype.slice.call(document.querySelectorAll('.pattern-diagram pre.mermaid'));
        return {
          jserr: window.__jserr, init: window.__init || null, runCalls: window.__calls.run,
          renderCalls: window.__calls.render, kinds: window.__calls.kinds,
          svgOf: pres.map(function (p) { return !!p.querySelector('svg'); }),
          viewSvg: !!document.querySelector('.logic svg')
        };
    ''', seed_js=_STUB_MERMAID)
    assert not got['jserr'], f'the page throws JS errors: {got["jserr"]}'
    assert got['init'] == {'startOnLoad': False, 'securityLevel': 'strict'}, \
        'initialize must disable autostart: otherwise pre.mermaid runs a second time'
    assert got['svgOf'] and all(got['svgOf']), f'extra schemas did not finish to SVG: {got["svgOf"]}'
    assert got['runCalls'] == 1 and set(got['kinds']) == {'extra'}, \
        f'the hook must call run once and only on extra nodes: {got}'
    # The code_map tab pipeline is checked by its own code_map_render_test; here the patterns
    # page with folder overview off (dirs=False) has no views of its own — only extra schemas.
    assert got['renderCalls'] == 0 and not got['viewSvg'], 'the patterns page must have no folder overview'


def test_page_survives_without_mermaid(tmp_path):
    """Without Mermaid the page lives: no Uncaught ReferenceError, no garbage — schemas stay as source.

    Pitfall of the previous view: the Mermaid tag did not arrive (network/CDN) — and the next line
    `mermaid.initialize(...)` dropped the whole page with a ReferenceError, and static blocks stayed
    text forever. Now initialization is under `if (window.mermaid)`, schemas — readable source.
    """
    from clacoto.web_.web_probe import web_probe
    probe = _probe_page(tmp_path)
    got = web_probe(str(probe), '''
        await new Promise(function (r) { setTimeout(r, 300); });
        var pres = Array.prototype.slice.call(document.querySelectorAll('.pattern-diagram pre.mermaid'));
        return {
          jserr: window.__jserr,
          raw: pres.map(function (p) { return !p.querySelector('svg') && p.textContent.indexOf('flowchart') >= 0; }),
          tree: !!document.querySelector('.tree')
        };
    ''', seed_js='window.__jserr=[]; window.addEventListener("error", '
                'function (e) { if (e instanceof ErrorEvent) { window.__jserr.push(String(e.message)); } }, true);')
    assert not got['jserr'], f'without Mermaid the page crashed: {got["jserr"]}'
    assert got['tree'], 'the tree did not assemble — the page JS died'
    assert got['raw'] and all(got['raw']), 'without Mermaid schemas must stay readable source'