"""
Log check over a window: only UNfamiliar error signatures.

Search: only unfamiliar error signatures in a log window, log check after deploy without the noise, new errors since the last check
Documentation: opensearch

Watching logs with eyes after every deploy — the road to fatigue and to missing things:
the noise (Jaeger without a key, legal RequestException) shields the new. Here — a check
without eyes: take error/critical over a window from all environments, compress the messages
into signatures, subtract the baseline of the known — print only the unfamiliar.
A new signature after a deploy = look here first.

## How the signature is compressed

uuid → `'u'`, numbers → `N`, quotes with content → `'x'`, plus the location from
`context.exception` — `[class @ file:line]` (without vendor/-paths). The same trouble with
different uuids/sums folds into one row.

## Indexes and environments

The index template `index_fmt` with `{env}` — from `OPENSEARCH_INDEX_FMT` in the project's
`.env.local` or from `--index-fmt`; the layer has no common default, empty — a refusal.

## Baseline

The baseline — the project's file, it does not get into the common layer: the path is set by
`--known` or `OPENSEARCH_LOGWATCH_KNOWN`; neither of the two — a check without a baseline.
Rows `regex_service|fragment`. Found something new, convinced it is legal — you append a
row (`--add`) and it does not make noise anymore. The format — `logwatch_known.example.txt`
next to the module.

## What is here

* `opensearch_logwatch_sig(src)` — the signature of one hit (service, signature);
* `opensearch_logwatch(...)` — the check; return {'new','new_by_env','known','samples'}:
  counters of the new and known signatures + the number of taken hits by indexes;
  `new_by_env` — the new signatures separately for each environment.
* `opensearch_logwatch_lines(got, envs)` — printing the summary: with several environments
  the environment in brackets, `[stage acme-api-gateway]`, with one — as before, `[svc]`
  (defect 2026-12-05: without env the row "where it happened" was obtained with six requests).

⚠ The window and size — on one: with `size` less than the number of window events the unseen part
silently will not get into the statistics (there is no aggregation here, this is a sample).
⚠ The level is taken from `jsonPayload.logLevel.keyword` — the honest one, not from severity.

CLI:

    # OPENSEARCH_INDEX_FMT (or --index-fmt) are set in the project
    python3 -m opensearch_.opensearch_logwatch --window 2h
    python3 -m opensearch_.opensearch_logwatch --index-fmt 'myapp-{env}-app-*' \
        --known /path/to/project/logwatch_known.txt --add 'my-service|Some Exception'

Exit code: 0 — clean, 3 — there are unfamiliar signatures.
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

from clacoto_tools.config_.config_ import config_get
from clacoto_tools.opensearch_.opensearch_ import opensearch_hits

# The baseline lives in the project: the path comes from OPENSEARCH_LOGWATCH_KNOWN or
# --known; the row format — in logwatch_known.example.txt next to the module. The
# constant stays as a caller/test pin; the environment is read at call time.
KNOWN_FILE = ''
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_NUM = re.compile(r'\b\d+\b')
_QUOT = re.compile(r"[\"'`][^\"'`]{0,60}[\"'`]")


def opensearch_logwatch_sig(src: dict) -> tuple:
    """The signature of a hit: (service, normalized message + location).

    Search: signature of a log hit, service plus normalized message and location, dedupe identical errors from logs,
    normalize an error message to its kind
    """
    jp = src.get('jsonPayload', {})
    msg = jp.get('message') or ''
    s = _QUOT.sub("'x'", _UUID.sub("'u'", msg))
    s = ' '.join(_NUM.sub('N', s).split())[:130]
    loc = ''
    ctx = jp.get('context')
    if isinstance(ctx, str) and ctx.startswith('{'):
        try:
            exc = json.loads(ctx).get('exception', {})
            if exc:
                f = (exc.get('file') or '').split('/vendor/')[-1].split('/usr/src/app/')[-1]
                loc = f" [{exc.get('class', '?')} @ {f}:{exc.get('line', '?')}]"
        except (ValueError, AttributeError):
            pass
    return jp.get('serviceName') or '?', s + loc


def opensearch_logwatch(window: str = '2h', envs=('prod', 'stage', 'dev'),
                        index_fmt: str = '', levels=('ERROR', 'CRITICAL'), known_file: str = '',
                        size: int = 1500, env: dict | None = None) -> dict:
    """A log check over a window by environments, minus the baseline.

    Search: how many errors per night; how many errors per hour; a summary of errors
    by services over a window; watching for new errors in the logs (the check is called on
    a schedule); what is new in the logs after a deploy.

    Args:
        window: the span for the range (`2h`, `30m`, `1d`) — is written as `now-<window>`.
        envs: the environment names; the index is built from `index_fmt`.
        index_fmt: the index template with `{env}`; empty — `OPENSEARCH_INDEX_FMT`,
            and if that is empty — a refusal (the layer has no common default).
        levels: the logLevel levels.
        known_file: the baseline; empty — `OPENSEARCH_LOGWATCH_KNOWN`, there empty —
            a check without a baseline.
        size: the ceiling of hits per index (the window and size — on one, see the docstring).
        env: the opensearch_ config (cookie session); empty — the module default.

    Returns:
        {'new': Counter{(svc, sig): n}, 'new_by_env': Counter{(env, svc, sig): n},
         'known': Counter{key: n}, 'samples': {index: taken hits}}.
        `new_by_env` — the same statistics, but the signatures do not merge between
        environments: for the same trouble in prod and stage the counters stay separate.
    """
    fmt = index_fmt or config_get('OPENSEARCH_INDEX_FMT')
    if not fmt:
        raise SystemExit("the index template is not set: index_fmt=/--index-fmt or "
                         "OPENSEARCH_INDEX_FMT in the project's .env.local — the layer has no common default")
    query = json.dumps({'bool': {'filter': [
        {'terms': {'jsonPayload.logLevel.keyword': list(levels)}},
        {'range': {'timestamp': {'gte': f'now-{window}'}}},
    ]}})
    known = _known(known_file)
    new, new_by_env, tot_known, samples = Counter(), Counter(), Counter(), {}
    for name in envs:
        index = fmt.format(env=name)
        hits = opensearch_hits(index, query, env, sort='timestamp', size=size)
        samples[index] = len(hits)
        for h in hits:
            key = opensearch_logwatch_sig(h.get('_source', h))
            for n, (bsvc, bfrag) in enumerate(known):
                if re.search(bsvc, key[0]) and bfrag.strip() in key[1]:
                    tot_known[f'{bsvc}|{bfrag}'] += 1
                    break
            else:
                new[key] += 1
                new_by_env[(name,) + key] += 1
    return {'new': new, 'new_by_env': new_by_env, 'known': tot_known, 'samples': samples}


def opensearch_logwatch_lines(got: dict, envs=()) -> list:
    """The signature rows of the summary: with several environments — with the env in brackets.

    Search: signature rows with environment in brackets, error signature summary rows, counts per new error

    One signature found in two environments — two rows with their own counters:
    "where exactly it happened" must be readable from the output, not from asking
    each environment in turn (defect 2026-12-05: a stage-only api-gateway error
    was searched with six requests). One environment — the former compact row `[svc]`.
    """
    if len(tuple(envs)) > 1:
        return [f'{n:6}  [{env} {svc}]  {sig[:110]}'
                for (env, svc, sig), n in got.get('new_by_env', Counter()).most_common(40)]
    return [f'{n:6}  [{svc}]  {sig[:110]}' for (svc, sig), n in got['new'].most_common(40)]


def _known(path: str = '') -> list:
    path = path or KNOWN_FILE or config_get('OPENSEARCH_LOGWATCH_KNOWN')
    if not path or not Path(path).is_file():
        return []
    return [tuple(l.strip().split('|', 1)) for l in open(path, encoding='utf-8')
            if '|' in l]


if __name__ == '__main__':
    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('--window', default='2h')
    _P.add_argument('--envs', default='prod,stage,dev')
    _P.add_argument('--index-fmt', default='',
                    help='the template with {env}; by default OPENSEARCH_INDEX_FMT, there empty — a refusal')
    _P.add_argument('--known', default='',
                    help='the baseline file; by default OPENSEARCH_LOGWATCH_KNOWN, there empty — without a baseline')
    _P.add_argument('--size', type=int, default=1500)
    _P.add_argument('--add', default='', help='the row `service|fragment` into the baseline and exit')
    _C = _P.parse_args()
    if _C.add:
        _known_file = _C.known or KNOWN_FILE or config_get('OPENSEARCH_LOGWATCH_KNOWN')
        if not _known_file:
            raise SystemExit('--add: the baseline file is not set (--known or OPENSEARCH_LOGWATCH_KNOWN)')
        with open(_known_file, 'a', encoding='utf-8') as fh:
            fh.write(_C.add.rstrip('\n') + '\n')
        print(f'appended to {_known_file}')
        raise SystemExit(0)
    envs = tuple(e for e in _C.envs.split(',') if e)
    got = opensearch_logwatch(_C.window, envs, _C.index_fmt, known_file=_C.known, size=_C.size)
    for line in opensearch_logwatch_lines(got, envs):
        print(line)
    if not got['new']:
        print(f"(clean: nothing new in {_C.window}; known: "
              f"{sum(got['known'].values())})")
    print('# known:', ', '.join(f'{k}={v}' for k, v in got['known'].most_common(8)) or 'none')
    raise SystemExit(3 if got['new'] else 0)
