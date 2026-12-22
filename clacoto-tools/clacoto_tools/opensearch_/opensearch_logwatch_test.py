"""Tests of logwatch: the env in the signature with several environments, separate counters (no network)."""
import runpy
import sys
from collections import Counter

import pytest

import clacoto_tools.opensearch_.opensearch_ as generic
import clacoto_tools.opensearch_.opensearch_logwatch as lw


def test_logwatch_new_by_env_counts_per_env(monkeypatch):
    """One signature in two environments — in new a common counter, in new_by_env — separate ones."""
    monkeypatch.setattr(lw, 'KNOWN_FILE', '')
    gw = 'acme-api-gateway'
    monkeypatch.setattr(lw, 'opensearch_hits', _hits_by_index({
        'acme-prod-fpm-*': [_hit(gw)],
        'acme-stage-fpm-*': [_hit(gw), _hit(gw), _hit('acme-notification')],
    }))
    got = lw.opensearch_logwatch('2h', ('prod', 'stage'), 'acme-{env}-fpm-*')
    (svc, sig), n = got['new'].most_common(1)[0]
    assert svc == gw and n == 3
    assert got['new_by_env'][('stage', gw, sig)] == 2
    assert got['new_by_env'][('prod', gw, sig)] == 1
    assert got['samples'] == {'acme-prod-fpm-*': 1, 'acme-stage-fpm-*': 3}


def test_logwatch_index_format_is_read_at_call_time(monkeypatch):
    """OPENSEARCH_INDEX_FMT set after the module import is honoured when the caller names no template."""
    seen = []
    monkeypatch.setenv('OPENSEARCH_INDEX_FMT', 'acme-{env}-app-*')
    monkeypatch.setattr(lw, 'KNOWN_FILE', '')
    monkeypatch.setattr(lw, 'opensearch_hits',
                        lambda index, query, env=None, **kw: seen.append(index) or [])

    lw.opensearch_logwatch('2h', ('prod',), '', known_file='')

    assert seen == ['acme-prod-app-*']


def test_logwatch_known_env_read_at_call_time(tmp_path, monkeypatch):
    """OPENSEARCH_LOGWATCH_KNOWN set after the module import is still honoured."""
    known = tmp_path / 'known.txt'
    known.write_text('svc|bad\n', encoding='utf-8')
    monkeypatch.setattr(lw, 'KNOWN_FILE', '')
    monkeypatch.delenv('OPENSEARCH_LOGWATCH_KNOWN', raising=False)
    monkeypatch.setenv('OPENSEARCH_LOGWATCH_KNOWN', str(known))

    assert lw._known() == [('svc', 'bad')]


def test_lines_multi_env_put_env_in_brackets():
    """The summary row with two environments: `[stage svc]` — "where" is readable from the output."""
    got = {'new': Counter({('svc', 'sig'): 3}),
           'new_by_env': Counter({('stage', 'svc', 'sig'): 2, ('prod', 'svc', 'sig'): 1})}
    lines = lw.opensearch_logwatch_lines(got, ('prod', 'stage'))
    assert lines[0].startswith('     2') and '[stage svc]' in lines[0]
    assert any('[prod svc]' in l for l in lines)


def test_lines_single_env_keeps_compact():
    """One environment — the former format `[svc]`, without the env prefix."""
    got = {'new': Counter({('svc', 'sig'): 3}), 'new_by_env': Counter()}
    [line] = lw.opensearch_logwatch_lines(got, ('prod',))
    assert line == '     3  [svc]  sig'


def test_cli_multi_env_marks_env(monkeypatch, capsys):
    """`watch --envs dev,stage`: the stage-only signature is marked with the env, rc 3."""
    gw = 'acme-api-gateway'
    code, out = _cli(monkeypatch, capsys, 'dev,stage',
                     {'acme-stage-fpm-*': [_hit(gw)] * 560})
    assert code == 3
    assert '[stage acme-api-gateway]' in out
    assert 'dev acme-api-gateway' not in out  # an empty environment does not add rows


def test_cli_single_env_stays_clean(monkeypatch, capsys):
    """`watch --envs stage`: without the env prefix — one env is known anyway."""
    code, out = _cli(monkeypatch, capsys, 'stage',
                     {'acme-stage-fpm-*': [_hit('acme-notification')]})
    assert code == 3
    assert '[acme-notification]' in out
    assert 'stage acme' not in out


def test_cli_clean_output_unchanged(monkeypatch, capsys):
    """Clean — the former summary and rc 0, the env is not involved here."""
    code, out = _cli(monkeypatch, capsys, 'dev,stage', {})
    assert code == 0
    assert 'clean' in out


def _hit(svc, msg='Exception happen in queue N'):
    return {'_source': {'jsonPayload': {'serviceName': svc, 'message': msg,
                                        'logLevel': 'ERROR'}}}


def _hits_by_index(mapping):
    """Hits by index: index_fmt is already expanded into the environment names."""
    def fake(index, query, env=None, **kw):
        return mapping.get(index, [])
    return fake


def _cli(monkeypatch, capsys, envs, mapping):
    """A CLI run of the module (like the project wrapper via runpy), the hits — a stand-in by indexes."""
    monkeypatch.delenv('OPENSEARCH_LOGWATCH_KNOWN', raising=False)
    monkeypatch.delenv('OPENSEARCH_INDEX_FMT', raising=False)
    # like the project wrapper: the module is executed again with run_name='__main__';
    # the entry from sys.modules is removed so that runpy does not warn about a second pass
    sys.modules.pop('clacoto_tools.opensearch_.opensearch_logwatch', None)
    monkeypatch.setattr(generic, 'opensearch_hits', _hits_by_index(mapping))
    monkeypatch.setattr(sys, 'argv', ['opensearch_logwatch', '--index-fmt',
                                      'acme-{env}-fpm-*', '--envs', envs])
    with pytest.raises(SystemExit) as ex:
        runpy.run_module('clacoto_tools.opensearch_.opensearch_logwatch', run_name='__main__')
    return ex.value.code, capsys.readouterr().out
