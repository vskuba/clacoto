"""A "did you mean" hint for CLIs: an argparse subclass where a typo in a subcommand or
argument name stops being a dead end.

Search: did you mean hint for argparse, invalid choice closest subcommand, unrecognized arguments typo, underscore instead of dash in a command name, ToolArgumentParser.
Documentation: cli_argparse

Argparse answers a wrong name dryly: `invalid choice: 'issue_text' (choose from issue,
issue-text, …)` or `unrecognized arguments: --slgu`. The `issue-text` hint does not follow from
that text: nobody scans the choices list by eye, and the caller re-runs the command at random.
The subclass fixes this on the spot:

* an unambiguous name variant where `_` stands for `-` (or the other way round) is accepted as
  is: `issue_text` is run as `issue-text`, without a refusal;
* if it is not an unambiguous variant — `did you mean: <closest>` is appended to the usual
  message via difflib, where `_` and `-` are equal;
* subcommands get the same by inheritance: argparse substitutes `parser_class=type(self)`
  into `add_subparsers` itself.

    from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

    parser = ToolArgumentParser(description='Jira Cloud: issue, search, comment.')
    sub = parser.add_subparsers(dest='cmd', required=True)

⚠ Auto-accepting a variant touches only the position where a subcommand (or a positional
`choices`) is expected, and only when the variant is one: user values — a JQL, a comment text,
a path — are never rewritten. An option value (`--root dev_box`) is skipped during the scan as
a value, not as a candidate.
"""
import argparse
import difflib
import re
import sys

__all__ = ['ToolArgumentParser', 'cli_argparse_closest']

_CLI_ARGPARSE_CHOICE_RE = re.compile(r"invalid choice: (?P<value>'[^']*'|\"[^\"]*\"|\S+)")
_CLI_ARGPARSE_UNRECOGNIZED_RE = re.compile(r"unrecognized arguments: (?P<rest>.+)")
_CLI_ARGPARSE_CUTOFF = 0.6


def cli_argparse_closest(name: str, candidates: list) -> list:
    """Closest names to a typo; `_` and `-` are equal, an empty list — if nothing is close.

    Search: closest names to a typo, did you mean candidates, nearest command name by difflib.
    """
    want = _flat(name)
    scored = []
    for cand in candidates:
        cand = str(cand)
        if cand == name:
            continue
        score = difflib.SequenceMatcher(None, want, _flat(cand)).ratio()
        if score >= _CLI_ARGPARSE_CUTOFF:
            scored.append((score, cand))
    scored.sort(key=lambda p: (-p[0], p[1]))
    return [cand for _, cand in scored[:3]]


class ToolArgumentParser(argparse.ArgumentParser):
    """Argparse parser with a `did you mean` hint and auto-acceptance of `_`/`-` name variants."""

    def parse_known_args(self, args=None, namespace=None):
        argv = list(sys.argv[1:] if args is None else args)
        return super().parse_known_args(self._cli_accept_variants(argv), namespace)

    def error(self, message):
        hint = self._cli_hint(message)
        if hint:
            message = f'{message} — did you mean: {hint}?'
        super().error(message)

    # ── implementation details ──

    def _cli_accept_variants(self, argv: list) -> list:
        """The first name in a command position matching a known one with `_`≡`-` — is fixed."""
        names = self._cli_command_names()
        if not names:
            return argv
        offset = self._cli_command_offset()
        if offset is None:
            return argv
        flat = {}
        for name in names:
            flat.setdefault(_flat(name), set()).add(name)
        fixed, i, leading = list(argv), 0, offset
        while i < len(fixed):
            tok = fixed[i]
            if tok.startswith('-') and tok != '-':
                # a known option's value standing as the next token is not a candidate
                opt, sep, _ = tok.partition('=')
                nxt = fixed[i + 1] if i + 1 < len(fixed) else None
                skip = (not sep and self._cli_option_takes_value(opt)
                        and nxt is not None and not nxt.startswith('-'))
                i += 2 if skip else 1
                continue
            if leading:
                leading -= 1
                i += 1
                continue
            if tok in names:
                break  # the command is in place: we do not rewrite deeper in this scan
            hits = flat.get(_flat(tok))
            if hits and len(hits) == 1:
                repl = next(iter(hits))
                fixed[i] = repl
                self._print_message(f"{self.prog}: {tok} → {repl} ('_' and '-' are equal)\n",
                                    sys.stderr)
                break
            i += 1
        return fixed

    def _cli_command_offset(self) -> int | None:
        """Positional slots before the first subcommand or positional-choices action."""
        slots = 0
        for action in self._actions:
            if isinstance(action, argparse._SubParsersAction) or (
                    not action.option_strings and action.choices):
                return slots
            if action.option_strings:
                continue
            if action.nargs is None:
                slots += 1
            elif isinstance(action.nargs, int):
                slots += action.nargs
            else:
                return None
        return None

    def _cli_hint(self, message: str) -> str:
        """Appendix to the error text: closest names to the typo, or '' if nothing is close."""
        m = _CLI_ARGPARSE_CHOICE_RE.search(message)
        if m:
            bad = m.group('value').strip('\'"')
            near = cli_argparse_closest(bad, self._cli_command_names()) or \
                cli_argparse_closest(bad, self._cli_value_names())
            return ' / '.join(near[:2])
        m = _CLI_ARGPARSE_UNRECOGNIZED_RE.search(message)
        if m:
            options, commands = self._cli_option_names(), self._cli_command_names()
            near = []
            for tok in m.group('rest').split():
                pool = options if tok.startswith('-') else commands
                near += cli_argparse_closest(tok, pool)[:1]
            return ' / '.join(dict.fromkeys(near[:4]))
        return ''

    def _cli_command_names(self) -> list:
        """Subcommand names and positional-argument choices of this parser."""
        names = []
        for action in self._actions:
            if isinstance(action, argparse._SubParsersAction):
                names += list(action.choices)
            elif action.choices and not action.option_strings:
                names += [str(c) for c in action.choices]
        return names

    def _cli_value_names(self) -> list:
        """Choices values in general, including option choices — a second pool for the hint."""
        names = []
        for action in self._actions:
            if action.choices:
                names += [str(c) for c in action.choices]
        return names

    def _cli_option_names(self) -> list:
        """Option strings of this parser and all sub-parsers: unrecognized is treated inside the
        subcommand too. `-h`/`--help` do not enter the hint: offering them is noise for any typo."""
        opts = []
        for action in self._actions:
            opts += [s for s in action.option_strings if s not in ('-h', '--help')]
            if isinstance(action, argparse._SubParsersAction):
                for sub in action.choices.values():
                    if hasattr(sub, '_cli_option_names'):
                        opts += sub._cli_option_names()
        return opts

    def _cli_option_takes_value(self, option: str) -> bool:
        """An option followed by exactly one value (store/cint-type): skip it, do not scan it."""
        action = self._option_string_actions.get(option)
        return action is not None and action.nargs in (None, 1, argparse.PARSER)


def _flat(name) -> str:
    """Name in comparison form: `_` and `-` are equal."""
    return str(name).replace('_', '-')


if __name__ == '__main__':
    print(__doc__)
