# Auth Rules — authentication, roles, permissions

> Permissions are checked **by capability, not by role name**. The check is attached to the
> endpoint declaratively. Roles are data in the DB, not constants in the code.

Search: authentication by session in db, roles are data not code, declarative permission check, field level policy, protected entity checklist

## 1. Authentication

A session in the DB (token in cookie/header), not a signature in a token — because a session
must be revocable instantly and the list of active ones must be visible.

- passwords — salted hash only, never a reversible transform
- session lifetime + extension on activity
- logout deletes the record, not only the cookie
- one "get the current user" function, used everywhere; no endpoint parses the cookie itself

## 2. Roles are data, not code

Roles and their permission sets are stored in the DB and added without a deploy. The code
hardcodes at most one role — the superadmin one, so the system cannot be locked out from
outside.

### 2.1 The permission check is declarative

Permissions are required at the endpoint level via a dependency class:

```python
class AuthChecker:
    def __init__(self, required_permissions: list[str]):
        self.required_permissions = required_permissions

    async def __call__(self, request) -> Session:
        current_user = await auth_get_current_user(request)
        user_permissions = auth_role_permissions(current_user.role)
        for perm in self.required_permissions:
            if perm not in user_permissions:
                raise Forbidden("Not enough permissions")
        return current_user
```

Applied — in the route declaration, not inside the function body. Then the list of
requirements is visible when reading the signature, not hidden in the handler's twentieth
line.

### 2.2 ⚠️ Never check the role by name

```python
if user.role == 'admin':      # ❌ a second full-power role appeared — broke silently
if auth_role_is_full(role):   # ✅ capability check
```

Comparison with a literal breaks with every role added, and breaks **silently**: the code
does not fail, it just stops letting someone in (or starts letting the wrong ones in). Any
role check must be a capability predicate.

### 2.3 Permission granularity

Permissions are split by **action**, not by page. View, edit, delete, start/stop, restore —
different permissions if they have different consequences. A read-only role should get
exactly view.

## 3. Field-level policies

A role may have the right to the entity as a whole, but not to individual fields. A policy is
a dict `entity → role → field list` with a mandatory fallback key `'*'`:

```python
POLICY = {
    '<entity>': {
        'admin':   {'read': '*',                 'write': '*'},
        '<role>':  {'read': ['id', 'title'],     'write': ['title']},
        '*':       {'read': ['id', 'title'],     'write': []},
    },
}
```

Two functions: a read field filter and a write field filter. **The write filter is
mandatory** — otherwise a role without the right to a field will send it in a `PATCH` and
change it.

The fallback `'*'` is needed so that a new role gets the minimum by default, not everything.

## 4. New protected entity: checklist

1. Declare action permissions (`<entity>_view`, `<entity>_edit`, …) and hand them out to
   roles.
2. Attach the check dependency to all routes of the entity.
3. If fields are unequal — add the entity to the field policy **together with the `'*'`
   key**.
4. Run the write filter at the input of the `UPDATE` (not only the read filter on output).
5. Check under a limited role, not only under admin.

## 5. Test account

For integration tests — **a separate full-power account, not an admin one** (see
[testing](testing.md) §3). The reason: its sessions are visible in the logs separately, and
"who did this — a human or the suite" becomes an accountable question. The password — in the
local environment file, never in test code.

## 6. Pitfalls

1. **`role == 'admin'`** — breaks silently when a role is added
2. **Permission check inside the handler, not in the route declaration** — easy to forget in
   a new method
3. **Field filter only for reading** — writing remains a hole
4. **No `'*'` key in the policy** — a new role gets access to everything
5. **One permission per page instead of per action** — a read-only role can delete
6. **Checked only under admin** — 403 is found by a user, not by a developer

## 7. Why

A capability check keeps permissions out of role-name conditionals, and a session row can be revoked at once.

## 8. Example

❌ `if user.role == 'admin': ...` inside the endpoint.
✅ `AuthChecker(['task_write'])` on the endpoint, with the permission set read from the role row.
