# apk_inspect — read an APK's resources, binary XML and vector paths

> An APK is a zip whose layouts are compiled binary XML and whose resources live in `resources.arsc`. `apk_` reads them with `aapt2` without a phone and answers which resource sets a screen, what a vector draws and which file is inside.

Search: inspect apk resources without a phone, read binary xml from an apk, extract vector pathdata from apk, list and extract apk entries

## 1. Purpose

`apk_` opens an APK on the machine. `apk_entries` lists zip entries, `apk_dump` searches the resource table, `apk_xml` renders a compiled XML entry, `apk_pathdata` extracts vector geometry and `apk_extract` pulls a file out (converting webp to png on request).

Use it for “what sets the launch screen”, “what does this icon look like as numbers” and “is this asset in the package”. A plain `grep` over an APK finds nothing because the XML is binary, not because the file is absent.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.apk_.apk_ entries /tmp/app/base.apk 'res/drawable*'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.apk_.apk_ dump /tmp/app/base.apk windowSplashScreen
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.apk_.apk_ dump /tmp/app/base.apk AppTheme --config ''
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.apk_.apk_ xml /tmp/app/base.apk res/layout/activity.xml
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.apk_.apk_ pathdata /tmp/app/base.apk ic_logo.xml
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.apk_.apk_ extract /tmp/app/base.apk res/mipmap-mdpi/ic_launcher.webp --png --out-dir /tmp/icon
```

`--config` filters resource variants; `default` keeps the base values and an empty value returns every configuration. `--png` converts webp to RGBA png; `--out-dir` chooses the extraction directory.

## 3. How it works

`apk_entries(apk, pattern='', base_only=False)` returns zip paths, optionally filtered by a glob; `base_only=True` keeps only `res/` and `assets/` entries. `apk_dump` runs `aapt2 dump resources` and keeps the matching lines together with the nearest `resource`/`type`/`package` header, so a value is readable with its name and configuration. `apk_dump(apk, 'windowSplashScreen')` shows the matching launch-theme lines, including `windowSplashScreenAnimatedIcon=@drawable/…` and `windowSplashScreenBackground=@color/…`, which may come from a library rather than the layout; searching by `AppTheme.Launcher` finds only the style's resource line. `apk_xml` runs `dump xmltree`; a bare file name is resolved only when it is unique among `res/*/<name>`, otherwise the candidates are listed and `ValueError` is raised. `apk_pathdata` returns a list of `{'tag', 'attrs'}` for elements with `pathData`, with attribute names without the `android:` prefix; `fillColor` and the contours are visible directly for comparison with another icon, and `image_svg_render` can rasterize the same numbers. `apk_extract(apk, entry, out_dir='/tmp/apk_extract', png=False)` writes the entry to disk and optionally converts webp to RGBA png. Text assets such as `.json` are visible through `entries` and `extract`; only compiled XML needs `xml`/`dump`.

## 4. Known problems

- **`aapt2` must be available.** The module searches `PATH`, `ANDROID_HOME`, then `~/Android/Sdk`, and takes the highest `build-tools` version with numeric comparison (`9` is below `10`). A machine without the SDK fails with `FileNotFoundError`.
- **A bare XML name can be ambiguous.** The same layout exists in several `res/*/` folders; pass the archive path when the name resolves to more than one candidate.
- **`aapt2` prints raw values after the attribute.** A line may read `A: android:src="@x" (Raw: "x")`; the parser cuts the ` (Raw: ` tail, and a check “the line starts with `(Raw:`” is useless because the continuation is on the same line.
- **Long `pathData` values wrap across lines.** The module uses a state machine; a line-by-line `key=value` parser tears the path.
- **Resource variants are not duplicates.** The device picks `xxhdpi`, `night` or `ua`, not the base value; use `--config ''` when comparing a store build with a local one. `config='default'` keeps the base.
- **Webp icons are not readable everywhere.** Pass `--png` when the extracted icon has to be viewed or measured.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          97a2925a
apk           90c9a9ea
-->
