"""
Screen map: the element tree from uiautomator and the search for a target in it.

Search: screen element map from uiautomator, find a target in the ui tree, read the android ui hierarchy
Documentation: adb_control

Vision (`adb_screen_describe`) answers «what is drawn» but gives no coordinates —
the model does not know them, and guessing from the picture means hitting the neighbouring button.
The uiautomator dump knows the exact bounds of every element, costs one command and does not
spend a model turn; `adb_input` takes the target from here.

Where the map does not reach: screens on Canvas and WebView give a tree without text — there
vision stays. The reverse is also true: the element was found in the dump — no need to ask the model.
"""
import argparse
import re
import time
import xml.etree.ElementTree as ET

from clacoto_tools.adb_.adb_ import ADB_TIMEOUT, adb_run

# The dump breaks when the screen is animating («could not get idle state»): the tries
# are counted by the pause between them, not by their number — a transition between screens is shorter than a second.
ADB_UI_TRIES = 3
ADB_UI_TRY_PAUSE = 0.7

# Waiting for the element: the ceiling and the poll step. The step is noticeably bigger than the pause above — the
# dump itself goes for half a second, there is nothing to poll more often with.
ADB_UI_WAIT_TIMEOUT = 15.0
ADB_UI_WAIT_STEP = 1.0


def adb_ui_dump(serial: str = '', tries: int = ADB_UI_TRIES) -> str:
    """
    The raw XML of the element tree of the current screen.

    Search: raw xml of the element tree, dump the uiautomator hierarchy, ui tree xml of the screen

    Args:
        serial: the device; empty — the only connected one.
        tries: tries until the screen freezes.

    Returns:
        XML from `<?xml` to `</hierarchy>`, without the utility's service tail.

    Raises:
        RuntimeError: the dump did not succeed in all the tries.
    """
    last = ''
    for attempt in range(max(1, tries)):
        if attempt:
            time.sleep(ADB_UI_TRY_PAUSE)
        out = adb_run('exec-out', 'uiautomator', 'dump', '/dev/tty',
                      serial=serial, timeout=ADB_TIMEOUT)
        if '</hierarchy>' in out:
            return _xml_slice(out)
        last = out.strip()[:200]
    raise RuntimeError(f'uiautomator dump: the tree was not obtained ({last or "empty answer"}) — '
                       f'the screen is animating or the window is protected')


def adb_ui_nodes(serial: str = '', xml: str = '') -> list[dict]:
    """
    The screen elements as a list: text, class, bounds and the tap point.

    Search: screen elements as a list, text class bounds and tap point, ui nodes of the screen

    Args:
        serial: the device; empty — the only connected one.
        xml: a ready dump from `adb_ui_dump`; empty — take your own.

    Returns:
        A list of dicts `{'text', 'desc', 'id', 'class', 'package', 'clickable',
        'scrollable', 'edit', 'enabled', 'bounds', 'tap'}`. To tap — by `tap`:
        it is not the middle of `bounds` but the point where the tap is accepted (see `_tap_point`).

    Raises:
        RuntimeError: the dump was not obtained or not parsed as XML.
    """
    try:
        root = ET.fromstring(xml or adb_ui_dump(serial=serial))
    except ET.ParseError as err:
        raise RuntimeError(f'uiautomator dump: the XML was not parsed: {err}')
    parents = {child: elem for elem in root.iter() for child in elem}
    return [node for node in (_node_read(elem, parents) for elem in root.iter('node')) if node]


def adb_ui_find(query: str, serial: str = '', nodes: list = None,
                exact: bool = False) -> dict:
    """
    Find an element by its label — and at the same time the point where to tap it.

    Search: find an element by label and its tap point, locate a ui target, where to tap this label

    Searches in the text, in the accessibility caption (`content-desc`) and in the `resource-id`,
    case-insensitive. A full match is older than an occurrence, the text is older than the caption;
    on equality the smaller by area wins — the label, not the wrapper around.
    An element without its own bounds (a tab badge) is last in this dispute: it
    is visible on the screen, but by what exactly — only its ancestor knows.

    Args:
        query: the searched label or its part.
        serial: the device; empty — the only connected one.
        nodes: a ready list from `adb_ui_nodes`; empty — take your own.
        exact: full match only.

    Returns:
        The element dict (see `adb_ui_nodes`) or empty — nothing was found.
    """
    found = nodes if nodes is not None else adb_ui_nodes(serial=serial)
    needle = query.strip().lower()
    ranked = []
    for node in found:
        rank = _match_rank(node, needle, exact)
        if rank is not None:
            ranked.append((rank, _area(node['bounds']), node))
    if not ranked:
        return {}
    return min(ranked, key=lambda item: (item[0], item[1]))[2]


def adb_ui_wait(query: str, serial: str = '', timeout: float = ADB_UI_WAIT_TIMEOUT,
                exact: bool = False) -> dict:
    """
    Wait for the element on the screen and return it.

    Search: wait for an element on the screen, block until the element appears, wait for a ui target

    The screen after a tap is redrawn not instantly: without waiting the next step
    looks for the target on the old screen and does not find it.

    Args:
        query: the searched label or its part.
        serial: the device; empty — the only connected one.
        timeout: seconds to wait.
        exact: full match only.

    Returns:
        The element dict (see `adb_ui_nodes`).

    Raises:
        TimeoutError: the element did not appear within `timeout`.
    """
    deadline = time.monotonic() + timeout
    while True:
        node = adb_ui_find(query, serial=serial, exact=exact)
        if node:
            return node
        if time.monotonic() >= deadline:
            raise TimeoutError(f'the element «{query}» did not appear within {timeout:g} s')
        time.sleep(ADB_UI_WAIT_STEP)


def adb_ui_text(serial: str = '', nodes: list = None) -> str:
    """
    The screen as text: the application in the first line, then one line per target —
    the tap coordinate, the label and what can be done with the target.

    Search: screen as text one line per target, read the screen as text, ui tree as readable lines

    Lines with the same tap point are glued: one button lives in the tree as three
    nodes (icon, label, arrow), and separately they only clog the map.
    The order — top down, as the screen is read.

    Args:
        serial: the device; empty — the only connected one.
        nodes: a ready list from `adb_ui_nodes`; empty — take your own.

    Returns:
        Multi-line text; an empty line — the screen has no labels or targets
        (Canvas or WebView; then `adb_screen_describe` stays).
    """
    found = nodes if nodes is not None else adb_ui_nodes(serial=serial)
    if not found:
        return ''
    targets = {}
    for node in found:
        _target_merge(targets.setdefault(node['tap'], {}), node)
    lines = [_package_main(found)]
    for tap in sorted(targets, key=lambda point: (point[1], point[0])):
        target = targets[tap]
        if not target['labels'] and not target['clickable']:
            continue
        label = ' · '.join(target['labels']) or f"<{target['class'].rpartition('.')[2]}>"
        lines.append('[{:>4},{:>4}] {:<40} {}'.format(
            tap[0], tap[1], label.replace('\n', ' ⏎ ')[:40], _marks_text(target)).rstrip())
    return '\n'.join(lines)


def _node_read(elem, parents: dict) -> dict:
    """An XML node into a dict; None — nothing to tap in it or in its ancestors."""
    tap = _tap_point(elem, parents)
    if not tap:
        return None
    return {
        'text': elem.get('text', ''),
        'desc': elem.get('content-desc', ''),
        'id': elem.get('resource-id', ''),
        'class': elem.get('class', ''),
        'package': elem.get('package', ''),
        'clickable': elem.get('clickable') == 'true',
        'scrollable': elem.get('scrollable') == 'true',
        'edit': 'EditText' in elem.get('class', ''),
        'enabled': elem.get('enabled') == 'true',
        'bounds': _bounds_parse(elem.get('bounds', '')),
        'tap': tap,
    }


def _tap_point(elem, parents: dict) -> tuple:
    """
    Where to tap so that this element fires.

    The label itself does not take taps — the row around it does, so
    first we look for the nearest ancestor with `clickable`. If there is none at all (Flutter draws
    the screen as one canvas) — we take the centre of the label itself: it is inside its row, and
    the hit is still right.

    A special case — a node with zero bounds `[0,0][0,0]`: for example, the labels of the bottom
    tabs are signed so. By itself it is not a target, but the ancestor has real coordinates,
    and the label comes along with them — throwing such a node away means
    losing the tab names.
    """
    own, fallback = _center(elem), ()
    node = elem
    for _ in range(10):  # above the tenth ancestor the clickability is about the whole screen, not about the target
        center = _center(node)
        if center:
            if node.get('clickable') == 'true':
                return center
            fallback = fallback or center
        node = parents.get(node)
        if node is None:
            break
    return own or fallback


def _center(elem) -> tuple:
    """The centre of the element; an empty tuple — the element has no area, nothing to hit."""
    bounds = _bounds_parse(elem.get('bounds', ''))
    if not bounds or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        return ()
    return (bounds[0] + bounds[2]) // 2, (bounds[1] + bounds[3]) // 2


def _match_rank(node: dict, needle: str, exact: bool) -> int:
    """How well the node answers the request: less — better, None — does not answer."""
    fields = (node['text'].lower(), node['desc'].lower(), node['id'].lower())
    for pos, value in enumerate(fields):
        if value and value == needle:
            return pos
    if exact:
        return None
    for pos, value in enumerate(fields):
        if value and needle in value:
            return 3 + pos
    return None


def _target_merge(target: dict, node: dict) -> None:
    """
    Add a node into the target with the same tap point.

    The labels pile up without repeats, the properties fold by «or»: the menu row
    is clickable itself, but the label on it is not, and the target inherits the property from the
    one of its nodes that has it.
    """
    label = node['text'] or node['desc']
    labels = target.setdefault('labels', [])
    if label and label not in labels:
        labels.append(label)
    target['class'] = target.get('class') or node['class']
    for flag in ('clickable', 'scrollable', 'edit'):
        target[flag] = target.get(flag, False) or node[flag]
    target['enabled'] = target.get('enabled', True) and node['enabled']


def _package_main(nodes: list) -> str:
    """Whose window is on the screen — the most frequent package among the nodes; the map header."""
    counts = {}
    for node in nodes:
        if node['package']:
            counts[node['package']] = counts.get(node['package'], 0) + 1
    return max(counts, key=counts.get) if counts else 'unknown application'


def _marks_text(target: dict) -> str:
    """The marks at the end of the map line — what can be done with this target."""
    marks = []
    if target['edit']:
        marks.append('input')
    elif target['clickable']:
        marks.append('tap')
    if target['scrollable']:
        marks.append('scroll')
    if not target['enabled']:
        marks.append('disabled')
    return ' '.join(marks)


def _area(bounds: tuple) -> int:
    """The area of the element for choosing the smaller; the dimensionless one has not zero but infinity — otherwise it would win any dispute."""
    if len(bounds) != 4 or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        return 2 ** 31
    return (bounds[2] - bounds[0]) * (bounds[3] - bounds[1])


def _bounds_parse(value: str) -> tuple:
    """`[110,347][970,479]` into `(110, 347, 970, 479)`; an empty tuple — not parsed."""
    found = re.findall(r'-?\d+', value)
    return tuple(int(number) for number in found) if len(found) == 4 else ()


def _xml_slice(out: str) -> str:
    """
    Cut the XML out of the command output.

    `uiautomator dump /dev/tty` appends a success line to the same stream
    («UI hierchary dumped to: /dev/tty», a vendor typo) — with it the
    XML parse falls.
    """
    start = out.find('<?xml')
    end = out.rfind('</hierarchy>')
    if start < 0 or end < 0:
        raise RuntimeError('uiautomator dump: no tree in the answer')
    return out[start:end + len('</hierarchy>')]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='The screen map of the device and the search on it.')
    parser.add_argument('command', choices=['map', 'find', 'dump', 'wait'])
    parser.add_argument('--serial', default='', help='the device; by default the only one')
    parser.add_argument('--exact', action='store_true', help='full match only (find/wait)')
    parser.add_argument('--timeout', type=float, default=ADB_UI_WAIT_TIMEOUT,
                        help='seconds to wait for the element (wait)')
    parser.add_argument('--json', action='store_true', help='machine output (find/wait)')
    parser.add_argument('query', nargs='*', help='the searched label (find/wait)')
    ns = parser.parse_args()

    def _show(node):
        # The return code of find/wait: 0 — found, 1 — not. A scenario step from
        # the shell reads it, it does not parse the word «not found».
        if ns.json:
            import json
            print(json.dumps(node, ensure_ascii=False))
        else:
            print(node or 'not found')
        raise SystemExit(0 if node else 1)

    try:
        if ns.command == 'map':
            print(adb_ui_text(serial=ns.serial) or 'the screen has no labels or targets')
        elif ns.command == 'dump':
            print(adb_ui_dump(serial=ns.serial))
        elif ns.command == 'wait':
            _show(adb_ui_wait(' '.join(ns.query), serial=ns.serial,
                              timeout=ns.timeout, exact=ns.exact))
        else:
            _show(adb_ui_find(' '.join(ns.query), serial=ns.serial, exact=ns.exact))
    except TimeoutError as err:
        raise SystemExit(f'error: {err}')
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')
