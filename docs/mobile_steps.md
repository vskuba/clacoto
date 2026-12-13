# Mobile steps — a step with a check instead of blind action

> To look — `mobile_device.md`, to act — `mobile_control.md`. Here is the third thing:
> **making sure the action worked**. A miss past a button is outwardly indistinguishable from
> a hit — the command returns successfully in both cases. Until nobody compared
> the screens before and after, misses repeat blindly, and ten in a row cost ten rounds of the model.

## 1. What this layer closes

The layer was written from the analysis of live work, where one screen took about ten idle
turns. The causes turned out not to be in the device:

| Loss | Closed by |
|--------|-------------|
| presses by coordinates "by eye", the miss is not visible | `adb_step_*` — a comparison before and after in every step |
| every check — four commands in a row and a long one-liner | `adb_step_tap` and neighbors: an action, a wait, a map in one call |
| parsing the map with a text pipeline — empty output from a crookedly glued pipe | `adb_state_read` returns the parsed thing, no pipes needed |
| the intermediate file is lost: each command is its own process | `adb_state_save` / `adb_state_last` — the measurement outlives the process |
| a gesture with a side effect noticed two steps later | a wait for stillness and `diff` right after the gesture |
| the snapshot is shrunk by the reader, coordinates are multiplied "by eye" | `adb_crop_*` — a cutout at full scale |

## 2. The screen measurement — `tools/system/adb_/adb_state.py`

| Function | Contract |
|---------|----------|
| `adb_state_read(serial='', nodes=None) -> dict` | take the state: app, map, fingerprint |
| `adb_state_settle(serial='', timeout=8, step=0.4) -> dict` | the same, but first wait until the screen freezes |
| `adb_state_diff(before, after) -> dict` | what changed between two measurements |
| `adb_state_diff_text(diff) -> str` | the same in words, for a report |
| `adb_state_save(state, serial='') -> str` | remember the measurement on disk |
| `adb_state_last(serial='') -> dict` | read the last remembered; `{}` — there were no measurements |

The measurement is a dictionary `{'time', 'package', 'activity', 'map', 'labels', 'fingerprint',
'settled'}`. Two fields matter:

- **`fingerprint`** — a short hash of the app and the map. Equal fingerprints mean the
  screen did not budge. Everything else stands on this: both "the measurement at rest" (two
  in a row matched) and "the miss" (matched before and after the action).
- **`settled`** — `False` means "taken on the move": the screen never froze within the granted
  time. This is not an error but an honest answer — an indicator spins, a video plays, an
  animation lives. The map is fit meanwhile, but ages before your eyes.

The comparison answers with four different words, and one must not confuse them:

| `diff` field | What happened |
|-------------|---------------|
| `same` | the screen did not budge — usually a miss past the target |
| `app_changed` | the app changed: `from` → `to` |
| `appeared` / `gone` | captions appeared and disappeared — a normal transition |
| `moved` | the captions are the same, the coordinates are different: scrolling worked, but showed nothing new — that is how the list's end looks |

**Memory between processes.** Each shell command is its own process, and everything it
took dies with it. `adb_state_save` puts the measurement into a file next to the temporary ones,
one per device, and the next call — be it from another command, be it after
a minute — has something to compare with. The steps (§ 3) save the measurement themselves.

## 3. A step whole — `tools/system/adb_/adb_step.py`

| Function | Contract |
|---------|----------|
| `adb_step_tap(target, serial='', exact=False, shot='') -> dict` | press by a caption or a coordinate |
| `adb_step_scroll(direction='down', serial='', shot='') -> dict` | scroll |
| `adb_step_key(name, serial='', shot='') -> dict` | a system key |
| `adb_step_text(value, serial='', shot='') -> dict` | type into the field under the cursor |
| `adb_step_look(serial='', shot='') -> dict` | do nothing, only look and compare with the previous |
| `adb_step_report(step) -> str` | a report on the step in words |

Every step is an action, a wait for stillness, saving the measurement and a comparison with the previous
one. The return is one for all: `{'action', 'before', 'after', 'diff', 'shot', 'note'}`.

`adb_step_report` prints everything needed for the next decision:

```
tap "Menu" → [540,2265]
appeared: Settings press
disappeared: Profile press
com.example.app
[ 540, 440] Settings                                 press
[ 540,2265] Menu                                     press
```

Three things for which the layer was written:

- **The target is named by a caption, not by a coordinate.** A coordinate from the dump is valid exactly until
  the next scroll, while a caption is searched anew at every step.
- **There is no caption — the step does not guess, it refuses**, and in the error text prints the map
  of what is on the screen. There is no need to guess a coordinate from a snapshot: the target is either in the dump,
  or it is not on the screen.
- **They press by `tap`, not by the caption's center.** A caption usually lies inside
  a clickable wrapper: "Menu" with bounds `[930,2240][1010,2290]` has the press point
  `[540,2265]`, the center of the wrapper line. A press at the caption's own center goes into nowhere.

A snapshot (`shot='...'`) is optional: the action already happened, and there is no reason
to lose the whole report because of a failed snapshot. The reason travels in `note` as a string.

## 4. A cutout at full scale — `tools/system/adb_/adb_crop.py`

| Function | Contract |
|---------|----------|
| `adb_crop_on(query, serial='', pad=24, path='', exact=False) -> dict` | cut out an element by a caption, with a margin around |
| `adb_crop_box(box, serial='', path='', source='') -> dict` | cut out a rectangle; what sticks out past the edge is trimmed |
| `adb_crop_part(name='top', serial='', path='', source='') -> dict` | `top`, `bottom`, `left`, `right`, `center` |
| `adb_crop_point(crop, x, y, seen=()) -> tuple` | a point from the cutout → a screen coordinate |
| `adb_crop_describe(crop, prompt='', model_name='') -> str` | show the cutout to a vision model |

The reader shrinks the whole snapshot to its own limit: a 1080×2400 screen arrives to it
at 922×2048. Hence two troubles at once — small text stops reading, and everything noticed on such
a snapshot lives in someone else's scale. The cutout removes both: the area is taken in
native pixels, and `adb_crop_point` translates the noticed thing back, and there is
no need to count the multiplier.

```python
cut = adb_crop_on('Confirmation code')     # {'path', 'box': (906,2216,1034,2314), 'size': (128,98)}
print(adb_crop_describe(cut))              # the small reads: nobody compressed the picture
adb_input_tap(*adb_crop_point(cut, 64, 49))
```

`seen` is needed when the reader also squeezed the cutout itself: `adb_crop_point(cut, x, y,
seen=(width, height))` will re-count that too. Empty — the cutout was read as is.

**When a cutout is not needed:** the element is in the dump — its coordinate is already exact, and
`adb_step`/`adb_ui` is cheaper and truer. The cutout is about what is not in the tree at all:
pictures, codes, numbers on a card, Canvas and WebView screens.

## 5. The scenario and the CLI

```python
from adb_.adb_step import adb_step_look, adb_step_report, adb_step_scroll, adb_step_tap

print(adb_step_report(adb_step_look()))        # where we start from
step = adb_step_tap('Log in')
if step['diff']['same']:
    raise RuntimeError('the press did not go through')    # the miss is visible at once, not after five steps
print(adb_step_report(step))                   # the new screen's map — already in the report

step = adb_step_scroll('down')
if step['diff']['moved']:
    print('list end: moved, nothing new')
```

The CLI — for manual scouting, the very one for which the layer was started:

```bash
python3 -m adb_.adb_step tap 'Menu'             # press and immediately see what changed
python3 -m adb_.adb_step tap 540 1200
python3 -m adb_.adb_step scroll down
python3 -m adb_.adb_step look --shot /tmp/now.jpg
python3 -m adb_.adb_state settle                # wait for stillness and compare with the previous
python3 -m adb_.adb_crop on 'Code' --out /tmp/code.jpg
python3 -m adb_.adb_crop part bottom
```

## 6. A checklist "walk a scenario on the phone"

1. `adb_step_look()` — what is on the screen now, and remember it as a measurement.
2. The target is on the map → `adb_step_tap('<caption>')`. Not there → `adb_step_scroll('down')`
   and look at the map again, not at the snapshot.
3. After every step — `diff`: `same` means a miss, there is no reason to go on.
4. The screen is drawn on a canvas (a map of two lines on a rich screen) — `adb_crop_part`
   or `adb_crop_on`, then `adb_crop_describe`.
5. A target noticed on a cutout → `adb_crop_point`, and press by the received pair.
6. Nothing helps — the journal: `adb_log_crash()` (`mobile_control.md`, § 5).

## Rakes

1. **`bounds` were thrown out at dump parsing** — the dearest of all: the exact bounds
   came with the very first `uiautomator dump` call, and the filter pulled only the text and
   description out of the XML. Then ten presses by guessed coordinates. XML is parsed with XML parsing
   (`adb_ui_nodes`), not `grep`.
2. **Each shell command is its own process** — the dump and variables taken in it
   die with it, and the intermediate file on the device is overwritten by the next
   dump. Everything the next call needs is put on disk explicitly (`adb_state_save`).
3. **A measurement right after a press is a measurement of a leaving screen.** `uiautomator dump`
   gives the tree at any moment, including mid-animation. Hence `adb_state_settle`:
   stillness is two identical fingerprints in a row.
4. **A long swipe pages not the list but the whole screen** — flips a card,
   opens a neighboring tab. It is noticed only by comparison, therefore the rule is one:
   **first the measurement, then the next step**.
5. **A snapshot shrinks on the way to the reader** — 1080×2400 arrives at 922×2048, and a coordinate
   from such a snapshot needs a ×1.17 multiplier. A multiplier "by eye" is the source of misses;
   instead of it `adb_crop_point`, and better not a snapshot at all but a dump. The very rule "do not take
   coordinates from your eyes" — `mobile_hardware.md`, § 2; `adb_crop_*` is its tool:
   the measurement goes by the file's native resolution, and the re-count — by an exactly known scale.
6. **`same` is not always a miss.** The press may have hit a disabled element, and the
   screen — simply not changed from it (a toggle is already in the wanted position,
   a button leads to the same screen). The report names the most frequent cause, but it is worth checking
   the target's `enabled` too.
7. **`adb_crop_on` refuses to cut an element without its own bounds** — bottom tabs' captions have
   `[0,0][0,0]`, their coordinate comes from an ancestor. Cut such a thing by an area or
   by the press point, and the error says so straight out.