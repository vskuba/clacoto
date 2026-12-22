# RabbitMQ — management API, fleet view, safe peek, purge, resend, and stats

> Inspect queues across environments and act on dead-letter queues without a management client, with explicit gates for destructive operations.

Search: rabbitmq management api without client, queue overview across environments, peek dead letter queue safely, purge dlq with depth check, resend dead letter messages, rabbit queue delivery statistics

<!-- pattern_lint: allow name — the rabbitmq page is an established short name; readme links live in another card index -->

## 1. What it is for

The fleet, peek, purge, resend, and stats modules share one access config at
`~/.config/rabbitmq_mgmt.json`. `rabbitmq_` speaks the management API on port 15672 to the host
given on the command line (queues, vhosts, publish, declare, purge). `rabbitmq_fleet` scans
queues across prod, stage, and dev. `rabbitmq_peek` reads the head of a queue with requeue.
`rabbitmq_purge` drains a known count after a preview. `rabbitmq_resend` moves dead letters back
through a temporary shovel. `rabbitmq_stats` prints delivery counters and estimates dead-letter
volume.

The plain `rabbitmq_` CLI covers overview, queues, depth, publish, declare, purge, and
vhost-create. The other modules have their own CLIs.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.rabbitmq_.rabbitmq_ overview
PYTHONPATH=clacoto-tools python -m clacoto_tools.rabbitmq_.rabbitmq_fleet --envs prod --vhosts app --zombies
PYTHONPATH=clacoto-tools python -m clacoto_tools.rabbitmq_.rabbitmq_peek --env prod --vhost app --queue orders_dl --count 2
PYTHONPATH=clacoto-tools python -m clacoto_tools.rabbitmq_.rabbitmq_purge prod app orders_dl --expect 5 --yes --allow-prod
PYTHONPATH=clacoto-tools python -m clacoto_tools.rabbitmq_.rabbitmq_resend stage app orders_dl --limit 20 --yes
PYTHONPATH=clacoto-tools python -m clacoto_tools.rabbitmq_.rabbitmq_stats --env prod --vhost app --queue orders_dl
```

`rabbitmq_fleet` exits 10 when its pattern or `--zombies` mode finds queues. `rabbitmq_purge`
and `rabbitmq_resend` preview unless `--yes` is passed. Production is opened only with the
module's explicit production flag, and a non-DLQ queue needs `--any-queue`.

## 3. Worked example

Preview a dead-letter queue, then remove an exact number:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.rabbitmq_.rabbitmq_purge prod app orders_dl
PYTHONPATH=clacoto-tools python -m clacoto_tools.rabbitmq_.rabbitmq_purge prod app orders_dl --expect 5 --yes --allow-prod
```

The preview prints the depth and message metadata without payload values. The drain refuses
if the depth changed, if consumers are attached, or if the queue name is not dead-letter-shaped.
For a resend, start with the same preview pattern and use `--to` when the head messages point at
different destinations.

## 4. Known problems

- `rabbitmq_peek` and `rabbitmq_purge` use opposite ack modes. Peek requeues and increases the
  delivery counter; purge removes exactly the previewed count. Do not swap them.
- The fleet config is per environment. Production credentials often return 401 on dev or stage;
  that is a missing access, not an empty environment.
- A resend uses a broker-side shovel with on-confirm semantics. If the shovel plugin is absent
  or the destination does not exist, it refuses before moving anything.
- `rabbitmq_stats` counters are cumulative since the last node restart, and an empty
  `message_stats` on a dead-letter queue does not mean its messages are old.
- TLS to the console may disable verification for internal certificates; the shovel TLS is
  separate and may need `--cacertfile`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          37403b7b
rabbitmq      08835c24  unverified
rabbitmq_fleet 5b016ccc  unverified
rabbitmq_peek 2f3c859c  unverified
rabbitmq_purge e1e5c6b1  unverified
rabbitmq_resend bf66dd1c  unverified
rabbitmq_stats 5cfefb79  unverified
-->
