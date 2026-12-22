"""
How to read a command as argv: segments, words with quotes honoured, the program word — one place for every gate.

Gates that stand on `Bash` judge the command by its text, and the first question is the same for
all of them: which word in the text is the program, and which words are its arguments. The second
question is whether the text carries a run at all: a heredoc body is data, not a command. This
module answers both and judges nothing: what to make of a `pytest` or an `rm` standing as the
program word is each gate's own business.

## The text to words

    heredoc bodies cut        — `cat <<'EOF' ... EOF` is data, not a command
    split on shell separators — segments on `;`, `&&`, `||`, `|`, `&`, newlines, honoring quotes
    tokenize with quotes      — `'a b'` is one word `a b`; a quote escape `\"x\"` is one word `x`

Each segment judges for itself: a command that mentions a program in one segment and runs it in
another is a run.

## Which word is the program

The first word that is neither an option (`-x`, `--flag`), nor a redirection (`>`, `<`, an fd digit
glued to one), nor an assignment (`NAME=value`), nor a translucent launcher (`sudo`, `env`,
`systemd-run`, … — the program they run stands after them). The program word is returned as it
stands, a full path included; a gate compares the name with `word.rsplit('/', 1)[-1]`.

⚠ What this module does not do: expand variables or globs. To most gates it is enough that a name
*stands* in an argv word. A gate that matches paths has to expand — it does it itself, like
`claude_hook_gate_shared_tmp`, which reads `$TMPDIR` and `~` because a delete is dangerous by
*where* its target lies, not by how the target is spelled.

Search: command argv words segments program, shell separators tokenize quotes, gate parse command text
Documentation: claude_hook_plumbing
"""
import re

# Translucent launchers: the program they run stands after them, with its own options and settings
# between — `systemd-run -q -p MemoryMax=3G python -m pytest` has `python` as its program.
CLAUDE_HOOK_ARGV_LAUNCHERS = frozenset({
    'command', 'doas', 'env', 'exec', 'nice', 'nohup', 'pkexec', 'sudo', 'stdbuf', 'systemd-run',
    'time', 'timeout', 'watch', 'xargs'})

# Shells that take a command text with `-c` (or a short cluster ending in `c`: `-lc`, `-ec`).
CLAUDE_HOOK_ARGV_SHELLS = frozenset({'bash', 'csh', 'dash', 'fish', 'ksh', 'sh', 'tcsh', 'zsh'})

# An interpreter program that can carry `-m <module>` or `-c <code>`: `python`, `python3.12`, `pypy3`, …
CLAUDE_HOOK_ARGV_INTERPRETER_RE = re.compile(r'^(?:python|pypy)[\d.]*$', re.IGNORECASE)

# A leading assignment (`FOO=1`, a gate's valve, a systemd-run `-p` property): a setting, never a program.
CLAUDE_HOOK_ARGV_ASSIGN_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')

# A heredoc — `<<TAG`, `<<'TAG'`, `<<"TAG"`, `<<-TAG`: the body up to the terminator line is data,
# not a command, and is cut out before the segments are read.
CLAUDE_HOOK_ARGV_HEREDOC_RE = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[\s\S]*?\n[ \t]*\1(?![\w-])")


def claude_hook_argv_split(text) -> list:
    """The command's segments: heredoc bodies cut out, the text split on the shell separators.

    ⚠ The split honors quotes: a `;` inside `"..."` is part of the quoted text — the `-c` payload
    of a shell or an interpreter must reach the words of its segment whole, to be read from there.

    Search: split command into segments, heredoc bodies cut command separators
    """
    text = CLAUDE_HOOK_ARGV_HEREDOC_RE.sub(' ', str(text or ''))
    out = []
    buf = []
    quote = ''
    i = 0

    while i < len(text):
        char = text[i]

        if quote:
            buf.append(char)
            if char == '\\' and quote == '"' and i + 1 < len(text):
                buf.append(text[i + 1])
                i += 1
            elif char == quote:
                quote = ''
        elif char in ('"', "'"):
            quote = char
            buf.append(char)
        elif char == '\\' and i + 1 < len(text):
            buf.append(text[i:i + 2])
            i += 1
        elif char in ';|&\n':
            if buf:
                out.append(''.join(buf))
                buf = []
            while i < len(text) and text[i] in ';|&\n':
                i += 1
            continue
        else:
            buf.append(char)
        i += 1

    if buf:
        out.append(''.join(buf))

    return [one for one in out if one]


def claude_hook_argv_words(segment) -> list:
    """The words of a segment with quotes honoured: `'a b'` is one word `a b`, `\"pytest\"` is one word `pytest`.

    Search: tokenize segment words quotes honoured, argv words shell quoting
    """
    words = []
    buf = []
    quote = ''
    i = 0

    while i < len(segment):
        char = segment[i]
        if quote:
            if char == quote:
                quote = ''
            elif quote == '"' and char == '\\' and i + 1 < len(segment):
                buf.append(segment[i + 1])
                i += 1
            else:
                buf.append(char)
        elif char in ('"', "'"):
            quote = char
        elif char == '\\' and i + 1 < len(segment):
            buf.append(segment[i + 1])
            i += 1
        elif char.isspace():
            if buf:
                words.append(''.join(buf))
                buf = []
        else:
            buf.append(char)
        i += 1

    if buf:
        words.append(''.join(buf))
    return words


def claude_hook_argv_program(words) -> str:
    """The program word of a segment: the first word that is not an option, an assignment, a redirection, or a launcher.

    Search: program word of a command segment, first non option non launcher word
    """
    for word in words:
        if not word:
            continue
        if word.startswith('-') or word[0] in '<>' or word[0].isdigit():
            continue
        if CLAUDE_HOOK_ARGV_ASSIGN_RE.match(word):
            continue
        if word.rsplit('/', 1)[-1] in CLAUDE_HOOK_ARGV_LAUNCHERS:
            continue
        return word
    return ''


def claude_hook_argv_is_shell(words_or_base) -> bool:
    """Whether the program word names a shell that takes a command text with `-c`.

    Search: is this program a shell, shell command text dash c
    """
    base = (claude_hook_argv_program(words_or_base) if isinstance(words_or_base, (list, tuple))
            else str(words_or_base).rsplit('/', 1)[-1])
    return base in CLAUDE_HOOK_ARGV_SHELLS


def claude_hook_argv_is_interpreter(base) -> bool:
    """Whether the program word names a python-like interpreter (`python`, `python3.12`, `pypy3`, …).

    Search: is this program a python interpreter, python pypy program word
    """
    return bool(CLAUDE_HOOK_ARGV_INTERPRETER_RE.match(str(base).rsplit('/', 1)[-1]))


def claude_hook_argv_c_texts(words) -> list:
    """The command texts a segment hands over `-c`: the word after `-c` or after a cluster ending in `c`.

    The cluster rule is the shell's: `-lc`, `-ec` carry the text too. A long option ending in `c`
    (`--cache`) is kept out of the match — the cluster form is short (`-lc`), a double dash never is.

    Search: dash c command text of a segment, shell -c payload words
    """
    return [words[i + 1] for i, one in enumerate(words)
            if i + 1 < len(words)
            and (one == '-c' or (one.startswith('-') and not one.startswith('--')
                                and len(one) > 2 and one.endswith('c')))]


if __name__ == '__main__':
    import json                                               # noqa: E402 — stdlib, the demo pipe
    import sys                                                # noqa: E402

    for line in sys.stdin:
        text = (json.loads(line).get('tool_input') or {}).get('command') or line
        print([[claude_hook_argv_program(claude_hook_argv_words(one))] + claude_hook_argv_words(one)
               for one in claude_hook_argv_split(text)])
