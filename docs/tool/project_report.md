# Project report — spec, check, render, publish

> `project_report` turns a task's report spec into Markdown and PDF, checks it before anything goes
> outward, and publishes it only with an explicit confirmation. The project declares the report
> rules and the publisher; the layer supplies the check, render, and the portable folder publisher.

Search: build a task report, check a report before publishing, render a report to markdown and PDF, publish a task report

## 1. What it is for

Use it when a task needs a readable report with screenshots and captions. The spec is a JSON file;
the project declaration in `.clacoto/tools/clacoto_/clacoto_report.py` supplies
`clacoto_report_rules()` and `clacoto_report_publisher()`. The layer owns the portable
`ReportFolderPublisher` for a local folder.

The order is: write the spec → `check` → `render` → `publish --yes`.

## 2. Commands

```bash
python -m clacoto.project.project_report check <spec.json>
python -m clacoto.project.project_report render <spec.json> [--out DIR] [--formats md,pdf] [--root DIR]
python -m clacoto.project.project_report publish <spec.json> [--out DIR] [--formats md,pdf]
    --yes [--folder DIR] [--root DIR]
```

- `spec.json` has `title`, `task`, `author`, `kind`, and `steps`. Each step has `title`, `text`,
  `shots` (paths relative to the spec or absolute), `arrows`, and `highlights`.
- `--out` is the artifact directory; default is `<spec path>-out`.
- `--formats` is a comma-separated list, default `md,pdf`.
- `publish` requires `--yes`; `--folder` selects the portable folder publisher, otherwise the
  project's declared publisher is used.
- `--root` is the project root for the rules and publisher; `check` takes no `--root`.

Exit codes: `0` — clean, rendered, or published; `1` — check problems or a failed PDF check; `2` —
the spec cannot be read or rendered, `--yes` is missing, or there is no publisher.

## 3. How it works

`project_report_load` reads the spec and records its directory; relative shots resolve against it.
`project_report_check` runs the project's kind rules plus the shared checks: a title, task and
author, non-empty steps and step headings, text or shots in each step, missing frame files, a frame
name used twice, arrows pointing at a foreign frame and each arrow having a box, and the steps
mandatory for the report kind. `project_report_render` writes `report.md` and `shots/`; arrows are drawn on
copies by `image_arrows`, and the PDF is printed by the shared `pdf_report`. `publish` runs the
check first and only then calls the project publisher; the folder publisher is the portable
alternative. `project_report_save` writes a spec with `O_EXCL`, so it never overwrites an existing
file.

A project's `ReportPublisher` supplies the destination, its keys, and the comment format — the
layer does not guess a project's ground. The portable `ReportFolderPublisher` is a copy into a
local folder. Every `publish` leaves a trace in runs through `project_run_save`.

## 4. Worked example

A minimal spec:

```json
{
  "title": "Orders: accept a payment",
  "task": "TASK-42",
  "author": "team",
  "kind": "feature",
  "steps": [
    {"title": "What changed", "text": "The accept endpoint now records the payment."},
    {"title": "Proof", "text": "The page shows the new state.", "shots": ["shots/accept.png"]}
  ]
}
```

```bash
python -m clacoto.project.project_report check report/spec.json
python -m clacoto.project.project_report render report/spec.json --out report/out
python -m clacoto.project.project_report publish report/spec.json --out report/out --yes --folder report/published
```

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `check` lists a missing frame | The shot path is relative to the spec file, not to the current directory; fix the path. |
| A mandatory step is missing | The project's `clacoto_report_rules()` requires it for this `kind`; add the step or use the right kind. |
| `publish` refuses | `--yes` is missing, or the check still has problems. Run `check` first. |
| `no publisher` | The project declared none and `--folder` was not given. Add a publisher or pass a folder. |
| PDF rendering fails | The PDF backend or its dependencies are unavailable; render `--formats md` to verify the content first. |
| An arrow points at a foreign frame | The arrow's `shot` must be one of the step's own `shots`. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4c853a84
project_report 2bc85d72
-->
