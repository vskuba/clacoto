"""The `private` precheck rule: one check, one answer.

Search: private precheck rule, traces of the private machine, public repository.
Documentation: deploy_precheck
"""
from clacoto.code_.code_private import (code_private_allow, code_private_allowed,
                                         code_private_file, code_private_tracked_files,
                                         code_private_word_file, code_private_word_hits,
                                         code_private_words)
from clacoto_tools.file_.file_walk import file_walk
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_LOOK

def precheck_rule_private(base: Path, going) -> list[dict]:
    """Traces of the private machine: public repositories only; private repos skip the words.

    Search: private precheck rule, deploy precheck private check.

    ## ⚠⚠ The word list is NOT in the repo — that is the whole point

    A file naming the owner's brands and machines cannot live where the secret is
    hidden from the world: it sits in `~/.config/clacoto/private-words.txt`
    (`CLACOTO_PRIVATE_WORDS_FILE`). The list is per machine, not per repository,
    so it applies only to public repositories: a private repository exists to hold
    those names and is held by no word. Public is decided by `_commits_public`
    (gh visibility on a github.com remote, else the file-presence marker), asked
    once per run. On a private repository the words are skipped with one note, and
    the **shape** detectors still run: a routable IPv4 and an e-mail at a real
    domain need no config to recognize. No words file on a public repository —
    the words part is skipped with its own note, and the shapes run anyway.

    ⚠ The denylist is judged over **every tracked file**, not only the departing
    lines: a name usually arrived earlier and sits in an untouched file. A folder
    git does not track (or no git) falls back to the selected files. The shape
    detectors keep the departing selection — `--whole` for a full shape sweep.
    """
    words = code_private_words()
    allow = code_private_allow()
    visibility = precheck_base.precheck_base_visibility(base, words)
    if visibility == 'unknown':
        return [precheck_base.precheck_base_visibility_unknown_row('private')]
    public = visibility == 'public'
    out = []
    if not public:
        out.append(precheck_base.precheck_base_note('private', 'skipped: private repository — denylist words do not apply'))
    elif not words['present']:
        out.append(precheck_base.precheck_base_note('private', 'skipped: no private words file'))
    words_on = public and words['present']
    tracked = code_private_tracked_files(base) if words_on else []
    # ⚠ The full sweep skips the build junk: an `.egg-info/` row is a generated
    # filename list, a word hit there is a name, not a leak.
    files = ([p for p in file_walk(base, prune=lambda d: str(d).endswith('.egg-info'))]
             if going is None else [base / one for one in going if (base / one).is_file()])

    if tracked:
        for rel in tracked:
            one = base / rel
            if not one.is_file():
                continue
            for hit in code_private_word_file(one, words=words):
                # ⚠ The layer's own tests teach the detectors with fixture addresses;
                # the allowlist file next to the module records exactly those lines.
                if code_private_allowed(rel, hit['line'], allow):
                    continue
                out.append({'check': 'private', 'level': hit['level'],
                            'where': f"{rel}:{hit['line']}",
                            'what': hit['what']})
        selected = [(one, code_private_file(one, words=None)) for one in files]
    else:
        selected = [(one, code_private_file(one, words=words if words_on else None))
                    for one in files]

    for one, hits in selected:
        rel = precheck_base.precheck_base_short(base, one)
        for hit in hits:
            if code_private_allowed(rel, hit['line'], allow):
                continue
            out.append({'check': 'private', 'level': hit['level'],
                        'where': f"{rel}:{hit['line']}",
                        'what': hit['what']})

    if words_on:
        for bad in words['bad']:
            out.append({'check': 'private', 'level': DEPLOY_PRECHECK_LOOK,
                        'where': words['path'], 'what': f'`{bad}` — line is not a valid regex'})

    return out

