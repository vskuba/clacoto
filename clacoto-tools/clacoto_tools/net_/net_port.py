"""The port as a subject: whether it is free right now, and waiting until it gets taken or released.

Search: is the port free right now, wait until the port opens or closes, readiness of a service by its port
Documentation: net_port

Bringing a service up and saying "ready" are different claims, and the second one is
always about the port: the process is still alive yet already dead; the process is still
loading weights while the person asks why the interface will not open. `nc -z` and a
loop with grep-by-eye are equally unusable for an agent, and the decision is a
socket attempt of half a second.

The pair lives in one module because the question is one, from two sides: `free`
answers now, `wait` answers "when it will be" — and waits for exactly the same
sign, with the opposite sign bit. There is deliberately no port owner here:
`ss -tlnp` needs privileges and an output that must be parsed again, and the
decision "the port is taken — who is it" is usually made by a person, not code.
"""
import socket
import time

# One connection attempt: a port that takes connections answers from the loop instantly;
# a second with a margin, and the same is the ceiling of an honest "connected" answer.
NET_PORT_PROBE = 1.0

# What to wait between attempts: too often — noise, too rarely — lose seconds
# where the service came up in the gap between polls.
NET_PORT_STEP = 0.25


def net_port_free(port: int, *, host: str = '127.0.0.1',
                  timeout: float = NET_PORT_PROBE) -> bool:
    """Is the port free right now: nobody to connect to means free.

    Search: port free right now, can I bind this port, nobody listening on the port

    Args:
        port: the TCP port number.
        host: where to look from; the loop is the default — the side where this
            machine's services live.
        timeout: the ceiling of one connection attempt.

    Returns:
        True — nobody accepted; False — the port is taken (or someone accepts).
    """
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return False
    except OSError:
        return True


def net_port_wait(port: int, *, up: bool = True, host: str = '127.0.0.1',
                  timeout: float = 30.0, step: float = NET_PORT_STEP) -> bool:
    """Wait until the port gets taken (`up=True`) or released (`up=False`).

    Search: wait for the port to open or close, block until the service is up, wait for the port to be released

    Returns **a sign**, not an exception: not waiting it out is the watchdog's
    ordinary answer, not the caller's accident.

    Args:
        port: the TCP port number.
        up: what to wait for — to become taken (True) or released (False).
        host: where to look from, the loop by default.
        timeout: how many seconds to wait in total.
        step: the pause between attempts.

    Returns:
        True — waited it out, False — the term expired and the port is not as needed.

    ⚠ `up` means "someone accepts TCP", not "the service is healthy": a process
    hanging halfway to readiness already holds the port, and `up` comes earlier
    than it can answer to the point.
    """
    deadline = time.monotonic() + timeout
    while True:
        free = net_port_free(port, host=host)
        if free != up:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(min(step, max(0.0, deadline - time.monotonic())))


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        description='port: free — is it free now, wait — wait it out; '
                    'exit code 0 — yes, 1 — no.')
    ap.add_argument('verb', choices=('free', 'wait'), help='what to ask')
    ap.add_argument('port', type=int, help='the TCP port number')
    ap.add_argument('--host', default='127.0.0.1', help='where to look from')
    ap.add_argument('--down', action='store_true',
                    help='wait: wait for release, not for taking')
    ap.add_argument('--timeout', type=float, default=None,
                    help='free: one attempt; wait: total seconds (30 by default)')
    ap.add_argument('--step', type=float, default=NET_PORT_STEP,
                    help='wait: the pause between attempts')
    ns = ap.parse_args()
    if ns.verb == 'free':
        free = net_port_free(ns.port, host=ns.host,
                             timeout=ns.timeout or NET_PORT_PROBE)
        print('free' if free else 'taken')
        raise SystemExit(0 if free else 1)
    up = not ns.down
    ok = net_port_wait(ns.port, up=up, host=ns.host, step=ns.step,
                       timeout=ns.timeout if ns.timeout is not None else 30.0)
    print('waited it out' if ok else 'did not wait it out')
    raise SystemExit(0 if ok else 1)
