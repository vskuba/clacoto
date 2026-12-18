"""The precheck report: the finding vocabulary and the rendering of findings in words.

Search: precheck report rendering, findings in words, stop findings count, deploy report leaf.

A leaf of the deploy package. `deploy_precheck` imports the checks (smoke, hooks, integrate)
at load, and the CLIs of those checks render their findings through this module — importing
the renderer back from `deploy_precheck` would close the ring. The finding shape
(`check`, `level`, `where`, `what`), the strictness levels, the section order and the
per-check display cap live here; `deploy_precheck` keeps every name at its historical
`deploy_precheck_*` address, so consumers do not change their imports.
"""

# Strictness levels. ⚠ Only `stop` may hold a deploy: a set that fires on guesses
# gets switched off entirely — and real findings go away with the guesses.
DEPLOY_PRECHECK_STOP = 'stop'
DEPLOY_PRECHECK_LOOK = 'look'

# Order of checks in the report. ⚠ The names are short: `--only`/`--skip` use them too.
DEPLOY_PRECHECK_ORDER = ('cyrillic', 'lint', 'debt', 'env', 'alias', 'docs', 'isolation', 'api',
                         'lock',
                         'layers', 'eco', 'channels', 'surface',
                         'js', 'migrations', 'collate',
                         'pages', 'dead', 'instead', 'keys', 'smoke', 'private', 'commits', 'plugin',
                         'hooks', 'memory')

# How many findings to show per check: the rest as a count. ⚠ Long reports are read
# diagonally, and the first finding shown usually explains the rest.
DEPLOY_PRECHECK_SHOW = 8


def deploy_report_format(found, show=DEPLOY_PRECHECK_SHOW) -> str:
    """Findings in words. Empty — the checks passed.

    Search: the precheck findings as text; pre-deploy output in words.
    """
    if not found:
        return 'Pre-deploy checks passed.'

    out = []

    for name in DEPLOY_PRECHECK_ORDER:
        rows = [one for one in found if one['check'] == name]
        if not rows:
            continue

        notes = [one for one in rows if not one['level']]
        real = [one for one in rows if one['level']]

        if not real:
            out.append(f"  {name}: {notes[0]['what']}")
            continue

        stop = sum(1 for one in real if one['level'] == DEPLOY_PRECHECK_STOP)
        mark = '✗' if stop else '·'
        out.append(f"\n{mark} {name} — {len(real)} findings"
                   + (f', of them stop {stop}' if stop else ''))

        for one in real[:show]:
            place = f"{one['where']}: " if one['where'] else ''
            out.append(f"    {one['level']:6} {place}{one['what']}")

        if len(real) > show:
            out.append(f"    … and {len(real) - show} more")

    stopped = deploy_report_stopped(found)
    out.append(f"\n{'✗ Deploy is held' if stopped else '· No blocking findings'}"
               f": {stopped} stop findings.")

    return '\n'.join(out)


def deploy_report_stopped(found) -> int:
    """How many findings hold the deploy. Zero — you can deploy.

    Search: how many findings block the deploy, is the deploy held, stop findings count.
    """
    return sum(1 for one in found if one.get('level') == DEPLOY_PRECHECK_STOP)
