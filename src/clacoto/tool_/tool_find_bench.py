"""`tool_find` regression bench: docs/tool/tool_find_chain.md §4, second measurement (06.12.2026).

Search: tool find regression bench, measure search quality against expected, the find benchmark tables
Documentation: tool_find_chain

Two sets run side by side. The English set is the target language of the search:
18 single queries with the expected #1 and 3 chains with the expected pick per step
(7 steps). The Russian set is the fallback bench — the same queries the search served
before the English-only move (18 singles + 3 chains, 25 checks); it must stay green
while the corpus is still half Russian, and the Cyrillic fallback keeps serving it.

The expected answers are real tools, so the bench runs against the live repository,
like the live measurements at the end of `tool_find_test.py`. A new docstring or a
synonym line must keep the lines green; a line changes only when the expected tool
itself changes — never to make a wrong answer right.

With the lazy semantic supplement each line also carries the threshold decision
(`tool_find_semantic_needed`, the `weak_path` field): where the CLI would call the
supplement, and where it saves the encoder. Both thresholds — the weak branch on the
`weak` reference and the strong one on names — are trained by `tool_find_bench_test`.

The bench is not tied to `clacoto`: a project only needs to name its lines and its
search (`ToolFindProject`, §6) — `tool_find_bench(flat=..., chains=..., find=FIND.search,
find_steps=FIND.chain)`, and the same rules hold its output already. With the project's own
`chain` the bench measures the CLI's exact chain, wrapper swap included. A step expectation
is what a finding carries in `name`: a shared-layer function is named by its own name, a
local-index finding — by the module file name without `.py`.
"""
import argparse
import sys

from clacoto.tool_.tool_find import (TOOL_FIND_WEAK, tool_find, tool_find_semantic_needed)
from clacoto.tool_.tool_find_roots import _roots_scoped
from clacoto.tool_.tool_find_steps import TOOL_FIND_STEPS_PER_STEP, tool_find_steps

# The English set — the target language of the search. Singles: query and expected #1 —
# an instrument name or a tuple of allowed names (for an intention without a single
# instrument any of the set is a right #1). `weak` — the answer is allowed to be weak:
# the first finding is below the `TOOL_FIND_WEAK` confidence threshold, no specific
# instrument. The queries phrase the Russian ones in English the way a user would ask.
BENCH_FLAT = (
    ('take a phone screenshot', 'adb_capture'),
    # «log in» suits both the login check and the tab read — either is a right #1
    ('log in to a site', ('browser_login_check', 'browser_tab_read')),
    ('compare two images', 'image_diff_zones'),
    ('phone screenshot', 'adb_capture'),
    ('difference between screenshots', 'image_diff_zones'),
    # a one-off database query has no single instrument — any of the db query tools is a right #1
    ('one-off database query', ('mysql_remote', 'mysql_remote_sql', 'mysql_query_run', 'project_db_query')),
    ('update the Clacoto submodule', 'project_submodule_bump'),
    ('close a stuck browser tab', 'browser_cdp_unstick'),
    ('mysql database query', 'mysql_remote_sql'),
    ('snapshot of a page', 'browser_capture_shot'),
    ('ssh to production', 'ssh_fleet_run'),
    ('wake the device screen', 'adb_input_wake'),
    ('how much memory is left', 'proc_mem_stat'),
    ('how many errors overnight', 'opensearch_logwatch'),
    ('which repository', 'circleci_api_slug'),
    ('check a report before publishing', ('deploy_precheck', 'project_report_check', 'pdf_report_check')),
    ('view deployment history', 'circleci_release_deploy_times'),
    ('download a page with http get', 'web_peek'),
)

# Chains: query and the expected visible pick per step; the step order matters. A step
# is right when the expected instrument is the step pick OR stands in its «more»: what
# the agent sees (the first plus `TOOL_FIND_STEPS_PER_STEP` more) is what counts; the
# order inside a step does not add precision — a costly miss is not «second place» but
# «not seen at all». English chains mirror the Russian ones: `then` and `and` split them.
BENCH_CHAINS = (
    ('report in plain words, then a PDF, then send to WhatsApp',
     ('text_humanize', 'pdf_report_build', 'whatsapp_send')),
    ('wake the phone screen | turn on the device screen; take a screenshot | device screen shot',
     ('adb_input_wake', 'adb_capture')),
    ('connect to Chrome over CDP and read the page',
     ('browser_cdp_unstick', 'browser_read_page')),
)

# The Russian fallback set — the bench before the English move, kept as it was: the
# corpus is still half Russian, the Cyrillic fallback still serves these queries, and
# the numbers must not regress while the docstrings are being translated.
BENCH_RU_FLAT = (
    ('снять экран телефона', 'adb_capture'),
    ('хочу залогиниться', ('browser_login_check', 'browser_tab_read')),
    ('сравнить два кадра', 'image_diff_zones'),
    ('снять скриншот телефона', 'adb_capture'),
    ('разницу между скриншотами', 'image_diff_zones'),
    # the same intention in Russian: any of the db query tools is a right #1
    ('разовый запрос к базе данных', ('mysql_remote', 'mysql_remote_sql', 'mysql_query_run', 'project_db_query')),
    ('обновить подмодуль Clacoto', 'project_submodule_bump'),
    ('закрыть зависшую вкладку браузера', 'browser_cdp_unstick'),
    ('запрос к базе mysql', 'mysql_remote_sql'),
    ('снимок страницы', 'browser_capture_shot'),
    ('ssh на прод', 'ssh_fleet_run'),
    ('включить экран устройства', 'adb_input_wake'),
    ('сколько оперативки осталось', 'proc_mem_stat'),
    ('сколько ошибок за ночь', 'opensearch_logwatch'),
    ('какой репозиторий', 'circleci_api_slug'),
    ('проверить отчёт перед публикацией', ('deploy_precheck', 'project_report_check', 'pdf_report_check')),
    ('посмотреть выкладки', 'circleci_release_deploy_times'),
    # the web_ inventory is English now — the query walks in English too
    ('get page raw answer', 'web_peek'),
)

BENCH_RU_CHAINS = (
    ('отчёт простым языком, потом в PDF, потом отправить в WhatsApp',
     ('text_humanize', 'pdf_report_build', 'whatsapp_send')),
    ('разбудить экран телефона | включить экран устройства; снять скриншот | снимок экрана устройства',
     ('adb_input_wake', 'adb_capture')),
    ('подключиться к Chrome по CDP и прочитать страницу',
     ('browser_cdp_unstick', 'browser_read_page')),
)

TOOL_FIND_BENCH_TOP = 3     # how many findings to show per single query
TOOL_FIND_BENCH_WEAK = 'weak'   # reference label: a weak answer is allowed instead of an instrument


@_roots_scoped
def tool_find_bench(flat=None, chains=None, weak=None, *, find=None, find_steps=None,
                    top: int = TOOL_FIND_BENCH_TOP) -> list[dict]:
    """Run all bench lines; one row per query: `query`, `expected`, `actual`, `ok`, `weak_path`.

    Search: run all bench lines one row per query, expected versus actual search result, benchmark the find ranking

    For single rows `expected` is the expected #1: a name, a tuple of allowed #1 names
    (for an intention without a single instrument) or `weak` — a weak answer is allowed;
    `actual` is the top-`top` names. For chains `expected` is the expected pick per step,
    `actual` the step picks, and a step's `ok` is visibility: the expected name equals the
    step pick or stands among the step's visible «more» (`TOOL_FIND_STEPS_PER_STEP` findings
    per step). The step count is checked separately: a lost step is invisible and fails the row.
    The root inventory is built once per process (`tool_find` cache), so all lines after
    the first are cheap.

    Arguments — the data and the search of one measurement; empty — the `clacoto` lines
    and search:

        flat: single-query rows, (query, expected name, tuple of allowed #1 names
            or `weak`);
        chains: chain rows, (query, (expected name per step in order));
        weak: `hits -> bool` predicate for the weak-reference rows — when the project's
            findings do not carry `coverage`, the project computes weakness itself;
        find: one-query search `query -> hits` — a project only needs `FIND.search`;
        find_steps: chain search `query -> {'steps': [...]}` (or None — one step);
            defaults to `tool_find_steps` over the same `find`. A project passes its own
            `ToolFindProject.chain` — then the bench measures the CLI's exact chain,
            wrapper swap included.

    ⚠ The name in the reference is the finding's `name` field: a shared-layer function
    is called by its own name, a local-index finding — by the module file name without
    `.py` (§6).
    """
    finder = find or tool_find
    stepper = find_steps or (lambda query: tool_find_steps(query, search=finder))
    is_weak = weak or _bench_weak_answer

    # The bench queries are probes, not a person's intent: mark their journal events synthetic
    # so the tool-decisions report does not read them as missing-tool evidence.
    from clacoto.tool_.tool_usage import tool_usage_synthetic_scope
    with tool_usage_synthetic_scope():
        rows = [_bench_flat_row(query, want, finder, is_weak, top)
                for query, want in (BENCH_FLAT if flat is None else flat)]
        rows += [_bench_chain_row(query, wants, stepper)
                 for query, wants in (BENCH_CHAINS if chains is None else chains)]
    return rows


def tool_find_bench_main(argv=None) -> int:
    """CLI: `python3 -m tool_.tool_find_bench [--top N]` — both bench tables and the totals.

    Search: find bench from the command line, run both bench tables and totals as cli, benchmark search in the shell

    The English set runs first, then the Russian fallback set; each prints its own table
    and a `TOTAL good/checks` line, and the exit code is 1 when any check in either set
    fails — the bench is fit as a check before committing docstring and synonym edits;
    `--help` prints the help.
    """
    ap = argparse.ArgumentParser(
        prog='tool_find_bench',
        description='tool_find bench: single queries with the expected #1 and chains with the '
                    'step picks; the expectations are real tools of the live repository. '
                    'Two sets: the English target set and the Russian fallback set.')
    ap.add_argument('--top', type=int, default=TOOL_FIND_BENCH_TOP,
                    help=f'how many findings to show per query (default {TOOL_FIND_BENCH_TOP})')
    ap.add_argument('--set', choices=('en', 'ru', 'both'), default='both',
                    help='which set to run: the English target, the Russian fallback, or both')
    ns = ap.parse_args(list(sys.argv[1:] if argv is None else argv))

    sets = []
    if ns.set in ('en', 'both'):
        sets.append(('English', tool_find_bench(flat=BENCH_FLAT, chains=BENCH_CHAINS, top=ns.top)))
    if ns.set in ('ru', 'both'):
        sets.append(('Russian fallback', tool_find_bench(flat=BENCH_RU_FLAT, chains=BENCH_RU_CHAINS,
                                                         top=ns.top)))
    for title, rows in sets:
        print(f'== {title} set ==')
        _bench_print(rows)
    good = sum(tool_find_bench_row_good(row) for _, rows in sets for row in rows)
    checks = sum(tool_find_bench_row_checks(row) for _, rows in sets for row in rows)
    lazy = sum(bool(row.get('weak_path')) for _, rows in sets for row in rows)
    print(f'TOTAL {good}/{checks}')
    print(f'weak paths (supplement called): {lazy} of {sum(len(rows) for _, rows in sets)} rows'
          + (' — the lazy threshold trains only the strong branch on these queries' if not lazy else ''))
    return 0 if good >= checks else 1


def tool_find_bench_row_checks(row: dict) -> int:
    """How many checks in a bench row: a single has one (including the tuple of allowed #1),
    a chain has one per step; a chain row is recognised by the `seen` field.

    Search: count checks in a bench row, how many checks a bench row carries, bench step count
    """
    expected = row['expected']
    return len(expected) if 'seen' in row else 1


def tool_find_bench_row_good(row: dict) -> int:
    """How many checks of a bench row passed: a wrong chain is wrong step by step, by position,
    the step criterion the same as `ok` (pick or visible «more»).

    Search: count passed checks in a bench row, bench row score by steps, which bench checks passed
    """
    if row['ok']:
        return tool_find_bench_row_checks(row)
    if 'seen' not in row:   # a failed single row — zero checks
        return 0
    return sum(want in names for want, names in zip(row['expected'], row['seen']))


def _bench_print(rows: list[dict]) -> None:
    """Print one bench table: the mark, the query, the reference and the actual names."""
    for number, row in enumerate(rows, 1):
        mark = 'OK ' if row['ok'] else 'BAD'
        if isinstance(row['expected'], str):
            expected = row['expected']
        elif 'seen' in row:                     # chain: steps in order
            expected = ' → '.join(row['expected'])
        else:                                   # single with a tuple of allowed #1
            expected = ', '.join(row['expected'])
        print(f'{mark} {number:>2}. {row["query"]}')
        print(f'     expected: {expected}')
        print(f'     actual:   {", ".join(row["actual"])}')


# ── implementation details ──


def _bench_weak_answer(hits: list[dict]) -> bool:
    """Weak answer of the shared layer: no findings or the first coverage below `TOOL_FIND_WEAK`."""
    return not hits or hits[0].get('coverage', 0.0) < TOOL_FIND_WEAK


def _bench_flat_row(query: str, want, finder, is_weak, top: int) -> dict:
    """One single row: the #1 of the output must match the reference, or the answer must be weak.
    The reference is a name, a tuple of allowed #1 names or `weak`: for an intention without a
    single instrument any of the set is a right #1. The `weak_path` field is the lazy threshold
    decision (`tool_find_semantic_needed`): would the CLI call the semantic supplement on this
    query or not."""
    full = list(finder(query))
    hits = full[:top]
    names = [hit['name'] for hit in hits]
    if want == TOOL_FIND_BENCH_WEAK:
        ok = is_weak(hits)
    elif isinstance(want, str):
        ok = bool(names) and names[0] == want
    else:
        ok = bool(names) and names[0] in want
    return {'query': query, 'expected': want, 'actual': names, 'ok': ok,
            'weak_path': bool(tool_find_semantic_needed(full))}


def _bench_chain_row(query: str, wants: tuple[str, ...], stepper) -> dict:
    """One chain row: a step is right when the reference is the step pick or stands in its
    visible «more»; the step count is checked separately — a lost step the agent never sees.
    `weak_path` — the supplement would have been called on at least one step."""
    result = stepper(query)
    steps = [step for step in (result or {}).get('steps', []) if step['found']]
    picks = [step['found'][0]['name'] for step in steps]
    seen = [[hit['name'] for hit in step['found'][:TOOL_FIND_STEPS_PER_STEP]] for step in steps]
    ok = len(seen) == len(wants) and all(want in names for want, names in zip(wants, seen))
    return {'query': query, 'expected': list(wants), 'actual': picks, 'seen': seen, 'ok': ok,
            'weak_path': any(tool_find_semantic_needed(step['found']) for step in steps)}





if __name__ == '__main__':
    sys.exit(tool_find_bench_main())