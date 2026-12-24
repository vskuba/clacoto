"""A local variable read EARLIER than its first assignment: UnboundLocalError before the run.

Search: local read before its assignment, unboundlocalerror before the run, variable used too early
Documentation: code_unbound

Python decides the fate of a name over the whole function at once: assigned anywhere in
the body — the name is local EVERYWHERE, including lines above the assignment. So such code
parses, imports, and lives in the repository, and crashes only when execution reaches the
line:

    def collect(p):
        refs = pick(p, seed)          # UnboundLocalError: seed not bound yet
        ...
        seed = p['seed'] or random()  # ...but bound a hundred lines below

The price of this is a run. In AnotherAi this is how run №745 fell: the change looked
working, the suite did not touch it (the function goes to the farm), and the free-names
watcher stayed silent — `seed` is bound in the function, just lower in the text. It seeks
names bound NOWHERE and knows nothing about order; here it is exactly about order.

⚠ **The tool must stay silent where there is no bug in the code** — otherwise it stops
being read, and a true finding drowns among the false ones. So every scope is analyzed,
not only the text:

* **comprehension — its own scope.** `{k: v for k, v in x.items()}` reads `k` on the line
  where `k` is not yet "assigned" by the text; for python it is another function. A naive
  check by line numbers would give a false alarm here at once;
* **a nested function and a lambda run LATER.** A read inside them is not a read now and
  has nothing to do with the order of the outer function;
* **a class body runs IMMEDIATELY** — its reads count, and assignments in it do not bind
  the outer function;
* **`global`/`nonlocal`** remove locality: such a name is none of our business;
* **parameters** are bound by entering the function, before any line.

Not only `=` binds a name: `for`, `with ... as`, `except ... as`, `import`, `:=`, `def`,
`class`, `match ... as`, and augmented assignment. Miss any of the forms — and you get a
false alarm on solid ground, which is why they are listed explicitly.

The second analysis is "exact binding" (`_branchy`): a name bound in only one branch and
read after the fork. `if c: x = 1` … `print(x)` it catches.

⚠ **Inside a loop the second analysis stays SILENT, and this is not laziness.** The loop
body is walked with all its bindings at once, because a name bound at the end of the body
is already there on the next round. A strict analysis (as on the first round) was checked:
**420 findings in `clacoto` and 186 in `src`**, almost all false — the ordinary trick
"bound in one branch, read in another, and before the read the branch always ran" is
indistinguishable from a bug without knowing the data.

The price of this limit is known by name: run №805 fell with `UnboundLocalError` on
`cos_mid`, bound in one branch INSIDE a frame loop, and this tool does NOT catch it. It
catches the neighbouring cases — outside a loop (`_branchy`) and any line order (the main
analysis).

⚠ It also does not catch `del` and the case when the same condition is checked twice and
changes between the checks: matching condition text is taken as a sign of safety (`_under`).
"""
import argparse
import ast
import sys

from pathlib import Path

# What we count as a source.
CODE_UNBOUND_GLOB = '*.py'

# `except*` (3.11+) binds the handler name exactly like an ordinary `except`,
# so `TryStar` is analyzed with the same move as `Try`.
_TRY_NODES = (ast.Try, ast.TryStar) if hasattr(ast, 'TryStar') else (ast.Try,)

# Where we do not go: foreign, generated, and cache.
CODE_UNBOUND_SKIP = ('__pycache__', '.git', '.venv', 'venv', 'node_modules',
                     'build', 'dist', 'migrations')


def code_unbound(root, skip: tuple = CODE_UNBOUND_SKIP) -> list:
    """Reads of local names before their first assignment; empty — there are none.

    Search: find reads before first assignment, variable read before it is bound, unbound local mistakes in the tree

    Args:
        root: a file or a tree with sources.
        skip: directory names we do not go into.

    Returns:
        list: `[{'file', 'func', 'name', 'read', 'bound'}]` — where it is read
        (`read`) and where it is bound (`bound`), line numbers.
    """
    where = Path(root)
    files = ([where] if where.is_file()
             else [p for p in sorted(where.rglob(CODE_UNBOUND_GLOB))
                   if not any(part in skip for part in p.relative_to(where).parts)])
    out = []
    for path in files:
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        except (SyntaxError, UnicodeDecodeError) as err:
            out.append({'file': str(path), 'func': '', 'name': '',
                        'read': getattr(err, 'lineno', 0) or 0, 'bound': 0,
                        'why': f'file does not parse: {err}'})
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out += _scope(str(path), node)
    return out


def main() -> int:
    """CLI: `python -m code_.code_unbound <path>`; exit code 1 — there are findings.

    Search: unbound locals check from the command line, run the unbound scan as cli, exit code flags early reads
    """
    parser = argparse.ArgumentParser(
        description='Local names read before their first assignment.')
    parser.add_argument('root', nargs='?', default='.', help='file or tree')
    args = parser.parse_args()

    found = code_unbound(args.root)
    for row in found:
        if row.get('why'):
            print(f"  ⚠ {row['file']}:{row['read']} — {row['why']}", file=sys.stderr)
            continue
        print(f"  ⚠ {row['file']}:{row['read']} {row['func']}(): \"{row['name']}\" "
              f"is read before it is bound (line {row['bound']}) — "
              f'UnboundLocalError when execution reaches it')
    print(f'names before assignment: {len(found)}')
    return 1 if found else 0


def _scope(file: str, fn) -> list:
    """One function: names whose first read sits above their first binding."""
    declared = set()                  # global/nonlocal — locality removed
    binds: dict = {}                  # name -> first binding line
    reads: dict = {}                  # name -> first read line
    augread: set = set()              # reads of their own binding: `x += 1`

    def bind(name, line):
        if name:
            binds[name] = min(binds.get(name, line), line)

    def read(name, line):
        if name:
            reads[name] = min(reads.get(name, line), line)

    for arg in _args(fn):
        bind(arg, fn.lineno)

    for node in _walk(fn.body):
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            declared.update(node.names)
        elif isinstance(node, ast.Name):
            (bind if isinstance(node.ctx, ast.Store) else read)(node.id, node.lineno)
        elif isinstance(node, ast.ExceptHandler):
            bind(node.name, node.lineno)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bind(alias.asname or alias.name.split('.')[0], node.lineno)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bind(node.name, node.lineno)
        elif isinstance(node, ast.MatchAs) and node.name:
            bind(node.name, node.lineno)
        elif isinstance(node, ast.MatchStar) and node.name:
            bind(node.name, node.lineno)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            # `total += 1` not only binds but also reads the name — and BEFORE
            # its own binding on the same line; comparing line numbers cannot
            # catch this, so we keep a separate mark.
            read(node.target.id, node.lineno)
            augread.add((node.target.id, node.lineno))

    out = [{'file': file, 'func': fn.name, 'name': name,
            'read': reads[name], 'bound': binds[name]}
           for name in sorted(binds)
           if name not in declared and name in reads
           and (reads[name] < binds[name]
                or (reads[name] == binds[name]
                    and (name, reads[name]) in augread))]
    seen = {row['name'] for row in out}
    return out + [row for row in _branchy(file, fn, set(binds) - declared,
                                          set(_args(fn)))
                  if row['name'] not in seen]


def _branchy(file: str, fn, local: set, ready: set) -> list:
    """Names bound in ONE branch only but read after the fork.

    Line order does not catch these: the binding sits ABOVE the read, but execution may
    simply not reach it first. The price of missing this was paid — run №805 fell with
    `UnboundLocalError` on `cos_mid`, which was set only in the "no stages" branch, while
    the run went with stages.

    "Exact binding" counts: after an `if` without `else` a name from the body is NOT
    counted as bound; after `if/else` — only one bound in BOTH branches. A branch that
    always exits (`return`, `raise`, `continue`, `break`) requires nothing: execution will
    not return here after it.

    ⚠ The loop body is walked with ALL its bindings at once. Otherwise the ordinary trick
    `for ...: prev = cur` with `prev` read on the next round would be read as a bug. The
    cost — inside a loop this analysis stays silent.
    """
    out, seen = [], set()
    # Under which condition the name was bound and under which it is read. Matching —
    # the read is safe: `if ok: free = …` below `… if ok else …` reads `free` only when
    # that same branch already ran. A flow cannot resolve this — two `if ok` for the
    # analysis are independent — but to the eye it is visible at once.
    under = _under(fn)

    def look(node, bound):
        """Reads of THIS node, without going into foreign scopes."""
        for x in _walk([node]):
            if (isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)
                    and x.id in local and x.id not in bound
                    and x.id not in seen
                    and not (under['read'].get(id(x), set())
                             & under['bind'].get(x.id, set()))):
                seen.add(x.id)
                out.append({'file': file, 'func': fn.name, 'name': x.id,
                            'read': x.lineno, 'bound': 0})

    def binds_of(body) -> set:
        """Everything this piece binds, regardless of branches."""
        got = set()
        for x in _walk(body):
            if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):
                got.add(x.id)
            elif isinstance(x, ast.ExceptHandler) and x.name:
                got.add(x.name)
            elif isinstance(x, (ast.Import, ast.ImportFrom)):
                got.update(a.asname or a.name.split('.')[0] for a in x.names)
            elif isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef,
                                ast.ClassDef)):
                got.add(x.name)
            elif isinstance(x, (ast.MatchAs, ast.MatchStar)) and x.name:
                got.add(x.name)
        return got

    def walk(body, bound) -> tuple:
        """Walk a block; return `(bound after, does it always exit)`."""
        bound = set(bound)
        for st in body:
            if isinstance(st, (ast.Return, ast.Raise)):
                look(st, bound)
                return bound, True
            if isinstance(st, (ast.Break, ast.Continue)):
                return bound, True
            if isinstance(st, ast.If):
                look(st.test, bound)
                # ⚠ The condition RUNS always, so its walrus binding
                # (`if (n := len(x)) > 2:`) holds after the fork too.
                bound |= binds_of([st.test])
                a, a_out = walk(st.body, bound)
                b, b_out = (walk(st.orelse, bound) if st.orelse
                            else (set(bound), False))
                if a_out and b_out:
                    return bound, True
                bound = b if a_out else (a if b_out else a & b)
                continue
            if isinstance(st, (ast.For, ast.AsyncFor, ast.While)):
                look(getattr(st, 'iter', None) or st.test, bound)
                # ⚠ The loop TARGET (`for i in ...`) lives in `st.target`, not in the
                # body: without it `i` inside the body would be read as unbound — three
                # false alarms on four legitimate samples.
                # ⚠ A walrus binding in a `while` condition holds in the body and
                # AFTER the loop too: the condition is evaluated at least once. Without
                # this `while chunk := f.read(...)` would give a false alarm on `chunk`.
                if isinstance(st, ast.While):
                    bound |= binds_of([st.test])
                    # ⚠ `while True:` is left only through `break` or `raise`, and
                    # before `break` the name is usually bound precisely there. Counting
                    # the body as optional here means blaming a working trick.
                    if (isinstance(st.test, ast.Constant) and st.test.value
                            and not st.orelse):
                        bound |= binds_of(st.body)
                inside = binds_of(st.body) | binds_of(
                    [st.target] if isinstance(st, (ast.For, ast.AsyncFor)) else [])
                walk(st.body, bound | inside)
                if st.orelse:
                    walk(st.orelse, bound)
                continue          # the body may not have run — add nothing
            if isinstance(st, _TRY_NODES):
                # `except` is entered from ANY place of the `try`, so the `try`
                # bindings there do not count. After everything — intersection of exits.
                t, t_out = walk(st.body + st.orelse, bound)
                ends = [] if t_out else [t]
                # ⚠ We hand the handler the `try` bindings too — ON PURPOSE, although
                # strictly speaking it could have fallen before them. A strict analysis
                # gives false alarms on the most ordinary trick: the name is set on the
                # first `try` line, falls on the third, and `except` reads the name. Such
                # alarms outnumber the true findings, and a watcher nobody trusts is useless.
                for h in st.handlers:
                    h_bound, h_out = walk(
                        h.body, bound | binds_of(st.body)
                        | ({h.name} if h.name else set()))
                    if not h_out:
                        ends.append(h_bound)
                bound = set.intersection(*ends) if ends else set(bound)
                bound, _ = walk(st.finalbody, bound)
                continue
            if isinstance(st, (ast.With, ast.AsyncWith)):
                for item in st.items:
                    look(item.context_expr, bound)
                bound |= binds_of(st.items)
                bound, out_ = walk(st.body, bound)
                if out_:
                    return bound, True
                continue
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef)):
                bound.add(st.name)    # the body runs later — we do not go inside
                continue
            look(st, bound)
            bound |= binds_of([st])
        return bound, False

    walk(fn.body, set(ready))
    return out


def _under(fn) -> dict:
    """Under which conditions names are bound and under which they are read.

    Returns `{'bind': {name: {condition keys}}, 'read': {node id: {keys}}}`.
    A condition key is a parse of its text (`ast.dump`), so two DIFFERENT-by-place
    `if ok:` give one key. This is what is needed: bound under `ok`, read under `ok` —
    so by the moment of the read the branch already ran.

    Both the `if` statement and the ternary `a if ok else b` count: in the second form
    the read was hiding (`comfyui_gen_free`, line 462).

    ⚠ Matching condition text is not a proof, but a sign. Between two `if ok:` the value
    of `ok` may change, and then the finding was true. We stay silent on purpose: the
    share of such cases is small, while a flow of false alarms kills trust in the whole
    tool at once.
    """
    out = {'bind': {}, 'read': {}}

    def go(node, keys):
        if isinstance(node, ast.If):
            key = ast.dump(node.test)
            go(node.test, keys)
            for st in node.body:
                go(st, keys | {key})
            for st in node.orelse:
                go(st, keys)
            return
        if isinstance(node, ast.IfExp):
            key = ast.dump(node.test)
            go(node.test, keys)
            go(node.body, keys | {key})
            go(node.orelse, keys)
            return
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Store):
                out['bind'].setdefault(node.id, set()).update(keys)
            else:
                out['read'][id(node)] = keys
            return
        for child in ast.iter_child_nodes(node):
            go(child, keys)

    for st in fn.body:
        go(st, frozenset())
    return out


def _args(fn) -> list:
    """Parameter names: bound by entering the function, before any of its lines."""
    a = fn.args
    got = [x.arg for x in (*a.posonlyargs, *a.args, *a.kwonlyargs)]
    return got + [x.arg for x in (a.vararg, a.kwarg) if x]


def _walk(body) -> list:
    """Nodes of the function BODY, minus foreign scopes.

    A nested function and a lambda run later — their reads do not belong to this
    function's order, and we do not go inside (the `def` name itself is bound outside,
    the caller does that). A comprehension has its own scope: its targets are not our
    names, and counting them here means inventing a bug. But READS inside a
    comprehension are ours: it runs on the same line.

    A class body is the other way around: it runs immediately, so we take its reads, and
    assignments in it do not bind the outer function (they live in the class).
    """
    out, stack = [], list(body)
    while stack:
        node = stack.pop()
        out.append(node)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue                  # runs later — not our order
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp,
                             ast.GeneratorExp)):
            out += _comprehension(node)
            continue
        if isinstance(node, ast.ClassDef):
            out += [x for x in ast.walk(node)
                    if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)]
            continue
        stack += list(ast.iter_child_nodes(node))
    return out


def _comprehension(node, outer=()) -> list:
    """Comprehension reads, except targets — its own and nested in it.

    Targets (`for k, v in …`) live in its scope and do not exist outside. Without this
    filter the first line of the form `{k: v for k, v in x.items()}` gives a false alarm:
    by the text `k` is read where it is bound.

    ⚠ Recursion is mandatory: comprehensions nest into each other, and the target of an
    INNER one is just as invisible outside. A flat filter (own targets only) already lied
    on live code — `[max(t.height for t in r) for r in rows]` (`image_frames.py`): `t`
    belongs to the nested generator, and the tool counted it as a read of the outer
    function and blamed the line below, where `t` is honestly set by the loop.
    """
    own = set(outer)
    for gen in node.generators:
        own.update(x.id for x in ast.walk(gen.target)
                   if isinstance(x, ast.Name))
    # Targets are not walked at all: they bind, they do not read.
    stack = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.comprehension):
            stack += [child.iter, *child.ifs]
        else:
            stack.append(child)
    out = []
    while stack:
        item = stack.pop()
        if isinstance(item, (ast.ListComp, ast.SetComp, ast.DictComp,
                             ast.GeneratorExp)):
            out += _comprehension(item, own)
            continue
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue                  # runs later — not our order
        if (isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load)
                and item.id not in own):
            out.append(item)
        stack += list(ast.iter_child_nodes(item))
    return out


if __name__ == '__main__':
    raise SystemExit(main())
