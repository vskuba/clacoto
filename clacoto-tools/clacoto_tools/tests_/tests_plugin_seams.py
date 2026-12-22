"""
The public test seams a plugin suite copies: the fake systemctl, the card say, the acceptance lines.

Search: shared plugin test helpers, fake systemctl runner, hook card shape assertion,
Documentation: tests_isolation
never raises without base acceptance, api mismatch speaks one line, hook additionalContext extract,
cyrillic allowlist pattern loader, extension floors registration acceptance.

These are the mechanics the plugin suites used to retype one by one: the installer's recording
fake for `systemctl`, one HOOK-card shape assertion, the SessionStart acceptance that a base
older than the extension speaks one clear line and an absent base never raises, the allowlist
file parser of the cyrillic guards, the floors sign of an extension registration. The base
ships them once; a plugin's suite keeps only its domain — its unit names, its hook tables, its
name — and calls these for the rest. The plugin name and the plugin's own entry callable are
the parameters: nothing here names or knows a particular plugin.

The helpers are plain functions a test body calls (not fixtures), so a plugin's test reads like
the copy it replaces. `tests_isolation` stays what loads them; these add no state of their own
between tests.
"""
from pathlib import Path
from types import SimpleNamespace


def tests_plugin_seams_fake_systemctl():
    """A runner that records the calls and answers the state verbs; nothing real runs.

    Search: fake systemctl runner, systemd calls recorder, is-enabled is-active answers.

    Returns the `(run, calls)` pair: `run(args, **kwargs)` appends the argv list to `calls`
    and answers `is-enabled` with 'enabled\\n', `is-active` with 'active\\n', anything else
    with an empty stdout and returncode 0. The installer mechanics take `run` in place of
    the real `subprocess.run`; the test then reads `calls` back.

    Returns:
        (run, calls): the injected runner and the list it records every call into.
    """
    calls = []

    def run(args, **kwargs):
        calls.append(list(args))
        out = ''
        if 'is-enabled' in args:
            out = 'enabled\n'
        if 'is-active' in args:
            out = 'active\n'
        return SimpleNamespace(stdout=out, returncode=0)

    return run, calls


def tests_plugin_seams_hook_context(answer) -> str:
    """The `additionalContext` text of a hook answer; '' when the answer carries none.

    Search: hook additionalContext extract, hook answer context text, hookSpecificOutput read.

    One read of the Claude hook answer shape, the same in every plugin: a SessionStart answer
    speaks through `hookSpecificOutput.additionalContext`; every other answer is silent.
    """
    return (answer.get('hookSpecificOutput') or {}).get('additionalContext', '')


def tests_plugin_seams_no_base(monkeypatch):
    """Block every `clacoto.*` import for this test: the acceptance of a machine without the base.

    Search: no base import blocker, base absent import mock, clacoto import raises.

    The plugins' SessionStart checks must degrade to silence when the base is not installed;
    the test fakes that machine by refusing the import. Names outside the `clacoto.` subtree
    stand untouched.
    """
    import builtins

    real_import = builtins.__import__

    def _no_base(name, *args, **kwargs):
        if name.startswith('clacoto.'):
            raise ImportError('no base')
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, '__import__', _no_base)


def tests_plugin_seams_never_raises_without_base(check, monkeypatch):
    """The acceptance: with no base installed, the entry answers `{}` and never raises.

    Search: never raises without base acceptance, session start hook silent without base.

    Args:
        check: the plugin's entry callable — the SessionStart check the plugin's hook calls
            with the event payload; the acceptance calls it with `{}`.
        monkeypatch: the pytest fixture the blocker is installed through.
    """
    tests_plugin_seams_no_base(monkeypatch)
    assert check({}) == {}, 'without the base the entry must answer the empty dict, never raise'


def tests_plugin_seams_api_mismatch_speaks_one_line(plugin_name, check, bump=None):
    """The acceptance: a base older than the extension needs speaks one clear line naming the extension.

    Search: api mismatch speaks one line acceptance, min api level mismatch line test,
    extension name in the mismatch line.

    Args:
        plugin_name: the extension's name, the one the line must carry.
        check: the plugin's entry callable; the acceptance calls it with `{}`.
        bump: an optional callable the caller runs first — its own way to force the mismatch
            (raise the `min_api_level` it declares, or fake the base's answer line). Without
            it the caller is expected to have forced the mismatch already.
    """
    if bump is not None:
        bump()
    text = tests_plugin_seams_hook_context(check({}))
    assert plugin_name in text, f'the mismatch line must name the extension: {text!r}'
    assert 'API' in text, f'the mismatch line must say it is an API level problem: {text!r}'


def tests_plugin_seams_card_says_what_the_wiring_says(card, event, kind):
    """The card says what the wiring says: the HOOK card carries the event and the kind.

    Search: hook card shape assertion, card event kind check, dispatcher card agreement.

    Args:
        card: the hook module's `HOOK` dict.
        event: the event the dispatcher table runs this hook on.
        kind: the card's word for what the hook does; the table's own word may read
            differently — that is the plugin's call, the card just must not lie.
    """
    assert isinstance(card, dict), 'the hook module must carry a HOOK dict'
    assert card.get('event') == event, f'the card says {card.get("event")!r}, the wiring says {event!r}'
    assert card.get('kind') == kind, f'the card says {card.get("kind")!r}, the wiring says {kind!r}'


def tests_plugin_seams_allow_patterns(allow_file) -> list:
    """Glob patterns from an allowlist file: comments and blank lines are skipped.

    Search: allowlist patterns loader, cyrillic guard allowlist parse, glob patterns allow file.

    The loader both cyrillic guards share; the scan itself stays the owner's (the core
    tokenizes `.py`, an extension may scan every tracked text file).
    """
    lines = [raw.split('#', 1)[0].strip() for raw in Path(allow_file).read_text(encoding='utf-8').splitlines()]
    return [line for line in lines if line]


def tests_plugin_seams_floors_point_at_the_repository(extension, repo):
    """The registration sign of a plugin checkout: the floors are the repository's own floors.

    Search: extension floors point at repository acceptance, registration floors check,
    hooks scripts skills floors assertion.

    A wheel would degrade the floors to empty; in a checkout they must be the repository's
    `hooks/`, `scripts/` and `skills/` — the acceptance every plugin's registration test retyped.

    Args:
        extension: the plugin's registration dict (the `extension` object it registers).
        repo: the repository root the registration was read from.
    """
    root = Path(repo)
    assert Path(extension['hooks_floor']) == root / 'hooks'
    assert Path(extension['scripts_floor']) == root / 'scripts'
    assert Path(extension['skills']) == root / 'skills'
