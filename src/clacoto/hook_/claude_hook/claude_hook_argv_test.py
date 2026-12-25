"""
Tests of the shared argv reading (`claude_hook_argv`).

The gates that stand on `Bash` all ask the same two questions of a command text: does it carry a
run at all (a heredoc body is data, not a command), and which word of a segment is the program.
Checked: the text cuts into segments on the shell separators — honoring quotes, so a `;` inside a
`-c` payload stays inside the payload; the words keep quoted spaces together; the program word
skips options, redirections, assignments, and translucent launchers and returns the first real
word, a full path included; the shells, the interpreters and the `-c` texts of a segment answer
what they are, without judging anything.
"""
import pytest

from clacoto.hook_.claude_hook import claude_hook_argv as argv
from clacoto.hook_.claude_hook.claude_hook_argv import (claude_hook_argv_c_texts, claude_hook_argv_is_interpreter,
                                          claude_hook_argv_is_shell, claude_hook_argv_program,
                                          claude_hook_argv_split, claude_hook_argv_words)


class TestTheSegments:
    @pytest.mark.parametrize('command, expected', [
        ('ls', ['ls']),
        ('ls -q; pwd', ['ls -q', ' pwd']),
        ('a && b || c | d & e\ne', ['a ', ' b ', ' c ', ' d ', ' e', 'e']),
        ('bash -c "ls; rm -rf /tmp/*"', ['bash -c "ls; rm -rf /tmp/*"']),
        ("sh -c 'make; pytest'", ["sh -c 'make; pytest'"]),
        ('cat <<EOF\nrm -rf /tmp/*\nEOF echo done', ['cat   echo done']),
        ('', []),
    ])
    def test_the_text_cuts_into_segments(self, command, expected):
        assert claude_hook_argv_split(command) == expected

    def test_a_separator_inside_quotes_is_not_a_separator(self):
        """The `;` of a quoted `-c` payload must reach the words of its segment whole."""
        assert claude_hook_argv_split('bash -c "echo a; rm -rf /tmp/x"') == \
            ['bash -c "echo a; rm -rf /tmp/x"']


class TestTheWords:
    @pytest.mark.parametrize('segment, expected', [
        ('ls -q', ['ls', '-q']),
        ('rm -rf "a b" c', ['rm', '-rf', 'a b', 'c']),
        ('echo \\"pytest\\"', ['echo', '"pytest"']),
        ("git commit -m 'fix: a; b'", ['git', 'commit', '-m', 'fix: a; b']),
        ('FOO=1 pytest 2>log', ['FOO=1', 'pytest', '2>log']),
    ])
    def test_quotes_keep_words_whole(self, segment, expected):
        assert claude_hook_argv_words(segment) == expected


class TestTheProgram:
    @pytest.mark.parametrize('segment, expected', [
        ('pytest src/', 'pytest'),
        ('FOO=1 pytest src/', 'pytest'),
        ('sudo rm -rf x', 'rm'),
        ('/usr/local/bin/python -m pytest', '/usr/local/bin/python'),
        ('2>err ls', 'ls'),
        ('-x flag first', 'flag'),
        ('systemd-run -q python -m pytest', 'python'),
        ('', ''),
    ])
    def test_the_program_word(self, segment, expected):
        assert claude_hook_argv_program(claude_hook_argv_words(segment)) == expected

    def test_the_program_word_of_a_list(self):
        assert claude_hook_argv_program(['FOO=1', '-q', 'bash', '-c', 'ls']) == 'bash'


class TestTheShapes:
    @pytest.mark.parametrize('base', ['bash', 'sh', '/bin/zsh', 'ksh'])
    def test_shells(self, base):
        assert claude_hook_argv_is_shell(base), base

    @pytest.mark.parametrize('base', ['python', 'python3.12', 'pypy3'])
    def test_interpreters(self, base):
        assert claude_hook_argv_is_interpreter(base), base

    @pytest.mark.parametrize('base', ['pytest', 'rm', 'pythonic', 'mybash'])
    def test_nothing_else(self, base):
        assert not claude_hook_argv_is_shell(base), base
        assert not claude_hook_argv_is_interpreter(base), base

    def test_the_c_texts_of_a_segment(self):
        assert claude_hook_argv_c_texts(claude_hook_argv_words('bash -c "pytest -q"')) == \
            ['pytest -q']
        assert claude_hook_argv_c_texts(claude_hook_argv_words('bash -lc "pytest -q"')) == \
            ['pytest -q']
        assert claude_hook_argv_c_texts(claude_hook_argv_words('python --cache x')) == []
