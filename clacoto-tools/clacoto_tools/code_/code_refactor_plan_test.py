"""Tests for `code_refactor_plan_report`: one plan per finding — smells and drifted instances.

The fixture family proves the three questions the proposal answers: every smell carries a ladder
of rungs from the cheapest up — leave as is first, then the smallest device that fits the
evidence; every finding — a smell finding or an inventory row with drifts — yields exactly one
plan carrying the full plan shape (rung, verdict, files, interfaces, tests first, ordered steps,
risk, evidence) and the plans are ranked by value then risk; a drift plan fills the missing roles
of its shape (the strategy pair gains its context, the observer its unsubscribe) and reuses the
symbols the inventory already found instead of inventing parallel ones. The run is read-only:
every file of the tree hashes to the same value before and after. No live code is read:
everything is own snippets in temporary files — Python, PHP and TypeScript side by side.
"""
import hashlib
from pathlib import Path

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.pattern.code_pattern_catalog import CODE_PATTERN_CATALOG  # noqa: E402
from clacoto_tools.code_.code_refactor_plan import (  # noqa: E402
    CODE_REFACTOR_LEAVE_AS_IS, CODE_REFACTOR_SMELL_LADDERS, CODE_REFACTOR_VERDICT_LOW_VALUE, code_refactor_plan_report)
from clacoto_tools.code_.smell.code_smell_catalog import CODE_SMELL_CATALOG  # noqa: E402

PY_FIXTURE = '''"""A pricing module: one flat function, one private helper, one wide constructor."""


def price(order_id, currency, region, weight, discount, coupon, loyalty_tier):
    """Seven parameters along one pricing axis — the long parameter list smell."""
    tier = _at({'loyalty': loyalty_tier}, 'loyalty')
    base = weight * 10
    if region == 'eu':
        base *= 0.9
    if coupon:
        base -= discount
    if tier:
        base -= tier
    return round(base, 2) if currency == 'EUR' else base


def _at(row, column, default=None, cast=None, strict=False, strip=True):
    """A private six-parameter helper — the ladder leaves it as it is."""
    value = row.get(column, default)
    if strict and value is None:
        raise ValueError(column)
    return cast(value) if cast else value


class Order:
    """A nine-axis order — the constructor is the long parameter list spot."""

    def __init__(self, order_id, currency, region, weight=1.0, discount=0.0,
                 coupon=None, express=False, gift_wrap=False, note=None):
        self.order_id = order_id
        self.currency = currency
        self.region = region
        self.weight = weight
        self.discount = discount
        self.coupon = coupon
        self.express = express
        self.gift_wrap = gift_wrap
        self.note = note


def sample_orders():
    """Five Order constructions — the call sites that make the constructor a Builder spot."""
    return [
        Order('o1', 'EUR', 'eu'),
        Order('o2', 'USD', 'us', express=True),
        Order('o3', 'GBP', 'uk', gift_wrap=True),
        Order('o4', 'EUR', 'eu', coupon='X', note='gift'),
        Order('o5', 'JPY', 'jp', weight=2.5, discount=1.0),
    ]
'''

PHP_FIXTURE = '''<?php
interface ShippingStrategy { public function cost(float $w): float; }

class OrderEvents {
    private array $listeners = [];
    public function subscribe(callable $l): void { $this->listeners[] = $l; }
    public function notify(string $e): void { foreach ($this->listeners as $l) { $l($e); } }
}

interface AccessVoterInterface { public function vote(array $user): bool; }
class PdfVoter implements AccessVoterInterface { public function vote(array $user): bool { return true; } }
class ZipVoter implements AccessVoterInterface { public function vote(array $user): bool { return false; } }
'''

TS_FIXTURE = '''class Db {
  private static instance: Db;
  static getInstance(): Db {
    if (!Db.instance) { Db.instance = new Db(); }
    return Db.instance;
  }
  static find(key: string): string { return key; }
}

class Mailer { static to(): string { return ''; } }
class Logger { static tag(): string { return ''; } }
class Cache { static get(key: string): string { return ''; } }
class Queue { static pop(): string { return ''; } }
class Config { static read(key: string): string { return ''; } }

class ReportService {
  private db: Db;
  private mailer: Mailer;
  private logger: Logger;
  private cache: Cache;
  private queue: Queue;
  private config: Config;
  render(): string {
    return Db.find('t') + Mailer.to() + Logger.tag() + Cache.get('t') + Queue.pop() + Config.read('t');
  }
  step_0(): number { return 0; }
  step_1(): number { return 1; }
  step_2(): number { return 2; }
  step_3(): number { return 3; }
  step_4(): number { return 4; }
  step_5(): number { return 5; }
  step_6(): number { return 6; }
  step_7(): number { return 7; }
  step_8(): number { return 8; }
  step_9(): number { return 9; }
  step_10(): number { return 10; }
  step_11(): number { return 11; }
  step_12(): number { return 12; }
  step_13(): number { return 13; }
}
'''

PARAM_OBJECT_FIXTURE = '''"""A wide pricing function beside a bundled carrier — a parameter object to reuse."""


def quote(order_id, currency, region, weight, discount, coupon, loyalty_tier, channel, source):
    """Nine parameters along one pricing axis — the long parameter list reaches the carrier."""
    return f'{order_id}:{currency}:{region}:{weight}:{discount}:{coupon}:{loyalty_tier}:{channel}:{source}'


class QuoteParams:
    """Four related values bundled as one small carrier — the recognized parameter object."""

    def __init__(self, order_id, currency, region, weight):
        self.order_id = order_id
        self.currency = currency
        self.region = region
        self.weight = weight

    def label(self):
        return f'{self.currency}:{self.region}'
'''

BARE_FUNC_FIXTURE = '''"""A single wide function with no carrier class — the parameter object is a new seam."""


def quote(order_id, currency, region, weight, discount, coupon, loyalty_tier, channel, source):
    """Nine parameters along one pricing axis — nothing bundles them yet."""
    return f'{order_id}:{currency}:{region}:{weight}:{discount}:{coupon}:{loyalty_tier}:{channel}:{source}'
'''

WALKER_FIXTURE = '''"""A walker whose private method reads many collaborators, beside a plain view of the same shape."""


class NodeWalker:
    """A walker over syntax nodes — its private _collect reaches into many node members."""

    def _collect(self, node, importer, reader, source, path_kind, resolver, cache, logger, tracer):
        """Gathers imports from a node through many collaborators — feature envy by design."""
        found = importer.kind(node)
        found += reader.text(node)
        found += source.name(node)
        found += path_kind.of(node)
        found += resolver.resolve(node)
        found += cache.entry(node)
        found += logger.trace(node)
        found += tracer.span(node)
        return found


class InvoiceView:
    """A plain view — its render reaches into many collaborators too, but it is not a walker."""

    def render(self, order, tax, currency, discount, customer, region, channel, note, footer):
        """Renders an invoice through many collaborators — the same envy shape, no walker."""
        text = order.label()
        text += tax.amount()
        text += currency.symbol()
        text += discount.percent()
        text += customer.name()
        text += region.code()
        text += channel.name()
        text += note.body()
        text += footer.text()
        return text
'''

PLAN_KEYS = {'id', 'kind', 'title', 'source', 'evidence', 'pattern', 'rung', 'verdict', 'reuse',
             'files', 'interfaces', 'tests_first', 'steps', 'risk', 'value', 'risk_score'}


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    (tmp_path / 'src' / 'App').mkdir(parents=True)
    (tmp_path / 'src' / 'app.py').write_text(PY_FIXTURE, encoding='utf-8')
    (tmp_path / 'src' / 'App' / 'app.php').write_text(PHP_FIXTURE, encoding='utf-8')
    (tmp_path / 'app.ts').write_text(TS_FIXTURE, encoding='utf-8')
    return tmp_path


@pytest.fixture()
def param_root(tmp_path: Path) -> Path:
    """A tree with one recognized parameter object beside a wide pricing function."""
    (tmp_path / 'src').mkdir()
    (tmp_path / 'src' / 'quote.py').write_text(PARAM_OBJECT_FIXTURE, encoding='utf-8')
    return tmp_path


@pytest.fixture()
def bare_root(tmp_path: Path) -> Path:
    """A tree with a wide function and no carrier class — the parameter object is a new seam."""
    (tmp_path / 'src').mkdir()
    (tmp_path / 'src' / 'quote.py').write_text(BARE_FUNC_FIXTURE, encoding='utf-8')
    return tmp_path


@pytest.fixture()
def walker_root(tmp_path: Path) -> Path:
    """A tree with a walker class and a plain view — the walker leaves, the view proposes."""
    (tmp_path / 'src').mkdir()
    (tmp_path / 'src' / 'walk.py').write_text(WALKER_FIXTURE, encoding='utf-8')
    return tmp_path


def test_every_smell_maps_to_a_ladder_from_cheapest_up():
    """Every smell carries a ladder; the first rung is `leave as is` and every rung names a test and a risk."""
    assert set(CODE_REFACTOR_SMELL_LADDERS) == {entry['id'] for entry in CODE_SMELL_CATALOG}
    catalog_ids = {entry['id'] for entry in CODE_PATTERN_CATALOG}
    for ladder in CODE_REFACTOR_SMELL_LADDERS.values():
        assert ladder[0] is CODE_REFACTOR_LEAVE_AS_IS
        for rung in ladder:
            assert rung['id'] and rung['name_en'] and rung['why']
            assert rung['test'] and rung['risk_note']
            assert rung['pattern'] is None or rung['pattern'] in catalog_ids
    assert [rung['id'] for rung in CODE_REFACTOR_SMELL_LADDERS['long_parameter_list']] == [
        'leave_as_is', 'keyword_args', 'parameter_object', 'builder']


def test_one_plan_per_finding_with_the_full_shape(root):
    """Every finding yields exactly one plan; a plan carries the full shape a human approves from."""
    report = code_refactor_plan_report([root])
    assert report['plans'], 'the fixture family drifts and smells — plans must come out'
    for plan in report['plans']:
        assert PLAN_KEYS <= set(plan), plan['id']
        assert plan['kind'] in ('smell', 'drift')
        assert plan['pattern']['id'] and plan['pattern']['why']
        assert isinstance(plan['files'], list) and plan['files']
        assert isinstance(plan['interfaces'], list) and plan['interfaces']
        assert isinstance(plan['tests_first'], list) and plan['tests_first']
        assert isinstance(plan['steps'], list) and len(plan['steps']) >= 3
        assert 'test' in plan['steps'][0]
        assert plan['risk']['level'] in ('low', 'medium', 'high') and plan['risk']['notes']
        assert plan['verdict'] in ('propose', 'leave_as_is')
        for item in plan['evidence']:
            assert item['file'] and item['id']
    kinds = {plan['kind'] for plan in report['plans']}
    assert kinds == {'smell', 'drift'}, 'the fixture family yields both smell and drift plans'


def test_plans_ranked_by_value_then_risk(root):
    """The ranking is value first, then risk — the order a human reads the plans in."""
    report = code_refactor_plan_report([root])
    keys = [(-plan['value'], plan['risk_score'], plan['source']['file'], plan['source']['line'])
            for plan in report['plans']]
    assert keys == sorted(keys)
    assert [plan['id'] for plan in report['plans']] == [
        f'P-{i:02d}' for i in range(1, len(report['plans']) + 1)]


def test_ladder_picks_the_lowest_rung_that_fits(root):
    """The rung follows the evidence: a private helper stays cheap, a wide constructor reaches the Builder."""
    report = code_refactor_plan_report([root])

    def plan_for(prefix):
        return next(plan for plan in report['plans']
                    if plan['kind'] == 'smell' and plan['source']['detail'].startswith(prefix))

    assert plan_for('_at()')['rung'] == 'leave_as_is'           # private helper: the cheapest rung
    assert plan_for('Order::__init__')['rung'] == 'builder'     # wide constructor: many optional axes
    assert plan_for('price()')['rung'] == 'keyword_args'        # flat public list: keyword-only args
    assert plan_for('_at()')['verdict'] == 'leave_as_is'        # low value: leave as is
    assert plan_for('Order::__init__')['verdict'] == 'propose'


def test_verdict_marks_the_low_value_and_high_risk_plans(root):
    """A low-value or high-risk plan carries the leave-as-is verdict; the rest propose."""
    report = code_refactor_plan_report([root])
    for plan in report['plans']:
        if plan['verdict'] == 'leave_as_is':
            assert plan['value'] <= CODE_REFACTOR_VERDICT_LOW_VALUE or plan['risk']['level'] == 'high'
        else:
            assert plan['value'] > CODE_REFACTOR_VERDICT_LOW_VALUE and plan['risk']['level'] != 'high'
    assert {plan['verdict'] for plan in report['plans']} == {'propose', 'leave_as_is'}


def test_reuse_names_an_existing_device_or_a_new_seam(root):
    """Reuse names a real inventory instance (file:symbol) or says `new seam` and raises the risk."""
    report = code_refactor_plan_report([root])
    drift_plans = [plan for plan in report['plans'] if plan['kind'] == 'drift']
    assert drift_plans                                          # the fixture drifts: strategy + observer
    for plan in drift_plans:
        assert plan['reuse'], plan['title']                      # the instance itself is a device to build on
        for item in plan['reuse']:
            assert item['symbol'] and item['file'] and item['line'] is not None
    catalog_ids = {entry['id'] for entry in CODE_PATTERN_CATALOG}
    device_plans = [plan for plan in report['plans'] if plan['pattern']['id'] in catalog_ids]
    assert device_plans                                          # builder + service_layer rungs
    for plan in device_plans:
        if not plan['reuse']:
            assert 'new seam' in plan['risk']['notes']           # no instance: a new seam, risk raised


def test_reuse_names_a_recognized_parameter_object_elsewhere(param_root):
    """A parameter object plan reuses the recognized carrier — the instance, its file and its role."""
    report = code_refactor_plan_report([param_root])
    carrier_plan = next(plan for plan in report['plans']
                        if plan['kind'] == 'smell' and plan['pattern']['id'] == 'parameter_object')
    symbols = {item['symbol'] for item in carrier_plan['reuse']}
    assert symbols == {'QuoteParams'}                  # reuse is exactly the recognized device
    for item in carrier_plan['reuse']:                 # each entry carries file, line and its role
        assert item['file'] and item['line'] is not None and item['role']


def test_reuse_is_empty_when_nothing_is_recognized(bare_root):
    """With no carrier recognized anywhere, the parameter object plan builds a new seam: reuse is empty."""
    report = code_refactor_plan_report([bare_root])
    carrier_plan = next(plan for plan in report['plans']
                        if plan['kind'] == 'smell' and plan['pattern']['id'] == 'parameter_object')
    assert carrier_plan['reuse'] == []                 # no existing device — a new seam
    assert 'new seam' in carrier_plan['risk']['notes']


def test_smell_plan_names_the_minimal_pattern_and_its_files(root):
    """A smell plan names its rung, the files it touches and the interfaces the rung asks for."""
    report = code_refactor_plan_report([root])
    price_plan = next(plan for plan in report['plans']
                      if plan['kind'] == 'smell' and plan['source']['detail'].startswith('price()'))
    assert price_plan['rung'] == 'keyword_args'
    assert any('src/app.py' in name for name in price_plan['files'])
    assert price_plan['interfaces'] and price_plan['tests_first'] and price_plan['steps']


def test_drift_plan_fills_the_missing_roles_and_reuses(root):
    """A drift plan completes its shape: the strategy pair gains a context, the observer its unsubscribe."""
    report = code_refactor_plan_report([root])
    drift_plans = [plan for plan in report['plans'] if plan['kind'] == 'drift']
    interfaces = ' '.join(' '.join(plan['interfaces']) for plan in drift_plans)
    assert 'context' in interfaces and 'unsubscribe' in interfaces
    for plan in drift_plans:
        assert plan['reuse'] and plan['steps']                   # reuses the found symbols, never rewrites them
        assert plan['rung'] == plan['pattern']['id']             # the drift plan's rung is its shape


def test_run_is_read_only_over_the_tree(root):
    """The proposal layer reads the tree and writes nothing — the read-only contract."""
    before = _hashes(root)
    code_refactor_plan_report([root])
    assert _hashes(root) == before


def test_report_counts_and_two_runs_agree(root):
    """The counts add up and the same tree gives the same report twice — diffs stay meaningful."""
    first = code_refactor_plan_report([root])
    second = code_refactor_plan_report([root])
    assert first['plans'] == second['plans']
    counts = first['counts']
    assert counts['plans'] == len(first['plans'])
    assert counts['by_kind']['smell'] + counts['by_kind']['drift'] == counts['plans']
    assert sum(counts['by_risk'].values()) == counts['plans']
    assert sum(counts['by_verdict'].values()) == counts['plans']
    assert first['files'] >= 3 and first['langs']


def test_walker_private_method_leaves_as_is(walker_root):
    """A private method of a walker that reads many node members leaves as is — the walker rule.

    The same envy shape on a plain class is not a walker: it proposes the richest rung. The walker
    rule forces the private walker method to leave as is even at high severity, with a low risk.
    """
    report = code_refactor_plan_report([walker_root])
    walker = next(plan for plan in report['plans']
                  if plan['kind'] == 'smell' and plan['source'].get('id') == 'feature_envy'
                  and plan['source'].get('detail', '').startswith('NodeWalker::_collect'))
    assert walker['verdict'] == 'leave_as_is'                    # the walker rule forces leave
    assert walker['rung'] == 'leave_as_is'
    assert walker['risk']['level'] == 'low'
    view = next(plan for plan in report['plans']
                if plan['kind'] == 'smell' and plan['source'].get('id') == 'feature_envy'
                and plan['source'].get('detail', '').startswith('InvoiceView::render'))
    assert view['verdict'] == 'propose'                          # the same shape, not a walker, proposes
    assert view['rung'] == 'service_layer'


def test_feature_envy_rung_chooses_move_then_extract(tmp_path):
    """A private one-collaborator method moves; a wider foreign cluster owned little extracts."""
    (tmp_path / 'move.py').write_text("""
class Tax:
    def amount(self):
        return 1


class Invoice:
    def _total(self, tax):
        return (tax.amount() + tax.amount() + tax.amount()
                + tax.amount() + tax.amount() + tax.amount())
""", encoding='utf-8')
    (tmp_path / 'extract.py').write_text("""
class Data:
    def title(self):
        return ''

    def body(self):
        return ''

    def footer(self):
        return ''


class Report:
    def render(self, data):
        return (data.title() + data.body() + data.footer()
                + data.title() + data.body() + data.footer())
""", encoding='utf-8')
    report = code_refactor_plan_report([tmp_path])
    plans = {plan['source']['detail'].split(' — ')[0]: plan for plan in report['plans']
             if plan['kind'] == 'smell' and plan['source'].get('id') == 'feature_envy'}
    assert plans['Invoice::_total']['rung'] == 'move_method'
    assert plans['Report::render']['rung'] == 'extract_function'


def _hashes(root: Path) -> dict:
    """Every file of the tree at its content hash — the read-only contract, before and after."""
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob('*')) if path.is_file()}