"""Who hosts it and where the address lives: DNS records and the IP owner, without keys.

Search: who hosts the domain and where the ip lives, dns records and asn without keys, site ownership reconnaissance
Documentation: net_who

In site reconnaissance the third question after "what engine" is "who runs it": the NS
servers and AS numbers give away the hosting, the hosting hints at where the control
cabinet and the mail entrance are, and you reach for the port already knowing where.
`net_port` checked the port; here — the rest: the domain's records (DoH dns.google,
without keys and seeds) and the IP's AS owner (rdap.org).

## What is here

* `net_who_dns` — the domain's A/AAAA/NS/MX/TXT via DoH;
* `net_who_aa` — what the authoritative NS themselves hand out, next to the recursive answer;
* `net_who_ip` — the ASN and the route holder (RIPEstat), the organization, network,
  range and abuse address by IP (rdap bootstrap → registry);
* `net_who_reg` — the registration/expiry date and the registrar (RDAP, with a
  fallback whois-43);
* `net_who_sweep` — for a batch of domains one table of layers: addresses, NS, MX,
  SPF, dates — a network-watch fan in one run.

⚠ The DoH answer is parsed as is: `net_who_dns` hands out the raw `name/value` fields
by type, inventing nothing — the parsing is on the caller.
"""
import asyncio
import httpx
import json
import re
import shutil
import socket
import subprocess

DOH = 'https://dns.google/resolve'
RDAP = 'https://rdap.org'


async def net_who_dns(domain: str, types=('A', 'AAAA', 'NS', 'MX', 'TXT')) -> dict:
    """The domain's records via DoH (dns.google), without a key and without a local resolver.

    Search: domain records over dns over https, dig without a local resolver, a ns mx txt records via doh

    Args:
        domain: the domain name.
        types: which records to take (A/AAAA/NS/MX/TXT/CNAME).

    Returns:
        {'ok': anything at all, 'domain': the domain,
         'records': {'A': […], 'NS': […], …}} — empty where nothing was found.
    """
    out = {}
    async with httpx.AsyncClient(timeout=10) as c:
        for t in types:
            try:
                r = await c.get(DOH, params={'name': domain, 'type': t})
                js = r.json()
                out[t] = [a.get('data', '') for a in js.get('Answer', [])]
            except (httpx.HTTPError, ValueError, AttributeError):
                out[t] = []
    return {'ok': any(out.values()), 'domain': domain, 'records': out}


# A recursive resolver answers what everyone sees; the zone's NS — what actually
# lies in the zone. The answers diverge when a name mid-relocation is delegated to
# a new box, when the zone is served by brand protection (CSC and the like), or
# when the zone was "forgotten" in the old cabinet. Without a question to the NS
# themselves this is invisible: the path through the root hierarchy is one. Here
# the system dig: writing a DNS packet by hand means catching other people's bugs,
# dig is written exactly for this.
AA_DIG = ('dig', '+noall', '+comments', '+answer', '+time=4', '+tries=1')


async def net_who_aa(domain: str, servers: list = (),
                     types=('A', 'AAAA')) -> dict:
    """What the zone's authoritative NS hand out directly — and whether it diverges from the common DNS.

    Search: authoritative nameservers answer, zone answers direct from the ns, dns divergence between ns and resolvers

    Args:
        domain: the domain name.
        servers: the NS hosts for the question; empty — the ones `net_who_dns` gives out.
        types: which records to take from each NS (A/AAAA/CNAME).

    Returns:
        {'ok': anyone answered, 'domain': …, 'ns': […],
         'recursive': {'A': […], …} — what everyone sees,
         'servers': {'ns.name': {'aa': bool, 'A': […], 'soa': 'serial'| '',
                                 'error': in words}},
         'diff': whether the authoritative A diverged from the recursive one,
         'error': the reason (empty on success)}

    ⚠⚠ `diff` is a surface, not a conclusion: NS may answer differently
    (split-horizon, geo-delivery, mirrors mid-zone-edit). The reconnaissance use
    is the fact itself — whom and where the zone points to without middlemen.
    """
    if not shutil.which('dig'):
        return {'ok': False, 'domain': domain, 'ns': [], 'recursive': {},
                'servers': {}, 'diff': False, 'error': 'no dig in PATH'}
    rec = await net_who_dns(domain, ('NS',) + tuple(types))
    ns = list(servers) or rec['records'].get('NS', [])
    servers_out = {}
    answered = False
    for s in ns[:6]:
        row = {'aa': True, 'soa': '', 'error': ''}
        for t in types:
            d = await asyncio.to_thread(_net_who_dig, s, domain, t)
            row[t] = d['values']
            row['aa'] = row['aa'] and d['aa']
            if d['error'] and not row['error']:
                row['error'] = d['error']
            if not d['error']:
                answered = True
        soa = await asyncio.to_thread(_net_who_dig, s, domain, 'SOA')
        row['soa'] = soa['values'][0] if soa['values'] else ''
        if not soa['error']:
            answered = True
        servers_out[s] = row
    ra = {t: rec['records'].get(t, []) for t in types}
    diff = any(row.get('A', []) != ra.get('A', [])
               for row in servers_out.values() if 'A' in row)
    return {'ok': answered, 'domain': domain, 'ns': ns,
            'recursive': ra, 'servers': servers_out, 'diff': diff,
            'error': '' if answered else (
                'nobody to ask — the NS are empty' if not servers_out
                else 'no authoritative server answered')}


async def net_who_ip(ip: str) -> dict:
    """The address's owner: ASN, organization name, country (rdap bootstrap → registry).

    Search: who owns this ip address, asn organization and country of an ip, rdap lookup of an address

    Args:
        ip: IPv4/IPv6.

    Returns:
        {'ok': bool, 'ip':…, 'asn':…|'', 'as_name':…|'', 'org':…|'',
         'net':…|'', 'range':…|'', 'abuse':…|'', 'country':…|'',
         'error': the reason in words (empty on success)}

    ⚠ The RDAP answer by IP carries no AS number: the `handle` there is an address
    range ("198.51.100.0 - 198.51.100.255"), and digging digits out of it means
    getting ASN "198". The number and the route holder are given by RIPEstat
    (`prefix-overview` — worldwide, not RIPE only). And the `fn` of the first
    entity is often not an organization but a maintainer account
    (`HOSTINGUKRAINE-MNT`): we look for the organization by `kind: org`, then by
    the `registrant` role, otherwise we take the network's name.
    """
    out = {'ok': False, 'ip': ip, 'asn': '', 'as_name': '', 'org': '', 'net': '',
           'range': '', 'abuse': '', 'country': '', 'error': ''}
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=15) as c:
            js = await _net_who_json(c, f'{RDAP}/ip/{ip}')
            try:
                st = await _net_who_json(
                    c, f'https://stat.ripe.net/data/prefix-overview/data.json?resource={ip}')
                asns = (st.get('data') or {}).get('asns') or []
                if asns:
                    out['asn'] = str(asns[0].get('asn', ''))
                    out['as_name'] = asns[0].get('holder', '')
            except Exception:  # without an ASN the network owner is still useful
                pass
        ents = _net_who_entities(js.get('entities', []))
        orgs = [fn for roles, kind, fn, _ in ents if kind == 'org']
        regs = [fn for roles, kind, fn, _ in ents if 'registrant' in roles and not fn.endswith('-MNT')]
        out['org'] = (orgs or regs or [js.get('name', '')])[0]
        out['abuse'] = next((m for roles, _, _, m in ents if 'abuse' in roles and m), '')
        out['net'] = js.get('name', '')
        if js.get('startAddress'):
            out['range'] = f"{js['startAddress']} - {js.get('endAddress', '')}"
        out['country'] = (js.get('country') or '').upper()
        out['ok'] = True
    except Exception as e:
        out['error'] = str(e) or type(e).__name__
    return out


# Who and when registered the domain: RDAP is the civilized path (JSON, without
# parsing sheets), but not every registry is in it (.ua is among those), so the
# second path is live whois on port 43, with the whois.iana.org bootstrap hint.
WHOIS_BOOTSTRAP = 'whois.iana.org'
WHOIS_SECOND = ('co', 'com', 'net', 'org', 'edu', 'gov', 'mil', 'in', 'ne',
                'or', 'ac')  # the second level for short TLDs: com.ua is not com
WHOIS_CREATED = re.compile(r'(?i)created\D*?(\d{4}-\d{2}-\d{2})')
WHOIS_EXPIRE = re.compile(r'(?i)expir\w*\D*?(\d{4}-\d{2}-\d{2})')
WHOIS_REF = re.compile(r'(?i)^(?:refer|whois)\s*:\s*(\S+)')
WHOIS_REGISTRAR = re.compile(r'(?i)^registrar\s*:\s*(.+)$', re.M)


async def net_who_reg(domain: str) -> dict:
    """The domain's registration date and registrar: RDAP, and where RDAP is silent — whois-43.

    Search: domain registration date and registrar, whois without the whois binary, rdap registration record

    Args:
        domain: the domain name.

    Returns:
        {'ok': bool, 'domain': …, 'created': 'YYYY-MM-DD' | '',
         'expires': …| '', 'registrar': …| '', 'source': 'rdap|whois|',
         'error': in words (empty on success)}

    ⚠ The dates are from the registry, not from the site's life: bought in 2011,
    filled in 2026. For the conclusion "who got up yesterday" the date is taken in
    a pair with a fresh first DNS sighting.
    """
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=10) as c:
            r = await c.get(f'{RDAP}/domain/{domain}')
        js = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError):
        js = {}
    if isinstance(js, dict) and js.get('events'):
        events = {e.get('eventAction', ''): str(e.get('eventDate', ''))[:10]
                  for e in js['events'] if isinstance(e, dict)}
        registrar = ''
        for ent in js.get('entities', []):
            if 'registrar' in ent.get('roles', []):
                for v in ent.get('vcardArray', ['', []])[1]:
                    if v[0] == 'fn':
                        registrar = v[3]
                        break
            if registrar:
                break
        created = events.get('registration', '')
        if created or registrar:
            return {'ok': True, 'domain': domain, 'created': created,
                    'expires': events.get('expiration', ''),
                    'registrar': registrar, 'source': 'rdap', 'error': ''}
    try:
        row = await asyncio.to_thread(_net_who_whois, domain)
    except OSError as e:
        return {'ok': False, 'domain': domain, 'created': '', 'expires': '',
                'registrar': '', 'source': '', 'error': f'{type(e).__name__}: {e}'}
    return {'ok': bool(row['created'] or row['registrar']), 'domain': domain,
            'source': 'whois', 'error': '' if row['created'] else 'whois gave no date',
            **row}


async def net_who_sweep(domains: list,
                        types=('A', 'AAAA', 'NS', 'MX', 'TXT')) -> dict:
    """For a batch of domains — one table of layers: addresses, NS, MX, SPF, registration dates.

    Search: table of layers for many domains, batch recon of addresses ns mx spf and registration, domain portfolio overview

    A network-watch fan in one run: the domains go in parallel, each domain asks
    both the DNS and the registry; a domain that died — a row with `error`, the fan
    does not drop.

    Args:
        domains: a list of names.
        types: which DNS records to take (see `net_who_dns`).

    Returns:
        {'ok': bool, 'rows': [{'domain', 'a': […], 'ns': […], 'mx': […],
         'spf': 'v=spf1 …'| '', 'created', 'expires', 'registrar', 'error'}]}
    """
    got = await asyncio.gather(*(net_who_dns(d, types) for d in domains))
    regs = await asyncio.gather(*(net_who_reg(d) for d in domains))
    rows = []
    for d, dns, reg in zip(domains, got, regs):
        rec = dns['records']
        # DoH (dns.google) hands out TXT wrapped in quotes ("\"v=spf1 …\"") —
        # without taking them off, spf is unrecognizable and drowns as empty
        txt = [t.strip().strip('"') for t in rec.get('TXT', [])]
        rows.append({'domain': d, 'a': rec.get('A', []), 'ns': rec.get('NS', []),
                     'mx': rec.get('MX', []),
                     'spf': next((t for t in txt if t.startswith('v=spf1')), ''),
                     'created': reg['created'], 'expires': reg['expires'],
                     'registrar': reg['registrar'],
                     'error': '' if dns['ok'] or reg['ok'] else 'empty across all layers'})
    return {'ok': any(not r['error'] for r in rows), 'rows': rows}


def _net_who_dig(server: str, target: str, rtype: str) -> dict:
    """One question straight to the zone's NS: whether it answers authoritatively and what exactly."""
    try:
        r = subprocess.run([*AA_DIG, f'@{server}', target, rtype],
                           capture_output=True, text=True, timeout=20)
    except OSError as e:
        return {'aa': False, 'values': [], 'error': f'{type(e).__name__}'}
    except subprocess.TimeoutExpired:
        return {'aa': False, 'values': [], 'error': 'timeout'}
    aa = any(re.search(r'flags:[^;]*\baa\b', ln) for ln in r.stdout.splitlines())
    values = []
    for ln in r.stdout.splitlines():
        parts = ln.split()
        if ln.startswith(';') or parts[2:4] != ['IN', rtype]:
            continue
        # for SOA the value is the 7th field (after mname and rname comes the serial),
        # for the other types the answer is the line's last field.
        values.append(parts[6] if rtype == 'SOA' else parts[-1].rstrip('.'))
    return {'aa': aa, 'values': values, 'error': ''}


async def _net_who_json(c: httpx.AsyncClient, url: str, tries: int = 3) -> dict:
    # rdap.org under frequent requests at times answers not JSON (429/HTML) — a bare
    # "JSONDecodeError" without the status code explains nothing: retry, then the
    # reason in words.
    for i in range(tries):
        r = await c.get(url, headers={'Accept': 'application/rdap+json, application/json'})
        if r.status_code == 200:
            try:
                return r.json()
            except ValueError:
                pass
        if i < tries - 1:
            await asyncio.sleep(1.5 * (i + 1))
    raise RuntimeError(f'{url}: HTTP {r.status_code}, not JSON: {r.text[:80]!r}')


def _net_who_entities(ents: list) -> list:
    # Entities are nested (the abuse contact lives inside an organization): a flat
    # list (roles, kind, fn, email) with a depth-first walk.
    out = []
    for e in ents or []:
        card = {v[0]: v[3] for v in (e.get('vcardArray') or ['', []])[1] if len(v) > 3}
        out.append((e.get('roles') or [], card.get('kind', ''), card.get('fn', ''),
                    card.get('email', '')))
        out += _net_who_entities(e.get('entities'))
    return out


def _net_who_whois(domain: str) -> dict:
    """Whois the old-fashioned way: bootstrap at IANA, then the TLD's server; parsing the sheet.

    A synchronous body (sockets), goes outward through `asyncio.to_thread`.
    """
    labels = domain.split('.')
    tld = '.'.join(labels[-2:]) if len(labels) > 2 and labels[-2] in WHOIS_SECOND \
        else labels[-1]
    server, text = WHOIS_BOOTSTRAP, _net_who_socket(WHOIS_BOOTSTRAP, tld)
    refer = next((m.group(1) for line in text.splitlines()
                  if (m := WHOIS_REF.match(line))), '')
    if refer and refer != WHOIS_BOOTSTRAP:
        text = _net_who_socket(refer, domain)
    created = WHOIS_CREATED.search(text)
    expires = WHOIS_EXPIRE.search(text)
    registrar = WHOIS_REGISTRAR.search(text)
    return {'domain': domain, 'created': created.group(1) if created else '',
            'expires': expires.group(1) if expires else '',
            'registrar': registrar.group(1).strip() if registrar else ''}


def _net_who_socket(server: str, ask: str) -> str:
    """One question to port 43: send a line, read the whole answer."""
    with socket.create_connection((server, 43), timeout=8) as sock:
        sock.sendall((ask + '\r\n').encode('utf-8'))
        chunks = []
        while piece := sock.recv(65536):
            chunks.append(piece)
    return b''.join(chunks).decode('utf-8', 'replace')


if __name__ == '__main__':
    import argparse

    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('cmd', choices=('dns', 'aa', 'ip', 'reg', 'sweep'))
    _P.add_argument('targets', nargs='+', help='domains (or a single IP for ip)')
    _C = _P.parse_args()
    if _C.cmd == 'dns':
        _res = asyncio.run(net_who_dns(_C.targets[0]))
    elif _C.cmd == 'aa':
        _res = asyncio.run(net_who_aa(_C.targets[0]))
    elif _C.cmd == 'ip':
        _res = asyncio.run(net_who_ip(_C.targets[0]))
    elif _C.cmd == 'reg':
        _res = asyncio.run(net_who_reg(_C.targets[0]))
    else:
        _res = asyncio.run(net_who_sweep(_C.targets))
    if _C.cmd == 'sweep':
        for _r in _res['rows']:
            print(f"{_r['domain']:<28} created={_r['created'] or '-':<10} "
                  f"ns={','.join(_r['ns']) or '-':<42} mx={_r['mx'][:1] or ['-']} "
                  f"a={','.join(_r['a']) or '-'} err={_r['error']}")
    else:
        print(json.dumps(_res, ensure_ascii=False))
    raise SystemExit(0 if _res.get('ok') else 1)
