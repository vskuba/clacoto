"""Reading Google Drive with a service account: token, request, file list.

Search: google drive service account, drive api token, list drive files, read google drive, drive request.

The outward door to Drive API v3 and to it only. Here nothing is known about
which files are read and why — there is only "ask Drive and bring the answer".

**Why a service account, not a personal one.** A personal one demands human
consent in a browser, and that is not a formality but three separate tolls,
measured in real life:

- `redirect_uri` must be registered in advance and match string-exactly — otherwise
  `Error 400: redirect_uri_mismatch` even before the login window;
- a refresh token in a *Testing* project lives **seven days** regardless of use,
  then `invalid_grant` and fresh consent by hand;
- shipping to production with the `drive.readonly` scope means app verification and
  an annual security assessment (CASA), because other people's files get read.

A service account removes all three: it is a project object, not a person, takes
its token by key signature, and sees **only what was shared to it** — not the
owner's whole Drive. The price is exactly one: sharing the folder to its address
by hand, once.

⚠⚠ **"Nothing was shared to us" looks like "the folder is empty."** The account
sees only what is shared, so a forgotten "Share" answers with an empty list, not
a refusal. They can be told apart: `google_drive_list('trashed = false')` with no
other conditions is **never** empty when access is configured. Whoever shows this
to a human should name the account address and the word "Share", not "folder not
found": otherwise the human goes renaming folders they cannot even see.

⚠ **The key is a path, not a value.** A private key in an environment variable is
readable by anyone who sees the process environment; into the repository it
certainly must not go. `GOOGLE_DRIVE_KEY` points at a file issued by Google Cloud
Console.

Page walking, recursive tree walking and bytes live in the sibling modules
(`google_drive_walk.py`, `google_drive_bytes.py`). The whole topic —
`docs/google_drive.md`.
"""

import asyncio
import json
import time
from pathlib import Path

from clacoto.config_.config_ import config_get
from clacoto.http_.http_pool import http_pool_client

GOOGLE_DRIVE_API = 'https://www.googleapis.com/drive/v3'
GOOGLE_DRIVE_TOKEN_URL = 'https://oauth2.googleapis.com/token'
GOOGLE_DRIVE_SCOPE = 'https://www.googleapis.com/auth/drive.readonly'

# Fields of one entry. Asking for "everything" (`*`) costs more and is noisier, and
# this set answers the questions one visits Drive for: what it is, how big, whether
# it changed (`md5Checksum`), whether a ready preview exists.
GOOGLE_DRIVE_FIELDS_ONE = ('id,name,mimeType,size,md5Checksum,createdTime,'
                           'modifiedTime,thumbnailLink,imageMediaMetadata,'
                           'videoMediaMetadata')

# Fields of the `files.list` answer — the same, wrapped into a paged list.
GOOGLE_DRIVE_FIELDS = f'nextPageToken,files({GOOGLE_DRIVE_FIELDS_ONE})'

# ⚠ An entry fetched **by id** asks one extra `parents`: one goes by id when you
# need to know what the entry is and **where it lies**, while in a list the parent
# is already known from the query condition.
GOOGLE_DRIVE_FIELDS_BY_ID = f'{GOOGLE_DRIVE_FIELDS_ONE},parents'

# A folder is the same kind of file, differing by type. It is a constant because
# this string goes into every second query, and a typo there looks like "no folders".
GOOGLE_DRIVE_FOLDER_MIME = 'application/vnd.google-apps.folder'

# The walk page ceiling: 1000 entries per page, so 50,000 files. This is not the
# expected volume but a fuse against an endless `pageToken` when Drive itself is
# broken — an incomplete list beats walking forever.
GOOGLE_DRIVE_PAGES_MAX = 50

# Margin for a break: a token with under two minutes to live is no longer taken —
# otherwise a long walk dies with `401` halfway.
GOOGLE_DRIVE_TOKEN_SPARE = 120

_tokens: dict[str | tuple, tuple[str, float]] = {}


async def google_drive_token(key_path: str = '', scope: str = '') -> str:
    """A Drive access token via the service account key — no browser, no consent.

    Search: drive access token from a service account key, google token without browser consent, jwt signed with the service json

    Signs a JWT with the private key from the Google Cloud Console JSON file and
    exchanges it for an access token. The token is cached in process memory until
    it expires, so calling the function before every request is cheap and right.

    Args:
        key_path: the path to the JSON key. Empty — `GOOGLE_DRIVE_KEY` is taken
            from project settings.
        scope: the access scope. Empty — read everything shared to it
            (`drive.readonly`).

    Returns:
        A token string fit for the `Authorization: Bearer` header.

    Raises:
        RuntimeError: the key is missing or unreadable, or Google refused.

    ⚠ **Never hand the token outward.** It is good for half an hour and opens
    everything the account sees: it must land neither in an image URL, nor in a
    handler answer, nor in a log — only in a request header.
    """
    path = _key_path(key_path)
    area = scope or GOOGLE_DRIVE_SCOPE
    # The cache is keyed by path and scope: one key with different scopes means
    # different tokens; a foreign one is never handed out. The default scope lives
    # under the path as one entry.
    slot = path if area == GOOGLE_DRIVE_SCOPE else (path, area)

    cached, until = _tokens.get(slot, ('', 0.0))
    if cached and until > time.time():
        return cached

    token, expires = await _token_fetch(path, area)
    _tokens[slot] = (token, time.time() + max(expires - GOOGLE_DRIVE_TOKEN_SPARE, 30))
    return token


async def google_drive_get(path: str, params: dict | None = None, key_path: str = '',
                           absent_ok: bool = False) -> dict:
    """A request to Drive API v3 with the service account token; the answer is parsed JSON.

    Search: a request to drive api v3, google drive http call with the service token, drive api json answer

    Args:
        path: the path inside the API without a leading slash — `files` for example.
        params: the query-string parameters.
        key_path: the key path; empty — from settings.
        absent_ok: treat `404` as a legitimate answer and return an empty dict.
            Needed by whoever asks about **one specific** id: "the account cannot
            see such an entry" is an answer, not a disaster.

    Raises:
        RuntimeError: Drive answered with something else than `200`. Google's refusal
            text is passed through as is, but a Drive API disabled in the project
            is recognized separately — `403` alone gets guessed at differently.
    """
    token = await google_drive_token(key_path)
    async with http_pool_client(timeout=60) as client:
        response = await client.get(f'{GOOGLE_DRIVE_API}/{path.lstrip("/")}',
                                    params=params or {},
                                    headers={'Authorization': f'Bearer {token}'})
    if absent_ok and response.status_code == 404:
        return {}
    if response.status_code != 200:
        raise RuntimeError(_error_words(response.status_code, response.text))
    return response.json()


async def google_drive_file(file_id: str, fields: str = '', key_path: str = '') -> dict:
    """A Drive entry by its id — or an empty dict when the account cannot see it.

    Search: drive entry by its id, file metadata by drive id, eternal id after renaming and moving

    The Drive id is eternal: it survives both renaming and moving to another
    folder, so the "this very folder" setting is stored by id, not by name.

    Args:
        file_id: the file or folder id (`1Example…`).
        fields: response fields; empty — `GOOGLE_DRIVE_FIELDS_BY_ID`, i.e. with
            `parents`.
        key_path: the key path; empty — from settings.

    Returns:
        The Drive entry, or `{}`. **An empty dict is a legitimate answer**: no
        such id, it comes from someone else's trash, or the folder was not shared
        to the account.

    Raises:
        RuntimeError: everything but `404` — a disabled API, revoked access,
            a silent Drive.

    ⚠ **Emptiness here does not mean "wrong id".** The same `404` comes for a
    correct id that simply was not shared — the most common reason (see the module
    header). When showing the refusal to a human, talk about "Share", not about a
    typo in the id.
    """
    return await google_drive_get(f'files/{file_id}',
                                  {'fields': fields or GOOGLE_DRIVE_FIELDS_BY_ID,
                                   'supportsAllDrives': 'true'},
                                  key_path, absent_ok=True)


async def google_drive_list(query: str, fields: str = '', key_path: str = '',
                            order_by: str = 'name_natural',
                            pages_max: int = GOOGLE_DRIVE_PAGES_MAX) -> list[dict]:
    """Files matching a Drive query — all pages in one list.

    Search: files matching a drive query, all pages of a drive search in one list, query files name contains a folder

    Args:
        query: the Drive condition (`q`), e.g. `'<id>' in parents and trashed = false`.
        fields: response fields; empty — `GOOGLE_DRIVE_FIELDS`.
        key_path: the key path; empty — from settings.
        order_by: the order; by default "the way a human reads names" — so the
            list does not jump between refreshes.
        pages_max: the page ceiling, a fuse against an endless `pageToken`.

    Returns:
        The list of Drive entries. **An empty list is a legitimate answer**, but
        see the warning in the module header: for a service account it also means
        "nothing was shared".

    ⚠ **Quotes in `query` are not escaped.** Never interpolate a name that came
    from a human: one quote breaks the condition. Drive ids are safe (Drive
    issued them); for names, search by walking (`google_drive_walk`) and compare
    in Python.
    """
    out: list[dict] = []
    page = ''
    for _ in range(max(pages_max, 1)):
        params = {
            'q': query,
            'fields': fields or GOOGLE_DRIVE_FIELDS,
            'pageSize': 1000,
            'orderBy': order_by,
            'supportsAllDrives': 'true',
            'includeItemsFromAllDrives': 'true',
        }
        if page:
            params['pageToken'] = page
        answer = await google_drive_get('files', params, key_path)
        out += answer.get('files', [])
        page = answer.get('nextPageToken', '')
        if not page:
            break
    return out


def google_drive_list_wait(query: str, fields: str = '', key_path: str = '') -> list[dict]:
    """The synchronous entrance to `google_drive_list` — for scripts, CLI and tests.

    Search: synchronous drive file list, drive query for scripts and tests, wait for the drive list
    """
    return asyncio.run(google_drive_list(query, fields, key_path))


async def _token_fetch(key_path: str, scope: str) -> tuple[str, int]:
    """Sign a JWT with the account key and exchange it for an access token.

    The heavy crypto stack loads here, not at module level: file lists are read
    more often than the token is renewed, and importing the module should not
    drag `cryptography` in.
    """
    import base64

    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    try:
        key = json.loads(Path(key_path).read_text(encoding='utf-8'))
    except OSError as err:
        raise RuntimeError(f'the service account key cannot be read: {err}') from err
    if key.get('type') != 'service_account':
        raise RuntimeError(f'this is not a service account key: type={key.get("type")!r}')

    now = int(time.time())
    chunk = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b'=')
    head = chunk(json.dumps({'alg': 'RS256', 'typ': 'JWT'}).encode())
    body = chunk(json.dumps({'iss': key['client_email'], 'scope': scope,
                             'aud': GOOGLE_DRIVE_TOKEN_URL,
                             'iat': now, 'exp': now + 3600}).encode())
    private = serialization.load_pem_private_key(key['private_key'].encode(), password=None)
    signature = private.sign(head + b'.' + body, padding.PKCS1v15(), hashes.SHA256())

    async with http_pool_client(timeout=30) as client:
        response = await client.post(GOOGLE_DRIVE_TOKEN_URL, data={
            'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer',
            'assertion': (head + b'.' + body + b'.' + chunk(signature)).decode(),
        })
    if response.status_code != 200:
        raise RuntimeError(f'Google did not issue a token ({response.status_code}): {response.text[:300]}')
    answer = response.json()
    return answer['access_token'], int(answer.get('expires_in', 3600))


def _key_path(key_path: str = '') -> str:
    """The key path: given by the caller or `GOOGLE_DRIVE_KEY` from settings.

    ⚠⚠ **A relative path counts from the project root, not the working
    directory.** In settings it is naturally written short
    (`google_drive/key.json`), and from a started panel such a path works — the
    panel starts from the root. But a scheduler job, a suite, or a one-off script
    run from anywhere, and the same path will not open for them: the refusal
    looks like "no key" while the key is right there.

    Proven in practice: a gallery job started from a branch working directory
    got "No such file or directory" on all fifty-three questionnaires.
    """
    path = str(key_path or config_get('GOOGLE_DRIVE_KEY', ''))
    if not path:
        raise RuntimeError('the service account key is not set: GOOGLE_DRIVE_KEY')

    if Path(path).is_absolute():
        return path

    from clacoto.config_.config_root import config_root_project_root

    return str(config_root_project_root() / path)


def _error_words(status: int, text: str) -> str:
    """Drive's refusal in words: a disabled API is told apart from other `403`s."""
    if 'has not been used in project' in text or 'accessNotConfigured' in text:
        return ('the Google Drive API is not enabled in the project — '
                'APIs & Services → Enable → Google Drive API')
    return f'Drive refused ({status}): {text[:300]}'


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Read Google Drive with a service account.')
    parser.add_argument('command', choices=['token', 'list', 'shared'],
                        help='token — check access; list — files by condition `q`; '
                             'shared — everything the account sees (empty = nothing shared)')
    parser.add_argument('argument', nargs='?', default='', help='the `q` condition for list')
    parser.add_argument('--key', default='', help='the JSON key path; empty — GOOGLE_DRIVE_KEY')
    args = parser.parse_args()

    try:
        if args.command == 'token':
            got = asyncio.run(google_drive_token(args.key))
            print(f'token received, length {len(got)}')
        else:
            where = args.argument if args.command == 'list' and args.argument else 'trashed = false'
            rows = asyncio.run(google_drive_list(where, key_path=args.key))
            if not rows:
                print('zero files visible — probably the folder is not shared to the account address')
            for row in rows:
                mark = '📁' if row['mimeType'] == GOOGLE_DRIVE_FOLDER_MIME else '📄'
                print(f'{mark} {row["id"]}  {row["name"]}  {row["mimeType"]}')
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')
