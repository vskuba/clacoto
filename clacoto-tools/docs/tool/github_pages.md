# A public HTML page on GitHub Pages — stage a page, scan it for secrets, and publish it to a gh-pages branch

> Collect an HTML page and the files it references, scan texts for secrets, and publish to GitHub Pages as a dry run unless `--yes` is given.

Search: publish html page to github pages, dry run github pages, scan page for secrets, gh pages public link, update pages repository

## 1. What it is for

A finished page, a report, a landing, or a diagram needs a link that opens without login.
`github_pages` collects the HTML and everything it references, checks texts for secrets, and
publishes to GitHub Pages under the `gh` account. By default it is a trial run; real publishing
needs `--yes`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.github_.github_pages publish reports/site --repo weekly-report --title "Report" --yes
PYTHONPATH=clacoto-tools python -m clacoto_tools.github_.github_pages publish reports/site --repo weekly-report
PYTHONPATH=clacoto-tools python -m clacoto_tools.github_.github_pages status --repo weekly-report
```

`publish` takes a directory or one `.html` file. `--repo` is the repository name without owner.
`--title` is used for the wrapped page's `<title>` when the input has none (default: the repository
name) and for the commit message; `--lang` sets `<html lang>` only when wrapping without a doctype
(default `ru`); `--index-ok`
allows indexing; `--forbid` adds a case-insensitive forbidden-word regex (repeatable); `--yes`
publishes for real. `status` is read-only. A dry run still reads the gh account to print the
target URL, so gh must be authenticated. The CLI exits 0 on success, 1 on publication error, 2 on
a wrong subcommand.

## 3. How

```python
from clacoto_tools.github_.github_pages import github_pages_publish

r = github_pages_publish('reports/site', 'weekly-report', title='Report for the week')
r['dry_run']   # True: a rehearsal, nothing created and nothing pushed
r = github_pages_publish('reports/site', 'weekly-report', yes=True)
r['url']       # https://LOGIN.github.io/weekly-report/
r['files']     # index.html, .pages-publish, .nojekyll, and the referenced files
```

What happens during publishing:

- A staging copy holds the entry `index.html`, what the page references through `src`, `href`,
  `poster`, `srcset`, and `url()` in CSS or inline `style`, `.nojekyll`, and the `.pages-publish`
  marker. Unreferenced files are not copied. A link leaving the directory, a symlink, and a file
  name looking like a key or secret are refused — including a symlinked entry file itself.
- HTML without a doctype is wrapped with doctype, `lang`, charset, viewport, `body{margin:0}`, and
  a title when the input has none. `robots noindex,nofollow` is added unless `--index-ok` is
  given. `.nojekyll` is always written.
- Every text file is scanned line by line: `logging_secret_clean`, token shapes (`ghp_`, `AKIA`,
  JWT, `PRIVATE KEY`), and every `--forbid` rule (case-insensitive). A hit stops publishing and
  names the file and line without printing the value. Images and the listed binary extensions
  (fonts, audio, video) are skipped; a file that does not read as UTF-8 stops publication instead
  of being scanned.
- The commit goes under a GitHub noreply address (`{id}+{login}@users.noreply.github.com`), not a
  real email. Push is over HTTPS with `gh auth git-credential`; SSH is closed on this machine.
- A new repository is created with `gh repo create ... --public`. An existing one must be public
  and carry the `.pages-publish` marker, otherwise publication is refused. An update is a commit
  on top of `origin/main`, never a force push.
- Pages is enabled through the API (`409` means already enabled). The tool waits until every file
  whose relative path does not start with a dot is served in the new version: a 200 alone is
  little, because an old page answers with it at once. The wait allows 180 seconds, polling every
  5 seconds.

## 4. Worked example

Publish a report as a dry run, inspect the file list, then publish for real:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.github_.github_pages publish reports/site --repo weekly-report --title "Weekly report"
PYTHONPATH=clacoto-tools python -m clacoto_tools.github_.github_pages publish reports/site --repo weekly-report --title "Weekly report" --yes
```

The first run prints the target URL, the files with sizes, and what would become public. Only the
second creates the repository, pushes, and enables Pages.

## 5. Pitfalls

- Publishing is irreversible: the page becomes public at once and the link spreads. Without
  `--yes` nothing is created.
- A link leaving the source directory, a symlink, or `.env*` stops the publication — including
  a symlinked entry `index.html`. Fix the source rather than relaxing the rule.
- Images and the listed binary extensions are skipped by the scan. Do not put a secret in an
  image.
- An existing repository without `.pages-publish` is refused, not adopted.
- A status 200 for the page is not proof of the new version. The tool waits for every file whose
  relative path does not start with a dot.
- A real publish whose staged page is unchanged stops with `the page did not change — nothing to
  publish`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          18db4699
github_pages  4abf57a5
-->
