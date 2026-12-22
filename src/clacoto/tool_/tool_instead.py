"""
What in the shared layer already does the same as this code: a check by **fact**, not by intent.

`tool_find` is asked in words, so it only helps someone who **set out** to search. But one's own
code gets written not by decision but by creeping: first one `bash` command, then the same with a
pipe, then a thirty-line heredoc, then a file — and by the moment it looks like a tool, it is
already written.

This entry is different: it is given the **finished text** — a file, a piece of a script, a
command — and it answers what in the layer already does this. No intent is needed at all.

    PYTHONPATH=.clacoto/core python3 -m tool_.tool_instead scratchpad/shot.py
    echo "$command" | PYTHONPATH=.clacoto/core python3 -m tool_.tool_instead

## ⚠⚠ It searches by craft marks, not by the words of the task

The words of the task are not written in the script: there is `docker exec … mysqldump`,
`playwright`, `ssh … bash -s`. So the search goes from **marks** — commands, modules, calls —
and each mark knows which words its topic lies under in the catalog.

This is exactly how the cases where one's own was written over the ready one would be caught: a
migration rehearsal (`mysql_rehearse`), `ssh` with a heredoc (`ssh_x`), a page snapshot by the
browser (`web_drive_page`), Cyrillic search in names (`code_cyrillic`).

## ⚠ The weak spot is the marks list

It is hand-written and therefore incomplete: what is not in it, the tool will not see. This is a
deliberate trade. Guessing "what this code is about" without a list can only be done by a model,
and the check must be instant and work without a network — otherwise it will stop being called
and will share the fate of `tool_find`.

⚠ What is found — **candidates, not a verdict**. A `docker exec` mark fired — it could be a test
run or a dump; whether it fits is still for the human to look at. Test files (`*_test.py`,
`test_*.py`) and `test_*` functions are not in the candidates: the check is not a tool; the same
order as `tool_find`.

⚠⚠ Empty in the answer **does not mean "you may write your own"**: it only means the mark is not
described. The marks list is grown when `tool_find` finds something in words and this check stayed
silent.

Search: code duplicate check; what already exists in the tool layer; reuse by craft marks; tool layer candidates.
Documentation: tool_find_journal
"""
import re
import os
import sys

from pathlib import Path

# The file is also launched by path (`python3 clacoto/tool_/tool_instead.py`). Then the file's
# own folder is first on the path, and `import tool_` finds the sibling module instead of the package.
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

from clacoto.tool_.tool_catalog import tool_catalog
# ⚠ The neighbour's private helpers are taken deliberately and consciously. A word-matching of
# one's own was here before — a substring one — and it dropped the main example from the
# docstring: "миграции" is not a substring of "миграцию", and `mysql_rehearse_run` was not found
# at all. The morphology lives in `tool_find` (`_kinship`), and a second variant of it is exactly
# what this module stands against.
#
# ⚠⚠ `tool_find` itself cannot be called whole here: it builds the catalog on every call (a
# second and a half), and the marks are a dozen and a half. Hence — its matching, but its own catalog.
from clacoto.tool_.tool_find import _is_test, _kinship, _tokens

# The hint in the report must be a command runnable right here: inside the project — from the
# entry point, outside — PYTHONPATH and python3.
from clacoto.project.project import project_find_cmd

# How many candidates to show per mark. ⚠ Deliberately few: a long list is read diagonally, and
# the point of the check is to see that the ready one **exists**.
TOOL_INSTEAD_LIMIT = 3

# Words shorter than this are not searched in the marks: "ssh" and "git" are subjects, while
# "on", "from" are noise that matches every second line of the catalog.
TOOL_INSTEAD_MIN_WORD = 3

# Craft marks: what was met in the code → where and under which words it lies in the catalog.
# The matching words stay in the catalog's current (Russian) vocabulary until the catalogs are
# translated; they are matching data, not display text.
#
# ⚠⚠ Three fields: a regular expression **over the code text**, the namespaces to search inside,
# and the words for the check against the catalog. Function names are not written directly: they
# get renamed — and the mark will go stale silently, while a namespace and topic words survive a
# rename.
#
# ⚠⚠ The namespace here is not decoration but what makes the output readable. Without it the word
# "tables" from the dump mark caught `adb_burst_timeline` ("lay out a series of frames into a
# metrics table"), and "password" — `auth_password_hash`: the match is honest, the meaning is
# none. Empty instead of a namespace means "search over the whole layer".
#
# ⚠ The order matters: a narrow mark comes before a general one. Otherwise `docker exec` would
# catch the dump, the query and the suite run all at once.
#
# ⚠⚠ The mark's words are written in **the layer's own dictionary** — the ones standing in the
# first line of the needed function's docstring — not in what the mark's author would call the
# topic. The matching is lexical: "репетиция миграции" did not find `mysql_rehearse_run` at all,
# because it says "прогнать миграцию на свежей копии дважды", and the word "репетиция" lives in
# the **module's** docstring, which does not get into the function catalog.
#
# ⚠ Having added a mark, check it: `python3 -m tool_.tool_instead --marks` prints the best
# candidate of each. A mark leading nowhere is worse than an absent one — it answers confidently
# and wrongly.
TOOL_INSTEAD_MARKS = (
    (r'mysqldump[^|]*\|\s*gzip|mysqldump[^|]*>\s*\S+\.sql',
     ('mysql_/', 'sql_/'), 'дамп выгрузка таблиц'),
    (r'DROP\s+DATABASE|rehears',
     ('mysql_/',), 'прогнать миграцию копии дважды'),
    (r'_yoyo_migration|\byoyo\b',
     ('mysql_/',), 'накатить миграции yoyo'),
    # ⚠ The third form of the entry — `ssh` as an element of the arguments list
    # (`subprocess.run(['ssh', host, …])`): without it the mark saw only the command line, but from
    # code `ssh` is most often called as a list.
    (r'ssh\s+\S+\s+[\'"]?bash\s+-s|ssh\s+\S+\s*<<|\bscp\s|[\'"]ssh[\'"]\s*,',
     ('ssh_/',), 'скрипт на удалённом хосте контейнере'),
    (r'docker\s+exec[^\n]*\bmysql\b',
     ('mysql_/',), 'выполнить запрос результат'),
    (r'playwright|async_playwright|chromium\.launch|page\.goto',
     ('web_/', 'browser_/'), 'page script shot entry'),
    (r'points/(scroll|delete|search)|:6333',
     ('qdrant_/',), 'поиск коллекция сохранение'),
    (r'\bcurl\b[^\n]*(-X\s+POST|Content-Type)|httpx\.AsyncClient\(',
     ('http_/',), 'общий транспорт соединения переиспользует'),
    # ⚠⚠ Not just `pytest`: that way the mark fired on **every** file of the suite — a test has
    # to import it. The talk is about launching a run from code and about reviewing foreign code in
    # acceptance, not about the very fact of tests.
    (r'subprocess[^\n]*pytest|\bpytest\b\s+-n\s',
     ('tests_/',), 'сюита прогон сторож'),
    (r'ast\.parse|ast\.walk',
     ('code_/', 'tool_/'), 'нарушения порядка файле дереве'),
    (r'cyrillic|def\s+\w*[а-яё]|^\s*[а-яё]\w*\s*=\s*[^=]',
     ('code_/', 'tool_/'), 'кириллические имена коде'),
    # ⚠ `json.loads` in general is not a mark: it is used to read settings, request bodies,
    # anything. The mark is parsing a **model answer**, where a clean JSON cannot be relied on;
    # hence the nearby words on the same line.
    (r'json\.loads?\([^\n]*(answer|content|reply|response|llm|ответ)',
     ('json_/',), 'вынуть JSON-объект ответа'),
    (r'\bgit\s+(commit|push|status|diff)\b',
     ('commit_/', 'deploy_/'), 'изменённое подсистемам стаженные'),
    (r'\\u[0-9a-fA-F]{4}|surrogate|emoji',
     ('text_/',), 'эмодзи текст'),
    (r'INSERT\s+INTO[^\n]*SELECT|ON\s+DUPLICATE\s+KEY',
     ('mysql_/',), 'строки перенести базами'),
)


def tool_instead(code, root=None) -> list[dict]:
    """What already does this in the shared layer: a finished code check for duplication.

    Search: what already does this in the shared layer, finished code check for duplication, is there a ready tool for this

    Args:
        code: the text of a script, command or file — as is.
        root: the clacoto root; empty — the one where this file lies.

    Returns:
        list[dict]: `{mark, line, tools}` records — the words of the fired mark,
        the first line of code where it was met, and the candidates from the catalog (`where`,
        `name`, `summary`). Empty — the mark is not described, and this is a lawful outcome.

    ⚠ One mark per line is not guaranteed, but one hit per mark is: the **first** place where it
    was met is shown. A full list of matches would drown the report, and one is needed — to see
    that the ready one exists.
    """
    text = str(code or '')
    if not text.strip():
        return []

    catalog = tool_catalog(root)
    found = []

    for pattern, where, words in TOOL_INSTEAD_MARKS:
        place = _first_line(text, pattern)
        if place is None:
            continue

        picked = _pick(catalog, where, words)
        if not picked:
            continue

        found.append({'mark': words, 'line': place, 'tools': picked})

    return found


def tool_instead_format(found, find_cmd: str = '') -> str:
    """The report in words. Empty — the mark is not described, not "there is nothing ready".

    Search: duplication report in words, render the instead report, what ready code covers this mark
    """
    if not found:
        return ('No marks found. ⚠ This does not mean "there is nothing ready" — it means the\n'
                'mark is not in the list. Ask in words: '
                f'{find_cmd or project_find_cmd()} "<what you do>"')

    out = ['Looks like this is already done:']

    for one in found:
        out.append(f"\n  {one['line']}")
        for tool in one['tools']:
            out.append(f"    → {tool['where']}:{tool['name']}")
            out.append(f"       {tool['summary']}")

    out.append('\n⚠ These are candidates, not a verdict: whether one fits is up to you.')

    return '\n'.join(out)


def tool_instead_marks(root=None) -> list[dict]:
    """Where each mark leads: its best candidate.

    Search: where each mark leads its best candidate, marks to ready tools, best candidate per mark

    Returns:
        list[dict]: `{mark, tool}` one record per mark; `tool` empty — the mark
        finds nothing, and this is a breakage, not a feature.

    ⚠ This is a check of the marks list itself, not of code. Called when editing the list:
    the words are written in the layer's dictionary, and a miss is only seen this way.
    """
    catalog = tool_catalog(root)
    out = []

    for _, where, words in TOOL_INSTEAD_MARKS:
        top = _pick(catalog, where, words)
        out.append({'mark': words,
                    'tool': f"{top[0]['where']}:{top[0]['name']}" if top else ''})

    return out


def main() -> int:
    """CLI: `tool_instead <file>`, text through stdin, or `--marks` — where the marks lead.

    Search: duplication check from the command line, tool instead on a file or stdin as cli, check for ready code in the shell
    """
    if len(sys.argv) > 1 and sys.argv[1] == '--marks':
        for one in tool_instead_marks():
            print(f"{one['mark'][:44]:46} → {one['tool'] or '⚠ NOTHING'}")

        return 0

    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
        if not path.is_file():
            print(f'No file: {path}')

            return 1
        code = path.read_text(encoding='utf-8', errors='replace')
    else:
        code = sys.stdin.read()

    print(tool_instead_format(tool_instead(code)))

    return 0


def _first_line(text, pattern):
    """The first line of code where the mark was met. Trimmed to a readable length."""
    look = re.compile(pattern, re.IGNORECASE)

    for line in text.splitlines():
        if look.search(line):
            ready = line.strip()

            return ready[:100] + ('…' if len(ready) > 100 else '')

    return None


def _pick(catalog, where, words) -> list[dict]:
    """The mark's candidates: first the namespace pick, then the count of matched words.

    ⚠ Its own simple counting, not a `tool_find` call: that one returns text for a human and
    removes itself from the output, while records are needed here. Matching by a common piece of
    the word is not needed here — the mark's words are written right in the form that lies in the
    catalog.

    ⚠⚠ The namespace picks **before** the counting, and no word leads beyond its border:
    the mark knows where its topic lies, and the words only arrange things inside. An empty
    `where` lifts the border — then only the word count works, with all its noise.
    """
    need = {one for one in _tokens(words) if len(one) >= TOOL_INSTEAD_MIN_WORD}
    score = []

    for row in catalog:
        if row.get('kind') != 'func':
            continue

        # tests are not candidates: the mark is about the tool, and a neighbour with a check
        # ("ssh_fleet_test.py:test_answers_…") only confuses in the candidates
        if _is_test(row):
            continue

        place = row.get('where', '')
        # the topic border is a path segment, not a prefix: in the layout by topics the path
        # starts with `tools/<topic>/`, and `startswith` would find nothing
        if where and not any('/' + one.rstrip('/') + '/' in '/' + place for one in where):
            continue

        stack = set(_tokens(f"{row.get('name', '')} {row.get('summary', '')} {place}"))
        weight = sum(max((_kinship(one, token) for token in stack), default=0.0)
                     for one in need)

        if weight:
            score.append((weight, row))

    # ⚠ At equal weight the order is set by the path, not by chance: otherwise the same mark
    # would print different candidates from run to run, and the check could not be trusted.
    score.sort(key=lambda pair: (-pair[0], pair[1]['where'], pair[1]['name']))

    return [{'where': row['where'], 'name': row['name'],
             'summary': row.get('summary', '')} for _, row in score[:TOOL_INSTEAD_LIMIT]]


if __name__ == '__main__':
    sys.exit(main())
