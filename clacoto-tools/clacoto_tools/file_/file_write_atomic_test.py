"""Tests for `file_write_atomic`: whole-file writes that no reader catches half-done.

Mode keeping (the config-editor half), fresh-file defaults (the cache half), newline fidelity
and the temp-file cleanup are each pinned on `tmp_path`; a stumbled replace must leave the
old file byte-intact with no `.file_write-` litter behind.
"""
import os
import stat

import pytest

from clacoto_tools.file_.file_write_atomic import file_write_atomic


def test_file_write_atomic_creates_a_new_file(tmp_path):
    """A path that does not exist yet lands whole, with the default mode."""
    target = tmp_path / 'model.json'
    file_write_atomic(str(target), '{"a": 1}')
    assert target.read_text(encoding='utf-8') == '{"a": 1}'
    assert not list(tmp_path.glob('.file_write-*'))


def test_file_write_atomic_new_file_uses_the_umask(tmp_path):
    """A new file gets the ordinary `0o666 & ~umask`, not mkstemp's private 0600."""
    old = os.umask(0o027)
    try:
        target = tmp_path / 'ordinary.json'
        file_write_atomic(str(target), '{}')
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o640


def test_file_write_atomic_explicit_mode_is_used_for_a_secret(tmp_path):
    """An explicit 0600 creates the secret with that mode, even under a loose umask."""
    old = os.umask(0)
    try:
        target = tmp_path / 'secret.json'
        file_write_atomic(str(target), '{"token": "x"}', mode=0o600)
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600


def test_file_write_atomic_explicit_mode_overrides_an_existing_mode(tmp_path):
    """An existing wider file becomes private when the caller asks for 0600."""
    target = tmp_path / 'secret.json'
    target.write_text('old', encoding='utf-8')
    os.chmod(target, 0o644)
    file_write_atomic(str(target), 'new', mode=0o600)
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o600


def test_file_write_atomic_keeps_the_mode_of_an_existing_file(tmp_path):
    """An executable script stays executable through the replace."""
    target = tmp_path / 'run.sh'
    target.write_text('#!/bin/sh\necho old\n', encoding='utf-8')
    os.chmod(target, 0o755)
    file_write_atomic(str(target), '#!/bin/sh\necho new\n')
    assert target.read_text(encoding='utf-8') == '#!/bin/sh\necho new\n'
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o755


def test_file_write_atomic_keeps_newlines_byte_for_byte(tmp_path):
    """CRLF inside the text is data, not something to translate."""
    target = tmp_path / 'cfg.txt'
    file_write_atomic(str(target), 'one\r\ntwo\r\n')
    assert target.read_bytes() == b'one\r\ntwo\r\n'


def test_file_write_atomic_replaces_in_one_step(tmp_path, monkeypatch):
    """A reader between the write and the replace sees either the old text or the new one."""
    target = tmp_path / 'state.json'
    file_write_atomic(str(target), 'old')
    seen = []
    real_replace = os.replace

    def peek(src, dst):
        seen.append(target.read_text(encoding='utf-8'))   # the target still holds the old text
        real_replace(src, dst)

    monkeypatch.setattr(os, 'replace', peek)
    file_write_atomic(str(target), 'new')
    assert seen == ['old']
    assert target.read_text(encoding='utf-8') == 'new'


def test_file_write_atomic_leaves_no_temp_when_the_write_stumbles(tmp_path, monkeypatch):
    """A failed replace: the target keeps its bytes, the temp sibling is removed."""
    target = tmp_path / 'state.json'
    file_write_atomic(str(target), 'old')

    def refuse(src, dst):
        raise OSError('replace refused')

    monkeypatch.setattr(os, 'replace', refuse)
    with pytest.raises(OSError, match='replace refused'):
        file_write_atomic(str(target), 'new')
    assert target.read_text(encoding='utf-8') == 'old'
    assert not list(tmp_path.glob('.file_write-*'))


def test_file_replace_alias_still_writes_atomic(tmp_path, monkeypatch):
    """`file_replace._text_write_atomic` is the old name over the same mechanics."""
    from clacoto_tools.file_.file_replace import _text_write_atomic

    target = tmp_path / 'cfg.sh'
    target.write_text('old\n', encoding='utf-8')
    os.chmod(target, 0o700)
    calls = []
    monkeypatch.setattr('clacoto_tools.file_.file_replace.file_write_atomic',
                        lambda path, text: calls.append((path, text)))
    _text_write_atomic(str(target), 'new\n')
    assert calls == [(str(target), 'new\n')]
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o700   # untouched by the fake
