"""
The scoring leaf of the find family: the word kernel, the verdict thresholds, the record predicates.

Search: find scoring kernel, confidence verdict thresholds, query word match groups, stemming leaf.

Every entry point of the search needs the same three things and nothing else: how a query becomes
comparable words (`_tokens`, `_stem`, the Russian → English map and its fold
`tool_find_score_translate_ru`), how a hit's weight and coverage become a verdict
(`tool_find_score_confidence` over the thresholds below), and which records are tests or
the search itself (`_is_test`, `tool_find_score_is_self`). The weight floors are settings
(`search.found_min_weight`, `search.weak_min_weight`), read lazily through
`tool_find_score_weight_floors` so every consumer uses one source of truth. The leaf imports
nothing from `clacoto` at import time — so the hub (`tool_find`), the journal, the hook, the
statistics and any future consumer may take them at the top level without closing a circle back
to the hub.

Split out of `tool_find` (import-cycle cut): the scoring path is the hottest one — every search CLI
runs it — and its behavior is pinned byte-identical by the `tool_find_*_test` suites. The hub keeps
the ranking (`tool_find`, `tool_find_score`, `_tool_find_rank`) and re-exports every name below under
the family's own names for the lazy importers.
"""
import re
from functools import lru_cache
from pathlib import Path

# --- the word kernel: a query becomes comparable words ---

# Words that describe intent, not the subject: in the inventory they mean nothing.
# Demonstrative and personal pronouns are the same links: "which table did they hide
# it in" searches for a table, not for "they"; the journal shows that pronouns catch junk.
TOOL_FIND_STOP = frozenset((
    'как', 'что', 'чем', 'где', 'для', 'это', 'или', 'без', 'над', 'под', 'при',
    'хочу', 'нужно', 'надо', 'мне', 'сделать', 'получить',
    'они', 'этот', 'эта', 'эти', 'эту', 'этого', 'этом', 'этой', 'этим',
    'них', 'нее', 'неё', 'него',
    # English function words: they describe intent, not the subject.
    'the', 'and', 'for', 'with', 'from', 'that', 'this', 'these', 'those',
    'are', 'was', 'were', 'has', 'have', 'had', 'can', 'will', 'would',
    'should', 'could', 'about', 'into', 'over', 'under', 'between', 'their',
    'there', 'here', 'them', 'they', 'its', 'you', 'your', 'but', 'not',
    'all', 'any', 'some', 'more', 'most', 'other', 'also', 'just', 'only',
    'very', 'same', 'such', 'now', 'how', 'why', 'who', 'what', 'when',
    'where', 'which', 'while', 'because', 'before', 'after', 'during',
    'against', 'does', 'done', 'been', 'being', 'py',
))

TOOL_FIND_SPLIT = re.compile(r'[^0-9a-zа-яё]+')

# Russian endings stripped before comparing words — only those after which the root
# stays no shorter than `TOOL_FIND_MIN_ROOT`; order: longest to shortest. Root
# alternations ("закрыть"/"закрывается") are not afraid of endings — the synonym
# table is for those.
TOOL_FIND_ENDINGS = tuple(sorted((
    'ивать', 'ывать', 'овать', 'евать', 'аться', 'яться',
    'ывали', 'ивали', 'овали', 'ывала', 'ивала', 'овала', 'ывало', 'ивало', 'овало',
    'ются', 'ется', 'ятся', 'аются', 'ались', 'ание', 'ение', 'ние',
    'ться', 'тся', 'ься', 'ала', 'яла', 'ало', 'яло', 'али', 'яли', 'ила', 'ыло',
    'ули', 'или', 'ает', 'яет', 'ует', 'иет', 'ают', 'яют', 'уют', 'ешь', 'ишь',
    'ёт', 'уем', 'им', 'ите', 'ими', 'ями', 'ами', 'ыми', 'ого', 'его', 'ому', 'ему',
    'ых', 'их', 'ах', 'ях', 'ам', 'ям', 'ия', 'ья', 'ию', 'ью', 'ов', 'ев', 'ий',
    'ый', 'ие', 'ые', 'ая', 'яя', 'ую', 'юю', 'ой', 'ей', 'ать', 'ять', 'ть', 'ти',
    'чь', 'ся', 'ла', 'ло', 'ли', 'ет', 'ут', 'ют', 'ат', 'ят', 'ит', 'а', 'я', 'ы',
    'и', 'о', 'е', 'у', 'ю', 'ь',
), key=len, reverse=True))
TOOL_FIND_CYRILLIC = re.compile(r"[\u0400-\u04FF]")
TOOL_FIND_MIN_ROOT = 4          # the root left after stripping an ending

# English suffixes stripped before comparing Latin words — the same idea as
# `TOOL_FIND_ENDINGS` for Russian: snapshots, capturing, captured normalise to a common
# root; a doubled consonant left by the suffix folds to one (running → run). Order:
# longest first; the root stays at least `TOOL_FIND_EN_MIN_ROOT` letters.
TOOL_FIND_EN_ENDINGS = ('ing', 'ed', 'es', 's')
TOOL_FIND_EN_MIN_ROOT = 3

# The Russian → English map for the Cyrillic fallback (see `tool_find_translate_ru`).
TOOL_FIND_RU_EN_FILE = Path(__file__).resolve().parent / 'tool_find_ru_en.txt'

# --- the verdict: weights and coverage become `confident` / `weak` / `none` ---

TOOL_FIND_WEAK = 0.8            # match quality below which the output is called weak: a finding covering
                                # most word groups but not the query whole is a starting point, not an answer

# The weight floors are NOT constants here: they are the settings `search.found_min_weight`
# (default 25.0) and `search.weak_min_weight` (default 0.0 — no weak band). Both the hook and
# the journal call `tool_find_score_confidence`, so the setting outranks everything. The old
# 5.0 confident floor showed a ✓ for the owner's reported top weight 24.65; 25.0 is the round
# equivalent on the measured scale (median shown weight 13.78, q75 24.61; no English query in
# the observed journal reached 80). A weak band, when a reader sets 0 < weak < found, puts the
# range [weak, found) into the yellow `?`; below it the search is a miss.
#
# The confident verdict, unlike `weak`, is about the **top** hit, not the whole output — it
# is what the shows journal records and the console line marks. A green check promises "this
# is the tool", so every road to it must leave no doubt. A partial-coverage road needs a real
# lead — 1.5× the runner-up; the earlier 1.05 let a top that led by 5% while matching half the
# query words wear a green check, and a lead that thin is two guesses, not an answer — and at
# least half the query words matched: a top resting on one word of a multi-word query is a
# candidate, never an answer. A one-word query is its own trap: every hit that contains the
# word covers it wholly, so there coverage promises nothing and only a lead of 1.1× separates
# the tool from the field.
TOOL_FIND_CONFIDENT_MARGIN = 1.5    # the lead over the runner-up from which a partial-coverage top stands alone
TOOL_FIND_CONFIDENT_MIN_COVERAGE = 0.5   # the margin road closes below it: half the query words is the least an answer may rest on
TOOL_FIND_CONFIDENT_SOLO_MARGIN = 1.1    # a one-word query: the lead a full-coverage top needs — its coverage proves nothing here
TOOL_FIND_CONFIDENT_COVERAGE = TOOL_FIND_WEAK   # the words of the query covered — the same honest line as `weak`

# The settings keys and the weak-band sentinel: 0.0 — no weak band, everything below the found
# floor is a miss (the owner's default: a low weight says "not found", not a timid "maybe").
TOOL_FIND_SCORE_FOUND_SETTING = 'search.found_min_weight'
TOOL_FIND_SCORE_WEAK_SETTING = 'search.weak_min_weight'
TOOL_FIND_SCORE_WEAK_BAND_OFF = 0.0


def tool_find_score_found_min_weight() -> float:
    """The found floor: env `CLACOTO_SEARCH_FOUND_MIN_WEIGHT` over the setting over 25.0.

    Search: search weight floor setting, found minimum weight, threshold below which not found

    The setting row in `config_/config_setting.py` is the one declaration; this accessor is the
    one reader every consumer calls. A non-numeric env falls back to the declared default.
    """
    from clacoto.config_.config_setting import config_setting_get
    return float(config_setting_get(TOOL_FIND_SCORE_FOUND_SETTING))


def tool_find_score_weight_floors() -> tuple[float, float]:
    """The `(weak_min, found_min)` weight floors of the search verdict.

    Search: search weight floors, weak floor and found floor, verdict weight thresholds

    `weak_min` never exceeds `found_min`: a weak band equal to or above the found floor is
    closed (`found_min`), so a reader that raises the found floor never gets an accidental
    weak band above it. The weak-band sentinel 0.0 means no weak band.
    """
    from clacoto.config_.config_setting import config_setting_get
    found = float(config_setting_get(TOOL_FIND_SCORE_FOUND_SETTING))
    weak = float(config_setting_get(TOOL_FIND_SCORE_WEAK_SETTING))
    if weak <= TOOL_FIND_SCORE_WEAK_BAND_OFF or weak >= found:
        weak = found
    return weak, found


def tool_find_score_floor_verdict(weight, verdict: str = '') -> str:
    """Clamp a stored verdict to the configured weight floors.

    Search: clamp verdict to weight floor, not found below threshold, verdict by weight

    A numeric weight below the weak floor is `none`, below the found floor is `weak`; at or
    above the found floor a stored coverage/margin `weak` stays weak and a stored `confident`
    stays confident — a stored `none` with a real weight was the old floor's word, so lowering
    the setting promotes it to `confident`. A missing or non-numeric weight leaves a stored
    verdict alone; no stored verdict means `weak` — never a ✓ without a number. This is the one
    clamp the hook uses for old records and the journal uses for direct callers.
    """
    stored = verdict if verdict in ('confident', 'weak', 'none') else ''
    try:
        w = float(weight)
    except (TypeError, ValueError):
        return stored or 'weak'
    weak_min, found_min = tool_find_score_weight_floors()
    if w < weak_min:
        return 'none'
    if w < found_min:
        return 'weak'
    return stored if stored in ('confident', 'weak') else 'confident'

# --- the record predicates: which records are the search's own ---

# The tool removes itself from the output: "search for the tool-search tool" is not an
# answer, and the example words from its docstrings would otherwise become corpus and
# catch other people's queries.
TOOL_FIND_SELF = 'tool_/tool_find.py'


def tool_find_score_confidence(found: list[dict], words: int = 0) -> tuple[str, float | None]:
    """The verdict of the top hit: `confident` / `weak` / `none`, and its weight.

    Search: is the top hit confident, verdict of a search top, confident weak none ranking verdict

    The weight floor is `search.found_min_weight` (default 25.0), and the weak band below it
    is `search.weak_min_weight` (default 0.0 — off): below the weak floor the verdict is
    `none` (a miss), in the band — `weak`, at or above the found floor the top leaves no
    doubt if either the matched words cover the query (`TOOL_FIND_CONFIDENT_COVERAGE`) — with
    one exception: a one-word query (`words == 1`) is covered wholly by every hit that
    contains the word, so there the top must also lead the runner-up by
    `TOOL_FIND_CONFIDENT_SOLO_MARGIN`. Or the top stands on partial coverage no thinner than
    `TOOL_FIND_CONFIDENT_MIN_COVERAGE` with a lead of `TOOL_FIND_CONFIDENT_MARGIN` over the
    runner-up. A thin cover, a tie, a lonely word — a candidate, not an answer: `weak`; with no
    findings — `none`. The verdict is computed where the search is shown (the journal write),
    so the hook, the console line, the statistics and the memory read one number, not two
    guesses. `words` is the number of content words in the query, 0 when the caller does not
    know it — then the one-word rule simply never speaks.
    """
    rows = [row for row in (found or []) if isinstance(row, dict)]
    if not rows:
        return 'none', None
    top = rows[0]
    try:
        weight = float(top.get('weight'))
    except (TypeError, ValueError):
        return 'weak', None        # a record the scorer never touched — no honest number about it
    floor_verdict = tool_find_score_floor_verdict(weight)
    if floor_verdict != 'confident':
        return floor_verdict, weight
    try:
        covered = float(top.get('coverage'))
    except (TypeError, ValueError):
        covered = 1.0        # a local record shaped for the printer, not scored against a corpus
    runner_up = None
    if len(rows) > 1:
        try:
            runner_up = float(rows[1].get('weight'))
        except (TypeError, ValueError):
            runner_up = None
    alone = runner_up is not None and runner_up > 0
    if covered >= TOOL_FIND_CONFIDENT_COVERAGE:
        if words == 1 and alone and weight < TOOL_FIND_CONFIDENT_SOLO_MARGIN * runner_up:
            return 'weak', weight  # the cover proves nothing for one word — only the lead decides
        return 'confident', weight
    if covered >= TOOL_FIND_CONFIDENT_MIN_COVERAGE and (not alone or weight >= TOOL_FIND_CONFIDENT_MARGIN * runner_up):
        return 'confident', weight
    return 'weak', weight


def tool_find_score_query_groups(query: str) -> list[tuple[str, ...]]:
    """Query words as match groups: a Cyrillic word groups with its English translations.

    Search: query words as match groups, cyrillic word grouped with translations, group query words for matching

    Each group is the original word plus the words its `tool_find_ru_en.txt` translation
    gives (just the word when there is no Cyrillic, no map, or no entry). A record covering
    any form of the group earns the best kinship of the group — coverage counts concepts,
    not word forms, so a translation does not dilute it: a Russian docstring and an English
    one each answer their own form of the same word.
    """
    pairs = _ru_en_map() if TOOL_FIND_CYRILLIC.search(query) else {}
    groups: list[tuple[str, ...]] = []
    for word in _tokens(query):
        hit = None
        if pairs:
            hit = pairs.get(word) or pairs.get(_stem(word))
            if hit is None:
                for length in range(len(word), 3, -1):      # longest prefix key, len >= 4
                    hit = pairs.get(word[:length])
                    if hit is not None:
                        break
        group = tuple(dict.fromkeys((word, *_tokens(hit)) if hit else (word,)))
        if group not in groups:
            groups.append(group)
    return groups


def tool_find_score_is_self(where: str) -> bool:
    """Is this the search itself? The path — the current one, from a project submodule or the old flat layout.

    Search: is this hit the search itself, exclude the find tool from its own results, self reference check of a hit
    """
    return str(where) == TOOL_FIND_SELF or str(where).endswith('/' + TOOL_FIND_SELF)


# --- the private helpers: the word kernel at work ---

def tool_find_score_translate_ru(query: str) -> str:
    """Translate a Cyrillic query to English words through `tool_find_ru_en.txt`.

    Search: translate a cyrillic query to english, russian query to english words, translate the search query

    The map applied to a whole query — it lives with the map itself (`_ru_en_map`, `_stem`,
    `TOOL_FIND_CYRILLIC` are all in this kernel), so a consumer that only needs the fold does not
    pull the search hub. Latin words pass through as they are; each Cyrillic word is looked up in
    the map in the order: the word as it is → its stem (`_stem`) → the longest prefix key of
    length ≥ 4 (so an inflected "снимком" is found by the "снимок" entry). Words without a map
    entry stay as they are — the search still runs on them. A query without Cyrillic or an empty
    one is returned unchanged.
    """
    if not TOOL_FIND_CYRILLIC.search(query):
        return query

    pairs = _ru_en_map()
    if not pairs:
        return query

    out: list[str] = []
    for raw in query.replace('.,;:!?()[]{}«»"\'…', ' ').split():
        word = raw.strip('-–—').lower().replace('ё', 'е')
        if not word:
            continue
        if not TOOL_FIND_CYRILLIC.search(word):
            out.append(word)                             # Latin passes through
            continue
        hit = pairs.get(word) or pairs.get(_stem(word))
        if hit is None:
            for length in range(len(word), 3, -1):       # longest prefix key, len ≥ 4
                hit = pairs.get(word[:length])
                if hit is not None:
                    break
        out.extend(hit.split() if hit else [word])

    return ' '.join(dict.fromkeys(out)) if out else query


def _tokens(text: str) -> list[str]:
    """Words of a string: lower case, `ё`→`е`, without short words and without filler words.

    The `ё` key is rare, half of the queries come with `е`; the corpus is the same:
    "отчёт" and "отчета" are one word, not two different stems.
    """
    return [word for word in TOOL_FIND_SPLIT.split(text.lower().replace('ё', 'е'))
            if len(word) >= 3 and word not in TOOL_FIND_STOP]


@lru_cache(maxsize=None)
def _stem(word: str) -> str:
    """The root of a word: the longest of the common endings is stripped.

    Russian: strips only the ending after which at least `TOOL_FIND_MIN_ROOT` remains:
    "вкладку" and "вкладки" reduce to "вкладк", and "год" stays "год" — nothing to strip.
    Latin: the endings of `TOOL_FIND_EN_ENDINGS` are stripped when at least
    `TOOL_FIND_EN_MIN_ROOT` letters remain, and a doubled final consonant folds to one
    (running → run, stopped → stop); a short word stays as it is — the synonym table is
    for those.
    """
    if not TOOL_FIND_CYRILLIC.search(word):
        for ending in TOOL_FIND_EN_ENDINGS:
            if word.endswith(ending) and len(word) - len(ending) >= TOOL_FIND_EN_MIN_ROOT:
                root = word[:-len(ending)]
                if len(root) >= 2 and root[-1] == root[-2] and root[-1] not in 'aeiou':
                    root = root[:-1]                    # running → run, stopped → stop
                return root
        return word

    for ending in TOOL_FIND_ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= TOOL_FIND_MIN_ROOT:
            return word[:-len(ending)]

    return word


@lru_cache(maxsize=None)
def _ru_en_map() -> dict[str, str]:
    """The Russian → English word map from `tool_find_ru_en.txt`; no file — an empty map.

    Each line is `russian -> english words` with `#` comments; the words are broken down by
    the same `_tokens`, so the `ё` key folds to `е` on both sides. Each entry is also stored
    under its stem (`_stem`), so an inflected query word is found without an exact match.
    Broken lines are silently skipped — the map is an aid, not a contract.
    """
    try:
        lines = TOOL_FIND_RU_EN_FILE.read_text(encoding='utf-8').splitlines()
    except OSError:
        return {}

    pairs: dict[str, str] = {}
    for line in lines:
        line = line.split('#', 1)[0].strip()
        if '->' not in line:
            continue
        left, right = line.split('->', 1)
        words = _tokens(right.strip())
        if not words:
            continue
        for key in {left.strip(), _stem(left.strip())}:
            key = key.replace('ё', 'е')                  # ё-folding on the store side too
            if key and key not in pairs:
                pairs[key] = ' '.join(words)

    return pairs


def _is_test(record: dict) -> bool:
    """Is this a test record: a `*_test.py` or `test_*.py` file, or a `test_*` name."""
    file = record['where'].rsplit('/', 1)[-1]
    return (file.endswith('_test.py') or (file.startswith('test_') and file.endswith('.py'))
            or (record['kind'] == 'func' and record['name'].startswith('test_')))