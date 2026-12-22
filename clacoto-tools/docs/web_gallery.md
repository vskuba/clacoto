# Photos from a gallery page: full-size links and a download without a browser

> Questionnaires and catalogs (Acme and surroundings) give out in HTML thumbnails with a lazy
> markup, and the original — is the same file without a suffix. A `web_gallery(url)` squeezes
> full-size links out of a dump and knows which of them is guessed; a `web_gallery_download`
> downloads with a rollback to the actual variant on a 404. The tool is
> `clacoto_tools/web_/web_gallery.py`, the CLI: `python3 -m clacoto_tools.web_.web_gallery URL [--out DIR]`.

## 1. The boundary with the `web_` family

A `web_insta` is a polaris-dump of Instagram, it has its own candidates and its own UA; here —
an ordinary HTML with a `data-src`/`srcset` of an arbitrary site. Neither a browser nor walls:
there are plenty of links in the dump, a Chrome is not raised at all.

## 2. The order

First a list (`web_gallery`), then a download (`web_gallery_download`): tag by tag the candidates
of all lazy attributes are collected, merged by the base of a name,
a variant without a suffix hits the guessed one. The names are kept as in the dump — on such
sites that is already a hash of the content; a `gallery.json` is appended to, what is already downloaded is not
re-downloaded.

## Pitfalls

- **a `src` almost everywhere is a thumbnail**: one must look at all the candidates of a tag, not the
  first; a `srcset` — comma-separated with descriptors, an address without a descriptor.
- **the thumbnail suffixes differ between sites** (`-s`, `-thumb`, `-200x…`): an original is
  derived by squeezing and may be GUESSED — one must download with a rollback, not silently 404.
- **service graphics** (a logo, a lazy-load placeholder) does not go into the selection:
  `.svg`/`.ico` are cut off at the entrance.
