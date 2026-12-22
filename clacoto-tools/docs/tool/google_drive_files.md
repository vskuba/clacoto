# Google Drive — service account, tree, previews

> A personal account does not fit for machine reading of Drive — and that turns out not
> in theory but on the third hour of work. A service account removes all three tolls at once,
> costs a single "Share" press and is checked with one command.

Search: read google drive with a service account, list drive files, walk a drive folder, download drive file bytes, drive thumbnail

## 1. Purpose

Read Google Drive with a service account: the tree and previews.

## 2. Commands

```bash
PYTHONPATH=. python3 -m clacoto_tools.google_drive_.google_drive_ token        # is there access at all?
PYTHONPATH=. python3 -m clacoto_tools.google_drive_.google_drive_ shared       # what the account can see
```

## 3. How it works

### 3.1 Right now

```bash
PYTHONPATH=. python3 -m clacoto_tools.google_drive_.google_drive_walk App --groups
PYTHONPATH=. python3 -m clacoto_tools.google_drive_.google_drive_walk 1ExampleDriveIdAAAAAAAAAAAAAAAAAA
PYTHONPATH=. python3 -m clacoto_tools.google_drive_.google_drive_bytes App anna --width 400 --out t.jpg
```

There is one setting: `GOOGLE_DRIVE_KEY` — the **path** to the service account's JSON key.
A path, not a value: a private key in an environment variable is read by anyone who
sees the process environment, and in the repository it cannot be there either.

### 3.2 Why a service account, not a personal one

The choice is not a matter of taste. A personal account needs a person's consent in a browser, and that is
three separate tolls — all verified live:

| Toll | How it looks |
|-------|--------------|
| Return address | `redirect_uri` is registered in advance and must match as a string. Sixteen plausible candidates — all `Error 400: redirect_uri_mismatch`, and that is **before** the login window |
| Token term | In a project with the *Testing* status a refresh token lives **seven days** regardless of use. Further on — `invalid_grant` and a new consent by hand |
| Verification | Publishing to production with the `drive.readonly` scope — app verification and an annual security assessment (CASA): other people's files are read |

Separately, "a flow for devices without a keyboard" falls away: `Only clients of type
'TVs and Limited Input devices' can use the OAuth 2.0 flow`.

⚠ **Working `client_id` and `client_secret` do not mean "there is access".** You can
check the pair like this: a token request with a deliberately unfit refresh answers `invalid_grant` if the
client is recognized, and `401 invalid_client` if not. The pair
can be perfect — and still useless, because a refresh token is born
**only** from a human pressing "Allow". The keys are the right to
ask, not the answer.

A service account is not a person: it takes a token by signing a JWT with its own key, in fractions of
a second, without a browser and without an expiry on the consent. And it sees **only
what was shared** — not the owner's whole Drive, as `drive.readonly` does for a personal one.

### 3.3 The main rake: "you were not shared with" looks like "empty"

The account sees only what was given to it. Therefore a forgotten "Share"
answers not with a refusal but with an **empty list** — indistinguishable from an empty folder. Time
is lost on this: the key works, a token is issued, the Drive API is on, and `files.list`
returns zero.

The sign that tells them apart:

```python
await google_drive_list('trashed = false')     # empty — it means nothing was shared
```

With configured access this request **is never** empty. When showing the result
to a person, tell them the account's address and the word "Share" — otherwise they will go
renaming folders they cannot see.

Next to it stands a second refusal of the same nature: **the Drive API is not enabled in the
project**. It comes as a `403` with the text `has not been used in project` and is recognized
separately — otherwise it is taken for a permissions problem.

### 3.4 A folder is set three ways, and a rename survives two

The "this is the shared folder" setting comes from a person in the form they
copied it in, and there are exactly three kinds — number, address-line link, name:

```
1ExampleDriveIdAAAAAAAAAAAAAAAAAA                          number
https://drive.google.com/drive/folders/1ExampleDriveIdAAAAAAAAAAAAAAAAAA?usp=sharing   link
1. Photos_models_data _all_sites                           name
```

All three are parsed by `google_drive_folder(ref)` — it is the entry point for any
reader of the folder. Separately, the number from a link is extracted by `google_drive_id_of`.

⚠⚠ **A name is the frailest of the three, and the frailty is someone else's.** The folder we were
shared with is run by its owner: they will rename it, drop the numbering, move it — and
the name-based setting will silently stop finding it, answering "no such folder". The Drive
number is eternal and survives both a rename and a move. Therefore a name is fit
while the folder is yours; for someone else's the right answer is the number.

⚠⚠ **An exact name misses more often than it seems: names with junk spaces are
the norm.** Taken from a live Drive, 27.10.2026: of 12 folders three have an extra space —
`' petrova_oksana'` with a leading one, `'Sokolova Raya  (me)'` with a doubled
one inside, `'1. Photos_models_data _all_sites '` with a trailing one. A person who picked
a name from a list shown to them sees "no such folder" and goes looking for a typo
they never made. Therefore name search is two-pass: an exact query, and if it did not
find — a walk over the folder list comparing without edge spaces.

⚠ **The order of passes is what the question prices.** A number costs one request, an exact
name — one, the forgiving pass — one listing of all folders under the parent (and without
a parent — everything visible). Therefore the forgiving pass is always last.

⚠ **A parent narrows the number too.** A setting of the "the girl's folder inside the shared one"
kind must reject a correct number lying in the wrong folder — otherwise one
typo in the setting silently drags someone else's folder from the other end of the Drive into
the work.

⚠ **"No such number" and "the number was not shared with you" are the same `404`.** It
comes back as an empty dictionary (`google_drive_file`), and it must be shown to a person
in words about "Share", not about a typo in the number: the second reason
is met far less often than the first (§3.3).

### 3.5 The layout is invented by a person, not by code

Behind a folder named "the photo folder" there is almost always another level:

```
App/
└── user1@example.net/
    └── photo/
        ├── intim/
        └── public/     anna.png
```

Code that asks only for direct children will see zero pictures here and honestly
say "no photos" — a refusal truthful in form and useless in essence. Therefore
the walk goes **deeper**, and intermediate levels' names are not hardcoded: they were named
by whoever laid it out, and tomorrow they will add a third level.

⚠ **A leaf's path is the grouping itself.** What someone shown the result needs is not "forty
files" but "forty files laid out the way the person laid them out". Each
leaf carries its own `path`, and groups are taken from it, not from one's own category list.

⚠ The depth ceiling is a fuse, not the expected layout: a folder shortcut
pointing to an ancestor turns the walk into an endless one.

### 3.6 A preview against the original — two orders of traffic

Measured on a live snapshot:

| What | Size |
|-----|--------|
| the original `1768×2656` | 8,534,073 B |
| its own preview 400 wide | 139,158 B |

**61 times.** A grid of forty tiles costs ~5 MB in previews and ~340 MB in
originals. Everything shown as a list must take previews; the original — by
a separate human action.

⚠ **A private file's preview link must not be given to a browser.**
`thumbnailLink` requires our credentials and lives for hours: put into `<img
src>`, someone else's browser will answer it with a login page. Previews are proxied — the bytes
are taken by the server and served by its own handle, the token stays inside.

⚠ **Ask for sizes from a closed set.** Drive will cut any, but mismatch breaks
the cache: the same tile as 399 and as 400 — two different pictures for both
the browser and Drive itself.

⚠ **A freshly uploaded file comes without `thumbnailLink`** — Drive draws previews not
at once. This is not an error and not a reason to hide the file: a stub tile will come alive on
the next walk.

⚠ **A redirect instead of bytes — that is a refusal.** Without an explicit check the caller
will save the login form's HTML under a picture's name and learn about it only by opening
the "broken" file.

### 3.7 The same file is recognized without downloading

`files.list` gives `md5Checksum` together with size and edit time. So the
question "has this photograph already been processed?" is solved by metadata — no need to download eight
megabytes for a comparison. For indexes and one-off processing that is the
key: checksum and size matched — the file is the same.

### 3.8 What does not belong here

- **Writing to Drive.** The scope is read-only, and this is deliberate: the tool
  is meant to show someone else's folder, not to run it.
- **Whole videos.** For a video recording the preview is the first frame, it is here; the file itself is
  tens of megabytes whose road is to the Drive viewer by link, not through our own
  channel.
- **A personal account.** Section 2 explains why; if it is still needed,
  only the way of getting the token changes — everything upstream will not notice.

## 4. Known problems

1. **A service account is not a personal account.** A file must be shared with the service account
   or with a folder it can see; "you were not shared with" looks like an empty listing.
2. **A folder is set three ways and a rename survives two.** Use the id when the name can change.
3. **A preview and the original cost different traffic.** Check the preview before downloading.
4. **The layout is invented by a person.** The code does not decide where a file belongs.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f3f15f70
google_drive  09172fa7  unverified
google_drive_bytes 842d7ef5  unverified
google_drive_walk cac996e6  unverified
-->
