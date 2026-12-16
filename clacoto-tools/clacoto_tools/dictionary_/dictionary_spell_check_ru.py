"""
Spelling of the repository's Russian prose — what `tool_typo` does not catch and cannot.

Search: russian spell check, spelling of prose, aspell dictionary, unknown words, spell check repo docs.

`tool_/tool_typo.py` looks for **mechanical traces of editing**: letters from two
alphabets in one word, words glued together on paste, a word repeated in a row.
It has no spelling on purpose — an attempt to get by with corpus frequency
failed visibly: in an inflected language legitimate word forms resemble each
other more closely («сериалу»/«сериал» — 0.92) than a typo hits a real word
(«пояснем»/«пояснение» — 0.75), and no threshold between those cases exists.

The dictionary removes exactly this trouble. But it alone is not enough, and
this was measured: on the live repository it declared **1758 words** unknown —
the project's whole jargon («докстринг», «воркфлоу», «инвайт», «кронджоб»)
mixed in with real typos. A list that gets switched off by day two.

## ⚠⚠ What tells a typo from a term is not the dictionary but its suggestion

The dictionary offers replacements for an unknown word, and in the two cases
they look different — measured on this very repository:

    кавышки    → кавычки ×74      one letter, and the right word is all over the corpus
    заголошки  → заголовки ×73    the same
    докстринг  → декстрин          three letters, and no such word is in the corpus at all
    кронджоб   → корундом           five letters, a miss

Hence a typo's signature, three conditions at once: the dictionary does **not
know** the word, its suggestion is **one letter** away, and that suggestion
**lives in our corpus**. A term cannot pass all three: it has nowhere to come
from to look like a frequent Russian word.

## ⚠⚠ And two more filters, both measured rather than invented

**Short word.** In a three-letter word one edit is a third of the word, and
«дет» → «нет» (×4195), «кам» → «как», «нод» → «под» come in bundles. A six-letter
threshold removes them all without losing a single real find: 321 → 193.

**A difference in the tail is a word form, not a typo.** «габарити» → «габарит»,
«сервисам» → «сервиса», «рестарты» → «рестарт»: the dictionary does not know a
term's case form and suggests the same term in another case. A typo looks
different — a letter breaks **inside** the word: «кавышки», «заголошки»,
«оригнал», «обьект». The rule cut another half: 193 → 98.

## ⚠ What is not here: agreement and government

«по непустоте вопроса» instead of «по непустому вопросу» is not a typo: the
words are spelled right, the case is wrong. A dictionary misses this by design,
and only proofreading catches it — by a human or a model (`tool_typo --prose`).

## ⚠ Why the namespace is `dictionary_` and not `tool_`

This is not "a tool about the repository" but **work with a language
dictionary**: the engine, its presence, its suggestions. The file name carries
the language (`_ru`) because everything depends on it — the dictionary
package, the liveness probe and the very notion of "similar"; English will
need a neighbouring file, not a flag.
"""
import re
import subprocess
import sys

from collections import Counter
from pathlib import Path

# The file is also run by path. Then the file's own directory is first on the
# paths and the neighbouring namespace is not found at all — the same fix as in
# `tool_/tool_typo.py`.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.text_.text_prose import text_prose_lines

# A word is **Cyrillic only**. Latin is never shown to a Russian dictionary at
# all: it knows none of `workflow`, `INSERT`, `uid`, and the output would drown
# in them. Mixed words are `tool_typo --kind mixed`'s business.
DICTIONARY_SPELL_CHECK_RU_WORD = re.compile(r'[а-яёА-ЯЁ]+')

# Shorter than this a word is not judged: one edit in three letters is a third
# of the word, and such suggestions are found for anything. The measurement is
# in the module header: 321 findings vs 193.
DICTIONARY_SPELL_CHECK_RU_SHORT = 6

# How often a word may occur in the corpus and still count as suspicious.
#
# ⚠ Two, not one: a typo gets copied along with the line when an adjacent file
# is edited after it. Raising further is pointless — three repeats make a word
# declare itself a term.
DICTIONARY_SPELL_CHECK_RU_RARE = 2

# How many letters a dictionary suggestion may sit from the word to count as
# "the very word one meant to write".
#
# ⚠⚠ One — **a measured boundary, not caution**. At distance 1 the output
# consists of typos, at 2 term word forms join it, at 3 there is only noise
# («докстринг» → «декстрин»). People raise it once with `--distance 2` when
# they look with a scope.
DICTIONARY_SPELL_CHECK_RU_NEAR = 1

# How many common letters from the start make a pair "a word and its own word
# form".
#
# ⚠ Five, not four: «времям» → «время» shares four and does not stop being a
# typo, while «ширинам» → «ширина» with six common is an honest case form.
DICTIONARY_SPELL_CHECK_RU_STEM = 5

# The project's own words that are not in the dictionary: one word per line,
# `#` is a comment. It lives in the checked repository's root, not here: every
# project has its own term glossary.
DICTIONARY_SPELL_CHECK_RU_ALLOW = '.spell-allow'

# What to ask the dictionary with. The order is the preference order, the first
# live one is taken.
#
# ⚠⚠ Two engines not out of generosity: `aspell` is on the system almost
# always, but its Russian dictionary may be missing, and `hunspell-ru`
# installs as **data without a binary** — the package drops `.dic`/`.aff` and
# not `hunspell`. The chain "package installed → check available" fails in
# neither direction, so we ask both.
#
# ⚠ Mode `-a` (pipe), not `-l`/`list`: we need not the fact of ignorance but
# the **suggestions** — the whole filtering rides on them (see the header).
DICTIONARY_SPELL_CHECK_RU_ENGINES = (
    ('aspell', ('aspell', '--encoding=utf-8', '-d', 'ru', '-a')),
    ('hunspell', ('hunspell', '-d', 'ru_RU', '-a')))

# How many places to show for one word. A typo lives in one place; more than
# three addresses is no longer a find but a term, and one should look at it,
# not at the list.
DICTIONARY_SPELL_CHECK_RU_PLACES = 3

# Dictionary probe: a pair "real word — corrupted one". The dictionary counts
# as live only if it returned the second and did not return the first.
#
# ⚠⚠ **A pair, not a single word, and a smoke test caught this.** A foreign
# dictionary does not declare Cyrillic unknown — it **passes** it:
# `aspell -d en` answers "проверка" with emptiness exactly like the Russian
# one. With one word "there is a dictionary, but the wrong one" is
# indistinguishable from "the dictionary is in place"; the corrupted word in
# the pair tells the two apart.
DICTIONARY_SPELL_CHECK_RU_PROBE_GOOD = 'проверка'
DICTIONARY_SPELL_CHECK_RU_PROBE_BAD = 'провреказьх'


def dictionary_spell_check_ru(root=None, rare: int = DICTIONARY_SPELL_CHECK_RU_RARE,
                              near: int = DICTIONARY_SPELL_CHECK_RU_NEAR) -> list[dict]:
    """Find typos in the repository's Russian prose via the system dictionary.

    Search: check russian prose spelling, find typos with a system dictionary, unknown russian words with suggestions

    Looks at the same prose as `tool_typo`: `*.py` docstrings and comments, the
    js family's comments and `*.md`; backticked code, fences and addresses are
    already cut from it.

    Args:
        root: repository root; empty — **the current directory**. ⚠ Not like
            `tool_typo`, which takes the shared layer's root by default:
            spelling is asked about the repository you are standing in.
        rare: how often a word may occur and stay suspicious.
        near: how many letters a dictionary suggestion may sit from the word.

    Returns:
        list[dict]: findings with fields `word`, `count`, `like` (what the
        dictionary suggests instead), `like_count` (how often the replacement
        occurs in the corpus), `places`. Order — by replacement frequency,
        descending: the indisputable on top. An empty list means either clean
        or no dictionary; `dictionary_spell_check_ru_ready` says which.

    ⚠⚠ **A find is four conditions at once**, not "the dictionary does not
    know it": the word is six letters or more, it occurs rarely, the suggestion
    is one letter away, and the suggestion lives in our corpus **by its
    middle, not its tail**. Each condition alone does not work — the
    measurements and the reason for each are in the module header.

    ⚠ **No dictionary — an empty list, not an exception.** The check runs in
    the gate before a commit, and it must not crash because of an unconfigured
    machine: a broken gate lets through, it does not hold.
    """
    base = Path(root) if root else Path.cwd()
    if not dictionary_spell_check_ru_ready():
        return []

    counts = Counter()
    places = {}
    for where, line, text in _lines(base):
        for word in DICTIONARY_SPELL_CHECK_RU_WORD.findall(text):
            low = word.lower()
            counts[low] += 1
            places.setdefault(low, []).append(f'{where}:{line}')

    allow = _allow(base)
    asking = {low for low, n in counts.items()
              if len(low) >= DICTIONARY_SPELL_CHECK_RU_SHORT
              and n <= max(1, int(rare)) and low not in allow}
    if not asking:
        return []

    out = []
    for word, hints in _unknown(asking).items():
        like = _like(word, hints, counts, max(1, int(near)))
        if not like:
            continue

        out.append({'word': word, 'count': counts[word], 'like': like,
                    'like_count': counts[like],
                    'places': places[word][:DICTIONARY_SPELL_CHECK_RU_PLACES]})

    return sorted(out, key=lambda row: (-row['like_count'], row['word']))


def dictionary_spell_check_ru_ready() -> str:
    """Which dictionary we check with. Empty string — no Russian dictionary on the system.

    Search: which russian dictionary is installed, aspell or hunspell availability, is the spell checker usable

    Returns:
        str: `aspell` or `hunspell`; empty — neither works.

    ⚠ Checked by **calling**, not by a file being there: `hunspell-ru`
    installs data without a binary, and "package installed" does not yet mean
    "there is something to ask with".

    ⚠⚠ The probe is **a pair of words**, a real one and a corrupted one: a
    foreign dictionary does not declare Cyrillic unknown, it passes it, and
    with one word "wrong language" is indistinguishable from "all fine"
    (see `DICTIONARY_SPELL_CHECK_RU_PROBE_GOOD`).
    """
    for name, command in DICTIONARY_SPELL_CHECK_RU_ENGINES:
        said = _ask(command, (DICTIONARY_SPELL_CHECK_RU_PROBE_GOOD,
                              DICTIONARY_SPELL_CHECK_RU_PROBE_BAD))
        if said is not None and DICTIONARY_SPELL_CHECK_RU_PROBE_BAD in said \
                and DICTIONARY_SPELL_CHECK_RU_PROBE_GOOD not in said:
            return name

    return ''


def main() -> int:
    """CLI: `python -m dictionary_.dictionary_spell_check_ru [--root .] [--rare N]`.

    Search: run the russian spell checker from the command line, spelling check exit code for a hook, check prose spelling as a cli

    The exit code is the number of findings (0 — clean, capped at 125), like
    `tool_typo`: the check is hung as a hook, and a hook reads the code rather
    than eyeballing the output.
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='Typos in Russian prose via the system dictionary: a word the '
                    'dictionary does not know, whose replacement is a frequent word '
                    'of our corpus one letter away.')
    ap.add_argument('--root', default='', help='root; empty — the current directory')
    ap.add_argument('--rare', type=int, default=DICTIONARY_SPELL_CHECK_RU_RARE,
                    help='how often a word may occur (default '
                         f'{DICTIONARY_SPELL_CHECK_RU_RARE})')
    ap.add_argument('--distance', type=int, default=DICTIONARY_SPELL_CHECK_RU_NEAR,
                    help=f'letters to the replacement (default {DICTIONARY_SPELL_CHECK_RU_NEAR}; '
                         '2 adds term word forms)')
    ns = ap.parse_args()

    engine = dictionary_spell_check_ru_ready()
    if not engine:
        print('no Russian dictionary on the system — check skipped.\n'
              'to install: sudo apt install -y aspell-ru')
        return 0

    rows = dictionary_spell_check_ru(ns.root or None, rare=ns.rare, near=ns.distance)
    if not rows:
        print(f'no spelling findings (dictionary: {engine}; '
              'agreement and government are not checked)')
        return 0

    print(f'📖 LOOKS LIKE A TYPO — {len(rows)} (dictionary: {engine})')
    for row in rows:
        print(f"  «{row['word']}» ×{row['count']}  →  looks like «{row['like']}» "
              f"×{row['like_count']}")
        for place in row['places']:
            print(f'      {place}')

    return min(len(rows), 125)


def _like(word: str, hints: list, counts, near: int) -> str:
    """What the dictionary suggests for the word, if that looks like a typo.

    Empty string — not similar: the replacement is far, absent from the corpus,
    or differs from the word by a tail only (that is, it is the same term's
    case form).

    ⚠ Suggestions with a space or a hyphen are dropped: `непустоте` →
    `не пустоте` is not replacing a word but splitting one, and its distance is
    always small — almost every glued term has such suggestions.
    """
    near_ones = [(_distance(word, one), one) for one in hints
                 if ' ' not in one and '-' not in one and counts.get(one)]
    fits = [pair for pair in near_ones
            if pair[0] <= near and not _same_stem(word, pair[1])]
    if not fits:
        return ''

    return min(fits, key=lambda pair: (pair[0], -counts[pair[1]]))[1]


def _same_stem(word: str, like: str) -> bool:
    """The words differ by the tail only — so this is one stem in two forms.

    ⚠⚠ The main filter after the dictionary, and not a cosmetic one: the
    dictionary does not know terms' case forms and suggests the same term in
    another case — «габарити» → «габарит», «сервисам» → «сервиса»,
    «рестарты» → «рестарт». A typo breaks a letter **inside** the word:
    «кавышки», «заголошки», «оригнал». Measured: 193 findings vs 98.
    """
    common = 0
    for one, two in zip(word, like):
        if one != two:
            break
        common += 1

    return (common >= DICTIONARY_SPELL_CHECK_RU_STEM
            and common >= min(len(word), len(like)) - 2)


def _lines(base: Path) -> list[tuple]:
    """The repository's prose as triples (file, line, text).

    ⚠ Taken from `text_.text_prose` (`text_prose_lines`) and parsed back, not
    gathered with our own walk: cutting backticked code, fences and addresses is
    its job, and a second copy of those rules would silently drift from the first.
    """
    out = []
    for row in text_prose_lines(str(base)).split('\n'):
        where, _, text = row.partition('\t')
        path, _, line = where.rpartition(':')
        if path and line.isdigit():
            out.append((path, int(line), text))

    return out


def _unknown(words) -> dict:
    """Words unknown to the dictionary and its suggestions: `{word: [replacements]}`.

    Asked in **one call** for all words: thirteen thousand `aspell` launches
    would cost minutes, one process — seconds.

    ⚠ The `-a` answer is read line by line, and only the `&` lines concern us —
    "do not know, here are replacements". A `#` line ("do not know, no
    replacements") cannot become a find by the filter's design: with no
    replacement there is nothing to compare against.
    """
    command = next((c for n, c in DICTIONARY_SPELL_CHECK_RU_ENGINES
                    if n == dictionary_spell_check_ru_ready()), None)
    if not command:
        return {}

    said = _ask(command, sorted(words), timeout=600)
    if said is None:
        return {}

    out = {}
    for line in said.split('\n'):
        if not line.startswith('&'):
            continue

        head, _, tail = line.partition(':')
        parts = head.split()
        if len(parts) > 1:
            out[parts[1].lower()] = [one.strip().lower() for one in tail.split(',')
                                     if one.strip()]

    return out


def _ask(command, words, timeout: int = 60):
    """Ask a dictionary engine about words. `None` — no engine or it did not answer.

    ⚠ The first input line is `!`: for both engines that is "lax mode";
    without it they parse a long word list as commands at the first `*` or `+`
    at the start of a line.
    """
    try:
        done = subprocess.run(command, input='!\n' + '\n'.join(words) + '\n',
                              text=True, encoding='utf-8', capture_output=True,
                              timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None

    return done.stdout if done.returncode == 0 else None


def _distance(first: str, second: str) -> int:
    """How many edits (insert, delete, substitute) between words — Levenshtein.

    ⚠ A length difference over three answers at once: only close pairs concern
    us, and building the full matrix for an obviously far pair is pointless —
    a run has thirteen thousand words, each with up to forty replacements.
    """
    if abs(len(first) - len(second)) > 3:
        return 9

    prev = list(range(len(second) + 1))
    for i, one in enumerate(first, 1):
        cur = [i]
        for j, two in enumerate(second, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (one != two)))
        prev = cur

    return prev[-1]


def _allow(base: Path) -> set:
    """The project's own words from `.spell-allow`. No file — an empty set."""
    path = base / DICTIONARY_SPELL_CHECK_RU_ALLOW
    try:
        rows = path.read_text(encoding='utf-8').split('\n')
    except OSError:
        return set()

    return {one.strip().lower() for one in rows
            if one.strip() and not one.lstrip().startswith('#')}


if __name__ == '__main__':
    raise SystemExit(main())
