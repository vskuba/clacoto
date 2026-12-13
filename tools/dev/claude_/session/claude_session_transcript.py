"""The transcript of a Claude Code session: where it lies.

The transcript is `~/.claude/projects/<folder as a slug>/<sessionId>.jsonl`; the slug is the project path
where everything but latin letters and digits is replaced with `-`.

What is in it — the tokens and the title — is read on by `claude_session_tokens`.
"""
import glob
import os
import re

# Where the transcripts lie.
CLAUDE_SESSION_TRANSCRIPT_ROOT = '~/.claude/projects'

# Where to look for the project folder by the slug of the transcript catalogue: the usual project roots.
# A machine may add its own as a comma-separated list in `CLAUDE_SESSION_TRANSCRIPT_HOMES` in the environment.
CLAUDE_SESSION_TRANSCRIPT_HOMES = tuple(filter(None, (
    item.strip() for item in os.environ.get(
        'CLAUDE_SESSION_TRANSCRIPT_HOMES', '~/projects/*,/var/www/*,~/*').split(','))))


def claude_session_transcript_path(session_id: str, cwd: str = '') -> str:
    """The path to the transcript of a session; `cwd` saves a walk over all the projects. If there is none — empty."""
    root = os.path.expanduser(CLAUDE_SESSION_TRANSCRIPT_ROOT)
    if cwd:
        guess = os.path.join(root, re.sub(r'[^A-Za-z0-9]', '-', cwd), f'{session_id}.jsonl')
        if os.path.exists(guess):
            return guess
    found = glob.glob(os.path.join(root, '*', f'{session_id}.jsonl'))
    return found[0] if found else ''


def claude_session_transcript_cwd(session_id: str) -> str:
    """The project folder of a session by its transcript — when the process is gone already and there is nobody to ask.

    The transcript catalogue is a slug of the project path (everything but latin letters and digits is `-`);
    it does not expand back unambiguously, so it is compared with the slugs of real folders taken from
    `CLAUDE_SESSION_TRANSCRIPT_HOMES`. Not found — empty.
    """
    path = claude_session_transcript_path(session_id)
    if not path:
        return ''
    slug = os.path.basename(os.path.dirname(path))
    for pattern in CLAUDE_SESSION_TRANSCRIPT_HOMES:
        for folder in glob.glob(os.path.expanduser(pattern)):
            if os.path.isdir(folder) and re.sub(r'[^A-Za-z0-9]', '-', folder) == slug:
                return folder
    return ''
