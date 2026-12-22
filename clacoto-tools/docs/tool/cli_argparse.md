# CLI argparse — a "did you mean" hint instead of argparse's dry refusals

> A parser subclass that accepts an unambiguous `_`/`-` name variant and appends a nearest-name hint to refusals.

Search: did you mean argument hint, underscore hyphen subcommand variant, argparse nearest choice, typo in cli option, tool argument parser

## 1. What it is for

`invalid choice: 'issue_text' (choose from issue, issue-text, ...)` and `unrecognized arguments:
--slgu` are dead ends for the caller: a list of choices is not scanned by eye, and the command is
restarted at random. `ToolArgumentParser` is a subclass of `argparse.ArgumentParser` that appends
`did you mean: <nearest>` by difflib on such refusals, and accepts an unambiguous name variant
where `_` stands instead of `-` (and the reverse): `issue_text` runs as `issue-text`.

## 2. How to call

```python
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

parser = ToolArgumentParser(description='...')   # instead of argparse.ArgumentParser
sub = parser.add_subparsers(dest='cmd')          # children inherit the hint
```

There is no standalone CLI. Replace the root parser's class; the same arguments are parsed by the
same argparse, only the refusal texts and the silent fixing of a `_`/`-` variant change.

## 3. How it connects

One replacement of the root parser's class. Nothing more needs changing. For a project whose
parser is assembled elsewhere, substitute the class there. Use `clacoto_tools.cli_.cli_argparse`;
`tool_.tool_cli` is not an importable alias.

## 4. What exactly is fixed

| argparse refusal | What the subclass does |
|------------------|------------------------|
| `invalid choice: 'issue_text'` with the single variant `issue-text` | takes it silently, a note in stderr (`issue_text → issue-text`) |
| `invalid choice: 'issue_textx'` | the usual refusal (code 2) plus `did you mean: issue-text` |
| `unrecognized arguments: --jsonn` | a hint over the option lines, including subcommands' options |
| a token unlike anything (`x`) | no invented hint; the usual refusal |
| the variant is ambiguous (`a-b_c` and `a_b-c` both exist) | does not take, lists both in the hint |

This set closes the parsing of tool-run refusals such as `issue_text` versus `issue-text`,
`payment_gateway` versus `payment-gateway`, and `job_log` versus `job-log`.

## 5. Pitfalls

- The auto-taking touches only the subcommand's position (or a positional with `choices`) and
  only when the variant is unique. Option values (`--root dev_box`) and user positional values
  (a JQL, a comment, a path) are never rewritten.
- The hint is difflib's nearest, not "what you meant". A garbage token has no hint, and that is
  right. The decision to restart still belongs to the caller.
- A new CLI with subparsers should use the class from the start. Retrofitting only the root
  parser misses subparsers that build their own parser.

## 6. Where it already stands

In clacoto the class stands in these CLIs with subparsers, and in `circleci_` (for those without
subcommands, at least the `unrecognized arguments` over flags is fixed): `jira_api`, `circleci_*`,
`confluence_`, `browser`, `pdf_`, `video`, `tiktok`, `whatsapp`, `telegram_stars`,
`docker_compose_ops`, `mysql_schema`, `web_fill`, `opensearch_`, `image_manifest`,
`text_grammar`, `translate_*`, `docx_`, `github_`, and `sentry_`. (`font_` graduated to
clacoto-patterns and is no longer in this layer.) A new CLI with subcommands is written on it
right away.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          89d6fc26
cli_argparse  1c0a4766  unverified
-->
