"""
RabbitMQ clusters: an overview of queues across prod/stage/dev in one call.

Search: rabbitmq overview across prod stage and dev, queues of all environments in one call, fleet of rabbit clusters
Documentation: rabbitmq

Cloud consoles are built differently from the docker-rabbitmq of `rabbitmq_`:
each environment has **its own host and its own set of credentials** (production
ones give 401 on dev/stage, and that is a silent "no access", not a hint), and
also the global `/api/queues` without a vhost is not answered by prod (401),
while per-vhost works — the module takes the second path. All of this was felt
out over three evenings of manual curl while cleaning up zombie queues
(November 2026); here it is — so that one run replaces scripts in /tmp.

## What is here

* `rabbitmq_fleet_conf` — the config of accesses (env file `~/.config/rabbitmq_mgmt.json`);
* `rabbitmq_fleet_vhosts` — the list of vhosts of an environment;
* `rabbitmq_fleet_queues` — the list of vhost queues (name/ready/consumers);
* `rabbitmq_fleet_scan` — a walk over `envs × vhosts` with a dry run of a pattern:
  it marks what `queue:remove <vhost> --pattern=...` would erase (the same PCRE look
  `/^dod/` is accepted as is), and the `--zombies` mode — zero consumers.

⚠ The dry run removes nothing — removal is only by the deploy job
(`vendor/bin/rabbit queue:remove` in a helm hook); that is how the owner decided historically.

## Config `~/.config/rabbitmq_mgmt.json`

    {
      "prod":  {"host": "rabbitmq.example.com",      "user": "...", "password": "***"},
      "stage": {"host": "rabbitmq.stage.example.com", "user": "...", "password": "***"},
      "dev":   {"host": "rabbitmq.dev.example.com",   "user": "...", "password": "***"}
    }

⚠ The console certificates are internal — for https the TLS check is disabled
(see `rabbitmq_mgmt_request`, scheme='https').

CLI:

    # what the pattern would erase across three environments (dry-run queue:remove)
    python3 -m rabbitmq_.rabbitmq_fleet --pattern '/^(dod|replenishment)[.]/'
    # dead queues (cons=0, ready>0) of a specific vhost
    python3 -m rabbitmq_.rabbitmq_fleet --envs prod --vhosts acme_accounts --zombies

Exit codes: 0 — no findings, 10 — findings exist (handy in checks), 1 — an error.
"""
import argparse
import json
import os
import re
import urllib.parse

from clacoto_tools.rabbitmq_.rabbitmq_ import rabbitmq_mgmt_get

CONFIG_PATH = os.path.expanduser('~/.config/rabbitmq_mgmt.json')
FLEET_PORT = 443  # cluster consoles sit on 443, not on 15672


def rabbitmq_fleet_conf(path: str = '') -> dict:
    """Environment config from a json file (see the module docstring).

    Search: rabbit fleet config from a json file, environments hosts and credentials of rabbits, where the cluster config lives

    Args:
        path: the config file; empty — `CONFIG_PATH`.

    Returns:
        {env: {'host', 'user', 'password', 'port'}}.
    """
    path = path or CONFIG_PATH
    if not os.path.isfile(path):
        raise RuntimeError(f'no config {path}; create one from the rabbitmq_fleet '
                           'docstring sample (keys prod/stage/dev)')
    try:
        with open(path, encoding='utf-8') as fh:
            conf = json.load(fh)
    except ValueError as exc:
        raise RuntimeError(f'{path} does not read as json: {exc}') from exc
    out = {}
    for env, one in conf.items():
        if not one.get('host'):
            raise RuntimeError(f'{path}: environment {env!r} is missing host')
        out[env] = {'host': one['host'], 'user': one.get('user', ''),
                    'password': one.get('password', ''),
                    'port': int(one.get('port', FLEET_PORT))}
    return out


def rabbitmq_fleet_vhosts(env: str, conf: dict | None = None) -> list:
    """The list of vhosts of an environment (GET /api/vhosts).

    Search: list of vhosts of an environment, what virtual hosts does this rabbit have, get vhosts from the api
    """
    conf = conf or rabbitmq_fleet_conf()
    if env not in conf:
        raise RuntimeError(f'environment {env!r} is not in the config; available: '
                           f'{", ".join(sorted(conf))}')
    one = conf[env]
    got, err = rabbitmq_mgmt_get(one['host'], 'vhosts', one['user'], one['password'],
                                 one['port'], scheme='https')
    if err:
        raise RuntimeError(err)
    return [v['name'] for v in (got or [])]


def rabbitmq_fleet_queues(env: str, vhost: str, conf: dict | None = None) -> list:
    """Queues of a vhost: [{'name','ready','consumers','unacked','state'}].

    Search: queues of a vhost with depth and consumers, queue list with unacked and state, which queues does the vhost hold

    ⚠ We go strictly through `/api/queues/<vhost>`: the global `/api/queues` is
    answered by prod with 401 even with working credentials (rights are granted per vhost).
    """
    conf = conf or rabbitmq_fleet_conf()
    if env not in conf:
        raise RuntimeError(f'environment {env!r} is not in the config; available: '
                           f'{", ".join(sorted(conf))}')
    one = conf[env]
    # ⚠ The vhost is escaped, as everywhere in the rabbit layer: the default `/` from
    # `/api/vhosts` gives a bare `queues//` — a broken address instead of a list.
    got, err = rabbitmq_mgmt_get(one['host'],
                                 f'queues/{urllib.parse.quote(vhost, safe="")}',
                                 one['user'], one['password'],
                                 one['port'], scheme='https')
    if err:
        raise RuntimeError(err)
    return [{'name': q.get('name', ''),
             'ready': q.get('messages_ready', 0),
             'unacked': q.get('messages_unacknowledged', 0),
             'consumers': q.get('consumers', 0),
             'state': q.get('state', '')}
            for q in (got or [])]


def rabbitmq_fleet_scan(envs: str = 'prod,stage,dev', vhosts: str = '',
                        pattern: str = '', zombies: bool = False,
                        conf: dict | None = None) -> list:
    """A walk over envs × vhosts: what is under the pattern and who has no consumers.

    Search: observation of queue consumers, who takes messages from a queue, queues without consumers

    Args:
        envs: the list of environments, comma-separated.
        vhosts: vhosts comma-separated; empty — all vhosts of each environment.
        pattern: a regex or a PCRE-looking `/^re/` (the delimiters are stripped); empty — no filter.
        zombies: True — keep only consumers=0 and ready>0.

    Returns:
        rows [{'env','vhost','name','ready','consumers','match'}].
    """
    conf = conf or rabbitmq_fleet_conf()
    rx = _compile(pattern) if pattern else None
    rows = []
    for env in [e.strip() for e in envs.split(',') if e.strip()]:
        targets = ([v.strip() for v in vhosts.split(',') if v.strip()]
                   or rabbitmq_fleet_vhosts(env, conf))
        for vhost in targets:
            for q in rabbitmq_fleet_queues(env, vhost, conf):
                match = bool(rx and rx.search(q['name']))
                if zombies and not (q['consumers'] == 0 and q['ready'] > 0):
                    continue
                if pattern and not match:
                    continue
                rows.append({'env': env, 'vhost': vhost, **q, 'match': match})
    return rows


def _compile(pattern: str) -> re.Pattern:
    """The toolkit's PCRE delimiters ('/^dod/') are not needed by python — strip them."""
    body = pattern[1:-1] if len(pattern) > 1 and pattern.startswith('/') \
        and pattern.endswith('/') else pattern
    try:
        return re.compile(body)
    except re.error as exc:
        raise RuntimeError(f'pattern does not compile: {exc}') from exc


if __name__ == '__main__':
    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('--envs', default='prod,stage,dev')
    _P.add_argument('--vhosts', default='', help='comma-separated; empty — all vhosts of the env')
    _P.add_argument('--pattern', default='', help='regex or /^pcre/ — like for queue:remove')
    _P.add_argument('--zombies', action='store_true', help='only cons=0 and ready>0')
    _P.add_argument('--config', default='')
    _C = _P.parse_args()
    try:
        found = rabbitmq_fleet_scan(_C.envs, _C.vhosts, _C.pattern, _C.zombies,
                                    rabbitmq_fleet_conf(_C.config))
    except RuntimeError as exc:
        raise SystemExit(f'error: {exc}')
    for r in found:
        print(f"{r['env']:<6} {r['vhost']:<26} {r['name']:<48} "
              f"ready={r['ready']:<5} cons={r['consumers']}{'  <== pattern' if r['match'] else ''}")
    print(f'found: {len(found)}')
    raise SystemExit(10 if found else 0)