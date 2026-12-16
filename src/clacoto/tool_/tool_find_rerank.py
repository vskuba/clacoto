"""The reranker line for `tool_find`: "best (reranker): …" under a step or a flat answer.

The lexical order of `tool_find` is not re-ranked — that is the output contract (section 6.3
of `docs/tool_find.md`). The reranker is an **add-on**: a step (or a flat query) already has
candidates — the lexical output and the semantic block; they merge into one list (lexical —
the top `TOOL_FIND_RERANK_LEX_TOP`, name duplicates thrown away), are handed to the reranker
(`ai_llm_rerank`, the query — the text of the step, not the whole task), and one line is
printed under the answer:

    best (reranker): tool_/tool_find_x.py:foo  (score 0.93)

If the best matched the first line of the lexical output, the line is marked
`= matches the first line` — the reranker confirms the choice, it does not replace it.

Chain benchmark measurement (32 DEV rows): chain accuracy 72% → 88% with per-step reranking
(S1: query = step text, candidates = lexical ∪ semantic). Chain rerank by one line (28%) and
whole-task context (78%) lost — not used. Rerank call median ~270 ms; the chain steps are
reranked in parallel (thread pool), so the latency add-on of a chain is about one call, not
the sum over the steps.

Soft: no `LLM_RERANK_API_URL` or the service is down — `ai_llm_rerank` answers `None`, the
line is not printed; a score below `TOOL_FIND_RERANK_MIN_SCORE` is noise, the line is not
printed; any failure — the line is silently skipped (no more than one debug line in stderr).
Switched off by `TOOL_FIND_RERANK=0`.

The decision and its printing are separated: `tool_find_rerank_choice` returns the **data** of
the choice (`head`, `score`, `none`, `same`), `tool_find_rerank_text` — its **line**. The
printing and the search journal (`tool_/tool_find_journal.py`) take the same choice: the
reranker service is called once per query, a second call is another trip over the network
(~270 ms).

Search: reranker line; best tool suggestion; per-step reranking; search output add-on.
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor

# The reranker client pulls httpx (also through logging_), while the Claude Code hooks import
# `tool_find` with the system python3, where httpx is missing: the layout checkpoint
# (`tool_instead` → `tool_find`) fell with ModuleNotFoundError on every Bash (2026-12-07).
# No client — the reranker is off, like with an empty `LLM_RERANK_API_URL`; the search works
# without the reranker line.
try:
    from clacoto.ai_.ai_llm_rerank import ai_llm_rerank, ai_llm_rerank_enabled
except ImportError:                                     # interpreter without httpx
    def ai_llm_rerank(query, texts, top_n=None):        # noqa: ARG001 — the client signature
        return None

    def ai_llm_rerank_enabled() -> bool:
        return False

# The reranker line switch: '0' — the line is not printed and the reranker is not called.
TOOL_FIND_RERANK_ENV = 'TOOL_FIND_RERANK'

# How many top lexical finds go into the candidates (bench S1: the lexical top 10).
TOOL_FIND_RERANK_LEX_TOP = 10

# A score below is noise: the line is not printed, so the reranker does not suggest a random one.
TOOL_FIND_RERANK_MIN_SCORE = 0.2

# The reranker line text when the best score is below the threshold: no candidate picked.
TOOL_FIND_RERANK_NONE = 'no suitable tool'

# How many chain steps are reranked at once: the latency add-on is one call.
TOOL_FIND_RERANK_WORKERS = 8


def tool_find_rerank_enabled() -> bool:
    """The reranker line is allowed: the switch is not set and the reranker service is reachable.

    Search: is the reranker allowed, switch not set and service reachable, can the reranker run

    The switch `TOOL_FIND_RERANK=0` turns the line off completely — no call, no printing;
    without `LLM_RERANK_API_URL` (or with the service down) the reranker is silently off by itself.
    """
    if str(os.environ.get(TOOL_FIND_RERANK_ENV, '1')).strip() == '0':
        return False
    return ai_llm_rerank_enabled()


def tool_find_rerank_candidates(lexical_hits, semantic_hits=()) -> list[dict]:
    """The reranker candidates: the top `TOOL_FIND_RERANK_LEX_TOP` lexical ∪ the semantic finds.

    Search: reranker candidates lexical union semantic, top candidates for reranking, which finds go to the reranker

    Name duplicates are thrown away (the semantic block often shows what is already in the
    lexical output); the order is kept — lexical first, the semantic ones appended.
    """
    out, seen = [], set()
    for record in list(lexical_hits)[:TOOL_FIND_RERANK_LEX_TOP] + list(semantic_hits):
        key = record.get('name') or record.get('where') or ''
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(record)
    return out


def tool_find_rerank_doc(record: dict) -> str:
    """The candidate document for the reranker — the same format as in the chain benchmark.

    Search: candidate document for the reranker, format a find for reranking, the reranker input document

    "Qualified name + the first docstring line + the \"Search:\" phrases" — so the reranker
    sees the address, the meaning and the words the tool is searched by, all at once.
    """
    name = record.get('name') or ''
    where = record.get('where') or ''
    parts = [f'{where}:{name}' if where else name]
    summary = (record.get('summary') or '').strip()
    if summary:
        parts.append(summary)
    search = (record.get('search') or '').strip()
    if search:
        parts.append('Search: ' + search)
    return '. '.join(parts)


def tool_find_rerank_best(query: str, lexical_hits, semantic_hits=(),
                          limit: int = 1) -> list[tuple[dict, float]]:
    """The best candidates under the step text: `(record, score)`, the best first.

    Search: best candidates under the step text, reranked finds best first, top reranker results

    Args:
        query: the step text (not the whole task) — the reranker scores the candidates against it.
        lexical_hits: the lexical output of the step — the top `TOOL_FIND_RERANK_LEX_TOP` go
            into the candidates first.
        semantic_hits: the semantic finds of the "by meaning:" block — appended to the lexical ones.
        limit: how many of the best to return.

    Returns:
        list[tuple[dict, float]]: (record, score) pairs by descending score; an empty
        list when the line is off, there are no candidates, the reranker answered `None` or
        empty — the printing is decided by the caller.
    """
    if not tool_find_rerank_enabled():
        return []
    candidates = tool_find_rerank_candidates(lexical_hits, semantic_hits)
    if not candidates:
        return []
    scored = ai_llm_rerank(query, [tool_find_rerank_doc(record) for record in candidates],
                           top_n=limit)
    if not scored:  # None — the service is unreachable; [] — the reranker believed none
        return []
    return [(candidates[index], score) for index, score in scored[:limit]]


def tool_find_rerank_choice(query: str, lexical_hits, semantic_hits=()) -> dict:
    """The reranker choice for one query — the data: the printing and the journal take the same decision.

    Search: reranker choice for one query, the decision printing and journal share, which find the reranker picked

    Args:
        query: the text the tool is picked for (a chain step — the text of the step).
        lexical_hits: the lexical output; the first — the current choice, against it the best is compared.
        semantic_hits: the semantic finds of the "by meaning:" block — candidates too.

    Returns:
        dict: `{'head', 'score', 'none', 'same'}` — `head` is the address of the best `path:name`
        (a record without a path — the bare name), `score` its score, `none` — the reranker believed
        no candidate (the score is below `TOOL_FIND_RERANK_MIN_SCORE`), `same` — the best matched
        the first lexical find; None — the reranker is off, there are no candidates or the service
        is down: then the choice stays with the lexical order and there is nothing to print.

    ⚠ The reranker service is called once per query: the print line and the journal entry must take
    the same choice, a repeated call is another trip over the network (~270 ms).
    """
    try:
        best = tool_find_rerank_best(query, lexical_hits, semantic_hits, limit=1)
    except Exception as exc:    # the line is an add-on; a reranker failure does not touch the output
        print(f'tool_find: reranker choice skipped: {exc}', file=sys.stderr)
        return None
    if not best:
        return None
    record, score = best[0]
    first = next((hit for hit in lexical_hits or []), None)
    return {'head': _head_of(record), 'score': float(score),
            'none': score < TOOL_FIND_RERANK_MIN_SCORE,
            'same': first is not None and first.get('name') == record.get('name')}


def tool_find_rerank_text(choice: dict) -> str:
    """The printed line of the reranker choice "best (reranker): …"; empty — nothing to print.

    Search: printed line of the reranker choice, best reranker line for printing, render the reranker pick

    A score below `TOOL_FIND_RERANK_MIN_SCORE` — the "no suitable tool" line with the best score
    (the reranker believes no candidate); if the best matched the first line of the lexical output,
    the line is marked `= matches the first line`: the reranker confirms the choice, it does not
    replace it.
    """
    if not choice:
        return ''
    if choice.get('none'):
        # The reranker did its work but believed no candidate: that is an answer too — the needed
        # tool is most likely not among the candidates (2026-12-07, at the Owner's request).
        return f'  best (reranker): {TOOL_FIND_RERANK_NONE}  (best score {choice["score"]:.2f})'
    line = f'  best (reranker): {choice["head"]}  (score {choice["score"]:.2f})'
    return line + '  = matches the first line' if choice.get('same') else line


def tool_find_rerank_line(query: str, lexical_hits, semantic_hits=()) -> str:
    """The printed "best (reranker): …" line under the step output; empty — do not print.

    Search: printed best reranker line under step output, the reranker banner line, reranker line for a step

    The choice is `tool_find_rerank_choice`, its printing is `tool_find_rerank_text`; the line is
    needed where the output is printed, and not needed where only the choice is wanted (the search journal).
    """
    return tool_find_rerank_text(tool_find_rerank_choice(query, lexical_hits, semantic_hits))


def tool_find_rerank_choices(items) -> list:
    """The reranker choices for the items `(query, lexical finds, semantic finds)`.

    Search: reranker choices for many items, batch reranker decisions, rerank a list of queries

    The chain steps are reranked in parallel (thread pool): the latency add-on of a chain is about
    one reranker call, not the sum over the steps. The answer length equals the input length;
    None — this step has no choice (the reranker is off, there are no candidates, or a failure).
    """
    items = list(items)
    if not items or not tool_find_rerank_enabled():
        return [None] * len(items)

    def choice_for(item):
        query, lexical, semantic = item
        return tool_find_rerank_choice(query, lexical, semantic)

    if len(items) == 1:
        return [choice_for(items[0])]
    with ThreadPoolExecutor(max_workers=min(TOOL_FIND_RERANK_WORKERS, len(items))) as pool:
        return list(pool.map(choice_for, items))


def tool_find_rerank_lines(items) -> list[str]:
    """The reranker lines for the items `(query, lexical finds, semantic finds)`.

    Search: reranker lines for many items, batch reranker banner lines, render reranker lines for items

    The printing of the choice (`tool_find_rerank_choices`) under each item; the answer length equals
    the input length, an empty line — under this step nothing is printed.
    """
    return [tool_find_rerank_text(choice) for choice in tool_find_rerank_choices(items)]


# ── implementation details ──

def _head_of(record: dict) -> str:
    """The candidate address for the printing and the journal: `path:name`; a record without a path — the bare name."""
    where = record.get('where') or ''
    return f'{where}:{record.get("name", "")}' if where else record.get('name', '')