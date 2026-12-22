# APK on the machine: what is inside, without touching the phone

> An installed APK is a zip, but its contents do not read by eye: the layout is
> compiled into binary AXML, the resource table into `resources.arsc`.
> `grep` over an APK goes silent not because "there is nothing to search for". `apk_` answers
> the questions "which resource sets what" and "what does this vector draw" with `aapt2`
> calls from the machine: `apk_entries`, `apk_dump`, `apk_xml`, `apk_pathdata`, `apk_extract`.
> The tool is `clacoto_tools/apk_` (module `apk_`), CLI: `python3 -m clacoto_tools.apk_.apk_`.
> Pulling an APK off a device is `adb_app_pull_apk` (`tool/adb_control.md`, § 4).

## 1. Archive entries and the resource table

`apk_entries(apk, pattern='', base_only=False)` — a list of zip entries (by
glob pattern; `base_only` — only without configuration suffixes). Answers
"is this file in the package at all".

`apk_dump(apk, grep='', config='default')` — the resource table (`dump
resources`): returns the lines where the substring was found together with the nearest
`resource`/`type`/`package` header — a single resource line is unclear, what
it belongs to, while the header carries the name and configuration. This is how one finds what
sets a screen: `apk_dump(apk, 'AppTheme.Launcher')` returns the whole launch theme
block, including `windowSplashScreenAnimatedIcon=@drawable/…` and
`windowSplashScreenBackground=@color/…` — things that may not even exist in the layout
(a theme from a library).

`config` filters variants by the `config=` segment: by default `default` —
base values without suffixes; `''` — all variants (dpi, locale, dark
theme). When comparing a Play Market package with a local build — look at both
`xxhdpi` and `ua`: the device will take the variant, not the base string.

## 2. Binary XML: `apk_xml`

`apk_xml(apk, entry)` turns a compiled layout/drawable into a readable
tree (`dump xmltree`). The entry name is a path in the archive (`res/layout/activity.xml`);
a bare file name (`activity.xml`) is resolved on its own if there is exactly one: among
`res/*/<name>` there are several variants — `ValueError` with a list of candidates (from a single
layout name and a drawable name one cannot choose, and there is no point in guessing).

## 3. Vectors: `apk_pathdata`

`apk_pathdata(apk, entry)` — from an xml icon only the geometry: a list of
`{'tag', 'attrs'}` for elements with `pathData` (attribute names without the `android:` prefix).
This is how one compares a cloned icon's shape with the original — numbers
against numbers, without rasters and eyes: `fillColor` and the contours are visible directly, and
`image_svg_render` (`tool/image_svg.md`) makes a raster for measurement from the same numbers.

## 4. Extracting files: `apk_extract`

`apk_extract(apk, entry, out_dir='/tmp/apk_extract', png=False)` — puts a
file from the archive on disk; `png=True` runs webp through Pillow into RGBA png
(the standard Android icon format is webp, viewable by not everyone). This is how
splash pictures and raster mipmap layers without an xml representation are pulled out.

## CLI

```bash
python3 -m clacoto_tools.apk_.apk_ entries /tmp/app/base.apk 'res/drawable*'
python3 -m clacoto_tools.apk_.apk_ dump /tmp/app/base.apk windowSplashScreen
python3 -m clacoto_tools.apk_.apk_ dump /tmp/app/base.apk AppTheme --config ''
python3 -m clacoto_tools.apk_.apk_ xml /tmp/app/base.apk res/layout/activity.xml
python3 -m clacoto_tools.apk_.apk_ pathdata /tmp/app/base.apk ic_logo.xml
python3 -m clacoto_tools.apk_.apk_ extract /tmp/app/base.apk res/mipmap-mdpi/ic_launcher.webp --png
```

## Pitfalls

1. **`grep` over an APK goes silent** — layouts are stored as binary AXML, a text
   search will find nothing and will not tell you that you looked in the wrong place. The contents are read by
   `xml`/`dump`, while text files (for example `.json` in assets) are visible via `entries`
   and extracted by `extract`.
2. **`aapt2` is not in PATH** — it lives in the SDK, `build-tools/*/aapt2`; the module searches
   on its own (PATH → `ANDROID_HOME` → `~/Android/Sdk`) and takes the highest version,
   comparing number parts as numbers: string sorting puts `9` above `10`.
   SDK not installed — `FileNotFoundError` with a clear message.
3. **aapt2 prints a string attribute twice on one line**:
   `A: android:src="@x" (Raw: "x")`. The ` (Raw: ` tail is cut off; cutting with the check "the line starts with `(Raw:`" is useless — the continuation stands on
   the same line, and the value would go out with junk at the end.
4. **Long values (pathData) spill over to the next line** — the key
   remains with an unclosed quote, the value continues from the second line.
   Line-by-line "key=value" parsing tears such values apart; a state-machine parser like the one inside the module is needed.
5. **Resource variants are not duplicates** — one name has a line for every
   configuration (`xxhdpi`, `night`, `ua`, …). `config='default'` keeps
   the base; "but on the device it is different" usually means "the device took its own
   variant", see `--config ''`.