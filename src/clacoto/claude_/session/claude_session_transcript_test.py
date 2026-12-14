"""Tests of `claude_session_transcript`: finding a transcript and the slug comparison — offline, in tmp_path.

The transcript root and the list of home folders are replaced with tmp trees: the real `~/.claude/projects`
and the user disk are not read at all. The layout of the path is checked — the slug of the cwd, the walk over
the remaining projects, the comparison of the slug of a transcript folder with the slugs of folders.
"""
import re

from clacoto.claude_.session import claude_session_transcript as tr


def _slug(path: str) -> str:
    """The slug of a path: everything but latin letters and digits is `-`. The rule is pinned down right here."""
    return re.sub(r'[^A-Za-z0-9]', '-', str(path))


def _projects(tmp_path, monkeypatch):
    """A make-believe `~/.claude/projects`: the constant points into tmp, HOME is not touched."""
    root = tmp_path / 'projects'
    root.mkdir()
    monkeypatch.setattr(tr, 'CLAUDE_SESSION_TRANSCRIPT_ROOT', str(root))
    return root


def _transcript(root, folder_name, session_id='s-1'):
    """A transcript folder `<folder_name>/<session_id>.jsonl` inside the root."""
    folder = root / folder_name
    folder.mkdir(parents=True)
    path = folder / f'{session_id}.jsonl'
    path.write_text('{}\n')
    return path


def _homes(tmp_path, monkeypatch, *patterns):
    """Make-believe project roots instead of `~/projects/*` and the rest."""
    monkeypatch.setattr(tr, 'CLAUDE_SESSION_TRANSCRIPT_HOMES', patterns)
    homes = tmp_path / 'homes'
    homes.mkdir()
    return homes


# ————— the path to a transcript —————

def test_path_guesses_by_cwd_slug(tmp_path, monkeypatch):
    """The cwd is given — the transcript is taken from the slug folder of this path, with no walk over all the projects."""
    root = _projects(tmp_path, monkeypatch)
    path = _transcript(root, '-w-My-proj-v2')
    assert tr.claude_session_transcript_path('s-1', cwd='/w/My_proj.v2') == str(path)


def test_path_falls_back_to_scan_when_guess_misses(tmp_path, monkeypatch):
    """The cwd missed the folder — the walk over all the projects finds the transcript by the sessionId alone."""
    root = _projects(tmp_path, monkeypatch)
    path = _transcript(root, '-other-place')
    assert tr.claude_session_transcript_path('s-1', cwd='/w/elsewhere') == str(path)


def test_path_without_cwd_scans_projects(tmp_path, monkeypatch):
    """Without a cwd the only way in is a glob over all the projects; when found — that is its path."""
    root = _projects(tmp_path, monkeypatch)
    path = _transcript(root, '-home-user-repo')
    assert tr.claude_session_transcript_path('s-1') == str(path)


def test_path_empty_when_session_absent(tmp_path, monkeypatch):
    """Nothing to guess and nothing to find — empty, not an invented path."""
    _projects(tmp_path, monkeypatch)
    assert tr.claude_session_transcript_path('s-1', cwd='/w/repo') == ''
    assert tr.claude_session_transcript_path('s-1') == ''


def test_path_does_not_match_other_session(tmp_path, monkeypatch):
    """The right folder holds a foreign session — there is no own one, and a foreign path is not handed out."""
    root = _projects(tmp_path, monkeypatch)
    _transcript(root, '-w-repo', session_id='other')
    assert tr.claude_session_transcript_path('s-1', cwd='/w/repo') == ''
    assert tr.claude_session_transcript_path('s-1') == ''


# ————— the project folder by its transcript —————

def test_cwd_found_by_folder_slug(tmp_path, monkeypatch):
    """The slug of the transcript folder equals the slug of a real project folder — that one is returned."""
    root = _projects(tmp_path, monkeypatch)
    homes = _homes(tmp_path, monkeypatch, str(tmp_path / 'homes' / '*'))
    project = homes / 'my.proj'
    project.mkdir()
    _transcript(root, _slug(project))
    assert tr.claude_session_transcript_cwd('s-1') == str(project)


def test_cwd_scans_every_home_pattern(tmp_path, monkeypatch):
    """A project under the second search pattern — the walk reaches it too."""
    root = _projects(tmp_path, monkeypatch)
    homes = _homes(tmp_path, monkeypatch,
                   str(tmp_path / 'nowhere' / '*'), str(tmp_path / 'homes' / '*'))
    (tmp_path / 'nowhere').mkdir()
    project = homes / 'repo'
    project.mkdir()
    _transcript(root, _slug(project))
    assert tr.claude_session_transcript_cwd('s-1') == str(project)


def test_cwd_empty_when_no_folder_matches_slug(tmp_path, monkeypatch):
    """The transcript is there, no real folder carries such a slug — empty: a slug does not expand back."""
    root = _projects(tmp_path, monkeypatch)
    _homes(tmp_path, monkeypatch, str(tmp_path / 'homes' / '*'))
    _transcript(root, '-some-deleted-folder')
    assert tr.claude_session_transcript_cwd('s-1') == ''


def test_cwd_skips_non_folder_candidates(tmp_path, monkeypatch):
    """A file fits the slug rather than a project folder — it is not the answer, the search goes on."""
    root = _projects(tmp_path, monkeypatch)
    homes = _homes(tmp_path, monkeypatch, str(tmp_path / 'homes' / '*'))
    impostor = homes / 'proj'
    impostor.write_text('')  # a file with the same slug as the transcript folder
    _transcript(root, _slug(impostor))
    assert tr.claude_session_transcript_cwd('s-1') == ''


def test_cwd_empty_without_transcript(tmp_path, monkeypatch):
    """There is no transcript at all — there is nobody to ask, there is no folder."""
    _projects(tmp_path, monkeypatch)
    _homes(tmp_path, monkeypatch, str(tmp_path / 'homes' / '*'))
    assert tr.claude_session_transcript_cwd('s-1') == ''
