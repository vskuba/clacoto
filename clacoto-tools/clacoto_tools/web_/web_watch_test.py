"""Tests of `web_watch`: assembling the JS body of the journal and parsing the CLI — offline, the browser is substituted.

`web_drive_page` (login + Chromium) is substituted with a trap on the arguments: what is
checked is what `web_watch` composes itself — the JSON insert of the selectors, the step
blocks with the journal zeroed, the MutationObserver trap with the old value, and the parsing
of `--init "file|name|argument"` in `__main__` (via `runpy`, the same process).
"""
import json
import runpy
import sys

import pytest

import clacoto_tools.web_.web_drive_page as page_mod
import clacoto_tools.web_.web_watch as mod
from clacoto_tools.web_.web_watch import web_watch


@pytest.fixture
def captured(monkeypatch):
    """The page substitution: gather the arguments of `web_drive_page` and return a dummy `value`."""
    box = {}

    def fake(url, script, *, login=None, init=None, chrome='', size=()):
        box.update(url=url, script=script, login=login, init=init,
                   chrome=chrome, size=size)
        return {'value': {'before': {}, 'steps': []}}
    monkeypatch.setattr(mod, 'web_drive_page', fake)
    return box


# ————— assembling the JS body —————

def test_watch_selectors_are_valid_json_inside_script(captured):
    """The tuple of selectors is inserted as an array from which the JS reads the same strings."""
    result = web_watch('https://p/panel', ('#a', '.b c'))

    assert _sel_json(captured['script']) == ['#a', '.b c']
    # the answer is exactly the page's `value`, without the login/console shell
    assert result == {'before': {}, 'steps': []}


def test_unicode_and_quotes_in_selector_survive_injection(captured):
    """Cyrillic is not escaped into unicode escapes, quotes are escaped: the JS string stays a string.
    The Cyrillic selector stays Cyrillic: it is data, the non-ASCII passthrough itself."""
    sel = 'input[placeholder="Key"]'
    web_watch('https://p', [sel])

    script = captured['script']
    assert _sel_json(script) == [sel]
    assert '\\u041a' not in script  # ensure_ascii=False: live text, not a \u-escape


def test_step_blocks_reset_log_and_record_outcome(captured):
    """Each step: zero the journal, run the code, set down the caption+snapshot; the order lives."""
    web_watch('https://p', ['#x'], steps=[
        {'step': 'first', 'js': 'click(q("#one"))'},
        {'step': 'two', 'js': 'await wait(() => ready());'},
    ])
    script = captured['script']

    # the template's trailing `;` doubles at a step with its own `;` — no harm to syntax
    assert ('log.length = 0; click(q("#one"));\nsteps.push({step: "first", '
            'changes: log.slice(), visible: sum()});') in script
    assert 'log.length = 0; await wait(() => ready());;\nsteps.push' in script
    assert 'steps.push({step: "two", changes: log.slice(), visible: sum()});' in script
    assert script.index('click(q("#one"))') < script.index('await wait(')
    assert script.count('log.length = 0;') == 2  # one reset per step


def test_step_without_label_pushes_empty_caption(captured):
    """A step without a caption — an empty string in `step`, not `undefined` in the report."""
    web_watch('https://p', ['#x'], steps=[{'js': 'go();'}])

    assert 'steps.push({step: "", changes: log.slice(), visible: sum()});' \
        in captured['script']


def test_no_steps_body_unchanged_but_before_still_taken(captured):
    """Without steps: `steps` is empty, but the `before` snapshot and the observers stay."""
    web_watch('https://p', ['#x'])
    script = captured['script']

    assert 'steps.push' not in script
    assert 'const before = sum();' in script
    # the observers are hung BEFORE the snapshot — otherwise the very first change is missed
    assert script.index('MutationObserver') < script.index('const before = sum();')


def test_observers_record_old_values(captured):
    """The trap keeps `attributeOldValue`: without it `was` in the entries is forever null."""
    web_watch('https://p', ['#x'])

    assert '{attributes: true, attributeOldValue: true}' in captured['script']


def test_page_kwargs_forwarded(captured):
    """src is positional, login/init/chrome/size — to the page's shell as is."""
    init = {'file': 'https://p/page.mjs', 'name': 'initPage'}
    web_watch('https://p/panel', ['#a'], login=False, init=init,
              chrome='/bin/ch', size=(1440, 900))

    assert captured['url'] == 'https://p/panel'
    assert captured['login'] is False and captured['init'] == init
    assert captured['chrome'] == '/bin/ch' and captured['size'] == (1440, 900)


# ————— the CLI (`__main__`) —————

@pytest.fixture
def cli(monkeypatch, capsys):
    """The same process: the page substitution in the source module (the from-import re-pulls it)."""
    box = {}

    def fake(url, script, *, login=None, init=None, chrome='', size=()):
        box.update(url=url, login=login, init=init, steps_seen=script.count('steps.push'))
        return {'value': {'ok': True, 'why': 'the display rule:grid overrides'}}
    monkeypatch.setattr(page_mod, 'web_drive_page', fake)
    return box


def test_cli_repeats_become_watches_and_steps(monkeypatch, capsys, cli):
    """`--watch`/`--step` follow the repeats; a step from the CLI — the caption equals the code; output is JSON in live text."""
    out = _run_cli(monkeypatch, capsys, 'https://p/x',
                   '--watch', '#a', '--watch', '.b', '--step', 'go();')

    assert cli['url'] == 'https://p/x' and cli['steps_seen'] == 1
    # `init` is empty → None, not an empty dict (the shell expects auto-find on None)
    assert cli['init'] is None
    assert json.loads(out) == {'ok': True, 'why': 'the display rule:grid overrides'}


def test_cli_init_two_parts(monkeypatch, capsys, cli):
    """"file|name" without an argument — two keys, `argument` absent."""
    _run_cli(monkeypatch, capsys, 'https://p', '--watch', '#a',
             '--init', 'page.mjs|initPage')

    assert cli['init'] == {'file': 'page.mjs', 'name': 'initPage'}


def test_cli_init_argument_keeps_pipes(monkeypatch, capsys, cli):
    """The third segment is not cut further: the argument itself can carry a `|`."""
    _run_cli(monkeypatch, capsys, 'https://p', '--watch', '#a',
             '--init', 'page.mjs|init|env=stage|fast')

    assert cli['init'] == {'file': 'page.mjs', 'name': 'init', 'argument': 'env=stage|fast'}


def test_cli_watch_is_required(monkeypatch, capsys, cli):
    """Without `--watch` there is nothing to watch — the CLI must refuse, not run an empty body."""
    with pytest.raises(SystemExit) as e:
        _run_cli(monkeypatch, capsys, 'https://p')

    assert e.value.code != 0 and cli == {}


def test_cli_init_single_token_rejects_cleanly(monkeypatch, capsys, cli):
    """One word without a `|` — a typo, we expect a SystemExit with a hint, not a traceback."""
    with pytest.raises(SystemExit) as stop:
        _run_cli(monkeypatch, capsys, 'https://p', '--watch', '#a', '--init', 'page.mjs')
    assert stop.value.code == 2
    assert 'file|name' in capsys.readouterr().err


def _sel_json(script):
    """The selectors actually inserted into `const sel = ...;`, parsed back out of the JS."""
    line = [l for l in script.splitlines() if l.startswith('const sel = ')][0]
    return json.loads(line[len('const sel = '):].rstrip(';'))


def _run_cli(monkeypatch, capsys, *argv):
    # drop the already imported module, otherwise runpy warns about a double import
    monkeypatch.delitem(sys.modules, 'clacoto_tools.web_.web_watch', raising=False)
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.web_.web_watch', *argv])
    runpy.run_module('clacoto_tools.web_.web_watch', run_name='__main__')
    return capsys.readouterr().out
