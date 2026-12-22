# Mobile steps — a step with a check instead of an action by feel

> Looking is `tool/adb_device.md`, acting is `tool/adb_control.md`. Here is the third:
> **making sure the action worked**. A miss near a button is outwardly
> indistinguishable from a hit — the command returns successfully in both cases.
> Until nobody compares the screens before and after, misses repeat blindly, and
> ten in a row cost ten model rounds.

## 1. What this layer covers

The layer is written from the dissection of real work, where about ten idle moves
went into one screen. The causes turned out not to be in the device:

| Loss | Covered by |
|--------|-------------|
| taps by coordinates "by eye", the miss is not visible | `adb_step_*` — compare before and after in every step |
| every check — four commands in a row and a long one-liner | `adb_step_tap` and neighbors: action, waiting, map in one call |
| dissection of the map by a text pipeline — empty output from a mis-joined pipe | `adb_state_read` returns it parsed, no pipes needed |
| the intermediate file is lost: every command — its own process | `adb_state_save` / `adb_state_last` — the measurement outlives the process |
| a gesture with a side effect noticed two steps later | the calm wait and `diff` right after the gesture |
| the screenshot is shrunk by the reader, coordinates multiplied "by eye" | `adb_crop_*` — a cutout at actual size |

## 2. The screen measurement — `clacoto_tools/adb_/adb_state.py`

| Function | Contract |
|---------|----------|
| `adb_state_read(serial='', nodes=None) -> dict` | take the state: app, map, fingerprint |
| `adb_state_settle(serial='', timeout=8, step=0.4) -> dict` | the same, but first wait for the screen to settle |
| `adb_state_diff(before, after) -> dict` | what changed between two measurements |
| `adb_state_diff_text(diff) -> str` | the same in words, for the report |
| `adb_state_save(state, serial='') -> str` | remember the measurement on disk |
| `adb_state_last(serial='') -> dict` | read the last remembered one; `{}` — no measurements |

The measurement is a dict `{'time', 'package', 'activity', 'map', 'labels',
'fingerprint', 'settled'}`. Two fields matter:

- **`fingerprint`** — a short hash of the app and the map. Equal fingerprints mean
  the screen did not budge. Everything else rests on this: both "measurement at
  calm" (two in a row matched) and "a miss" (before and after the action matched).
- **`settled`** — `False` means "taken on the fly": the screen never settled in
  the given time. This is not an error but an honest answer — an indicator is
  spinning, a video is playing, an animation is alive. The map is still valid but
  grows stale before your eyes.

The comparison answers in four different words, and they must not be confused:

| `diff` field | What happened |
|-------------|---------------|
| `same` | the screen did not budge — usually a miss near the target |
| `app_changed` | the app changed: `from` → `to` |
| `appeared` / `gone` | labels appeared and disappeared — a normal transition |
| `moved` | the labels are the same, the coordinates are different: the scroll worked but showed nothing new — this is what the end of a list looks like |

**Memory between processes.** Every shell command is its own process, and
everything it took dies with it. `adb_state_save` puts the measurement into a file
next to the temporary ones, one per device, and the next call — whether from
another command or a minute later — has something to compare against. The steps
(§ 3) save the measurement themselves.

## 3. The whole step — `clacoto_tools/adb_/adb_step.py`

| Function | Contract |
|---------|----------|
| `adb_step_tap(target, serial='', exact=False, shot='') -> dict` | tap by label or coordinate |
| `adb_step_scroll(direction='down', serial='', shot='') -> dict` | scroll |
| `adb_step_key(name, serial='', shot='') -> dict` | a system key |
| `adb_step_text(value, serial='', shot='') -> dict` | type into the field under the cursor |
| `adb_step_look(serial='', shot='') -> dict` | do nothing, only look and compare with the previous |
| `adb_step_report(step) -> str` | a wordy report about the step |

Every step is an action, a calm wait, saving the measurement, and comparing with
the previous. The return is the same for all: `{'action', 'before', 'after',
'diff', 'shot', 'note'}`.

`adb_step_report` prints everything needed for the next decision:

```
tap «Menu» → [540,2265]
appeared: Settings tap
gone: Profile tap
com.example.app
[ 540, 440] Settings                               tap
[ 540,2265] Menu                                   tap
```

Three things the layer is written for:

- **The target is named by label, not by coordinate.** A coordinate from the dump
  is valid until the next scroll, while a label is searched again at every step.
- **No label — the step does not guess but refuses**, and prints the map of what
  is on screen in the error text. No need to guess the coordinate from the
  screenshot: the target is either in the dump, or it is not on screen.
- **The tap goes at `tap`, not at the center of the label.** The label usually
  lies inside a clickable wrapper: for «Menu» with bounds `[930,2240][1010,2290]`
  the tap point is `[540,2265]`, the center of the wrapper row. A tap at the
  center of the label itself goes nowhere.

The screenshot (`shot='...'`) is optional: the action already happened, and it is
not worth losing the whole report over a failed screenshot. The reason goes into
`note` as a string.

## 4. The cutout at actual size — `clacoto_tools/adb_/adb_crop.py`

| Function | Contract |
|---------|----------|
| `adb_crop_on(query, serial='', pad=24, path='', exact=False) -> dict` | cut out the element by label, with a margin around |
| `adb_crop_box(box, serial='', path='', source='') -> dict` | cut out a rectangle; what sticks out past the edge is trimmed |
| `adb_crop_part(name='top', serial='', path='', source='') -> dict` | `top`, `bottom`, `left`, `right`, `center` |
| `adb_crop_point(crop, x, y, seen=()) -> tuple` | a point from the cutout → screen coordinate |
| `adb_crop_describe(crop, prompt='', model_name='') -> str` | show the cutout to the vision model |

The reader shrinks the whole screenshot to its own limit: a 1080×2400 screen comes
to it as 922×2048. Two troubles at once follow: fine text stops reading, and
everything noticed on such a screenshot lives in a foreign scale. The cutout
removes both: the area is taken at the original pixels, and `adb_crop_point`
converts what was noticed back, so the multiplier does not need to be computed.

```python
cut = adb_crop_on('Verification code')     # {'path', 'box': (906,2216,1034,2314), 'size': (128,98)}
print(adb_crop_describe(cut))              # the fine reads: nobody shrunk the picture
adb_input_tap(*adb_crop_point(cut, 64, 49))
```

`seen` is needed when the reader shrank the cutout itself: `adb_crop_point(cut, x,
y, seen=(width, height))` converts that too. Empty — the cutout was read as is.

**When the cutout is not needed:** the element is in the dump — its coordinate is
already exact, and `adb_step`/`adb_ui` is cheaper and more accurate. The cutout is
about what is not in the tree at all: images, codes, numbers on cards, screens on
Canvas and WebView.

## 5. A scenario and the CLI

```python
from adb_.adb_step import adb_step_look, adb_step_report, adb_step_scroll, adb_step_tap

print(adb_step_report(adb_step_look()))        # where we start
step = adb_step_tap('Sign in')
if step['diff']['same']:
    raise RuntimeError('the tap did not land')    # a miss is visible right away, not after five steps
print(adb_step_report(step))                   # the map of the new screen — already in the report

step = adb_step_scroll('down')
if step['diff']['moved']:
    print('end of the list: moved, nothing new')
```

The CLI — for manual scouting, the very one the layer was started for:

```bash
python3 -m clacoto_tools.adb_.adb_step tap 'Menu'             # tap and immediately see what changed
python3 -m clacoto_tools.adb_.adb_step tap 540 1200
python3 -m clacoto_tools.adb_.adb_step scroll down
python3 -m clacoto_tools.adb_.adb_step look --shot /tmp/now.jpg
python3 -m clacoto_tools.adb_.adb_state settle                # wait for calm and compare with the previous
python3 -m clacoto_tools.adb_.adb_crop on 'Code' --out /tmp/code.jpg
python3 -m clacoto_tools.adb_.adb_crop part bottom
```

## 6. Checklist "walk a scenario on the phone"

1. `adb_step_look()` — what is on screen now, and remember it with a measurement.
2. The target is on the map → `adb_step_tap('<label>')`. Not there → `adb_step_scroll('down')`
   and look at the map again, not at the screenshot.
3. After every step — `diff`: `same` means a miss, there is no point going on.
4. The screen is drawn as a canvas (a two-line map on a rich screen) — `adb_crop_part`
   or `adb_crop_on`, then `adb_crop_describe`.
5. A target noticed on the cutout → `adb_crop_point`, and tap the resulting pair.
6. Nothing helps — the log: `adb_log_crash()` (`tool/adb_control.md`, § 5).

## Pitfalls

1. **`bounds` are thrown away when parsing the dump** — the most expensive of all:
   the exact bounds came with the first `uiautomator dump` call, and the filter
   pulled only text and description out of the XML. Then ten taps at guessed
   coordinates. XML is parsed with an XML parser (`adb_ui_nodes`), not `grep`.
2. **Every shell command is its own process** — the dump and variables taken in it
   die with it, and the intermediate file on the device is rewritten by the next
   dump. Everything the next call needs is put on disk explicitly
   (`adb_state_save`).
3. **A measurement right after a tap is a measurement of a departing screen.**
   `uiautomator dump` hands the tree at any moment, including in the middle of an
   animation. Hence `adb_state_settle`: calm means two identical fingerprints in a
   row.
4. **A long swipe flips not the list but the whole screen** — it turns the card,
   opens a neighboring tab. Noticed only by comparison, so the rule is one:
   **measurement first, then the next step**.
5. **The screenshot shrinks on its way to the reader** — 1080×2400 comes as
   922×2048, and a coordinate from such a screenshot requires a ×1.17 multiplier.
   A "by eye" multiplier is the source of misses; instead of it `adb_crop_point`,
   and better yet not the screenshot but the dump. The rule itself "do not take
   coordinates with your eyes" — `tool/adb_hardware.md`, § 2; `adb_crop_*` is its
   tool: the measurement goes at the file's original resolution, and the
   conversion — at an exactly known scale.
6. **`same` is not always a miss.** The tap may have hit a disabled element, and
   the screen simply does not change from it (the switch is already in the right
   position, the button leads to the same screen). The report names the most common
   cause, but `enabled` at the target is worth checking too.
7. **`adb_crop_on` refuses to cut an element without its own bounds** — bottom tab
   captions have `[0,0][0,0]`, their coordinate comes from the ancestor. Such a one
   must be cut by area or by the tap point, and the error says so directly.
