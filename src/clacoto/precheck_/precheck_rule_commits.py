"""The `commits` precheck rule: one check, one answer.

Search: commits precheck rule, commits ahead of upstream, author identity.
Documentation: deploy_precheck
"""
import os
from clacoto.code_.code_cyrillic import CODE_CYRILLIC_RE
from clacoto.code_.code_private import code_private_word_hits, code_private_words
from clacoto_tools.git_.git_commit import git_commit_ahead, git_commit_shape
from clacoto_tools.git_.git_ref import git_ref_branch, git_ref_exists
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP, DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_TRAILER_ENV, DEPLOY_PRECHECK_NOREPLY, DEPLOY_PRECHECK_SUBJECT_MAX

def precheck_rule_commits(base: Path, going) -> list[dict]:
    """The commits ahead of the upstream: author addresses, message shape, required trailer.

    Search: commits precheck rule, deploy precheck commits check.

    ## ⚠⚠ The selection is commits, not files

    `origin/<branch>..HEAD` is exactly what deploys; `going` and `whole` do not
    change it — a commit is judged whole, not by the files it touched. No upstream
    (a fresh branch nobody pushed, a detached HEAD) — a note, not a finding: there
    is nothing to judge against.

    ⚠⚠ Public is decided **once per run** (`_commits_public`), not per commit: the
    only network this check may touch is one optional `gh repo view` call.

    Levels: a non-noreply address on a public repo and a denylisted address on any
    repo are `stop` (a rule, not a guess); the message shape is `look`; a configured
    required trailer (`CLACOTO_COMMIT_TRAILER`) missing is `stop` — it was required.
    """
    branch = git_ref_branch(base)
    if not branch:
        return [precheck_base.precheck_base_note('commits', 'no branch (detached HEAD) — skipped')]

    upstream = f'origin/{branch}'
    if not git_ref_exists(base, upstream):
        return [precheck_base.precheck_base_note('commits', f'no upstream {upstream} — skipped')]

    try:
        commits = git_commit_ahead(base, upstream)
    except RuntimeError:
        return [precheck_base.precheck_base_note('commits', f'{upstream}..HEAD unreadable — skipped')]
    if not commits:
        return []

    words = code_private_words()
    visibility = precheck_base.precheck_base_visibility(base, words)
    if visibility == 'unknown':
        return [precheck_base.precheck_base_visibility_unknown_row('commits')]
    public = visibility == 'public'
    trailer = os.environ.get(DEPLOY_PRECHECK_TRAILER_ENV, '').strip()

    out = []
    for one in commits:
        sha, author, committer, message = (one['sha'], one['author_email'],
                                           one['committer_email'], one['message'])
        ref = sha[:8]
        for role, address in (('author', author), ('committer', committer)):
            if public and not address.lower().endswith(DEPLOY_PRECHECK_NOREPLY):
                out.append(_commit_row(ref, DEPLOY_PRECHECK_STOP,
                                       f'{role} e-mail `{address}` — not a GitHub noreply '
                                       'address on a public repository'))
            for hit in code_private_word_hits(address, words):
                out.append(_commit_row(ref, DEPLOY_PRECHECK_STOP,
                                       f"{role} e-mail `{address}` — {hit['what']}"))
        out += _commit_shape(ref, message)
        if trailer and not any(line.startswith(trailer) for line in message.splitlines()):
            out.append(_commit_row(ref, DEPLOY_PRECHECK_STOP,
                                   f'required trailer `{trailer}` missing'))

    return out

def _commit_row(ref: str, level: str, what: str) -> dict:
    """One commits finding: `where` is the short sha — a commit has no file path."""
    return {'check': 'commits', 'level': level, 'where': ref, 'what': what}

def _commit_shape(ref: str, message: str) -> list[dict]:
    """Message shape — `look`: an English subject, 72 chars, a blank line before the body."""
    out = []
    for one in git_commit_shape(message, subject_max=DEPLOY_PRECHECK_SUBJECT_MAX,
                                non_latin=CODE_CYRILLIC_RE):
        if one['kind'] == 'subject-non-latin':
            what = 'subject is not English (Cyrillic)'
        elif one['kind'] == 'subject-long':
            what = f'subject is {one["length"]} chars — over {one["max"]}'
        else:
            what = 'no blank line between subject and body'
        out.append(_commit_row(ref, DEPLOY_PRECHECK_LOOK, what))
    return out

