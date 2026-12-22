"""
Recipe search: lexical and semantic candidates, ordered by RRF.

Candidates are the union of two lists (duplicates by `id` removed) from the personal
`.recipe/` folder of the current project:

* **lexical** — the coverage of the query words in the task, the phrases and the step
  texts with the same tokenizer, kinship and synonyms as `tool_find` (`_tokens`,
  `_kinship`, `_expand`): a recipe is searched by words, not by embeddings;
* **semantic** — the cosine closeness of the query to the recipe task+phrases through
  the same `bge-m3` encoder and npz vector cache as `tool_find_semantic`; the encoder
  is injected as an argument — the tests do not pull in ONNX.

Ordering of the two branches: the RRF merge of the two lists (`1/(60+rank)`), the output
takes the recipes that made at least the top-5 of one of the lists. No external reranker is
called — the Claude Code agent chooses among the search's numbered candidates.

A failure of any branch does not sink the search: the lexical branch works without
numpy, the semantic one without an encoder; the recipe block prints empty when everything
is silent.

    hits = tool_recipe_search_hits('take a screenshot of a page and send it to telegram')

Search: recipe search; find a tool chain; recipe ranking; lexical and semantic recipes.
Documentation: tool_recipe
"""
import hashlib
import os
import sys
from pathlib import Path

# The file is also launched by path (`python3 clacoto/tool_/recipe/tool_recipe_search.py`):
# then the file's own folder is first on the path, and `import tool_` finds the sibling
# module instead of the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[4])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto.tool_.tool_find import _expand, _kinship, _roots, _tokens
from clacoto.tool_.recipe.tool_recipe_live import tool_recipe_live
from clacoto.tool_.recipe.tool_recipe_store import (
    TOOL_RECIPE_FILE_EXT,
    tool_recipe_store_dir,
    tool_recipe_store_load,
)

TOOL_RECIPE_ENV = 'TOOL_RECIPE'              # recipe block switch: `TOOL_RECIPE=0` — silence
TOOL_RECIPE_MAX = 2                          # recipes in the block at most: the two most fitting
TOOL_RECIPE_TOP = TOOL_RECIPE_MAX            # compatibility name for the block's default
TOOL_RECIPE_LIST_TOP = 5                     # RRF pass: a recipe must be in the top-5 of its list
TOOL_RECIPE_RRF_K = 60                       # classic RRF constant: smooths the ranks
TOOL_RECIPE_SEMANTIC_MIN = 0.20              # cosine threshold of the semantic list (like "by meaning")
TOOL_RECIPE_SEMANTIC_BATCH = 32              # texts per one encoder call
TOOL_RECIPE_SEMANTIC_CACHE = Path.home() / '.cache' / 'tool_recipe' / 'recipes.npz'


def tool_recipe_enabled() -> bool:
    """Whether to show the recipe block: `TOOL_RECIPE=0` turns it off, everything else turns it on.

    Search: is the recipe block shown, recipe display switch, turn the recipe banner on or off

    The switch stays silent in stderr and in the output: a recipe is an addition over
    `tool_find`, and a person who asks without it must leave no traces in the output.
    """
    return os.environ.get(TOOL_RECIPE_ENV, '1').strip() != '0'


def tool_recipe_search_hits(query: str, roots=None, limit: int = TOOL_RECIPE_TOP,
                            encoder=None) -> list[dict]:
    """Recipes for a query: a list of `{…recipe, score, via, lists, confidence}`, the best first.

    Search: recipes matching a query ranked best first, find recipes for a task, recipe search hits with score

    Args:
        query: the task in human words.
        roots: the search roots like `tool_find` — needed only for the step liveness;
            where the recipes live they do not decide: the `.recipe/` folder of the
            current project is read.
        limit: how many recipes to return.
        encoder: the `(texts) -> vectors` encoder for the semantic list; empty — the
            shared `bge-m3`.

    Returns:
        list[dict]: recipes with `_root`/`_area` filled in (from the liveness — with
        `dead` on the steps), `score` (the RRF points), `via` (`'rrf'`), `lists` — in
        which lists the candidate was — and `confidence`, its lexical coverage as a
        percent (the same 0–100 scale as a tool finding). An empty
        list — there are no recipes for the query, the block is off (`TOOL_RECIPE=0`) or
        the project `.recipe/` folder has no files at all: then we exit right away,
        reading and loading nothing — the empty case costs not a second.
    """
    if not tool_recipe_enabled():  # the switch silences the search too, not just the printing
        return []
    if not _tool_recipe_has_data():
        return []  # the project has no recipes — exit right away: nothing read, no model loaded
    bases, _ = _roots(roots)
    recipes = [tool_recipe_live(recipe, roots=[base['base'] for base in bases])
               for recipe in tool_recipe_store_load()]
    if not recipes:
        return []

    lexical = _lexical_rank(query, recipes)
    semantic = _semantic_rank(query, recipes, encoder)

    return _tool_recipe_rrf_rank(recipes, lexical, semantic, limit)


# ── implementation details ──

def _tool_recipe_has_data() -> bool:
    """Whether the current project has at least one saved recipe — a trusted outcome record in
    `.clacoto/memory/` or a legacy `*.jsonl` in `.recipe/` (migrate-read).

    The check is cheap (listing the folders), and the empty-case exit comes before any
    reading and before the encoder: the block pays not a second where there is nothing
    to show.
    """
    from clacoto.tool_.outcome.outcome_store import outcome_store_dirs  # noqa: PLC0415
    folder = tool_recipe_store_dir()
    if folder.is_dir() and any(folder.glob('*' + TOOL_RECIPE_FILE_EXT)):
        return True
    dirs = outcome_store_dirs()
    return dirs is not None and dirs[1].is_dir() and any(dirs[1].glob('*.json'))


def _lexical_rank(query: str, recipes: list[dict]) -> list[tuple[dict, float]]:
    """The lexical list: recipes covered by the query words, by descending coverage.

    Coverage is the mean best kinship of each query word with the recipe words (the
    same `_tokens`/`_kinship`/`_expand` as `tool_find`): a word without a single match
    costs zero, a recipe at zero does not make the list.
    """
    wanted = _tokens(query)
    if not wanted:
        return []

    ranked = []
    for recipe in recipes:
        tokens = _tokens(_lexical_text(recipe))
        if not tokens:
            continue
        total = 0.0
        for want in wanted:
            best = max(_kinship(want, token) for token in tokens)
            if best <= 0.0:  # a query synonym can cover a word better than the word itself
                best = max((_kinship(extra, token)
                            for extra in _expand(want) for token in tokens), default=0.0)
            total += best
        if total > 0.0:
            ranked.append((recipe, total / len(wanted)))
    return sorted(ranked, key=lambda pair: -pair[1])


def _semantic_rank(query: str, recipes: list[dict], encoder=None) -> list[tuple[dict, float]]:
    """The semantic list: closeness of the query to the recipe task+phrases, descending.

    Recipe vectors come from the npz cache (the encoder is expensive — the cache pays
    off from the second run), the query vector is computed fresh: the query is unique,
    nothing to cache. Any failure (no numpy, no encoder, the cache unreadable) — an
    empty list: RRF lives on the lexical branch alone, and the recipe block does not
    have to carry embeddings at the price of a stall.
    """
    try:
        import numpy as np

        encode = encoder or _semantic_encoder()
        if encode is None:
            return []

        texts = [_semantic_text(recipe) for recipe in recipes]
        vectors = _semantic_vectors(np, texts, encode)
        if vectors is None:
            return []

        query_vector = np.asarray(encode([query])[0], dtype=float)
        norms = np.linalg.norm(vectors, axis=1) * np.linalg.norm(query_vector)
        norms = np.where(norms == 0, 1.0, norms)  # an empty recipe is a zero vector, not a crash
        sims = (vectors @ query_vector) / norms
        ranked = [(recipe, float(sim)) for recipe, sim in zip(recipes, sims)
                  if sim >= TOOL_RECIPE_SEMANTIC_MIN]
        return sorted(ranked, key=lambda pair: -pair[1])
    except Exception:
        return []


def _tool_recipe_rrf_rank(recipes, lexical, semantic, limit):
    """RRF list merge: points `1/(60+rank)` from each list, the pass bar is the top-5 of any.

    RRF picks a recipe by the consensus of two measures, not by one: words and meaning
    can diverge, and a recipe right in both lists must beat a recipe right in only one.
    The output takes the recipes that made at least the top-`LIST_TOP` of their list:
    the lists tail is noise that must not take space in the block.
    """
    coverage = {recipe['id']: float(score) for recipe, score in lexical}
    fused: dict[str, dict] = {}
    for name, ranked in (('lexical', lexical), ('semantic', semantic)):
        for rank, (recipe, _score) in enumerate(ranked, 1):
            row = fused.setdefault(recipe['id'], {'recipe': recipe, 'score': 0.0,
                                                  'best': {}, 'lists': []})
            row['score'] += 1.0 / (TOOL_RECIPE_RRF_K + rank)
            row['best'][name] = rank
            row['lists'].append(name)

    picked = [row for row in fused.values()
              if any(rank <= TOOL_RECIPE_LIST_TOP for rank in row['best'].values())]
    picked.sort(key=lambda row: -row['score'])

    hits = []
    for row in picked[:limit]:
        recipe = row['recipe']
        hits.append({**recipe, 'score': row['score'], 'via': 'rrf',
                     'lists': list(dict.fromkeys(row['lists'])),
                     'confidence': round(coverage.get(recipe['id'], 0.0) * 100.0, 2)})
    return hits


def _semantic_vectors(np, texts: list[str], encode) -> 'np.ndarray | None':
    """The recipe vector matrix: an npz cache by text hash, the missing ones by the encoder.

    The cache is written only when there were new texts: a recipe changed — it was
    appended, unchanged — the file is untouched. Cache reading and writing need not
    succeed: a failed write must not cost the hits, the next run appends.
    """
    path = TOOL_RECIPE_SEMANTIC_CACHE
    cache: dict[str, 'object'] = {}
    try:
        if path.is_file():
            with np.load(path, allow_pickle=False) as stored:
                cache = {key: np.asarray(stored[key], dtype=float) for key in stored.files}
    except Exception:
        cache = {}

    missing = [text for text in texts
               if _vector_key(text) not in cache]
    if missing:
        try:
            for start in range(0, len(missing), TOOL_RECIPE_SEMANTIC_BATCH):
                batch = missing[start:start + TOOL_RECIPE_SEMANTIC_BATCH]
                for text, vector in zip(batch, encode(batch)):
                    cache[_vector_key(text)] = np.asarray(vector, dtype=float)
        except Exception:
            pass  # the encoder fell over on part — what made it in time counts; the rest is empty

    try:
        rows = [cache[_vector_key(text)] for text in texts]
        if not rows:
            return None
        matrix = np.vstack(rows)
        if missing:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.savez(path, **{key: vector for key, vector in cache.items()})
        return matrix
    except Exception:
        return None


def _semantic_encoder():
    """The shared encoder (the service client, the in-process model as the fallback) or `None`.

    The import is deferred and gentle: a recipe need not have embeddings — the lexical branch and
    RRF need nothing beyond the stdlib. The shared default (`_semantic_default_encoder`) prefers
    the machine-wide encoder service, so a recipe project without onnxruntime/tokenizers still
    gets semantic ranking through the base plugin's service; `None` only when no encoder is
    reachable at all.
    """
    try:
        from clacoto.tool_.tool_find_semantic import _semantic_default_encoder as shared
        return shared()
    except Exception:
        return None


def _lexical_text(recipe: dict) -> str:
    """The recipe text for the lexical branch: task, phrases, step texts and their functions."""
    parts = [recipe.get('task', ''), *recipe.get('phrases', [])]
    parts += [f"{step.get('text', '')} {step.get('fn', '')}"
              for step in recipe.get('steps', [])]
    return ' '.join(part for part in parts if part)


def _semantic_text(recipe: dict) -> str:
    """The recipe text for the semantic branch: the task and the phrases — what `bge-m3` encodes."""
    return ' '.join([recipe.get('task', ''), *recipe.get('phrases', [])])


def _vector_key(text: str) -> str:
    """The vector cache key: sha1 of the text — a text change moves the key, the cache stays fresh by itself."""
    return hashlib.sha1(text.encode('utf-8')).hexdigest()