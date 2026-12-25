"""The mixed-language folder map: Python, PHP and JS/TS facts folded into one picture the renderers draw unchanged.

Search: mixed language dependency map, python php js ts folder dependency map, combined dependency facts of a folder
Documentation: code_deps

    python -m clacoto_tools.code_.deps.code_deps_folder src          # the text map
    python -m clacoto_tools.code_.deps.code_deps_folder src --json   # the JSON map
    python -m clacoto_tools.code_.deps.code_deps_folder src --runtime-only
    python -m clacoto_tools.code_.deps.code_deps_folder a/ b/ --boundary src.Service

Each language's parser (`code_deps_py_map`, `code_deps_php_map`, `code_deps_js_map`) walks the same inputs
into the same fact shape; `code_deps_map_facts_merge` folds them — modules deduped with a numeric
tail, edges deduped per (from, to, kind) at the smallest line, externals summed, a type-only
edge kept unless a runtime edge covers the same pair.
"""
import argparse
import json
import sys

from clacoto_tools.code_.deps.code_deps_js import code_deps_js_map
from clacoto_tools.code_.deps.code_deps_map import code_deps_map_facts_merge, code_deps_map_json, code_deps_map_text
from clacoto_tools.code_.deps.code_deps_php import code_deps_php_map
from clacoto_tools.code_.deps.code_deps_py import code_deps_py_map


def code_deps_folder_map(paths) -> dict:
    """The dependency facts of a mixed-language folder: every supported language parsed, the facts merged.

    Search: dependency facts of a mixed language folder, one map for python php and js ts files, folder dependency map all languages

    Args:
        paths: a folder, a file, or a list of them — passed to each language's parser.

    Returns:
        dict: the shared fact shape — `files`, `paths`, `langs`, `modules`, `edges`,
        `external`, `errors`; a language with nothing parsed contributes nothing.
    """
    return code_deps_map_facts_merge([code_deps_py_map(paths), code_deps_php_map(paths), code_deps_js_map(paths)])


def _main(argv) -> int:
    """The CLI: a folder (or folders) into the mixed-language map, text by default, `--json` for JSON."""
    parser = argparse.ArgumentParser(
        prog='code_deps_folder',
        description='The dependency map of a mixed-language folder (Python, PHP and JS/TS): modules, edges, cycles, orphans, boundary crossings.')
    parser.add_argument('paths', nargs='*', default=['.'], metavar='PATH', help='folders and files to map (default: .)')
    parser.add_argument('--json', action='store_true', help='the JSON map instead of the text one')
    parser.add_argument('--runtime-only', action='store_true', help='exclude type-only edges from the picture')
    parser.add_argument('--boundary', action='append', default=[], metavar='PREFIX',
                        help='a dotted prefix whose crossings are reported; repeatable')
    args = parser.parse_args(argv)

    facts = code_deps_folder_map(args.paths)
    label = ', '.join(args.paths)
    if args.json:
        print(json.dumps(code_deps_map_json(facts, args.boundary, label, runtime_only=args.runtime_only),
                         indent=2, ensure_ascii=False))
    else:
        print(code_deps_map_text(facts, args.boundary, label, runtime_only=args.runtime_only))
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))