# Microphone for listening — one tuned recognizer object

> `microphone_.py` has a single job: hand back a ready listener for the
> speech-recognition library — despite the function name it is a `Recognizer`, not a
> microphone object, and that name stays because callers already depend on it.

Search: open the microphone for listening, recognizer energy threshold tuning, capture a few seconds of speech

## 1. Purpose

`microphone_create_microphone()` is the layer's only entry to listening: it returns a
configured recognizer whose sensitivity is already set so a quiet room does not count as
speech. Everything after that — opening the device, capturing, recognizing — is the
library's own objects, used directly.

## 2. How to run

```python
import speech_recognition as sr

from clacoto_tools.microphone_.microphone_ import microphone_create_microphone

recognizer = microphone_create_microphone()
with sr.Microphone() as source:
    audio = recognizer.listen(source, timeout=5)
text = recognizer.recognize_google(audio, language='en-US')
```

There is no CLI; the device is opened by the caller, not by the layer.

## 3. How it works

The function builds `sr.Recognizer()`, sets `energy_threshold = 1000` and turns on
`dynamic_energy_threshold`, so the bar adapts between utterances instead of staying
fixed. The returned object is then ordinary library surface: `listen` captures from any
source the library supports, and the `recognize_*` methods send it to a backend.

## 4. Known problems

1. **The name lies about the type**: "create microphone" returns a recognizer; the
   microphone itself — `sr.Microphone()` — the caller opens.
2. **Recognition needs the library's backends** (Google by default) and the native
   `pyaudio` at import time of `speech_recognition`; a missing one fails at import,
   not at the call.
3. **One threshold for all microphones.** A noisy desk still needs the constant raised
   by hand on the returned object — the dynamic mode adapts between phrases, not around
   a constant hiss.
4. **No device choice here.** With several inputs plugged in, the library's default
   index decides which one hears.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4f4c620d
microphone    ea9b8d6b  unverified
-->
