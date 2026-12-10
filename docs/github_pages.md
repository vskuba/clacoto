# Публичная HTML-страница на GitHub Pages

> Готовой странице (отчёту, лендингу, схеме) нужна ссылка, которая открывается без входа. `github_pages` собирает HTML и всё, на что он ссылается, проверяет тексты на секреты и выкладывает на GitHub Pages под учёткой `gh`: по умолчанию — пробный прогон, настоящая публикация только с `--yes`.

## Как

```python
from github_.github_pages import github_pages_publish

r = github_pages_publish('reports/site', 'weekly-report', title='Отчёт за неделю')
r['dry_run']   # True — репетиция, ничего не создано и не запушено
r = github_pages_publish('reports/site', 'weekly-report', yes=True)
r['url']       # https://LOGIN.github.io/weekly-report/
r['files']     # что уехало: index.html и ссылочные файлы
```

```bash
PYTHONPATH=. python -m github_.github_pages publish reports/site --repo weekly-report --title «Отчёт» --yes
PYTHONPATH=. python -m github_.github_pages status --repo weekly-report
```

Что происходит при публикации:

- staging-копия: только `index.html` (или единственный html-файл) и то, на что страница ссылается (`src`/`href`, `url()` внутри css); файлы, на которые никто не ссылается, не копируются; ссылка, уходящая из каталога, симлинк и `.env*` — отказ;
- html без doctype оборачивается: doctype, `lang` (по умолчанию `ru`), charset, viewport, `body{margin:0}`, title; `robots noindex,nofollow` — если не задан `--index-ok`; `.nojekyll` всегда;
- каждый текстовый файл сканируется построчно: `logging_secret_clean` + формы токенов (`ghp_`, `AKIA`, JWT, `PRIVATE KEY`) + каждое правило `--forbid` (регистронезависимо); попадание останавливает публикацию, называя файл и строку, не печатая само значение; ⚠ картинки и бинарники на секреты не сканируются — в выводе об этом сказано;
- коммит идёт под noreply-адресом GitHub (`{id}+{login}@users.noreply.github.com`), а не под настоящим email; push по HTTPS с `gh auth git-credential` (SSH на этой машине закрыт);
- новый репозиторий создаётся `gh repo create … --public`; существующий должен быть публичным и нести маркер `.pages-publish` — иначе отказ; обновление — коммит поверх `origin/main`, никогда force push;
- Pages включается через API (`409` — уже включён), затем инструмент ждёт, пока каждый файл отдастся новой версией: одного кода 200 мало, старая страница отвечает им сразу.

⚠ Публикация необратима: страница становится публичной сразу, и ссылка разойдётся. Пробный прогон показывает целевой URL, список файлов с размерами и слова о том, что станет публичным — без `--yes` не создаётся ничего.