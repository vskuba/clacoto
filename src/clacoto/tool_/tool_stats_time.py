"""Where the time of Claude Code sessions goes: the Time section of the stats report.

Search: session time by category, tool call duration from the transcript, human wait between turns,
model thinking time, where the time goes donut, longest operations, time by hour of day.
Documentation: tool_stats_sections

The transcripts (`~/.claude/projects/<slug>/<sessionId>.jsonl`, the same tree `tool_stats_tokens`
reads through `claude_session_transcript_index`) carry the clock of the work: every `tool_use` block
on an assistant row is answered by a `tool_result` block on a later user row, and the timestamps of
the two rows bound the call. Everything between two consecutive rows is a GAP, and a gap has an
owner too: the model was thinking, a person was being waited for, a background job was still
running. This module turns those rows into one fixed, small set of TIME CATEGORIES and buckets the
seconds per day, per hour of day, per project and per operation.

    PYTHONPATH=. python -m clacoto.tool_.tool_stats_time [days]     # this machine's time split

## The categories

`TOOL_STATS_TIME_ORDER` is the fixed set; `TOOL_STATS_TIME_CATEGORIES` gives each one its reading
label and its palette kind. `model` and `human` are gaps; the rest are tool calls:

| Category | What lands here |
|----------|-----------------|
| `model`    | thinking and writing between results — a gap that ends at an assistant row |
| `human`    | human wait — a gap that ends at a real human prompt, counted up to the cap |
| `tests`    | the suite: pytest, `tests_.tests_sandbox`, phpunit/jest/go test — and the part of any other call that ran while a suite of the session did |
| `land`     | landing, integrate and deploy: `deploy_integrate` outside the test step, `deploy_*`/`release_*` scripts, `git push`/`merge`/`worktree`, `gh pr merge`, `gh run watch`, `circleci_*` |
| `subagent` | waiting on another agent: the `Agent`/`Task` tool, a configured subagent command, `job_output`, a session goal read; a waiter in the background, up to its notification |
| `poll`     | a bare wait the session stands in: `sleep`, an `until`/poll loop, `tail -f`, a `*watch*.sh` / `*wait*.py` script |
| `vcs`      | the rest of version control: `git status`/`diff`/`log`/`add`/`commit`/`fetch`, `gh pr view`, `gh auth` |
| `tools`    | a Clacoto tool run: `cct …`, `bin/app`, a `python -m <pkg>_…` module, db/logs/redis queries |
| `build`    | builds and installs: pip/uv/npm/composer install, docker build, make, cargo, tsc |
| `files`    | file reads and edits: Read/Write/Edit/Glob/Grep |
| `web`      | WebFetch/WebSearch, browser tools, a curl of an http URL |
| `shell`    | every other Bash call — plain shell work |
| `other`    | a tool the table says nothing about — the unknown, never dropped |

A gap that is nobody's work — a session left open past the human-wait cap, a hole in a resumed
session — is counted in `sec_wait` and stays OUT of the categories, so `sec_total` is the time the
session actually spent.

## The classifier is a data table

`TOOL_STATS_TIME_RULES` holds rows `(tool pattern, argument pattern, category)`, checked in order,
FIRST MATCH WINS, over the transcript's tool name and the head of the call's arguments (a Bash
command, a file path, a query — never a body). Nothing matched — `other`. A new shape of work is a
new ROW in this table, not a new branch of code: `tool_stats_time_classify` is the one function
that reads it, and `tool_stats_time_test.py` pins it on fixtures.

The Bash rows are searched over the CLASSIFY head (`tool_stats_time_cls_head`), not the 72-character
display head the ops table carries: the real work of a session command usually hides behind a
prefix — `cd /tmp/claude-1000/<project>/<session>/scratchpad && <subagent command> …`, `S=…; for i in
…; do gh run list …` — so the prefixes are stripped and a longer slice is searched, or 80 % of the
board launches, CI watches and test suites would read as anonymous `cd`/`S=` shell work.

## No second count of the same second (overlaps)

The report sums ONE timeline per session: the rows in timestamp order, and every second between two
consecutive rows is credited to exactly one category — never to a tool AND to the model.

* **Parallel tool calls** in one assistant row share the gap to their results: it is split evenly
  between them, so the sum of the parts is the wall time, not twice of it.
* **A background task** (`run_in_background`, a configured subagent wait, a subagent) is never counted for
  the whole time it was alive — only for the stretch the session actually waited on it: the gap that
  ends at its completion (the `tool_result`, or the `<task-notification>` row naming its
  `tool-use-id`). What the session did while it ran is credited to THAT work.
* **A session left open** stops the clock: a wait longer than `TOOL_STATS_TIME_WAIT_CAP` counts the
  cap and the rest is `sec_wait` — nobody's work. `sec_session` = counted + wait, so the honest
  wall span of a session is one subtraction away.
* **A subagent's own rows** (`isSidechain`) are skipped: the parent's wait on the `Agent` tool is
  the one segment that counts them.
* **Tests inside another call** — a landing, a wait for a background suite, a script — are tests:
  the journal's `tests.run` rows say when a suite of the session ran (`tool_stats_time_test_runs`),
  and that stretch moves from the call's category to `tests`. The sum of the categories stays the
  same. What the model or a person did meanwhile keeps its own category.
* Two sessions open at the same time each count their own clock — the KPI reads SESSION hours, not
  wall-clock hours.

## Privacy

No prompt text, no answer text, no command body, no file content. The op table carries a command
HEAD — the argument line cut at 72 characters — and with `show_queries` False even that reduces to
its top words. The cache stores categories, seconds, timestamps and that head only.
"""
import bisect
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from clacoto.claude_.session.claude_session_transcript import claude_session_transcript_index
from clacoto.clacoto.clacoto_retro import _clacoto_retro_channel_command_match
from clacoto.tool_.tool_stats_base import (TOOL_STATS_OTHER_BUCKET, _tool_stats_project_for_cwd,
                                           _tool_stats_slot, _tool_stats_top_words,
                                           tool_stats_base_day_key)

# The fixed category set. EVERY tuple the model carries is aligned to these positions: the day
# buckets, the hour buckets and the collector's cache all read `TOOL_STATS_TIME_ORDER.index(cat)`.
# `poll`, not `wait`, as an id: the bucket column `hr_wait` already belongs to the time nobody
# spent (a session left open past the cap), and every category takes its column as `hr_<id>`.
TOOL_STATS_TIME_ORDER = ('model', 'human', 'tests', 'land', 'subagent', 'poll', 'build', 'files',
                         'web', 'vcs', 'tools', 'shell', 'other')
# The reading label and the palette kind of each category (docs/tool/tool_report.md: a widget names a
# MEANING, the renderer picks the token) — one distinct kind per category for thirteen categories.
TOOL_STATS_TIME_CATEGORIES = {
    'model': {'label': 'Model: thinking, writing', 'kind': 'neutral'},
    'human': {'label': 'Human wait', 'kind': 'neutral2'},
    'tests': {'label': 'Tests', 'kind': 'warning'},
    'land': {'label': 'Landing / integrate', 'kind': 'success'},
    'subagent': {'label': 'Subagents & background', 'kind': 'neutral4'},
    'build': {'label': 'Builds / installs', 'kind': 'neutral3'},
    # thirteen categories outlast the nine semantic kinds: the tail rides the categorical ramp of
    # the page (`cat7`…`cat13`), one slot each, so no two slices of the donut share a colour
    'poll': {'label': 'Pauses', 'kind': 'cat11'},
    'vcs': {'label': 'Git / GitHub', 'kind': 'cat12'},
    'tools': {'label': 'Clacoto tools', 'kind': 'cat13'},
    'files': {'label': 'File reads / edits', 'kind': 'cat7'},
    'web': {'label': 'Web', 'kind': 'cat8'},
    'shell': {'label': 'Other shell', 'kind': 'cat9'},
    'other': {'label': 'Other / unknown', 'kind': 'cat10'},
}
# One row of the widget spec per category, generated from the table above: a new category is a new
# row in `TOOL_STATS_TIME_ORDER` and appears in the donut, the day chart and the hour profile with
# no page code (the base names the metric, the label and the palette kind — nothing else).
TOOL_STATS_TIME_SERIES = tuple({'label': TOOL_STATS_TIME_CATEGORIES[c]['label'],
                                'metric': 'hr_' + c,
                                'kind': TOOL_STATS_TIME_CATEGORIES[c]['kind']}
                               for c in TOOL_STATS_TIME_ORDER)
# The hour profile's category list (the same rows, no metric — the item map carries the columns).
TOOL_STATS_TIME_CATS = tuple({'label': TOOL_STATS_TIME_CATEGORIES[c]['label'],
                              'kind': TOOL_STATS_TIME_CATEGORIES[c]['kind']}
                             for c in TOOL_STATS_TIME_ORDER)
# The one extra column every bucket row carries after the categories: the session's own wait
# (counted) and the time nobody spent (uncounted). Row = categories + [counted, waited].
TOOL_STATS_TIME_COLS = len(TOOL_STATS_TIME_ORDER) + 2
TOOL_STATS_TIME_SPAN = len(TOOL_STATS_TIME_ORDER)       # the counted seconds
TOOL_STATS_TIME_IDLE = len(TOOL_STATS_TIME_ORDER) + 1   # the seconds past the cap

# The argument pattern that stands for the user's configured subagent channels: a shell call
# whose command matches any `retro.channels` row is a SUBAGENT launch (the base names no system).
TOOL_STATS_TIME_CHANNEL_ARGS = '__clacoto_retro_channel__'

# The classifier: rows `(tool pattern, argument pattern, category)`, checked IN ORDER, first match
# wins. The tool pattern is a full match of the transcript's tool name, the argument pattern is
# searched over the CLASSIFY head of a Bash call (`tool_stats_time_cls_head`: prefix segments
# stripped, 400 characters) and over the plain head of every other tool. Empty — anything.
# Order is the reading: an install is a BUILD even when it names a test runner; a board line whose
# `--ask` text mentions pytest is a SUBAGENT launch (its prompt is prose), so the board row stands
# before the test rows; a `deploy_integrate` that runs pytest inline is TEST work, because the test
# rows stand before the land rows; a backgrounded pytest is `tests`, not `subagent`. The catch-all
# `other` stands last. The rows are a data table: the split of the donut IS this text.
TOOL_STATS_TIME_RULES = (
    ('Read|Write|Edit|MultiEdit|NotebookEdit|Glob|Grep', '', 'files'),
    # installs first: `uv pip install pytest` is a BUILD even though it names a test runner.
    # `make` counts only at a segment start — over a long classify head a prose "make sure" must
    # not turn a board launch into a build.
    ('Bash|bash', r'\b(?:pip|pip3|uv pip|poetry)\b[^\n]*\binstall\b|\bnpm (?:ci|install)\b'
                  r'|\b(?:pnpm|yarn) install\b|\bcomposer (?:install|update)\b'
                  r'|\bdocker (?:build|compose (?:up|build))\b|(?:^|&&|\|\||;)\s*make\b'
                  r'|\bcargo (?:build|install)\b|\btsc\b|\bsetup\.py\b|\bbuild\.py\b', 'build'),
    ('WebFetch|WebSearch', '', 'web'),
    ('Task|Agent', '', 'subagent'),
    ('AskUserQuestion', '', 'human'),
    # configured channels and background jobs first of all command rows: a launch line carries
    # a whole task brief in `--ask`, and that prose must not be mistaken for the work of the line
    ('Bash|bash', TOOL_STATS_TIME_CHANNEL_ARGS, 'subagent'),
    ('Bash|bash', r'\bjob_output\b|\bjob (?:output|kill)\b|claude_session_goal', 'subagent'),
    ('Bash|bash', r'(?:^|[\s;&(])(?:\S*/)?pytest\b|tests_\.tests_sandbox|clacoto\.tests_'
                  r'|\bpytest_sandbox\b|-m\s+unittest\b', 'tests'),
    ('Bash|bash', r'\bphpunit\b|\bpest\b|artisan test|\bgo test\b|\bjest\b'
                  r'|\bnpm (?:run )?test\b|\bpnpm (?:run )?test\b|\byarn test\b|\bmake test\b', 'tests'),
    ('Bash|bash', r'deploy_integrate\b|\bcct (?:deploy|integrate)\b', 'land'),
    # land: the layer's deploy scripts, publishing git, the CI watchers — the trip to the default
    # branch. `deploy_` counts as a RUN module (`-m deploy_.deploy_precheck`, `deploy_.deploy_wait`),
    # not as a path read (`sed deploy_/deploy_wait.py` is still shell); `circleci` only as the tool
    # name, not as the word in a query text.
    ('Bash|bash', r'\bgit (?:push|merge|rebase|worktree|cherry-pick|tag)\b'
                  r'|\bgh pr (?:merge|create)\b|\bgh run (?:watch|list|view|cancel)\b'
                  r'|\bcircleci_(?:\.|[a-z])|\bcircleci\s'
                  r'|\bclacoto\.deploy_|\bdeploy_\.[a-z]|-m\s+deploy_[a-z]*\b', 'land'),
    ('Bash|bash', r'\brelease_prod\b|\brelease_\.|\bcct release_|\brelease_ land\b', 'land'),
    # vcs: the everyday git/gh the land rows did not claim — status, diff, log, add, commit, fetch
    ('Bash|bash', r'(?:^|[\s;&(|])(?:[^\s;&|]*/)?git\s+|\bgit -[cC]\b'
                  r'|\bgh\s+(?:pr|run|repo|release|auth|api|issue|status|search)\b', 'vcs'),
    # tools: the Clacoto layer runs — cct, the project runners, a `python -m <pkg>_.<tool>`, the db/log reach-outs
    ('Bash|bash', r'(?:^|[\s;&(|$])(?:[^\s;&|]*/)?cct\s+|bin/(?:app|project_ai|project_[a-z]+)\b'
                  r'|-m\s+[a-z][a-z0-9_]*_\.|\b(?:db|logs|jira|slack)_[a-z]'
                  r'|\b(?:mysql|psql|mongo|redis|journalctl)[\w-]*', 'tools'),
    # wait: the loops no other row claimed — a sleep, an until-poll, a tail of a growing log,
    # a scratchpad watcher script being RUN (`bash …/chatwatch.sh`); a *wait*.py merely named in
    # a `sed`/`cat` line is file work, not a wait
    ('Bash|bash', r'(?:^|[\s;&(])sleep\b|\buntil\b|tail\s+-[cf]\b|inotifywait'
                  r'|(?:^|[\s;&(])(?:bash|sh|python3?|time)\s+(?:[^\s;&|]*/)?[\w.-]*'
                  r'(?:watch|wait)[\w.-]*\.(?:sh|py)\b', 'poll'),
    ('Bash|bash', r'\b(?:curl|wget)\b[^\n]*https?://', 'web'),
    ('Bash|bash', '', 'shell'),
    ('mcp__.*browser.*|mcp__.*playwright.*', '', 'web'),
    ('', '', 'other'),
)
# The compiled view of the table (built once at import): (tool regex, argument regex, category).
_TIME_RULES_COMPILED = tuple(
    (re.compile(tool) if tool else None,
     TOOL_STATS_TIME_CHANNEL_ARGS if args == TOOL_STATS_TIME_CHANNEL_ARGS
     else (re.compile(args, re.I) if args else None), cat)
    for tool, args, cat in TOOL_STATS_TIME_RULES)

# A wait longer than this counts up to the cap; the rest is nobody's work (`hr_wait`). A session
# left open overnight is not a person being waited for.
TOOL_STATS_TIME_WAIT_CAP = 1800.0
# A single gap of the MODEL longer than this is a hole in a resumed session, not thinking.
TOOL_STATS_TIME_MODEL_CAP = 3600.0
# The argument head the op table shows (and the cache stores): one line, cut short.
TOOL_STATS_TIME_HEAD_LEN = 72
# The CLASSIFY head of a Bash call: longer than the display head and with the setup prefixes cut
# off, so the keyword rows reach the work a command actually does (`cd <scratchpad> && subagent command
# new …`, `S=…; timeout 900 bin/app …`). It is matched, never stored — the privacy line above the
# cache is the display head, not this one.
TOOL_STATS_TIME_CLS_HEAD_LEN = 400
# The setup segments cut before matching, in a loop until the line stops moving.
_TIME_CD_SEGMENT = re.compile(r'^(?:cd\s+(?:"[^"]*"|\'[^\']*\'|[^\s;&|]+)(?:\s+\d?>\S+)*'
                              r'\s*(?:&&|\|\||;)\s*)+')
_TIME_SETUP_SEGMENT = re.compile(r'^(?:(?:mkdir|touch|rm)\s+(?:-\S+\s+)*(?:"[^"]*"|\'[^\']*\'|'
                                 r'[^\s;&|]+)(?:\s+[^\s;&|]+)?\s*(?:&&|\|\||;)\s*)+')
_TIME_ENV_SEGMENT = re.compile(r'^(?:[A-Za-z_]\w*=(?:"[^"]*"|\'[^\']*\'|\$[({][^)}]*[)}]|'
                               r'[^\s;&|]*)(?:\s*[;&|]+\s*|\s+))+')
# The OUT hook exports the retro marker before the real command; `export` is setup too.
_TIME_EXPORT_SEGMENT = re.compile(r'^export\s+(?:[A-Za-z_]\w*(?:=(?:"[^"]*"|\'[^\']*\'|'
                                  r'\$[({][^)}]*[)}]|[^\s;&|]*))?\s*)+(?:[;&|]+\s*|\s+)')
_TIME_WRAP_SEGMENT = re.compile(r'^(?:time|timeout\s+\S+|nohup|nice|setsid|env|command)'
                                r'\s+(?:--?\S+\s+)*')
# The first words whose subcommand belongs in the group key of the top-N table.
_TIME_NORM_TWO = ('git', 'gh', 'cct', 'cargo', 'docker', 'npm', 'npx', 'uv',
                  'pip', 'pip3', 'poetry', 'kubectl', 'systemctl', 'service', 'composer', 'make')
# Ops kept per session in the cache — the page's table takes the longest of these over the window.
TOOL_STATS_TIME_OPS_PER_SESSION = 8
# Ops kept in the model per DAY (the top table is 10 rows; a quiet day's longest must survive
# beside a busy day's — one lifetime top list starves every period but the busiest).
TOOL_STATS_TIME_OPS_PER_DAY = 10
# The normalized command heads kept per session day and category (model 32): the top rows per
# day×project×category are 5, the cache keeps a small reserve so a later window can re-rank.
TOOL_STATS_TIME_HEADS_KEEP = 20
# The labelled bucket for a command whose first word is shell syntax, not an operation: `:`,
# `for`, `date`, a function definition, a variable expansion. Such a head says nothing about
# what the session did, so the Time operation head names the bucket rather than pretending
# a control token is the work.
TOOL_STATS_TIME_SHELL_TOKEN = 'shell token'
# The first words that are shell structure, setup or bare utilities: the bucket label above.
_TIME_SHELL_TOKENS = frozenset((
    ':', '.', '{', '}', '(', ')', '[', ']', '!', '&&', '||', ';', '|',
    'if', 'then', 'else', 'elif', 'fi', 'for', 'while', 'until', 'do', 'done',
    'case', 'esac', 'function', 'select', 'return', 'break', 'continue',
    'source', 'export', 'set', 'unset', 'shift', 'trap', 'eval', 'exec', 'exit',
    'local', 'readonly', 'declare', 'typeset', 'let', 'true', 'false',
    'date', 'echo', 'printf', 'test', 'cd', 'pwd', 'umask', 'ulimit',
))
_TIME_FUNCTION_DEF = re.compile(r'^[A-Za-z_][\w.-]*\(\)\{?')
_TIME_SHELL_EXPANSION = re.compile(r'^(?:\$|#\{|\$\()')
_TIME_ASSIGNMENT = re.compile(r'^[A-Za-z_]\w*=')
# A background loop ("watcher"): a session whose counted time is at least 6 h and whose polling
# share is at least 70 %. Its hours ride the `hr_loop`/`loops` metrics and stay out of the lead
# totals, the category ranking and the heat map (lead decision 20.12).
TOOL_STATS_TIME_WATCHER_MIN_H = 6.0
TOOL_STATS_TIME_WATCHER_SHARE = 0.7
# The parse cache: keyed per transcript by device/inode/mtime/size + the read offset, so an
# unchanged file is never parsed again and a grown one continues from the last byte (the pattern of
# `tool_stats_tokens`). It also holds the segment state (the open calls) of the tail of the file.
TOOL_STATS_TIME_CACHE = '~/.cache/clacoto/stats-time.json'
# The cache's own version: a rule or a shape change invalidates EVERY record (the classifier is code
# the cache remembers, so an edited table must force a re-parse — not a half-old model).
# 8: the "Other shell" slice split — the `poll`/`vcs`/`tools` categories joined the set, the Bash
#    rows are searched over the classify head (prefixes cut), and the land/board rows widened.
# 9: the project rule (model 22) — the cached `project` of a session is now the bucket the selector
#    lists: the layer and its plugins, the old-core projects, and 'Other' read as themselves before.
# 10: bug B1/B2 (model 32) — the session carries its cwd counts and a normalized-command head tally;
#     the project is re-resolved from the majority cwd on every read through the current bucket rule.
# 12: the rolling 24 h pass adds the hourly `profile`, `heads`, `ops`, `tool_durs` and the
#     watcher loop hours to each record, so a v11 record has no honest hourly side.
# 11: B4 — shell syntax (`:`, `for`, `date`, function definitions, variable expansions) is no longer
#     an operation head: the old cached tally is re-parsed into the labelled `shell token` bucket.
# 13: the record keeps the stretches of its tool calls (`spans`), so the test runs of the journal
#     find the landing or the wait they ran in, whichever of the two was written first.
TOOL_STATS_TIME_CACHE_V = 13
# The categories a running suite takes nothing from: tests already, and the two that are not calls.
TOOL_STATS_TIME_OWN = ('tests', 'model', 'human')
# A stretch shorter than this is not kept: a suite that hides in it changes no hour of the page.
TOOL_STATS_TIME_SPAN_MIN = 2.0

# The fields a call's head is read from, in the order that reads best.
_HEAD_FIELDS = ('command', 'description', 'file_path', 'path', 'pattern', 'query', 'url',
                'prompt', 'question', 'task', 'what')
# A `<task-notification>` row names the tool call whose job it closes.
_NOTIF_TOOL_ID = re.compile(r'<tool-use-id>\s*([A-Za-z0-9_.-]+)')


def tool_stats_time_cls_head(input_value, fallback: str = '') -> str:
    """The command the classifier reads: setup prefixes cut, the line collapsed, cut at 400.

    Search: classify head of a bash command, strip cd prefix, what did this compound command do.

    A session command names its real work AFTER its setup (`cd <scratchpad> && <subagent command> …`,
    `S=…; timeout 900 bin/app …`); the display head (72 characters) hides it. The result is a
    classifier input, not a page value — only the display head is cached, so nothing longer ships.
    Setup is cut before the cap: a long environment value (the retro contract is over a thousand
    characters) must not hide the real command behind the 800-character working window.
    """
    command = input_value.get('command') if isinstance(input_value, dict) else None
    if not isinstance(command, str) or not command.strip():
        return fallback
    text = ' '.join(command.split())
    for _ in range(8):                       # segments come in runs: cd A && B=1 && timeout 9 cmd
        before = text
        for pattern in (_TIME_CD_SEGMENT, _TIME_SETUP_SEGMENT, _TIME_ENV_SEGMENT,
                        _TIME_EXPORT_SEGMENT, _TIME_WRAP_SEGMENT):
            match = pattern.match(text)
            if match and match.end() < len(text):
                text = text[match.end():]
        if text == before:
            break
    return text[:TOOL_STATS_TIME_CLS_HEAD_LEN]


def tool_stats_time_norm_head(command: str) -> str:
    """The group key of a command for the top-N tables: setup prefixes off, first word(s) kept.

    Search: normalise bash command for grouping, first word of a command, git/gh subcommand key.

    `cd X && pytest -q …` → `pytest`; `git -c … commit -m …` → `git commit`; a configured
    subagent command keeps its first two words; a `.venv/bin/python -m tool_.tool_find` keeps its module. A leading `/` or a
    path is cut to its basename so the same tool groups together across repositories. A compound
    command whose first word is shell syntax, a function definition, a variable expansion or a
    bare utility (`:`, `for`, `date`, `set`, `$PY`, `run(){`) becomes the labelled
    `shell token` bucket — those words are structure, not an operation the owner can cut.
    """
    head = tool_stats_time_cls_head({'command': command})
    words = head.split(' ')
    if not words or not words[0]:
        return ''
    raw_first = words[0]
    first = raw_first.split('/')[-1] if '/' in raw_first else raw_first
    stripped = first.strip(';|&(){}<>')
    if (_TIME_FUNCTION_DEF.match(first) or _TIME_SHELL_EXPANSION.match(first)
            or _TIME_ASSIGNMENT.match(first) or not stripped
            or stripped in _TIME_SHELL_TOKENS or first in _TIME_SHELL_TOKENS):
        return TOOL_STATS_TIME_SHELL_TOKEN
    first = stripped
    keep = [first]
    if first in ('python', 'python3', 'node') and words[1:2] == ['-m'] and len(words) > 2:
        keep = [first, '-m', words[2].strip('"\'|;&')]
    elif first in _TIME_NORM_TWO and len(words) > 1:
        keep.append(words[1])
        if first == 'gh' and words[1] in ('pr', 'run', 'repo') and len(words) > 2:
            keep.append(words[2])
    elif len(words) > 1 and _clacoto_retro_channel_command_match(head):
        keep.append(words[1])
    elif first == 'bash' and words[1:2] in (['-c'], ['-lc']) and len(words) > 2:
        keep = [first, words[2].strip('"\'|;&')]
    return ' '.join(keep)


def tool_stats_time_classify(tool: str, args: str = '') -> str:
    """One transcript tool call → its time category. The rule table, first match wins.

    Search: classify tool call to time category, time rule table, is this command a test or a land.

    Args:
        tool: the tool name as the transcript writes it (`Bash`, `Read`, `mcp__…`).
        args: the head of the call's arguments (for a Bash call the CLASSIFY head — see
            `tool_stats_time_cls_head`; for every other tool the plain head) — never a body.

    Returns:
        str: one id of `TOOL_STATS_TIME_ORDER`.
    """
    tool = str(tool or '')
    args = str(args or '')
    for tool_re, arg_re, cat in _TIME_RULES_COMPILED:
        if tool_re and not tool_re.fullmatch(tool):
            continue
        if arg_re == TOOL_STATS_TIME_CHANNEL_ARGS:
            if _clacoto_retro_channel_command_match(args):
                return cat
            continue
        if arg_re and not arg_re.search(args):
            continue
        return cat
    return 'other'


def tool_stats_time_head(input_value) -> str:
    """The head of a call's arguments: the command/path/query on one line, cut at 72 characters.

    Search: command head of a tool call, argument summary for the ops table, truncate a bash command.
    """
    if not isinstance(input_value, dict):
        return ' '.join(str(input_value or '').split())[:TOOL_STATS_TIME_HEAD_LEN]
    for field in _HEAD_FIELDS:
        value = input_value.get(field)
        if isinstance(value, str) and value.strip():
            return ' '.join(value.split())[:TOOL_STATS_TIME_HEAD_LEN]
    return ''


def tool_stats_time_collect(since: float = 0.0, cache_path: str = '', project: str = '',
                           root: str = '', index: dict | None = None,
                           test_runs: dict | None = None) -> dict:
    """Parse the transcripts into per-session time buckets: `{sessionId: record}`.

    Search: collect session time buckets, parse transcripts time by category, time cache mtime size.

    One scan of the projects tree (`claude_session_transcript_index`); a file is re-parsed only when
    its device/inode/mtime/size moved, and then only from the cached offset. Failure-soft: an
    unreadable transcript is passed by, a broken line is skipped, the cache never breaks the report.

    Args:
        since: the window start (epoch seconds); 0 — everything the retention holds.
        cache_path: the cache file; empty — `~/.cache/clacoto/stats-time.json`.
        project: keep only this project's sessions (the resolved name, as the other sections use).
        root: the collection root for the cwd → project resolution.
        index: a ready `{sessionId: path}` map (tests); empty — the tree scan.
        test_runs: `{sessionId: [[start, end]]}` of `tool_stats_time_test_runs`; empty — the
            suites are counted only where the command itself is one.

    Returns:
        dict: `{sessionId: {'project', 'rows': {day: [sec per category, counted, waited]},
        'hours': {'YYYY-MM-DD HH': [the same columns]}, 'ops': [[start, seconds, cat index, head]],
        'first_t', 'last_t'}}`; no transcripts — an empty dict.
    """
    index = claude_session_transcript_index() if index is None else index
    if not index:
        return {}
    cache = _time_cache_load(cache_path)
    since_day = datetime.fromtimestamp(since).strftime('%Y-%m-%d') if since else ''
    out: dict = {}
    for sid, path in index.items():
        try:
            info = os.stat(path)
        except OSError:
            continue
        if since and info.st_mtime < since:
            continue
        state = cache.get(path) or {}
        settled = (state.get('v') == TOOL_STATS_TIME_CACHE_V
                   and state.get('dev') == info.st_dev and state.get('ino') == info.st_ino
                   and state.get('mtime') == info.st_mtime and state.get('size') == info.st_size
                   and isinstance(state.get('rows'), dict))
        if not settled:
            state = _time_read(path, state, info, root)
            cache[path] = state
        rows = {day: row for day, row in (state.get('rows') or {}).items()
                if not since_day or day >= since_day}
        if not rows:
            continue
        hours = {hour: row for hour, row in (state.get('hours') or {}).items()
                 if not since_day or hour[:10] >= since_day}
        if (test_runs or {}).get(sid):
            rows, hours = _time_tests_moved(rows, hours, state.get('spans') or [], test_runs[sid])
        ops = [op for op in (state.get('ops') or []) if not since or float(op[0]) >= since]
        # B2 (model 32): the cached project is never trusted as a label — re-resolve it from the
        # majority cwd through the CURRENT bucket rule on every read. A re-resolved value is
        # written back, so the next read is cheap and an old raw label never resurfaces.
        proj = _time_cached_project(state, root)
        if state.get('project') != proj:
            state = dict(state, project=proj)
            cache[path] = state
        if project and proj != project:
            continue
        out[sid] = {'project': proj, 'rows': rows, 'hours': hours, 'ops': ops,
                    'heads': {k: dict(v) for k, v in (state.get('heads') or {}).items()
                              if not since_day or k[:10] >= since_day},
                    'first_t': float(state.get('first_t') or 0.0),
                    'last_t': float(state.get('last_t') or 0.0)}
    live = set(index.values())
    cache = {path: state for path, state in cache.items() if path in live}
    _time_cache_save(cache, cache_path)
    return out


def tool_stats_time_buckets(sessions: dict, data: dict, items: dict,
                            show_queries: bool = True) -> None:
    """Fill the Time section's per-day×project buckets and the item metadata (in place).

    Search: time section buckets, per day seconds by category, hour of day buckets, longest ops,
    command heads, background loop sessions.

    The day buckets carry additive HOURS (`hr_<category>`, plus `hr_total`, `hr_active` —
    the counted time without the human wait — and `hr_wait`), so the per-day chart and the hbars
    read in the unit the page is about; the interval switch and the project filter sum them
    exactly as the layout's `aggregate` does. The item maps keep their column meaning across days:
    `profile` is hour-of-day → the HOURS of each category by the positions of
    `TOOL_STATS_TIME_ORDER` (the shape the 24h window reads), `ops` is one operation → its seconds,
    `heads` is one `category|normalized command head` → its summed seconds (top five per
    day×project×category), `loops` is one watcher session → its hours. The static metadata (when,
    which project, which category, the command head) rides in `items`. `tool_durs` carries the
    measured land and test op seconds, so the median land time is a duration quantile exactly like
    the Tools page's median run time.

    A watcher (background loop) session — at least 6 h counted and at least 70 % polling — is
    kept OUT of the lead totals, the profile, the ops and the heads; its hours land in the
    `hr_loop` and `loops` day metrics and its session row in the `loops` item map (lead decision
    20.12). The lead view then ranks real work, and the loop still shows what it costs.
    """
    longest = _time_longest(sessions)
    metas = items.setdefault('ops', {})
    heads_meta = items.setdefault('heads', {})
    loops_meta = items.setdefault('loops_map', {})
    poll_i = TOOL_STATS_TIME_ORDER.index('poll')
    human_i = TOOL_STATS_TIME_ORDER.index('human')

    def _is_watcher(info: dict) -> bool:
        counted = poll = 0.0
        for row in (info.get('rows') or {}).values():
            counted += float(row[TOOL_STATS_TIME_SPAN] or 0)
            poll += float(row[poll_i] or 0)
        return (counted >= TOOL_STATS_TIME_WATCHER_MIN_H * 3600.0
                and counted > 0 and poll / counted >= TOOL_STATS_TIME_WATCHER_SHARE)

    for sid, info in sessions.items():
        proj = info['project']
        watcher = _is_watcher(info)
        if watcher:
            loop_hours = 0.0
            share = 0.0
            for day, row in (info.get('rows') or {}).items():
                counted = float(row[TOOL_STATS_TIME_SPAN] or 0)
                if counted <= 0:
                    continue
                hours = counted / 3600.0
                share = float(row[poll_i] or 0) / max(1.0, counted)
                loop_hours += hours
                bucket = _tool_stats_slot(data, day, proj)
                bucket['hr_loop'] = round(bucket.get('hr_loop', 0.0) + hours, 4)
                bucket['loops'] = bucket.get('loops', 0) + 1
                bucket.setdefault('loops_map', {})[sid] = [
                    round(hours, 2), round(100 * share, 1)]
            # The hourly twin of the loop costs: a rolling 24 h selection reads the loop hours,
            # count and session rows of the hours it covers, not a whole calendar day.
            for hour, row in (info.get('hours') or {}).items():
                counted = float(row[TOOL_STATS_TIME_SPAN] or 0)
                if counted <= 0:
                    continue
                hours = counted / 3600.0
                hshare = float(row[poll_i] or 0) / max(1.0, counted)
                hkey = str(hour)[:10] + 'T' + str(hour)[11:13]
                hb = _tool_stats_slot(data, hkey, proj)
                hb['hr_loop'] = round(hb.get('hr_loop', 0.0) + hours, 4)
                hb['loops'] = hb.get('loops', 0) + 1
                hb.setdefault('loops_map', {})[sid] = [
                    round(hours, 2), round(100 * hshare, 1)]
            if loop_hours > 0:
                loops_meta[sid] = {'short': proj + ' · ' + sid[:8],
                                   'project': proj, 'hours': round(loop_hours, 2),
                                   'poll_pct': round(100 * share, 1)}
            continue
        for day, row in (info.get('rows') or {}).items():
            bucket = _tool_stats_slot(data, day, proj)
            for i, cat in enumerate(TOOL_STATS_TIME_ORDER):
                value = float(row[i] or 0) / 3600.0          # the page reads HOURS, not raw seconds
                if value <= 0:
                    continue
                key = f'hr_{cat}'
                bucket[key] = round(bucket.get(key, 0.0) + value, 4)
            bucket['hr_total'] = round(
                bucket.get('hr_total', 0.0) + float(row[TOOL_STATS_TIME_SPAN] or 0) / 3600.0, 4)
            bucket['hr_wait'] = round(
                bucket.get('hr_wait', 0.0) + float(row[TOOL_STATS_TIME_IDLE] or 0) / 3600.0, 4)
            # the machine's own clock: everything counted except the time spent waiting for a person
            bucket['hr_active'] = round(
                bucket.get('hr_active', 0.0)
                + (float(row[TOOL_STATS_TIME_SPAN] or 0) - float(row[human_i] or 0)) / 3600.0, 4)
            sess = bucket.setdefault('sessions', [])
            if sid not in sess:
                sess.append(sid)
        for hour, row in (info.get('hours') or {}).items():
            bucket = _tool_stats_slot(data, hour[:10], proj)
            slot = bucket.setdefault('profile', {}).setdefault(hour[11:],
                                                               [0.0] * len(TOOL_STATS_TIME_ORDER))
            counted = float(row[TOOL_STATS_TIME_SPAN] or 0) / 3600.0
            hkey = hour[:10] + 'T' + hour[11:13]
            hbucket = _tool_stats_slot(data, hkey, proj)
            hslot = hbucket.setdefault('profile', {}).setdefault(
                hour[11:13], [0.0] * len(TOOL_STATS_TIME_ORDER))
            hbucket['hr_total'] = round(hbucket.get('hr_total', 0.0) + counted, 4)
            hbucket['hr_wait'] = round(
                hbucket.get('hr_wait', 0.0) + float(row[TOOL_STATS_TIME_IDLE] or 0) / 3600.0, 4)
            hbucket['hr_active'] = round(
                hbucket.get('hr_active', 0.0)
                + (float(row[TOOL_STATS_TIME_SPAN] or 0) - float(row[human_i] or 0)) / 3600.0, 4)
            if counted > 0:
                sess = hbucket.setdefault('sessions', [])
                if sid not in sess:
                    sess.append(sid)
            for i, cat in enumerate(TOOL_STATS_TIME_ORDER):
                slot[i] = round(float(slot[i] or 0) + float(row[i] or 0) / 3600.0, 4)
                sec = float(row[i] or 0) / 3600.0
                hslot[i] = round(float(hslot[i] or 0) + sec, 4)
                if sec > 0:
                    key = 'hr_' + cat
                    hbucket[key] = round(hbucket.get(key, 0.0) + sec, 4)
        for key, heads in (info.get('heads') or {}).items():
            day, _sep, cat_id = key.partition('|')
            if not day or not cat_id:
                continue
            bucket = _tool_stats_slot(data, day, proj)
            hmap = bucket.setdefault('heads', {})
            for head, sec in heads.items():
                head = str(head or '')
                if not head or float(sec or 0) <= 0:
                    continue
                shown = (head if show_queries else _tool_stats_top_words(head))
                hkey = cat_id + '|' + shown
                row = hmap.setdefault(hkey, [0.0])
                row[0] = round(row[0] + float(sec or 0), 1)
                heads_meta.setdefault(hkey, {
                    'cat_id': cat_id, 'head': shown, 'short': shown, 'project': proj,
                    'cat': TOOL_STATS_TIME_CATEGORIES.get(cat_id, {}).get('label', cat_id)})
        for t, sec, index, head in longest.get(sid, ()):
            t, sec, index = float(t), float(sec), int(index)
            day = datetime.fromtimestamp(t).strftime('%Y-%m-%d')
            hour_key = datetime.fromtimestamp(t).strftime('%Y-%m-%dT%H')
            item = f'{sid[:8]}:{int(t)}'
            metas[item] = {'project': proj, 't': round(t, 1), 'short': sid[:8],
                           'when': datetime.fromtimestamp(t).strftime('%d.%m %H:%M'),
                           'cat': TOOL_STATS_TIME_CATEGORIES[
                               TOOL_STATS_TIME_ORDER[index]]['label'],
                           'cat_id': TOOL_STATS_TIME_ORDER[index],
                           'head': (str(head) if show_queries
                                    else _tool_stats_top_words(head))[:TOOL_STATS_TIME_HEAD_LEN]}
            cat_id = TOOL_STATS_TIME_ORDER[index]
            for key in (day, hour_key):
                bucket = _tool_stats_slot(data, key, proj)
                bucket.setdefault('ops', {})[item] = [round(sec, 1)]
                if cat_id in ('land', 'tests'):
                    bucket.setdefault('tool_durs', {}).setdefault(cat_id, []).append(round(sec, 1))
    # The heads item map is top-5 per day×project×category: drop the long tail of every bucket
    # (the cache kept a reserve so a changed window can still re-rank).
    for day_map in data.values():
        for bucket in day_map.values():
            hmap = bucket.get('heads')
            if not hmap:
                continue
            by_cat = {}
            for k, row in hmap.items():
                by_cat.setdefault(k.split('|', 1)[0], []).append((k, row))
            kept = []
            for rows in by_cat.values():
                rows.sort(key=lambda one: -float(one[1][0] or 0))
                kept.extend(rows[:5])
            bucket['heads'] = dict(kept)


def tool_stats_time_test_runs(events: list) -> dict:
    """When the suites of every session ran: `{sessionId: [[start, end], …]}`, overlaps joined.

    Search: test run intervals per session, when did the suite run, tests.run journal to intervals.

    Args:
        events: journal rows; every kind but `tests.run` is passed by.

    Returns:
        dict: the intervals in order; parallel suites of one session make one interval, so a second
        is never counted twice.
    """
    found: dict = {}
    for event in events:
        if event.get('kind') != 'tests.run' or not event.get('session'):
            continue
        end = float(event.get('t') or 0)
        seconds = float((event.get('payload') or {}).get('seconds') or 0)
        if end > 0 and seconds > 0:
            found.setdefault(str(event['session']), []).append([end - seconds, end])
    out: dict = {}
    for sid, runs in found.items():
        joined = out.setdefault(sid, [])
        for start, end in sorted(runs):
            if joined and start <= joined[-1][1]:
                joined[-1][1] = max(joined[-1][1], end)
            else:
                joined.append([start, end])
    return out


# ── one transcript: rows → segments → categories ────────────────────────────────────────────────

def _time_tests_moved(rows: dict, hours: dict, spans: list, runs: list) -> tuple:
    """Copies of the day and hour rows with the time of the running suites under `tests`.

    A span is `[start, length, category index, share]`: parallel calls share one stretch, so each
    gives only its share. The seconds move inside the row the span was credited to (its start), and
    no sum of a row changes.
    """
    rows = {day: list(row) for day, row in rows.items()}
    hours = {hour: list(row) for hour, row in hours.items()}
    tests = TOOL_STATS_TIME_ORDER.index('tests')
    ends = [end for _start, end in runs]
    for start, length, index, share in spans:
        inside = 0.0
        for at in range(bisect.bisect_right(ends, start), len(runs)):
            if runs[at][0] >= start + length:
                break
            inside += min(runs[at][1], start + length) - max(runs[at][0], start)
        if inside <= 0:
            continue
        moment = datetime.fromtimestamp(start)
        for row in (rows.get(moment.strftime('%Y-%m-%d')), hours.get(moment.strftime('%Y-%m-%d %H'))):
            if row:
                taken = min(inside * share, float(row[index]))
                row[index] -= taken
                row[tests] += taken
    return rows, hours


def _time_majority_cwd(cwds: dict, fallback: str = '') -> str:
    """The cwd that decides a session's project: the most frequent one (ties keep the first seen).

    The transcript's first row is a poor witness (B1, model 32): a session that starts in another
    repository and then lives in this one was attributed to the first cwd forever. The majority
    answers the repository the work actually happened in; the folder is the fallback when no row
    names a cwd at all.
    """
    best, count = '', -1
    for cwd, n in (cwds or {}).items():
        cwd = str(cwd or '')
        if not cwd:
            continue
        n = int(n or 0)
        if n > count:
            best, count = cwd, n
    return best or fallback


def _time_cached_project(state: dict, root: str = '') -> str:
    """Resolve a cached session's project through the CURRENT bucket rule (B1+B2, model 32).

    Every cwd the session carried is tried; a folder that resolves to a real project wins over
    one that resolves to the leftover bucket or nowhere. The result is never cached as a label
    for good — the caller re-resolves on every read, so a changed project rule (the legacy bucket)
    applies to the whole history at once.
    """
    cwds = state.get('cwds') or {}
    if not cwds and state.get('cwd'):
        cwds = {str(state.get('cwd')): 1}
    ranked = sorted(((str(k), int(v or 0)) for k, v in cwds.items() if k),
                    key=lambda one: (-one[1], one[0]))
    for cwd, _count in ranked:
        proj = _tool_stats_project_for_cwd(cwd, root)
        if proj and proj != TOOL_STATS_OTHER_BUCKET:
            return proj
    for cwd, _count in ranked:
        proj = _tool_stats_project_for_cwd(cwd, root)
        if proj:
            return proj
    return str(state.get('project') or TOOL_STATS_OTHER_BUCKET)


def _time_longest(sessions: dict) -> dict:
    """The op keys worth shipping: the `TOOL_STATS_TIME_OPS_PER_DAY` longest calls OF EACH DAY,
    by session — the shipping loop buckets each op on its own day, so a period shows its own
    longest, not the busiest day's."""
    by_day: dict = {}
    for sid, info in sessions.items():
        for op in info.get('ops') or []:
            by_day.setdefault(tool_stats_base_day_key(float(op[0])), []).append((sid, op))
    out: dict = {}
    for day_ops in by_day.values():
        day_ops.sort(key=lambda one: -float(one[1][1]))
        for sid, op in day_ops[:TOOL_STATS_TIME_OPS_PER_DAY]:
            out.setdefault(sid, []).append(op)
    return out


def _time_read(path: str, state: dict, info, root: str = '') -> dict:
    """Parse one transcript from the cached offset into the time buckets; the new cache state.

    A grown file of the same device+inode continues where the last read stopped — the segment state
    (the open tool calls, the background jobs, the last timestamp) rides in the cache too, so a
    continuation invents no gap at the join. A replaced or shrunk file is parsed from zero.
    """
    same_file = (state.get('v') == TOOL_STATS_TIME_CACHE_V and state.get('dev') == info.st_dev
                 and state.get('ino') == info.st_ino)
    offset = int(state.get('offset') or 0) if same_file else 0
    if not same_file or info.st_size < offset:
        offset = 0
    if offset:
        rows = {d: list(r) for d, r in (state.get('rows') or {}).items()}
        hours = {h: list(r) for h, r in (state.get('hours') or {}).items()}
        ops = [list(o) for o in (state.get('ops') or [])]
        open_calls = {k: list(v) for k, v in (state.get('open') or {}).items()}
        background = {k: v for k, v in (state.get('background') or {}).items()}
        last_t = float(state.get('last_t') or 0.0)
        mode = str(state.get('mode') or 'open')
        first_t = float(state.get('first_t') or 0.0)
        cwd_seen = str(state.get('cwd') or '')
        cwds = {str(k): int(v or 0) for k, v in (state.get('cwds') or {}).items() if k}
        heads = {k: dict(v) for k, v in (state.get('heads') or {}).items()}
        spans = [list(one) for one in (state.get('spans') or [])]
    else:
        rows, hours, ops, open_calls, background = {}, {}, [], {}, {}
        last_t, first_t, cwd_seen, mode = 0.0, 0.0, '', 'open'
        cwds, heads, spans = {}, {}, []
    project = str(state.get('project') or '')
    try:
        with open(path, 'rb') as handle:
            handle.seek(offset)
            chunk = handle.read()
    except OSError:
        if state:
            return dict(state)     # a file that vanished mid-read keeps what was already counted
        return _time_state(info, 0, rows, hours, ops, open_calls, background, last_t, 'open',
                           first_t, project, cwd_seen, cwds, heads, spans)
    end = chunk.rfind(b'\n') + 1        # an unfinished tail line waits for the next pass
    for line in chunk[:end].splitlines():
        # Two byte filters keep the giant rows out of the parser: the api-request blobs carry whole
        # prompts and never a top-level timestamp of their own turn, and only a user/assistant row
        # has a clock. The JSON check below is the one that decides.
        if b'"timestamp"' not in line:
            continue
        if b'"user"' not in line and b'"assistant"' not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        kind = entry.get('type')
        if kind != 'user' and kind != 'assistant':
            continue
        if entry.get('isSidechain'):
            continue          # a subagent's own rows: the parent's wait on the tool is the segment
        moment = _time_stamp(entry.get('timestamp'))
        if not moment:
            continue
        if not first_t or moment < first_t:
            first_t = moment
        row_cwd = str(entry.get('cwd') or '')
        if row_cwd:
            cwds[row_cwd] = cwds.get(row_cwd, 0) + 1
        if not cwd_seen:
            cwd_seen = row_cwd
        blocks = _time_blocks(entry)
        if last_t and moment > last_t:
            _time_segment(rows, hours, spans, open_calls, background, mode, entry, blocks,
                          last_t, moment)
        kinds = _time_kinds(blocks)
        if kind == 'assistant':
            if kinds['tool_use']:
                for block in blocks:
                    if not (isinstance(block, dict) and block.get('type') == 'tool_use'):
                        continue
                    name = str(block.get('name') or '')
                    # a tool with no readable argument (a question to the person, a stop) still
                    # names itself in the ops table — an empty cell reads as a hole in the data
                    args = tool_stats_time_head(block.get('input')) or name
                    # the classifier reads the prefix-stripped command; the stored head stays 72
                    index = TOOL_STATS_TIME_ORDER.index(tool_stats_time_classify(
                        name, tool_stats_time_cls_head(block.get('input'), args)))
                    norm_head = (tool_stats_time_norm_head(str(
                        (block.get('input') or {}).get('command') or ''))
                        if name in ('Bash', 'bash') else name)
                    call = [moment, index, name, args, norm_head]
                    open_calls[block.get('id')] = call
                    if isinstance(block.get('input'), dict) and block['input'].get('run_in_background'):
                        background[block.get('id')] = index   # its wait closes at the notification
                mode = 'open'           # the turn is not over: the calls own the clock
            else:
                mode = 'turn_end'       # the model stopped: the session waits for its next input
        elif kinds['tool_result']:
            for block in blocks:
                if isinstance(block, dict) and block.get('type') == 'tool_result':
                    _time_close(ops, open_calls, block.get('tool_use_id'), moment, heads)
            mode = 'open' if open_calls else 'result'
        last_t = moment
    # B1 (model 32): the majority cwd decides, never the first row. The transcript folder is the
    # fallback when no row names a cwd; `_time_cached_project` also re-resolves it on every read.
    cwd_seen = _time_majority_cwd(cwds, cwd_seen)
    project = (_tool_stats_project_for_cwd(cwd_seen, root) if cwd_seen else '') or ''
    # Keep the head tally bounded per session; the model trims to top-5 per bucket.
    for key, hmap in heads.items():
        if len(hmap) > TOOL_STATS_TIME_HEADS_KEEP:
            heads[key] = dict(sorted(hmap.items(), key=lambda kv: -float(kv[1] or 0))
                              [:TOOL_STATS_TIME_HEADS_KEEP])
    ops.sort(key=lambda o: -float(o[1]))
    del ops[TOOL_STATS_TIME_OPS_PER_SESSION:]
    if len(background) > 256:
        background = {k: v for k, v in list(background.items())[-256:]}
    return _time_state(info, offset + end, rows, hours, ops, open_calls, background, last_t, mode,
                       first_t, project, cwd_seen, cwds, heads, spans)


def _time_state(info, offset: int, rows: dict, hours: dict, ops: list, open_calls: dict,
                background: dict, last_t: float, mode: str, first_t: float, project: str,
                cwd_seen: str, cwds: dict | None = None, heads: dict | None = None,
                spans: list | None = None) -> dict:
    """The cache record of one transcript (JSON on disk, positions per `TOOL_STATS_TIME_ORDER`)."""
    return {'v': TOOL_STATS_TIME_CACHE_V, 'dev': info.st_dev, 'ino': info.st_ino,
            'mtime': info.st_mtime, 'size': info.st_size,
            'offset': offset, 'rows': rows, 'hours': hours, 'ops': ops, 'open': open_calls,
            'background': background, 'last_t': last_t, 'mode': mode, 'first_t': first_t,
            'project': project or TOOL_STATS_OTHER_BUCKET, 'cwd': cwd_seen,
            'cwds': dict(cwds or {}), 'heads': {k: dict(v) for k, v in (heads or {}).items()},
            'spans': list(spans or [])}


def _time_segment(rows: dict, hours: dict, spans: list, open_calls: dict, background: dict, mode: str,
                  entry: dict, blocks: list, prev: float, moment: float) -> None:
    """Credit one gap `[prev, moment]` to exactly ONE category; add its seconds to the buckets.

    The owner of a gap is what the session was DOING when the gap began (the carried `mode`) and
    what closed it (the row): open tool calls own the wall clock, split evenly — parallel calls
    never count twice; a `<task-notification>` pays the background job it names; a gap that starts
    at the end of a turn is a WAIT (capped, the tail nobody's work); everything else is the model
    thinking and writing.
    """
    gap = moment - prev
    if open_calls and not _time_is_human(entry):
        share = gap / len(open_calls)   # parallel calls split the wall time — never twice the same s
        for call in open_calls.values():
            _time_credit(rows, hours, prev, TOOL_STATS_TIME_ORDER[int(call[1])], share)
            _time_span(spans, prev, gap, int(call[1]), 1.0 / len(open_calls))
        return
    if _time_is_notification(entry):
        closed = _time_notify(background, blocks, entry)
        cat = TOOL_STATS_TIME_ORDER[closed] if closed is not None else 'subagent'
        if cat == 'poll':
            cat = 'subagent'          # a waiter in the background: the work it waits for is elsewhere
        _time_credit(rows, hours, prev, cat, min(gap, TOOL_STATS_TIME_MODEL_CAP))
        _time_span(spans, prev, min(gap, TOOL_STATS_TIME_MODEL_CAP),
                   TOOL_STATS_TIME_ORDER.index(cat), 1.0)
        _time_idle(rows, prev, gap - TOOL_STATS_TIME_MODEL_CAP)
        return
    if entry.get('type') != 'assistant':
        # A gap that ends at a user row is a WAIT, not work. A person answering is the human wait,
        # counted up to the cap. The harness answering (a scheduled round, an sdk call, a hook's
        # feedback) after the turn had already ended is nobody's work at all — the machine slept —
        # so it goes to the idle column; mid-turn the harness is still inside the model's turn.
        if _time_is_human(entry):
            _time_credit(rows, hours, prev, 'human', min(gap, TOOL_STATS_TIME_WAIT_CAP))
            _time_idle(rows, prev, gap - TOOL_STATS_TIME_WAIT_CAP)
        elif mode == 'turn_end':
            _time_idle(rows, prev, gap)
        else:
            _time_credit(rows, hours, prev, 'subagent', min(gap, TOOL_STATS_TIME_MODEL_CAP))
            _time_idle(rows, prev, gap - TOOL_STATS_TIME_MODEL_CAP)
        return
    # thinking and writing: the model owns every other gap between two rows
    _time_credit(rows, hours, prev, 'model', min(gap, TOOL_STATS_TIME_MODEL_CAP))
    _time_idle(rows, prev, gap - TOOL_STATS_TIME_MODEL_CAP)


def _time_credit(rows: dict, hours: dict, start: float, cat: str, seconds: float) -> None:
    """Add counted seconds of one category to the day row and the hour row of the gap's start."""
    if seconds <= 0:
        return
    index = TOOL_STATS_TIME_ORDER.index(cat) if cat in TOOL_STATS_TIME_ORDER else -1
    day = datetime.fromtimestamp(start).strftime('%Y-%m-%d')
    row = rows.setdefault(day, [0.0] * TOOL_STATS_TIME_COLS)
    if index >= 0:
        row[index] += seconds
    row[TOOL_STATS_TIME_SPAN] += seconds
    hour = datetime.fromtimestamp(start).strftime('%Y-%m-%d %H')
    hrow = hours.setdefault(hour, [0.0] * TOOL_STATS_TIME_COLS)
    if index >= 0:
        hrow[index] += seconds
    hrow[TOOL_STATS_TIME_SPAN] += seconds


def _time_span(spans: list, start: float, length: float, index: int, share: float) -> None:
    """Keep one stretch of a call for the test runs; a short one and a suite itself are not kept."""
    if length >= TOOL_STATS_TIME_SPAN_MIN and TOOL_STATS_TIME_ORDER[index] not in TOOL_STATS_TIME_OWN:
        spans.append([round(start, 1), round(length, 1), index, round(share, 4)])


def _time_idle(rows: dict, start: float, seconds: float) -> None:
    """Add UNCOUNTED seconds (a wait past the cap, a hole) to the day row.

    The idle tail has no hour bucket on purpose: the hour chart is a profile of work by
    hour of day, and a session left open from midnight to eight is not eight o'clock's business.
    """
    if seconds <= 0:
        return
    day = datetime.fromtimestamp(start).strftime('%Y-%m-%d')
    rows.setdefault(day, [0.0] * TOOL_STATS_TIME_COLS)[TOOL_STATS_TIME_IDLE] += seconds


def _time_close(ops: list, open_calls: dict, tool_use_id, moment: float,
                heads: dict | None = None) -> None:
    """One answered tool call: its op row for the longest-operations table, and it stops being open.

    The normalized command head also earns the call's seconds in the session's head tally
    (`YYY-MM-DD|category` → head → seconds, model 32); a non-Bash call is keyed by its tool name
    — a prompt or a file path never becomes a top-command label.
    """
    call = open_calls.pop(tool_use_id, None)
    if not call:
        return
    started, index, _name, head = float(call[0]), int(call[1]), call[2], call[3]
    sec = max(0.0, moment - started)
    if sec < 1.0:
        return                    # a sub-second call is noise, not an operation
    ops.append([round(started, 1), round(sec, 1), index, head])
    if heads is not None:
        norm = str(call[4] if len(call) > 4 else '') or str(head or '')
        if norm:
            day = datetime.fromtimestamp(started).strftime('%Y-%m-%d')
            hour = datetime.fromtimestamp(started).strftime('%Y-%m-%dT%H')
            cat_id = TOOL_STATS_TIME_ORDER[index]
            for key in (day, hour):
                bucket = heads.setdefault(key + '|' + cat_id, {})
                bucket[norm] = round(bucket.get(norm, 0.0) + sec, 1)
    if len(ops) > 4 * TOOL_STATS_TIME_OPS_PER_SESSION:
        ops.sort(key=lambda o: -o[1])
        del ops[TOOL_STATS_TIME_OPS_PER_SESSION:]


def _time_notify(background: dict, blocks: list, entry: dict):
    """A `<task-notification>` closes a background job: return its category index, if it names one."""
    text = _time_text(entry) or ' '.join(
        str(block.get('text') or '') for block in blocks if isinstance(block, dict))
    found = _NOTIF_TOOL_ID.search(text)
    if not found:
        return None
    return background.pop(found.group(1), None)


def _time_blocks(entry: dict) -> list:
    """The content blocks of a transcript row ([] for a string content or none)."""
    content = (entry.get('message') or {}).get('content')
    return content if isinstance(content, list) else []


def _time_kinds(blocks: list) -> dict:
    """Count the block types present in one row's content."""
    out = {'tool_use': 0, 'tool_result': 0, 'text': 0}
    for block in blocks:
        if isinstance(block, dict) and block.get('type') in out:
            out[block['type']] += 1
    return out


def _time_is_notification(entry: dict) -> bool:
    """A `<task-notification>` row: the harness reports that a background job finished."""
    return entry.get('type') == 'user' and _time_text(entry).startswith('<task-notification>')


def _time_is_human(entry: dict) -> bool:
    """Whether a user row is a person: real text, not a tool result, not a machine notification.

    The transcript marks where a prompt came from (`turnOrigin` / `promptSource`): a scheduled
    wake-up, an sdk call or an auto-continuation is the harness talking, not the owner, and it does
    not close a wait. An older row that carries no mark and holds plain text is a prompt.
    """
    if entry.get('type') != 'user' or entry.get('isMeta'):
        return False
    content = (entry.get('message') or {}).get('content')
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        if any(isinstance(b, dict) and b.get('type') == 'tool_result' for b in content):
            return False
        text = ' '.join(str(b.get('text') or '') for b in content if isinstance(b, dict))
    else:
        return False
    text = text.strip()
    if not text or text.startswith('<task-notification>'):
        return False
    origin = str(entry.get('turnOrigin') or '')
    source = str(entry.get('promptSource') or '')
    if origin == 'human' or source in ('typed', 'suggestion_accepted', 'queued'):
        return True
    # a scheduled wake-up, an sdk call, a task notification: the harness talking, not the owner
    if origin in ('task_notification', 'scheduled', 'sdk', 'auto_continuation'):
        return False
    return not origin and not source and source != 'system'


def _time_text(entry: dict) -> str:
    """The text of a row's content ('' when it is a list of blocks with no text at all)."""
    content = (entry.get('message') or {}).get('content')
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return ' '.join(str(b.get('text') or '') for b in content if isinstance(b, dict)).strip()
    return ''


def _time_stamp(value) -> float:
    """An ISO transcript timestamp (`…Z`) as epoch seconds; unparsable — 0."""
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError):
        return 0.0


def _time_cache_file(cache_path: str = '') -> Path:
    """The cache file: an explicit path or the default layout (the home is read at call time)."""
    return Path(cache_path) if cache_path else Path(os.path.expanduser(TOOL_STATS_TIME_CACHE))


def _time_cache_load(cache_path: str = '') -> dict:
    """The cache dict; a missing or broken file — an empty cache (a full recount, never a crash)."""
    try:
        data = json.loads(_time_cache_file(cache_path).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _time_cache_save(cache: dict, cache_path: str = '') -> None:
    """Write the cache atomically (a temp file beside it, then rename); failure-soft."""
    target = _time_cache_file(cache_path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f'{target.name}.{os.getpid()}.tmp')
        tmp.write_text(json.dumps(cache, ensure_ascii=False, separators=(',', ':')),
                       encoding='utf-8')
        os.replace(tmp, target)
    except OSError:
        pass


def _main(argv=None) -> int:
    """CLI: the counted hours per category on this machine, for the last N days."""
    argv = list(sys.argv[1:] if argv is None else argv)
    days = int(argv[0]) if argv and argv[0].isdigit() else 30
    sessions = tool_stats_time_collect(since=(time.time() - days * 86400) if days else 0.0)
    totals = [0.0] * TOOL_STATS_TIME_COLS
    for info in sessions.values():
        for row in info['rows'].values():
            for i, value in enumerate(row):
                totals[i] += float(value or 0)
    print(f'Time over {days} d — {len(sessions)} sessions, {totals[TOOL_STATS_TIME_SPAN] / 3600:.1f} '
          f'h counted, {totals[TOOL_STATS_TIME_IDLE] / 3600:.1f} h idle')
    for i, cat in enumerate(TOOL_STATS_TIME_ORDER):
        share = 100 * totals[i] / totals[TOOL_STATS_TIME_SPAN] if totals[TOOL_STATS_TIME_SPAN] else 0
        print(f'  {cat:9s} {totals[i] / 3600:7.1f} h  {share:5.1f}%')
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
