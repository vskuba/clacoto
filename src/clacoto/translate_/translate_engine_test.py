"""`translate_engine_test`: the Google translation engine — offline, the network stubbed.

Strategy: `GoogleTranslator` is replaced by a stub recording what it was asked to translate,
so no request leaves the machine. The empty passthrough, the short-text single call, the
long-text line split and the network-error fallback are checked on it.
"""
import sys
from pathlib import Path

# pytest slips the directory of this file into sys.path; we unfold the paths the same way
# the layer modules do — the repository root first.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import clacoto.translate_.translate_engine as mod


# ————— the passthrough and the short text —————


def test_empty_text_passes_through(monkeypatch):
    """Empty or whitespace text is returned untouched, no translator built."""
    monkeypatch.setattr(mod, 'GoogleTranslator', _Stub)
    _Stub.built, _Stub.calls = 0, []

    assert mod.translate_text('') == ''
    assert mod.translate_text('   ') == '   '
    assert _Stub.built == 0


def test_short_text_uses_single_translate(monkeypatch):
    """A chunk under the limit goes through one translate() call."""
    monkeypatch.setattr(mod, 'GoogleTranslator', _Stub)
    _Stub.built, _Stub.calls = 0, []

    got = mod.translate_text('hello world', target='ru')

    assert got == 'ru:hello world'
    assert _Stub.built == 1
    assert _Stub.calls == [('translate', 'hello world')]


# ————— the long text split —————


def test_long_text_splits_along_lines(monkeypatch):
    """Over 4500 chars the text is split by lines and handed to translate_batch."""
    monkeypatch.setattr(mod, 'GoogleTranslator', _Stub)
    _Stub.built, _Stub.calls = 0, []
    text = '\n'.join(['line%d' % i for i in range(1000)])   # well over 4500 chars

    got = mod.translate_text(text)

    assert got == ['ru:line%d' % i for i in range(1000)]
    assert _Stub.calls[0][0] == 'translate_batch'
    assert _Stub.calls[0][1] == text.split('\n')


# ————— the network-error fallback —————


def test_network_error_returns_marked_text(monkeypatch):
    """A translator exception is logged and the text comes back marked, not raised."""
    monkeypatch.setattr(mod, 'GoogleTranslator', _Boom)
    logged = []
    monkeypatch.setattr(mod, 'logger_info', logged.append)

    got = mod.translate_text('hello')

    assert got == '[Error Translate]: hello'
    assert logged and 'translation error' in logged[0]


# ————— the old address answers —————


def test_old_translator_address_aliases_the_engine():
    """The former translator_.translator_ module and translate_text resolve here."""
    # COMPAT: the old path is imported on purpose — the alias finder must keep it answering.
    import clacoto.translator_.translator_ as old
    assert old is mod
    assert old.translate_text is mod.translate_text


# ── implementation details ──


class _Stub:
    """A GoogleTranslator stand-in: records the calls, prefixes the target language."""
    built = 0
    calls = []

    def __init__(self, source='auto', target='ru'):
        self.target = target
        _Stub.built += 1

    def translate(self, text):
        _Stub.calls.append(('translate', text))
        return f'{self.target}:{text}'

    def translate_batch(self, lines):
        _Stub.calls.append(('translate_batch', lines))
        return [f'{self.target}:{one}' for one in lines]


class _Boom:
    """A GoogleTranslator stand-in whose every call raises — the network is down."""
    def __init__(self, source='auto', target='ru'):
        pass

    def translate(self, text):
        raise RuntimeError('network down')

    def translate_batch(self, lines):
        raise RuntimeError('network down')
