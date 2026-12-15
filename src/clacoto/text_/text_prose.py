"""
Repository prose as addressed rows: docstrings, comments, markdown and visible page text.

The splitter that `tool_.tool_typo` checks for edit traces and
`dictionary_.dictionary_spell_check_ru` feeds to the dictionary lives here — one
implementation on the tool side (the core/tools split): cutting backticked code,
fenced blocks and URLs out of the text is its job, and a second copy of those
rules would silently drift from the first.

What counts as prose: docstrings and `#` comments of `*.py`, comments of the js
family (`/* */` blocks whole, `//` lines with a quote guard — the stdlib has no JS
syntax tree), text of `*.md`, and the visible text of `*.html` (scripts and styles
are code, cut out before the parsing; newlines in their place keep the line
numbering real).

Two doors: `text_prose_rows` — triples `(file, line, text)` for a checker;
`text_prose_lines` — the whole prose as one `file:line\ttext` stream, ready to
send to a human or a model for proofreading.

Search: repository prose rows, docstring comment extraction, prose for proofreading, file line text triples.
"""
import ast
import html
import re
import sys
from pathlib import Path

# The file is also run by path (`python3 clacoto/text_/text_prose.py`). Then the file's
# directory lies first in the paths, and the neighbouring namespaces are not found at all.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ along the path itself

from clacoto.config_.config_root import config_root_layer_up
from clacoto.file_.file_walk import file_walk

# The scan root: the checkout root in a checkout, the installed package directory in a
# wheel — the text shipped with the package, never the floors above `site-packages`.
TEXT_PROSE_ROOT = Path(__file__).resolve().parents[config_root_layer_up(__file__)]

TEXT_PROSE_FENCE = re.compile(r'```.*?```', re.DOTALL)
TEXT_PROSE_INLINE = re.compile(r'`[^`\n]*`')
TEXT_PROSE_URL = re.compile(r'https?://\S+')

# The JS family: the plugins carry no less of the same prose than the docstrings.
TEXT_PROSE_JS = ('.js', '.mjs', '.cjs')

# HTML: the page's visible text is prose (maps, reports); scripts and styles are code,
# cut out before the parsing, newlines in their place keep the line numbering.
TEXT_PROSE_HTML = ('.html', '.htm')
TEXT_PROSE_HTML_HIDE = re.compile(r'<(script|style)\b.*?</\1\s*>', re.I | re.S)
TEXT_PROSE_HTML_TAG = re.compile(r'<[^>]*>')

# The `/* ... */` block whole, lazily: a greedy one would read to the end of the file.
TEXT_PROSE_JS_BLOCK = re.compile(r'/\*.*?\*/', re.DOTALL)

# A line comment: `//` not right after a colon — otherwise it is the address's
# slash, and the address is already thrown out before us by `_clean`.
TEXT_PROSE_JS_LINE = re.compile(r'(?<!:)//')


def text_prose_rows(root=None) -> list[tuple]:
    """Repository prose: (file, line, text) from docstrings, comments of py and the
    js family, text of `*.md` and visible text of `*.html`.

    Search: prose rows with addresses, docstring and comment triples, repository text extraction.

    Code in backticks, fenced blocks and URLs is cut out of the text — it keeps
    its own spelling; in pages, scripts and styles are cut out too.

    Args:
        root: repository root; empty — the layer this file lives in.

    Returns:
        list[tuple]: `(relative path, line number, text)`; a docstring's text may
        span several lines under its first line's number.
    """
    base = Path(root) if root else TEXT_PROSE_ROOT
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
            # A hash inside a string literal is not a comment; a rough but sufficient
            # check: an even number of quotes to the left means the literal has
            # already closed by this place.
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

    for path in file_walk(base, TEXT_PROSE_HTML):
        try:
            text = path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue
        where = path.relative_to(base).as_posix()
        # in place of the cut scripts — blank lines: the line numbers stay real,
        # and the js text does not pretend to be prose (its rules live in js_check).
        text = TEXT_PROSE_HTML_HIDE.sub(lambda m: '\n' * m.group().count('\n'), text)
        for number, line in enumerate(text.splitlines(), 1):
            line = html.unescape(TEXT_PROSE_HTML_TAG.sub(' ', line))
            if line.strip():
                out.append((where, number, _clean(line)))

    for path in file_walk(base, TEXT_PROSE_JS):
        try:
            text = path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue
        out.extend(_js_prose(path.relative_to(base).as_posix(), text))

    return out


def text_prose_lines(root=None) -> str:
    """All repository prose as one stream — for a human or model to proofread.

    Search: all prose as one stream, proofreading text dump, file line addressed prose.

    Every line carries its address `file:line`, so a finding has something to be
    fixed against.

    Args:
        root: repository root; empty — the layer this file lives in.

    Returns:
        str: lines of the form `path:number\ttext`.

    ⚠ The volume is hundreds of kilobytes: it will not fit a prompt whole — cut it
    into parts (`split`, `head`) or narrow the root.
    """
    base = Path(root) if root else TEXT_PROSE_ROOT
    lines = []
    for where, line, text in text_prose_rows(base):
        for piece in text.splitlines():
            if piece.strip():
                lines.append(f'{where}:{line}\t{piece.strip()}')
    return '\n'.join(lines)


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
    for match in TEXT_PROSE_JS_BLOCK.finditer(source):
        start = source.count('\n', 0, match.start()) + 1
        # JSDoc lines live with a "star" gutter — we strip it line by line,
        # and set the real number, not the start of the whole block.
        for offset, row in enumerate(match.group()[2:-2].splitlines()):
            row = row.strip().lstrip('*').strip()
            if row:
                out.append((where, start + offset, _clean(row)))
    text = TEXT_PROSE_JS_BLOCK.sub(lambda m: '\n' * m.group().count('\n'), source)
    for number, line in enumerate(text.splitlines(), 1):
        match = TEXT_PROSE_JS_LINE.search(line)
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
    text = TEXT_PROSE_FENCE.sub(' ', text)
    text = TEXT_PROSE_INLINE.sub(' ', text)
    return TEXT_PROSE_URL.sub(' ', text)
