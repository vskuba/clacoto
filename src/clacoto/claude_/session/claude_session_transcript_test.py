"""Tests of `claude_session_transcript`: finding a transcript and the slug comparison — offline, in tmp_path.

The transcript root and the list of home folders are replaced with tmp trees: the real `~/.claude/projects`
and the user disk are not read at all. The layout of the path is checked — the slug of the cwd, the walk over
the remaining projects, the comparison of the slug of a transcript folder with the slugs of folders.
"""
import re

from clacoto.claude_.session import claude_session_transcript as tr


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


# ————— one index per pass: many dead paths, one scan —————

def test_pass_resolves_many_sessions_through_one_index(tmp_path, monkeypatch):
    """A pass of dead-path resolutions builds the index once for all sessions, not a scan per session."""
    root = _projects(tmp_path, monkeypatch)
    paths = {f's-{number}': _transcript(root, f'-proj-{number}', f's-{number}') for number in range(8)}
    builds = []
    real_index = tr.claude_session_transcript_index
    monkeypatch.setattr(tr, 'claude_session_transcript_index', lambda: builds.append(1) or real_index())
    with tr.claude_session_transcript_pass():
        found = {sid: tr.claude_session_transcript_path(sid) for sid in paths}
    assert found == {sid: str(path) for sid, path in paths.items()}
    assert len(builds) == 1, 'the whole pass shares one scan of the projects tree'


def test_pass_index_is_lazy_when_every_guess_hits(tmp_path, monkeypatch):
    """Every cwd guess hits — the index is never built: the common pass pays no scan at all."""
    root = _projects(tmp_path, monkeypatch)
    path = _transcript(root, '-w-proj')
    builds = []
    monkeypatch.setattr(tr, 'claude_session_transcript_index', lambda: builds.append(1) or {})
    with tr.claude_session_transcript_pass():
        assert tr.claude_session_transcript_path('s-1', cwd='/w/proj') == str(path)
    assert builds == []


def test_pass_index_is_fresh_on_the_next_pass(tmp_path, monkeypatch):
    """The index lives only for its pass: a transcript moved after the pass is found by the next one."""
    root = _projects(tmp_path, monkeypatch)
    _transcript(root, '-old-place')
    with tr.claude_session_transcript_pass():
        assert tr.claude_session_transcript_path('s-1') == str(root / '-old-place' / 's-1.jsonl')
    (root / '-new-place').mkdir()
    (root / '-old-place' / 's-1.jsonl').rename(root / '-new-place' / 's-1.jsonl')
    with tr.claude_session_transcript_pass():
        assert tr.claude_session_transcript_path('s-1') == str(root / '-new-place' / 's-1.jsonl')


def test_outside_a_pass_the_scan_stays_a_glob(tmp_path, monkeypatch):
    """A lone call (no pass) keeps its own glob — the index is a pass sharing, not a global cache."""
    root = _projects(tmp_path, monkeypatch)
    path = _transcript(root, '-some-place')
    builds = []
    monkeypatch.setattr(tr, 'claude_session_transcript_index', lambda: builds.append(1) or {})
    assert tr.claude_session_transcript_path('s-1') == str(path)
    assert builds == []


def test_index_maps_every_transcript_of_the_tree(tmp_path, monkeypatch):
    """The index covers the whole tree: every `<sid>.jsonl` of every project folder, by session id."""
    root = _projects(tmp_path, monkeypatch)
    first = _transcript(root, '-a-proj', 's-1')
    second = _transcript(root, '-b-proj', 's-2')
    (root / '-a-proj' / 'notes.txt').write_text('not a transcript')
    assert tr.claude_session_transcript_index() == {'s-1': str(first), 's-2': str(second)}


def test_the_project_roots_come_from_the_settings_when_the_environment_has_none(tmp_path, monkeypatch):
    """A system service has no variable of a session: it reads the same roots from the settings file."""
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path))
    monkeypatch.delenv(tr.CLAUDE_SESSION_TRANSCRIPT_HOMES_ENV, raising=False)
    usual = tuple(tr.CLAUDE_SESSION_TRANSCRIPT_HOMES_DEFAULT.split(','))
    assert tr.claude_session_transcript_homes() == usual                    # no settings file
    settings = tmp_path / 'settings.json'
    for text in ('{broken', '[]', '{"env": null}', '{"env": {"%s": 5}}' % tr.CLAUDE_SESSION_TRANSCRIPT_HOMES_ENV):
        settings.write_text(text, encoding='utf-8')
        assert tr.claude_session_transcript_homes() == usual, text
    settings.write_text('{"env": {"%s": "/work/*, ~/code/*"}}' % tr.CLAUDE_SESSION_TRANSCRIPT_HOMES_ENV, encoding='utf-8')
    assert tr.claude_session_transcript_homes() == ('/work/*', '~/code/*')
    monkeypatch.setenv(tr.CLAUDE_SESSION_TRANSCRIPT_HOMES_ENV, '/own/*')
    assert tr.claude_session_transcript_homes() == ('/own/*',)              # the environment is first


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
