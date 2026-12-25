"""Tests for `code_private`: denylist parsing and the shape detectors — offline.

No real denylist file is ever read: the path goes through the argument or the env
override into `tmp_path`. The detectors are checked on text, not on the network.
"""
import subprocess

from clacoto.code_.code_private import (CODE_PRIVATE_LOOK, CODE_PRIVATE_STOP,
                                        code_private_allow, code_private_allowed,
                                        code_private_file, code_private_text,
                                        code_private_tracked_files, code_private_word_file,
                                        code_private_words)


# ————— denylist file —————

def test_words_literal_and_regex_lines(tmp_path):
    """A bare line is a word, `/.../` is a regex, `#` and blanks are not entries."""
    spot = tmp_path / 'private-words.txt'
    spot.write_text('# brands\nAcmeCorp\n/wrappers\\/[a-z]+/\n\n', encoding='utf-8')
    words = code_private_words(spot)
    assert words['present'] and len(words['words']) == 2 and not words['bad']
    assert len(code_private_text('x = "at AcmeCorp"', words=words)) == 1
    assert len(code_private_text('p = "/wrappers/one"', words=words)) == 1
    assert code_private_text('nothing here', words=words) == []


def test_words_env_override_wins(tmp_path, monkeypatch):
    """`CLACOTO_PRIVATE_WORDS_FILE` points the loader at the file of this run."""
    spot = tmp_path / 'listed.txt'
    spot.write_text('AcmeCorp\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PRIVATE_WORDS_FILE', str(spot))
    assert code_private_words()['present']


def test_words_missing_file_is_reported_not_raised(tmp_path):
    """No file — an honest `present: False`: the words part is skipped, nothing crashes."""
    words = code_private_words(tmp_path / 'gone.txt')
    assert not words['present'] and words['words'] == []


def test_words_broken_regex_line_lands_in_bad(tmp_path):
    """One line that will not compile does not cancel the rest: it is named in `bad`."""
    spot = tmp_path / 'private-words.txt'
    spot.write_text('/([a-/\nAcmeCorp\n', encoding='utf-8')
    words = code_private_words(spot)
    assert len(words['bad']) == 1 and len(words['words']) == 1


# ————— shape detectors —————

def test_detector_documentation_ranges_are_clean():
    """RFC 5737 addresses are the sanctioned example style — no findings at all."""
    for text in ('"203.0.113.7"', '"198.51.100.4:8080"', '"192.0.2.1"'):
        assert code_private_text(text) == [], text


def test_detector_public_address_stops_internal_looks():
    """Routable is a stop, a LAN address is a look — different consequences."""
    got = code_private_text('pool = "80.90.110.23"')
    assert len(got) == 1 and got[0]['level'] == CODE_PRIVATE_STOP
    got = code_private_text('lan = "10.1.2.3"')
    assert len(got) == 1 and got[0]['level'] == CODE_PRIVATE_LOOK


def test_detector_known_examples_are_clean():
    """Public addresses that are teaching matter (a resolver, `example.com`) stay quiet."""
    assert code_private_text('"8.8.8.8" "1.1.1.1" "93.184.216.34" "::ffff:8.8.8.8"') == []


def test_allowlist_covers_only_its_own_lines(tmp_path):
    """`path:line: reason` lines quiet exactly their lines; the rest still speaks."""
    allow = tmp_path / 'code_private_allow.txt'
    allow.write_text('# comment\n\nsrc/x_test.py:7: the synthetic host\n', encoding='utf-8')
    entries = code_private_allow(allow)
    assert code_private_allowed('src/x_test.py', 7, entries)
    assert not code_private_allowed('src/x_test.py', 8, entries)
    assert not code_private_allowed('src/y_test.py', 7, entries)
    assert code_private_allow(tmp_path / 'nowhere.txt') == []


def test_minified_path_data_is_a_drawing_and_an_address_beside_numbers_is_not():
    """Forty characters of path data before the quad and a number after it: only that is a drawing."""
    path = 'c1.3 1.4-1 3-1.1 4 0 1.2 4.5 1.7 2.2 3.1 '
    assert not code_private_text(path + '5.1.1.6-1.5 1.3-6.4 2')
    for text in ('200 12 5.1.1.6 443', path + '5.1.1.6"', 'peer 10 20 30 40 50 60 70 80 90 11 12 5.1.1.6 443'):
        assert [one['level'] for one in code_private_text(text)] == ['stop'], text


def test_detector_no_findings_from_shapes_that_only_look_like_addresses():
    """SVG numbers, user-agent versions, dates and loopback are not hosts: the vetoes must hold."""
    for text in ('"M -1.7.75.75 l 2,2"', 'Chrome/141.0.0.0 Safari/537.36',
                 '"2026.12.05"', 'url = "http://127.0.0.1:8014"'):
        assert code_private_text(text) == [], text


def test_detector_package_versions_are_not_addresses():
    """A four-segment release wears address clothes: a constraint or `@` glued
    before, a `-`/`_`-led number and a `version =` line are pin shapes, not hosts."""
    for text in ('opencv-python-headless==5.1.0.95', 'numpy>=2.1.0.5',
                 'scipy<=3.4.5.6', 'thing~=1.2.3.4', 'other!=4.5.6.7',
                 'left-pad@1.2.3.4', 'torch-2.1.0.0', 'torch_2.1.0.0',
                 'version = "5.1.0.95"', 'version="2.1.0.5"',
                 '"version": "3.4.5.6"', '__version__ = "1.2.3.4"',
                 'version = "203.0.113.7"'):
        assert code_private_text(text) == [], text


def test_detector_lock_and_pin_files_skip_the_ip_shape_only(tmp_path):
    """uv.lock and friends are version registries: quads there are releases by trade.
    The e-mail shape still judges the same file — the exemption is IPv4, by name."""
    for name in ('uv.lock', 'poetry.lock', 'Cargo.lock', 'package-lock.json',
                 'requirements-pinned.txt', 'requirements.txt'):
        spot = tmp_path / name
        spot.write_text('opencv-python-headless==5.1.0.95\nx = "80.90.110.23"\n',
                        encoding='utf-8')
        assert code_private_file(spot) == [], name
    spot = tmp_path / 'uv.lock'
    spot.write_text('vendor = "bob@widgetcorp.io"\n', encoding='utf-8')
    assert len(code_private_file(spot)) == 1


def test_detector_real_addresses_still_stop_beside_the_version_vetoes(tmp_path):
    """The vetoes must not swallow hosts: an address in a URL, after `host=` and
    in prose still stops, on the plain path and on a non-exempt file name."""
    for text in ('url = "http://80.90.110.23/api"', 'host=80.90.110.23',
                 'the pool 80.90.110.23 was drained'):
        got = code_private_text(text)
        assert len(got) == 1 and got[0]['level'] == CODE_PRIVATE_STOP, text
    spot = tmp_path / 'notes.md'
    spot.write_text('the pool 80.90.110.23 was drained\n', encoding='utf-8')
    got = code_private_file(spot)
    assert len(got) == 1 and got[0]['level'] == CODE_PRIVATE_STOP


def test_detector_e_mail_rules():
    """A real domain stops; example domains and GitHub noreply are the sanctioned shapes."""
    assert len(code_private_text('a = "bob@widgetcorp.io"')) == 1
    assert code_private_text('"bob@example.com" "x@users.noreply.github.com"') == []


def test_detector_e_mail_shapes_that_are_not_addresses():
    """Reserved TLDs, a file name after the @ and the WhatsApp JID are fixture shapes, not leaks."""
    for text in ('"hi@site.test" "a@b.test"', 'icon = "a@2x.jpg"',
                 '"380671234567@s.whatsapp.net"'):
        assert code_private_text(text) == [], text


def test_file_binary_is_skipped(tmp_path):
    """A NUL in the head — the file has no text, findings there would be noise."""
    spot = tmp_path / 'blob.bin'
    spot.write_bytes(b'\x89PNG\0\0\0 \x20.113.7\x00rest')
    assert code_private_file(spot) == []


def test_file_text_is_scanned_by_line(tmp_path):
    """Line numbers in findings point at the line that carries the trace."""
    spot = tmp_path / 'a.md'
    spot.write_text('clean\nhost 198.51.100.1 is fine\nbad 80.90.110.23\n', encoding='utf-8')
    got = code_private_file(spot)
    assert len(got) == 1 and got[0]['line'] == 3


def test_word_file_reads_the_denylist_without_the_shapes(tmp_path):
    """The tracked-file sweep wants words only: a shape in the same file stays out of it."""
    spot = tmp_path / 'private-words.txt'
    spot.write_text('AcmeCorp\n', encoding='utf-8')
    words = code_private_words(spot)
    one = tmp_path / 'notes.md'
    one.write_text('vendor AcmeCorp at 80.90.110.23\n', encoding='utf-8')
    assert len(code_private_word_file(one, words=words)) == 1
    assert len(code_private_file(one, words=words)) == 2


def test_tracked_files_are_the_index_list(tmp_path):
    """The guard walks what git tracks: staged files are in, untracked files are out."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    subprocess.run(['git', '-C', str(repo), 'init', '-q'], check=True)
    (repo / 'a.md').write_text('tracked\n', encoding='utf-8')
    (repo / 'b.py').write_text('tracked = True\n', encoding='utf-8')
    (repo / 'loose.md').write_text('untracked\n', encoding='utf-8')
    subprocess.run(['git', '-C', str(repo), 'add', 'a.md', 'b.py'], check=True)
    assert code_private_tracked_files(repo) == ['a.md', 'b.py']
    assert code_private_tracked_files(tmp_path / 'not-a-repo') == []


def test_words_and_shapes_add_up(tmp_path):
    """Both halves report: the file gave a word, the detector — its shape."""
    spot = tmp_path / 'private-words.txt'
    spot.write_text('AcmeCorp\n', encoding='utf-8')
    words = code_private_words(spot)
    got = code_private_text('vendor AcmeCorp at 80.90.110.23', words=words)
    assert len(got) == 2 and all(one['level'] == CODE_PRIVATE_STOP for one in got)
