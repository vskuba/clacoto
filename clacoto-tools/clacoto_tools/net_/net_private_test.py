"""Tests of `net_private`: the address is internal or from outside; an X-Forwarded-For chain without public hops."""
import pytest

from clacoto_tools.net_.net_private import net_private_address, net_private_request


# ————— the address —————

@pytest.mark.parametrize('address', [
    '127.0.0.1', '::1',                       # loops
    '10.1.2.3', '192.168.0.1', '172.16.5.5',  # private RFC 1918 networks
    '169.254.1.1', 'fe80::1',                  # link-local
    '::ffff:10.0.0.1',                         # v4 written into v6
])
def test_inner_addresses_are_private(address):
    """Loop, private and link-local are ours; including the v4-in-v6 wrapper a proxy puts in."""
    assert net_private_address(address) is True


@pytest.mark.parametrize('address', [
    '8.8.8.8', '1.1.1.1', '93.184.216.34',      # public ones
    '172.15.0.1',                              # one degree off the private /12
    '::ffff:8.8.8.8',                          # a public v4 in a v6 wrapper
])
def test_public_addresses_are_not_private(address):
    """A public address — False: the decision is by the network's flag, not by "looks internal"."""
    assert net_private_address(address) is False


@pytest.mark.parametrize('junk', ['localhost', 'example.com', '', '   ', '999.1.1.1', '10.0.0'])
def test_non_addresses_are_not_private(junk):
    """A host name and junk are not an address: False, not an exception (the endpoint must not crumble)."""
    assert net_private_address(junk) is False


def test_zones_and_spaces_do_not_hide_the_address():
    """Edge spaces and the link-local zone-id are taken off before parsing."""
    assert net_private_address('  10.0.0.1  ') is True
    assert net_private_address('fe80::1%eth0') is True
    assert net_private_address('93.184.216.34%eth0') is False


# ————— the request whole —————

def test_request_from_loopback_without_proxy_is_inner():
    """The client is from the loop, there was no proxy — the request is internal."""
    assert net_private_request('127.0.0.1') is True
    assert net_private_request('::1', forwarded_for='') is True


def test_request_proxy_chain_all_private_is_inner():
    """A proxy chain of internal addresses — nothing from outside was added."""
    assert net_private_request('127.0.0.1', '10.0.0.2, 192.168.1.3 , ::1') is True


def test_request_one_public_hop_makes_it_outer():
    """One public address in XFF — from outside: the proxy saw the real client."""
    assert net_private_request('127.0.0.1', '93.184.216.34, 10.0.0.2') is False
    assert net_private_request('127.0.0.1', '10.0.0.2, 8.8.8.8') is False


def test_request_public_client_dominates_xff():
    """The client itself is public — False, whatever lies in the header."""
    assert net_private_request('93.184.216.34', '10.0.0.1') is False


def test_request_unparsable_hop_is_treated_as_outer():
    """A hop unlike an address ("unknown", a name) is not "ours": conservatively, from outside."""
    assert net_private_request('127.0.0.1', 'unknown') is False
    assert net_private_request('localhost', '') is False
