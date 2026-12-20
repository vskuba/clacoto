"""Tests for `translate_fixes`: fix guard, list merging, hit checking, CLI — offline.

No LanguageTool, no network: `text_grammar_apply` is substituted where merge tries fixes on a
file, and the dry-run copy lives in tmp_path. What gets checked is the verdict — usable or
dropped, and why — and the order application depends on: a short fix applied first makes the
long one a miss."""
import json

import pytest

import clacoto_tools.translate_.translate_fixes as fixes_mod
from clacoto_tools.translate_.translate_fixes import main, translate_fixes_guard, translate_fixes_merge


# ————— fix guard —————

def test_guard_accepts_pure_word_form():
    """A word form without digits or latin is usable; a digit kept as is does not hinder it."""
    assert translate_fixes_guard({'from': 'версія', 'to': 'версії'}) == ''
    assert translate_fixes_guard({'from': 'версія 2.0', 'to': 'версії 2.0'}) == ''
    assert translate_fixes_guard({'from': 'П`ятниця', 'to': 'П’ятниця'}) == ''


def test_guard_rejects_empty_from_or_non_string_to():
    """Empty or blank `from`, non-string `to` — "empty fix"; such a fix never reaches the file."""
    for bad in [{'from': '', 'to': 'х'}, {'from': '   ', 'to': 'х'}, {'to': 'х'}, {'from': 'х', 'to': None}]:
        assert translate_fixes_guard(bad) == 'empty fix', bad


def test_guard_rejects_empty_replacement_as_text_deletion():
    """`to: ''` (or the `to` field forgotten) — not a fix but a deletion: the guard must refuse."""
    assert translate_fixes_guard({'from': 'Кіев', 'to': ''}) == 'empty fix'
    assert translate_fixes_guard({'from': 'Кіев'}) == 'empty fix'


def test_guard_rejects_fix_that_changes_nothing():
    """`from == to` — a fix with no point: it would take a slot in the list while replacing zero characters."""
    assert translate_fixes_guard({'from': 'Київ', 'to': 'Київ'}) == 'from == to'


def test_guard_protects_numbers_latin_domains_and_ips():
    """Facts are not translated: a version, an IP, a domain, a latin word and an email — refused."""
    for fix in [{'from': 'версія 2.0', 'to': 'версія 2'},
                {'from': 'IP 10.0.0.1', 'to': 'IP 10.0.0.2'},
                {'from': 'домен.ua', 'to': 'домен.юа'},
                {'from': 'abc-def', 'to': 'абв-гд'},
                {'from': 'email@site.com', 'to': 'пошта@site.com'}]:
        assert translate_fixes_guard(fix) == 'changes digits/latin', fix


def test_guard_rejects_disproportionate_replacement():
    """A replacement more than three times (plus 20) longer than `from` — the model rewrites instead of fixing."""
    assert translate_fixes_guard({'from': 'а' * 10, 'to': 'б' * 50}) == ''
    assert translate_fixes_guard({'from': 'а' * 10, 'to': 'б' * 51}) == 'replacement disproportionately longer'


def test_guard_rejects_from_wider_than_a_fix():
    """`from` longer than 160 chars — the fix cannot be eyeballed; the boundary is inclusive."""
    assert translate_fixes_guard({'from': 'а' * 160, 'to': 'б' * 160}) == ''
    assert translate_fixes_guard({'from': 'а' * 161, 'to': 'б' * 161}) == 'from longer than 160 chars'


# ————— merging lists —————

def test_merge_orders_longest_from_first():
    """Order from long `from` to short: otherwise the short fix eats part of the long one."""
    good, _ = translate_fixes_merge([[{'from': 'Кіев', 'to': 'Київ'},
                                      {'from': 'Кіев, тел. 12', 'to': 'Київ, тел. 12'}]])
    assert [g['from'] for g in good] == ['Кіев, тел. 12', 'Кіев']


def test_merge_first_wins_conflict_and_names_the_winner():
    """One `from` with different `to` — the first wins, the second goes to the report with a reason."""
    good, dropped = translate_fixes_merge([[{'from': 'Кіев', 'to': 'Київ'}],
                                           [{'from': 'Кіев', 'to': 'Кіїв'}]])
    assert [g['to'] for g in good] == ['Київ']
    assert dropped == [{'from': 'Кіев', 'to': 'Кіїв', 'reason': 'conflict: already → Київ'}]


def test_merge_same_fix_twice_is_deduped_without_noise():
    """The same fix from two hands — neither a conflict nor a drop: it appears once in the list."""
    good, dropped = translate_fixes_merge([[{'from': 'очки', 'to': 'окуляри'}]] * 2)
    assert len(good) == 1 and dropped == []


def test_merge_turns_typographic_apostrophe_into_curly():
    """A straight `'` between Cyrillic letters — into `’`: the text reads Ukrainian and the JS literal stays whole."""
    good, _ = translate_fixes_merge([[{'from': 'П`ятниця', 'to': "П'ятниця"}]])
    assert good == [{'from': 'П`ятниця', 'to': 'П’ятниця'}]


def test_merge_apostrophe_needs_cyrillic_on_both_sides():
    """`’` goes only between Cyrillic letters: next to a latin letter the apostrophe stays `'`."""
    good, _ = translate_fixes_merge([[{'from': 'web’сайт', 'to': "web'сайт"},
                                      {'from': "abc''def", 'to': "abc'def"}]])
    assert [g['to'] for g in good] == ["web'сайт", "abc'def"]


def test_merge_drops_fix_that_would_erase_the_word():
    """A fix without a replacement must not collapse into deletion: `to: null` must be dropped."""
    good, dropped = translate_fixes_merge([[{'from': 'Кіев', 'to': None}, {'from': 'Кіев, місто'}]])
    assert good == []
    assert [d['reason'] for d in dropped] == ['empty fix', 'empty fix']


def test_merge_drops_guarded_fixes_with_their_reasons():
    """The guard works during merging too: every dropped fix names its reason, the usable ones are intact."""
    good, dropped = translate_fixes_merge([[{'from': 'Кіев', 'to': 'Київ'},
                                           {'from': 'версія 2.0', 'to': 'версія 2'},
                                           {'from': '', 'to': 'х'},
                                           {'from': 'х', 'to': 'х'}]])
    assert [g['from'] for g in good] == ['Кіев']
    assert [(d['from'], d['reason']) for d in dropped] == [
        ('версія 2.0', 'changes digits/latin'), ('', 'empty fix'), ('х', 'from == to')]


def test_merge_carries_extra_fields_through():
    """Extra fields (`why`, `line`) travel on — a human reads them before `text_grammar apply`."""
    [fix] = translate_fixes_merge([[{'from': 'Кіев', 'to': 'Київ', 'why': 'місто', 'line': 12}]])[0]
    assert fix == {'from': 'Кіев', 'to': 'Київ', 'why': 'місто', 'line': 12}


def test_merge_leaves_input_lists_untouched():
    """Merging does not edit the input: the caller's dictionaries (the model's file) stay as they were."""
    source = [{'from': "П'ятниця", 'to': "П'ятниця"}]
    translate_fixes_merge([source])
    assert source == [{'from': "П'ятниця", 'to': "П'ятниця"}]


# ————— hit checking against a file —————

def test_merge_without_file_never_opens_the_page(monkeypatch):
    """Without `--file` the file is never opened and fixes are never tried: pure list merging."""
    monkeypatch.setattr(fixes_mod, 'text_grammar_apply', _never_apply)
    good, dropped = translate_fixes_merge([[{'from': 'Кіев', 'to': 'Київ'}]])
    assert len(good) == 1 and dropped == []


def test_merge_with_file_drops_zero_hit_and_records_hits(tmp_path, monkeypatch):
    """With `--file` a fix without hits is dropped, a hitting one gets its hits count; the probe runs on a copy."""
    page = tmp_path / 'index.html'
    page.write_text('<p>Київ, тел. 12</p>', encoding='utf-8')
    seen = _apply_probe(monkeypatch, tmp_path, hit_when=lambda f: 'тел.' in f['from'])
    good, dropped = translate_fixes_merge([[{'from': 'Кіев, тел. 12', 'to': 'Київ, тел. 12'},
                                           {'from': 'Кіев', 'to': 'Київ'}]], file=str(page))
    assert [(g['from'], g['hits']) for g in good] == [('Кіев, тел. 12', 1)]
    assert dropped == [{'from': 'Кіев', 'to': 'Київ', 'reason': 'not in text'}]
    assert seen['dry'] is True and seen['order'] == ['Кіев, тел. 12', 'Кіев']
    assert seen['path'] != str(page) and seen['text'] == '<p>Київ, тел. 12</p>'
    assert page.read_text(encoding='utf-8') == '<p>Київ, тел. 12</p>', 'the source file must stay untouched'


def test_merge_with_file_names_fixes_that_miss_whole_list(tmp_path, monkeypatch):
    """All fixes miss the text — no usable ones, each named "not in text", none removed in silence."""
    page = tmp_path / 'page.txt'
    page.write_text('инший текст без змін', encoding='utf-8')
    _apply_probe(monkeypatch, tmp_path, hit_when=lambda f: False)
    good, dropped = translate_fixes_merge([[{'from': 'Кіев', 'to': 'Київ'},
                                           {'from': 'Хмельницьк', 'to': 'Хмельницький'}]], file=str(page))
    assert good == []
    assert [d['reason'] for d in dropped] == ['not in text', 'not in text']


# ————— CLI —————

def test_main_merge_writes_out_and_reports_counts(tmp_path, capsys):
    """CLI `merge a.json b.json --out`: usable ones to the file, dropped ones to stdout, a counter below."""
    a, b, out = _write_lists(tmp_path, [{'from': 'Кіев', 'to': 'Київ', 'why': 'місто'}],
                             [{'from': 'Кіев', 'to': 'Кіїв'}, {'from': '', 'to': 'х'}],
                             tmp_path / 'merged.json')
    rc = main(['merge', str(a), str(b), '--out', str(out)])
    printed = capsys.readouterr().out
    assert rc == 0
    assert json.loads(out.read_text(encoding='utf-8')) == [{'from': 'Кіев', 'to': 'Київ', 'why': 'місто'}]
    assert 'conflict: already → Київ' in printed and 'empty fix' in printed
    assert 'fixes 3 → usable 1, dropped 2' in printed


def test_main_merge_with_file_keeps_only_hits(tmp_path, monkeypatch, capsys):
    """CLI `--file`: the tries run on a copy of the file, only the hitting fix lands in `--out`."""
    page = tmp_path / 'index.html'
    page.write_text('<p>Київ</p>', encoding='utf-8')
    a, out = _write_lists(tmp_path, [{'from': 'Кієв', 'to': 'Київ'},
                                     {'from': 'Хмельницьк', 'to': 'Хмельницький'}],
                          tmp_path / 'merged.json')
    _apply_probe(monkeypatch, tmp_path, hit_when=lambda f: f['from'] == 'Кієв')
    rc = main(['merge', str(a), '--file', str(page), '--out', str(out)])
    assert rc == 0
    assert json.loads(out.read_text(encoding='utf-8')) == [{'from': 'Кієв', 'to': 'Київ', 'hits': 1}]
    assert 'fixes 2 → usable 1, dropped 1' in capsys.readouterr().out


# ————— stand-ins —————


def _write_lists(tmp_path, *args):
    """JSON fix lists in temp files; the last argument is the `--out` path."""
    out = args[-1]
    paths = []
    for i, fixes in enumerate(args[:-1]):
        path = tmp_path / f'{chr(ord("a") + i)}.json'
        path.write_text(json.dumps(fixes, ensure_ascii=False), encoding='utf-8')
        paths.append(path)
    return (*paths, out)


class _TmpIn:
    """A `NamedTemporaryFile` that puts the file in tmp_path: the test never writes to system /tmp."""

    def __init__(self, directory):
        self.directory = directory

    def NamedTemporaryFile(self, suffix='', **_kwargs):
        return open(self.directory / f'copy{suffix}', 'w')


def _apply_probe(monkeypatch, tmp_path, hit_when):
    """A `text_grammar_apply` fake: counts hits via `hit_when` and records where it was called and in what order."""
    seen = {}

    def fake_apply(path, fixes, dry_run=False):
        seen.update(path=path, dry=dry_run, order=[f['from'] for f in fixes],
                    text=open(path, encoding='utf-8').read())
        return [{'from': f['from'], 'to': f['to'], 'hits': 1 if hit_when(f) else 0} for f in fixes]

    monkeypatch.setattr(fixes_mod, 'tempfile', _TmpIn(tmp_path))
    monkeypatch.setattr(fixes_mod, 'text_grammar_apply', fake_apply)
    return seen


def _never_apply(path, fixes, dry_run=False):
    raise AssertionError(f'the file must not be opened: {path}')
