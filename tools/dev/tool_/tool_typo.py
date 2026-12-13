"""
Typos in repository text that are visible without a dictionary: glued words, swapped letters, repeats.

There is no Russian dictionary on the system, and **spelling cannot be checked without one** —
a frequency-only attempt failed visibly: in a flexive language legal forms resemble each other
more than a typo resembles the right word («сериалу»/«сериал» — 0.92, «пояснем»/«пояснение» —
0.75). A closeness heuristic would rank exactly backwards, so there is none here.

What remains is what gets caught **reliably and without a dictionary**: traces of an unclean
edit. Two letters from different alphabets in one word (`косинуc` with a Latin `c` — invisible
to the eye), words glued together at an insertion (`вcwd`, `иTokenizer`), a word repeated twice.
This is not spelling, it is mechanics, and it does not guess.

Since plugins and web shells moved to `.js`/`.mjs`, they carry no less prose in comments than
docstrings carry in Python — a comment «плагин хоста: домен живёт в storages» is written in
Russian in `.mjs` too. The stdlib has no JS syntax tree, so comments are cut heuristically:
a `/* */` block whole, a `//` line — when the quotes to the left are balanced and there is no
address sign.

Real proofreading is a human or language-model job: `--prose` gives the whole repository prose
as one stream, ready to send (for example, `| gx10 "find the typos"`).

The separate `--cyrillic` mode is no longer prose but code: the `*.py` tree, where function
names and dict keys in Cyrillic are what the rule (`code_rules.md` §1.2) does not tolerate.
"""
import ast
import html
import re
import sys

from pathlib import Path

# Файл запускают и путём (`python3 clacoto/tool_/tool_typo.py`). Тогда первым в путях
# лежит каталог файла, и соседний namespace (`file_`) не находится вовсе.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from file_.file_walk import file_walk

TOOL_TYPO_ROOT = Path(__file__).resolve().parents[3]

TOOL_TYPO_CYRILLIC = re.compile(r'[а-яёА-ЯЁ]')
TOOL_TYPO_LATIN = re.compile(r'[a-zA-Z]')

# Методы словаря, у которых первый довод — ключ: `row.get('ссылка')`.
#
# ⚠ `get` сюда входит, и это даёт редкую ложь: `client.get('/путь')` у HTTP-клиента
# — не ключ. Цена принята: кириллический путь в URL куда реже кириллического ключа,
# а различить их статически нечем — тип принимающего неизвестен.
TOOL_TYPO_KEY_CALLS = ('get', 'pop', 'setdefault')

# Пометка «ключ чужой, переименовать нельзя» и причина за ней.
#
# ⚠⚠ Причина обязательна (`.+` непустая): пометка без слов находкой **остаётся**.
# `# cyrillic-key:` без объяснения — это «замолчи», а не «вот владелец имени», и
# через полгода её не отличить от забытой.
TOOL_TYPO_KEY_ALLOW = re.compile(r'#\s*cyrillic-key:\s*(?P<why>.*)$')
TOOL_TYPO_LETTERS = re.compile(r'[^a-zA-Zа-яёА-ЯЁ]+')
# Иероглифика и полноширинные знаки: в кириллической прозе им места нет —
# это след вставки из чужого источника (машинный перевод, азиатская докс),
# глазами на кириллическом фоне они слипаются в «ещё один квадратик».
# Каны, хани, хангыль, CJK-пунктуация и полноширинная ASCII-форма.
TOOL_TYPO_CJK = re.compile('[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf'
                           '\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff'
                           '\uff01-\uff5e]')
# Повтор подряд — след правки. Промежуток между словами: пробелы и не более
# одного перевода строки; **пустой строки между повторами быть не может** —
# заголовок и первое слово абзаца под одним словом это норма документа
# («…когда есть сюита» / «Сюита проверяет»), а не слипшаяся правка.
TOOL_TYPO_DOUBLED = re.compile(r'\b([а-яё]{3,})[ \t]*(?:\n[ \t]*)?\1\b', re.IGNORECASE)
TOOL_TYPO_FENCE = re.compile(r'```.*?```', re.DOTALL)
TOOL_TYPO_INLINE = re.compile(r'`[^`\n]*`')
TOOL_TYPO_URL = re.compile(r'https?://\S+')

# JS-семейство: той же прозы в плагинах не меньше, чем в докстрингах.
TOOL_TYPO_JS = ('.js', '.mjs', '.cjs')

# HTML: видимый текст страницы — проза (карты, отчёты); скрипты и стили — код,
# вырезаются до разбора, переводы строк на их месте сохраняют нумерацию строк.
TOOL_TYPO_HTML = ('.html', '.htm')
TOOL_TYPO_HTML_HIDE = re.compile(r'<(script|style)\b.*?</\1\s*>', re.I | re.S)
TOOL_TYPO_HTML_TAG = re.compile(r'<[^>]*>')

# Блок `/* ... */` целиком, лениво: жадный дочитал бы до конца файла.
TOOL_TYPO_JS_BLOCK = re.compile(r'/\*.*?\*/', re.DOTALL)

# Строковый комментарий: `//` не вплотную после двоеточия — иначе это коса
# адреса, а адрес до нас выбросит уже `_clean`.
TOOL_TYPO_JS_LINE = re.compile(r'(?<!:)//')

# Английское слово с русским окончанием — приём этого репозитория, а не ошибка:
# «JOINы», «switchать». Ошибка выглядит иначе — слипшимися словами или подменой буквы.
TOOL_TYPO_JARGON = re.compile(
    r'^[A-Za-z]{3,}(ы|ов|ам|ами|ах|а|у|е|ать|ают|ает|ал|ила|ится|ов)$')


def tool_typo(root=None) -> list[dict]:
    """Check text for typos: glued words, swapped letters, doubled words, CJK glyphs.

    Looks at docstrings and comments of `*.py`, comments of `*.js`/`*.mjs`/`*.cjs`,
    text of `*.md`, and the visible text of `*.html`; code in backticks, fenced
    blocks and URLs are cut out — and in pages, scripts and styles too.

    Args:
        root: repository root; empty — the one this file lives in.

    Returns:
        list[dict]: findings with fields `kind` (`mixed`, `doubled` or `cjk`),
        `word`, `hint`, `where`, `line`.

    ⚠ Spelling is **not checked** and cannot be: there is no dictionary. Clean output
    means «no mechanical edit traces», not «text without errors» — for meaning and
    agreement go to `--prose` and a live reader.

    ⚠ An English word with a Russian ending (`JOINы`, `switchать`) is a device of
    this repository; it is filtered out of the output.
    """
    base = Path(root) if root else TOOL_TYPO_ROOT
    prose = _prose(base)
    return _mixed(prose) + _doubled(prose) + _cjk(prose)


def tool_typo_prose(root=None) -> str:
    """All repository prose as one stream — for a human or model to proofread.

    Every line carries its address `file:line`, so a finding has something to be
    fixed against.

    Args:
        root: repository root; empty — the one this file lives in.

    Returns:
        str: lines of the form `path:number\ttext`.

    ⚠ The volume is hundreds of kilobytes: it will not fit a prompt whole — cut it
    into parts (`split`, `head`) or narrow the root.
    """
    base = Path(root) if root else TOOL_TYPO_ROOT
    lines = []
    for where, line, text in _prose(base):
        for piece in text.splitlines():
            if piece.strip():
                lines.append(f'{where}:{line}\t{piece.strip()}')
    return '\n'.join(lines)


def tool_typo_cyrillic(root=None) -> list[dict]:
    """Names and keys in Cyrillic — code, not prose; the rule of `code_rules.md` §1.2.

    Walks `*.py` by syntax tree: function, class, variable and parameter names,
    dict-literal keys, string keys in brackets (`dict['key']`) and the same keys
    on reader methods (`row.get('key')`, `pop`, `setdefault`). What is not a tree
    (js, html, sql) is not seen as a tree — there the grep templates of §1.2 remain.

    Args:
        root: repository root; empty — the one this file lives in.

    Returns:
        list[dict]: findings with fields `kind` (`cyrillic`), `word`, `where`,
        `line`, `hint`.

    ⚠ Catches mixed names too (`test_metadata_строкой`), not only fully Cyrillic
    ones: they get typed by hand on the same keyboard layout as everything around.

    ⚠ **A one-character key is a letter, not a name**, and it is skipped: a
    transliteration table (`i18n_`) keys legitimately by alphabet letters, and
    without this mercy the check gave 97 findings on one dictionary — that is,
    it gave nothing, because people stopped reading it.

    ## ⚠⚠ A foreign key: a mark with a reason

    A field name may be set **not by us** — by an `extract` step in a scenario, by
    a schema or a protocol on the other side, — and renaming it alone would drift
    from them silently. Such a place is marked on the same line:

        link = row.get('ссылка')  # cyrillic-key: шаг extract сценария соседа

    On a dictionary the mark covers the whole dictionary when it stands on the
    opening-brace line or above it: a table with thirty keys has one reason for
    all, and repeated thirty times it would become noise.

    ⚠ The reason is **required**: an empty mark stays a finding (see
    `TOOL_TYPO_KEY_ALLOW`).

    ## ⚠ What is not here: `in` and `not in`

    `'key' in row` is also a key read, but the same `in` checks a **substring**
    (`'отказ' in str(error)`). For the tree it is the same `Compare` with a string
    on the left, and there is nothing to tell them apart: the type of the right
    argument is statically unknown. In these projects substring checks outnumber
    keys many times over — catching `in` would give a check that errs more often
    than it finds, and such get removed within a week.
    """
    base = Path(root) if root else TOOL_TYPO_ROOT
    out = []
    for path in file_walk(base, ('.py',)):
        try:
            src = path.read_text(encoding='utf-8')
            tree = ast.parse(src)
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue

        lines = src.split('\n')
        where = path.relative_to(base).as_posix()
        for node in ast.walk(tree):
            # ⚠ Строка находки у ключа — строка **самого ключа**, а не словаря:
            # иначе у словаря на тридцать ключей все находки пришлись бы на одну
            # строку, и чинить их было бы не по чему. Поэтому `names` несёт
            # четвёркой ещё и номер строки, и строку владельца для пометки.
            own = getattr(node, 'lineno', 1)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names = [(node.name, 'function name — Latin only by the rule',
                          own, 0)]
            elif isinstance(node, ast.ClassDef):
                names = [(node.name, 'class name — Latin only by the rule',
                          own, 0)]
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                names = [(node.id, 'variable name — Latin only by the rule',
                          own, 0)]
            elif isinstance(node, ast.arg):
                names = [(node.arg, 'parameter name — Latin only by the rule',
                          own, 0)]
            elif isinstance(node, ast.Dict):
                names = [(k.value, 'Cyrillic dict key', k.lineno, own)
                         for k in node.keys
                         if isinstance(k, ast.Constant) and isinstance(k.value, str)]
            elif (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant)
                    and isinstance(node.slice.value, str)):
                names = [(node.slice.value, 'Cyrillic dict key',
                          node.slice.lineno, 0)]
            elif (isinstance(node, ast.Call)
                    and getattr(node.func, 'attr', '') in TOOL_TYPO_KEY_CALLS
                    and node.args and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)):
                names = [(node.args[0].value, 'Cyrillic dict key',
                          node.args[0].lineno, 0)]
            else:
                continue
            for name, tip, line, owns in names:
                # Один символ — буква алфавита в таблице перевода, не имя (см. ⚠).
                if len(name) < 2 or not TOOL_TYPO_CYRILLIC.search(name):
                    continue

                said = _key_allowed(lines, line, owns)
                if said and said.group('why').strip():
                    continue

                out.append({'kind': 'cyrillic', 'word': name[:60], 'where': where,
                            'line': line,
                            'hint': ('a `cyrillic-key:` mark without a reason — '
                                     'it does not count') if said else tip})
    return sorted(out, key=lambda r: (r['where'], r['line'], r['word']))


def main() -> int:
    """CLI: `python3 -m tool_.tool_typo [--kind mixed|doubled|cjk] [--prose] [--cyrillic]`.

    The exit code is the number of findings (0 — clean, ceiling 125): the check is
    hung as a hook before commit, and the hook reads the code, not the output with
    its eyes. The ceiling exists because the exit code lives in a byte — exactly
    256 findings would otherwise look like success.
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='Traces of an unclean edit in repository prose: docstrings and '
                    'comments of `*.py`, comments of `*.js`/`*.mjs`/`*.cjs`, '
                    'text of `*.md` and visible text of `*.html` — glued words, '
                    'a letter swapped from another alphabet, a repeated word, CJK '
                    'glyphs from a foreign insert. Plus — Cyrillic in function '
                    'names and keys (--cyrillic).')
    ap.add_argument('--kind', default='',
                    choices=['', 'mixed', 'doubled', 'cjk', 'cyrillic'])
    ap.add_argument('--prose', action='store_true',
                    help='not search, but print all prose for a model to proofread')
    ap.add_argument('--cyrillic', action='store_true',
                    help='Cyrillic function names and dict keys in *.py')
    ns = ap.parse_args()

    if ns.prose:
        print(tool_typo_prose())
        return 0

    if ns.cyrillic or ns.kind == 'cyrillic':
        rows = tool_typo_cyrillic()
        print(f'🔴 NAMES AND KEYS IN CYRILLIC — {len(rows)}' if rows
              else 'no Cyrillic in names and keys')
        for row in rows:
            print(f"  {row['where']}:{row['line']}  «{row['word']}»  {row['hint']}")
        return min(len(rows), 125)

    found = [f for f in tool_typo() if not ns.kind or f['kind'] == ns.kind]
    if not found:
        print('no mechanical edit traces '
              '(spelling is not checked — see --prose)')
        return 0

    titles = {'mixed': '🔤 LETTERS FROM DIFFERENT ALPHABETS OR GLUED WORDS',
              'doubled': '👯 WORD REPEATED TWICE',
              'cjk': '🈴 CJK GLYPHS — A TRACE OF AN INSERT FROM ANOTHER SOURCE'}

    for kind, title in titles.items():
        rows = [f for f in found if f['kind'] == kind]
        if not rows:
            continue
        print(f'\n{title} — {len(rows)}')
        for row in rows:
            print(f"  {row['where']}:{row['line']}  «{row['word']}»  {row['hint']}")

    return min(len(found), 125)


def _key_allowed(lines: list, line: int, owns: int):
    """The `cyrillic-key:` mark for a key. `None` — there is none.

    Searched in three lines: the key's own line, the dictionary's opening brace
    line (`owns`) and **above** it. The third because a comment before the
    definition is the main way to comment in Python; a table with thirty keys has
    one reason, and repeated thirty times it would turn into noise.

    ⚠ `owns` is zero where there is no owner (a name, an index, a call): then only
    the key's own line is looked at.
    """
    for at in (line, owns, owns - 1 if owns else 0):
        if 0 < at <= len(lines):
            said = TOOL_TYPO_KEY_ALLOW.search(lines[at - 1])
            if said:
                return said

    return None


def _prose(base: Path) -> list[tuple]:
    """Repository prose: (file, line, text) from docstrings, comments of py and the
    js family, text of `*.md` and visible text of `*.html`."""
    out = []

    for path in file_walk(base, ('.py',)):
        try:
            source = path.read_text(encoding='utf-8')
            tree = ast.parse(source)
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue

        where = path.relative_to(base).as_posix()

        for node in ast.walk(tree):
            if not isinstance(node, (ast.Module, ast.FunctionDef,
                                     ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            doc = ast.get_docstring(node)
            if doc:
                out.append((where, getattr(node, 'lineno', 1), _clean(doc)))

        for number, line in enumerate(source.splitlines(), 1):
            mark = line.find('#')
            # Решётка внутри строкового литерала — не комментарий; грубая, но
            # достаточная проверка: чётное число кавычек слева означает, что
            # литерал к этому месту уже закрылся.
            if mark >= 0 and line[:mark].count('"') % 2 == 0:
                out.append((where, number, _clean(line[mark + 1:])))

    for path in file_walk(base, ('.md',)):
        try:
            text = path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue
        where = path.relative_to(base).as_posix()
        for number, line in enumerate(_clean(text).splitlines(), 1):
            if line.strip():
                out.append((where, number, line))

    for path in file_walk(base, TOOL_TYPO_HTML):
        try:
            text = path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue
        where = path.relative_to(base).as_posix()
        # на месте вырезанных скриптов — пустые строки: номера строк остаются
        # настоящими, а текст js не притворяется прозой (его rules у js_check).
        text = TOOL_TYPO_HTML_HIDE.sub(lambda m: '\n' * m.group().count('\n'), text)
        for number, line in enumerate(text.splitlines(), 1):
            line = html.unescape(TOOL_TYPO_HTML_TAG.sub(' ', line))
            if line.strip():
                out.append((where, number, _clean(line)))

    for path in file_walk(base, TOOL_TYPO_JS):
        try:
            text = path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue
        out.extend(_js_prose(path.relative_to(base).as_posix(), text))

    return out


def _js_prose(where: str, source: str) -> list[tuple]:
    """Comments of the js family: a `/* */` block whole, a `//` line — with a quote guard.

    There is no tree in the stdlib, so the guard is heuristic and rough: to the left
    of `//` there must be an even number of each quote kind (`"`, `'`, `` ` ``) —
    that means the literal has closed by this place; `//` right after `:` is an
    address slash.

    ⚠ A regular expression with an escaped slash inside is not a comment, and the
    heuristic will not tell it apart: such lines are rare, and a missed comment is
    cheaper than a false one.
    """
    out = []
    for match in TOOL_TYPO_JS_BLOCK.finditer(source):
        start = source.count('\n', 0, match.start()) + 1
        # JSDoc-строки живут со «звёздочной» канавкой — снимаем её построчно,
        # и номер ставим настоящий, а не начало всего блока.
        for offset, row in enumerate(match.group()[2:-2].splitlines()):
            row = row.strip().lstrip('*').strip()
            if row:
                out.append((where, start + offset, _clean(row)))
    text = TOOL_TYPO_JS_BLOCK.sub(lambda m: '\n' * m.group().count('\n'), source)
    for number, line in enumerate(text.splitlines(), 1):
        match = TOOL_TYPO_JS_LINE.search(line)
        if not match:
            continue
        left = line[:match.start()]
        if (left.count('"') % 2 or left.count("'") % 2
                or left.count('`') % 2):
            continue
        body = line[match.end():].strip(' *\n')
        if body:
            out.append((where, number, _clean(body)))
    return out


def _clean(text: str) -> str:
    """Cut code out of the text: fences, inline backticks and URLs — they keep their own spelling."""
    text = TOOL_TYPO_FENCE.sub(' ', text)
    text = TOOL_TYPO_INLINE.sub(' ', text)
    return TOOL_TYPO_URL.sub(' ', text)


def _mixed(prose: list[tuple]) -> list[dict]:
    """Words where Cyrillic and Latin stand side by side: a swapped `с`/`c` or a glue."""
    out = []
    for where, line, text in prose:
        for run in TOOL_TYPO_LETTERS.split(text):
            if len(run) < 2 or TOOL_TYPO_JARGON.match(run):
                continue
            if TOOL_TYPO_CYRILLIC.search(run) and TOOL_TYPO_LATIN.search(run):
                out.append({'kind': 'mixed', 'word': run, 'where': where, 'line': line,
                            'hint': 'a letter swapped or words glued together'})
    return out


def _cjk(prose: list[tuple]) -> list[dict]:
    """CJK glyphs and full-width signs in prose — a trace of an insert from another source."""
    out = []
    for where, line, text in prose:
        for found in TOOL_TYPO_CJK.finditer(text):
            lo, hi = max(0, found.start() - 8), min(len(text), found.end() + 8)
            out.append({'kind': 'cjk', 'word': text[lo:hi].strip(),
                        'where': where, 'line': line,
                        'hint': 'a CJK glyph or full-width sign — an insert trace'})
    return out


def _doubled(prose: list[tuple]) -> list[dict]:
    """A word repeated twice in a row — an edit trace, not a turn of phrase."""
    out = []
    for where, line, text in prose:
        for found in TOOL_TYPO_DOUBLED.finditer(text):
            out.append({'kind': 'doubled', 'word': found.group(0), 'where': where,
                        'line': line, 'hint': 'a word repeated twice'})
    return out


if __name__ == '__main__':
    raise SystemExit(main())