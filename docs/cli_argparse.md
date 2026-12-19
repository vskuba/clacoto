# CLI argparse — a "did you mean" hint instead of argparse's dry refusals

> `invalid choice: 'issue_text' (choose from issue, issue-text, …)` and
> `unrecognized arguments: --slgu` — a dead end for the caller: a list of choices is not
> scanned by eye, and the command is restarted at random. `ToolArgumentParser` is a subclass
> of `argparse.ArgumentParser` that on such refusals appends `did you mean:
> <nearest>` by difflib, and takes unambiguously a name variant where `_` stands instead of `-`
> (and the reverse) itself: `issue_text` runs as `issue-text`.
> The tool is `.clacoto/core/src/clacoto/cli_/cli_argparse.py`.

## 1. How it connects

One replacement of the root parser's class:

```python
from clacoto.cli_.cli_argparse import ToolArgumentParser

parser = ToolArgumentParser(description='…')       # instead of argparse.ArgumentParser
sub = parser.add_subparsers(dest='cmd')            # children inherit the hint themselves
```

The old address `tool_.tool_cli` is a deprecated re-export alias of the new module:
it still imports, but new code names `clacoto.cli_.cli_argparse` right away.

Nothing more needs changing: the same arguments are parsed by the same argparse,
only the refusal's texts and the silent fixing of a `_`/`-` variant change. For foreign
projects (acme-service-ai and others with a `clacoto` submodule) — the same import
line; if your own parser is assembled not in this module, substitute the class there.

## 2. What exactly is fixed

| The argparse refusal | What the subclass does |
|---|---|
| `invalid choice: 'issue_text'` with the single variant `issue-text` | takes it silently, a mark in stderr `issue_text → issue-text` |
| `invalid choice: 'issue_textx'` | the usual refusal (code 2) + `did you mean: issue-text` |
| `unrecognized arguments: --jsonn` | a hint over the option lines, including the subcommands' options |
| a token unlike anything (`x`) | no invented hint — the usual refusal |
| the variant is ambiguous (`a-b_c` and `a_b-c` both exist) | does not take, lists both in the hint |

Exactly this set closes the parsing of tool-run refusals: the `issue_text` vs
`issue-text`, `payment_gateway` vs `payment-gateway`, `job_log` vs `job-log` typos.

## 3. Pitfalls

⚠ The auto-taking touches **only the subcommand's position** (or a positional `choices`) and
only when the variant is one: options' values (`--root dev_box`) and user's
positional values — a JQL, a comment's text, a path — are never rewritten.

⚠ The hint is a difflibb's nearest, not "what you meant": a garbage token has
no hint, and this is right. The decision on restarting still belongs to the caller.

## 4. Where it already stands

In clacoto the class stands in all CLIs with subparsers and in circleci_ (for those without
subcommands, at least the `unrecognized arguments` over flags is fixed): `src/clacoto/jira_/jira_api.py`,
`circleci_*`, `confluence_`, `browser`, `pdf_`, `video`, `tiktok`,
`whatsapp`, `telegram_stars`, `docker_compose_ops`, `mysql_schema`, `web_fill`,
`opensearch_`, `image_manifest`, `text_grammar`, `translate_*`, `docx_`, `github_`, `sentry_`
(`font_` graduated to clacoto-patterns and is no longer in this layer).
A new CLI with subcommands is written on it right away.
