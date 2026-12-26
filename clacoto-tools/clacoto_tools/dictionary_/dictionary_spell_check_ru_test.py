"""Tests for `dictionary_spell_check_ru`: the typo signature — offline, without a system dictionary.

The engine is faked at the single point where it is asked (`_ask`): the probe pair,
the parsing of `-a` output, the four filter conditions and the output order all run
on the real logic and a real mini-corpus in `tmp_path`. `aspell`/`hunspell` are
never called — the check stands as a pre-commit check and must behave like silence
where there is no dictionary.
"""
import subprocess
import sys
from collections import Counter
from pathlib import Path

import clacoto_tools.dictionary_.dictionary_spell_check_ru as spell
from clacoto_tools.dictionary_.dictionary_spell_check_ru import (
    dictionary_spell_check_ru, dictionary_spell_check_ru_ready, main)


# ————— word and distance —————

def test_word_split_takes_only_cyrillic():
    """Latin case and mixed words are not given to the prose: only Cyrillic makes the sample."""
    words = spell.DICTIONARY_SPELL_CHECK_RU_WORD.findall(
        'workflow кавычки INSERT uid Ёлка ёлка-раз two')
    assert words == ['кавычки', 'Ёлка', 'ёлка', 'раз']


def test_distance_counts_single_edits():
    """Substituting, inserting and deleting a letter — one edit each; equal words — zero."""
    assert spell._distance('кавышки', 'кавычки') == 1
    assert spell._distance('оригинал', 'оригнал') == 1      # a missing letter
    assert spell._distance('abc', 'abc') == 0
    assert spell._distance('abc', 'abcd') == 1             # an insertion
    assert spell._distance('abcd', 'abc') == 1             # a deletion


def test_distance_far_pair_shortcuts_to_nine():
    """A length difference over three — nine; the full matrix is not built for a far pair."""
    assert spell._distance('abc', 'abcdefg') == 9
    assert spell._distance('', 'abcd') == 9
    assert spell._distance('abc', 'abcdef') == 3           # exactly three — still counted


# ————— "the same word in another form" —————

def test_same_stem_tail_only_pairs_are_forms():
    """Differing by the tail only — that is a term's case form, not a typo."""
    for word, like in (('габарити', 'габарит'), ('сервисам', 'сервиса'),
                       ('рестарты', 'рестарт'), ('ширинам', 'ширина')):
        assert spell._same_stem(word, like), (word, like)


def test_same_stem_inner_break_is_typo():
    """A letter broken inside — a common prefix will not cover it: «кавышки» is not «кавычки»."""
    for word, like in (('кавышки', 'кавычки'), ('обьект', 'объект'),
                       ('оригнал', 'оригинал'), ('заголошки', 'заголовки'),
                       ('лотерея', 'лотарея')):
        assert not spell._same_stem(word, like), (word, like)


# ————— picking the replacement —————

def test_like_picks_near_hint_present_in_corpus():
    """One letter to a frequent corpus word — that is the replacement, and it is named."""
    assert spell._like('кавышки', ['кавычки'], Counter({'кавычки': 74}), 1) == 'кавычки'  # cyrillic-key: Russian spell-check test data


def test_like_drops_absent_far_hyphenated_and_split_hints():
    """The replacement must live in the corpus, sit close, and be a word, not a split."""
    assert spell._like('докстринг', ['декстрин'], Counter(), 1) == ''       # absent from the corpus
    assert spell._like('непустоте', ['не пустоте'], Counter({'не пустоте': 5}), 1) == ''  # cyrillic-key: Russian spell-check test data
    assert spell._like('похорошему', ['по-хорошему'], Counter({'по-хорошему': 5}), 1) == ''  # cyrillic-key: Russian spell-check test data
    assert spell._like('файлик', ['файл'], Counter({'файл': 4}), 1) == ''   # two letters — too far  # cyrillic-key: Russian spell-check test data


def test_like_drops_wordform_of_same_term():
    """The suggestion is the same term in another case: no find, the dictionary hints a form."""
    assert spell._like('габарити', ['габарит'], Counter({'габарит': 9}), 1) == ''  # cyrillic-key: Russian spell-check test data


def test_like_prefers_nearer_then_frequent():
    """Closeness first; only at equal closeness — corpus frequency."""
    assert spell._like('лотерея', ['лотаре', 'лотарея'],
                       Counter({'лотаре': 50, 'лотарея': 3}), 2) == 'лотарея'  # cyrillic-key: Russian spell-check test data
    # equal closeness — take the one that lives in the corpus more often:
    assert spell._like('лотерея', ['лотарея', 'лотврея'],
                       Counter({'лотарея': 5, 'лотврея': 50}), 1) == 'лотврея'  # cyrillic-key: Russian spell-check test data


# ————— talking to the engine —————

def test_ask_builds_pipe_input_and_reads_stdout(monkeypatch):
    """Input — the `!` line and the words line by line; output — stdout at exit code 0."""
    seen = {}

    def fake_run(command, input=None, **kwargs):
        seen.update(command=command, input=input, kwargs=kwargs)
        return subprocess.CompletedProcess(command, 0, stdout='@x\n& foo 1 1: bar\n', stderr='')

    monkeypatch.setattr(spell.subprocess, 'run', fake_run)
    said = spell._ask(('aspell', '-a'), ('кавышки', 'файлик'))

    assert seen['input'] == '!\nкавышки\nфайлик\n'
    assert seen['kwargs']['encoding'] == 'utf-8' and seen['kwargs']['capture_output'] is True
    assert said and said.startswith('@x')


def test_ask_silent_on_failure_and_absent_engine(monkeypatch):
    """Engine dead, not found or a nonzero exit code — `None`, not an exception."""
    def run_absent(*a, **kw):
        raise FileNotFoundError('aspell')

    monkeypatch.setattr(spell.subprocess, 'run', run_absent)
    assert spell._ask(('aspell',), ('слово',)) is None

    monkeypatch.setattr(spell.subprocess, 'run',
                        lambda *a, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired('a', 1)))
    assert spell._ask(('aspell',), ('слово',)) is None

    monkeypatch.setattr(spell.subprocess, 'run',
                        lambda *a, **kw: subprocess.CompletedProcess(a[0], 2, stdout='x', stderr='boom'))
    assert spell._ask(('aspell',), ('слово',)) is None


# ————— probe: is the Russian dictionary alive —————

def test_ready_takes_first_engine_that_flags_only_corrupted(monkeypatch):
    """`aspell` with a Russian dictionary: flags the corrupted word, stays silent on the real one."""
    def fake_ask(command, words, timeout=60):
        if command[0] == 'aspell':
            return f'# {spell.DICTIONARY_SPELL_CHECK_RU_PROBE_BAD} 1 1\n'
        return None

    monkeypatch.setattr(spell, '_ask', fake_ask)
    assert dictionary_spell_check_ru_ready() == 'aspell'


def test_ready_skips_engine_that_passes_cyrillic_or_flags_both(monkeypatch):
    """A foreign dictionary passes Cyrillic, "flag-all" knows the corrupted one too — neither qualifies."""
    def fake_ask(command, words, timeout=60):
        if command[0] == 'aspell':
            return ''                                    # silent on both the good and the broken one
        return f'# {spell.DICTIONARY_SPELL_CHECK_RU_PROBE_GOOD} 1 1\n' \
               f'# {spell.DICTIONARY_SPELL_CHECK_RU_PROBE_BAD} 1 1\n'

    monkeypatch.setattr(spell, '_ask', fake_ask)
    assert dictionary_spell_check_ru_ready() == ''


def test_ready_falls_to_hunspell_when_aspell_dead(monkeypatch):
    """`aspell` without a Russian dictionary is dead — take `hunspell` if it passed the probe."""
    def fake_ask(command, words, timeout=60):
        if command[0] == 'aspell':
            return None
        return f'# {spell.DICTIONARY_SPELL_CHECK_RU_PROBE_BAD} 1 1\n'

    monkeypatch.setattr(spell, '_ask', fake_ask)
    assert dictionary_spell_check_ru_ready() == 'hunspell'


# ————— parsing `-a` output and prose —————

def test_unknown_parses_pipe_lines(monkeypatch):
    """The `&` lines read into {word: replacements} (lowercased); `#`, `@`, `?` — skipped."""
    monkeypatch.setattr(spell, 'dictionary_spell_check_ru_ready', lambda: 'aspell')

    def fake_ask(command, words, timeout=60):
        assert command[0] == 'aspell'
        return ('@(#) Aspell 0.60.8\n'
                '& Кавышки 1 74: Кавычки, кавычек\n'
                '# дурень 1 1\n'
                '& сервисам 1 2: сервиса,\tсервису\n'
                '? f 0 0\n')

    monkeypatch.setattr(spell, '_ask', fake_ask)
    assert spell._unknown({'кавышки', 'дурень', 'сервисам'}) == \
        {'кавышки': ['кавычки', 'кавычек'], 'сервисам': ['сервиса', 'сервису']}  # cyrillic-key: Russian spell-check test data


def test_unknown_without_working_engine_is_empty(monkeypatch):
    """No dictionary — an empty answer without calling the engine; engine dead — also empty."""
    monkeypatch.setattr(spell, 'dictionary_spell_check_ru_ready', lambda: '')
    monkeypatch.setattr(spell, '_ask',
                        lambda *a, **kw: (_ for _ in ()).throw(AssertionError('nobody to ask')))
    assert spell._unknown({'кавышки'}) == {}

    monkeypatch.setattr(spell, 'dictionary_spell_check_ru_ready', lambda: 'aspell')
    monkeypatch.setattr(spell, '_ask', lambda *a, **kw: None)
    assert spell._unknown({'кавышки'}) == {}


def test_lines_parses_prose_rows(monkeypatch):
    """`text_prose_lines` rows parse back; junk without an address and a number is skipped."""
    monkeypatch.setattr(spell, 'text_prose_lines', lambda root: (
        'a.py:3\tтекст\nb.md:10\tдругое\nмусор без таба\na.py:икс\tне номер'))
    assert spell._lines(Path('/x')) == [('a.py', 3, 'текст'), ('b.md', 10, 'другое')]


def test_allow_reads_words_skips_comments_and_absence(tmp_path):
    """.spell-allow: words lowercased, blanks and comments skipped; no file — empty."""
    (tmp_path / spell.DICTIONARY_SPELL_CHECK_RU_ALLOW).write_text(
        'Кронджоб\n\n# own terms\n  воркфлоу  \n', encoding='utf-8')
    assert spell._allow(tmp_path) == {'кронджоб', 'воркфлоу'}
    assert spell._allow(tmp_path / 'nope') == set()


# ————— whole: the typo signature on a mini-corpus —————

CORPUS = """про кавычки в разметке
кавычки и ещё кавычки повсюду
этот случай — кавышки, тут опечатка
габарит прописан: габарит и габарит
габарити — тут падеж спорный
докстринг и есть докстринг
файл файл файл файл
файлик короткий
кам короткое слово
терминов терминов терминов в перечне
кронджоб тут термин
"""


def test_typo_detected_and_others_filtered(tmp_path, monkeypatch):
    """A find — four conditions at once: a rare word of six letters and a one-letter suggestion."""
    root = _repo(tmp_path, allow='# own terms\nкронджоб\n')
    asked = []
    unknown = {'кавышки': ['кавычки'], 'габарити': ['габарит'],  # cyrillic-key: Russian spell-check test data
               'докстринг': ['декстрин'], 'файлик': ['файл'], 'кронджоб': ['кронджейб']}
    monkeypatch.setattr(spell, '_ask', _engine(unknown, asked))

    rows = dictionary_spell_check_ru(root)

    [row] = rows
    assert row['word'] == 'кавышки' and row['count'] == 1
    assert row['like'] == 'кавычки' and row['like_count'] == 3
    assert len(row['places']) == 1 and row['places'][0].startswith('pkg/mod.py:')
    # a term's form («габарити»), a term outside the corpus («докстринг») — dropped after the dictionary;
    # short, frequent and allowed — before it:
    assert 'кам' not in asked and 'кронджоб' not in asked
    assert 'терминов' not in asked and 'кавычки' not in asked
    assert 'кавышки' in asked and 'габарити' in asked


def test_root_defaults_to_current_dir(tmp_path, monkeypatch):
    """Without `root` the current directory is asked, not the shared layer's root."""
    root = _repo(tmp_path)
    monkeypatch.setattr(spell, '_ask', _engine({'кавышки': ['кавычки']}))  # cyrillic-key: Russian spell-check test data
    monkeypatch.chdir(root)

    assert [row['word'] for row in dictionary_spell_check_ru()] == ['кавышки']


def test_no_dictionary_is_silence_not_crash(tmp_path, monkeypatch):
    """Not one live engine — an empty list, not an exception: the check does not hold."""
    monkeypatch.setattr(spell, '_ask', lambda command, words, timeout=60: None)
    assert dictionary_spell_check_ru(tmp_path / 'nope') == []


def test_wider_near_admits_farther_replacement(tmp_path, monkeypatch):
    """`near=2` pulls in farther suggestions; by default they are out, order — by replacement frequency."""
    root = _repo(tmp_path)
    monkeypatch.setattr(spell, '_ask',
                        _engine({'кавышки': ['кавычки'], 'файлик': ['файл']}))  # cyrillic-key: Russian spell-check test data

    assert [row['word'] for row in dictionary_spell_check_ru(root)] == ['кавышки']
    assert [row['word'] for row in dictionary_spell_check_ru(root, near=2)] == \
        ['файлик', 'кавышки']            # «файл» ×4 in the corpus — more frequent than «кавычки» ×3


def test_rare_zero_clamped_to_one(tmp_path, monkeypatch):
    """`rare=0` does not switch the check off: the threshold clamps to one, a twice-occurring word is not asked."""
    root = _repo(tmp_path)
    asked = []
    unknown = {'кавышки': ['кавычки'], 'докстринг': ['декстрин', 'докстрин']}  # cyrillic-key: Russian spell-check test data
    monkeypatch.setattr(spell, '_ask', _engine(unknown, asked))

    rows = dictionary_spell_check_ru(root, rare=0)

    assert [row['word'] for row in rows] == ['кавышки']
    assert 'докстринг' not in asked      # twice in the corpus — above the clamped threshold


def test_places_capped_at_three(tmp_path, monkeypatch):
    """No more than three addresses shown — a typo lives in one place, not in a list."""
    lines = ('лотерея и лотерея\nлотерея снова тут\nтут снова лотерея и снова\n'
             'лотарея дважды и лотарея')
    root = _repo(tmp_path, lines)
    monkeypatch.setattr(spell, '_ask', _engine({'лотерея': ['лотарея'], 'лотарея': []}))  # cyrillic-key: Russian spell-check test data

    [row] = dictionary_spell_check_ru(root, rare=4)

    assert row['word'] == 'лотерея' and row['count'] == 4
    assert row['like'] == 'лотарея' and row['like_count'] == 2
    assert len(row['places']) == 3


# ————— CLI —————

def test_cli_no_dictionary_skips_with_hint(monkeypatch, capsys):
    """No dictionary — an explanation with the install command and code 0: a hook must not crash."""
    monkeypatch.setattr(spell, 'dictionary_spell_check_ru_ready', lambda: '')
    monkeypatch.setattr(sys, 'argv', ['dictionary_spell_check_ru', '--root', '/unused'])

    assert main() == 0
    assert 'aspell-ru' in capsys.readouterr().out


def test_cli_clean_reports_engine_and_zero(monkeypatch, capsys):
    """Clean — a line naming the dictionary and code 0; silence is not allowed."""
    monkeypatch.setattr(spell, 'dictionary_spell_check_ru_ready', lambda: 'aspell')
    monkeypatch.setattr(spell, 'dictionary_spell_check_ru', lambda *a, **kw: [])
    monkeypatch.setattr(sys, 'argv', ['dictionary_spell_check_ru'])

    assert main() == 0
    out = capsys.readouterr().out
    assert 'no spelling findings' in out and 'aspell' in out


def test_cli_prints_findings_returns_count(monkeypatch, capsys):
    """Findings — a heading with a count, "word → replacement" pairs and addresses; the code — the finding count."""
    rows = [{'word': 'кавышки', 'count': 1, 'like': 'кавычки', 'like_count': 74,
             'places': ['pkg/mod.py:7', 'pkg/mod.py:31']}]
    monkeypatch.setattr(spell, 'dictionary_spell_check_ru_ready', lambda: 'aspell')
    monkeypatch.setattr(spell, 'dictionary_spell_check_ru', lambda *a, **kw: rows)
    monkeypatch.setattr(sys, 'argv', ['dictionary_spell_check_ru'])

    assert main() == 1
    out = capsys.readouterr().out
    assert 'LOOKS LIKE A TYPO — 1' in out and '«кавышки»' in out and 'pkg/mod.py:31' in out


def test_cli_exit_code_capped_at_125(monkeypatch):
    """The exit code caps at 125: a hook reads the code, and return codes are below 256."""
    rows = [{'word': 'слово', 'count': 1, 'like': 'слова', 'like_count': 2, 'places': []}
            for _ in range(200)]
    monkeypatch.setattr(spell, 'dictionary_spell_check_ru_ready', lambda: 'aspell')
    monkeypatch.setattr(spell, 'dictionary_spell_check_ru', lambda *a, **kw: rows)
    monkeypatch.setattr(sys, 'argv', ['dictionary_spell_check_ru'])

    assert main() == 125


# ————— stand-ins —————

def _engine(unknown, asked=None):
    """A fake dictionary: `unknown` is {word: [replacements]}, it "knows" every other word.

    Answers the way a live Russian engine does in `-a` mode: marks the probe pair
    ("do not know the corrupted one", stays silent on the real one), and says
    nothing about a corpus word it knows.
    """
    def ask(command, words, timeout=60):
        words = list(words)
        if asked is not None:
            asked.extend(words)
        if spell.DICTIONARY_SPELL_CHECK_RU_PROBE_GOOD in words:
            return f'# {spell.DICTIONARY_SPELL_CHECK_RU_PROBE_BAD} 1 1\n'

        out = []
        for word in words:
            if word not in unknown:
                continue
            hints = ', '.join(unknown[word])
            out.append(f'& {word} 1 {len(unknown[word])}: {hints}\n' if unknown[word]
                       else f'# {word} 1 1\n')
        return ''.join(out)

    return ask


def _repo(tmp_path, lines=None, allow=''):
    """A mini-repository: prose in `pkg/mod.py` comments and an optional `.spell-allow`."""
    root = tmp_path / 'repo'
    (root / 'pkg').mkdir(parents=True)
    body = '\n'.join(f'# {row}' for row in (CORPUS if lines is None else lines).splitlines()
                     if row)
    (root / 'pkg' / 'mod.py').write_text(f'"""Модуль."""\n{body}\n', encoding='utf-8')
    if allow:
        (root / spell.DICTIONARY_SPELL_CHECK_RU_ALLOW).write_text(allow, encoding='utf-8')
    return root
