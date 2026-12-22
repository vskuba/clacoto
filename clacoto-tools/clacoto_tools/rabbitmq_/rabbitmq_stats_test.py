"""Tests for rabbitmq_stats arithmetic on management-API JSON (no network)."""
from clacoto_tools.rabbitmq_.rabbitmq_stats import rabbitmq_stats_row, rabbitmq_stats_sort

# prod snapshot 2026-11-19: 55 unacknowledged, 54 came back on pod kill, 1 — into DLX
MAIN = {'name': 'check_payment_status', 'type': 'classic', 'messages': 0,
        'arguments': {'x-dead-letter-exchange': 'dl', 'x-dead-letter-routing-key': 'check_payment_status'},
        'message_stats': {'publish': 53749, 'get': 53896, 'deliver': 0, 'ack': 53841, 'redeliver': 54}}
DLQ = {'name': 'check_payment_status_dl', 'type': 'classic', 'messages': 1, 'messages_ready': 1,
       'arguments': {}, 'message_stats': {}}


def test_rabbitmq_stats_row_dead_lettered_estimate():
    """not_acked = get+deliver-ack, dead_est = not_acked-redeliver — matches the DLQ."""
    row = rabbitmq_stats_row(MAIN)
    assert (row['not_acked'], row['dead_est']) == (55, 1)
    assert row['dlx'] == 'dl -> check_payment_status'


def test_rabbitmq_stats_row_dlq_without_stats():
    """A DLQ has no message_stats (dead-letter is not counted as publish) — zeros, no DLX estimate."""
    row = rabbitmq_stats_row(DLQ)
    assert (row['messages'], row['publish'], row['dead_est'], row['dlq']) == (1, 0, 0, True)


def test_rabbitmq_stats_row_no_dlx_no_estimate():
    """Without DLX the estimate of those gone to DLX is not computed, even if not_acked > 0."""
    row = rabbitmq_stats_row({**MAIN, 'arguments': {}})
    assert row['dead_est'] == 0 and row['not_acked'] == 55


def test_rabbitmq_stats_sort_dlq_with_messages_first():
    """DLQ with messages on top, then queues with messages, then the empty ones."""
    rows = [rabbitmq_stats_row(q) for q in (
        MAIN, {'name': 'busy', 'messages': 3}, DLQ, {'name': 'empty_dl', 'messages': 0})]
    assert [r['name'] for r in rabbitmq_stats_sort(rows)] == [
        'check_payment_status_dl', 'busy', 'check_payment_status', 'empty_dl']
