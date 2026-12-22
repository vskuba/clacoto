"""Tests of the screen map: the dump parsing, the tap point, the target search, the map in text — offline, on a ready XML.

`adb_run` (the adb command) is replaced in all tests where something actually reaches
the device; the rest of the functions take a ready XML or a list of nodes, so the
real mechanics is parsed: bounds, ancestors, ranking of matches, gluing nodes into a target. `time` is a stand-in — the waits do not sleep for real.
"""
import pytest

import clacoto_tools.adb_.adb_ui as ui

# A live dump of a typical screen: a search line, a button with an accessibility label,
# a clickable row with a label inside, a scrollable list, and a bottom tab
# with a zero-bounds label.
SCREEN = '''<?xml version="1.0" encoding="UTF-8"?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout" package="com.app" content-desc="" bounds="[0,0][1080,1920]" clickable="false" enabled="true" scrollable="false">
    <node index="0" text="Search" resource-id="com.app:id/search" class="android.widget.EditText" package="com.app" content-desc="" bounds="[40,100][1040,180]" clickable="false" enabled="true" scrollable="false"/>
    <node index="1" text="" resource-id="" class="android.widget.ImageButton" package="com.app" content-desc="Send" bounds="[900,100][1040,180]" clickable="true" enabled="true" scrollable="false"/>
    <node index="2" text="" resource-id="com.app:id/row" class="android.view.ViewGroup" package="com.app" content-desc="" bounds="[0,400][1080,560]" clickable="true" enabled="true" scrollable="false">
      <node text="Settings" resource-id="" class="android.widget.TextView" package="com.app" content-desc="" bounds="[100,450][400,510]" clickable="false" enabled="true" scrollable="false"/>
    </node>
    <node index="3" text="" resource-id="" class="android.widget.ScrollView" package="com.app" content-desc="" bounds="[0,600][1080,1600]" clickable="false" enabled="true" scrollable="true">
      <node text="Long list" resource-id="" class="android.widget.TextView" package="com.other" content-desc="" bounds="[20,700][300,760]" clickable="false" enabled="true" scrollable="false"/>
    </node>
    <node index="4" text="" resource-id="" class="android.widget.TabWidget" package="com.app" content-desc="" bounds="[0,1800][1080,1920]" clickable="false" enabled="true" scrollable="false">
      <node text="" resource-id="" class="android.widget.FrameLayout" package="com.app" content-desc="" bounds="[0,1800][540,1920]" clickable="true" enabled="true" scrollable="false">
        <node text="Files" resource-id="" class="android.widget.TextView" package="com.app" content-desc="" bounds="[0,0][0,0]" clickable="false" enabled="true" scrollable="false"/>
      </node>
    </node>
  </node>
</hierarchy>'''


# ————— bounds —————

def test_bounds_parse_reads_four_numbers():
    """`[110,347][970,479]` — four numbers; everything else is not bounds."""
    assert ui._bounds_parse('[110,347][970,479]') == (110, 347, 970, 479)
    assert ui._bounds_parse('bounds="[-5,0][10,20]"') == (-5, 0, 10, 20)
    assert ui._bounds_parse('') == ()
    assert ui._bounds_parse('[0,0]') == ()
    assert ui._bounds_parse('[1,2][3,4][5,6]') == ()


def test_area_gives_sizeless_nodes_infinity():
    """A dimensionless element in an area dispute — infinity, otherwise it would beat anything."""
    assert ui._area((0, 0, 10, 20)) == 200
    assert ui._area((0, 0, 0, 0)) == 2 ** 31
    assert ui._area(()) == 2 ** 31


# ————— the XML slice from the output —————

def test_xml_slice_cuts_utility_tail():
    """A success line glued to the dump in the same stream is cut out, the tree stays."""
    assert ui._xml_slice('junk ' + SCREEN + '\r\nUI hierchary dumped to: /dev/tty') == SCREEN


def test_xml_slice_without_tree_raises():
    """Neither a tree nor a tail — this is not a dump output, but an error."""
    with pytest.raises(RuntimeError, match='no tree'):
        ui._xml_slice('ERROR: could not get idle state.')


# ————— the dump with retries —————

def test_dump_calls_uiautomator_and_slices_answer(monkeypatch):
    """The command — exec-out uiautomator dump /dev/tty; the answer is cut to clean XML."""
    seen = []

    def fake_run(*args, serial='', timeout=0):
        seen.append((args, serial))
        return 'UI hierchary dumped to: /dev/tty\r\n' + SCREEN

    monkeypatch.setattr(ui, 'adb_run', fake_run)
    assert ui.adb_ui_dump(serial='S') == SCREEN
    assert seen[0][0] == ('exec-out', 'uiautomator', 'dump', '/dev/tty')
    assert seen[0][1] == 'S'


def test_dump_retries_while_screen_animates(monkeypatch):
    """The screen is animating — the dump repeats with a pause until it freezes; the first success breaks the cycle."""
    answers = ['ERROR could not get idle state.', '', SCREEN]
    pauses = []
    monkeypatch.setattr(ui, 'adb_run', lambda *a, **k: answers.pop(0))
    monkeypatch.setattr(ui.time, 'sleep', pauses.append)
    assert ui.adb_ui_dump().startswith('<?xml')
    assert not answers and pauses == [ui.ADB_UI_TRY_PAUSE] * 2


def test_dump_raises_after_last_try_with_output_excerpt(monkeypatch):
    """All misses — an error with a piece of the output: why exactly it was empty is seen at once."""
    monkeypatch.setattr(ui, 'adb_run', lambda *a, **k: 'ERROR: could not get idle state.')
    monkeypatch.setattr(ui.time, 'sleep', lambda s: None)
    with pytest.raises(RuntimeError, match='the tree was not obtained.*could not get idle state'):
        ui.adb_ui_dump()


def test_dump_tries_at_least_once_even_with_zero(monkeypatch):
    """tries=0 — still one try, not the silence of a zero cycle."""
    calls = []
    monkeypatch.setattr(ui, 'adb_run', lambda *a, **k: (calls.append(1), SCREEN)[1])
    ui.adb_ui_dump(tries=0)
    assert len(calls) == 1


# ————— nodes from the tree —————

def test_nodes_reads_flags_and_finds_clickable_ancestor(monkeypatch):
    """The flags from the attributes; the tap point of a label — the centre of the clickable ancestor, not of the label itself."""
    monkeypatch.setattr(ui, 'adb_run', lambda *a, **k: SCREEN)
    nodes = {n['text'] or n['desc']: n for n in ui.adb_ui_nodes()}
    search = nodes['Search']
    assert search['edit'] is True and search['clickable'] is False
    assert search['id'] == 'com.app:id/search'
    assert search['tap'] == (540, 140)                     # of its own: there are no clickable ancestors
    settings = nodes['Settings']
    assert settings['tap'] == (540, 480)                   # the centre of the parent row, not of the label (250, 480)
    assert nodes['Send']['tap'] == (970, 140)              # clickable itself


def test_nodes_keeps_zero_bounds_label_under_clickable_parent():
    """A tab label with `[0,0][0,0]` — not garbage: the coordinate is given by the ancestor, and the label stays with the target."""
    nodes = ui.adb_ui_nodes(xml=SCREEN)
    files = next(n for n in nodes if n['text'] == 'Files')
    assert files['bounds'] == (0, 0, 0, 0)
    assert files['tap'] == (270, 1860)                     # the centre of the clickable ancestor


def test_nodes_drops_targetless_node():
    """Neither its own bounds nor an ancestor with coordinates — nowhere to tap, the node is dropped."""
    xml = ('<hierarchy><node text="ghost" content-desc="" resource-id="" class="c" '
           'package="p" bounds="[0,0][0,0]"/></hierarchy>')
    assert ui.adb_ui_nodes(xml=xml) == []


def test_nodes_broken_xml_raises():
    """The dump — not XML: the same RuntimeError as for other parsing failures, not ET.ParseError."""
    with pytest.raises(RuntimeError, match='the XML was not parsed'):
        ui.adb_ui_nodes(xml='<<broken')


# ————— the target search —————

def test_find_exact_beats_substring_and_text_beats_desc():
    """An exact match beats a substring; among exacts — the text beats the accessibility label."""
    nodes = ui.adb_ui_nodes(xml=SCREEN)
    assert ui.adb_ui_find('Settings', nodes=nodes)['text'] == 'Settings'
    assert ui.adb_ui_find('sen', nodes=nodes)['desc'] == 'Send'    # the case does not matter
    assert ui.adb_ui_find('settings', nodes=nodes)['text'] == 'Settings'   # a substring is searched too
    assert ui.adb_ui_find('search', nodes=nodes)['id'] == 'com.app:id/search'


def test_find_exact_mode_rejects_substrings():
    """--exact: a part of the label is not a target, the whole one — still a target."""
    nodes = ui.adb_ui_nodes(xml=SCREEN)
    assert ui.adb_ui_find('Setting', nodes=nodes, exact=True) == {}
    assert ui.adb_ui_find('SETTINGS', nodes=nodes, exact=True)['text'] == 'Settings'


def test_find_ties_break_by_smaller_area():
    """An identical match at two targets — the smaller one is taken: the label, not the wrapper around."""
    xml = ('<hierarchy>'
           '<node text="OK" content-desc="" resource-id="" class="android.view.ViewGroup" '
           'package="p" clickable="true" enabled="true" bounds="[0,0][1080,2000]"/>'
           '<node text="OK" content-desc="" resource-id="" class="android.widget.Button" '
           'package="p" clickable="true" enabled="true" bounds="[400,900][680,980]"/>'
           '</hierarchy>')
    nodes = ui.adb_ui_nodes(xml=xml)
    assert ui.adb_ui_find('OK', nodes=nodes)['class'].endswith('Button')


def test_find_prefers_bounded_node_over_zero_bounds():
    """An exact match at a node without bounds — loses to an equal one with bounds: that one is at least visible."""
    xml = ('<hierarchy>'
           '<node text="" content-desc="" resource-id="" class="c" package="p" '
           'clickable="true" enabled="true" bounds="[0,10][20,30]">'
           '<node text="Tab" content-desc="" resource-id="" class="c" package="p" '
           'clickable="false" enabled="true" bounds="[0,0][0,0]"/></node>'
           '<node text="Tab" content-desc="" resource-id="" class="c" package="p" '
           'clickable="true" enabled="true" bounds="[100,10][200,30]"/>'
           '</hierarchy>')
    nodes = ui.adb_ui_nodes(xml=xml)
    assert ui.adb_ui_find('Tab', nodes=nodes)['bounds'] == (100, 10, 200, 30)


def test_find_missing_returns_empty():
    """No such label — an empty dict: the caller decides itself, to complain or to wait."""
    assert ui.adb_ui_find('Nope', nodes=ui.adb_ui_nodes(xml=SCREEN)) == {}


# ————— the waiting —————

def test_wait_returns_when_element_appears(monkeypatch):
    """The screen does not redraw instantly: we wait between polls, got it — we return the element."""
    node = {'text': 'Done'}
    answers = [{}, {}, node]
    pauses = []
    monkeypatch.setattr(ui, 'adb_ui_find', lambda *a, **k: answers.pop(0))
    monkeypatch.setattr(ui.time, 'sleep', pauses.append)
    assert ui.adb_ui_wait('Done', timeout=10) == node
    assert len(pauses) == 2


def test_wait_raises_after_timeout(monkeypatch):
    """Did not appear within the ceiling — TimeoutError with the named time, not an endless cycle."""
    clock = [0.0]
    monkeypatch.setattr(ui, 'adb_ui_find', lambda *a, **k: {})
    monkeypatch.setattr(ui.time, 'sleep', lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(ui.time, 'monotonic', lambda: clock[0])
    with pytest.raises(TimeoutError, match='did not appear within 3 s'):
        ui.adb_ui_wait('Done', timeout=3)


# ————— the map in text —————

def test_text_merges_nodes_shares_one_tap_point():
    """A row and its label — one target: the row is one, both labels through the point, the parent's mark."""
    lines = ui.adb_ui_text(nodes=ui.adb_ui_nodes(xml=SCREEN)).splitlines()
    assert lines[0] == 'com.app'                                   # whose window — the most frequent package
    assert len(lines) == 6
    row = next(line for line in lines if 'Settings' in line)
    assert '[ 540, 480]' in row and row.rstrip().endswith('tap')
    assert sum('480' in line for line in lines) == 1               # the row+label did not fall apart


def test_text_orders_top_down_and_marks_capabilities():
    """The order is top down; the marks — what can be done with the target; an input field has its own flag."""
    lines = ui.adb_ui_text(nodes=ui.adb_ui_nodes(xml=SCREEN)).splitlines()
    bodies = [line.partition(']')[2].split() for line in lines[1:]]
    assert [b[0] for b in bodies[:2]] == ['Search', 'Send']        # one height — by x
    assert lines[1].rstrip().endswith('input')
    assert next(line for line in lines if 'Long list' in line) == '[ 160, 730] Long list'
    assert next(line for line in lines if 'Files' in line).rstrip().endswith('tap')


def test_text_names_class_without_labels_and_mutes_disabled():
    """A target without labels is named by its class; a disabled element is marked, the target does not disappear."""
    xml = ('<hierarchy><node text="" content-desc="" resource-id="" class="android.widget.ImageButton" '
           'package="p" clickable="true" enabled="false" bounds="[0,10][20,30]"/></hierarchy>')
    [header, line] = ui.adb_ui_text(nodes=ui.adb_ui_nodes(xml=xml)).splitlines()
    assert header == 'p'
    assert '<ImageButton>' in line and line.rstrip().endswith('tap disabled')


def test_text_empty_screen_is_empty_string():
    """Canvas/WebView: no targets — an empty string, this is a signal to call vision, not the silence of the CLI."""
    assert ui.adb_ui_text(nodes=[]) == ''
    assert ui._package_main([]) == 'unknown application'