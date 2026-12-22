# A public HTML page on GitHub Pages

> A finished page (a report, a landing, a diagram) needs a link that opens without login. `github_pages` collects the HTML and everything it references, checks texts for secrets, and publishes to GitHub Pages under the `gh` account: by default — a trial run, real publishing only with `--yes`.

## How

```python
from github_.github_pages import github_pages_publish

r = github_pages_publish('reports/site', 'weekly-report', title='Report for the week')
r['dry_run']   # True — a rehearsal, nothing created and nothing pushed
r = github_pages_publish('reports/site', 'weekly-report', yes=True)
r['url']       # https://LOGIN.github.io/weekly-report/
r['files']     # what left: index.html and the referenced files
```

```bash
PYTHONPATH=. python -m clacoto_tools.github_.github_pages publish reports/site --repo weekly-report --title "Report" --yes
PYTHONPATH=. python -m clacoto_tools.github_.github_pages status --repo weekly-report
```

What happens during publishing:

- a staging copy: only `index.html` (or the single html file) and what the page references (`src`/`href`, `url()` inside css); files nobody references are not copied; a link leaving the directory, a symlink and `.env*` — refusal;
- html without a doctype gets wrapped: doctype, `lang` (default `ru`), charset, viewport, `body{margin:0}`, title; `robots noindex,nofollow` — unless `--index-ok` is given; `.nojekyll` always;
- every text file is scanned line by line: `logging_secret_clean` + token shapes (`ghp_`, `AKIA`, JWT, `PRIVATE KEY`) + every `--forbid` rule (case-insensitively); a hit stops the publishing, naming the file and the line without printing the value itself; ⚠ images and binaries are not scanned for secrets — the output says so;
- the commit goes under a GitHub noreply address (`{id}+{login}@users.noreply.github.com`), not under a real email; push over HTTPS with `gh auth git-credential` (SSH is closed on this machine);
- a new repository is created via `gh repo create … --public`; an existing one must be public and carry the `.pages-publish` marker — otherwise refusal; an update — a commit on top of `origin/main`, never force push;
- Pages is enabled through the API (`409` — already enabled), then the tool waits until every file is served in the new version: a 200 code alone is little, an old page answers with it right away.

⚠ Publishing is irreversible: the page becomes public at once, and the link will spread. The trial run shows the target URL, the file list with sizes, and words about what will become public — without `--yes` nothing is created.