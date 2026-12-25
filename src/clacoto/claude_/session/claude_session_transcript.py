"""The transcript of a Claude Code session: where it lies.

The transcript is `~/.claude/projects/<folder as a slug>/<sessionId>.jsonl`; the slug is the project path
where everything but latin letters and digits is replaced with `-`.

What is in it — the tokens and the title — is read on by the session machinery
(the extension plugin the rest of `claude_/session/` graduated into).

A pass that resolves dead cached paths of many sessions (`claude_session_transcript_pass`) shares
one index of the projects tree: the scan is built once per pass, not once per session — a glob per
session walked every project folder for each of them on every table build.

This module is the frozen plugin-facing surface of the session machinery (`docs/reference/api_names.md`):
it stayed in the base when the rest of `claude_/session/` graduated into the session plugin, and it
imports only the standard library — no edge to any module that moved.

Search: where is the session transcript, the transcript of a Claude session, the project folder of a session.
Documentation: claude_session
"""
import contextlib
import contextvars
import glob
import json
import os
import re

# Where the transcripts lie.
CLAUDE_SESSION_TRANSCRIPT_ROOT = '~/.claude/projects'

# Where to look for the project folder by the slug of the transcript catalogue: the usual project roots.
CLAUDE_SESSION_TRANSCRIPT_HOMES_ENV = 'CLAUDE_SESSION_TRANSCRIPT_HOMES'
CLAUDE_SESSION_TRANSCRIPT_HOMES_DEFAULT = '~/projects/*,/srv/www/*,~/*'


def claude_session_transcript_homes() -> tuple:
    """The project roots: the environment, else the `env` of Claude Code's user settings, else the usual ones.

    Search: project roots of the session transcripts, where projects lie, homes from the claude settings

    Claude Code hands the `env` of its settings only to the processes it starts. A system service
    has no such variable, so it reads the same file and sees the same projects as a session.

    Returns:
        tuple[str, ...]: folder globs, in the order they are searched.
    """
    value = os.environ.get(CLAUDE_SESSION_TRANSCRIPT_HOMES_ENV)
    if value is None:
        folder = os.environ.get('CLAUDE_CONFIG_DIR') or '~/.claude'
        try:
            with open(os.path.join(os.path.expanduser(folder), 'settings.json'), encoding='utf-8') as handle:
                value = json.load(handle)['env'][CLAUDE_SESSION_TRANSCRIPT_HOMES_ENV]
        except (OSError, ValueError, KeyError, TypeError):
            value = None
    if not isinstance(value, str):
        value = CLAUDE_SESSION_TRANSCRIPT_HOMES_DEFAULT
    return tuple(filter(None, (item.strip() for item in value.split(','))))


CLAUDE_SESSION_TRANSCRIPT_HOMES = claude_session_transcript_homes()

# The index of the current pass: None outside a pass, inside — {'map': None until built, then {sid: path}}.
# A context variable: the click server answers requests in threads, each pass keeps its own index.
_CLAUDE_SESSION_TRANSCRIPT_PASS = contextvars.ContextVar('claude_session_transcript_pass', default=None)


def claude_session_transcript_index() -> dict:
    """All transcripts by session id: `{sessionId: path}` — one scan of the whole projects tree.

    Search: transcript index by session id, one scan of the projects tree.

    Built once per pass (`claude_session_transcript_pass`) and shared by every dead path of the
    pass; a session id met in several folders keeps the first file in folder-name order.
    """
    root = os.path.expanduser(CLAUDE_SESSION_TRANSCRIPT_ROOT)
    index = {}
    try:
        folders = os.listdir(root)
    except OSError:
        return index
    for folder in sorted(folders):
        directory = os.path.join(root, folder)
        try:
            names = os.listdir(directory)
        except OSError:                              # not a directory, gone, unreadable
            continue
        for name in names:
            if name.endswith('.jsonl'):
                index.setdefault(name[:-len('.jsonl')], os.path.join(directory, name))
    return index


@contextlib.contextmanager
def claude_session_transcript_pass():
    """One shared transcript index for a whole pass of dead-path resolutions.

    Search: transcript pass, one index per table build, shared dead path resolution.

    Inside the block `claude_session_transcript_path` answers a missed cwd guess from the index
    (built lazily on the first miss, once for all sessions of the pass); outside it keeps its own
    glob. The index lives only for the pass — the next pass sees the tree as it is now.
    """
    holder = {'map': None}
    token = _CLAUDE_SESSION_TRANSCRIPT_PASS.set(holder)
    try:
        yield
    finally:
        _CLAUDE_SESSION_TRANSCRIPT_PASS.reset(token)


def claude_session_transcript_path(session_id: str, cwd: str = '') -> str:
    """The path to the transcript of a session; `cwd` saves a walk over all the projects. If there is none — empty.

    Search: the transcript of a session, where the conversation lies, the jsonl of a Claude session.

    A missed cwd guess is answered by a scan: inside a pass (`claude_session_transcript_pass`) — from
    the one index shared by the whole pass, outside it — by a glob of its own.
    """
    root = os.path.expanduser(CLAUDE_SESSION_TRANSCRIPT_ROOT)
    if cwd:
        guess = os.path.join(root, re.sub(r'[^A-Za-z0-9]', '-', cwd), f'{session_id}.jsonl')
        if os.path.exists(guess):
            return guess
    holder = _CLAUDE_SESSION_TRANSCRIPT_PASS.get()
    if holder is not None:
        if holder['map'] is None:
            holder['map'] = claude_session_transcript_index()
        return holder['map'].get(session_id, '')
    found = glob.glob(os.path.join(root, '*', f'{session_id}.jsonl'))
    return found[0] if found else ''


def claude_session_transcript_cwd(session_id: str) -> str:
    """The project folder of a session by its transcript — when the process is gone already and there is nobody to ask.

    Search: the project folder of a session, session cwd by transcript, which project a session ran in.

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
