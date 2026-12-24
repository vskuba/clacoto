# web_headless — one owned headless Chrome launcher

> `web_headless` gives every headless Chrome start one folder for its profile and TMPDIR, stops the whole process group, waits for it and removes the folder on every exit path, including SIGTERM and SIGHUP of the owner.

Search: headless chrome launcher, chrome tmpdir leak, chrome profile folder cleanup, stale chrome folder pid starttime, run headless chrome safely

## 1. Purpose

`web_headless` is the shared launcher for command-line headless Chrome. Each start owns one folder named `webh_<pid>_<starttime>_<4hex>`; inside it `profile/` is the Chrome `--user-data-dir` and `tmp/` is the child's `TMPDIR`, `TEMP` and `TMP`. Chrome writes its component and URL-fetcher entries into the private TMPDIR instead of the shared `/tmp`, so a killed or finished run cannot leave thousands of `com.google.Chrome.*` entries behind.

Use `web_headless_chrome` when the caller needs a live Chrome for several commands or a CDP session, and `web_headless_run` when it needs one bounded run with captured output. `web_shot`, `web_drive`, `web_probe` and `pdf_` use it; code that starts Chrome directly is rejected by the repository's `headless_chrome` validator.

## 2. Commands

```python
from clacoto_tools.web_.web_headless import web_headless_chrome, web_headless_run

with web_headless_chrome(['google-chrome', '--headless=new', '--remote-debugging-port=0', url]) as chrome:
    port = wait_for_port(chrome.profile)

done = web_headless_run(['google-chrome', '--headless=new', '--dump-dom', url], timeout=30, text=True)
```

`web_headless_chrome(argv=None, *, env=None, stdout=None, stderr=None, text=False, encoding=None, errors=None)` returns a context manager yielding a session. The session has `.proc`, `.folder`, `.profile` and `.tmpdir`; `.start(argv, ...)` stops a previous pass and starts the next one in the same folder, `.run(argv, ...)` does the same and waits with the launcher's timeout handling, and `.communicate(timeout=None)` reads the current process output. Pass `argv=None` and call `.start()` yourself when the command is assembled later.

`web_headless_run(argv, *, timeout=None, env=None, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=False, encoding=None, errors=None)` starts one Chrome with the shared contract, waits for it, and returns `subprocess.CompletedProcess`; a timeout stops the process group and re-raises `subprocess.TimeoutExpired`.

## 3. How it works

The launcher creates the owned folder before Chrome starts and puts `--user-data-dir=<folder>/profile` right after `argv[0]`; an argv that already carries `--user-data-dir=` is rejected, because a second profile would escape the owned folder. The child runs in a new session and process group (`start_new_session=True`), with `TMPDIR`, `TEMP` and `TMP` pointing at `<folder>/tmp`. Right after the start it writes `<folder>/chrome.pid` with Chrome's pid (its group id) and `/proc` start time. Stopping sends SIGTERM to the whole group, waits, sends SIGKILL if any process is still alive, waits again, and removes the folder in a `finally`. A `SIGTERM` or `SIGHUP` of the owner runs the same cleanup for every live session and then re-raises the previous handler; `SIGINT` stays with Python's `KeyboardInterrupt`.

Chrome's Unix socket path has a 107-byte limit and Chrome appends `/com.google.Chrome.XXXXXX/SingletonSocket` to TMPDIR. The folder name is deliberately short and the launcher falls back from the caller's temp root to `/tmp` when the resulting path would be too long. The next start in the same root sweeps only `webh_<pid>_<starttime>_<4hex>` folders whose owner PID and `/proc/<pid>/stat` start time no longer match. Before removing such a folder it stops the recorded group only when the owner is dead, the recorded Chrome pid still has the recorded start time, and its command line names exactly that owned folder as `/profile`; any other live process is left alone.

## 4. Known problems

- **A killed owner cannot clean up while dying.** The next launch of the same prefix stops its recorded Chrome group and removes its folder; the owner PID/start time and the recorded Chrome PID/start time and exact profile path make a reused PID safe.
- **A private TMPDIR is not a private profile if the caller passes one.** The launcher rejects a caller-supplied `--user-data-dir=` instead of silently starting Chrome with a second profile.
- **A long caller temp root can exceed the Unix socket limit.** The launcher tries the short `/tmp` root before it starts Chrome; a test that pins a long custom root should use a short scratch path.
- **Playwright launches are not command-line starts.** They manage their own browser process; the `headless_chrome` validator catches direct process launches such as `subprocess.run` or `spawn` with a headless Chrome argv.
- **The launcher does not choose Chrome flags or the page.** The caller supplies `--headless=new`, the page URL and its timeout; the launcher owns the folder and process lifecycle.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a64a257e
web_headless  d64016b4  unverified
-->
