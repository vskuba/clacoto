"""
A report on a finished task: a JSON spec → a check → markdown + PDF → publication, outward only with --yes.

Search: build a task report; check a report before publishing; render a report to markdown and PDF.
Documentation: project_report

"Build the task report" used to be one script per project: pictures went into a single folder, the
text was written to comment.txt, and publication lived in the same file and fired at a live task
on a single wrong flag. Here the mechanics is shared while the address is a project declaration:
`ReportSpec` (steps, pictures, arrows on them) is checked by `project_report_check` before the
first outward action, rendered into markdown and PDF (printing — the shared `pdf_.pdf_report`), and
where to publish is decided by `ReportPublisher`, which the project declares itself in
`.clacoto/clacoto_/clacoto_report.py` (`clacoto_report_publisher()`; rules by report kind —
`clacoto_report_rules()`).

    cct project.project_report check spec.json
    cct project.project_report render spec.json --out out/ --formats md,pdf
    cct project.project_report publish spec.json --out out/ --yes

There is deliberately no Jira/Confluence layer: every project has its own platform and its own
mandatory steps; the layer only carries the portable `ReportFolderPublisher` — a copy into a local
directory (for a rehearsal and for "publish into a folder"). A spec is never overwritten on save
(the same O_EXCL as the run traces), publication happens only on an explicit `--yes`: the report
goes outward once and stays visible to its readers forever.
"""
import argparse
import json
import os
import shutil
import sys
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from clacoto.project.project_run_artifact import project_run_save
from clacoto.project.project_tools import (PROJECT_TOOLS_REPORT_FILE, PROJECT_TOOLS_NS, project_tools_declaration,
                                project_tools_load)

# The project declaration functions in `.clacoto/clacoto_/clacoto_report.py`.
PROJECT_REPORT_PUBLISH_FN = 'clacoto_report_publisher'
PROJECT_REPORT_RULES_FN = 'clacoto_report_rules'


# ---------------------------------------------------------------------- model

@dataclass
class ReportStep:
    """One report step: a heading, text, shots and arrows on them.

    Args:
        title: the step heading; the report kind rules ask for the mandatory ones by it.
        text: what the step did; empty together with an empty `shots` — the report fails the check.
        shots: paths to the pictures (relative to the spec file or absolute).
        arrows: [{'shot': a path from `shots`, 'box': [x, y, w, h], 'label': a caption}] —
            at render time the frame with the arrow is drawn by `image_.image_arrow` on a copy of the shot.
        highlights: short accent captions, printed as a list under the text.
    """
    title: str = ''
    text: str = ''
    shots: list = field(default_factory=list)
    arrows: list = field(default_factory=list)
    highlights: list = field(default_factory=list)


@dataclass
class ReportSpec:
    """A report: the task, the author, the kind, the steps. The JSON form — the same keys, extras go to `extra`.

    Args:
        title: the report heading.
        task: the task identifier — an opaque string, the layer does not parse it.
        author: who writes the report.
        kind: the report kind (`feature`, `bugfix`, …); the project declares the rules by kind.
        steps: a list of `ReportStep`.
        extra: JSON keys the layer does not know — they reach the file as they are.
        base: the directory of the spec file (not written into JSON); relative shot paths are
            resolved against it, a render from the publication directory does not lose them.
    """
    title: str = ''
    task: str = ''
    author: str = ''
    kind: str = 'feature'
    steps: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)
    base: str = ''

    def to_dict(self) -> dict:
        """The JSON form of the spec: a dict with the keys `title`, `task`, `author`, `kind`, `steps`."""
        got = {'title': self.title, 'task': self.task, 'author': self.author,
               'kind': self.kind,
               'steps': [{'title': s.title, 'text': s.text, 'shots': list(s.shots),
                          'arrows': list(s.arrows), 'highlights': list(s.highlights)}
                         for s in self.steps]}
        got.update(self.extra)
        return got


_STEP_KEYS = ('title', 'text', 'shots', 'arrows', 'highlights')


def project_report_load(path: str) -> ReportSpec:
    """
    Read the report spec from a JSON file; tie relative shots to its directory.

    Search: read the report spec from json, load a report file with shots tied, open the report spec

    Args:
        path: the path to spec.json.

    Returns:
        ReportSpec: the steps are `ReportStep`, unknown keys go to `extra`.

    Raises:
        ValueError: the file does not read or is not a JSON object.
    """
    file = Path(path)
    try:
        raw = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f'spec {path}: {exc}') from None
    if not isinstance(raw, dict):
        raise ValueError(f'spec {path}: a JSON object is expected')
    steps = []
    for one in raw.get('steps') or []:
        if not isinstance(one, dict):
            raise ValueError(f'spec {path}: a report step must be an object')
        steps.append(ReportStep(**{k: one.get(k) or [] if k in ('shots', 'arrows', 'highlights')
                                   else one.get(k, '') for k in _STEP_KEYS}))
    known = {'title', 'task', 'author', 'kind', 'steps'}
    return ReportSpec(title=raw.get('title', ''), task=str(raw.get('task', '')),
                      author=raw.get('author', ''), kind=raw.get('kind', 'feature'),
                      steps=steps, extra={k: v for k, v in raw.items() if k not in known},
                      base=str(file.resolve().parent))


def project_report_save(spec, path: str) -> Path:
    """
    Save the report spec as JSON without overwriting an existing file (O_EXCL).

    Search: save the report spec without overwriting, json report under an exclusive create, write the report spec

    Args:
        spec: a `ReportSpec` or a dict in the JSON form.
        path: where to write; the directory is created.

    Returns:
        Path: the created file.

    Raises:
        FileExistsError: the file already exists — someone else's spec edits would be erased silently.
    """
    raw = spec.to_dict() if isinstance(spec, ReportSpec) else dict(spec)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(raw, ensure_ascii=False, indent=2) + '\n'
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise FileExistsError(f'{target} already exists: a spec does not overwrite foreign edits') from None
    with os.fdopen(fd, 'w') as handle:
        handle.write(text)
    return target


# --------------------------------------------------------------------- the check

def project_report_check(spec, rules=None) -> list[str]:
    """
    Check the report before publication: empty steps, missing shots, the mandatory ones by kind.

    Search: check the report before publishing; what a report misses before publication;
    is the report ready to publish.

    Args:
        spec: a `ReportSpec` (shot paths resolve against `spec.base`).
        rules: {kind: [headings of mandatory steps]} — from `clacoto_report_rules()`;
            a kind missing from the dict — no requirements.

    Returns:
        list[str]: the problem lines; empty — the report may be published.
    """
    problems = []
    if not spec.title.strip():
        problems.append('the report heading is empty')
    if not str(spec.task).strip():
        problems.append('the task is not named (`task`)')
    if not spec.author.strip():
        problems.append('the author is not named (`author`)')
    if not spec.steps:
        problems.append('the report has no steps at all')
    seen = {}
    for number, step in enumerate(spec.steps, 1):
        if not step.title.strip():
            problems.append(f'step {number}: the heading is empty')
        if not step.text.strip() and not step.shots:
            problems.append(f'step {number} ({step.title or "unnamed"}): neither text nor shots')
        shot_names = set()
        for shot in step.shots:
            file = _project_report_path(spec, shot)
            if not file.is_file():
                problems.append(f'step {number}: the shot was not found: {shot}')
            name = Path(str(shot)).name
            if name in shot_names or seen.setdefault(name, number) != number:
                problems.append(f'step {number}: the shot name {name} is taken by another shot')
            shot_names.add(name)
        for arrow in step.arrows:
            if str(arrow.get('shot', '')) not in [str(s) for s in step.shots]:
                problems.append(f'step {number}: the arrow points at the shot {arrow.get("shot")!r}, '
                                f'which the step does not show')
            elif not arrow.get('box'):
                problems.append(f'step {number}: the arrow has no box [x, y, w, h]')
    required = (rules or {}).get(spec.kind) or []
    titles = {step.title.strip().casefold() for step in spec.steps}
    for want in required:
        if str(want).strip().casefold() not in titles:
            problems.append(f'the step "{want}" is mandatory for the report kind {spec.kind!r} and the report lacks it')
    return problems


# ----------------------------------------------------------------------- the render

def project_report_render(spec, out_dir: str, formats=('md', 'pdf')) -> dict:
    """
    Assemble the report files: the shots (with arrows) into the shots/ subdirectory, markdown, and a PDF printed by `pdf_report`.

    Search: assemble report files with shots and pdf, render the report markdown and pdf, build the final report package

    Args:
        spec: `ReportSpec`.
        out_dir: the publication directory; recreated idempotently (its own artifacts are
            overwritten, the spec stays untouched).
        formats: what to print; `'pdf'` goes through `pdf_.pdf_report.pdf_report_build`
            (chrome is needed), `'md'` — markdown only.

    Returns:
        dict: {'dir', 'md', 'pdf', 'shots': [paths]} — `pdf` is empty when the format is absent.

    Raises:
        ValueError: a shot is not found on disk (a render does not draw a report over files that do not exist).
    """
    out = Path(out_dir)
    shots_dir = out / 'shots'
    shots_dir.mkdir(parents=True, exist_ok=True)
    rendered_shots, copied = set(), {}
    for step in spec.steps:
        for shot in step.shots:
            source = _project_report_path(spec, shot)
            if not source.is_file():
                raise ValueError(f'the shot was not found: {shot}')
            target = shots_dir / source.name
            if str(shot) not in copied:
                shutil.copy2(source, target)
                copied[str(shot)] = target
            marks = [m for m in step.arrows if str(m.get('shot', '')) == str(shot)]
            if marks and str(shot) not in rendered_shots:
                from clacoto_tools.image_.image_arrow import image_arrows
                for m in marks:
                    if not m.get('box'):
                        raise ValueError(f'the arrow on the shot {shot!r} has no box [x, y, w, h]')
                image_arrows(str(copied[str(shot)]),
                             [{'box': list(m['box']), 'label': m.get('label', '')} for m in marks])
                rendered_shots.add(str(shot))
    md_text = _project_report_md(spec, copied)
    md_path = out / 'report.md'
    md_path.write_text(md_text, encoding='utf-8')
    got = {'dir': str(out), 'md': str(md_path), 'pdf': '',
           'shots': [str(p) for p in sorted(copied.values())]}
    if 'pdf' in formats:
        from clacoto_tools.pdf_.pdf_ import pdf_chrome
        if pdf_chrome() is None:
            print('⚠ chrome for printing was not found — no pdf assembled, markdown is ready',
                  file=sys.stderr)
        else:
            from clacoto_tools.pdf_.pdf_report import pdf_report_build, pdf_report_summary
            built = pdf_report_build(str(out), str(out / 'report.pdf'))
            got['pdf'], got['pdf_ok'] = built['pdf'], built['ok']
            got['pdf_summary'] = pdf_report_summary(built)
    return got


class ReportPublisher(ABC):
    """Where the report goes: the project declares its publisher in `clacoto_report_publisher()`."""

    @abstractmethod
    def publish(self, spec, rendered: dict) -> str:
        """Publish the assembled report; return the url where it is now visible."""


class ReportFolderPublisher(ReportPublisher):
    """A local folder as the platform: a copy of the assembled files, the url is `file://…/report.md`.

    It is needed to rehearse the flow without an external platform and for projects where
    "publication" means dropping the report into a shared directory. The target directory is not
    overwritten: a taken name gets a suffix.
    """

    def __init__(self, folder: str):
        self.folder = Path(folder)

    def publish(self, spec, rendered: dict) -> str:
        slug = ''.join(c if c.isalnum() or c in '-_' else '-' for c in str(spec.task or spec.title))
        slug = slug.strip('-') or 'report'
        for attempt in range(5):
            suffix = '' if attempt == 0 else f'-{uuid.uuid4().hex[:4]}'
            dest = self.folder / f'{slug}-{time.strftime("%Y%m%d-%H%M%S")}{suffix}'
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(rendered['dir'], dest)
                break
            except FileExistsError:
                continue
        else:
            raise RuntimeError(f'in {self.folder} five names in a row are taken')
        return (dest / 'report.md').as_uri()


def project_report_publisher(root: str = '.'):
    """
    The report publisher of the project from `.clacoto/clacoto_/clacoto_report.py`; none — None.

    Search: report publisher of the project, where reports get published from, read the publisher declaration

    Args:
        root: the project root.

    Returns:
        ReportPublisher or None — the project has not declared `clacoto_report_publisher()`.
    """
    module = _project_report_module(root)
    factory = getattr(module, PROJECT_REPORT_PUBLISH_FN, None) if module else None
    return factory() if callable(factory) else None


def project_report_rules(root: str = '.') -> dict:
    """
    The mandatory steps by report kind: {kind: [headings]} from the project declaration file.

    Search: mandatory headings by report kind, required sections declared for a kind, what a report of this kind must contain

    Args:
        root: the project root.

    Returns:
        dict: empty if the project has not declared any rules (`clacoto_report_rules()`).
    """
    module = _project_report_module(root)
    fn = getattr(module, PROJECT_REPORT_RULES_FN, None) if module else None
    return dict(fn()) if callable(fn) else {}


def _project_report_md(spec, copied: dict) -> str:
    """The markdown of a report: a header, numbered steps, shots as figures, accents as a list."""
    lines = [f'# {spec.title}', '',
             f'Task: `{spec.task}` · Author: {spec.author} · Kind: {spec.kind}', '']
    for number, step in enumerate(spec.steps, 1):
        lines += [f'## {number}. {step.title}', '']
        if step.text.strip():
            lines += [step.text.strip(), '']
        for shot in step.shots:
            lines += [f'![{Path(str(shot)).name}](shots/{copied[str(shot)].name})', '']
        if step.highlights:
            lines += ['**Highlights:**'] + [f'- {h}' for h in step.highlights] + ['']
    return '\n'.join(lines)


def _project_report_path(spec, shot: str) -> Path:
    """The path of a shot: an absolute one as it is, a relative one from the spec directory."""
    file = Path(str(shot))
    return file if file.is_absolute() else Path(spec.base or '.') / file


# ------------------------------------------------------------------ publication

def _project_report_module(root: str):
    """The report declaration module; no file — None, a broken file is already named in stderr."""
    return project_tools_load(project_tools_declaration(Path(root), PROJECT_TOOLS_REPORT_FILE),
                              f'{PROJECT_TOOLS_NS}clacoto_report')


# ----------------------------------------------------------------------------

def _main(argv=None) -> int:
    """CLI: python3 -m clacoto.project.project_report check|render|publish <spec.json> [--yes]."""
    parser = argparse.ArgumentParser(
        prog='project_report', description='A report on a task: check, render, publication')
    sub = parser.add_subparsers(dest='cmd', required=True)
    for cmd, help_text in (('check', 'check the spec before publication'),
                           ('render', 'assemble md/pdf from the spec'),
                           ('publish', 'publish the assembled report (--yes is needed)')):
        sp = sub.add_parser(cmd, help=help_text)
        sp.add_argument('spec', help='the report spec.json')
        if cmd != 'check':
            sp.add_argument('--out', default='', help='the artifact directory; <spec>-out by default')
        if cmd != 'check':
            sp.add_argument('--formats', default='md,pdf', help='what to print (md,pdf)')
        if cmd == 'publish':
            sp.add_argument('--yes', action='store_true', help='the confirmation to go outward')
            sp.add_argument('--folder', default='', help='publication into a local folder '
                                                         '(when the project has not declared a publisher)')
        if cmd != 'check':
            sp.add_argument('--root', default='.', help='the project root')
    ns = parser.parse_args(argv)

    try:
        spec = project_report_load(ns.spec)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    problems = project_report_check(spec, project_report_rules(
        getattr(ns, 'root', '.')))
    if ns.cmd == 'check':
        if problems:
            print('\n'.join(f'❌ {p}' for p in problems))
            return 1
        print('✅ no problems')
        return 0
    out_dir = getattr(ns, 'out', '') or str(Path(ns.spec).resolve()) + '-out'
    if problems:
        print('publication refused: fix it, `check` will show it:\n' +
              '\n'.join(f'  ❌ {p}' for p in problems), file=sys.stderr)
        return 1
    try:
        rendered = project_report_render(spec, out_dir,
                                         formats=tuple(getattr(ns, 'formats', 'md').split(',')))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    print(f'the report is assembled: {rendered["dir"]}')
    if rendered['pdf']:
        print(rendered['pdf_summary'])
    if ns.cmd == 'render':
        return 0 if rendered.get('pdf_ok', True) else 1
    if not rendered.get('pdf_ok', True):
        print('not publishing: the PDF check found problems — fix it and assemble again', file=sys.stderr)
        return 1
    if not ns.yes:
        print('not publishing: the report goes outward only with --yes', file=sys.stderr)
        return 2
    publisher = ReportFolderPublisher(ns.folder) if ns.folder else \
        project_report_publisher(getattr(ns, 'root', '.'))
    if publisher is None:
        print(f'there is no publisher: declare {PROJECT_TOOLS_NS}/clacoto_report.py::'
              f'{PROJECT_REPORT_PUBLISH_FN}() or point at --folder', file=sys.stderr)
        return 2
    url = publisher.publish(spec, rendered)
    project_run_save({'task': spec.task, 'kind': spec.kind, 'url': url,
                      'rendered': rendered['dir']}, cmd='report-publish')
    print(f'published: {url}')
    return 0


if __name__ == '__main__':
    sys.exit(_main())
