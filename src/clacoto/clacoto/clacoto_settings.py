"""The core side of the settings store: the `cct settings` command and the journalled setter.

Search: cct settings command, change a setting with journal, settings facade public api,
setting.set journal event, settings page save endpoint, who changed a setting.

The store itself is universal (`config_/config_setting.py` — the registry, the precedence, the
sparse file, the locks); this facade is the entrance allowed to reach the journal (rule 8):
every stored change answered through here writes one `setting.set` event per real change — the
key, the effective old and new values, who asked (cli/dashboard). The write stays the store's
(validated, all-or-nothing, etag-guarded); journaling is failure-soft — a journal that cannot
be written never cancels a stored change, and under pytest the journal's own guard keeps the
real journal silent. The dashboard's settings page calls `clacoto_settings_state` and
`clacoto_settings_set` (the frozen names of API level 13); the CLI renders through the store's
own text so both read alike.

    cct settings                                # the whole table, one line per knob
    cct settings list --tab memory
    cct settings get memory.similarity          # `value<TAB>source`
    cct settings set memory.similarity 0.85
    cct settings reset memory.similarity
    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_settings list
"""
import sys

from clacoto_tools.config_.config_setting import (SETTING_SET_KIND, config_setting_cli,
                                            config_setting_state)

# The core half of the setter is imported at call time (the store answers without it): a store
# read never needs the journal, only a write does.
_CLACOTO_SETTINGS_WHO_CLI = 'cli'


def clacoto_settings_state(tab: str = '', env=None) -> dict:
    """Every knob with its value and source — the whole payload of the settings page.

    Search: settings page data public api, settings registry with sources, settings etag

    Returns:
        dict: the store's state (`etag`, `rows` with `value`/`source`/`bounds`/`shadowed`/
        `meta`…, `tabs`, `orphaned`); `tab` narrows the rows to one page tab. Reads — no
        event, no write; the etag rides along for the save that follows.
    """
    state = config_setting_state(env=env)
    if tab:
        state = dict(state, rows={key: row for key, row in state['rows'].items()
                                  if row['tab'] == str(tab)})
    return state


def clacoto_settings_set(changes, who: str = '', etag: str = '', env=None) -> dict:
    """Store a batch of settings through the store and journal one event per real change.

    Search: store a setting and journal it, setting.set event per change, settings save api,
    settings etag conflict answer.

    Args:
        changes: `{key: value}`; a None value resets that key to its default.
        who: who asked — `dashboard` / `cli`; empty — `cli`.
        etag: the file version the caller read; a stale one refuses the batch (conflict).
        env: the environment the precedence reads; None — `os.environ`.

    Returns:
        dict: the store's answer (`ok`, `errors`, `conflict`, `changed`, `state`, `etag`) —
        `changed` lists what actually moved, and each of those got one `setting.set` event.
    """
    from clacoto_tools.config_.config_setting import config_setting_set  # noqa: PLC0415 — the store
    answer = config_setting_set(changes, who=who, etag=etag, env=env)
    _clacoto_settings_journal(answer.get('changed') or [], who)
    return answer


def clacoto_settings_reset(key: str, who: str = '', etag: str = '', env=None) -> dict:
    """One knob back to its declared default, journalled like any other change.

    Search: reset a setting public api, restore default setting journal.
    """
    return clacoto_settings_set({key: None}, who=who, etag=etag, env=env)


def _clacoto_settings_journal(changed, who: str) -> None:
    """One `setting.set` event per changed key; a journal that cannot be write never cancels.

    Search: setting.set journal event payload, journal a settings change old new who.

    No explicit path: the journal's own guard (the pytest rule, the off switch) decides the
    target — a test run writes no real journal, a live command writes the machine's one.
    """
    if not changed:
        return
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append  # noqa: PLC0415 — writes
    for row in changed:
        try:
            clacoto_journal_append(SETTING_SET_KIND,
                                   {'repo': 'clacoto', 'key': row['key'], 'old': row['old'],
                                    'new': row['new'], 'stored': row['stored'],
                                    'source': row['source_after'], 'shadowed': row['shadowed'],
                                    'env_raw': row['env_raw'], 'reset': row['reset'],
                                    'who': str(who or _CLACOTO_SETTINGS_WHO_CLI)})
        except Exception:                               # noqa: BLE001 — history, not a gate
            pass


def _main(argv=None) -> int:
    """`cct settings …`: the store renders the lines, this entrance adds the journal.

    Search: settings cli dispatch, cct settings journal cli.
    """
    return config_setting_cli(argv,
                              apply=lambda changes: clacoto_settings_set(
                                  changes, who=_CLACOTO_SETTINGS_WHO_CLI))


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))
