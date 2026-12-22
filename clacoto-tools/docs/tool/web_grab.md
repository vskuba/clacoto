# A batch of links into honest files: the type by a head, a browser's UA, a refusal in words

> A downloaded batch of ".jpg" turns out, by half its size, to be a Cloudflare page, and
> an `is_file()` of such a stump is true. A `web_grab(urls, into_dir)` downloads as
> it is given out: the type by a magic head (`file_check`), a browser UA, a page
> instead of a file — an honest refusal, not a silent `.jpg` with an `<html>` inside.
> The tool is `clacoto_tools/web_/web_grab.py`, the CLI:
> `python3 -m clacoto_tools.web_.web_grab URL… --to DIR [--path dot.path.json]`.

## 1. The boundary with the neighbors

A `web_peek` answers the question "what did the server send" (one answer, by eye),
a `web_gallery` takes originals out of a gallery page. Here — a batch of links
(or a JSON-API, where the links lie under a dotted path with a `*`) and not a question more:
download, check the head, honestly report each address.

## 2. A JSON-API unfolds into links

Under a `path` the answer is first parsed by the same dotted path as in a `web_state`
(a `'*'` goes both through lists and through a dictionary's values — with MediaWiki the `pages` keys
are page ids), and the links already obtained are downloaded by the same order.

## Pitfalls

1. **"intact" of an HTML stump with a picture's extension is a lie without this module**:
   an `is_file()` is true, a trainer then silently learns on an `<html>`; here a decoy
   does not live to the disk — a `why` is named.
2. **a UA is not an ornament**: CDNs give out a placeholder to curl-like agents; the default is
   a browser one, call with your own `ua=` only deliberately.
3. **the type is defined by a head of bytes, not by an extension in a URL**: for a file without
   an extension the tail is substituted as guessed, and the reverse — a head that did not match
   is seen at once.
