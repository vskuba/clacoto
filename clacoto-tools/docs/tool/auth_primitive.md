# Auth primitive — tokens, password hashes, and request extraction

> Shared authentication mechanics: generate and hash passwords, create tokens, extract a token from headers, and look up its user.

Search: auth token from request headers, bearer or x-api-key token, password hash with bcrypt, generate random auth token, dummy hash for login timing

## 1. What it is for

`auth_primitive` contains the parts that are the same in any service with tokens and passwords.
It hashes passwords with bcrypt, generates tokens, extracts a token from `Authorization: Bearer`
or `X-API-KEY`, and resolves a token through a caller-supplied database query. Role models and permissions stay in the project.

A dummy hash makes a nonexistent login cost the same as a real one, so response timing does not
reveal which usernames exist.

## 2. How to call

```python
from clacoto_tools.auth_.auth_primitive import (
    auth_password_hash, auth_token_new, auth_token_of, auth_token_user,
)

password_hash = auth_password_hash('secret')
token = auth_token_new()
presented = auth_token_of(request)
user = await auth_token_user(token, db, 'SELECT id, role FROM users WHERE token = $1')
```

`auth_token_of` accepts a bearer token, a bare token in `Authorization`, or `X-API-KEY`. The
prefix is optional. `auth_token_user` takes the token, a database handle, and the project's
query.

## 3. Worked example

Create a token for a new session and read it back from a request:

```python
from clacoto_tools.auth_.auth_primitive import auth_token_new, auth_token_of, auth_token_user

token = auth_token_new()
# store a hash of the token with the user
presented = auth_token_of(request)
user = await auth_token_user(presented, db, 'SELECT id, role FROM sessions WHERE token = $1')
```

`auth_token_user` is async: call it with `await` from an async handler. The project decides what to
store and how to compare it; the module provides the token shape and the request extraction.

## 4. Known problems

- `auth_password_hash` is for storage; the module has no verify function. Compare with
  `bcrypt.checkpw` in the project.
- A bare token in `Authorization` is accepted for convenience. Do not treat that as proof the
  client follows the standard.
- The dummy hash is only useful when the project uses it for unknown users. A different code
  path with a different timing still leaks existence.
- `auth_token_user` executes the query the caller passes. It does not validate the SQL, and it
  is async.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a2a56171
auth_primitive bc1b4f31  unverified
-->
