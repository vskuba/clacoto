"""
Growing the synonym table from weak queries: proposals by default, an accepted run writes the cache.

`tool_find` searches lexically and goes deaf to words that are not in the catalog: the
`tool_usage` journal accumulates such queries with a `weak` mark (coverage below the confidence
threshold). This module reads the journal, finds orphan words in the queries — the ones that do
not appear in tool names and summaries — asks the local model to pick synonyms for them
from the words of the catalog itself, and measures against the live output whether a table row
would shift the result. Good rows are printed for the human; the shipped `tool_find_synonyms.txt`
is never edited here — an installed layer is read-only anyway. `--apply` appends the lines to the
writable copy under `~/.cache/clacoto/`, and the search reads shipped + cache as one table.

    python3 -m tool_.tool_find_grow [--days N] [--limit N] [--query "..."] [--apply]

Search: synonym table growth; weak query mining; orphan word suggestions; search vocabulary expansion.
Documentation: tool_find_ranking
"""
import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# Run without a package (`python tool_/tool_find_grow.py`): remove own directory from the path,
# add the parent — otherwise `tool_` as a namespace package will not assemble.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

import clacoto.tool_.tool_find as tool_find_mod
from clacoto_tools.ai_.ai_local import ai_local_bin
from clacoto.tool_.tool_catalog import tool_catalog
from clacoto.tool_.tool_find_roots import _roots_scoped
from clacoto.tool_.tool_usage import tool_usage_load

TOOL_FIND_GROW_LLM = ai_local_bin()
TOOL_FIND_GROW_SYSTEM = ('You pick synonyms for a lexical search over a catalog of python tools; '
                         'you answer with a single JSON without explanations.')
TOOL_FIND_GROW_TOP = 15          # the top finds feed the model with a word list
TOOL_FIND_GROW_CAP = 300         # the ceiling of words in the model prompt
TOOL_FIND_GROW_WORDS = 4         # maximum synonyms per one orphan word
TOOL_FIND_GROW_GAIN = 0.1        # how much coverage must grow for a row to be good
TOOL_FIND_GROW_MIN_WORD = 4      # a word shorter — not an orphan, but a fragment or a particle
TOOL_FIND_GROW_LIMIT = 20        # weak queries per run
TOOL_FIND_GROW_TIMEOUT = 120     # seconds per one model question
TOOL_FIND_GROW_STOP = frozenset(tool_find_mod.TOOL_FIND_STOP) | {'чтобы', 'через', 'если', 'когда'}
TOOL_FIND_GROW_HINT = ('Accepted lines go into the writable copy of the table, '
                       '~/.cache/clacoto/tool_find_synonyms.txt, with --apply — '
                       'the shipped tool_/tool_find_synonyms.txt is not edited here.')


@_roots_scoped
def tool_find_grow(days: int = 0, limit: int = TOOL_FIND_GROW_LIMIT, call=None, root=None) -> list:
    """
    Synonym table row proposals from the journal's weak queries.

    Search: synonym row proposals from weak queries, grow the synonym table from misses, propose synonyms for weak searches

    Args:
        days: the journal window in days; 0 — the whole journal.
        limit: maximum weak queries per run.
        call: `call(system, prompt) -> str` instead of the local model — a test passes its own.
        root: the catalog root; empty — the usual `tool_find` roots.

    Returns:
        A list of `tool_find_grow_propose` proposals, empty when there are none.

    ⚠ The journal and the catalog are only read, `tool_find_synonyms.txt` is not touched. A model
    failure on one query does not drop the run — the query is skipped, the rest go on.
    """
    vocab = tool_find_grow_vocab(root)
    out = []
    for query in tool_find_grow_weak(days=days)[:limit]:
        try:
            proposal = tool_find_grow_propose(query, vocab=vocab, call=call, root=root)
        except Exception:  # the model or the catalog failed — skip the query, not the whole run
            continue
        if proposal:
            out.append(proposal)
    return out


def tool_find_grow_weak(days: int = 0, path: str = '') -> list:
    """
    Weak queries from the `tool_usage` journal: the newest in front, repeats removed ignoring case.

    Search: weak queries from the usage journal, newest weak searches deduplicated, which queries found nothing

    A query is weak when a `kind == 'find'` event is marked `weak` — the search answered with
    coverage below the confidence threshold.

    Args:
        days: the journal window in days; 0 — the whole journal.
        path: the journal file; empty — `TOOL_USAGE_FILE` from the environment or the default.

    Returns:
        The queries without repeats, the freshest first.

    ⚠ The journal is only read.
    """
    out, seen = [], set()
    events = sorted(tool_usage_load(path=path, days=days), key=lambda e: e.get('t', 0), reverse=True)
    for event in events:
        if event.get('kind') != 'find' or not event.get('weak'):
            continue
        query = str(event.get('query') or '').strip()
        if query and query.casefold() not in seen:
            seen.add(query.casefold())
            out.append(query)
    return out


def tool_find_grow_vocab(root=None) -> set:
    """
    The catalog vocabulary: words of names (splitting `_`), summaries and the "Search:" lines of functions.

    Search: catalog vocabulary of names summaries and search lines, words the catalog knows, the search vocabulary

    Topic summaries are deliberately left out of the vocabulary: they are pointer `docs` lines,
    they hold the words of any subjects — such a vocabulary would declare anything familiar, and
    no orphan words would remain in any query. Each word also gets its stem, so the form "tabku"
    counts as familiar via "tab" from the catalog.

    Args:
        root: the catalog root; empty — the usual `tool_find` roots.

    Returns:
        The words and their stems, length no less than 3, in lower case.

    ⚠ Writes nothing; the catalog is scanned the way the search itself scans it.
    """
    vocab = set()
    for record in tool_catalog(root):
        words = str(record.get('name') or '').replace('_', ' ')
        if record.get('kind') == 'func':
            words += ' ' + str(record.get('summary') or '') + ' ' + str(record.get('search') or '')
        for word in tool_find_mod._tokens(words):  # the private helpers of the neighbouring module
            vocab.add(word)                        # taken deliberately: the words must be folded
            vocab.add(tool_find_mod._stem(word))   # exactly as the search folds them, or we miss each other
    return vocab


def tool_find_grow_orphans(query: str, vocab) -> list:
    """
    The query's words that are not in the vocabulary: not shorter than 4 letters, not a filler, no familiar form.

    Search: query words not in the vocabulary, orphan words of a query, unknown words in the search

    A related form counts as familiar: "tabku" when the catalog has "tab" is not an orphan — the
    word is covered, just in another case.

    Args:
        query: the query from the journal.
        vocab: the vocabulary of `tool_find_grow_vocab`.

    Returns:
        The orphans in order of the query, without repeats.

    ⚠ Only line parsing: reads and writes nothing.
    """
    out = []
    for word in tool_find_mod._tokens(query):
        if len(word) < TOOL_FIND_GROW_MIN_WORD or word in TOOL_FIND_GROW_STOP:
            continue
        if word in vocab or tool_find_mod._stem(word) in vocab:
            continue
        if word not in out:
            out.append(word)
    return out


def tool_find_grow_propose(query: str, vocab=None, call=None, root=None):
    """
    One table row proposal for one query, or None.

    Search: one synonym row proposal for a query, propose a table row for a weak query, single synonym proposal

    The model turns the query's orphan words into catalog words; each line of the form
    "orphan; words" is measured on the live search output — it is good when the best coverage
    grew by at least `TOOL_FIND_GROW_GAIN` or another tool stood first. Lines that did not shift
    the output do not enter the proposal.

    Args:
        query: the weak query.
        vocab: the catalog vocabulary; empty — build it yourself.
        call: `call(system, prompt) -> str` instead of the local model.
        root: the catalog root; empty — the usual `tool_find` roots.

    Returns:
        {'query', 'before': {'coverage', 'top'}, 'after': {...}, 'lines': [str]} or None:
        no orphans, the word list is empty, or no line shifted the output.

    ⚠ The working `tool_find_synonyms.txt` is not written: the measurements go by a temporary
    copy of the file, the constant `TOOL_FIND_SYNONYMS_FILE` and the synonym groups cache are
    returned in `finally`.
    """
    if vocab is None:
        vocab = tool_find_grow_vocab(root)
    orphans = tool_find_grow_orphans(query, vocab)
    hits = tool_find_mod.tool_find(query, limit=TOOL_FIND_GROW_TOP, root=root)
    words = _candidates(hits, vocab)
    if not orphans or not words:
        return None

    answers = _ask(call or _local_ask, query, orphans, words)
    before = _rank(hits)
    lines = []
    for orphan in orphans:
        accepted = answers.get(orphan) or []
        if not accepted:
            continue
        line = '; '.join([orphan, *accepted])
        one = _measure(query, [line], root)
        if (one['coverage'] >= before['coverage'] + TOOL_FIND_GROW_GAIN
                or one['top'] != before['top']):
            lines.append(line)
    if not lines:
        return None
    return {'query': query, 'before': before, 'after': _measure(query, lines, root), 'lines': lines}


def tool_find_grow_text(proposals: list) -> str:
    """
    The proposal list for the human: the query, coverage before and after, the new first tool.

    Search: proposal list for the human, coverage before and after and new first tool, render synonym proposals

    Args:
        proposals: the proposals of `tool_find_grow` or `tool_find_grow_propose`.

    Returns:
        Print-ready text; at the end — a reminder where the lines are appended by hand.

    ⚠ Printing only: the human edits the synonym table, this module does not touch the file.
    """
    out = []
    for one in proposals:
        before, after = one['before'], one['after']
        line = (f"«{one['query']}»  coverage {before['coverage']:.0%} → {after['coverage']:.0%},"
                f" first: {after['top'] or '—'}")
        if before['top'] != after['top']:
            line += f" (was {before['top'] or '—'})"
        out.append(line)
        out += [f'  + {item}' for item in one['lines']]
    out.append('')
    out.append(TOOL_FIND_GROW_HINT)
    return '\n'.join(out)


def tool_find_grow_apply(lines, cache=None) -> Path:
    """
    Accept proposal lines into the writable copy of the table.

    Search: accept proposal lines into the writable table, apply synonym proposals, write the grown synonyms

    Args:
        lines: rows of the form `orphan; word; word` — what `tool_find_grow_propose` measured.
        cache: the file; empty — `TOOL_FIND_SYNONYMS_CACHE`.

    Returns:
        Path: where the run wrote; a line already present in the table is not repeated.

    ⚠ The shipped `tool_find_synonyms.txt` is not touched — an installed layer is read-only,
    the cache is the place for accepted rows; the read merges them (see `tool_find_synonym_lines`).
    """
    spot = Path(cache or tool_find_mod.TOOL_FIND_SYNONYMS_CACHE).expanduser()
    have = {one.strip().casefold() for one in tool_find_mod.tool_find_synonym_lines()}
    fresh = []
    for one in lines:
        line = str(one).strip()
        key = line.casefold()
        if not line or line.startswith('#') or key in have or key in {f.casefold() for f in fresh}:
            continue
        fresh.append(line)
    if fresh:
        spot.parent.mkdir(parents=True, exist_ok=True)
        with spot.open('a', encoding='utf-8') as fh:
            fh.write('\n'.join(fresh) + '\n')
    tool_find_mod._synonym_groups.cache_clear()

    return spot


def _candidates(hits: list, vocab) -> list:
    """The words of the model hint: catalog words from the names and summaries of the top finds, no more than 300."""
    out = []
    for record in hits:
        words = str(record.get('name') or '').replace('_', ' ') + ' ' + str(record.get('summary') or '')
        for word in tool_find_mod._tokens(words):
            if word in vocab and word not in out:
                out.append(word)
            if len(out) >= TOOL_FIND_GROW_CAP:
                return out
    return out


def _ask(call, query: str, orphans: list, words: list) -> dict:
    """The model poll: {orphan: [words]} — the accepted words only from the supplied list."""
    prompt = (f'Query: {query}\n'
              f'Query words that are not in the tool catalog: {", ".join(orphans)}\n'
              f'Words from the catalog: {", ".join(words)}\n'
              'For each word of the first list pick up to four words of the second — the ones '
              'that mean the same thing in the context of the query. You may only take words from '
              'the second list; none fits — an empty list. Answer with a single JSON like '
              '{"word": ["synonym", "..."]} without explanations.')
    answer = _json_object(call(TOOL_FIND_GROW_SYSTEM, prompt))
    pool = set(words)
    out = {}
    for orphan in orphans:
        values = answer.get(orphan) or answer.get(orphan.title()) or []
        if isinstance(values, str):
            values = [values]
        picked = []
        for item in values if isinstance(values, list) else []:
            for word in tool_find_mod._tokens(str(item)):
                if word != orphan and word in pool and word not in picked:
                    picked.append(word)
        out[orphan] = picked[:TOOL_FIND_GROW_WORDS]
    return out


def _measure(query: str, lines: list, root) -> dict:
    """The search output with the appended synonym table lines."""
    with _synonym_plus(lines):
        return _rank(tool_find_mod.tool_find(query, limit=TOOL_FIND_GROW_TOP, root=root))


def _rank(hits: list) -> dict:
    """The measure of the output: the best coverage of the query's words and the first tool."""
    return {'coverage': max((hit.get('coverage', 0.0) for hit in hits), default=0.0),
            'top': _top_name(hits[0]) if hits else ''}


def _top_name(record: dict) -> str:
    """How to show a find: a function by name, a topic by the file path."""
    if record.get('kind') == 'func':
        return str(record.get('name') or '')
    return str(record.get('where') or record.get('name') or '')


def _json_object(text) -> dict:
    """The first {...} from the model's answer, whatever the wrapper is — no JSON, no answer."""
    text = str(text)
    left, right = text.find('{'), text.rfind('}')
    if left < 0 or right <= left:
        return {}
    try:
        parsed = json.loads(text[left:right + 1])
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


@contextlib.contextmanager
def _synonym_plus(lines: list):
    """
    A temporary refinement of the synonym table: the working files are untouched, the groups cache stays.

    A copy of the merged table (`tool_find_synonym_lines()`: shipped + cache) with the appended
    lines is laid into a temporary directory; for the time of the measurement the module
    constant points at the copy, the cache is pointed at nothing, and the `_synonym_groups`
    cache — it reads the files once — is reset. The way back in `finally`: the constants in
    place, the cache reset, so nobody sniffs a group from an already deleted file.
    """
    original = tool_find_mod.TOOL_FIND_SYNONYMS_FILE
    original_cache = tool_find_mod.TOOL_FIND_SYNONYMS_CACHE
    with tempfile.TemporaryDirectory(prefix='tool_find_grow_') as folder:
        patched = Path(folder) / 'tool_find_synonyms.txt'
        patched.write_text('\n'.join([*tool_find_mod.tool_find_synonym_lines(), *lines, '']),
                           encoding='utf-8')
        tool_find_mod.TOOL_FIND_SYNONYMS_FILE = patched
        tool_find_mod.TOOL_FIND_SYNONYMS_CACHE = patched.parent / 'no-cache-here.txt'
        tool_find_mod._synonym_groups.cache_clear()
        try:
            yield patched
        finally:
            tool_find_mod.TOOL_FIND_SYNONYMS_FILE = original
            tool_find_mod.TOOL_FIND_SYNONYMS_CACHE = original_cache
            tool_find_mod._synonym_groups.cache_clear()


def _local_ask(system: str, prompt: str) -> str:
    """One question to the local model; the same command a human types in the terminal."""
    done = subprocess.run(
        [TOOL_FIND_GROW_LLM, '-s', system, '-t', '800', '--temp', '0.2', prompt],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TOOL_FIND_GROW_TIMEOUT)
    if done.returncode != 0:
        raise RuntimeError(f'{TOOL_FIND_GROW_LLM} ({done.returncode}): {done.stderr.strip()[:200]}')
    return done.stdout


def _main(argv=None) -> int:
    """CLI: `python3 -m tool_.tool_find_grow [--days N] [--limit N] [--query "..."] [--apply]`."""
    ap = argparse.ArgumentParser(
        prog='python3 -m tool_.tool_find_grow',
        description='Synonym table row proposals from the weak queries of the journal; '
                    'the shipped table file is not edited, with --apply the accepted lines go '
                    'to the writable copy under ~/.cache/clacoto/.')
    ap.add_argument('--days', type=int, default=0, help='journal window in days; 0 — the whole journal')
    ap.add_argument('--limit', type=int, default=TOOL_FIND_GROW_LIMIT,
                    help=f'maximum weak queries per run (default {TOOL_FIND_GROW_LIMIT})')
    ap.add_argument('--query', default='', help='consider a single query without looking into the journal')
    ap.add_argument('--apply', action='store_true',
                    help='instead of printing, append the proposal lines to the writable copy of the table')
    args = ap.parse_args(argv)

    if args.query:
        proposals = [one for one in [tool_find_grow_propose(args.query)] if one]
    else:
        proposals = tool_find_grow(days=args.days, limit=args.limit)
    if not proposals:
        print('No proposals: either there are no weak queries, or the rows do not move the output.')
        return 0
    if not args.apply:
        print(tool_find_grow_text(proposals))
        return 0
    lines = [line for one in proposals for line in one['lines']]
    spot = tool_find_grow_apply(lines)
    print(f'{len(lines)} proposed line(s) went through {spot}; the search now reads them.')
    return 0


if __name__ == '__main__':
    sys.exit(_main())
