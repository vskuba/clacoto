"""
A GraphQL query without a pantomime with quotes: the body is assembled by json.dumps, not the shell.

Search: post a graphql query without quote hell, graphql from python safely, no escaping lottery for graphql bodies
Documentation: http_graphql

Hand-written one-liner GraphQL is an endless escaping lottery: the query's double quotes
break `curl -d "..."`, a heredoc `<<EOF` substitutes variables and eats `\\`, `<<'EOF'`
strips variables, and a crooked body comes back as a vague "Error parsing request body" —
and half an hour goes not to the query but to delivering a whole JSON to the server. Hence
one entry: `http_graphql_post` — the query, variables and headers in words, the answer
returned as a parsed dict; the server's errors (`errors`) are a value, not an exception: a
schema probe (`Cannot query field`) is a normal working answer, and it is exactly what you
need to see rather than catch a traceback for.

    python -m http_.http_graphql https://app.circleci.com/graphql \\
        '{ pipeline(id: "x") { name } }' -H "Authorization: Bearer $(cat ~/.token)"

⚠ Some GraphQLs (e.g. CircleCI) do answer queries but keep introspection closed and do
not give the needed fields: that is a reason to move to REST rather than persist in
trying names through — every guess is cheap but eats time.
"""
import argparse
import json
import urllib.error
import urllib.request


def http_graphql_post(url: str, query: str, variables: dict | None = None,
                      headers: dict | None = None, timeout: float = 15) -> dict:
    """POST GraphQL; will return the answer's parsed JSON.

    Search: post a graphql query, send graphql request get parsed json, call a graphql endpoint

    Args:
        url: the GraphQL endpoint.
        query: the query text, as is (do not escape the quotes — it is not a shell).
        variables: values for the `$variables`.
        headers: authorization headers and the rest.
        timeout: sec.

    Returns:
        `{'data': ..., 'errors': [...], 'raw': text_before_parsing}`; the
        `errors` key as an empty list — the server answered clean. HTTP errors are a
        ValueError with the answer's text (GraphQL errors are not counted as an HTTP error).
    """
    body = {'query': query}
    if variables:
        body['variables'] = variables
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={'Content-Type': 'application/json', **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode(errors='replace')
    except urllib.error.HTTPError as err:
        text = err.read().decode(errors='replace')
        try:
            got = json.loads(text)
        except json.JSONDecodeError:
            raise ValueError(f'HTTP {err.code}: {text[:200]}')
        if 'errors' not in got:
            raise ValueError(f'HTTP {err.code}: {text[:200]}')
        return {'data': got.get('data'), 'errors': got['errors'], 'raw': text}
    except urllib.error.URLError as err:
        raise ValueError(f'the GraphQL endpoint is unavailable: {err}')
    try:
        got = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError(f'the answer is not JSON: {text[:200]}')
    return {'data': got.get('data'), 'errors': got.get('errors', []), 'raw': text}


def _cli(argv=None):
    ap = argparse.ArgumentParser(description='POST GraphQL with the answer parsed.')
    ap.add_argument('url')
    ap.add_argument('query')
    ap.add_argument('-H', '--header', action='append', default=[],
                    help='a header K:V, repeatable')
    ap.add_argument('--vars', default='', help='a JSON of variables')
    a = ap.parse_args(argv)
    headers = dict(h.split(':', 1) for h in a.header)
    got = http_graphql_post(a.url, a.query,
                            variables=json.loads(a.vars) if a.vars else None,
                            headers=headers)
    if got['errors']:
        print('ERRORS:', json.dumps(got['errors'], ensure_ascii=False)[:2000])
        raise SystemExit(4)
    print(json.dumps(got['data'], ensure_ascii=False, indent=1)[:4000])


if __name__ == '__main__':
    _cli()
