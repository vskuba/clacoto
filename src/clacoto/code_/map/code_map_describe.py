"""
Plain-language essence of functions — for schemas read by a human, not a programmer.

Parsing (`code_map_parse`) knows the code structure but not the meaning: it sees `$requestData['checksum'] = …`,
while a human needs "collects data for the provider request". Meaning comes from a local model (the `local` model,
free): per function — one essence phrase, what it receives, what it returns and up to 7 steps in words.

The model is kept on a leash so the picture does not lie:
- every step references lines, and the lines are verified — they are inside the function; a step without lines or with
  lines outside is discarded;
- the step kind comes from a closed list (`CODE_MAP_DESCRIBE_KINDS`), otherwise the step is discarded;
- the answer is not JSON or empty — no description, the schema is built from parse facts as before.

Cache — by hash of the function text and the prompt version (`~/.cache/code_map/describe.json`): code unchanged —
the model is not called, first Payco run ~15 s per function, repeat instant.
"""
import hashlib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from clacoto.text_.text_humanize import text_humanize_local

CODE_MAP_DESCRIBE_CACHE = Path(os.environ.get('CODE_MAP_DESCRIBE_CACHE')
                               or Path.home() / '.cache' / 'code_map' / 'describe.json')
# Step kinds: the model chooses from them; the kind sets the node shape and the pictogram on the schema.
CODE_MAP_DESCRIBE_KINDS = ('call', 'send', 'save', 'read', 'write', 'check', 'error', 'return')
# Prompt version: the prompt changes — the old cache is invalid.
CODE_MAP_DESCRIBE_VERSION = '1'
CODE_MAP_DESCRIBE_STEPS = 7
CODE_MAP_DESCRIBE_FOLDER = (
    'You explain how a program works to people who do not read code. A folder is given: which files and '
    'nested folders it has, what each does, and who calls whom among them. Say in one or two short phrases '
    'in plain words WHY these parts lie together: by what trait they are united (a common task, '
    'one stage, one kind of work) and how they are linked. Do not retell each part. No technical '
    'names. The answer is only these phrases, without quotes or introductions.')
CODE_MAP_DESCRIBE_GROUP = (
    'You explain a program to people who do not read code. A piece of the program is given and what each of its '
    'parts does. Say in one or two short phrases in plain words WHY this piece exists and what it '
    'does as a whole — its goal, not a list of parts. No technical names (files, classes, functions, '
    'variables, addresses). The answer is only these phrases, without quotes or introductions.')
CODE_MAP_DESCRIBE_WORKERS = 2
CODE_MAP_DESCRIBE_TOKENS = 900
CODE_MAP_DESCRIBE_SYSTEM = (
    'You explain code to people who do not read it. Answer ONLY with JSON, no explanations. Format: '
    '{"summary": "one short phrase in plain words: what the function does and why", '
    '"input": "what it receives, in plain words, or nothing", '
    '"output": "what it returns, in plain words, or nothing", '
    '"steps": [{"do": "a step in plain words, 2-6 words", "kind": "call|send|save|read|write|check|error|return", '
    '"if": "a condition in plain words or empty", "lines": [line numbers]}]. '
    'No more than 7 steps. No technical names — no variables, keys, classes, methods, '
    'addresses: only the essence (for example "receives a session token from the provider", "if there is no response — an error"). '
    'send — a call to an external system, save — saving to the database, call — handing work to another part '
    'of the program, check — a check, error — stopping with an error. Take line numbers from the line starts.')


def code_map_describe(funcs: list, call=None, cache_path=None, workers: int = CODE_MAP_DESCRIBE_WORKERS,
                      contexts: dict = None) -> dict:
    """
    Describe functions in plain words (with a cache).

    ⚠ The essence cannot be derived from one function alone: its goal is needed — why it was written. So the model also gets
    the function's place in the system (`contexts`: file, class, who calls it, whom it calls, scenarios).

    Args:
        funcs: functions from the facts (`code_map_parse`): `id`, `file`, `line`, `end` are needed.
        contexts: {function id: context text} — goes before the function code.
        call: (text, system prompt) -> model answer; the local model by default.
        cache_path: cache file; `CODE_MAP_DESCRIBE_CACHE` by default.

    Returns:
        {function id: {'summary', 'input', 'output', 'steps': [{'do', 'kind', 'if', 'lines'}]}} — only
        functions with a valid answer.
    """
    call = call or _code_map_describe_local
    path = Path(cache_path or CODE_MAP_DESCRIBE_CACHE)
    cache = _code_map_describe_load(path)
    jobs, out = [], {}
    for func in funcs:
        source = code_map_describe_source(func)
        if not source:
            continue
        context = (contexts or {}).get(func['id'], '')
        source = f'Context:\n{context}\n\nFunction code:\n{source}' if context else source
        key = hashlib.sha1(f'{CODE_MAP_DESCRIBE_VERSION}\n{source}'.encode()).hexdigest()
        if key in cache:
            if cache[key]:
                out[func['id']] = cache[key]
            continue
        jobs.append((func, source, key))

    def run(job):
        func, source, key = job
        try:
            answer = call(source, CODE_MAP_DESCRIBE_SYSTEM)
        except RuntimeError:
            return key, func['id'], None, False          # model unavailable — do not cache, ask later
        return key, func['id'], code_map_describe_check(answer, func['line'], func['end']), True

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for key, fid, result, final in pool.map(run, jobs):
            if final:
                cache[key] = result or {}
            if result:
                out[fid] = result
    if jobs:
        _code_map_describe_save(path, cache)
    return out


def code_map_describe_group(parts: dict, what: str, call=None, cache_path=None, system: str = '',
                            extra: str = '') -> str:
    """
    Essence of a file, folder or all code — one or two phrases from the essences of its parts (with a cache).

    Args:
        parts: {part name: its essence} — file functions, folder files, root folders.
        what: what is described ("file ApiManager.php", "folder Api", "all Payco code").
        system: own model prompt (for a folder — `CODE_MAP_DESCRIBE_FOLDER`: why the parts are together).
        extra: material addition (for a folder — which part calls which).

    Returns:
        Plain-language essence; empty — no parts or the model did not answer.
    """
    parts = {name: text for name, text in parts.items() if text}
    if not parts:
        return ''
    call = call or _code_map_describe_local_group
    path = Path(cache_path or CODE_MAP_DESCRIBE_CACHE)
    material = f'{what}. What it consists of (part — what it does):\n' + '\n'.join(f'- {name}: {text}' for name, text in parts.items())
    material += f'\n{extra}' if extra else ''
    system = system or CODE_MAP_DESCRIBE_GROUP
    key = 'group:' + hashlib.sha1(f'{CODE_MAP_DESCRIBE_VERSION}\n{system}\n{material}'.encode()).hexdigest()
    cache = _code_map_describe_load(path)
    if key in cache:
        return cache[key]
    try:
        answer = _code_map_describe_text(call(material, system), 300)
    except RuntimeError:
        return ''
    cache[key] = answer
    _code_map_describe_save(path, cache)
    return answer


def code_map_describe_source(func: dict) -> str:
    """Function text with line numbers (`12: …`) — the model references them, the check verifies them."""
    try:
        lines = Path(func['file']).read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return ''
    start, end = func['line'], func.get('end') or func['line']
    return '\n'.join(f'{number}: {lines[number - 1]}' for number in range(start, min(end, len(lines)) + 1))


def code_map_describe_check(answer: str, start: int, end: int) -> dict:
    """
    Parse and verify the model answer: steps only with lines inside the function and of a known kind.

    Returns:
        Description or an empty dict if the answer is invalid (not JSON, no essence, not a single step).
    """
    match = re.search(r'\{.*\}', answer or '', re.S)
    try:
        data = json.loads(match.group(0)) if match else {}
    except ValueError:
        return {}
    if not isinstance(data, dict) or not str(data.get('summary') or '').strip():
        return {}
    steps = []
    for step in data.get('steps') or []:
        if not isinstance(step, dict):
            continue
        lines = sorted({int(line) for line in step.get('lines') or [] if str(line).isdigit() and start <= int(line) <= end})
        kind = str(step.get('kind') or '')
        text = _code_map_describe_text(step.get('do'))
        if lines and text and kind in CODE_MAP_DESCRIBE_KINDS:
            steps.append({'do': text, 'kind': kind, 'if': _code_map_describe_text(step.get('if')), 'lines': lines})
    if not steps:
        return {}
    return {'summary': _code_map_describe_text(data.get('summary'), 200),
            'input': _code_map_describe_text(data.get('input'), 160) or 'nothing',
            'output': _code_map_describe_text(data.get('output'), 160) or 'nothing',
            'steps': steps[:CODE_MAP_DESCRIBE_STEPS]}


def _code_map_describe_local_group(material: str, system: str) -> str:
    return text_humanize_local(material, system, instruction='State the essence:', tokens=300)


def _code_map_describe_local(source: str, system: str) -> str:
    return text_humanize_local(source, system, instruction='Explain the function:', tokens=CODE_MAP_DESCRIBE_TOKENS)


def _code_map_describe_text(value, limit: int = 90) -> str:
    text = ' '.join(str(value or '').split()).strip(' .')
    return text[:limit]


def _code_map_describe_load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _code_map_describe_save(path: Path, cache: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding='utf-8')
        tmp.replace(path)
    except OSError:
        pass                                              # cache is an acceleration, not a condition
